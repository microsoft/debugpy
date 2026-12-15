# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Target IDs belong to a suspended frame, not an index in a thread-wide list."""

from types import SimpleNamespace

import pytest

from debugpy.server.adapters import _execution
from debugpy.server.tracing import (
    ExceptionBreakMode,
    ExceptionInfo,
    StackFrame,
    StepInTarget,
    Thread,
    step_manager,
    tracer as global_tracer,
)
from tests.tests._frames import fake_frame


class Request(dict):
    def __call__(self, name, type=None, optional=False):
        return self.get(name, () if optional else None)

    def isnt_valid(self, message):
        return ValueError(message)

    def cant_handle(self, message):
        return ValueError(message)

    def respond(self, body):
        self.response = body


@pytest.fixture
def stopped(monkeypatch):
    caller = fake_frame(lineno=20)
    top = fake_frame(lineno=10, f_back=caller)
    caller.f_lasti = top.f_lasti = 0
    thread = SimpleNamespace(
        id=1, current_frame=top, current_exception=None, step_in_targets={}
    )
    monkeypatch.setattr(Thread, "_all", {1: thread})
    monkeypatch.setattr(StackFrame, "_all", {})
    frames = [StackFrame(thread, frame) for frame in (top, caller)]
    steps = []
    allowed_threads = set()
    handler = _execution._ExecutionControlHandlers()
    execution = handler._execution = type(global_tracer)()
    execution._stop_coordinator.stopped_by = thread
    execution._stop_coordinator.threads_allowed_to_run = allowed_threads
    monkeypatch.setattr(
        execution, "is_thread_suspended", lambda thread: (
            execution._stopped_by is not None
            and thread.current_frame is not None
            and thread.id not in allowed_threads
        ),
    )
    monkeypatch.setattr(
        execution, "step_in", lambda thread, **kwargs: steps.append((thread, kwargs))
    )

    def targets(frame, line):
        return [StepInTarget(id=-line, label="selected()", line=line)]

    monkeypatch.setattr(step_manager, "get_step_in_targets", targets)
    return handler, thread, frames, steps


def test_repeated_target_query_reuses_ids_and_discovery(stopped, monkeypatch):
    handler, thread, frames, steps = stopped
    request = Request(frameId=frames[0].id)
    response = handler.stepInTargets_request(request)
    monkeypatch.setattr(
        step_manager, "get_step_in_targets", lambda *args: pytest.fail("rediscovered")
    )
    assert handler.stepInTargets_request(request) == response
    assert len(thread.step_in_targets) == 1


@pytest.mark.parametrize("selected_frame", [0, 1])
def test_querying_other_frame_preserves_original_target(stopped, selected_frame):
    handler, thread, frames, steps = stopped
    ids = [
        handler.stepInTargets_request(Request(frameId=frame.id))["targets"][0]["id"]
        for frame in frames
    ]
    assert ids[0] != ids[1]
    handler.stepIn_request(Request(threadId=1, targetId=ids[selected_frame]))
    assert steps[0][1]["origin"] is frames[selected_frame].python_frame
    assert steps[0][1]["target"].id == ids[selected_frame]


def test_invalid_target_does_not_resume_or_fall_back(stopped):
    handler, thread, frames, steps = stopped
    with pytest.raises(ValueError, match="Unknown or stale"):
        handler.stepIn_request(Request(threadId=1, targetId=999))
    assert not steps


def test_invalidation_discards_ids_and_frame_references(stopped):
    handler, thread, frames, steps = stopped
    target = handler.stepInTargets_request(Request(frameId=frames[0].id))["targets"][0]
    StackFrame.invalidate(thread)
    assert thread.step_in_targets == {}
    assert frames[0].python_frame is None
    assert frames[0].step_in_targets is None
    with pytest.raises(ValueError, match="Unknown or stale"):
        handler.stepIn_request(Request(threadId=1, targetId=target["id"]))
    assert not steps


