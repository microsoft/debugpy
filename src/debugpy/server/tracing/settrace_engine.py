# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""sys.settrace-based tracing engine for Python 3.10–3.11.

This engine provides the same debugging capabilities as the MonitoringEngine
but uses the older sys.settrace API. It is less efficient because settrace
fires on every line in every traced frame (no selective per-code-object
event control), but it works on Python versions before sys.monitoring
was introduced in 3.12.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from functools import partial
from types import CodeType, FrameType, MethodType, TracebackType
from typing import TypeVar

from debugpy.common import log
from debugpy.common._real_threading import (
    _hidden_thread,
    _real_allocate_lock,
    _real_get_ident,
    is_hidden_thread_event,
)
from debugpy.common.typing import override
from debugpy.common.util import is_debugpy_thread
from debugpy.server import frameworks
from debugpy.server.tracing.engine import TracingEngine
from debugpy.server.tracing.breakpoints import ConditionError
from debugpy.server.tracing._state import (
    _GENERATOR_AND_COROUTINE_FLAGS,
    drain_tracing_callbacks,
)
from debugpy.server.tracing import (
    Breakpoint,
    ExceptionBreakMode,
    FunctionBreakpoint,
    Source,
    is_internal_python_frame,
    is_stdlib_frame,
    pycompat,
    _cvar,
)
from debugpy.server.tracing.exception_handler import ExceptionHandler
from debugpy.server.tracing.frame_classification import (
    is_internal_python_filename,
    is_site_packages_filename,
    is_stdlib_code,
    is_stdlib_filename,
)

_T = TypeVar("_T")


def _is_hidden_thread(ident: int | None = None) -> bool:
    if ident is None:
        if getattr(_hidden_thread, "active", False):
            return True
        ident = _real_get_ident()
    active = None if threading is None else getattr(threading, "_active", None)
    if active is None:
        return False
    python_thread = active.get(ident)
    return is_debugpy_thread(python_thread)


_MAX_DETACHED_GENERATOR_RETRIES = 8


def _is_detached_generator_frame(frame: FrameType) -> bool:
    if frame.f_back is not None:
        return False
    code = getattr(frame, "f_code", None)
    return bool(getattr(code, "co_flags", 0) & _GENERATOR_AND_COROUTINE_FLAGS)


def _other_thread_frames() -> list[FrameType]:
    # Never bind the sys._current_frames() dict to a local variable: on Python
    # 3.10, settrace materializes frame.f_locals, which would pin the dict and
    # create a self-cycle through the calling frame.
    current_ident = _real_get_ident()
    active = (None if threading is None else getattr(threading, "_active", None)) or {}
    frames: list[FrameType] = []
    seen_ids: set[int] = set()
    truncated_idents: set[int] = set()
    frame: FrameType | None = None
    last: FrameType | None = None
    try:
        for ident, frame in sys._current_frames().items():
            if ident == current_ident or is_debugpy_thread(active.get(ident)):
                continue
            last = None
            while frame is not None:
                frame_id = id(frame)
                if frame_id not in seen_ids:
                    seen_ids.add(frame_id)
                    frames.append(frame)
                last = frame
                frame = frame.f_back
            if last is not None and _is_detached_generator_frame(last):
                truncated_idents.add(ident)

        # CPython clears f_back on generator/coroutine frames when they yield or
        # complete. Re-snapshot any thread whose chain ended at such a frame so
        # its caller stack is still captured.
        for _ in range(_MAX_DETACHED_GENERATOR_RETRIES):
            if not truncated_idents:
                break
            next_truncated: set[int] = set()
            for ident, frame in sys._current_frames().items():
                if ident not in truncated_idents:
                    continue
                last = None
                while frame is not None:
                    frame_id = id(frame)
                    if frame_id not in seen_ids:
                        seen_ids.add(frame_id)
                        frames.append(frame)
                    last = frame
                    frame = frame.f_back
                if last is not None and _is_detached_generator_frame(last):
                    next_truncated.add(ident)
            truncated_idents = next_truncated

        return frames
    finally:
        frame = None
        last = None
        truncated_idents.clear()


class _MainThreadTrace:
    """Keep a Python-owned pending-call callback alive independently of the DLL."""

    def __init__(self):
        import ctypes

        self._sys = sys
        self._lock = threading.RLock()
        self._trace = None
        self._queued = False
        callback_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)
        self._callback = callback_type(self._run)
        self._add_pending_call = ctypes.pythonapi.Py_AddPendingCall
        self._add_pending_call.argtypes = [callback_type, ctypes.c_void_p]
        self._add_pending_call.restype = ctypes.c_int

    def set_trace(self, callback):
        # A main-thread caller can process the request before this method returns.
        with self._lock:
            self._trace = callback
            if not self._queued:
                self._queued = True
                if self._add_pending_call(self._callback, None) != 0:
                    self._queued = False
                    raise RuntimeError(
                        "Could not schedule a main-thread tracing pending call"
                    )

    def _run(self, unused):
        try:
            with self._lock:
                self._queued = False
                callback = self._trace
            if callback is not None and self._sys.is_finalizing():
                return 0
            self._sys.settrace(callback)
            if callback is not None:
                frame = self._sys._getframe().f_back
                while frame is not None:
                    frame.f_trace = callback
                    frame = frame.f_back
        except BaseException:
            if log is not None:
                log.swallow_exception("Could not install the main-thread trace hook")
        return 0


