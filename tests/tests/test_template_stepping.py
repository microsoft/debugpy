# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from types import SimpleNamespace

from debugpy.server.tracing.stepping import TemplateLocation, TemplateStep
from tests.tests._frames import fake_frame


def location(frame, line=1, *, occurrence=None):
    return TemplateLocation(frame, "/app/template.html", line, occurrence=occurrence)


def test_unmapped_events_do_not_finish_but_backedges_allow_loop_revisits():
    frame = fake_frame()
    frame.f_lasti = 10
    step = TemplateStep("over", location(frame))
    frame.f_lasti = 20
    assert not step.is_complete(frame, location(frame, None))
    frame.f_lasti = 30
    assert not step.is_complete(frame, location(frame))
    frame.f_lasti = 5
    assert not step.is_complete(frame, location(frame, None))
    frame.f_lasti = 10
    assert step.is_complete(frame, location(frame))


def test_yield_is_not_logical_return():
    caller = fake_frame()
    origin = fake_frame(f_back=caller)
    origin.f_lasti = 10
    step = TemplateStep("out", location(origin))
    assert not step.is_complete(caller, None)
    step.frame_returned(fake_frame())
    assert not step.is_complete(caller, None)
    step.frame_returned(origin)
    assert step.is_complete(caller, None)


def test_over_and_out_skip_descendants_but_in_enters_them():
    origin = fake_frame()
    origin.f_lasti = 10
    child = fake_frame(f_back=origin)
    child.f_lasti = 10
    candidate = location(child)
    for kind in ("over", "out"):
        assert not TemplateStep(kind, location(origin)).is_complete(child, candidate)
        assert not TemplateStep(kind, location(origin)).is_complete(child, None)
    assert TemplateStep("in", location(origin)).is_complete(child, candidate)
    assert TemplateStep("in", location(origin)).is_complete(child, None)


def test_django_occurrences_use_stable_body_identity_not_hook_return():
    body = fake_frame()
    body.f_lasti = 10
    hook = fake_frame(f_back=body)
    first = location(body, occurrence=object())
    step = TemplateStep("over", first)
    step.frame_returned(hook)
    assert not step.is_complete(hook, None)
    assert not step.is_complete(body, first)
    assert step.is_complete(body, location(body, occurrence=object()))


def test_distinct_invocations_are_not_conflated_by_code_or_filename():
    parent = fake_frame()
    parent.f_lasti = 10
    origin = fake_frame(f_back=parent)
    origin.f_lasti = 10
    sibling = fake_frame(f_back=parent)
    sibling.f_code = origin.f_code
    sibling.f_lasti = 10
    step = TemplateStep("out", location(origin))
    assert not step.is_complete(sibling, location(sibling))
    step.frame_returned(origin)
    assert step.is_complete(parent, location(parent))


def test_settrace_reactivates_an_already_running_logical_invocation():
    from debugpy.server.tracing.settrace_engine import SettraceEngine

    engine = SettraceEngine(SimpleNamespace(_needs_instruction_events=lambda code: False))
    frame = fake_frame()
    frame.f_trace = None
    engine.enable_frame_tracing(frame)
    assert frame.f_trace == engine._trace_callback


def test_synthetic_frame_declares_optional_template_location(monkeypatch):
    from debugpy.server.tracing.frames import StackFrame, SyntheticStackFrame

    monkeypatch.setattr(StackFrame, "_all", {})
    # Existing exception/template frame callers need no execution metadata.
    frame = SyntheticStackFrame(None, "/app/template.html", 1, "template")
    assert frame.template_location is None
    invocation = fake_frame()
    invocation.f_lasti = 10
    origin = location(invocation)
    frame = SyntheticStackFrame(
        None, "/app/template.html", 1, "template", {"value": 40},
        template_location=origin,
    )
    assert frame.template_location is origin
    assert frame.evaluate("value") == 40