@pytest.mark.parametrize("snapshots_only", [False, True])
def test_partial_invalidation_preserves_retained_targets(
    stopped, monkeypatch, snapshots_only
):
    handler, thread, frames, steps = stopped
    active = frames[0]
    retired = StackFrame(thread, frames[1].python_frame, live_snapshot=True)
    retained = StackFrame(thread, active.python_frame, live_snapshot=True)
    target_ids = iter((101, 102, 103))
    monkeypatch.setattr(
        step_manager,
        "get_step_in_targets",
        lambda frame, line: [
            StepInTarget(id=next(target_ids), label="selected()", line=line)
        ],
    )
    responses = [
        handler.stepInTargets_request(Request(frameId=frame.id))
        for frame in (active, retired, retained)
    ]
    active_id, retired_id, retained_id = [
        response["targets"][0]["id"] for response in responses
    ]
    keep = (retained,) if snapshots_only else (active, retained)
    StackFrame.invalidate(thread, keep=keep, snapshots_only=snapshots_only)

    assert set(thread.step_in_targets) == {active_id, retained_id}
    assert StackFrame.get(retired.id) is None
    assert retired.python_frame is None
    assert retired.step_in_targets is None
    assert retired.step_in_target_offset is None
    with pytest.raises(ValueError, match="Unknown or stale"):
        handler.stepIn_request(Request(threadId=1, targetId=retired_id))
    assert not steps

    monkeypatch.setattr(
        step_manager, "get_step_in_targets", lambda *args: pytest.fail("rediscovered")
    )
    for frame, response in ((active, responses[0]), (retained, responses[2])):
        assert handler.stepInTargets_request(Request(frameId=frame.id)) == response
        handler.stepIn_request(
            Request(threadId=1, targetId=response["targets"][0]["id"])
        )
        assert steps[-1][1]["origin"] is frame.python_frame

    StackFrame.invalidate(thread)
    assert not thread.step_in_targets
    assert not StackFrame._all


def test_moving_instruction_pointer_invalidates_previous_targets(stopped):
    handler, thread, frames, steps = stopped
    request = Request(frameId=frames[0].id)
    target = handler.stepInTargets_request(request)["targets"][0]
    frames[0].python_frame.f_lasti = 20
    frames[0].python_frame.f_lineno = 11
    with pytest.raises(ValueError, match="Stale"):
        handler.stepIn_request(Request(threadId=1, targetId=target["id"]))
    replacement = handler.stepInTargets_request(request)["targets"][0]
    assert replacement["id"] != target["id"]
    assert target["id"] not in thread.step_in_targets
    assert not steps


@pytest.mark.parametrize("selective_resume", [False, True])
def test_resume_rejects_ids_even_before_suspension_cleanup(stopped, selective_resume):
    handler, thread, frames, steps = stopped
    target = handler.stepInTargets_request(Request(frameId=frames[0].id))["targets"][0]
    if selective_resume:
        handler._execution._stop_coordinator.threads_allowed_to_run.add(thread.id)
    else:
        handler._execution._stop_coordinator.stopped_by = None
    with pytest.raises(ValueError, match="not suspended"):
        handler.stepIn_request(Request(threadId=1, targetId=target["id"]))
    with pytest.raises(ValueError, match="not suspended"):
        handler.stepInTargets_request(Request(frameId=frames[0].id))
    assert not steps


def test_target_from_another_thread_is_rejected(stopped, monkeypatch):
    handler, thread, frames, steps = stopped
    target = handler.stepInTargets_request(Request(frameId=frames[0].id))["targets"][0]
    other = SimpleNamespace(
        id=2, current_frame=fake_frame(), current_exception=None, step_in_targets={}
    )
    monkeypatch.setitem(Thread._all, 2, other)
    with pytest.raises(ValueError, match="Unknown or stale"):
        handler.stepIn_request(Request(threadId=2, targetId=target["id"]))
    assert not steps


def test_post_mortem_frame_has_no_step_targets(stopped):
    handler, thread, frames, steps = stopped
    expired = StackFrame(thread, fake_frame())
    assert handler.stepInTargets_request(Request(frameId=expired.id)) == {"targets": []}
    assert not thread.step_in_targets


@pytest.mark.parametrize("selected_frame", [0, 1])
@pytest.mark.parametrize("cached", [False, True])
def test_post_mortem_current_stack_has_no_targets(
    stopped, monkeypatch, selected_frame, cached
):
    handler, thread, frames, steps = stopped
    request = Request(frameId=frames[selected_frame].id)
    if cached:
        handler.stepInTargets_request(request)
    thread.current_exception = ExceptionInfo(
        ValueError(), ExceptionBreakMode.UNHANDLED, is_post_mortem=True
    )
    monkeypatch.setattr(
        step_manager,
        "get_step_in_targets",
        lambda *args: pytest.fail("discovered calls in a post-mortem traceback"),
    )
    assert handler.stepInTargets_request(request) == {"targets": []}
    assert not steps


