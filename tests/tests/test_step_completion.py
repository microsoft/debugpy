# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for the step-completion predicates in
debugpy.server.tracing.stepping.

StepIn/StepOver/StepOut.is_complete are pure functions of the running frame and
the step's recorded origin, so they are exercised directly with synthetic frames
(see tests/debugpy/test_step.py for the end-to-end stepping behaviour).

StepOver/StepOut call ``traceback.walk_stack``, which follows ``f_back``; the
fake frames are linked via ``f_back`` to model the call stack (innermost first).
"""

from __future__ import annotations

import inspect

import pytest

from debugpy.server.tracing.stepping import StepIn, StepOut, StepOver
from debugpy.server.tracing.step_targets import CallSite, StepInTarget

from tests.tests._frames import fake_frame

_GEN_FLAGS = inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR


# ---------------------------------------------------------------------------
# StepIn: complete as soon as we leave the origin line OR origin frame.
# ---------------------------------------------------------------------------


def test_step_in_incomplete_on_same_frame_same_line():
    origin = fake_frame("/app/a.py", lineno=10)
    step = StepIn(origin=origin, origin_line=10)
    assert step.is_complete(origin) is False


def test_step_in_complete_when_line_advances_in_origin():
    origin = fake_frame("/app/a.py", lineno=11)
    step = StepIn(origin=origin, origin_line=10)
    # Same frame object, but its line moved on -> complete.
    assert step.is_complete(origin) is True


def test_step_in_complete_in_a_different_frame():
    origin = fake_frame("/app/a.py", lineno=10)
    callee = fake_frame("/app/b.py", lineno=10, f_back=origin)
    step = StepIn(origin=origin, origin_line=10)
    # Different frame, even at the same line number -> stepped in, complete.
    assert step.is_complete(callee) is True


def _targeted_step(*, flags=0, target_line=10, end_line=10, resume_offsets=()):
    origin = fake_frame(lineno=10, co_flags=flags)
    origin.f_lasti = 0
    target = StepInTarget(
        id=-1,
        label="selected()",
        line=target_line,
        end_line=end_line,
        offset=20,
        code=origin.f_code,
        path=(CallSite(origin.f_code, 20, 30),),
        resume_offsets=resume_offsets,
    )
    return origin, StepIn(origin=origin, origin_line=10, target=target)


@pytest.mark.parametrize("offset", [20, 22, 28])
def test_targeted_step_matches_call_and_inline_cache_offsets(offset):
    origin, step = _targeted_step()
    origin.f_lasti = offset
    callee = fake_frame(f_back=origin)
    assert step.is_complete(callee)


@pytest.mark.parametrize("offset", [10, 30, 50])
def test_targeted_step_does_not_land_in_other_calls(offset):
    origin, step = _targeted_step()
    origin.f_lasti = offset
    callee = fake_frame(f_back=origin)
    assert not step.is_complete(callee)


@pytest.mark.parametrize("offset", [20, 50])
def test_targeted_step_matches_branch_local_copies_of_same_source_call(offset):
    origin, step = _targeted_step()
    step.target.alternate_paths = ((CallSite(origin.f_code, 50, 60),),)
    origin.f_lasti = offset
    assert step.is_complete(fake_frame(f_back=origin))


def test_targeted_step_waits_for_alternate_branch_call():
    origin, step = _targeted_step()
    step.target.alternate_paths = ((CallSite(origin.f_code, 50, 60),),)
    origin.f_lasti = 40
    assert not step.is_complete(origin)


def test_targeted_step_matches_origin_identity_not_recursive_code():
    origin, step = _targeted_step()
    recursive = fake_frame(f_back=origin)
    recursive.f_code = origin.f_code
    recursive.f_lasti = 20
    callee = fake_frame(f_back=recursive)
    assert not step.is_complete(callee)


def test_targeted_step_keeps_searching_through_multiline_arguments():
    origin, step = _targeted_step(end_line=13)
    origin.f_lineno = 12
    origin.f_lasti = 10
    assert not step.is_complete(origin)
    origin.f_lasti = 32
    assert step.is_complete(origin)


def test_targeted_step_skipped_branch_lands_in_caller():
    origin, step = _targeted_step()
    origin.f_lineno = 11
    origin.f_lasti = 40
    assert step.is_complete(origin)


def test_targeted_step_ignores_repeated_line_events_after_skipped_call():
    origin, step = _targeted_step()
    origin.f_lasti = 40
    assert not step.is_complete(origin)
    assert not step.is_complete(fake_frame(f_back=origin))
    origin.f_lineno += 1
    assert step.is_complete(origin)


def test_targeted_step_skipped_loop_branch_lands_before_target():
    origin, step = _targeted_step()
    origin.f_lineno = 9
    origin.f_lasti = 0
    assert step.is_complete(origin)


def test_targeted_step_allows_user_callback_in_selected_library_wrapper():
    origin, step = _targeted_step()
    origin.f_lasti = 20
    wrapper = fake_frame(f_back=origin)
    assert step.is_complete(wrapper)
    callback = fake_frame(f_back=wrapper)
    # StepManager can exclude the wrapper without losing the selected subtree.
    assert step.is_complete(callback)


def test_targeted_step_does_not_follow_wrapper_after_it_returns():
    origin, step = _targeted_step()
    origin.f_lasti = 20
    wrapper = fake_frame(f_back=origin)
    assert step.is_complete(wrapper)
    origin.f_lasti = 40
    sibling = fake_frame(f_back=origin)
    assert not step.is_complete(sibling)


def test_targeted_step_requires_entire_nested_comprehension_path():
    origin, step = _targeted_step()
    comprehension = fake_frame(f_back=origin)
    comprehension.f_lasti = 14
    step.target.path += (CallSite(comprehension.f_code, 14, 16),)
    callee = fake_frame(f_back=comprehension)
    origin.f_lasti = 10
    assert not step.is_complete(callee)
    origin.f_lasti = 20
    comprehension.f_lasti = 4
    assert not step.is_complete(callee)
    comprehension.f_lasti = 14
    assert step.is_complete(callee)


def test_targeted_step_follows_genexpr_through_python_consumer():
    origin, step = _targeted_step()
    consumer = fake_frame(f_back=origin)
    generator = fake_frame(f_back=consumer, co_flags=inspect.CO_GENERATOR)
    generator.f_lasti = 14
    step.target.path += (CallSite(generator.f_code, 14, 16),)
    callee = fake_frame(f_back=generator)
    origin.f_lasti = 20
    assert step.is_complete(callee)


def test_targeted_step_waits_for_await_send():
    origin, step = _targeted_step(flags=inspect.CO_COROUTINE, resume_offsets=(38,))
    origin.f_lasti = 34
    assert not step.is_complete(origin)
    origin.f_lasti = 38
    coroutine = fake_frame(f_back=origin)
    assert step.is_complete(coroutine)


def test_targeted_step_does_not_land_in_event_loop_during_suspension():
    origin, step = _targeted_step(flags=inspect.CO_COROUTINE)
    event_loop = fake_frame()
    assert not step.is_complete(event_loop)
    step.frame_returned(origin)
    assert step.is_complete(event_loop)


def test_targeted_step_returns_to_caller_if_origin_returns_without_target():
    origin, step = _targeted_step()
    caller = fake_frame()
    assert step.is_complete(caller)


# ---------------------------------------------------------------------------
# StepOver: complete when the origin is still on the stack at a new line, or
# when the origin has left the stack (returned). A suspended generator stays
# incomplete so we resume into it rather than stopping in the caller.
# ---------------------------------------------------------------------------


def test_step_over_incomplete_while_on_origin_line():
    origin = fake_frame("/app/a.py", lineno=10)
    step = StepOver(origin=origin, origin_line=10)
    assert step.is_complete(origin) is False


def test_step_over_complete_when_origin_line_advances():
    origin = fake_frame("/app/a.py", lineno=11)
    step = StepOver(origin=origin, origin_line=10)
    assert step.is_complete(origin) is True


def test_step_over_incomplete_inside_a_callee():
    origin = fake_frame("/app/a.py", lineno=10)
    callee = fake_frame("/app/b.py", lineno=5, f_back=origin)
    step = StepOver(origin=origin, origin_line=10)
    # Origin is still on the stack and still on its line -> keep going.
    assert step.is_complete(callee) is False


def test_step_over_complete_when_regular_function_returns():
    origin = fake_frame("/app/a.py", lineno=10, co_flags=0)
    caller = fake_frame("/app/main.py", lineno=3)
    step = StepOver(origin=origin, origin_line=10)
    # Origin no longer on the stack (current frame is its caller) -> returned.
    assert step.is_complete(caller) is True


def test_step_over_incomplete_when_generator_suspends():
    origin = fake_frame("/app/gen.py", lineno=10, co_flags=_GEN_FLAGS)
    caller = fake_frame("/app/main.py", lineno=3)
    step = StepOver(origin=origin, origin_line=10)
    # Origin gone from stack but it can resume -> wait, do not stop in caller.
    assert step.is_complete(caller) is False


@pytest.mark.parametrize(
    "flags", [inspect.CO_GENERATOR, inspect.CO_COROUTINE, inspect.CO_ASYNC_GENERATOR]
)
def test_step_over_completes_only_after_origin_returns(flags):
    origin = fake_frame("/app/gen.py", lineno=10, co_flags=flags)
    caller = fake_frame("/app/main.py", lineno=3)
    step = StepOver(origin=origin, origin_line=10)

    step.frame_returned(fake_frame())
    assert not step.is_complete(caller)
    step.frame_returned(origin)
    assert step.is_complete(caller)


# ---------------------------------------------------------------------------
# StepOut: complete only once the origin frame has left the stack.
# ---------------------------------------------------------------------------


def test_step_out_incomplete_while_origin_on_stack():
    origin = fake_frame("/app/a.py", lineno=10)
    callee = fake_frame("/app/b.py", lineno=5, f_back=origin)
    step = StepOut(origin=origin)
    assert step.is_complete(callee) is False


def test_step_out_incomplete_at_origin_itself():
    origin = fake_frame("/app/a.py", lineno=10)
    step = StepOut(origin=origin)
    assert step.is_complete(origin) is False


def test_step_out_complete_once_origin_returns():
    origin = fake_frame("/app/a.py", lineno=10)
    caller = fake_frame("/app/main.py", lineno=3)
    step = StepOut(origin=origin)
    # Origin no longer anywhere on the walked stack -> we have stepped out.
    assert step.is_complete(caller) is True
