# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Stepping domain types and step-in target discovery.

Step/StepIn/StepOver/StepOut encode the in-flight step request and its
completion predicate; StepInTarget and get_step_in_targets enumerate the
callable targets on a line for the DAP stepInTargets request. Re-exported from
debugpy.server.tracing.
"""

from __future__ import annotations

import traceback
from types import FrameType
from typing import Literal

from debugpy.common.typing import override
from debugpy.server.tracing._state import _GENERATOR_AND_COROUTINE_FLAGS
from debugpy.server.tracing.step_targets import (
    CallSite,
    StepInTarget,
    get_step_in_targets,  # noqa: F401 - public compatibility re-export
)


class TemplateLocation:
    """An exact executable anchor in a live template invocation.

    Jinja invocations are generated root/block/macro frames. Django invocations
    are rendered node-list bodies, not the short-lived observation hook.
    No synthetic frame or pause-scoped variable reference is retained here.
    """

    def __init__(self, invocation, source, line, *, occurrence=None):
        self.invocation = invocation
        self.source = source
        self.line = line
        self.occurrence = occurrence
        self.offset = invocation.f_lasti


class TemplateStep:
    """Shared logical in/over/out policy, independent of either tracing engine."""

    def __init__(self, kind, origin: TemplateLocation):
        self.kind = kind
        self.origin = origin
        self.returned = False
        self._offset = origin.offset
        self._backedge = False

    def frame_returned(self, frame):
        # Both backends report final returns/unwinds here, never generator yields.
        if frame is self.origin.invocation:
            self.returned = True

    def is_complete(self, python_frame, candidate: TemplateLocation | None):
        origin = self.origin.invocation
        if python_frame is origin:
            offset = python_frame.f_lasti
            self._backedge |= offset < self._offset
            self._offset = offset

        if candidate is not None and candidate.line is None:
            return False

        frame = python_frame if candidate is None else candidate.invocation
        if frame is origin:
            if self.kind == "out":
                return False
            return candidate is not None and (
                candidate.line != self.origin.line
                or self._backedge
                or candidate.occurrence is not self.origin.occurrence
            )

        ancestor = frame
        while ancestor is not None and ancestor is not origin:
            ancestor = ancestor.f_back
        if ancestor is origin:
            return self.kind == "in"
        # A generator can be absent from the stack while suspended. Only final
        # return/unwind authorizes landing in its caller (template or Python).
        return self.returned


class Step:
    step: Literal["in", "out", "over"]

    def __init__(
        self,
        origin: FrameType = None,
        origin_line: int = None,
        granularity: str = "line",
    ):
        self.origin = origin
        self.origin_line = origin_line
        self.single_thread = False
        self.template: TemplateStep | None = None
        self.granularity = granularity
        self.origin_offset = (
            origin.f_lasti if origin is not None and granularity == "instruction" else None
        )
        self.skip_origin_instruction = True

    def origin_advanced(self, frame: FrameType) -> bool:
        if self.granularity == "instruction":
            if self.skip_origin_instruction:
                self.skip_origin_instruction = False
                return frame.f_lasti != self.origin_offset
            return True
        return frame.f_lineno != self.origin_line

    def __repr__(self):
        return f"Step({self.step})"

    def is_complete(self, python_frame: FrameType) -> bool:
        raise ValueError(f"Unknown step type: {self.step}")


class StepIn(Step):
    step = "in"

    def __init__(
        self,
        origin: FrameType = None,
        origin_line: int = None,
        target: StepInTarget | None = None,
        granularity: str = "line",
    ):
        super().__init__(origin, origin_line, granularity)
        self.target = target
        self._selected_frame: FrameType | None = None
        self._origin_returned = False
        self._origin_offset = (
            origin.f_lasti if origin is not None and target is not None else None
        )

    def frame_returned(self, frame: FrameType):
        if frame is self.origin:
            self._origin_returned = True

    def _selected_call(self, stack: list[FrameType]) -> FrameType | None:
        """Match the call chain, not merely the callee's name or source line."""
        for path in (self.target.path, *self.target.alternate_paths):
            selected = self._match_call_path(path, stack)
            if selected is not None:
                return selected
        return None

    def _match_call_path(
        self, path: tuple[CallSite, ...], stack: list[FrameType]
    ) -> FrameType | None:
        if len(stack) <= len(path):
            return None
        stack_index = 0
        for index, site in enumerate(path):
            if index and site.code.co_flags & _GENERATOR_AND_COROUTINE_FLAGS:
                # A Python consumer can sit between the selected expression and
                # its generator, unlike a native consumer such as sum().
                while (
                    stack_index < len(stack)
                    and stack[stack_index].f_code is not site.code
                ):
                    stack_index += 1
            if stack_index >= len(stack):
                return None
            caller = stack[stack_index]
            if caller.f_code is not site.code:
                return None
            at_call = site.contains(caller.f_lasti)
            if index == len(path) - 1:
                at_call |= caller.f_lasti in self.target.resume_offsets
            if not at_call:
                return None
            stack_index += 1
        return stack[stack_index] if stack_index < len(stack) else None

    @override
    def is_complete(self, python_frame: FrameType) -> bool:
        if self.target is None:
            return (
                python_frame is not self.origin
                or self.origin_advanced(python_frame)
            )

        stack = []
        frame = python_frame
        while frame is not None:
            if frame is self._selected_frame:
                return True
            stack.append(frame)
            if frame is self.origin:
                break
            frame = frame.f_back
        else:
            # A suspended coroutine's unrelated event-loop work is not a landing.
            return self._origin_returned or not (
                self.origin.f_code.co_flags & _GENERATOR_AND_COROUTINE_FLAGS
            )

        stack.reverse()
        self._selected_frame = self._selected_call(stack)
        if self._selected_frame is not None:
            return True
        if python_frame is not self.origin:
            return False

        # A skipped branch, native call or exhausted iterator has no Python
        # body to enter. Land back in the caller, never in a sibling call.
        last_offset = max(
            path[0].end_offset - 1
            for path in (self.target.path, *self.target.alternate_paths)
        )
        if len(self.target.path) == 1 and self.target.resume_offsets:
            last_offset = max(last_offset, *self.target.resume_offsets)
        if python_frame.f_lasti > last_offset:
            return python_frame.f_lineno != self.origin_line
        # Source lines can run out of order in multiline calls/comprehensions.
        # Only a backward jump past the starting instruction ends the search.
        return (
            self._origin_offset is not None
            and python_frame.f_lasti <= self._origin_offset
            and python_frame.f_lineno != self.origin_line
        )


class StepOver(Step):
    step = "over"

    def __init__(
        self,
        origin: FrameType = None,
        origin_line: int = None,
        granularity: str = "line",
    ):
        super().__init__(origin, origin_line, granularity)
        self._origin_returned = False

    def frame_returned(self, frame: FrameType):
        if frame is self.origin:
            self._origin_returned = True

    @override
    def is_complete(self, python_frame: FrameType) -> bool:
        for frame, _ in traceback.walk_stack(python_frame):
            if frame is self.origin:
                # Origin is on the stack — only complete if line changed
                return python_frame is self.origin and self.origin_advanced(frame)
        # Origin not on stack — either returned or yielded/suspended
        if self.origin.f_code.co_flags & _GENERATOR_AND_COROUTINE_FLAGS:
            # Only a final return or unwind completes the step; a suspended
            # generator or coroutine may resume on a later line.
            return self._origin_returned
        # Regular function returned — step over is complete
        return True


class StepOut(Step):
    step = "out"

    @override
    def is_complete(self, python_frame: FrameType) -> bool:
        is_complete = True
        for python_frame, _ in traceback.walk_stack(python_frame):
            if python_frame is self.origin:
                is_complete = False
                break
        return is_complete
