# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Tracing domain model — a thin curated facade over topical submodules.

The DAP domain types live in cohesive submodules:

  - ``frames``       — :class:`Source`, :class:`Thread`, :class:`StackFrame`,
                       :class:`SyntheticStackFrame`, and the exception value
                       types :class:`ExceptionBreakMode` / :class:`ExceptionInfo`.
  - ``stepping``     — :class:`Step` / :class:`StepIn` / :class:`StepOver` /
                       :class:`StepOut`, :class:`StepInTarget`, and
                       :func:`get_step_in_targets`.
  - ``breakpoints``  — :class:`Breakpoint`, :class:`FunctionBreakpoint`, and the
                       predicates :class:`Condition` / :class:`HitCondition` /
                       :class:`LogMessage`.

Shared low-level state (the global ``_cvar``, the generator/coroutine code
flags, and the breakpoint-change notification hook) lives in ``_state``.
Frame/file classification predicates live in ``frame_classification``. This
package ``__init__`` re-exports the public names so existing
``from debugpy.server.tracing import X`` imports keep working.
"""

from __future__ import annotations

from debugpy.server.tracing._state import (  # noqa: F401
    _GENERATOR_AND_COROUTINE_FLAGS,
    _cvar,
    _on_breakpoints_changed,
)
from debugpy.server.tracing.frame_classification import (  # noqa: F401
    is_internal_python_frame,
    is_library_frame,
    is_site_packages_frame,
    is_stdlib_frame,
)
from debugpy.server.tracing.frames import (
    ExceptionBreakMode,
    ExceptionInfo,
    Source,
    StackFrame,
    SyntheticStackFrame,
    Thread,
)
from debugpy.server.tracing.stepping import (
    Step,
    StepIn,
    StepInTarget,
    StepOut,
    StepOver,
    get_step_in_targets,
)
from debugpy.server.tracing.breakpoints import (
    Breakpoint,
    Condition,
    FunctionBreakpoint,
    HitCondition,
    LogMessage,
)

__all__ = [
    "Breakpoint",
    "Condition",
    "ExceptionBreakMode",
    "ExceptionInfo",
    "FunctionBreakpoint",
    "HitCondition",
    "LogMessage",
    "Source",
    "StackFrame",
    "Step",
    "StepIn",
    "StepInTarget",
    "StepOut",
    "StepOver",
    "SyntheticStackFrame",
    "Thread",
    "get_step_in_targets",
    "is_internal_python_frame",
    "is_library_frame",
    "is_site_packages_frame",
    "is_stdlib_frame",
]

# sys.monitoring callbacks are defined in a separate submodule to enable tighter
# control over their use of global state; see comment there for details. Imported
# last because tracer pulls the domain types back out of this package.
from debugpy.server.tracing.tracer import tracer  # noqa: E402,F401
