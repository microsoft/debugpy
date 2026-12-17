# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Abstract tracing engine interface.

Defines the contract between the Tracer (shared debugger logic) and the
platform-specific tracing mechanism. Two implementations exist:

- MonitoringEngine (Python 3.12+): Uses sys.monitoring (PEP 669)
- SettraceEngine (Python 3.10–3.11): Uses sys.settrace

The engine is responsible for:
- Installing/removing tracing callbacks
- Notifying the runtime that breakpoint state has changed
- Selectively enabling line-level tracing for specific code objects
- Providing the "disable further events" sentinel value

The Tracer handles all shared logic: thread suspension, breakpoint checking,
step management, DAP protocol events, etc.
"""

from __future__ import annotations

import _thread
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from types import CodeType, FrameType
from typing import Iterable, TYPE_CHECKING, TypeVar

from debugpy.common._real_threading import _real_get_ident

_T = TypeVar("_T")

if TYPE_CHECKING:
    from debugpy.server.tracing.interrupts import MainThreadInterrupt
    from debugpy.server.tracing.tracer import Tracer


class TracingEngine(ABC):
    """Abstract interface for the tracing backend."""

    _tracer: Tracer
    _main_thread_interrupt: MainThreadInterrupt | None = None
    needs_native_thread_tracing = False
    supports_data_breakpoints = False

    def trace_native_callback(self, is_active):
        """Enable tracing for the lifetime of a foreign thread's Python entry."""
        return nullcontext()

    def owns_current_thread_trace(self) -> bool:
        """Whether this engine owns the current thread's sys.settrace hook."""
        return False

    @contextmanager
    def suppress_current_thread_tracing(self):
        previous = self.suspend_current_thread_tracing()
        try:
            yield
        finally:
            self.resume_current_thread_tracing(previous)

    def check_main_thread_interrupt_support(self, policy: str) -> None:
        try:
            from debugpy.server.tracing import _interrupt  # noqa: F401
        except ImportError as exc:
            raise RuntimeError(
                f'onTerminate: "{policy}" requires the native interruption '
                "helper. Rebuild or reinstall debugpy for this Python interpreter."
            ) from exc

    def prepare_main_thread_interrupt(self, signum: int) -> MainThreadInterrupt:
        from debugpy.server.tracing import _interrupt
        from debugpy.server.tracing.interrupts import MainThreadInterrupt

        self.cancel_main_thread_interrupt()
        request = MainThreadInterrupt(self, signum)
        _interrupt.queue(request)
        self._main_thread_interrupt = request
        return request

    def is_current_thread_interrupt_pending(self) -> bool:
        request = self._main_thread_interrupt
        if request is None or not request.is_pending():
            return False
        main = threading.main_thread()
        native_id = getattr(main, "native_id", None)
        if native_id is not None:
            return _thread.get_native_id() == native_id
        return _real_get_ident() == main.ident

    def cancel_main_thread_interrupt(self, *, after_fork: bool = False) -> None:
        request = self._main_thread_interrupt
        self._main_thread_interrupt = None
        if request is not None:
            if after_fork:
                request.cancel_after_fork()
            else:
                request.cancel()

    def retry_main_thread_interrupt(self) -> None:
        request = self._main_thread_interrupt
        if request is not None:
            request.retry()

    def breakpoint_exclusion_reason(self, filename: str) -> str | None:
        """Explain a source restriction on explicit line breakpoints, if known.

        Describe normal execution, independent of temporary pause/step requests.
        Returning None does not validate executable lines or file existence.
        """
        return None

    def exception_breakpoint_diagnostic(
        self,
        break_mode: object,
        exception_names: Iterable[str] | None,
    ) -> str | None:
        """Return a backend-specific diagnostic for an exception breakpoint, if any."""
        return None

    @abstractmethod
    def on_trace_patterns_changed(self) -> None:
        """Re-arm cached and active code after a hard-exclusion policy update.

        Runtime changes run outside the tracing lock. Settrace restores active
        frames on their owning threads rather than walking foreign live stacks.
        """

    def on_source_changed(self, codes: Iterable[CodeType]) -> None:
        """Observe replacement code and re-arm decisions without migrating frames."""
        from debugpy.server.tracing.frame_classification import invalidate_file_classifications

        invalidate_file_classifications()
        self._tracer._trace_paths.clear()
        self._tracer._invalidate_code_info()
        pending = list(codes)
        while pending:
            code = pending.pop()
            self.enable_code_tracing(code)
            pending.extend(
                const for const in code.co_consts if isinstance(const, CodeType)
            )
        self.on_breakpoints_changed()

    @abstractmethod
    def install(self) -> None:
        """Register tracing callbacks with the Python runtime.

        Called once from Tracer.start(). The engine should set up whatever
        mechanism it uses to intercept execution events, and route them to
        the appropriate handler methods on self.tracer.
        """

    @abstractmethod
    def shutdown(self) -> None:
        """Unregister tracing callbacks and clean up."""

    @abstractmethod
    def disable_inherited_tracing(self) -> None:
        """Disable inherited runtime tracing before fork-child state reset.

        Must not acquire debugger locks, clear tracer state, or change
        current-thread suppression. Callers must keep tracing suppressed during
        reset: per-code monitoring events can remain enabled after global events
        are disabled.
        """

    def on_breakpoints_changed(self) -> None:
        """Invalidate per-code decisions and re-arm updated breakpoint bindings."""
        self._tracer._invalidate_code_info()
        self.on_execution_state_changed()

    def prepare_breakpoint_change(self) -> bool:
        """Keep coverage while new breakpoint bindings are published."""
        return False

    def uses_stop_entry_lines(self) -> bool:
        """Whether active stops rely on entry events to arm local LINE hooks."""
        return False

    def enable_stop_entry_code_tracing(self, code: CodeType) -> None:
        """Arm local LINE tracing for code entered during an active stop."""
        self.enable_code_tracing(code)

    @abstractmethod
    def on_execution_state_changed(self) -> None:
        """Refresh runtime events without discarding unchanged per-code decisions.

        Monitoring refreshes the event masks and restarts disabled locations.
        Settrace checks every line but may need to re-arm opcode tracing.
        """

    def on_data_breakpoints_changed(
        self, codes: Iterable[CodeType], *, globals_changed: bool = False
    ) -> None:
        raise NotImplementedError(
            "This tracing engine does not support data breakpoints."
        )

    @abstractmethod
    def enable_code_tracing(self, code: CodeType) -> None:
        """Enable line-level tracing for a specific code object.

        For sys.monitoring, this refreshes the local events required for the
        given code object.
        For sys.settrace, this is a no-op (the trace function controls
        per-frame tracing via its return value).
        """

    @abstractmethod
    def enable_all_code_tracing(self) -> None:
        """Prepare line tracing on existing frames for a process-wide pause.

        Monitoring enables global LINE events in the ensuing refresh. Settrace
        restores local callbacks on active frames.
        """

    def enable_frame_tracing(self, frame: FrameType) -> None:
        """Observe an already-running logical invocation, including its return."""
        self.enable_code_tracing(frame.f_code)

    def enable_frames_tracing(self, frames: Iterable[FrameType]) -> None:
        """Observe a sequence of already-running invocations."""
        for frame in frames:
            self.enable_frame_tracing(frame)

    @abstractmethod
    def enable_caller_code_tracing(self, frame: FrameType) -> None:
        """Enable line-level tracing for all frames on the given frame's stack.

        Used by breakpoint() to ensure LINE events fire after the call returns.
        For sys.settrace, this is a no-op.
        """

    @abstractmethod
    def enable_breakpointed_code_tracing(self, frame: FrameType | None = None) -> None:
        """Enable line-level tracing for code on the stack that has breakpoints.

        Used during startup in attach mode where breakpoints may have been set
        before the tracer started, and after source-map changes. An active generated
        frame can previously have been excluded from either backend's local events.

        A supplied frame restricts activation to its caller chain. Configuration
        waiters use their own live stack rather than another thread's snapshot.
        """

    @abstractmethod
    def suspend_current_thread_tracing(self) -> object:
        """Suppress tracing callbacks on the current thread.

        Returns opaque state that must be passed to
        ``resume_current_thread_tracing()``.
        """

    @abstractmethod
    def resume_current_thread_tracing(self, previous_state: object) -> None:
        """Restore current-thread tracing to ``previous_state``."""

    @abstractmethod
    def is_current_thread_tracing_suspended(self) -> bool:
        """Whether callbacks are currently suppressed on this thread."""

    @abstractmethod
    def run_with_tracing(self, callback: Callable[[], _T]) -> _T:
        """Execute ``callback`` with tracing re-enabled on the current thread."""

    @property
    @abstractmethod
    def disable_value(self) -> object:
        """The sentinel value that callbacks can return to suppress future events.

        For sys.monitoring, this is monitoring.DISABLE.
        For sys.settrace, this is None.
        """
