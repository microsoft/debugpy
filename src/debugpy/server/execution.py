# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Request-side execution contract implemented by the resident Tracer."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from types import CodeType
from typing import Literal, Protocol, TYPE_CHECKING

from debugpy.server.errors import DebugpyServerError

if TYPE_CHECKING:
    from debugpy.server.tracing.breakpoints import Condition
    from debugpy.server.tracing.data_breakpoints import (
        DataBreakpoint,
        DataBreakpointScope,
    )
    from debugpy.server.tracing.frames import ExceptionBreakMode, Source


class ExecutionError(DebugpyServerError):
    def __init__(self, message: str, *, invalid: bool = False, silent: bool = False):
        super().__init__(message)
        self.invalid = invalid
        self.silent = silent


@dataclass(frozen=True)
class StepInTargetInfo:
    id: int
    label: str
    source: Source
    line: int | None
    column: int | None
    end_line: int | None
    end_column: int | None


class DebugExecution(Protocol):
    def validate_thread_id(self, thread_id: int) -> None: ...

    def pause(self) -> None: ...

    def resume(
        self, *, before_resume: Callable[[bool], None] | None = None
    ) -> None: ...

    def resume_thread(
        self, thread_id: int, *, before_resume: Callable[[bool], None]
    ) -> None: ...

    def step(
        self,
        thread_id: int,
        kind: Literal["in", "out", "over"],
        *,
        target_id: int | None = None,
        granularity: str = "line",
        single_thread: bool | None = None,
        before_resume: Callable[[], None],
    ) -> None: ...

    def step_in_targets(self, frame_id: int) -> tuple[StepInTargetInfo, ...]: ...

    def goto_location(
        self,
        thread_id: int,
        source: Source,
        line: int,
        finished: Callable[[Exception | None], None],
    ) -> None: ...

    def breakpoint_exclusion_reason(self, source: Source) -> str | None: ...

    def exception_breakpoint_diagnostic(
        self,
        break_mode: ExceptionBreakMode,
        exception_names: Iterable[str] | None,
    ) -> str | None: ...

    @property
    def supports_data_breakpoints(self) -> bool: ...

    def discover_data_breakpoint(
        self,
        frame_id: int,
        name: str,
        *,
        scope: DataBreakpointScope | None = None,
    ) -> tuple[str, DataBreakpointScope]: ...

    def replace_data_breakpoints(
        self, requests: Iterable[DataBreakpoint | str]
    ) -> list[dict[str, object]]: ...

    def source_changed(self, codes: Iterable[CodeType]) -> None: ...

    def source_mappings_changed(self) -> None: ...

    def configure_exception_breakpoints(
        self,
        modes: set[ExceptionBreakMode],
        options: dict[str, ExceptionBreakMode],
        *,
        raised_conditions: tuple[Condition, ...] = (),
    ) -> None: ...
