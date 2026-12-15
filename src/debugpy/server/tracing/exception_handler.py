# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""
Exception handling logic extracted from Tracer for better separation of concerns.

This module handles:
- Exception break modes (raised, uncaught, user-uncaught)
- Exception-type-specific break options
- Exception stop deduplication
- SystemExit special handling
"""

from __future__ import annotations

import sys
import threading
import traceback
from types import CodeType, FrameType, TracebackType
from typing import TYPE_CHECKING, Callable, Literal, NamedTuple

from debugpy.common import log
from debugpy.common._real_threading import (
    _real_allocate_lock,
    _real_get_ident,
)
from debugpy.server.tracing import (
    ExceptionBreakMode,
    ExceptionInfo,
    Source,
    Thread,
    is_internal_python_frame,
    pycompat,
)
from debugpy.server.errors import DebugpyServerError
from debugpy.server.tracing.decisions import resolve_exception_break_mode
from debugpy.server.tracing.frame_classification import (
    is_internal_exception_code,
    is_library_frame,
    is_internal_python_filename,
    is_stdlib_code,
)

if TYPE_CHECKING:
    from debugpy.server.tracing.breakpoints import Condition, ConditionError
    from debugpy.server.tracing.tracer import Tracer


class SystemExitSelection(NamedTuple):
    codes: frozenset[int | None]
    ranges: tuple[tuple[int, int], ...]


def parse_break_on_system_exit(value: object) -> SystemExitSelection | None:
    """Parse a launch/attach selection; None preserves legacy filtering."""
    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        log.warning(
            "Invalid breakOnSystemExit: expected an array or null, received {0!r}",
            value,
        )
        return None

    codes: set[int | None] = set()
    ranges: list[tuple[int, int]] = []
    for index, item in enumerate(value):
        if item is None or isinstance(item, int):
            codes.add(item)
        elif isinstance(item, dict):
            range_from = item.get("from", 0)
            range_to = item.get("to", 0)
            if not isinstance(range_from, int) or not isinstance(range_to, int):
                log.warning(
                    "Invalid breakOnSystemExit[{0}] range: 'from' and 'to' must "
                    "be integers, received from={1!r}, to={2!r}",
                    index,
                    range_from,
                    range_to,
                )
                continue
            if range_from > range_to:
                log.warning(
                    "breakOnSystemExit[{0}] range has 'from' > 'to' and matches "
                    "nothing: from={1}, to={2}",
                    index,
                    range_from,
                    range_to,
                )
            ranges.append((range_from, range_to))
        else:
            log.warning(
                "Invalid breakOnSystemExit[{0}]: expected an integer, null, or "
                "range object, received {1!r}",
                index,
                item,
            )

    return SystemExitSelection(frozenset(codes), tuple(ranges))


class UnhandledException(DebugpyServerError):
    """
    Raised when an exception is not handled by any of the registered handlers.
    """

    exception: BaseException
    traceback: TracebackType | None

    def __init__(self, exc: BaseException, tb: TracebackType | None = None):
        self.exception = exc
        self.traceback = tb



class ExceptionHandler:
    """
    Handles exception-related debugging logic.
    
    Extracted from Tracer to improve separation of concerns and reduce
    the size of the main Tracer class.
    """

    # Exception types that are used by Python itself to implement control flow in loops
    # and generators. Reporting these exceptions would be extremely chatty and serve no
    # useful purpose, so they are always ignored unless unhandled.
    CONTROL_FLOW_EXCEPTIONS = (StopIteration, StopAsyncIteration, GeneratorExit)

    # Minimum Python stack headroom required to run exception filtering, DAP
    # publication, JSON encoding, and logging safely on the debuggee thread.
    # Also cap in-thread depth even when sys.getrecursionlimit() is very high
    # to guard against C-stack exhaustion.
    _LOW_HEADROOM_MARGIN = 64
    _MAX_IN_THREAD_EXCEPTION_DEPTH = 512

    def __init__(self, tracer: "Tracer", log):
        self._tracer = tracer
        self.log = log
        self._offload_queue = None
        
        # Exception break modes
        self._exception_break_mode = ExceptionBreakMode.NEVER
        self.break_on_raised_exceptions = False
        self.raised_conditions: tuple[Condition, ...] = ()
        self.break_on_uncaught_exceptions = False
        self.break_on_user_uncaught_exceptions = False
        
        # Exception-type-specific break modes (from exceptionOptions)
        # Maps exception class name -> ExceptionBreakMode
        self._exception_options: dict[str, ExceptionBreakMode] = {}
        self.break_on_system_exit: SystemExitSelection | None = None
        
        # Maximum number of stack frames to include in exception info
        self.max_exception_stack_frames: int | None = None
        
        # Track exception deduplication using object identity.
        # For "raised" mode: stop once per frame/function during propagation.
        # For "uncaught" mode: stop once per exception.
        # We store (exception_object, set_of_code_ids) to handle both cases
        # while avoiding id() reuse bugs.
        self._last_raised_exception: BaseException | None = None
        self._raised_code_ids: set[int] = set()  # code object ids we've stopped in
        self._last_uncaught_exception: BaseException | None = None
        
        # Original excepthooks to restore and chain
        self._old_sys_excepthook: Callable | None = None
        self._old_threading_excepthook: Callable | None = None
        
        # Re-entrancy guard: prevents infinite recursion if debugger code
        # raises an exception during exception handling. Since RAISE is a global
        # sys.monitoring event, it fires for ALL code including debugpy internals.
        self._handling_exception = threading.local()


    @property
    def exception_break_mode(self) -> ExceptionBreakMode:
        return self._exception_break_mode

    @exception_break_mode.setter
    def exception_break_mode(self, mode: ExceptionBreakMode):
        self._exception_break_mode = mode
        self.break_on_raised_exceptions = mode == ExceptionBreakMode.ALWAYS
        self.break_on_uncaught_exceptions = mode == ExceptionBreakMode.UNHANDLED
        self.break_on_user_uncaught_exceptions = (
            mode == ExceptionBreakMode.USER_UNHANDLED
        )

    def set_exception_options(self, options: dict[str, ExceptionBreakMode]):
        """Set exception-type-specific break modes."""
        self._exception_options = options

    def clear_exception_options(self):
        """Clear exception-type-specific break modes."""
        self._exception_options = {}

    @property
    def needs_raise_events(self) -> bool:
        options = self._exception_options
        return (
            self.break_on_raised_exceptions
            or bool(self.raised_conditions)
            or ExceptionBreakMode.ALWAYS in options.values()
        )

    @property
    def needs_uncaught_events(self) -> bool:
        options = self._exception_options.values()
        return (
            self.break_on_uncaught_exceptions
            or self.break_on_user_uncaught_exceptions
            or ExceptionBreakMode.UNHANDLED in options
            or ExceptionBreakMode.USER_UNHANDLED in options
        )

    def matches_raise_filter(self, exc: BaseException) -> bool:
        return bool(self.raised_conditions) or self._matches_unconditional_raise_filter(
            exc
        )

    def _matches_unconditional_raise_filter(self, exc: BaseException) -> bool:
        return self.break_on_raised_exceptions or (
            self._exception_options.get(type(exc).__name__) == ExceptionBreakMode.ALWAYS
        )

    def clear_stopped_exceptions(self):
        """Clear deduplication state."""
        self._last_raised_exception = None
        self._raised_code_ids.clear()
        self._last_uncaught_exception = None

    def install_excepthooks(self):
        """Install sys.excepthook and threading.excepthook handlers."""
        self._old_sys_excepthook = sys.excepthook
        sys.excepthook = self._sys_excepthook

        self._old_threading_excepthook = threading.excepthook
        threading.excepthook = self._threading_excepthook


    def _should_skip_exception_in_internal_code(
        self, exc: BaseException, origin: str, code: CodeType | None
    ) -> bool:
        """
        Check if exception should be skipped because it originated in internal/stdlib code.
        
        For "raised" mode, we only want to stop for raises that happen in user code.
        When sys.monitoring fires RAISE events as an exception propagates through
        user code frames, we check the traceback's innermost frame to determine
        where the exception actually originated.
        """
        if origin not in ("raise", "reraise") or code is None:
            return False

        # Walk the traceback to find the innermost (original raise) frame.
        # If the exception originated in internal/stdlib code, skip it even
        # if we're seeing the RAISE event in a user code frame (propagation).
        tb = getattr(exc, "__traceback__", None)
        if tb is None:
            # No traceback yet — check the current code object
            return is_internal_exception_code(code)
        
        # Find the innermost traceback frame (where the exception was raised)
        innermost_code = None
        for tb_frame, _ in traceback.walk_tb(tb):
            innermost_code = tb_frame.f_code
        
        if innermost_code is not None:
            return is_internal_exception_code(innermost_code)

        return False
    
    def _should_stop_for_exception(
        self,
        exc: BaseException,
        origin: Literal["raise", "reraise", "excepthook"],
        code: CodeType | None,
        *,
        deduplicate_uncaught: bool = True,
        conditional_raise: bool = False,
    ) -> tuple[bool, ExceptionBreakMode | None]:
        """
        Determine if we should stop for this exception.
        
        Returns (should_stop, break_mode).
        
        For "raised" mode: stop once per frame/function as exception propagates.
        Uses object identity (`is`) to avoid id() reuse bugs from Python's
        memory allocator reusing addresses after deallocation.
        """
        code_id = id(code) if code is not None else 0

        # Deduplicate by (exception identity, code object) so we stop once per
        # frame during propagation. Uses object identity (`is`) to avoid id()
        # reuse bugs from Python's allocator reusing addresses after dealloc.
        is_same_raised = (
            exc is self._last_raised_exception
            and code_id in self._raised_code_ids
        )
        is_same_uncaught = deduplicate_uncaught and exc is self._last_uncaught_exception

        # The actual rule is a stateless decision (see decisions.py); we only
        # gather engine state here and delegate.
        return resolve_exception_break_mode(
            origin=origin,
            exception_type_name=type(exc).__name__,
            is_same_raised=is_same_raised,
            is_same_uncaught=is_same_uncaught,
            break_on_raised=self.break_on_raised_exceptions or conditional_raise,
            break_on_uncaught=self.break_on_uncaught_exceptions,
            break_on_user_uncaught=self.break_on_user_uncaught_exceptions,
            exception_options=self._exception_options,
        )

    def _should_ignore_system_exit(self, exc: SystemExit) -> bool:
        """Check if SystemExit should be ignored based on exit code and config."""
        exit_code = getattr(exc, "code", None)
        selection = self.break_on_system_exit
        if selection is not None:
            if exit_code is None:
                return None not in selection.codes
            if not isinstance(exit_code, int):
                return False
            return exit_code not in selection.codes and not any(
                range_from <= exit_code <= range_to
                for range_from, range_to in selection.ranges
            )

        from debugpy.server import api

        break_on_exit_zero = api._config.get("breakOnSystemExitZero", False)
        django = api._config.get("django", False)

        # Determine the exit code
        if exit_code is None:
            exit_code = 0

        self.log.info(
            "SystemExit with code {0}: break_on_system_exit_zero={1}, django={2}",
            exit_code,
            break_on_exit_zero,
            django,
        )

        # Decide whether to ignore this SystemExit
        if not break_on_exit_zero:
            # By default, ignore successful exits
            if exit_code == 0:
                self.log.info("Ignoring SystemExit with code 0 (success)")
                return True
            # Django mode: exit code 3 is also success
            elif django and exit_code == 3:
                self.log.info("Ignoring SystemExit with code 3 (Django success)")
                return True
        else:
            self.log.info(
                "Breaking on SystemExit with code {0} (break_on_system_exit_zero=True)",
                exit_code,
            )

        return False

    def _stop_on_exception(
        self,
        exc: BaseException,
        thread: Thread,
        break_mode: ExceptionBreakMode,
        python_frame: FrameType,
        *,
        traceback_obj: TracebackType | None = None,
        line: int | None = None,
        source_path: str | Source | None = None,
        is_post_mortem: bool = False,
        force_post_mortem: bool = False,
        offloaded: bool = False,
    ) -> bool:
        if source_path is None:
            source_path = python_frame.f_code.co_filename
        trace_path = source_path.path if isinstance(source_path, Source) else Source(source_path).path
        if self._tracer.is_trace_excluded(trace_path):
            return False

        previous = (
            thread.current_exception, thread.current_exception_line,
            thread.current_exception_frame,
        )
        thread.current_exception = ExceptionInfo(
            exc,
            break_mode,
            source_path=source_path,
            traceback=traceback_obj,
            is_post_mortem=is_post_mortem,
            force_post_mortem=force_post_mortem,
        )
        thread.current_exception_line = (
            python_frame.f_lineno if line is None else line
        )
        thread.current_exception_frame = python_frame

        stop_token = self._tracer._begin_stop(
            thread, "exception", python_frame=python_frame, trace_path=trace_path,
        )
        if stop_token is None:
            (
                thread.current_exception, thread.current_exception_line,
                thread.current_exception_frame,
            ) = previous
            return False
        if offloaded:
            self._tracer._suspend_this_thread(
                python_frame, stop_token, thread=thread
            )
        else:
            self._tracer._suspend_this_thread(python_frame, stop_token)
        return True

    def trigger_exception_handler(
        self,
        exc: BaseException,
        traceback_obj: TracebackType,
        *,
        as_uncaught: bool,
    ) -> None:
        """Stop on a saved traceback from an exception that was already caught."""
        if self._tracer.is_dispatching_gui_events():
            return
        thread = self._tracer._this_thread()
        if thread is None or not thread.is_traced:
            return

        previous_tracing_state = (
            self._tracer._engine.suspend_current_thread_tracing()
        )
        try:
            if as_uncaught:
                stop, break_mode = self._should_stop_for_exception(
                    exc,
                    "excepthook",
                    None,
                    deduplicate_uncaught=False,
                )
                if not stop or break_mode is None:
                    return
                if isinstance(exc, SystemExit) and self._should_ignore_system_exit(exc):
                    return
            else:
                break_mode = ExceptionBreakMode.UNHANDLED

            from debugpy.server.filtering import get_files_filtering

            filtering = get_files_filtering()
            selected_frame = None
            selected_line = None
            for tb_frame, tb_lineno in traceback.walk_tb(traceback_obj):
                if is_internal_python_frame(tb_frame) or self._tracer.is_trace_excluded(tb_frame.f_code.co_filename):
                    continue
                if as_uncaught and (
                    is_library_frame(tb_frame)
                    or filtering.is_frame_excluded(tb_frame)
                ):
                    continue
                selected_frame = tb_frame
                selected_line = tb_lineno

            if selected_frame is None:
                self.log.warning(
                    "trigger_exception_handler(): no suitable traceback frame"
                )
                return

            if as_uncaught:
                self._last_uncaught_exception = exc

            self._stop_on_exception(
                exc,
                thread,
                break_mode,
                selected_frame,
                traceback_obj=traceback_obj,
                line=selected_line,
                is_post_mortem=True,
                force_post_mortem=not as_uncaught,
            )
        finally:
            self._tracer._engine.resume_current_thread_tracing(
                previous_tracing_state
            )

    def process_exception(
        self,
        exc: BaseException,
        thread: Thread,
        origin: Literal["raise", "reraise", "excepthook"],
        code: CodeType | None = None,
        *,
        python_frame: FrameType | None = None,
        event_traceback: TracebackType | None = None,
        offloaded: bool = False,
    ):
        """
        Main exception processing logic.
        
        Determines whether to stop for the exception and if so, begins the stop.
        """
        if self._tracer.is_dispatching_gui_events():
            return
        # Handle UnhandledException wrapper
        tb_override = None
        if isinstance(exc, UnhandledException):
            tb_override = exc.traceback
            exc = exc.exception
            origin = "excepthook"

        conditions = self.raised_conditions
        if conditions and (
            origin != "raise" or self._matches_unconditional_raise_filter(exc)
        ):
            conditions = ()
        stop, break_mode = self._should_stop_for_exception(
            exc,
            origin,
            code,
            conditional_raise=bool(conditions),
        )
        if not stop or break_mode is None:
            return
        if isinstance(exc, SystemExit) and (
            exc is self._last_uncaught_exception or self._should_ignore_system_exit(exc)
        ):
            return
        if origin in ("raise", "reraise") and code is not None:
            if self._tracer.is_trace_excluded(code.co_filename):
                return
            if self._should_skip_exception_in_internal_code(exc, origin, code):
                return

        if python_frame is None:
            python_frame = sys._getframe(1).f_back
        try:
            # Find the appropriate frame from traceback
            tb = tb_override
            if tb is None:
                tb = getattr(exc, "__traceback__", None)
            innermost_frame = None
            innermost_line = None
            current_event_frame = None  # Frame matching the RAISE event's code object
            current_event_line = None
            exception_line = None
            if conditions:
                # Propagation adds a traceback entry for the caller. A new
                # raise of a previously caught exception can also have history.
                if event_traceback is not None:
                    tb = event_traceback
                if python_frame is None or python_frame.f_code is not code:
                    return
                if tb is not None:
                    if tb.tb_frame is not python_frame or (
                        tb.tb_next is not None
                        and not pycompat.is_raise_with_history_instruction(
                            python_frame.f_code, tb.tb_lasti
                        )
                    ):
                        return
                    exception_line = tb.tb_lineno
            elif tb is not None:
                for tb_frame, tb_lineno in traceback.walk_tb(tb):
                    if not is_internal_python_frame(tb_frame) and not self._tracer.is_trace_excluded(tb_frame.f_code.co_filename):
                        innermost_frame = tb_frame
                        innermost_line = tb_lineno
                    # Track the frame matching the RAISE event's code object
                    if code is not None and tb_frame.f_code is code:
                        current_event_frame = tb_frame
                        current_event_line = tb_lineno

            framework_handled = False

            if stop:
                # For sys.monitoring "raise" events, use the frame where the
                # RAISE event was fired (current propagation point), not the
                # innermost traceback frame (original raise point).
                if origin in ("raise", "reraise") and current_event_frame is not None:
                    python_frame = current_event_frame
                    exception_line = current_event_line
                elif innermost_frame is not None:
                    python_frame = innermost_frame
                    exception_line = innermost_line

                # Check if a framework handler recognizes this exception
                # (e.g., Django template exceptions).  This must happen
                # BEFORE the library-frame filter because template exceptions
                # originate in library code but should still cause a stop.
                from debugpy.server.frameworks import on_exception

                framework_handled = on_exception(exc, thread, python_frame, tb)

                # Avoid stopping on noisy stdlib/internal exceptions,
                # unless a framework handler already claimed the exception.
                if not framework_handled and (
                    python_frame is None
                    or is_internal_python_frame(python_frame)
                    or is_library_frame(python_frame)
                ):
                    stop = False

                # Check file exclusion rules (skip for framework-handled exceptions
                # since they use synthetic source paths, not the RAISE frame path).
                if stop and not framework_handled and origin in ("raise", "reraise") and code is not None:
                    from debugpy.server.filtering import get_files_filtering
                    filtering = get_files_filtering()
                    event_filename = code.co_filename
                    is_excluded = filtering.is_excluded(event_filename)
                    # Also check the user-code frame from the traceback.
                    # During propagation (especially RERAISE), the event fires
                    # in internal code but python_frame points to the original
                    # raise location which may be excluded.
                    if not is_excluded and python_frame is not None:
                        is_excluded = filtering.is_frame_excluded(python_frame)
                    if is_excluded:
                        self.log.debug(
                            f"Skipping exception stop - frame is excluded: {event_filename}"
                        )
                        stop = False

                # For uncaught exceptions, check if ALL frames are excluded
                if stop and origin == "excepthook":
                    from debugpy.server.filtering import get_files_filtering
                    filtering = get_files_filtering()
                    has_non_excluded_frame = False
                    if tb is not None:
                        for tb_frame, _ in traceback.walk_tb(tb):
                            if (
                                not is_internal_python_frame(tb_frame)
                                and not is_library_frame(tb_frame)
                                and not filtering.is_frame_excluded(tb_frame)
                                and not self._tracer.is_trace_excluded(tb_frame.f_code.co_filename)
                            ):
                                has_non_excluded_frame = True
                                break
                    if not has_non_excluded_frame:
                        self.log.debug(
                            "Skipping uncaught exception stop - all frames are excluded"
                        )
                        stop = False

            if stop and python_frame is not None and conditions:
                errors: list[ConditionError] = []
                with self._tracer._engine.suppress_current_thread_tracing():
                    stop = any(
                        condition.test(python_frame, errors, allow_suspend=False)
                        for condition in conditions
                    )
                    self._tracer._publish_condition_errors(errors)
                stop = stop and conditions is self.raised_conditions

            if stop and python_frame is not None and break_mode is not None:
                previous_tracking = (
                    self._last_raised_exception, self._raised_code_ids,
                    self._last_uncaught_exception,
                )
                # Only an accepted stop consumes this occurrence.
                code_id = id(code) if code is not None else 0
                if origin in ("raise", "reraise"):
                    if exc is not self._last_raised_exception:
                        # New exception — reset the per-frame tracking
                        self._last_raised_exception = exc
                        self._raised_code_ids = {code_id}
                    else:
                        self._raised_code_ids = self._raised_code_ids | {code_id}
                elif origin == "excepthook":
                    self._last_uncaught_exception = exc
                candidate_tracking = (
                    self._last_raised_exception, self._raised_code_ids,
                    self._last_uncaught_exception,
                )

                # Get source path from the frame
                source_path: str | Source = python_frame.f_code.co_filename
                framework_frame = thread.synthetic_frames[-1] if framework_handled else None

                if framework_frame is not None:
                    # Framework created a synthetic frame; use its source
                    # path for the ExceptionInfo.
                    source_path = framework_frame.source()

                if not self._stop_on_exception(
                    exc,
                    thread,
                    break_mode,
                    python_frame,
                    traceback_obj=tb,
                    line=exception_line,
                    source_path=source_path,
                    offloaded=offloaded,
                ):
                    if all(current is candidate for current, candidate in zip(
                        (self._last_raised_exception, self._raised_code_ids,
                         self._last_uncaught_exception), candidate_tracking,
                    )):
                        (self._last_raised_exception, self._raised_code_ids,
                         self._last_uncaught_exception) = previous_tracking
                    if framework_frame is not None:
                        self._tracer._discard_prepared_frames(thread, [framework_frame])
            elif framework_handled:
                self._tracer._discard_prepared_frames(thread, [thread.synthetic_frames[-1]])

        finally:
            del python_frame

    def handle_raise(self, code: CodeType, ip: int, exc: BaseException):
        # Keep the pre-check and low-headroom handoff strictly C/builtin-only
        # (zero Python calls) so a RecursionError delivered with 0 remaining
        # frames can still park this thread and stop on a worker's fresh stack.
        if (
            (exc is self._last_raised_exception and id(code) in self._raised_code_ids)
            or isinstance(exc, self.CONTROL_FLOW_EXCEPTIONS)
            or not (
                self.break_on_raised_exceptions
                or self.raised_conditions
                or self._exception_options
            )
            or getattr(self._handling_exception, "active", False)
            or getattr(
                getattr(self._tracer._engine, "_thread_state", None),
                "suspended",
                False,
            )
            or self._tracer.sys.is_finalizing()
        ):
            return
        offload_queue = self._offload_queue
        if offload_queue is not None:
            limit = self._tracer.sys.getrecursionlimit() - self._LOW_HEADROOM_MARGIN
            if limit > self._MAX_IN_THREAD_EXCEPTION_DEPTH:
                limit = self._MAX_IN_THREAD_EXCEPTION_DEPTH
            frame = self._tracer.sys._getframe(1)
            if limit <= 0:
                low_headroom = True
            else:
                probe = frame
                steps = 0
                while probe is not None and steps < limit:
                    probe = probe.f_back
                    steps += 1
                low_headroom = probe is not None
            if low_headroom:
                done_lock = _real_allocate_lock()
                done_lock.acquire()
                offload_queue.put(
                    (
                        "exception",
                        _real_get_ident(),
                        frame,
                        exc,
                        "raise",
                        code,
                        None,
                        done_lock,
                    )
                )
                done_lock.acquire()
                return
        self._handle_raise(code, exc, "raise")

    def handle_reraise(self, code: CodeType, ip: int, exc: BaseException):
        if (
            (exc is self._last_raised_exception and id(code) in self._raised_code_ids)
            or isinstance(exc, self.CONTROL_FLOW_EXCEPTIONS)
            or not (
                self.break_on_raised_exceptions
                or self.raised_conditions
                or self._exception_options
            )
            or getattr(self._handling_exception, "active", False)
            or getattr(
                getattr(self._tracer._engine, "_thread_state", None),
                "suspended",
                False,
            )
            or self._tracer.sys.is_finalizing()
        ):
            return
        offload_queue = self._offload_queue
        if offload_queue is not None:
            limit = self._tracer.sys.getrecursionlimit() - self._LOW_HEADROOM_MARGIN
            if limit > self._MAX_IN_THREAD_EXCEPTION_DEPTH:
                limit = self._MAX_IN_THREAD_EXCEPTION_DEPTH
            frame = self._tracer.sys._getframe(1)
            if limit <= 0:
                low_headroom = True
            else:
                probe = frame
                steps = 0
                while probe is not None and steps < limit:
                    probe = probe.f_back
                    steps += 1
                low_headroom = probe is not None
            if low_headroom:
                done_lock = _real_allocate_lock()
                done_lock.acquire()
                offload_queue.put(
                    (
                        "exception",
                        _real_get_ident(),
                        frame,
                        exc,
                        "reraise",
                        code,
                        None,
                        done_lock,
                    )
                )
                done_lock.acquire()
                return
        self._handle_raise(code, exc, "reraise")

    def _handle_offloaded_exception(
        self,
        tid: int,
        python_frame: FrameType,
        exc: BaseException,
        origin: Literal["raise", "reraise"],
        code: CodeType,
        event_traceback: TracebackType | None = None,
    ) -> None:
        """Process a low-headroom exception on a worker thread's fresh stack."""
        if (
            self._tracer.sys.is_finalizing()
            or not self.matches_raise_filter(exc)
            or isinstance(exc, self.CONTROL_FLOW_EXCEPTIONS)
            or is_stdlib_code(code)
            or is_internal_python_filename(
                code.co_filename, unresolved_is_internal=False
            )
        ):
            return
        thread = Thread.from_thread_ident(tid)
        if thread is None or not thread.is_traced:
            return
        tb_temporarily_attached = False
        if event_traceback is not None and exc.__traceback__ is None:
            try:
                exc.__traceback__ = event_traceback
                tb_temporarily_attached = True
            except Exception:
                pass
        self._handling_exception.active = True
        try:
            self.process_exception(
                exc,
                thread,
                origin,
                code,
                python_frame=python_frame,
                event_traceback=event_traceback,
                offloaded=True,
            )
        finally:
            self._handling_exception.active = False
            if tb_temporarily_attached:
                try:
                    exc.__traceback__ = None
                except Exception:
                    pass

    def _handle_offloaded_py_unwind(
        self,
        tid: int,
        python_frame: FrameType,
        exc: BaseException,
        code: CodeType,
    ) -> None:
        """Process a low-headroom PY_UNWIND on a worker thread's fresh stack."""
        tracer = self._tracer
        if tracer.sys.is_finalizing():
            return
        if id(code) in tracer._data_breakpoints._index.live_codes:
            tracer._retire_data_frame(python_frame)
        if tracer._step_manager._steps:
            thread = Thread.from_thread_ident(tid)
            if thread is not None and thread.is_traced:
                tracer._step_manager.frame_returned(thread, python_frame)
        if not isinstance(exc, SystemExit) or code.co_name != "<module>":
            return
        parent = python_frame.f_back
        if (
            parent is None
            or "runpy" in parent.f_code.co_filename
            or parent.f_code.co_name == "_run_code"
        ):
            thread = Thread.from_thread_ident(tid)
            if thread is not None and thread.is_traced:
                self._handle_uncaught_system_exit(exc, thread=thread, offloaded=True)

    def _handle_raise(
        self, code: CodeType, exc: BaseException, origin: Literal["raise", "reraise"]
    ) -> None:
        if (
            self._tracer._skip_monitoring_event(code)
            or not self.matches_raise_filter(exc)
            or isinstance(exc, self.CONTROL_FLOW_EXCEPTIONS)
            or getattr(self._handling_exception, "active", False)
            or is_stdlib_code(code)
            or is_internal_python_filename(
                code.co_filename, unresolved_is_internal=False
            )
        ):
            return
        thread = self._tracer._this_thread()
        if thread is None or not thread.is_traced:
            return
        self._handling_exception.active = True
        try:
            self.process_exception(exc, thread, origin, code, python_frame=sys._getframe(2))
        finally:
            self._handling_exception.active = False

    def _sys_excepthook(
        self, exc_type: type, exc: BaseException, tb: TracebackType
    ):
        """Replacement for sys.excepthook."""
        # Unlike tracing callbacks, exception hooks run with tracing enabled.
        engine = self._tracer._engine
        previous_tracing_state = engine.suspend_current_thread_tracing()
        try:
            # Never stall unhandled exception reporting if another thread holds
            # the logging lock (e.g., during slow disk flush).
            with log.nonblocking():
                self.log.info(f"_sys_excepthook called: {exc_type}, {exc}")
                thread = self._tracer._this_thread()
                if thread is None or not thread.is_traced:
                    self.log.info("_sys_excepthook: thread not traced, returning")
                else:
                    self.log.debug(f"sys.excepthook({exc_type}, {exc})")
            if thread is not None and thread.is_traced:
                try:
                    exc.__traceback__ = tb
                except Exception:
                    pass
                self.process_exception(exc, thread, "excepthook")
        finally:
            engine.resume_current_thread_tracing(previous_tracing_state)
        if self._old_sys_excepthook is not None:
            return self._old_sys_excepthook(exc_type, exc, tb)

    def _threading_excepthook(self, args):
        """Replacement for threading.excepthook."""
        engine = self._tracer._engine
        previous_tracing_state = engine.suspend_current_thread_tracing()
        try:
            with log.nonblocking():
                thread = self._tracer._this_thread()
                if thread is not None and thread.is_traced:
                    self.log.debug(
                        f"threading.excepthook({args.exc_type}, {args.exc_value})"
                    )
            if thread is not None and thread.is_traced:
                exc = args.exc_value
                try:
                    exc.__traceback__ = args.exc_traceback
                except Exception:
                    pass
                self.process_exception(exc, thread, "excepthook")
        finally:
            engine.resume_current_thread_tracing(previous_tracing_state)
        if self._old_threading_excepthook is not None:
            return self._old_threading_excepthook(args)

    def handle_py_unwind(self, code: CodeType, ip: int, exc: BaseException):
        tracer = self._tracer
        stepping = bool(tracer._step_manager._steps)
        tracks_data = id(code) in tracer._data_breakpoints._index.live_codes
        is_module_exit = isinstance(exc, SystemExit) and code.co_name == "<module>"
        if not stepping and not tracks_data and not is_module_exit:
            return
        if (
            getattr(
                getattr(tracer._engine, "_thread_state", None),
                "suspended",
                False,
            )
            or tracer.sys.is_finalizing()
        ):
            return
        offload_queue = self._offload_queue
        if offload_queue is not None:
            limit = tracer.sys.getrecursionlimit() - self._LOW_HEADROOM_MARGIN
            if limit > self._MAX_IN_THREAD_EXCEPTION_DEPTH:
                limit = self._MAX_IN_THREAD_EXCEPTION_DEPTH
            frame = tracer.sys._getframe(1)
            if limit <= 0:
                low_headroom = True
            else:
                probe = frame
                steps = 0
                while probe is not None and steps < limit:
                    probe = probe.f_back
                    steps += 1
                low_headroom = probe is not None
            if low_headroom:
                done_lock = _real_allocate_lock()
                done_lock.acquire()
                offload_queue.put(
                    (
                        "py_unwind",
                        _real_get_ident(),
                        frame,
                        exc,
                        code,
                        done_lock,
                    )
                )
                done_lock.acquire()
                return
        try:
            if tracer._skip_monitoring_event(code):
                return

            frame = tracer.sys._getframe(1)
            if tracks_data:
                tracer._retire_data_frame(frame)
            if stepping:
                thread = tracer._this_thread()
                if thread is not None and thread.is_traced:
                    tracer._step_manager.frame_returned(thread, frame)
            if not is_module_exit:
                return
            parent = frame.f_back
            if (
                parent is None
                or "runpy" in parent.f_code.co_filename
                or parent.f_code.co_name == "_run_code"
            ):
                self._handle_uncaught_system_exit(exc)
        except RecursionError:
            return

    def _handle_uncaught_system_exit(
        self,
        exc: SystemExit,
        *,
        thread: Thread | None = None,
        offloaded: bool = False,
    ) -> None:
        # CPython bypasses sys.excepthook for SystemExit. At entry-point unwind
        # its traceback already identifies the raise, even with RAISE disabled.
        stop, mode = self._should_stop_for_exception(exc, "excepthook", None)
        if not stop or mode is None or self._should_ignore_system_exit(exc):
            return
        if thread is None:
            thread = self._tracer._this_thread()
        if thread is None or not thread.is_traced:
            return
        if self._tracer.has_active_evaluation_scope(thread):
            return

        from debugpy.server.filtering import get_files_filtering

        filtering = get_files_filtering()
        tb = exc.__traceback__
        selected = None
        for frame, line in traceback.walk_tb(tb):
            if (
                not is_internal_python_frame(frame)
                and not is_library_frame(frame)
                and not filtering.is_frame_excluded(frame)
                and not self._tracer.is_trace_excluded(frame.f_code.co_filename)
            ):
                selected = frame, line
        if selected is not None and self._stop_on_exception(
            exc,
            thread,
            mode,
            selected[0],
            traceback_obj=tb,
            line=selected[1],
            offloaded=offloaded,
        ):
            self._last_uncaught_exception = exc