class _LegacyThreadTrace:
    """Install the standard trace trampoline on already-running CPython threads."""

    def __init__(self):
        import ctypes

        api = ctypes.pythonapi
        self._get = api.PyThreadState_Get
        self._swap = api.PyThreadState_Swap
        self._interpreter = api.PyInterpreterState_Get
        self._head = api.PyInterpreterState_ThreadHead
        self._next = api.PyThreadState_Next
        self._frame = api.PyThreadState_GetFrame
        self._decref = api.Py_DecRef
        for function in (
            self._get,
            self._swap,
            self._interpreter,
            self._head,
            self._next,
            self._frame,
        ):
            function.restype = ctypes.c_void_p
        for function in (self._swap, self._head, self._next, self._frame, self._decref):
            function.argtypes = [ctypes.c_void_p]
        self._decref.restype = None

    def set_trace(self, callback):
        current = self._get()
        # The main thread has its own pending-call path, including when it is
        # blocked in native code; hidden debugger threads must remain untraced.
        main = threading.main_thread().ident

        # Take the snapshot under the same scheduling guard as the thread-state
        # walk. Otherwise a worker can change frames before the walk even starts.
        interval = sys.getswitchinterval()
        try:
            sys.setswitchinterval(max(interval, 60.0))
            eligible = {
                id(frame)
                for ident, frame in sys._current_frames().items()
                if ident != main and not _is_hidden_thread(ident)
            }
            if not eligible:
                return

            state = self._head(self._interpreter())
            while state:
                following = self._next(state)
                if state != current:
                    frame = self._frame(state)
                    if frame:
                        try:
                            if frame in eligible:
                                previous = self._swap(state)
                                try:
                                    # frame.f_trace alone does not enable interpreter
                                    # dispatch on a thread that was already running.
                                    sys.settrace(callback)
                                finally:
                                    self._swap(previous)
                        finally:
                            self._decref(frame)
                state = following
        finally:
            sys.setswitchinterval(interval)


# The callback must outlive every queued request, including a cancelled install.
_legacy_main_thread_trace = (
    _MainThreadTrace()
    if sys.implementation.name == "cpython"
    and not hasattr(threading, "settrace_all_threads")
    else None
)
_legacy_thread_trace = (
    _LegacyThreadTrace()
    if sys.implementation.name == "cpython"
    and not hasattr(threading, "settrace_all_threads")
    else None
)