def test_post_mortem_stop_rejects_cached_target_without_resuming(stopped):
    handler, thread, frames, steps = stopped
    target = handler.stepInTargets_request(Request(frameId=frames[0].id))["targets"][0]
    thread.current_exception = ExceptionInfo(
        ValueError(), ExceptionBreakMode.UNHANDLED, is_post_mortem=True
    )
    with pytest.raises(ValueError, match="post-mortem"):
        handler.stepIn_request(Request(threadId=1, targetId=target["id"]))
    assert not steps


@pytest.mark.parametrize("break_mode", list(ExceptionBreakMode))
def test_live_exception_stop_still_supports_targets(stopped, break_mode):
    handler, thread, frames, steps = stopped
    thread.current_exception = ExceptionInfo(ValueError(), break_mode)
    target = handler.stepInTargets_request(Request(frameId=frames[0].id))["targets"][0]
    handler.stepIn_request(Request(threadId=1, targetId=target["id"]))
    assert steps[0][1]["origin"] is frames[0].python_frame


@pytest.mark.parametrize("post_mortem", [False, True])
def test_step_in_without_target_preserves_ordinary_step(stopped, post_mortem):
    handler, thread, frames, steps = stopped
    if post_mortem:
        thread.current_exception = ExceptionInfo(
            ValueError(), ExceptionBreakMode.UNHANDLED, is_post_mortem=True
        )
    handler.stepIn_request(Request(threadId=1))
    assert steps == [
        (thread, {"target": None, "origin": None, "granularity": "line", "single_thread": None})
    ]


@pytest.mark.parametrize("command", ["stepIn", "next", "stepOut"])
@pytest.mark.parametrize("granularity", ["line", "statement", "instruction"])
@pytest.mark.parametrize("single_thread", [True, False])
def test_step_handlers_forward_granularity(stopped, command, granularity, single_thread):
    handler, thread, frames, steps = stopped
    handler._execution.step_over = handler._execution.step_in
    handler._execution.step_out = handler._execution.step_in
    getattr(handler, command + "_request")(
        Request(threadId=1, granularity=granularity, singleThread=single_thread)
    )
    assert steps[0][1]["granularity"] == granularity
    assert steps[0][1]["single_thread"] is single_thread


@pytest.mark.parametrize("command", ["stepIn", "next", "stepOut"])
@pytest.mark.parametrize("granularity", ["", "invalid"])
def test_invalid_granularity_does_not_resume(stopped, command, granularity):
    handler, thread, frames, steps = stopped
    with pytest.raises(ValueError, match="Unsupported stepping granularity"):
        getattr(handler, command + "_request")(Request(threadId=1, granularity=granularity))
    assert not steps


@pytest.mark.parametrize("command", ["next", "stepIn", "stepOut"])
def test_running_thread_step_fails_before_success_response(stopped, command):
    handler, thread, frames, steps = stopped
    thread.current_frame = None
    request = Request(threadId=thread.id, singleThread=True)

    with pytest.raises(ValueError, match="not suspended"):
        getattr(handler, f"{command}_request")(request)

    assert not hasattr(request, "response")
    assert not steps


def test_target_query_returns_a_snapshot_without_runtime_target_state(stopped):
    handler, thread, frames, steps = stopped
    (snapshot,) = handler._execution.step_in_targets(frames[0].id)
    cached = frames[0].step_in_targets[0]
    cached.label = "different call"
    cached.line = 999
    StackFrame.invalidate(thread)

    assert snapshot.label == "selected()"
    assert snapshot.line == 10
    assert snapshot.source == frames[0].source()
    assert frames[0].python_frame is None
    assert not thread.step_in_targets


@pytest.mark.parametrize("command,kind", [("stepIn", "in"), ("next", "over"), ("stepOut", "out")])
def test_step_handler_uses_only_the_execution_contract(monkeypatch, command, kind):
    monkeypatch.setattr(Thread, "_all", {})
    calls = []
    request = Request(threadId=-7, singleThread=True, granularity="instruction")
    handler = _execution._ExecutionControlHandlers()

    def step(thread_id, actual_kind, *, before_resume, **arguments):
        assert calls == [("validated", -7)]
        assert not hasattr(request, "response")
        before_resume()
        assert request.response == {}
        calls.append((thread_id, actual_kind, arguments))

    handler._execution = SimpleNamespace(
        validate_thread_id=lambda thread_id: calls.append(("validated", thread_id)),
        step=step,
    )
    getattr(handler, f"{command}_request")(request)

    assert calls == [
        ("validated", -7),
        (-7, kind, {
            "target_id": None,
            "granularity": "instruction",
            "single_thread": True,
        }),
    ]
