# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""
Stepping logic extracted from Tracer for better separation of concerns.

This module handles:
- Step initiation (step in, step out, step over)
- Step completion detection
- Step abandonment
"""

from __future__ import annotations

from collections.abc import Iterable
from types import FrameType
from typing import TYPE_CHECKING

from debugpy.server.tracing import (
    Step,
    StepIn,
    StepInTarget,
    StepOut,
    StepOver,
    StackFrame,
    Thread,
    _cvar,
    get_step_in_targets,
    is_internal_python_frame,
    is_library_frame,
)
from debugpy.server.execution import ExecutionError, StepInTargetInfo
from debugpy.server.tracing.decisions import is_step_landing_excluded
from debugpy.server.tracing.stepping import TemplateLocation, TemplateStep

if TYPE_CHECKING:
    from debugpy.server.tracing.tracer import Tracer


class StepManager:
    """
    Manages stepping operations for the debugger.
    
    Extracted from Tracer to improve separation of concerns and reduce
    the size of the main Tracer class.
    """

    def __init__(self, tracer: "Tracer", log):
        self._tracer = tracer
        self.log = log
        
        # Ongoing steps, keyed by thread
        self._steps: dict[Thread, Step] = {}
        self.completed_single_thread_steps: set[Thread] = set()
        
        # Whether stepping resumes all threads or just the stepping thread
        self.stepping_resumes_all_threads: bool = True

    def reset(self):
        """Drop all stepping state and return retained steps for deferred release."""
        with _cvar:
            retired = list(self._steps.values())
            self._steps.clear()
            self.completed_single_thread_steps.clear()
        return retired

    def get_step(self, thread: Thread) -> Step | None:
        """Get the current step for a thread, if any."""
        if not self._steps:
            return None
        with _cvar:
            return self._steps.get(thread)

    def has_step(self, thread: Thread) -> bool:
        """Check if a thread has an active step."""
        if not self._steps:
            return False
        with _cvar:
            return thread in self._steps

    def is_any_thread_stepping(self) -> bool:
        """Check if any thread is currently stepping."""
        with _cvar:
            return len(self._steps) > 0

    def resolve_step_in_target(
        self, thread: Thread, target_id: int
    ) -> tuple[StepInTarget, FrameType]:
        error = None
        entry = None
        target = origin = None
        with _cvar:
            if not self._tracer.is_thread_suspended(thread):
                error = "Thread is not suspended"
            elif (
                thread.current_exception is not None
                and thread.current_exception.is_post_mortem
            ):
                error = "Cannot step into a post-mortem traceback"
            elif (entry := thread.step_in_targets.get(target_id)) is not None:
                frame, target = entry
                origin = frame.python_frame
                if (
                    origin is None
                    or StackFrame.get(frame.id) is not frame
                    or origin.f_lasti != frame.step_in_target_offset
                ):
                    target = None
        if error is not None:
            raise ExecutionError(error)
        if entry is None:
            raise ExecutionError(
                f"Unknown or stale step-in target ID: {target_id}", invalid=True
            )
        if target is None or origin is None:
            raise ExecutionError(f"Stale step-in target ID: {target_id}", invalid=True)
        return target, origin

    def step_in_targets(self, frame_id: int) -> tuple[StepInTargetInfo, ...]:
        with _cvar:
            frame = StackFrame.get(frame_id)
            targets = self._step_in_targets_locked(frame) if frame is not None else None
        if frame is None:
            raise ExecutionError(f'Unknown frame with "frameId":{frame_id}', invalid=True)
        if targets is None:
            raise ExecutionError("Thread is not suspended")
        if not targets:
            return ()
        source = frame.source()
        return tuple(
            StepInTargetInfo(
                target.id, target.label, source, target.line, target.column,
                target.end_line, target.end_column,
            )
            for target in targets
        )

    def _step_in_targets_locked(self, frame: StackFrame) -> list[StepInTarget] | None:
        python_frame = frame.python_frame
        if python_frame is None:
            return []
        thread = frame.thread
        if not self._tracer.is_thread_suspended(thread):
            return None
        if (
            thread.current_exception is not None
            and thread.current_exception.is_post_mortem
        ):
            return []
        live_frame = thread.current_frame
        while live_frame is not None and live_frame is not python_frame:
            live_frame = live_frame.f_back
        if live_frame is None:
            return []
        if frame.step_in_target_offset != python_frame.f_lasti:
            for old_target in frame.step_in_targets or ():
                thread.step_in_targets.pop(old_target.id, None)
            frame.step_in_targets = None
        if frame.step_in_targets is None:
            frame.step_in_targets = get_step_in_targets(python_frame, python_frame.f_lineno)
            frame.step_in_target_offset = python_frame.f_lasti
            for target in frame.step_in_targets:
                thread.step_in_targets[target.id] = (frame, target)
        return frame.step_in_targets

    def remove_step(self, thread: Thread) -> Step | None:
        """Remove and return the step for a thread."""
        with _cvar:
            self.completed_single_thread_steps.discard(thread)
            return self._steps.pop(thread, None)

    def abandon(self, threads: Iterable[int] | None = None):
        """
        Abandon any ongoing steps that are in progress on the specified threads
        (all threads if argument is None). The threads parameter contains DAP thread IDs.
        """
        with _cvar:
            if threads is None:
                self.completed_single_thread_steps.clear()
                while self._steps:
                    thread, step = self._steps.popitem()
                    self.log.info(f"Abandoned {step} on {thread}.")
            else:
                # threads contains DAP thread IDs, need to find matching Thread objects
                thread_ids_to_abandon = set(threads)
                self.completed_single_thread_steps.difference_update(
                    thread for thread in tuple(self.completed_single_thread_steps)
                    if thread.id in thread_ids_to_abandon
                )
                threads_to_remove = [
                    t for t in self._steps.keys() if t.id in thread_ids_to_abandon
                ]
                for thread in threads_to_remove:
                    step = self._steps.pop(thread, None)
                    if step is not None:
                        self.log.info(f"Abandoned {step} on {thread}.")

        # Notify engine outside the lock to avoid deadlocks
        self._tracer._engine.on_execution_state_changed()

    def step_in(
        self,
        thread: Thread,
        target: StepInTarget | None = None,
        origin: FrameType | None = None,
        granularity: str = "line",
        *,
        single_thread: bool | None = None,
    ):
        """Step into the next statement, or a selected call in a suspended frame."""
        self.log.info(f"Step in on {thread}, target={target}.")
        self._tracer._resume_for_step(
            thread,
            StepIn(
                origin=origin,
                origin_line=None if origin is None else origin.f_lineno,
                target=target,
                granularity=granularity,
            ),
            self._resume_all(single_thread),
            single_thread=single_thread,
        )

    def frame_returned(self, thread: Thread, frame: FrameType):
        """Distinguish a returned step origin from a suspended generator."""
        with _cvar:
            step = self._steps.get(thread)
            if isinstance(step, StepOver) or (
                isinstance(step, StepIn) and step.target is not None
            ):
                step.frame_returned(frame)
            if step is not None and step.template is not None:
                step.template.frame_returned(frame)

    def interrupt_targeted_step(self, thread: Thread) -> Step | None:
        with _cvar:
            step = self._steps.get(thread)
            if step is not None and (
                step.template is not None
                or isinstance(step, StepIn) and step.target is not None
            ):
                return self._steps.pop(thread)
            return None

    def step_out(
        self, thread: Thread, granularity: str = "line", *,
        single_thread: bool | None = None,
    ):
        """
        Step out of the current function executed by the specified thread.
        """
        self.log.info(f"Step out on {thread}.")
        self._tracer._resume_for_step(
            thread,
            StepOut(granularity=granularity),
            self._resume_all(single_thread),
            single_thread=single_thread,
        )

    def step_over(
        self, thread: Thread, granularity: str = "line", *,
        single_thread: bool | None = None,
    ):
        """
        Step over the next statement executed by the specified thread.
        """
        self.log.info(f"Step over on {thread}.")
        self._tracer._resume_for_step(
            thread,
            StepOver(granularity=granularity),
            self._resume_all(single_thread),
            single_thread=single_thread,
        )

    def _resume_all(self, single_thread: bool | None) -> bool:
        return self.stepping_resumes_all_threads if single_thread is None else not single_thread

    def _set_step_locked(self, thread: Thread, step: Step):
        """Install a step as part of a tracer-owned state transition."""
        self.completed_single_thread_steps.discard(thread)
        # Capture before resume clears synthetic frames and their variable scopes.
        for frame in getattr(thread, "synthetic_frames", ()):
            location = frame.template_location
            if location is not None:
                step.template = TemplateStep(step.step, location)
                break
        self._steps[thread] = step

    def check_step_completion(
        self,
        thread: Thread,
        python_frame: FrameType,
        template_location=None,
        *,
        instruction: bool = False,
        consume: bool = True,
    ) -> bool:
        """
        Check if the current step for a thread is complete.
        
        Returns True if the step would complete, False otherwise. Completion
        consumes the step unless consume=False defers it until stop publication.
        Takes into account JustMyCode settings and internal frame exclusions.
        """
        with _cvar:
            step = self._steps.get(thread)
            if step is None or step.origin is None:
                return False
            if (step.granularity == "instruction") != instruction:
                return False

            self.log.debug(
                f"Tracing {step} originating from {step.origin} on {thread}."
            )
            
            if isinstance(template_location, tuple):
                template_location = TemplateLocation(
                    python_frame, *template_location
                )
            if step.template is not None:
                if not step.template.is_complete(python_frame, template_location):
                    return False
            elif not step.is_complete(python_frame):
                return False

            # Qualify the exact anchor BEFORE consuming the step. Unmapped
            # generated lines are not user-visible source-level statements.
            if template_location is not None:
                if template_location.line is None:
                    return False
            landing_frame = python_frame
            if template_location is None and step.template is not None:
                # Dynamically generated framework helpers (e.g. Jinja's
                # namedtuple_Token constructor) have "<string>" as their file.
                # Classify their real caller, not that otherwise user-like name.
                while (
                    landing_frame.f_code.co_filename.startswith("<")
                    and landing_frame.f_back is not None
                ):
                    landing_frame = landing_frame.f_back
                module = landing_frame.f_globals.get("__name__", "")
                if module == "jinja2" or module.startswith(
                    ("jinja2.", "django.template.")
                ):
                    return False

            # Step would complete - check exclusions (delegated to the
            # stateless decision helper so the rule is unit-testable).
            if template_location is None:
                from debugpy.server import api
                from debugpy.server.filtering import get_files_filtering

                just_my_code = api._config.get("justMyCode", True)
                is_internal = is_internal_python_frame(landing_frame)
                rule_excluded = (
                    None
                    if is_internal
                    else get_files_filtering().frame_exclude_by_rule(landing_frame)
                )
                is_library = (
                    False
                    if is_internal or rule_excluded is not None or not just_my_code
                    else is_library_frame(landing_frame)
                )
                if is_step_landing_excluded(
                    is_internal_frame=is_internal,
                    is_library_frame=is_library,
                    just_my_code=just_my_code,
                    rule_excluded=rule_excluded,
                ):
                    if is_internal:
                        self.log.debug(
                            f"{step} would complete but frame is internal Python."
                        )
                    elif rule_excluded:
                        self.log.debug(
                            f"{step} would complete but frame is excluded by rules."
                        )
                    else:
                        self.log.debug(
                            f"{step} would complete but JMC is on and we're in library code."
                        )
                    return False

            if consume:
                self.complete_step(thread)
            return True

    def complete_step(self, thread: Thread) -> Step | None:
        """Commit completion with the accepted stop, not a stale candidate."""
        with _cvar:
            step = self._steps.pop(thread, None)
            if step is not None:
                self.log.info(f"{step} finished on thread {thread}.")
                if step.single_thread:
                    self.completed_single_thread_steps.add(thread)
            return step

    def initialize_step_origin(self, thread: Thread, python_frame: FrameType):
        """
        Initialize the origin frame for a step that just began.
        
        This should be called when a thread resumes after being suspended,
        to record the starting point of the step.
        """
        with _cvar:
            step = self._steps.get(thread)
            if step is not None and step.origin is None:
                step.origin = python_frame
                step.origin_line = python_frame.f_lineno
                if step.granularity == "instruction":
                    step.origin_offset = python_frame.f_lasti