class SettraceEngine(TracingEngine):
    """sys.settrace-based tracing engine for Python 3.10–3.11."""

    needs_native_thread_tracing = True

    def __init__(self, tracer):
        self._tracer = tracer
        self._sys = sys
        self._method_type = MethodType
        self._thread_state = threading.local()
        self._tracing_generation = 0
        self._needs_opcode_bootstrap = (
            sys.implementation.name == "cpython"
            and sys.version_info[:2] == (3, 12)
        )

    @override
    def breakpoint_exclusion_reason(self, filename: str) -> str | None:
        if is_internal_python_filename(filename):
            return (
                "The sys.settrace backend excludes this internal source "
                "from line breakpoint tracing."
            )
        if is_stdlib_filename(filename):
            return (
                "The sys.settrace backend skips standard-library line breakpoints "
                "during normal execution."
            )
        return None

    @override
    def exception_breakpoint_diagnostic(
        self,
        break_mode: object,
        exception_names: Iterable[str] | None,
    ) -> str | None:
        if break_mode != ExceptionBreakMode.ALWAYS:
            return None
        if exception_names is not None and "RecursionError" not in exception_names:
            return None
        return (
            "On the sys.settrace backend, CPython clears tracing before the "
            "trace callback runs when Python exhausts the recursion limit, so "
            "natural RecursionError stack exhaustion cannot be intercepted at "
            "the deepest frame."
        )

    @override
    def install(self) -> None:
        """Install tracing on existing threads where supported, and future threads.

        Following bdb's set_trace() pattern, we also walk up the current call
        stack and set f_trace on all frames. This ensures that frames already
        on the stack (entered before settrace was installed) will receive
        line/return/exception events.
        """
        other_frames: list[FrameType] = []
        frame: FrameType | None = None
        current_hidden = _is_hidden_thread()
        try:
            settrace_all_threads = getattr(threading, "settrace_all_threads", None)
            if settrace_all_threads is not None:
                settrace_all_threads(self._trace_callback)
                if current_hidden:
                    sys.settrace(None)
                with _cvar:
                    self._tracing_generation += 1
                if getattr(sys, "_is_gil_enabled", lambda: True)():
                    other_frames = _other_thread_frames()
            else:
                if not current_hidden:
                    sys.settrace(self._trace_callback)
                threading.settrace(self._trace_callback)
                if _legacy_main_thread_trace is not None:
                    _legacy_main_thread_trace.set_trace(self._trace_callback)
                if _legacy_thread_trace is not None:
                    _legacy_thread_trace.set_trace(self._trace_callback)

            if not current_hidden:
                frame = sys._getframe().f_back
                while frame is not None:
                    frame.f_trace = self._trace_callback
                    self._update_opcode_tracing(frame)
                    frame = frame.f_back

            for frame in other_frames:
                frame.f_trace = self._trace_callback
                self._update_opcode_tracing(frame)
        finally:
            other_frames.clear()
            frame = None

    @override
    def shutdown(self) -> None:
        """Remove the settrace callback."""
        settrace_all_threads = getattr(threading, "settrace_all_threads", None)
        if settrace_all_threads is not None:
            settrace_all_threads(None)
        else:
            sys.settrace(None)
            threading.settrace(None)
            if _legacy_main_thread_trace is not None:
                _legacy_main_thread_trace.set_trace(None)
            if _legacy_thread_trace is not None:
                _legacy_thread_trace.set_trace(None)

    @override
    def disable_inherited_tracing(self) -> None:
        sys.settrace(None)

    @override
    def owns_current_thread_trace(self) -> bool:
        trace = self._sys.gettrace()
        return isinstance(trace, self._method_type) and trace == self._trace_callback

    @contextmanager
    def trace_native_callback(self, is_active):
        previous_trace = sys.gettrace()
        previous_owner = getattr(self._thread_state, "native_trace_owner", None)
        callback = self._trace_callback
        if (
            isinstance(previous_trace, MethodType)
            and previous_trace == callback
            and previous_owner is None
        ):
            yield
            return

        self._thread_state.native_trace_owner = is_active
        sys.settrace(callback)
        try:
            yield
        finally:
            current_trace = sys.gettrace()
            if isinstance(current_trace, MethodType) and current_trace == callback:
                sys.settrace(previous_trace)
            self._thread_state.native_trace_owner = previous_owner

    @override
    def on_execution_state_changed(self) -> None:
        if not self._tracer._started:
            return
        previous = self.suspend_current_thread_tracing()
        try:
            if not _is_hidden_thread() and sys.gettrace() != self._trace_callback:
                sys.settrace(self._trace_callback)
            self.enable_breakpointed_code_tracing()
        finally:
            self.resume_current_thread_tracing(previous)

    @override
    def enable_code_tracing(self, code: CodeType) -> None:
        """No-op for settrace — per-code-object control is not available.

        In settrace, the trace function's return value controls per-frame
        tracing (return the trace function to continue, None to stop).
        There's no mechanism to selectively enable tracing for a code object.
        """
        pass

    @override
    def on_trace_patterns_changed(self) -> None:
        self._tracer._invalidate_code_info()
        with _cvar:
            self._tracing_generation += 1
        if not self._tracer._started:
            return
        previous = self.suspend_current_thread_tracing()
        try:
            if not _is_hidden_thread() and sys.gettrace() != self._trace_callback:
                sys.settrace(self._trace_callback)
        finally:
            self.resume_current_thread_tracing(previous)

    def _refresh_owned_frames(self, frame: FrameType | None) -> None:
        generation = self._tracing_generation
        if getattr(self._thread_state, "tracing_generation", 0) == generation:
            return
        self._thread_state.tracing_generation = generation
        self._refresh_frames(frame)

    def _refresh_frame(self, frame: FrameType) -> None:
        if self._needs_frame_tracing(frame):
            self.enable_frame_tracing(frame)
        elif frame.f_trace == self._trace_callback:
            frame.f_trace = None
            frame.f_trace_opcodes = False

    def _refresh_frames(self, frame: FrameType | None) -> None:
        while frame is not None:
            self._refresh_frame(frame)
            frame = frame.f_back

    @override
    def enable_frame_tracing(self, frame: FrameType) -> None:
        # A library invocation may have been skipped at CALL before stepping
        # began. Global settrace alone does not restore its local return event.
        frame.f_trace = self._trace_callback
        self._update_opcode_tracing(frame)

    @override
    def enable_all_code_tracing(self) -> None:
        # The ensuing refresh re-arms existing frames for the pause.
        pass

    @override
    def enable_caller_code_tracing(self, frame: FrameType) -> None:
        previous = self.suspend_current_thread_tracing()
        try:
            self._refresh_frames(frame)
        finally:
            self.resume_current_thread_tracing(previous)

    @override
    def enable_breakpointed_code_tracing(self, frame: FrameType | None = None) -> None:
        """Restore local tracing on active frames without replacing their global hook."""
        previous = self.suspend_current_thread_tracing()
        other_frames: list[FrameType] = []
        try:
            if frame is not None:
                self._refresh_frames(frame)
            else:
                # Existing threads also re-arm their own callers at the next callback.
                with _cvar:
                    self._tracing_generation += 1
                    generation = self._tracing_generation
                if not _is_hidden_thread():
                    self._refresh_frames(sys._getframe().f_back)
                    self._thread_state.tracing_generation = generation
                if getattr(sys, "_is_gil_enabled", lambda: True)():
                    other_frames = _other_thread_frames()
                    for frame in other_frames:
                        self._refresh_frame(frame)
        finally:
            other_frames.clear()
            frame = None
            self.resume_current_thread_tracing(previous)

    @override
    def suspend_current_thread_tracing(self) -> object:
        previous_state = getattr(self._thread_state, "suspended", False)
        self._thread_state.suspended = True
        return previous_state

    @override
    def resume_current_thread_tracing(self, previous_state: object) -> None:
        self._thread_state.suspended = bool(previous_state)

    @override
    def is_current_thread_tracing_suspended(self) -> bool:
        return getattr(self._thread_state, "suspended", False)

    @override
    def run_with_tracing(self, callback: Callable[[], _T]) -> _T:
        previous_state = getattr(self._thread_state, "suspended", False)
        self._thread_state.suspended = False
        try:

            def run() -> _T:
                # CPython 3.11's PyEval_CallTracing clears tstate->tracing without
                # re-enabling cframe->use_tracing; re-setting our active callback
                # arms it on 3.11 while preserving outer tracing on 3.10+.
                if self._tracer._started and self.owns_current_thread_trace():
                    self._sys.settrace(self._trace_callback)
                return callback()

            return self._sys.call_tracing(run, ())
        finally:
            self._thread_state.suspended = previous_state

    @property
    @override
    def disable_value(self) -> object:
        """For settrace, the DISABLE sentinel is None.

        The Tracer uses this when it wants to suppress future events for a
        location. In settrace, there's no per-location control, so this
        value is never actually used in a meaningful way — the trace
        function's return value is what controls per-frame tracing.
        """
        return None

    # ---- settrace callback ----

    def _update_opcode_tracing(
        self, frame: FrameType, enabled: bool | None = None
    ) -> None:
        if enabled is None:
            enabled = self._tracer._needs_instruction_events(frame.f_code)
        frame.f_trace_opcodes = enabled
        if self._needs_opcode_bootstrap and frame.f_trace_opcodes:
            # CPython 3.12 computes the global opcode event mask at settrace(),
            # after at least one frame has requested opcode events.
            sys.settrace(self._trace_callback)
            if _is_hidden_thread():
                sys.settrace(None)
            self._needs_opcode_bootstrap = False

    def _trace_callback(
        self,
        frame: FrameType,
        event: str,
        arg: object,
        *,
        _exception_offset: int | None = None,
    ):
        """The sys.settrace callback function.

        Dispatches events to the Tracer's handler methods, translating
        between settrace's event model and the Tracer's internal API.
        """
        if self._sys.is_finalizing():
            if self.owns_current_thread_trace():
                self._sys.settrace(None)
            return None
        if is_hidden_thread_event(frame.f_code) or _is_hidden_thread():
            if self.owns_current_thread_trace():
                self._sys.settrace(None)
            return None
        thread_state = self._thread_state
        if getattr(thread_state, "suspended", False):
            return None if event == "call" else self._trace_callback
        owner = getattr(thread_state, "native_trace_owner", None)
        if owner is not None and not owner():
            return None

        # Don't trace until the tracer is fully started (configurationDone).
        # We return ourselves (not None) so settrace stays installed on this
        # thread — once started, events will be handled.
        # Exception: site-packages frames are skipped even before start, to
        # avoid the settrace __class__-cell-deletion bug.  When settrace is
        # active during a class-body import, CPython's PyFrame_FastToLocals
        # (called on each trace event) deletes any class-namespace entry whose
        # name matches an empty cell variable — including "__class__" when
        # any method uses super().  This corrupts LazyObject.__class__ in
        # Django's functional.py and can break isinstance() checks.
        # Returning None (no local trace) for site-packages call-frames
        # prevents those line events and avoids the corruption.
        if not self._tracer._started:
            co_filename = frame.f_code.co_filename
            if co_filename and (
                is_site_packages_filename(co_filename)
            ):
                return None
            return self._trace_callback

        # Guard against premature debugger-induced RecursionError when the
        # call stack approaches sys.getrecursionlimit(). Maintain an O(1)
        # approximate depth on thread_state and verify exact headroom only when
        # near the limit or handling an exception.
        approx_depth = getattr(thread_state, "approx_depth", -1)
        if approx_depth >= 0:
            if event == "call":
                approx_depth += 1
                thread_state.approx_depth = approx_depth
            elif event == "return" and approx_depth > 0:
                approx_depth -= 1
                thread_state.approx_depth = approx_depth

        limit = sys.getrecursionlimit() - ExceptionHandler._LOW_HEADROOM_MARGIN
        low_headroom = False
        offload_exception = False
        if limit <= 0:
            low_headroom = True
            offload_exception = event == "exception"
        elif approx_depth < 0 or approx_depth >= limit:
            probe = frame
            steps = 0
            while probe is not None and steps < limit:
                probe = probe.f_back
                steps += 1
            if probe is not None:
                low_headroom = True
                offload_exception = event == "exception"
                thread_state.approx_depth = limit
            else:
                thread_state.approx_depth = steps
                if (
                    event == "exception"
                    and steps >= ExceptionHandler._MAX_IN_THREAD_EXCEPTION_DEPTH
                ):
                    offload_exception = True
        elif event == "exception":
            exc_limit = limit
            if exc_limit > ExceptionHandler._MAX_IN_THREAD_EXCEPTION_DEPTH:
                exc_limit = ExceptionHandler._MAX_IN_THREAD_EXCEPTION_DEPTH
            probe = frame
            steps = 0
            while probe is not None and steps < exc_limit:
                probe = probe.f_back
                steps += 1
            if probe is not None:
                offload_exception = True
            else:
                thread_state.approx_depth = steps

        if low_headroom or (
            offload_exception
            and getattr(
                getattr(self._tracer, "_exception_handler", None),
                "_offload_queue",
                None,
            )
            is not None
        ):
            if event == "exception" and isinstance(arg, tuple):
                exc_type, exc_value, exc_tb = arg
                handler = getattr(self._tracer, "_exception_handler", None)
                code = frame.f_code
                offload_queue = getattr(handler, "_offload_queue", None)
                if (
                    offload_queue is not None
                    and not self._sys.is_finalizing()
                    and not (
                        exc_value is handler._last_raised_exception
                        and id(code) in handler._raised_code_ids
                    )
                    and exc_type is not GeneratorExit
                    and not (exc_type is StopIteration and exc_tb is None)
                    and (
                        handler.break_on_raised_exceptions
                        or handler.raised_conditions
                        or handler._exception_options
                    )
                ):
                    done_lock = _real_allocate_lock()
                    done_lock.acquire()
                    offload_queue.put(
                        (
                            "exception",
                            _real_get_ident(),
                            frame,
                            exc_value,
                            "raise",
                            code,
                            exc_tb,
                            done_lock,
                        )
                    )
                    done_lock.acquire()
            return self._trace_callback

        try:
            if (
                event in ("line", "opcode")
                and self.is_current_thread_interrupt_pending()
            ):
                # Keep tracing installed, but let pending calls reach user code.
                return self._trace_callback
            if event == "call":
                self._refresh_owned_frames(frame)
                return self._handle_call(frame)

            # Fast path: skip internal debugpy code
            co_filename = frame.f_code.co_filename
            if co_filename and "debugpy" in co_filename:
                from debugpy.server.tracing import is_internal_python_frame
                if is_internal_python_frame(frame):
                    return None

            self._refresh_owned_frames(frame)
            if self._tracer.is_trace_excluded(co_filename):
                if event == "line":
                    self._tracer._trace_control_line(frame)
                elif event == "return":
                    self._handle_return(
                        frame, arg, exception_unwind=_exception_offset == frame.f_lasti
                    )
                elif event == "exception" and pycompat.is_yield_instruction(
                    frame.f_code, frame.f_lasti
                ):
                    return partial(self._trace_callback, _exception_offset=frame.f_lasti)
                # Preserve owner-thread callbacks for pause and active-frame reactivation.
                return self._trace_callback

            if event == "line":
                callback = self._handle_line(frame)
                # CPython 3.13 can lose opcode activation set during CALL.
                if frame.f_trace_opcodes:
                    frame.f_trace_opcodes = self._tracer._needs_instruction_events(frame.f_code)
                return callback
            elif event == "opcode":
                tracer = self._tracer
                if tracer._needs_instruction_events(frame.f_code):
                    tracer._trace_line(
                        frame.f_code, frame.f_lineno,
                        python_frame=frame, instruction=True,
                    )
                frame.f_trace_opcodes = tracer._needs_instruction_events(frame.f_code)
                return self._trace_callback
            elif event == "return":
                self._handle_return(
                    frame, arg, exception_unwind=_exception_offset == frame.f_lasti
                )
                return self._trace_callback
            elif event == "exception":
                assert isinstance(arg, tuple)
                self._handle_exception(frame, arg)
                if pycompat.is_yield_instruction(frame.f_code, frame.f_lasti):
                    # An exception injected into a suspended generator can unwind
                    # at the yield itself. Remember it only for this frame's next
                    # event: a line/opcode means execution continued, and a yield
                    # at a different offset can be inside a same-line handler.
                    # The frame owns this callback; we retain neither the frame nor
                    # the exception, and nested calls/other threads cannot erase it.
                    return partial(self._trace_callback, _exception_offset=frame.f_lasti)
                return self._trace_callback
            return self._trace_callback
        except RecursionError:
            return self._trace_callback

    def _handle_call(self, frame: FrameType):
        """Handle 'call' event — equivalent of sys.monitoring PY_START."""
        tracer = self._tracer
        if FunctionBreakpoint._all:
            info = tracer._code_tracing_info(frame.f_code)
            if info.function_breakpoints and not (info.internal or info.excluded):
                tracer._check_function_breakpoints(frame, info.function_breakpoints)
        if self._needs_frame_tracing(frame):
            self._update_opcode_tracing(frame)
            return self._trace_callback
        frame.f_trace = None
        return None

    def _needs_frame_tracing(self, frame: FrameType) -> bool:
        tracer = self._tracer
        if self._sys.is_finalizing():
            return False
        gil_enabled = pycompat.is_gil_enabled()
        active = bool(tracer._steps) or tracer._has_control_line_work()
        raises = tracer._exception_handler.needs_raise_events
        if not (active or raises or Breakpoint._all or not gil_enabled):
            return False

        code = frame.f_code
        info = tracer._code_tracing_info(code)
        if info.internal:
            return False
        if active or info.line_breakpoints:
            # Keep locally tracing breakpointed frames when excluded, so a
            # live trace-pattern update can reactivate them on their owner.
            return True
        if Breakpoint._all and "__jinja_template__" in frame.f_globals:
            return True
        # Do not trace idle third-party frames merely for exception handling.
        # A local trace can corrupt class cells on older CPython versions.
        return not is_site_packages_filename(code.co_filename) and (
            not gil_enabled or (raises and not is_stdlib_code(code))
        )

    def _handle_line(self, frame: FrameType):
        """Handle 'line' event — equivalent of sys.monitoring LINE.

        Calls the Tracer's _trace_line method, which contains the shared
        breakpoint checking, step completion, and suspension logic.
        """
        # _trace_line expects (code, line_number) as monitoring provides.
        # It uses inspect.currentframe().f_back to get the actual frame
        # when it needs it (for breakpoint checking, etc.).
        # For settrace, we have the frame directly, so we temporarily
        # push it so _trace_line can find it.
        #
        # However, _trace_line was written for sys.monitoring where the
        # frame is obtained via inspect.currentframe().f_back. In the
        # settrace path, the frame IS the argument. To avoid rewriting
        # _trace_line, we call it and let it get the frame from the stack.
        # Since settrace fires in the traced frame's context,
        # inspect.currentframe() in _trace_line will return the _trace_line
        # frame, and .f_back will be _handle_line, and .f_back.f_back will
        # be the settrace dispatch, so we need a different approach.
        #
        # Instead, we duplicate the essential logic from _trace_line here,
        # calling into the shared helpers.
        tracer = self._tracer
        thread = tracer._this_thread()
        if thread is None or not thread.is_traced:
            return self._trace_callback

        # Fast-path: skip frozen modules and stdlib files when there's nothing to do.
        # Active/suspended frames can still carry a local callback across a
        # debugger state change. Avoid doing line-level work in idle stdlib code.
        # Avoid Source(co_filename).resolve() and _cvar acquisition for the common
        # case where stdlib lines have no active pause/step/breakpoint concern.
        co_filename = frame.f_code.co_filename
        if co_filename.startswith("<") and co_filename.endswith(">"):
            if is_internal_python_filename(co_filename):
                # Frozen module — sys.monitoring never fires LINE events here; always skip.
                return self._trace_callback
        elif (
            not tracer._pause_requested
            and not tracer._breakpoint_requested
            and not tracer._step_manager.has_step(thread)
            and is_stdlib_filename(co_filename)
            and not (
                tracer._matches_console_script_entry(thread, frame)
                and tracer._entry_requested()
            )
        ):
            # Stdlib file — skip during normal execution. This means:
            # - Timer threads, import machinery, etc. are NOT suspended when a
            #   user-code breakpoint stops other threads (_stopped_by is not None).
            # - Threads in stdlib code continue running; they are only suspended
            #   when they first reach user code (where the _stopped_by check below fires).
            # - Step completion for stdlib is handled by _handle_return tracking.
            return self._trace_callback

        # Fast-path: skip site-packages lines when there are no breakpoints there.
        # _handle_call already returns None for such frames, but module-level code
        # runs via the global trace (no call event), so we need this fallback too.
        if (
            not tracer._pause_requested
            and not tracer._breakpoint_requested
            and not Breakpoint._any_site_packages_bps
            and tracer._stopped_by is None
            and not tracer._stop_coordinator.has_pending_wait()
            and is_site_packages_filename(co_filename)
            and not tracer._step_manager.has_step(thread)
            and not (
                tracer._matches_console_script_entry(thread, frame)
                and tracer._entry_requested()
            )
        ):
            return self._trace_callback

        code = frame.f_code
        line_number = frame.f_lineno

        # Check if this thread should suspend (another thread hit a breakpoint)
        if (
            tracer._stopped_by is not None
            or tracer._stop_coordinator.has_pending_wait()
        ):
            tracer._suspend_this_thread(frame)

        pending_stop_reason = None
        pending_stop_breakpoints = ()
        pending_stop_frame = None
        pending_stop_all_threads = None
        pending_manual_breakpoint = False
        pending_completed_step = None
        pending_logpoint_messages = []
        pending_condition_errors: list[ConditionError] = []
        arm_column = False
        template_location = frameworks.breakpoint_location(frame, line_number)
        breakpoint_line = (
            line_number if template_location is None else template_location[1]
        )

        with drain_tracing_callbacks(), _cvar:
            # Check for pause request
            if tracer._pause_requested:
                if not is_internal_python_frame(frame) and not is_stdlib_frame(frame):
                    tracer._pause_requested = False
                    pending_stop_reason = "pause"
                    pending_stop_frame = frame
                    pending_stop_all_threads = True

            # Check for API breakpoint request
            if tracer._breakpoint_requested and pending_stop_reason is None:
                if not is_internal_python_frame(frame) and not is_stdlib_frame(frame):
                    pending_stop_reason = "breakpoint"
                    pending_stop_frame = frame
                    pending_manual_breakpoint = True
                    tracer._breakpoint_requested = False

            # Check stepping
            is_stepping = tracer._step_manager.has_step(thread)
            if is_stepping and pending_stop_reason is None:
                candidate_step = tracer._step_manager.get_step(thread)
                if tracer._step_manager.check_step_completion(
                    thread, frame, template_location, consume=False
                ):
                    pending_stop_reason = "step"
                    pending_stop_frame = frame
                    pending_completed_step = candidate_step

            # Check line breakpoints
            source = (
                (tracer._code_tracing_info(code).source or Source(code.co_filename))
                if template_location is None else template_location[0]
            )
            bps = (
                Breakpoint.at(source, breakpoint_line)
                if breakpoint_line is not None else []
            )
            if not frame.f_trace_opcodes and bps:
                arm_column = any(
                    bp.column is not None and bp.verified and bp.is_enabled for bp in bps
                )
            bps = [bp for bp in bps if bp.matches_event(frame, False)]
            if template_location is not None:
                bps = [bp for bp in bps if bp.verified]

            if bps:
                frame_line = (
                    breakpoint_line if template_location is not None else frame.f_lineno
                )
                stop_bps = Breakpoint.evaluate_hits_locked(
                    bps,
                    frame,
                    source,
                    frame_line,
                    breakpoint_line,
                    pending_logpoint_messages,
                    pending_condition_errors,
                )
                # A satisfied stopping breakpoint takes precedence over a
                # step that completed on the same line, so the stop is
                # reported as a breakpoint hit (with hitBreakpointIds)
                # rather than a step. Pause and manual breakpoint()
                # stops keep their higher priority.
                if stop_bps and pending_stop_reason in (None, "step"):
                    pending_stop_reason = "breakpoint"
                    pending_stop_breakpoints = tuple(stop_bps)
                    pending_stop_frame = frame

            # stopOnEntry check
            if pending_stop_reason is None and not bps:
                from debugpy.server import api

                if (
                    not tracer._stop_on_entry_realized
                    and api._config.get("stopOnEntry", False)
                    and tracer._stopped_by is None
                    and tracer._is_entry_frame(thread, frame, exclude_stdlib=False)
                ):
                    tracer._stop_on_entry_realized = True
                    pending_stop_reason = "entry"
                    pending_stop_frame = frame

        # A late column breakpoint may be in a caller the adapter could not walk.
        if arm_column:
            self._update_opcode_tracing(frame, enabled=True)

        condition_description = tracer._publish_condition_errors(pending_condition_errors)
        # Send logpoint output OUTSIDE the lock to avoid
        # deadlock with the message channel's locks.
        if pending_logpoint_messages:
            adapter = tracer.adapter
            channel = None if adapter is None else adapter.channel
            if channel is not None:
                for bp, message, bp_line, bp_source in pending_logpoint_messages:
                    client_source, client_line = bp.resolve_output_location(
                        adapter, bp_source, bp_line
                    )
                    channel.send_event(
                        "output",
                        {
                            "category": "stdout",
                            "output": message,
                            "line": client_line,
                            "source": client_source,
                        },
                    )

        if pending_stop_reason is not None:
            previous_frames = len(thread.synthetic_frames)
            if pending_stop_reason == "breakpoint" and pending_stop_frame is not None:
                from debugpy.server.frameworks import on_breakpoint_hit
                on_breakpoint_hit(thread, pending_stop_frame, pending_stop_breakpoints)
            elif pending_stop_reason == "step" and template_location is not None:
                frameworks.on_step_hit(thread, pending_stop_frame, template_location)
            prepared_frames = thread.synthetic_frames[previous_frames:]

            stop_token = tracer._begin_stop(
                thread,
                pending_stop_reason,
                pending_stop_breakpoints,
                python_frame=pending_stop_frame,
                all_threads=pending_stop_all_threads,
                description=(condition_description if pending_stop_reason == "breakpoint" else None),
                allow_excluded=pending_manual_breakpoint,
                expected_step=pending_completed_step,
            )
            if stop_token is None and prepared_frames:
                tracer._discard_prepared_frames(thread, prepared_frames)
            if pending_stop_frame is not None:
                tracer._suspend_this_thread(pending_stop_frame, stop_token)

        return self._trace_callback

    def _handle_return(
        self, frame: FrameType, retval: object, *, exception_unwind: bool = False
    ):
        """Handle 'return' event — equivalent of sys.monitoring PY_RETURN."""
        tracer = self._tracer
        thread = tracer._this_thread()
        if thread is None or not thread.is_traced:
            return

        from debugpy.server.tracing import is_internal_python_frame

        with _cvar:
            if not tracer._step_manager.has_step(thread):
                return

        # settrace reports both yields and final returns as "return".
        if exception_unwind or not pycompat.is_yield_instruction(
            frame.f_code, frame.f_lasti
        ):
            tracer._step_manager.frame_returned(thread, frame)

        if tracer.is_trace_excluded(frame.f_code.co_filename):
            return

        if is_internal_python_frame(frame):
            return

        code = frame.f_code
        func_name = code.co_name
        if func_name and func_name != "<module>" and func_name != "<lambda>":
            qualname = pycompat.code_qualname(code, frame)
            if qualname and qualname != func_name:
                func_name = qualname
            thread.return_values[func_name] = retval

    def _handle_exception(
        self, frame: FrameType, arg: tuple[type[BaseException], BaseException, TracebackType | None]
    ):
        """Handle 'exception' event — maps to sys.monitoring RAISE.

        settrace's 'exception' event fires with arg=(exc_type, exc_value, traceback).
        We delegate to the exception handler's process_exception method.

        Unlike sys.monitoring which has fine-grained RAISE/RERAISE/PY_UNWIND events,
        settrace fires 'exception' for ALL exceptions including those that will be
        caught. We must be conservative about which exceptions to process.
        """
        tracer = self._tracer
        exc_type, exc_value, exc_tb = arg
        handler = tracer._exception_handler
        if not handler.matches_raise_filter(exc_value):
            return

        # Skip StopIteration with no traceback — these are normal generator
        # exhaustion signals (e.g., from "yield from" or "for" loops), not
        # real exceptions. BDB does the same check in dispatch_exception.
        if exc_type is StopIteration and exc_tb is None:
            return

        # Skip GeneratorExit — normal generator cleanup, not a real exception
        if exc_type is GeneratorExit:
            return

        # Skip exceptions from internal code
        code = frame.f_code
        if is_stdlib_code(code) or tracer._code_tracing_info(code).internal:
            return
        thread = tracer._this_thread()
        if thread is None or not thread.is_traced:
            return

        # In Python 3.10, exc.__traceback__ is None when the settrace 'exception'
        # event fires (the traceback hasn't been attached to the exception object
        # yet, even though exc_tb in the arg tuple is correct). Temporarily attach
        # it so process_exception can find the user frame from the traceback chain.
        # Restore to None afterwards so Python's normal traceback attachment isn't
        # confused (it would prepend another entry if it saw an existing traceback).
        tb_temporarily_attached = False
        if exc_tb is not None and exc_value.__traceback__ is None:
            try:
                exc_value.__traceback__ = exc_tb
                tb_temporarily_attached = True
            except Exception:
                pass
        try:
            handler.process_exception(
                exc_value,
                thread,
                "raise",
                code,
                python_frame=frame,
                event_traceback=exc_tb,
            )
        finally:
            if tb_temporarily_attached:
                try:
                    exc_value.__traceback__ = None
                except Exception:
                    pass
