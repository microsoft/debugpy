# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Pure tracing decision logic, free of process or engine state.

The tracer, step manager, and exception handler are process-global singletons
wired to a live `sys.monitoring` / `sys.settrace` engine, so their decision
logic could previously only be exercised through full debug sessions. The
functions here are the stateless core of those decisions: they take plain values
(booleans, names, enums) and return a verdict, with no dependency on a running
debuggee, the engine, or any singleton. This makes the decision rules directly
unit-testable, and keeps the singletons as thin wrappers that gather state and
delegate here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from debugpy.server.tracing.frames import ExceptionBreakMode


def is_frame_filtered_out(
    *,
    is_internal_frame: bool,
    is_library_frame: bool,
    just_my_code: bool,
    rule_excluded: bool | None = None,
) -> bool:
    """Whether a frame is excluded by internal, rules, or justMyCode filtering.

    Internal Python/debugger frames are always excluded. Otherwise an explicit
    rule verdict (True to exclude, False to include) overrides justMyCode; when
    no rule matched (None), library frames are excluded iff justMyCode is on.
    """
    if is_internal_frame:
        return True
    if rule_excluded is not None:
        return rule_excluded
    return just_my_code and is_library_frame


def is_step_landing_excluded(
    *,
    is_internal_frame: bool,
    is_library_frame: bool,
    just_my_code: bool,
    rule_excluded: bool | None = None,
) -> bool:
    """Whether a step that would otherwise complete must keep going.

    A step never lands on internal Python frames (frozen modules, debugpy's own
    code). Explicit rules override justMyCode; when no rule matches and
    justMyCode is enabled, steps skip library frames (stdlib / site-packages).
    Returns True if the landing frame is excluded and the step should continue.
    """
    return is_frame_filtered_out(
        is_internal_frame=is_internal_frame,
        is_library_frame=is_library_frame,
        just_my_code=just_my_code,
        rule_excluded=rule_excluded,
    )


def resolve_exception_break_mode(
    *,
    origin: Literal["raise", "reraise", "excepthook"],
    exception_type_name: str,
    is_same_raised: bool,
    is_same_uncaught: bool,
    break_on_raised: bool,
    break_on_uncaught: bool,
    break_on_user_uncaught: bool,
    exception_options: Mapping[str, ExceptionBreakMode],
) -> tuple[bool, ExceptionBreakMode | None]:
    """Decide whether to stop for an exception, and in which break mode.

    Mirrors the DAP exception-breakpoint semantics:

    - Global filters: ``break_on_raised`` stops on every raise/reraise (mode
      ALWAYS); ``break_on_uncaught`` / ``break_on_user_uncaught`` stop at the
      excepthook (mode UNHANDLED / USER_UNHANDLED).
    - ``is_same_raised`` / ``is_same_uncaught`` deduplicate repeated stops for
      the same exception as it propagates (computed by the caller from engine
      state using object identity).
    - ``exception_options`` maps an exception type name to a per-type break mode
      that applies when no global filter already triggered a stop.

    Returns ``(should_stop, break_mode)``; ``break_mode`` is None when not
    stopping.
    """
    stop = False
    break_mode: ExceptionBreakMode | None = None

    # Global filters first.
    if origin in ("raise", "reraise") and break_on_raised:
        if not is_same_raised:
            break_mode = ExceptionBreakMode.ALWAYS
            stop = True
    elif origin == "excepthook":
        if not is_same_uncaught:
            if break_on_uncaught:
                break_mode = ExceptionBreakMode.UNHANDLED
                stop = True
            elif break_on_user_uncaught:
                break_mode = ExceptionBreakMode.USER_UNHANDLED
                stop = True

    # Exception-type-specific options override only if no global filter stopped.
    if not stop and exception_options:
        if exception_type_name in exception_options:
            type_break_mode = exception_options[exception_type_name]
            if type_break_mode == ExceptionBreakMode.ALWAYS:
                if origin in ("raise", "reraise") and not is_same_raised:
                    break_mode = type_break_mode
                    stop = True
            elif type_break_mode == ExceptionBreakMode.UNHANDLED:
                if origin == "excepthook" and not is_same_uncaught:
                    break_mode = type_break_mode
                    stop = True
            elif type_break_mode == ExceptionBreakMode.USER_UNHANDLED:
                if origin == "excepthook" and not is_same_uncaught:
                    break_mode = type_break_mode
                    stop = True

    return stop, break_mode
