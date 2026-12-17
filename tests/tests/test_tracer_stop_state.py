# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import importlib
import signal
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from debugpy import server
from debugpy.common import messaging
from debugpy.server.adapters._core import Adapter
from debugpy.server.adapters._execution import _ExecutionControlHandlers
from debugpy.server.adapters._inspection import _InspectionHandlers
from debugpy.server.debugger_properties import DEFAULT_DEBUGGER_PROPERTIES
from debugpy.server.eval import ValueFormat, Variable, VariableContainer
from debugpy.server.execution import ExecutionError
from debugpy.server.tracing import tracer as global_tracer
from debugpy.server.tracing import StepIn, StepInTarget, Thread
from debugpy.server.tracing import Source, StackFrame, _cvar
from debugpy.server.tracing.interrupts import MainThreadInterrupt
from tests.tests._frames import fake_frame


class FakeThread:
    def __init__(self):
        self.id = 123
        self.is_traced = True
        self.fine_grained_stop = False
        self.current_frame = None
        self.current_exception = None
        self.current_exception_line = None
        self.current_exception_frame = None
        self.synthetic_frames = []
        self.step_in_targets = {}
        self.return_values = {}


class FakeAdapter:
    def __init__(self, channel):
        self.channel = channel


class FakeFrame:
    f_lineno = 10
    f_code = fake_frame().f_code
    f_back = None


@pytest.fixture(autouse=True)
def _isolate_live_threads(monkeypatch):
    monkeypatch.setattr(threading, "enumerate", lambda: [])


def _notification_tracer(monkeypatch, threads, send):
    tracer = type(global_tracer)()
    channel = SimpleNamespace(send_event=send, stream=object())
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {thread.id: thread for thread in threads})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer.stop_all_threads_on_suspend = True
    tracer.configure_debugger_properties(DEFAULT_DEBUGGER_PROPERTIES.update({
        "multiThreadsSingleNotification": False,
    }))
    return tracer


@pytest.mark.parametrize("release", ["claim", "cancel"])
def test_armed_interrupt_blocks_only_main_thread_breakpoint_stops(monkeypatch, release):
    main, peer = _make_thread(1), _make_thread(2)
    send = Mock()
    tracer = _notification_tracer(monkeypatch, [main, peer], send)
    interrupt = MainThreadInterrupt(tracer._engine, signal.SIGINT)
    monkeypatch.setattr(tracer._engine, "_main_thread_interrupt", interrupt)
    monkeypatch.setattr(
        tracer._engine, "is_current_thread_tracing_suspended", lambda: False
    )
    assert tracer._begin_stop(main, "breakpoint", all_threads=False) is not None
    tracer.resume()
    send.reset_mock()

    interrupt.arm()
    assert tracer._begin_stop(main, "breakpoint", all_threads=False) is None
    send.assert_not_called()

    thread_ids = []

    def stop_peer():
        if tracer._begin_stop(peer, "breakpoint", all_threads=False) is not None:
            thread_ids.append(peer.id)

    worker = threading.Thread(target=stop_peer, daemon=True)
    worker.start()
    worker.join(5)
    assert not worker.is_alive()
    assert thread_ids == [peer.id]
    send.assert_called_once()

    if release == "claim":
        assert interrupt._claim() == signal.SIGINT
    else:
        interrupt.cancel()
    assert tracer._begin_stop(main, "breakpoint", all_threads=False) is not None


def test_individual_notifications_use_generation_snapshot_and_ready_peer_frames(monkeypatch):
    focus, parked, late = (_make_thread(i) for i in (1, 2, 3))
    events = []
    ready = threading.Event()
    failures = []
    frame = FakeFrame()

    def send(event, body):
        assert not _cvar._is_owned()
        events.append((event, body))
        if event == "stopped" and body["threadId"] == late.id:
            assert late.current_frame is frame
            ready.set()

    tracer = _notification_tracer(monkeypatch, [focus, parked, late], send)
    tracer._begin_stop(parked, "breakpoint", python_frame=FakeFrame(), all_threads=False)
    events.clear()
    token = tracer._begin_stop(focus, "breakpoint", python_frame=FakeFrame())
    assert [body["threadId"] for name, body in events] == [focus.id, parked.id]
    assert events[1][1]["preserveFocusHint"]
    assert all(body["allThreadsStopped"] for name, body in events)
    tracer.configure_debugger_properties(DEFAULT_DEBUGGER_PROPERTIES)
    assert tracer._stop_coordinator.active_publication.token is token
    monkeypatch.setattr(tracer, "_this_thread", lambda: late)
    monkeypatch.setattr(sys, "_current_frames", lambda: pytest.fail("Do not sample foreign stacks"))

    def park():
        try:
            tracer._suspend_this_thread(frame)
        except BaseException as exc:
            failures.append(exc)
            ready.set()

    worker = threading.Thread(target=park)
    worker.start()
    try:
        assert ready.wait(5)
        assert not failures
        tracer.resume(late, before_resume=lambda flag: events.append(("response", flag)))
        worker.join(5)
        assert not worker.is_alive()
        assert events[-2][0] == "response"
        assert events[-1] == ("continued", {"threadId": late.id, "allThreadsContinued": False})
        events.clear()
        tracer.resume()
        assert {body["threadId"] for name, body in events} == {focus.id, parked.id}
        assert all(name == "continued" and body["allThreadsContinued"] for name, body in events)
    finally:
        tracer.resume()
        worker.join(5)
    assert not failures


def test_failed_notification_batch_rolls_back_logical_stop_once(monkeypatch):
    focus, peer = _make_thread(1), _make_thread(2)
    events = []
    fail = False

    def send(event, body):
        events.append((event, body))
        if fail and event == "stopped" and body["threadId"] == peer.id:
            raise RuntimeError("peer notification failed")

    tracer = _notification_tracer(monkeypatch, [focus, peer], send)
    tracer._begin_stop(peer, "breakpoint", python_frame=FakeFrame(), all_threads=False)
    publisher = tracer._execution_event_publisher
    rollback = Mock(wraps=publisher._on_stop_failed)
    monkeypatch.setattr(publisher, "_on_stop_failed", rollback)
    events.clear()
    fail = True
    with pytest.raises(RuntimeError, match="peer notification failed"):
        tracer._begin_stop(focus, "breakpoint", python_frame=FakeFrame())
    assert rollback.call_count == 1
    assert tracer._stop_coordinator.active_publication is None
    assert focus.current_frame is None
    assert not tracer.is_thread_suspended(peer)
    monkeypatch.setattr(tracer, "_this_thread", lambda: peer)
    tracer._suspend_this_thread(peer.current_frame)
    assert peer.current_frame is None
    assert publisher.current_stop_publication is None


def test_individual_all_continue_batch_completes_once(monkeypatch):
    first, second = _make_thread(1), _make_thread(2)
    events = []
    tracer = _notification_tracer(monkeypatch, [first, second], lambda *args: events.append(args))
    tracer._begin_stop(first, "breakpoint", python_frame=FakeFrame(), all_threads=False)
    tracer._begin_stop(second, "breakpoint", python_frame=FakeFrame(), all_threads=False)
    complete = Mock(wraps=tracer._execution_event_publisher._complete)
    monkeypatch.setattr(tracer._execution_event_publisher, "_complete", complete)
    tracer.configure_debugger_properties(DEFAULT_DEBUGGER_PROPERTIES)
    events.clear()
    tracer.resume()
    assert {body["threadId"] for name, body in events} == {first.id, second.id}
    assert complete.call_count == 1


def test_reanchored_stop_retains_notification_snapshot(monkeypatch):
    first, peer = _make_thread(1), _make_thread(2)
    events = []
    tracer = _notification_tracer(monkeypatch, [first, peer], lambda *args: events.append(args))
    tracer._begin_stop(peer, "breakpoint", python_frame=FakeFrame(), all_threads=False)
    token = tracer._begin_stop(first, "breakpoint", python_frame=FakeFrame())
    tracer.configure_debugger_properties(DEFAULT_DEBUGGER_PROPERTIES)
    with _cvar:
        Thread._all.pop(first.id)
        tracer._stop_coordinator.forget_thread_locked(first)
        publication = tracer._stop_coordinator.active_publication
        assert publication.token is token
        assert not publication.multi_threads_single_notification
    events.clear()
    tracer.resume()
    assert events == [("continued", {"threadId": peer.id, "allThreadsContinued": True})]


def test_failed_resume_response_retains_notification_snapshot(monkeypatch):
    thread = _make_thread(1)
    tracer = _notification_tracer(monkeypatch, [thread], lambda *args: None)
    tracer._begin_stop(thread, "breakpoint", python_frame=FakeFrame(), all_threads=False)
    tracer.configure_debugger_properties(DEFAULT_DEBUGGER_PROPERTIES)

    def fail(_):
        raise RuntimeError("response failed")

    with pytest.raises(RuntimeError, match="response failed"):
        tracer.resume(thread, before_resume=fail)
    publication = tracer._stop_coordinator.active_publication
    assert not publication.multi_threads_single_notification
    assert publication.notified_threads == {thread.id}
    assert thread.current_frame is not None
    tracer.resume()


def test_failed_stop_rollback_owns_reanchored_generation_not_a_newer_stop(monkeypatch):
    first, peer = _make_thread(1), _make_thread(2)
    tracer = _notification_tracer(monkeypatch, [first, peer], lambda *args: None)
    tracer._begin_stop(first, "pause", python_frame=FakeFrame())
    original = tracer._stop_coordinator.active_publication
    with _cvar:
        Thread._all.pop(first.id)
        tracer._stop_coordinator.forget_thread_locked(first)
        assert tracer._stop_coordinator.active_publication is not original
        owns_stop, _ = tracer._stop_coordinator.rollback_failed_stop_locked(original)
        assert owns_stop
        assert tracer._stop_coordinator.active_publication is None


def test_new_trace_policy_prevents_an_already_evaluated_stop_from_publishing(monkeypatch, tmp_path):
    thread = _make_thread(1)
    events = []
    tracer = _notification_tracer(monkeypatch, [thread], lambda *args: events.append(args))
    python_frame = FakeFrame()
    python_frame.f_code = fake_frame(str(tmp_path / "stale.py")).f_code
    properties = DEFAULT_DEBUGGER_PROPERTIES.update({
        "dontTraceStartPatterns": [""], "dontTraceEndPatterns": [],
    })

    class Error(Exception):
        def __str__(self):
            assert not _cvar._is_owned()
            tracer.configure_debugger_properties(properties)
            return "policy changed while preparing the event"

    monkeypatch.setattr(tracer._engine, "on_trace_patterns_changed", lambda: None)
    thread.current_exception = SimpleNamespace(exception=Error())
    assert tracer._begin_stop(thread, "exception", python_frame=python_frame) is None
    assert events == []
    assert tracer._stop_coordinator.active_publication is None


def test_rejected_step_candidate_remains_pending_until_eligible_publication(monkeypatch, tmp_path):
    thread = _make_thread(1)
    tracer = _notification_tracer(monkeypatch, [thread], lambda *args: None)
    python_frame = fake_frame(str(tmp_path / "excluded.py"))
    step = SimpleNamespace(
        origin=python_frame, granularity="line", template=None,
        is_complete=lambda frame: True, single_thread=True,
    )
    tracer._steps[thread] = step
    assert tracer._step_manager.check_step_completion(thread, python_frame, consume=False)
    properties = DEFAULT_DEBUGGER_PROPERTIES.update({
        "dontTraceStartPatterns": [], "dontTraceEndPatterns": ["excluded.py"],
    })
    monkeypatch.setattr(tracer, "_debugger_properties", properties)
    assert tracer._begin_stop(thread, "step", python_frame=python_frame, expected_step=step) is None
    assert tracer._steps[thread] is step
    assert thread not in tracer._step_manager.completed_single_thread_steps
    monkeypatch.setattr(tracer, "_debugger_properties", DEFAULT_DEBUGGER_PROPERTIES)
    assert tracer._begin_stop(thread, "step", python_frame=python_frame, expected_step=step) is not None
    assert thread not in tracer._steps
    assert not tracer._stop_coordinator.active_publication.all_threads
    tracer.resume()


def test_template_publication_checks_template_path_not_callback_path(monkeypatch, tmp_path):
    thread = _make_thread(1)
    events = []
    tracer = _notification_tracer(monkeypatch, [thread], lambda *args: events.append(args))
    properties = DEFAULT_DEBUGGER_PROPERTIES.update({
        "dontTraceStartPatterns": [], "dontTraceEndPatterns": ["excluded.html"],
    })
    monkeypatch.setattr(tracer, "_debugger_properties", properties)
    frame = FakeFrame()
    assert tracer._begin_stop(
        thread, "breakpoint", python_frame=frame,
        trace_path=Source(tmp_path / "excluded.html").path,
    ) is None
    assert events == []
    assert tracer._begin_stop(
        thread, "breakpoint", python_frame=frame,
        trace_path=Source(tmp_path / "eligible.html").path,
    ) is not None
    tracer.resume()


def test_rejected_exception_stop_does_not_consume_deduplication(monkeypatch, tmp_path):
    thread = _make_thread(1)
    events = []
    tracer = _notification_tracer(monkeypatch, [thread], lambda *args: events.append(args))
    handler = tracer._exception_handler
    handler.break_on_raised_exceptions = True
    module = importlib.import_module("debugpy.server.tracing.exception_handler")
    monkeypatch.setattr(handler, "_should_skip_exception_in_internal_code", lambda *args: False)
    monkeypatch.setattr(module, "is_library_frame", lambda frame: False)
    monkeypatch.setattr(tracer, "_suspend_this_thread", lambda *args: False)
    monkeypatch.setattr(tracer._engine, "on_trace_patterns_changed", lambda: None)

    from debugpy.server.tracing.frames import StackFrame, SyntheticStackFrame

    retained = SyntheticStackFrame(thread, Source(tmp_path / "retained.py"), 1, "retained", {})
    thread.synthetic_frames.append(retained)
    prepared = []

    def prepare_frame(exc, thread, frame, traceback):
        synthetic = SyntheticStackFrame(thread, Source(tmp_path / "synthetic.html"), 1, "candidate", {})
        thread.synthetic_frames.append(synthetic)
        prepared.append(synthetic)
        return True

    frameworks = importlib.import_module("debugpy.server.frameworks")
    monkeypatch.setattr(frameworks, "on_exception", prepare_frame)

    class Error(ValueError):
        changed_policy = False

        def __str__(self):
            if not self.changed_policy:
                self.changed_policy = True
                tracer.configure_debugger_properties(DEFAULT_DEBUGGER_PROPERTIES.update({
                    "dontTraceStartPatterns": [], "dontTraceEndPatterns": ["synthetic.html"],
                }))
            return "policy changes during stop preparation"

    exc = Error()
    code = compile("raise exc", str(tmp_path / "exception.py"), "exec")
    try:
        exec(code, {"exc": exc})
    except Error:
        pass
    handler.process_exception(exc, thread, "raise", code)
    assert events == []
    assert thread.synthetic_frames == [retained]
    assert StackFrame._all.get(retained.id) is retained
    assert prepared[0].id not in StackFrame._all
    tracer.configure_debugger_properties(DEFAULT_DEBUGGER_PROPERTIES)
    handler.process_exception(exc, thread, "reraise", code)
    assert any(name == "stopped" for name, body in events)
    tracer.resume()


@pytest.fixture(autouse=True)
def isolate_runtime_code_tracing(monkeypatch):
    # State tests use synthetic frames rather than runtime code objects.
    monkeypatch.setattr(
        type(global_tracer._engine), "enable_frame_tracing",
        lambda self, frame: self.enable_code_tracing(frame.f_code),
    )
    monkeypatch.setattr(
        type(global_tracer._engine), "enable_code_tracing", lambda self, code: None
    )


def test_goto_wakes_thread_with_generated_negative_id(monkeypatch):
    tracer = type(global_tracer)()
    thread = _make_thread(-123)
    thread.current_frame = SimpleNamespace(f_lineno=10)
    waiting = threading.Event()
    completed = threading.Event()
    failures = []
    channel = SimpleNamespace(send_event=lambda *args: None)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {thread.id: thread})
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    token = tracer._begin_stop(thread, "pause")
    monkeypatch.setattr(tracer, "_begin_stop", lambda *args, **kwargs: None)

    def suspended():
        try:
            waiting.set()
            tracer._suspend_this_thread(thread.current_frame, token)
        except BaseException as exc:
            failures.append(exc)

    def finish(error):
        failures.append(error)
        completed.set()

    worker = threading.Thread(target=suspended)
    worker.start()
    try:
        assert waiting.wait(5)
        tracer.goto(thread, Source("goto.py"), 11, finish)
        assert completed.wait(5)
        assert thread.current_frame.f_lineno == 11
    finally:
        tracer.resume()
        worker.join(10)
    assert not worker.is_alive()
    assert failures == [None]


@pytest.fixture
def suspended_work(monkeypatch):
    tracer = type(global_tracer)()
    events = []
    channel = SimpleNamespace(send_event=lambda event, body: events.append(event))
    adapter = FakeAdapter(channel)
    monkeypatch.setattr(server, "adapter", lambda: adapter)
    monkeypatch.setattr(Thread, "_all", {})
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    ready = threading.Event()
    enter_wait = threading.Event()
    release = threading.Event()
    failures = []
    state = SimpleNamespace(
        tracer=tracer,
        channel=channel,
        events=events,
        enter_wait=enter_wait,
        release=release,
    )

    def suspended():
        try:
            application_local = 42  # noqa: F841
            state.thread = Thread.from_python_thread(threading.current_thread())
            state.python_frame = sys._getframe()
            state.frame = StackFrame.from_python_frame(state.thread, state.python_frame)
            token = tracer._begin_stop(
                state.thread, "pause", python_frame=state.python_frame
            )
            ready.set()
            assert enter_wait.wait(10)
            tracer._suspend_this_thread(state.python_frame, token)
            state.tracing_suspended_after = (
                tracer._engine.is_current_thread_tracing_suspended()
            )
        except BaseException as exc:
            failures.append(exc)
            ready.set()

    worker = threading.Thread(target=suspended, daemon=True)
    state.worker = worker
    worker.start()
    assert ready.wait(10)
    assert not failures

    def submit(callback, finish, **kwargs):
        tracer.execute_on_suspended_thread(
            state.thread,
            callback,
            finish,
            channel=channel,
            frame=state.frame,
            **kwargs,
        )

    state.submit = submit
    try:
        yield state
    finally:
        enter_wait.set()
        release.set()
        tracer.resume()
        tracer.stop_thread_reaper()
        worker.join(10)
        assert not worker.is_alive()
        assert not failures


def test_suspended_work_fifo_before_wait_and_tracing_restoration(suspended_work):
    state = suspended_work
    calls = []
    results = []
    completed = threading.Event()

    def callback(index):
        assert not _cvar._is_owned()
        assert threading.get_ident() == state.worker.ident
        assert state.tracer._engine.is_current_thread_tracing_suspended()
        calls.append(index)
        if index == 1:
            raise ValueError("evaluation error")
        return state.frame.evaluate("application_local") + index

    def finish(result, error):
        assert not _cvar._is_owned()
        results.append((result, error))
        if len(results) == 3:
            completed.set()

    for index in range(3):
        state.submit(lambda index=index: callback(index), finish)
    state.enter_wait.set()
    assert completed.wait(10)
    assert calls == [0, 1, 2]
    assert results[0] == (42, None)
    assert results[1][0] is None
    assert str(results[1][1]) == "evaluation error"
    assert results[2] == (44, None)
    state.tracer.resume()
    state.worker.join(10)
    assert not state.tracing_suspended_after
    assert state.events == ["thread", "stopped", "continued"]


@pytest.mark.parametrize("retire", ["resume", "step", "frame", "session"])
def test_queued_work_is_rejected_without_execution(suspended_work, monkeypatch, retire):
    state = suspended_work
    results = []
    calls = []
    completed = threading.Event()

    def finish(result, error):
        results.append(error)
        completed.set()

    state.submit(lambda: calls.append(True), finish)
    if retire == "resume":
        state.tracer.resume()
    elif retire == "step":
        state.tracer.step_over(state.thread)
    elif retire == "frame":
        StackFrame.invalidate(state.thread)
    else:
        channel = SimpleNamespace(send_event=lambda *args: None)
        monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))

    state.enter_wait.set()
    assert completed.wait(10)
    assert isinstance(results[0], ValueError)
    assert calls == []
    state.tracer.resume()
    state.worker.join(10)
    assert len(results) == 1
    assert not state.tracer._pending_thread_work


@pytest.mark.parametrize(
    "retire", ["resume", "single-thread", "step", "disconnect", "replacement"]
)
def test_running_work_keeps_frame_but_rejects_retired_result(
    suspended_work, monkeypatch, retire
):
    state = suspended_work
    running = threading.Event()
    finished = threading.Event()
    results = []
    queued_results = []
    calls = []

    def callback():
        running.set()
        assert state.release.wait(10)
        assert state.frame.python_frame is state.python_frame
        return state.frame.evaluate("application_local")

    def finish(result, error):
        results.append((result, error))
        finished.set()

    state.submit(callback, finish)
    state.enter_wait.set()
    assert running.wait(10)
    state.submit(
        lambda: calls.append(True),
        lambda result, error: queued_results.append(error),
    )
    if retire == "step":
        state.tracer.step_over(state.thread)
    elif retire == "single-thread":
        state.tracer.resume(state.thread)
    else:
        state.tracer.resume()
        if retire == "disconnect":
            monkeypatch.setattr(server, "adapter", lambda: None)
        elif retire == "replacement":
            new_channel = SimpleNamespace(send_event=lambda *args: None)
            monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(new_channel))
            state.tracer._begin_stop(
                state.thread, "pause", python_frame=state.python_frame
            )
            with pytest.raises(ValueError, match="not suspended"):
                state.tracer.execute_on_suspended_thread(
                    state.thread,
                    lambda: calls.append(True),
                    lambda result, error: queued_results.append(error),
                    channel=new_channel,
                    frame=state.frame,
                )
    assert len(queued_results) == 1
    assert isinstance(queued_results[0], ValueError)
    assert StackFrame.get(state.frame.id) is None
    assert state.frame.python_frame is state.python_frame
    assert not finished.is_set()
    state.release.set()
    assert finished.wait(10)
    assert len(results) == 1
    assert results[0][0] == 42
    assert isinstance(results[0][1], ValueError)
    assert calls == []
    state.tracer.resume()
    state.worker.join(10)
    assert state.frame.python_frame is None


def test_evaluation_timeout_cannot_unblock_a_replacement_stop(suspended_work):
    state = suspended_work
    running = threading.Event()
    finished = threading.Event()

    def callback():
        running.set()
        assert state.release.wait(10)

    other_thread = _make_thread(456)
    with _cvar:
        Thread._all[other_thread.id] = other_thread
    state.submit(callback, lambda result, error: finished.set(), unblock_timeout=0)
    state.enter_wait.set()
    assert running.wait(10)
    with _cvar:
        assert _cvar.wait_for(
            lambda: state.tracer._thread_can_run_while_stopped(other_thread), 10
        )
        assert not state.tracer._thread_can_run_while_stopped(state.thread)
        other_thread.current_frame = FakeFrame()
        with pytest.raises(ExecutionError, match="Thread is not suspended"):
            state.tracer.step(
                other_thread.id, "in", before_resume=lambda: pytest.fail("resumed")
            )
    state.tracer.resume()
    state.tracer._begin_stop(state.thread, "pause", python_frame=state.python_frame)
    with _cvar:
        assert not state.tracer._thread_can_run_while_stopped(other_thread)
    state.release.set()
    assert finished.wait(10)
    state.tracer.resume()
    state.worker.join(10)
    assert not state.tracer._running_thread_work


def test_partial_stop_does_not_retire_another_threads_evaluation(suspended_work, monkeypatch):
    state = suspended_work
    tracer = state.tracer
    peer, held = _make_thread(456), _make_thread(789)
    running, fire_timer, finished = (threading.Event() for _ in range(3))
    results = []
    timer_factory = tracer.inspection_timer

    def create_timer(timeout, callback):
        def on_timeout():
            if fire_timer.wait(10):
                callback()

        return timer_factory(timeout, on_timeout)

    monkeypatch.setattr(tracer, "inspection_timer", create_timer)
    with _cvar:
        Thread._all.update({thread.id: thread for thread in (peer, held)})

    def callback():
        running.set()
        assert state.release.wait(10)
        return state.frame.evaluate("application_local")

    def finish(result, error):
        results.append((result, error))
        finished.set()

    state.submit(callback, finish, unblock_timeout=0)
    state.enter_wait.set()
    try:
        assert running.wait(10)
        tracer._begin_stop(peer, "breakpoint", python_frame=FakeFrame(), all_threads=False)
        fire_timer.set()
        with _cvar:
            assert _cvar.wait_for(lambda: tracer._thread_can_run_while_stopped(held), 5)
            assert not tracer._thread_can_run_while_stopped(peer)
        tracer.resume(peer)
        assert StackFrame.get(state.frame.id) is state.frame
        state.release.set()
        assert finished.wait(5)
        assert results == [(42, None)]
    finally:
        fire_timer.set()
        state.release.set()


def test_suspension_generation_precedes_frame_publication(monkeypatch):
    tracer = type(global_tracer)()
    channel = SimpleNamespace(send_event=lambda *args: None)
    owner = _make_thread(123)
    frame_published = threading.Event()
    observed_generation = []

    class ObservedThread(FakeThread):
        @property
        def current_frame(self):
            return self._current_frame

        @current_frame.setter
        def current_frame(self, value):
            self._current_frame = value
            if value is not None:
                observed_generation.append(
                    tracer._suspended_thread_tokens.get(self)
                    is tracer._active_stop_token
                )
                frame_published.set()

    thread = ObservedThread()
    thread.id = 456
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(Thread, "_all", {owner.id: owner, thread.id: thread})
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(owner, "pause", python_frame=FakeFrame())

    worker = threading.Thread(
        target=tracer._suspend_this_thread, args=(FakeFrame(),), daemon=True
    )
    worker.start()
    try:
        assert frame_published.wait(10)
        assert observed_generation == [True]
    finally:
        tracer.resume()
        worker.join(10)
    assert not worker.is_alive()


def test_fork_reset_during_work_discards_inherited_registration(
    suspended_work, monkeypatch
):
    from debugpy.server.tracing import _state

    state = suspended_work
    tracer_module = importlib.import_module("debugpy.server.tracing.tracer")
    monkeypatch.setattr(tracer_module.Breakpoint, "reset_for_fork", lambda: None)
    monkeypatch.setattr(tracer_module.frameworks, "reset_for_fork", lambda adapter: None)
    monkeypatch.setattr(_state, "reset_for_fork", lambda: None)
    completed = threading.Event()
    errors = []

    def callback():
        state.tracer.reset_for_fork()
        return 42

    def finish(result, error):
        errors.append(error)
        completed.set()

    state.submit(callback, finish)
    state.enter_wait.set()
    assert completed.wait(10)
    state.worker.join(10)
    assert len(errors) == 1
    assert isinstance(errors[0], ValueError)
    assert state.frame.python_frame is None
    assert not state.tracer._running_thread_work
    assert not state.tracing_suspended_after


def test_concurrent_evaluations_keep_independent_unblocking_lifetimes(
    suspended_work, monkeypatch
):
    state = suspended_work
    fire_timers = threading.Event()
    waiting = threading.Event()
    releases = [threading.Event(), threading.Event()]
    running = [threading.Event(), threading.Event()]
    finished = [threading.Event(), threading.Event()]
    timers = []
    failures = []
    second = SimpleNamespace()
    original_wait = _cvar.wait

    timer_factory = state.tracer.inspection_timer

    def create_timer(timeout, callback):
        def on_timeout():
            if fire_timers.wait(10):
                callback()

        timer = timer_factory(timeout, on_timeout)
        timers.append(timer)
        return timer

    monkeypatch.setattr(state.tracer, "inspection_timer", create_timer)

    def wait(timeout=None):
        if threading.get_ident() == worker.ident:
            waiting.set()
        return original_wait(timeout)

    monkeypatch.setattr(_cvar, "wait", wait)

    def suspended():
        try:
            second.thread = Thread.from_python_thread(threading.current_thread())
            second.python_frame = sys._getframe()
            state.tracer._suspend_this_thread(second.python_frame)
        except BaseException as exc:
            failures.append(exc)

    def callback(index):
        running[index].set()
        assert releases[index].wait(10)

    worker = threading.Thread(target=suspended, daemon=True)
    worker.start()
    try:
        assert waiting.wait(10)
        observer = _make_thread(789)
        with _cvar:
            Thread._all[observer.id] = observer
        second.frame = StackFrame.from_python_frame(second.thread, second.python_frame)
        state.submit(
            lambda: callback(0),
            lambda result, error: finished[0].set(),
            unblock_timeout=0,
        )
        state.enter_wait.set()
        state.tracer.execute_on_suspended_thread(
            second.thread,
            lambda: callback(1),
            lambda result, error: finished[1].set(),
            channel=state.channel,
            frame=second.frame,
            unblock_timeout=0,
        )
        assert all(event.wait(10) for event in running)
        fire_timers.set()
        with _cvar:
            assert _cvar.wait_for(
                lambda: all(
                    work.lease is not None
                    for work in state.tracer._running_thread_work.values()
                ),
                10,
            )
            assert state.tracer._thread_can_run_while_stopped(observer)
            assert not state.tracer._thread_can_run_while_stopped(state.thread)
            assert not state.tracer._thread_can_run_while_stopped(second.thread)
        releases[0].set()
        assert finished[0].wait(10)
        with _cvar:
            assert state.tracer._thread_can_run_while_stopped(observer)
        releases[1].set()
        assert finished[1].wait(10)
        with _cvar:
            assert not state.tracer._thread_can_run_while_stopped(observer)
        assert len(timers) == 2
        assert all(not timer.is_alive() for timer in timers)
        scheduler = state.tracer._inspection_timers
        assert scheduler is not None and scheduler.is_debugpy_thread
    finally:
        fire_timers.set()
        for release in releases:
            release.set()
        state.tracer.resume()
        worker.join(10)
        assert not worker.is_alive()
        assert not failures


def _make_thread(thread_id=123):
    thread = FakeThread()
    thread.id = thread_id
    return thread


@pytest.fixture
def gui_stop(monkeypatch):
    tracer = type(global_tracer)()
    thread, peer = _make_thread(123), _make_thread(456)
    channel = SimpleNamespace(send_event=lambda *args: None)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (thread, peer)})
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)

    def pump():
        assert not _cvar._is_owned()
        assert tracer._engine.is_current_thread_tracing_suspended()
        assert tracer.is_dispatching_gui_events()

    gui = SimpleNamespace(
        channel=channel, interval=0.001, can_pump_on=lambda: True,
        pump=Mock(side_effect=pump), retire=Mock(), close=Mock(),
    )
    tracer.set_gui_session(gui)
    frame = fake_frame()
    token = tracer._begin_stop(thread, "pause", python_frame=frame, all_threads=False)
    stop = tracer._stop_coordinator.thread_publication_locked(thread)
    try:
        yield SimpleNamespace(
            tracer=tracer, gui=gui, thread=thread, peer=peer,
            frame=frame, token=token, stop=stop,
        )
    finally:
        tracer.close_gui_session()
        tracer.resume()


def test_gui_pumps_own_stop_after_another_threads_partial_stop(gui_stop):
    state = gui_stop
    tracer = state.tracer
    tracer._begin_stop(state.peer, "pause", python_frame=FakeFrame(), all_threads=False)
    assert tracer._stop_coordinator.active_publication is not state.stop
    assert state.stop.published
    failures = []
    original_pump = state.gui.pump.side_effect

    def pump():
        original_pump()
        assert threading.get_ident() == worker.ident
        assert tracer._begin_stop(state.thread, "breakpoint") is None
        assert not tracer._suspend_this_thread(state.frame, state.token)
        tracer.resume(state.thread)

    state.gui.pump.side_effect = pump

    def suspended():
        try:
            assert tracer._suspend_this_thread(state.frame, state.token)
        except BaseException as exc:
            failures.append(exc)

    worker = threading.Thread(target=suspended, daemon=True)
    worker.start()
    try:
        worker.join(10)
        assert not worker.is_alive()
        assert not failures
        state.gui.pump.assert_called_once_with()
        assert tracer.is_thread_suspended(state.peer)
        assert not tracer.is_thread_suspended(state.thread)
        assert not tracer.is_dispatching_gui_events()
        assert not tracer._engine.is_current_thread_tracing_suspended()
    finally:
        tracer.resume()
        worker.join(10)


@pytest.mark.parametrize(
    "invalidate", ["unpublished", "replaced", "resumed", "disconnected", "channel", "evaluation", "worker"]
)
def test_gui_rechecks_stop_and_session_before_pumping(gui_stop, invalidate):
    state = gui_stop
    tracer = state.tracer
    if invalidate == "unpublished":
        state.stop.published = False
    elif invalidate == "replaced":
        tracer._begin_stop(state.thread, "pause", python_frame=state.frame, all_threads=False)
    elif invalidate == "resumed":
        tracer.resume(state.thread)
    elif invalidate == "disconnected":
        tracer.close_gui_session()
    elif invalidate == "channel":
        state.gui.channel = object()
    elif invalidate == "evaluation":
        tracer.execute_on_suspended_thread(
            state.thread, lambda: None, lambda *args: None, channel=state.gui.channel
        )
    else:
        state.gui.can_pump_on = lambda: False

    tracer._pump_gui_events(state.gui, state.stop, state.thread)

    state.gui.pump.assert_not_called()
    assert not tracer.is_dispatching_gui_events()
    assert not tracer._engine.is_current_thread_tracing_suspended()


def test_retargeted_global_stop_preserves_gui_publication(gui_stop):
    state = gui_stop
    tracer = state.tracer
    token = tracer._begin_stop(state.thread, "pause", python_frame=state.frame)
    state.peer.current_frame = FakeFrame()
    with _cvar:
        del Thread._all[state.thread.id]
        retired, _ = tracer.forget_thread_locked(state.thread)
        stop = tracer._stop_coordinator.thread_publication_locked(state.peer)
    retired.clear()

    assert stop.thread is state.peer
    assert stop.token is token
    assert stop.all_threads
    assert stop.published
    tracer._pump_gui_events(state.gui, stop, state.peer)
    state.gui.pump.assert_called_once_with()


@pytest.fixture
def thread_request():
    messages = []
    stream = SimpleNamespace(
        name="thread-request", write_json=messages.append, close=lambda: None
    )
    channel = messaging.JsonMessageChannel(stream)

    def make(command, arguments):
        channel.handlers = (
            _InspectionHandlers()
            if command in ("stackTrace", "exceptionInfo")
            else _ExecutionControlHandlers()
        )
        channel.handlers._execution = type(global_tracer)()
        payload = messaging.MessageDict(None, arguments)
        request = messaging.Request(channel, 41 + len(messages), command, payload)
        payload.message = request
        return request, messages

    try:
        yield make
    finally:
        channel.close()


@pytest.mark.parametrize(
    "command", ["stepIn", "stepOut", "next", "goto", "stackTrace", "exceptionInfo"]
)
@pytest.mark.parametrize(
    "arguments",
    [
        {"threadId": 999},
        {"threadId": "999"},
    ],
    ids=["integer", "numeric-string"],
)
def test_thread_request_error_response(monkeypatch, thread_request, command, arguments):
    monkeypatch.setattr(Thread, "_all", {})
    request, messages = thread_request(command, arguments)

    request._handle()

    assert messages == [
        {
            "seq": 1,
            "type": "response",
            "request_seq": 41,
            "command": command,
            "success": False,
            "message": 'Invalid message: Unknown thread with "threadId":999',
        }
    ]
    assert request.response.body.cause is request


@pytest.mark.parametrize(
    "command", ["stepIn", "stepOut", "next", "goto", "stackTrace", "exceptionInfo"]
)
def test_thread_request_success_and_retired_id(monkeypatch, thread_request, command):
    thread = _make_thread()
    monkeypatch.setattr(Thread, "_all", {thread.id: thread})
    arguments = {"threadId": str(thread.id), "futureField": True}
    if command == "goto":
        arguments["targetId"] = 7
    request, messages = thread_request(command, arguments)
    handlers = request.channel.handlers
    calls = []
    callbacks = []
    body = {}

    def execute(actual_thread, *args, **kwargs):
        assert actual_thread is thread
        assert not _cvar._is_owned()
        calls.append(command)
        if command == "goto":
            assert request.response is None
            callbacks.append(args[-1])
        else:
            assert request.response.success

    def inspect():
        assert not _cvar._is_owned()
        calls.append(command)
        return snapshot if command == "stackTrace" else body

    handlers._tracer = SimpleNamespace(
        _engine=global_tracer._engine,
        step_in=execute, step_out=execute, step_over=execute, goto=execute,
        is_thread_suspended=lambda actual: actual is thread and actual.current_frame is not None,
    )
    execution = handlers._execution
    monkeypatch.setattr(execution, "step_in", execute)
    monkeypatch.setattr(execution, "step_out", execute)
    monkeypatch.setattr(execution, "step_over", execute)
    monkeypatch.setattr(execution, "goto", execute)
    monkeypatch.setattr(
        execution, "is_thread_suspended",
        lambda actual: actual is thread and actual.current_frame is not None,
    )
    if command in ("stepIn", "stepOut", "next"):
        thread.current_frame = FakeFrame()
    if command == "goto":
        source = Source("thread-request.py")
        thread.current_frame = SimpleNamespace(
            f_code=SimpleNamespace(co_filename=source.path)
        )
        handlers._goto_targets_map = SimpleNamespace(
            obtain_value=lambda target_id: (source, 10)
        )
    elif command == "stackTrace":
        body = {"stackFrames": [], "totalFrames": 0}
        snapshot = SimpleNamespace(frames=[], publish=lambda: [])
        thread.snapshot_stack_trace = inspect
        handlers._sources = None
    elif command == "exceptionInfo":
        body = {"exceptionId": "ValueError", "breakMode": "always"}
        monkeypatch.setattr(thread, "get_exception_info", inspect, raising=False)

    request._handle()
    if command == "goto":
        assert messages == []
        (finish,) = callbacks
        finish(None)
    expected = {
        "seq": 1,
        "type": "response",
        "request_seq": 41,
        "command": command,
        "success": True,
    }
    if body:
        expected["body"] = body
    assert messages == [expected]
    assert calls == [command]

    Thread._all.clear()
    retired_request, _ = thread_request(command, arguments)
    retired_request._handle()
    assert len(messages) == 2
    assert messages[-1]["success"] is False
    assert (
        messages[-1]["message"] == 'Invalid message: Unknown thread with "threadId":123'
    )
    assert calls == [command]


@pytest.mark.parametrize("command", ["stepIn", "stepOut", "next"])
@pytest.mark.parametrize("has_frame", [False, True])
def test_step_request_rejects_running_thread(monkeypatch, thread_request, command, has_frame):
    thread = _make_thread()
    if has_frame:
        thread.current_frame = FakeFrame()
    monkeypatch.setattr(Thread, "_all", {thread.id: thread})
    request, messages = thread_request(command, {"threadId": thread.id, "singleThread": True})
    step = Mock()
    request.channel.handlers._tracer = SimpleNamespace(
        is_thread_suspended=lambda actual: False,
        step_in=step, step_out=step, step_over=step,
    )
    execution = request.channel.handlers._execution
    monkeypatch.setattr(execution, "is_thread_suspended", lambda actual: False)
    monkeypatch.setattr(execution, "step_in", step)
    monkeypatch.setattr(execution, "step_out", step)
    monkeypatch.setattr(execution, "step_over", step)

    request._handle()

    step.assert_not_called()
    assert len(messages) == 1
    assert messages[0]["success"] is False
    assert messages[0]["message"].endswith("Thread is not suspended")


@pytest.mark.parametrize(
    "command,arguments,reason",
    [
        (
            command,
            {"threadId": 999, "granularity": "invalid"},
            "Unsupported stepping granularity: 'invalid'",
        )
        for command in ("stepIn", "stepOut", "next")
    ]
    + [
        (
            "stackTrace",
            {"threadId": 999, "startFrame": "bad"},
            '"startFrame" must be int',
        ),
        ("stackTrace", {"threadId": 999, "levels": "bad"}, '"levels" must be int'),
        ("stackTrace", {"threadId": 999, "format": []}, '"format" must be dict'),
        (
            "goto",
            {"threadId": 999, "targetId": "bad"},
            'Unknown thread with "threadId":999',
        ),
        (
            "stepIn",
            {"threadId": 999, "targetId": "bad"},
            'Unknown thread with "threadId":999',
        ),
    ],
    ids=[
        "step-in-granularity",
        "step-out-granularity",
        "next-granularity",
        "start-frame",
        "levels",
        "format",
        "goto-target",
        "step-in-target",
    ],
)
def test_thread_request_validation_order(
    monkeypatch, thread_request, command, arguments, reason
):
    monkeypatch.setattr(Thread, "_all", {})
    request, messages = thread_request(command, arguments)

    request._handle()

    assert len(messages) == 1
    assert messages[0]["success"] is False
    assert messages[0]["message"] == "Invalid message: " + reason


@pytest.mark.parametrize("command", ["continue", "stepIn", "stepOut", "next"])
@pytest.mark.parametrize("resume_all", [False, True])
@pytest.mark.parametrize("disconnect_at", ["continued", "response"])
def test_execution_response_survives_immediate_exit(
    monkeypatch, command, resume_all, disconnect_at
):
    tracer = type(global_tracer)()
    tracer.stepping_resumes_all_threads = resume_all
    thread = _make_thread()
    peer = _make_thread(456)
    messages = []

    class Stream:
        name = "test"
        closed = False

        def write_json(self, message):
            if disconnect_at == "response" and message["type"] == "response":
                self.closed = True
            if self.closed:
                raise messaging.NoMoreMessages(stream=self)
            messages.append(message)
            if message.get("event") == "continued":
                self.closed = True

    handlers = _ExecutionControlHandlers()
    handlers._execution = tracer
    channel = messaging.JsonMessageChannel(Stream(), handlers)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (thread, peer)})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(thread, "breakpoint", python_frame=FakeFrame())
    request = messaging.Request(
        channel, 1, command, messaging.MessageDict(None, {"threadId": thread.id})
    )

    request._handle()

    if disconnect_at == "response":
        assert request.response is None
        assert [message["event"] for message in messages] == ["stopped"]
    else:
        assert request.response is not None
        assert request.response.success
        assert [message["type"] for message in messages] == ["event", "response", "event"]
        assert messages[1]["success"]
        assert messages[2]["event"] == "continued"
    resumes_all = command == "continue" or resume_all
    if disconnect_at == "continued":
        assert messages[2]["body"]["allThreadsContinued"] is resumes_all
    if resumes_all:
        assert tracer._stopped_by is None
        assert not tracer._threads_allowed_to_run_while_stopped
    else:
        assert tracer._stopped_by is thread
        assert tracer._threads_allowed_to_run_while_stopped == {thread.id}


@pytest.mark.parametrize("error_kind", ["other_stream", "unexpected_error"])
def test_execution_response_does_not_swallow_other_errors(error_kind):
    error = (
        messaging.NoMoreMessages(stream=object())
        if error_kind == "other_stream"
        else RuntimeError("Response write failed")
    )

    class Stream:
        name = "test"

        def write_json(self, message):
            raise error

    handlers = _ExecutionControlHandlers()
    handlers._execution = SimpleNamespace(
        resume=lambda *, before_resume=None: before_resume(True)
        if before_resume is not None
        else None
    )
    channel = messaging.JsonMessageChannel(Stream(), handlers)
    request = messaging.Request(channel, 1, "continue", messaging.MessageDict(None, {}))

    with pytest.raises(type(error)) as exc:
        request._handle()

    assert exc.value is error


@pytest.mark.parametrize("reason", ["breakpoint", "function breakpoint", "pause"])
def test_other_stops_cancel_targeted_step_before_publishing(monkeypatch, reason):
    tracer = type(global_tracer)()
    thread = _make_thread()
    events = []

    class Channel:
        def send_event(self, event, body):
            assert not tracer._step_manager.has_step(thread)
            events.append((event, body["reason"]))

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    tracer._step_manager._set_step_locked(
        thread, StepIn(target=StepInTarget(id=-1, label="selected()", line=10))
    )
    tracer._begin_stop(thread, reason)
    assert events == [("stopped", reason)]


def test_continue_while_stopped_event_is_sent_does_not_rearm_stop(monkeypatch):
    tracer = type(global_tracer)()
    thread = _make_thread()
    events = []

    class Channel:
        def send_event(self, event, body):
            events.append(event)
            if event == "stopped":
                tracer.resume()

    monkeypatch.setattr(
        server,
        "adapter",
        lambda: FakeAdapter(Channel()),
    )
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )

    tracer._begin_stop(thread, "breakpoint")

    assert events == ["stopped", "continued"]
    assert tracer._stopped_by is None
    assert tracer._active_stop_token is None


def test_continue_before_stopped_event_is_sent_preserves_event_order(monkeypatch):
    tracer = type(global_tracer)()
    thread = _make_thread()
    events = []
    tracer_module = importlib.import_module("debugpy.server.tracing.tracer")
    original_log_info = tracer_module.log.info
    continue_requested = False

    class Channel:
        def send_event(self, event, body):
            events.append(event)

    def request_continue_before_send(*args, **kwargs):
        nonlocal continue_requested
        if not continue_requested:
            continue_requested = True
            tracer.resume()
        return original_log_info(*args, **kwargs)

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(tracer_module.log, "info", request_continue_before_send)
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )

    tracer._begin_stop(thread, "breakpoint")

    assert events == ["stopped", "continued"]
    assert tracer._stopped_by is None
    assert tracer._active_stop_token is None
    assert tracer._stop_publication is None


def test_single_thread_step_keeps_thread_runnable_during_publication(monkeypatch):
    tracer = type(global_tracer)()
    tracer.stepping_resumes_all_threads = False
    thread = _make_thread()
    peer = _make_thread(456)
    python_frame = FakeFrame()
    events = []

    class Channel:
        def send_event(self, event, body):
            events.append(event)
            if event == "stopped":
                tracer.step_over(thread)

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (thread, peer)})
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)

    tracer._begin_stop(thread, "breakpoint", python_frame=python_frame)

    assert events == ["stopped", "continued"]
    assert tracer._stopped_by is thread
    assert thread.id in tracer._threads_allowed_to_run_while_stopped
    assert tracer._stop_publication is None
    assert not tracer._suspend_this_thread(python_frame)

    step = tracer._step_manager.get_step(thread)
    assert step is not None
    assert step.origin is python_frame
    assert thread.current_frame is None


def test_single_thread_step_before_stopped_send_preserves_event_order(monkeypatch):
    tracer = type(global_tracer)()
    tracer.stepping_resumes_all_threads = False
    thread = _make_thread()
    peer = _make_thread(456)
    events = []
    tracer_module = importlib.import_module("debugpy.server.tracing.tracer")
    original_log_info = tracer_module.log.info
    step_requested = False

    class Channel:
        def send_event(self, event, body):
            events.append(
                (event, body["allThreadsContinued"] if event == "continued" else None)
            )

    def request_step_before_send(*args, **kwargs):
        nonlocal step_requested
        if not step_requested:
            step_requested = True
            tracer.step_over(thread)
        return original_log_info(*args, **kwargs)

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(tracer_module.log, "info", request_step_before_send)
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (thread, peer)})
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )

    tracer._begin_stop(thread, "breakpoint")

    assert events == [("stopped", None), ("continued", False)]
    assert tracer._stopped_by is thread


def test_new_stop_is_published_after_deferred_continued(monkeypatch):
    tracer = type(global_tracer)()
    first_thread = _make_thread(123)
    second_thread = _make_thread(456)
    events = []

    class Channel:
        def send_event(self, event, body):
            events.append((event, body["threadId"]))
            if event == "stopped" and body["threadId"] == first_thread.id:
                tracer.resume()
                tracer._begin_stop(second_thread, "breakpoint")

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )

    tracer._begin_stop(first_thread, "breakpoint")

    assert events == [
        ("stopped", first_thread.id),
        ("continued", first_thread.id),
        ("stopped", second_thread.id),
    ]
    assert tracer._stopped_by is second_thread
    assert tracer._active_stop_token is not None


def test_replacement_stop_does_not_suspend_publisher_or_use_stale_cleanup(
    monkeypatch,
):
    tracer = type(global_tracer)()
    thread = _make_thread()
    first_frame = FakeFrame()
    replacement_frame = FakeFrame()
    events = []
    result = {}

    class Channel:
        def send_event(self, event, body):
            events.append(event)
            if event == "stopped" and len(events) == 1:
                tracer.resume()
                replacement_token = tracer._begin_stop(
                    thread,
                    "breakpoint",
                    python_frame=replacement_frame,
                )
                result["publisher_suspend"] = tracer._suspend_this_thread(
                    replacement_frame,
                    replacement_token,
                )

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)

    def publish_first_stop():
        first_token = tracer._begin_stop(
            thread,
            "breakpoint",
            python_frame=first_frame,
        )
        result["stale_suspend"] = tracer._suspend_this_thread(
            first_frame,
            first_token,
        )

    publisher = threading.Thread(target=publish_first_stop, daemon=True)
    publisher.start()
    publisher.join(5)

    assert not publisher.is_alive()
    assert events == ["stopped", "continued", "stopped"]
    assert result == {
        "publisher_suspend": False,
        "stale_suspend": False,
    }
    replacement_token = tracer._active_stop_token
    assert replacement_token is not None
    assert tracer._stop_coordinator.pending_cleanup[thread] is replacement_token
    assert thread.current_frame is replacement_frame


def test_queue_owner_does_not_suspend_while_publishing_another_threads_stop(
    monkeypatch,
):
    tracer = type(global_tracer)()
    publisher_thread = _make_thread(123)
    stopped_thread = _make_thread(456)
    first_send_started = threading.Event()
    second_event_queued = threading.Event()
    release_first_send = threading.Event()
    physical_thread = threading.local()
    events = []
    result = {}

    class Channel:
        def send_event(self, event, body):
            events.append((event, body["threadId"]))
            if body["threadId"] == publisher_thread.id:
                first_send_started.set()
                assert release_first_send.wait(5)
            elif event == "stopped":
                result["publisher_suspend"] = tracer._suspend_this_thread(object())

    publisher = tracer._execution_event_publisher
    original_enqueue = publisher.enqueue_locked

    def enqueue_locked(event, body, channel, stop_token, publication=None):
        queued = original_enqueue(
            event,
            body,
            channel,
            stop_token,
            publication,
        )
        if event == "stopped" and body["threadId"] == stopped_thread.id:
            second_event_queued.set()
        return queued

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(publisher, "enqueue_locked", enqueue_locked)
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )
    monkeypatch.setattr(
        tracer,
        "_this_thread",
        lambda: physical_thread.dap_thread,
    )

    def publish_first_stop():
        physical_thread.dap_thread = publisher_thread
        tracer._begin_stop(publisher_thread, "breakpoint")

    def queue_second_stop():
        physical_thread.dap_thread = stopped_thread
        tracer._begin_stop(stopped_thread, "breakpoint")

    publishing = threading.Thread(target=publish_first_stop, daemon=True)
    publishing.start()
    assert first_send_started.wait(5)

    waiting_producer = threading.Thread(target=queue_second_stop, daemon=True)
    waiting_producer.start()
    assert second_event_queued.wait(5)
    release_first_send.set()

    publishing.join(5)
    waiting_producer.join(5)
    deadlocked = publishing.is_alive() or waiting_producer.is_alive()
    if deadlocked:
        tracer_module = importlib.import_module("debugpy.server.tracing.tracer")
        with tracer_module._cvar:
            tracer._stop_coordinator.end_stop_locked(tracer._active_stop_token)
            tracer_module._cvar.notify_all()
        publishing.join(5)
        waiting_producer.join(5)

    assert not deadlocked
    assert events == [
        ("stopped", publisher_thread.id),
        ("stopped", stopped_thread.id),
    ]
    assert result == {"publisher_suspend": False}


def test_expected_stop_token_does_not_end_replacement_stop(monkeypatch):
    tracer = type(global_tracer)()
    replacement_thread = _make_thread(456)
    events = []

    class Channel:
        def send_event(self, event, body):
            events.append((event, body["threadId"]))

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )

    tracer._begin_stop(replacement_thread, "breakpoint")
    replacement_token = tracer._active_stop_token
    tracer._end_stop(object())

    assert events == [("stopped", replacement_thread.id)]
    assert tracer._stopped_by is replacement_thread
    assert tracer._active_stop_token is replacement_token


def test_all_thread_step_emits_one_continued_event_after_stopped(monkeypatch):
    tracer = type(global_tracer)()
    thread = _make_thread()
    events = []

    class Channel:
        def send_event(self, event, body):
            events.append(event)
            if event == "stopped":
                tracer.step_over(thread)

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )

    tracer._begin_stop(thread, "breakpoint")

    assert events == ["stopped", "continued"]
    assert tracer._stopped_by is None
    assert tracer._active_stop_token is None
    assert tracer._stop_publication is None


def test_failed_stopped_event_rolls_back_stop_state(monkeypatch):
    tracer = type(global_tracer)()
    thread = _make_thread()
    python_frame = FakeFrame()
    thread.synthetic_frames.append(object())
    thread.current_exception = object()
    thread.current_exception_line = 10
    thread.current_exception_frame = python_frame

    class Channel:
        def send_event(self, event, body):
            raise RuntimeError("send failed")

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))

    with pytest.raises(RuntimeError, match="send failed"):
        tracer._begin_stop(thread, "breakpoint", python_frame=python_frame)

    assert tracer._stopped_by is None
    assert tracer._active_stop_token is None
    assert tracer._stop_publication is None
    assert thread.current_frame is None
    assert thread.synthetic_frames == []
    assert thread.current_exception is None
    assert thread.current_exception_line is None
    assert thread.current_exception_frame is None


def test_failed_stopped_event_after_resume_cleans_its_generation(monkeypatch):
    tracer = type(global_tracer)()
    thread = _make_thread()
    python_frame = FakeFrame()
    thread.synthetic_frames.append(object())

    class Channel:
        def send_event(self, event, body):
            if event == "stopped":
                tracer.resume()
                raise RuntimeError("send failed after resume")

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )

    with pytest.raises(RuntimeError, match="send failed after resume"):
        tracer._begin_stop(thread, "breakpoint", python_frame=python_frame)

    assert tracer._stopped_by is None
    assert tracer._active_stop_token is None
    assert thread not in tracer._stop_coordinator.pending_cleanup
    assert thread.current_frame is None
    assert thread.synthetic_frames == []


def test_failed_old_stop_preserves_replacement_generation(monkeypatch):
    tracer = type(global_tracer)()
    thread = _make_thread()
    first_frame = FakeFrame()
    replacement_frame = FakeFrame()
    stopped_sends = 0

    class Channel:
        def send_event(self, event, body):
            nonlocal stopped_sends
            if event != "stopped":
                return
            stopped_sends += 1
            if stopped_sends == 1:
                tracer.resume()
                tracer._begin_stop(
                    thread,
                    "breakpoint",
                    python_frame=replacement_frame,
                )
                raise RuntimeError("first stop failed")

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )

    with pytest.raises(RuntimeError, match="first stop failed"):
        tracer._begin_stop(thread, "breakpoint", python_frame=first_frame)

    assert stopped_sends == 2
    assert tracer._stopped_by is thread
    replacement_token = tracer._active_stop_token
    assert replacement_token is not None
    assert tracer._stop_coordinator.pending_cleanup[thread] is replacement_token
    assert thread.current_frame is replacement_frame


def test_queued_send_failure_is_reported_to_its_producer(monkeypatch):
    tracer = type(global_tracer)()
    first_thread = _make_thread(123)
    second_thread = _make_thread(456)
    first_send_started = threading.Event()
    release_first_send = threading.Event()
    second_event_queued = threading.Event()
    results = {}

    class Channel:
        def send_event(self, event, body):
            if event != "stopped":
                return
            if body["threadId"] == first_thread.id:
                first_send_started.set()
                assert release_first_send.wait(5)
            else:
                raise RuntimeError("second stop failed")

    original_enqueue = tracer._execution_event_publisher.enqueue_locked

    def enqueue_and_signal(event, body, channel, stop_token, publication=None):
        queued = original_enqueue(
            event,
            body,
            channel,
            stop_token,
            publication,
        )
        if event == "stopped" and body["threadId"] == second_thread.id:
            second_event_queued.set()
        return queued

    def begin_stop(name, thread):
        try:
            tracer._begin_stop(thread, "breakpoint")
        except Exception as exc:
            results[name] = exc
        else:
            results[name] = None

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )
    monkeypatch.setattr(
        tracer._execution_event_publisher,
        "enqueue_locked",
        enqueue_and_signal,
    )

    first = threading.Thread(target=begin_stop, args=("first", first_thread))
    second = threading.Thread(target=begin_stop, args=("second", second_thread))
    first.start()
    assert first_send_started.wait(5)
    second.start()
    assert second_event_queued.wait(5)
    release_first_send.set()
    first.join(5)
    second.join(5)

    assert not first.is_alive()
    assert not second.is_alive()
    assert results["first"] is None
    assert isinstance(results["second"], RuntimeError)
    assert str(results["second"]) == "second stop failed"


def test_reentrant_send_failure_uses_asynchronous_failure_policy(monkeypatch):
    tracer = type(global_tracer)()
    first_thread = _make_thread(123)
    second_thread = _make_thread(456)
    errors = []
    reentrant_result = []

    class Channel:
        def send_event(self, event, body):
            if event != "stopped":
                return
            if body["threadId"] == first_thread.id:
                tracer.resume()
                try:
                    tracer._begin_stop(second_thread, "breakpoint")
                except Exception as exc:
                    reentrant_result.append(exc)
                else:
                    reentrant_result.append(None)
            else:
                raise RuntimeError("second stop failed")

    tracer_module = importlib.import_module("debugpy.server.tracing.tracer")
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(tracer_module.log, "error", errors.append)
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )

    tracer._begin_stop(first_thread, "breakpoint")

    assert reentrant_result == [None]
    assert errors == [
        "Reentrant execution event 'stopped' failed asynchronously: "
        "RuntimeError('second stop failed')"
    ]
    assert tracer._stopped_by is None
    assert second_thread not in tracer._stop_coordinator.pending_cleanup


def test_canceled_stop_is_cleaned_up_before_suspension(monkeypatch):
    tracer = type(global_tracer)()
    thread = _make_thread()
    python_frame = FakeFrame()
    synthetic_frame = object()
    initialized_steps = []
    events = []

    class Channel:
        def send_event(self, event, body):
            events.append(event)

    thread.synthetic_frames.append(synthetic_frame)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(
        tracer._step_manager,
        "initialize_step_origin",
        lambda stopped_thread, frame: initialized_steps.append(
            (stopped_thread, frame)
        ),
    )

    tracer._begin_stop(thread, "breakpoint", python_frame=python_frame)
    tracer.resume()

    assert not tracer._suspend_this_thread(python_frame)
    assert events == ["stopped", "continued"]
    assert thread.current_frame is None
    assert thread.synthetic_frames == []
    assert initialized_steps == [(thread, python_frame)]


def test_allowed_thread_preserves_frame_captured_for_stack_inspection(monkeypatch):
    tracer = type(global_tracer)()
    thread = _make_thread()
    stopped_thread = _make_thread(456)
    inspection_frame = object()
    events = []

    class Channel:
        def send_event(self, event, body):
            events.append(event)

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(
        tracer._engine,
        "on_execution_state_changed",
        lambda: None,
    )
    tracer._begin_stop(stopped_thread, "breakpoint")
    tracer.allow_thread_to_run(thread.id)
    thread.current_frame = inspection_frame
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)

    assert not tracer._suspend_this_thread(object())
    assert events == ["stopped"]
    assert thread.current_frame is inspection_frame


@pytest.mark.parametrize("event", ["return", "yield"])
def test_monitoring_value_capture_does_not_invoke_user_repr(monkeypatch, event):
    tracer = type(global_tracer)()
    thread = _make_thread()
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(
        tracer._engine, "is_current_thread_tracing_suspended", lambda: False
    )
    tracer._step_manager._set_step_locked(thread, StepIn())

    class Unformattable:
        def __repr__(self):
            pytest.fail("Tracing must not format returned or yielded objects")

    value = Unformattable()
    callback = getattr(tracer, f"_trace_py_{event}")
    callback(test_monitoring_value_capture_does_not_invoke_user_repr.__code__, 0, value)

    assert list(thread.return_values.values()) == [value]


def test_execution_settings_reset_for_each_session(monkeypatch):
    from debugpy.server import api

    tracer = type(global_tracer)()
    monkeypatch.setattr(tracer, "start", lambda: None)
    monkeypatch.setattr("debugpy.server.frameworks.activate", lambda *args: None)
    monkeypatch.setattr(api, "_config", api._config.copy())

    class Stream:
        name = "session settings"

        def write_json(self, message):
            pass

    handler = Adapter.__new__(Adapter)
    handler._tracer = tracer
    handler._redirect_output = False
    handler.connected_event = threading.Event()
    handler.channel = messaging.JsonMessageChannel(Stream(), handler)
    for sequence, (start_command, arguments) in enumerate(
        [
            (
                "launch",
                {"steppingResumesAllThreads": False, "stopAllThreadsOnSuspend": False},
            ),
            ("attach", {}),
        ],
        1,
    ):
        handler._has_started = False
        handler._start_request = messaging.Request(
            handler.channel, sequence * 2, start_command,
            messaging.MessageDict(None, arguments),
        )
        request = messaging.Request(
            handler.channel, sequence * 2 + 1, "configurationDone",
            messaging.MessageDict(None, {}),
        )
        handler.configurationDone_request(request)
        assert tracer.stepping_resumes_all_threads is (sequence == 2)
        assert tracer.stop_all_threads_on_suspend is (sequence == 2)


@pytest.mark.parametrize("stop_all", [False, True])
def test_stop_scope_follows_session_setting(monkeypatch, stop_all):
    tracer = type(global_tracer)()
    tracer.stop_all_threads_on_suspend = stop_all
    first, second = _make_thread(123), _make_thread(456)
    events = []
    monkeypatch.setattr(
        server, "adapter",
        lambda: FakeAdapter(SimpleNamespace(send_event=lambda *args: events.append(args))),
    )
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (first, second)})

    tracer._begin_stop(first, "breakpoint", python_frame=fake_frame())

    assert tracer.is_thread_suspended(first)
    assert tracer._stop_coordinator.should_suspend_locked(second) is stop_all
    assert events[-1][1]["allThreadsStopped"] is stop_all


@pytest.mark.parametrize("operation", ["step_in", "step_over", "step_out"])
@pytest.mark.parametrize("single_thread", [False, True])
def test_step_enables_suspended_stack_before_resuming(
    monkeypatch, operation, single_thread
):
    tracer = type(global_tracer)()
    thread, peer = _make_thread(123), _make_thread(456)
    caller = fake_frame(filename="/app/caller.py")
    origin = fake_frame(filename="/app/callee.py", f_back=caller)
    enabled = []
    monkeypatch.setattr(
        server, "adapter",
        lambda: FakeAdapter(SimpleNamespace(send_event=lambda *args: None)),
    )
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (thread, peer)})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(thread, "pause", python_frame=origin)
    # A peer's frame is not part of the stepping stack and must not be walked.
    peer.current_frame = object()

    def enable_code(code):
        assert not _cvar._is_owned()
        assert tracer._stop_coordinator.should_wait_locked(thread)
        assert thread.current_frame is origin
        enabled.append(code)

    monkeypatch.setattr(tracer._engine, "enable_code_tracing", enable_code)

    getattr(tracer, operation)(thread, single_thread=single_thread)

    assert enabled == [origin.f_code, caller.f_code]
    assert not tracer.is_thread_suspended(thread)


@pytest.mark.parametrize("step_method", ["step_in", "step_over", "step_out"])
@pytest.mark.parametrize(
    "single_thread, legacy_resume_all, stop_all",
    [
        pytest.param(None, False, False, id="legacy-single-local-stop"),
        pytest.param(None, False, True, id="legacy-single-global-stop"),
        pytest.param(None, True, False, id="legacy-all-local-stop"),
        pytest.param(None, True, True, id="legacy-all-global-stop"),
        pytest.param(False, False, False, id="all-overrides-single-local-stop"),
        pytest.param(False, False, True, id="all-overrides-single-global-stop"),
        pytest.param(True, True, True, id="single-overrides-all-global-stop"),
    ],
)
def test_step_completion_scope_is_independent_of_legacy_resume_scope(
    monkeypatch, step_method, single_thread, legacy_resume_all, stop_all
):
    tracer = type(global_tracer)()
    tracer.stepping_resumes_all_threads = legacy_resume_all
    tracer.stop_all_threads_on_suspend = stop_all
    first, second, third = [_make_thread(i) for i in (123, 456, 789)]
    events = []
    monkeypatch.setattr(
        server, "adapter",
        lambda: FakeAdapter(SimpleNamespace(send_event=lambda *args: events.append(args))),
    )
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (first, second, third)})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(third, "breakpoint", python_frame=fake_frame(), all_threads=True)
    origin = fake_frame(lineno=10)
    first.current_frame = origin
    tracer.resume(second)

    getattr(tracer, step_method)(first, single_thread=single_thread)
    resume_all = legacy_resume_all if single_thread is None else not single_thread
    assert tracer.is_thread_suspended(third) is not resume_all
    completed = fake_frame() if step_method == "step_out" else origin
    origin.f_lineno += 1
    assert tracer._step_manager.check_step_completion(first, completed)
    tracer._begin_stop(first, "step", python_frame=completed)

    expected_all_stop = stop_all and single_thread is not True
    assert tracer.is_thread_suspended(first)
    assert tracer._stop_coordinator.should_suspend_locked(second) is expected_all_stop
    assert events[-1][1]["allThreadsStopped"] is expected_all_stop


def test_pause_ignores_thread_id(monkeypatch):
    thread = _make_thread()
    monkeypatch.setattr(Thread, "_all", {thread.id: thread})

    class Stream:
        name = "pause target"

        def write_json(self, message):
            pass

    handler = _ExecutionControlHandlers()
    handler._execution = SimpleNamespace(pause=Mock())
    channel = messaging.JsonMessageChannel(Stream(), handler)
    request = messaging.Request(
        channel, 1, "pause", messaging.MessageDict(None, {"threadId": 999999})
    )

    request._handle()

    assert request.response.success
    handler._execution.pause.assert_called_once_with()


@pytest.mark.parametrize("single_thread", [None, False, True])
def test_continue_only_validates_target_for_single_thread_requests(
    monkeypatch, single_thread
):
    tracer = type(global_tracer)()
    thread = _make_thread()
    messages = []

    class Stream:
        name = "stale continue target"

        def write_json(self, message):
            messages.append(message)

    handler = _ExecutionControlHandlers()
    handler._execution = tracer
    channel = messaging.JsonMessageChannel(Stream(), handler)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {thread.id: thread})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(thread, "breakpoint", python_frame=fake_frame())
    arguments = {"threadId": 999999}
    if single_thread is not None:
        arguments["singleThread"] = single_thread
    request = messaging.Request(
        channel, 1, "continue", messaging.MessageDict(None, arguments)
    )

    request._handle()

    assert request.response.success is (not single_thread)
    assert tracer.is_thread_suspended(thread) is bool(single_thread)
    if not single_thread:
        assert request.response.body["allThreadsContinued"] is True
        assert messages[-1]["event"] == "continued"


@pytest.mark.parametrize("peer_held", [False, True])
def test_single_thread_continue_of_running_target_only_responds(monkeypatch, peer_held):
    tracer = type(global_tracer)()
    target, peer = _make_thread(123), _make_thread(456)
    messages = []

    class Stream:
        name = "already running continue target"

        def write_json(self, message):
            messages.append(message)

    handler = _ExecutionControlHandlers()
    handler._execution = tracer
    channel = messaging.JsonMessageChannel(Stream(), handler)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (target, peer)})
    if peer_held:
        tracer._begin_stop(
            peer, "breakpoint", python_frame=fake_frame(), all_threads=False
        )
    messages.clear()
    request = messaging.Request(
        channel,
        1,
        "continue",
        messaging.MessageDict(None, {"threadId": target.id, "singleThread": True}),
    )

    handler.continue_request(request)

    assert len(messages) == 1
    assert messages[0]["type"] == "response"
    assert request.response.body["allThreadsContinued"] is (not peer_held)
    assert tracer.is_thread_suspended(peer) is peer_held


def test_single_thread_continue_keeps_target_parked_until_response(monkeypatch):
    tracer = type(global_tracer)()
    target = _make_thread()
    origin = fake_frame()
    parked = threading.Event()
    response_started = threading.Event()
    release_response = threading.Event()
    waited_again = threading.Event()
    resumed = threading.Event()
    errors = []
    original_wait = _cvar.wait

    def wait(*args, **kwargs):
        parked.set()
        if response_started.is_set():
            waited_again.set()
        return original_wait(*args, **kwargs)

    class Stream:
        name = "blocked continue response"

        def write_json(self, message):
            assert not _cvar._is_owned()
            if message["type"] == "response":
                response_started.set()
                assert release_response.wait(5)

    handler = _ExecutionControlHandlers()
    handler._execution = tracer
    channel = messaging.JsonMessageChannel(Stream(), handler)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {target.id: target})
    monkeypatch.setattr(tracer, "_this_thread", lambda: target)
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    monkeypatch.setattr(_cvar, "wait", wait)
    tracer._begin_stop(target, "pause", python_frame=origin)
    request = messaging.Request(
        channel,
        1,
        "continue",
        messaging.MessageDict(None, {"threadId": target.id, "singleThread": True}),
    )

    def suspend():
        try:
            tracer._suspend_this_thread(origin)
            resumed.set()
        except BaseException as exc:
            errors.append(exc)

    def continue_target():
        try:
            handler.continue_request(request)
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=suspend)
    responder = threading.Thread(target=continue_target)
    worker.start()
    try:
        assert parked.wait(5)
        responder.start()
        assert response_started.wait(5)
        with _cvar:
            _cvar.notify_all()
        assert waited_again.wait(5)
        assert not resumed.is_set()
        assert target.current_frame is origin
    finally:
        release_response.set()
        if responder.ident is not None:
            responder.join(10)
        tracer.resume()
        worker.join(10)

    assert not worker.is_alive()
    assert not responder.is_alive()
    assert not errors
    assert resumed.is_set()
    assert request.response.success
    assert not tracer._stop_coordinator.pending_resumes


@pytest.mark.parametrize("error_kind", ["other_stream", "unexpected_error"])
@pytest.mark.parametrize("keep_peer_held", [False, True])
def test_failed_single_thread_continue_response_keeps_target_stopped(
    monkeypatch, error_kind, keep_peer_held
):
    tracer = type(global_tracer)()
    target, peer = _make_thread(123), _make_thread(456)
    origin = fake_frame()
    events = []
    error = (
        messaging.NoMoreMessages(stream=object())
        if error_kind == "other_stream"
        else RuntimeError("Response write failed")
    )

    class Stream:
        name = "failed continue response"

        def write_json(self, message):
            if message["type"] == "response":
                raise error
            events.append(message["event"])

    handler = _ExecutionControlHandlers()
    handler._execution = tracer
    channel = messaging.JsonMessageChannel(Stream(), handler)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (target, peer)})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(target, "pause", python_frame=origin)
    assert tracer._stop_coordinator.thread_publication_locked(target).published
    if not keep_peer_held:
        tracer.resume(peer)
    events.clear()
    request = messaging.Request(
        channel,
        1,
        "continue",
        messaging.MessageDict(None, {"threadId": target.id, "singleThread": True}),
    )

    with pytest.raises(type(error)) as exc:
        handler.continue_request(request)

    assert exc.value is error
    assert tracer.is_thread_suspended(target)
    assert tracer._stop_coordinator.thread_publication_locked(target).published
    assert target.current_frame is origin
    assert tracer._stop_coordinator.should_suspend_locked(peer) is keep_peer_held
    assert not tracer._stop_coordinator.pending_resumes
    assert not events


@pytest.mark.parametrize("fail_stopped", [False, True])
def test_reentrant_continue_completes_or_discards_response_barrier(
    monkeypatch, fail_stopped
):
    tracer = type(global_tracer)()
    target = _make_thread()
    messages = []
    request = None

    class Stream:
        name = "reentrant continue response"

        def write_json(self, message):
            messages.append(message)
            if message.get("event") == "stopped":
                assert handler.continue_request(request) is messaging.NO_RESPONSE
                assert request.response is None
                assert tracer._stop_coordinator.pending_resumes
                if fail_stopped:
                    raise RuntimeError("Stopped write failed")

    handler = _ExecutionControlHandlers()
    handler._execution = tracer
    channel = messaging.JsonMessageChannel(Stream(), handler)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {target.id: target})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    request = messaging.Request(
        channel,
        1,
        "continue",
        messaging.MessageDict(None, {"threadId": target.id, "singleThread": True}),
    )

    if fail_stopped:
        with pytest.raises(RuntimeError, match="Stopped write failed"):
            tracer._begin_stop(target, "pause", python_frame=fake_frame())
        assert request.response is None
        assert len(messages) == 1
    else:
        tracer._begin_stop(target, "pause", python_frame=fake_frame())
        assert request.response.success
        assert [m.get("event", m["type"]) for m in messages] == [
            "stopped",
            "response",
            "continued",
        ]
    assert target.current_frame is None
    assert not tracer._stop_coordinator.pending_resumes
    assert tracer._stopped_by is None


@pytest.mark.parametrize("stop_target", [False, True])
def test_continue_response_preserves_reentrant_replacement_stop(
    monkeypatch, stop_target
):
    tracer = type(global_tracer)()
    target, peer = _make_thread(123), _make_thread(456)
    replacement = target if stop_target else peer
    replacement_frame = fake_frame()
    messages = []

    class Stream:
        name = "replacement during continue response"

        def write_json(self, message):
            messages.append(message)
            if message["type"] == "response":
                tracer._begin_stop(
                    replacement, "breakpoint", python_frame=replacement_frame
                )

    handler = _ExecutionControlHandlers()
    handler._execution = tracer
    channel = messaging.JsonMessageChannel(Stream(), handler)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (target, peer)})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(target, "pause", python_frame=fake_frame())
    tracer.resume(peer)
    messages.clear()
    request = messaging.Request(
        channel,
        1,
        "continue",
        messaging.MessageDict(None, {"threadId": target.id, "singleThread": True}),
    )

    handler.continue_request(request)

    assert [m.get("event", m["type"]) for m in messages] == [
        "response",
        "continued",
        "stopped",
    ]
    assert request.response.body["allThreadsContinued"] is True
    assert messages[1]["body"]["allThreadsContinued"] is True
    assert tracer.is_thread_suspended(replacement)
    assert replacement.current_frame is replacement_frame
    assert not tracer._stop_coordinator.pending_resumes


@pytest.mark.parametrize(
    "command, single_thread, legacy_resume_all",
    [
        pytest.param("continue", False, True, id="continue-all"),
        pytest.param("continue", True, True, id="continue-single"),
        pytest.param("next", False, False, id="next-all-overrides-default"),
        pytest.param("next", True, True, id="next-single-overrides-default"),
        pytest.param("stepIn", False, False, id="stepIn-all-overrides-default"),
        pytest.param("stepIn", True, True, id="stepIn-single-overrides-default"),
        pytest.param("stepOut", False, False, id="stepOut-all-overrides-default"),
        pytest.param("stepOut", True, True, id="stepOut-single-overrides-default"),
    ],
)
def test_explicit_execution_scope_overrides_session_default(
    monkeypatch, command, single_thread, legacy_resume_all
):
    tracer = type(global_tracer)()
    tracer.stepping_resumes_all_threads = legacy_resume_all
    thread, other = _make_thread(123), _make_thread(456)
    messages = []

    class Stream:
        name = "execution scope"

        def write_json(self, message):
            messages.append(message)

    handlers = _ExecutionControlHandlers()
    handlers._execution = tracer
    channel = messaging.JsonMessageChannel(Stream(), handlers)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {thread.id: thread, other.id: other})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(thread, "breakpoint", python_frame=FakeFrame())
    other.current_frame = FakeFrame()
    request = messaging.Request(
        channel,
        1,
        command,
        messaging.MessageDict(
            None, {"threadId": thread.id, "singleThread": single_thread}
        ),
    )

    request._handle()

    assert request.response.success
    assert [message["type"] for message in messages] == ["event", "response", "event"]
    assert messages[-1]["body"]["allThreadsContinued"] is not single_thread
    if command == "continue":
        assert request.response.body["allThreadsContinued"] is not single_thread
    assert tracer.is_thread_suspended(other) is single_thread
    assert thread.current_frame is None


def test_independent_execution_and_evaluation_permissions(monkeypatch):
    tracer = type(global_tracer)()
    first, second, third = [_make_thread(i) for i in (123, 456, 789)]
    channel = FakeAdapter(SimpleNamespace(send_event=lambda *args: None))
    monkeypatch.setattr(server, "adapter", lambda: channel)
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (first, second, third)})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(third, "breakpoint", python_frame=FakeFrame())
    first.current_frame = second.current_frame = FakeFrame()

    tracer.step_over(first, single_thread=True)
    tracer.resume(second)
    lease = tracer.resume_other_threads(third.id)
    tracer.re_suspend_other_threads(lease)

    assert tracer._threads_allowed_to_run_while_stopped == {first.id, second.id}
    assert tracer.is_thread_suspended(third)
    assert not tracer._stop_coordinator.should_suspend_locked(first)
    assert not tracer._stop_coordinator.should_suspend_locked(second)
    # A single-thread resume does not grant permission to newly created threads.
    assert tracer._stop_coordinator.should_suspend_locked(_make_thread(999))


def test_independent_step_completions_preserve_other_resume_permissions(monkeypatch):
    tracer = type(global_tracer)()
    first, second, third = [_make_thread(i) for i in (123, 456, 789)]
    events = []
    monkeypatch.setattr(
        server,
        "adapter",
        lambda: FakeAdapter(
            SimpleNamespace(send_event=lambda *args: events.append(args))
        ),
    )
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (first, second, third)})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(third, "breakpoint", python_frame=fake_frame())
    frames = [fake_frame(lineno=10), fake_frame(lineno=20)]
    for thread, frame in zip((first, second), frames):
        thread.current_frame = frame
        tracer.step_over(thread, single_thread=True)

    frames[0].f_lineno += 1
    assert tracer._step_manager.check_step_completion(first, frames[0])
    tracer._begin_stop(first, "step", python_frame=frames[0])
    assert tracer.is_thread_suspended(first)
    assert tracer.is_thread_suspended(third)
    assert not tracer._stop_coordinator.should_suspend_locked(second)
    assert events[-1][1]["allThreadsStopped"] is False

    frames[1].f_lineno += 1
    assert tracer._step_manager.check_step_completion(second, frames[1])
    tracer._begin_stop(second, "step", python_frame=frames[1])
    assert tracer.is_thread_suspended(first)
    assert tracer.is_thread_suspended(second)
    assert events[-1][1]["allThreadsStopped"] is True


def test_partial_stops_resume_independently_and_preserve_inspection(monkeypatch):
    tracer = type(global_tracer)()
    first, second = _make_thread(123), _make_thread(456)
    events = []
    monkeypatch.setattr(
        server,
        "adapter",
        lambda: FakeAdapter(
            SimpleNamespace(send_event=lambda *args: events.append(args))
        ),
    )
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(first, "pause", python_frame=FakeFrame(), all_threads=False)
    tracer._begin_stop(second, "pause", python_frame=FakeFrame(), all_threads=False)
    second_frame = second.current_frame

    assert not tracer.all_threads_continued_after_resume(first)
    tracer.resume(first)
    assert second.current_frame is second_frame
    assert tracer.is_thread_suspended(second)
    assert tracer.all_threads_continued_after_resume(second)
    tracer.resume(second)

    assert tracer._stopped_by is None
    assert [body.get("allThreadsContinued") for name, body in events] == [
        None,
        None,
        False,
        True,
    ]
    assert all(
        body["allThreadsStopped"] is False for name, body in events if name == "stopped"
    )


def test_stale_evaluation_cannot_unblock_a_new_stop(monkeypatch):
    tracer = type(global_tracer)()
    first, second = _make_thread(123), _make_thread(456)
    monkeypatch.setattr(
        server,
        "adapter",
        lambda: FakeAdapter(SimpleNamespace(send_event=lambda *args: None)),
    )
    monkeypatch.setattr(Thread, "_all", {first.id: first, second.id: second})
    old_token = tracer._begin_stop(first, "breakpoint", python_frame=FakeFrame())
    old_lease = tracer.resume_other_threads(first.id, old_token)
    tracer._begin_stop(first, "breakpoint", python_frame=FakeFrame())

    tracer.resume_other_threads(first.id, old_token)
    tracer.re_suspend_other_threads(old_lease)

    assert tracer._stop_coordinator.should_suspend_locked(second)
    assert not tracer._stop_coordinator.temporary_permissions


def test_failed_partial_stop_preserves_another_threads_stop(monkeypatch):
    tracer = type(global_tracer)()
    first, second = _make_thread(123), _make_thread(456)

    class Channel:
        def send_event(self, name, body):
            if body["threadId"] == second.id:
                raise RuntimeError("partial stop failed")

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    tracer._begin_stop(first, "pause", python_frame=FakeFrame(), all_threads=False)
    first_token = tracer._active_stop_token
    with pytest.raises(RuntimeError, match="partial stop failed"):
        tracer._begin_stop(second, "pause", python_frame=FakeFrame(), all_threads=False)

    assert tracer._active_stop_token is first_token
    assert tracer.is_thread_suspended(first)
    assert not tracer._stop_coordinator.should_suspend_locked(second)


def test_last_individual_continue_releases_the_global_stop(monkeypatch):
    tracer = type(global_tracer)()
    first, second = _make_thread(123), _make_thread(456)
    events = []
    monkeypatch.setattr(
        server,
        "adapter",
        lambda: FakeAdapter(
            SimpleNamespace(send_event=lambda *args: events.append(args))
        ),
    )
    monkeypatch.setattr(Thread, "_all", {first.id: first, second.id: second})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(first, "breakpoint", python_frame=FakeFrame())
    second.current_frame = FakeFrame()

    assert not tracer.all_threads_continued_after_resume(first)
    tracer.resume(first)
    assert tracer.all_threads_continued_after_resume(second)
    tracer.resume(second)

    assert events[-1] == (
        "continued",
        {"threadId": second.id, "allThreadsContinued": True},
    )
    assert tracer._stopped_by is None
    assert not tracer._stop_coordinator.should_suspend_locked(_make_thread(999))


def test_nested_evaluation_leases_preserve_independent_continues(monkeypatch):
    tracer = type(global_tracer)()
    first, second, third = [_make_thread(i) for i in (123, 456, 789)]
    monkeypatch.setattr(
        server,
        "adapter",
        lambda: FakeAdapter(SimpleNamespace(send_event=lambda *args: None)),
    )
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (first, second, third)})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    tracer._begin_stop(third, "breakpoint", python_frame=FakeFrame())
    first_lease = tracer.resume_other_threads(third.id)
    second_lease = tracer.resume_other_threads(third.id)

    tracer.resume(first)
    tracer.re_suspend_other_threads(first_lease)
    assert not tracer._stop_coordinator.should_suspend_locked(second)
    tracer.re_suspend_other_threads(second_lease)
    assert not tracer._stop_coordinator.should_suspend_locked(first)
    assert tracer._stop_coordinator.should_suspend_locked(second)


def test_temporary_lease_unblocks_late_and_spawned_peers_on_global_stop(monkeypatch):
    tracer = type(global_tracer)()
    owner = _make_thread(123)
    threads = {owner.id: owner}
    monkeypatch.setattr(
        server,
        "adapter",
        lambda: FakeAdapter(SimpleNamespace(send_event=lambda *args: None)),
    )
    monkeypatch.setattr(Thread, "_all", threads)
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)

    stop_token = tracer._begin_stop(owner, "breakpoint", python_frame=FakeFrame())
    coordinator = tracer._stop_coordinator
    assert coordinator.all_threads_stopped_locked()

    # No peers exist in Thread.enumerate() when the timeout fires.
    lease = tracer.resume_other_threads(owner.id, stop_token, frozenset({stop_token}))
    assert lease is not None
    assert not coordinator.all_threads_stopped_locked()
    assert coordinator.should_suspend_locked(owner)

    # A peer registering or spawning after the lease is granted must be allowed.
    late_peer = _make_thread(456)
    threads[late_peer.id] = late_peer
    assert not coordinator.should_suspend_locked(late_peer)
    assert late_peer.id in tracer._threads_allowed_to_run_while_stopped

    # A newer partial stop on a peer must still hold that peer suspended.
    partial_peer = _make_thread(789)
    threads[partial_peer.id] = partial_peer
    tracer._begin_stop(
        partial_peer, "pause", python_frame=FakeFrame(), all_threads=False
    )
    assert coordinator.should_suspend_locked(partial_peer)
    assert not coordinator.should_suspend_locked(late_peer)

    # Revoking temporary permission for a peer keeps it suspended under the lease.
    coordinator.revoke_temporary_permissions_locked(late_peer.id)
    assert coordinator.should_suspend_locked(late_peer)

    # Another thread spawning under the still-active global lease is unblocked
    # until the lease is released, then suspends again.
    spawned = _make_thread(999)
    threads[spawned.id] = spawned
    assert not coordinator.should_suspend_locked(spawned)
    tracer.re_suspend_other_threads(lease)
    assert coordinator.should_suspend_locked(spawned)
    assert coordinator.all_threads_stopped_locked()


def test_failed_global_stop_does_not_keep_a_new_partial_stop_global(monkeypatch):
    tracer = type(global_tracer)()
    first, second = _make_thread(123), _make_thread(456)

    class Channel:
        def send_event(self, name, body):
            if body["threadId"] == first.id:
                tracer._begin_stop(
                    second, "pause", python_frame=FakeFrame(), all_threads=False
                )
                raise RuntimeError("global stop failed")

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    with pytest.raises(RuntimeError, match="global stop failed"):
        tracer._begin_stop(first, "breakpoint", python_frame=FakeFrame())

    assert tracer.is_thread_suspended(second)
    assert not tracer._stop_coordinator.should_suspend_locked(first)
    assert not tracer._stop_coordinator.should_suspend_locked(_make_thread(789))


@pytest.mark.parametrize("command", ["resume", "step_over", "step_in", "step_out"])
def test_selected_execution_only_invalidates_its_threads_inspection(
    monkeypatch, command
):
    tracer = type(global_tracer)()
    first, second = _make_thread(123), _make_thread(456)
    monkeypatch.setattr(
        server,
        "adapter",
        lambda: FakeAdapter(SimpleNamespace(send_event=lambda *args: None)),
    )
    monkeypatch.setattr(Thread, "_all", {first.id: first, second.id: second})
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(VariableContainer, "_all", {})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    frames = []
    containers = []
    for thread in (first, second):
        thread.current_frame = fake_frame(f_locals={"value": [1, 2]})
        frame = StackFrame(thread, thread.current_frame)
        target = StepInTarget(id=-thread.id, label="selected()", line=1)
        frame.step_in_targets = [target]
        thread.step_in_targets[target.id] = (frame, target)
        frames.append(frame)
        containers.append(frame.scopes()[0])
    tracer._begin_stop(first, "breakpoint", python_frame=first.current_frame)

    options = {} if command == "resume" else {"single_thread": True}
    getattr(tracer, command)(first, **options)

    assert StackFrame.get(frames[0].id) is None
    assert VariableContainer.get(containers[0].id) is None
    assert not first.step_in_targets
    assert StackFrame.get(frames[1].id) is frames[1]
    assert VariableContainer.get(containers[1].id) is containers[1]
    assert -second.id in second.step_in_targets
    assert tracer.is_thread_suspended(second)


@pytest.mark.parametrize("already_suppressed", [False, True])
@pytest.mark.parametrize("operation", ["stack_trace", "resume_cleanup"])
def test_stack_inspection_and_resume_cleanup_only_suppress_their_own_thread(
    monkeypatch, already_suppressed, operation
):
    tracer = type(global_tracer)()
    thread = _make_thread()
    observed = []

    def collect_stack(*args):
        assert tracer._engine.is_current_thread_tracing_suspended()
        peer = threading.Thread(
            target=lambda: observed.append(
                tracer._engine.is_current_thread_tracing_suspended()
            )
        )
        peer.start()
        peer.join(5)
        assert not peer.is_alive()
        return []

    monkeypatch.setattr(Thread, "_all", {thread.id: thread})
    if already_suppressed:
        tracer._engine.suspend_current_thread_tracing()

    if operation == "stack_trace":
        thread.snapshot_stack_trace = lambda: SimpleNamespace(
            frames=collect_stack(), publish=list
        )
        handler = _InspectionHandlers()
        handler._tracer = tracer
        handler._sources = None
        handler._send_new_module_events = lambda frames: None
        handler._send_source_events = lambda: None
        request = messaging.Request(
            None, 1, "stackTrace", messaging.MessageDict(None, {"threadId": thread.id})
        )
        assert handler.stackTrace_request(request) == {"stackFrames": [], "totalFrames": 0}
    else:
        monkeypatch.setattr(StackFrame, "invalidate", collect_stack)
        with _cvar:
            tracer._clear_resumed_thread_locked(thread)

    assert observed == [False]
    assert tracer._engine.is_current_thread_tracing_suspended() is already_suppressed


@pytest.mark.parametrize(
    "timeout_during_evaluation, newer_peer_stop",
    [
        pytest.param(True, False, id="active-current-stop"),
        pytest.param(True, True, id="active-new-peer-stop"),
        pytest.param(False, False, id="late-callback"),
    ],
)
@pytest.mark.parametrize("fails", [False, True])
def test_inspection_timeout_cannot_leave_late_or_unowned_permissions(
    monkeypatch, timeout_during_evaluation, newer_peer_stop, fails
):
    tracer = type(global_tracer)()
    first, second, third = [_make_thread(i) for i in (123, 456, 789)]
    monkeypatch.setattr(
        server,
        "adapter",
        lambda: FakeAdapter(SimpleNamespace(send_event=lambda *args: None)),
    )
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (first, second, third)})
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(VariableContainer, "_all", {})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    monkeypatch.setenv("PYDEVD_UNBLOCK_THREADS_ON_VARIABLES_TIMEOUT", "0")
    monkeypatch.delenv("DEBUGPY_UNBLOCK_THREADS_ON_VARIABLES_TIMEOUT", raising=False)
    tracer._begin_stop(third, "breakpoint", python_frame=fake_frame())
    frame = StackFrame(third, third.current_frame)
    tracer.resume(first)
    timers = []

    class Timer:
        ident = None

        def __init__(self, timeout, callback):
            self.callback = callback
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            pass

    def evaluate(expression):
        if newer_peer_stop:
            tracer._begin_stop(
                second, "pause", python_frame=fake_frame(), all_threads=False
            )
        if timeout_during_evaluation:
            timers[0].callback()
            assert (
                tracer._stop_coordinator.should_suspend_locked(second)
                is newer_peer_stop
            )
        if fails:
            raise ValueError("inspection failed")
        return 42

    class Container(VariableContainer):
        def variables(self, *args):
            yield Variable(frame, "value", evaluate("42"), ValueFormat())

    monkeypatch.setattr(tracer, "inspection_timer", Timer)
    handler = _InspectionHandlers()
    handler._tracer = tracer
    request = messaging.Request(
        None, 1, "variables",
        messaging.MessageDict(None, {"variablesReference": Container(frame).id}),
    )

    if fails:
        with pytest.raises(ValueError, match="inspection failed"):
            handler.variables_request(request)
    else:
        assert handler.variables_request(request)["variables"][0]["value"] == "42"
    if not timeout_during_evaluation:
        timers[0].callback()

    assert not tracer._stop_coordinator.temporary_permissions
    assert not tracer._stop_coordinator.should_suspend_locked(first)
    assert tracer.is_thread_suspended(third)
    assert tracer._stop_coordinator.should_suspend_locked(second)


@pytest.mark.parametrize(
    "environment, expected",
    [
        ({}, -1.0),
        ({"PYDEVD_UNBLOCK_THREADS_TIMEOUT": "-1"}, -1.0),
        ({"PYDEVD_UNBLOCK_THREADS_TIMEOUT": "0"}, 0.0),
        ({"PYDEVD_UNBLOCK_THREADS_TIMEOUT": "0.05"}, 0.05),
        (
            {"DEBUGPY_UNBLOCK_THREADS_TIMEOUT": "0.2", "PYDEVD_UNBLOCK_THREADS_TIMEOUT": "0"},
            0.2,
        ),
        (
            {"DEBUGPY_UNBLOCK_THREADS_TIMEOUT": "-1", "PYDEVD_UNBLOCK_THREADS_TIMEOUT": "0"},
            -1.0,
        ),
        ({"PYDEVD_UNBLOCK_THREADS_TIMEOUT": "invalid"}, -1.0),
        ({"PYDEVD_UNBLOCK_THREADS_TIMEOUT": "inf"}, -1.0),
        ({"PYDEVD_UNBLOCK_THREADS_TIMEOUT": "1e100"}, -1.0),
    ],
)
def test_inspection_timeout_environment_compatibility(monkeypatch, environment, expected):
    from debugpy.server.adapters._inspection import _unblock_timeout

    for name in ("DEBUGPY_UNBLOCK_THREADS_TIMEOUT", "PYDEVD_UNBLOCK_THREADS_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)

    assert _unblock_timeout("UNBLOCK_THREADS_TIMEOUT", -1.0) == expected


def test_variable_formatting_keeps_inspection_unblock_lease(monkeypatch):
    tracer = type(global_tracer)()
    owner, peer = _make_thread(123), _make_thread(456)
    monkeypatch.setattr(
        server, "adapter",
        lambda: FakeAdapter(SimpleNamespace(send_event=lambda *args: None)),
    )
    monkeypatch.setattr(Thread, "_all", {t.id: t for t in (owner, peer)})
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(VariableContainer, "_all", {})
    monkeypatch.delenv("DEBUGPY_UNBLOCK_THREADS_ON_VARIABLES_TIMEOUT", raising=False)
    monkeypatch.delenv("PYDEVD_UNBLOCK_THREADS_ON_VARIABLES_TIMEOUT", raising=False)
    tracer._begin_stop(owner, "breakpoint", python_frame=fake_frame())
    frame = StackFrame(owner, owner.current_frame)
    timers = []
    enumerated = False

    class Timer:
        ident = None

        def __init__(self, timeout, callback):
            assert timeout == 3.0
            self.callback = callback
            self.cancelled = False
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

    class NeedsPeer:
        def __repr__(self):
            assert enumerated
            assert not timers[0].cancelled
            timers[0].callback()
            assert not tracer._stop_coordinator.should_suspend_locked(peer)
            return "formatted"

    class Container(VariableContainer):
        def variables(self, *args):
            nonlocal enumerated
            yield Variable(frame, "value", NeedsPeer(), ValueFormat())
            enumerated = True

    monkeypatch.setattr(tracer, "inspection_timer", Timer)
    handler = _InspectionHandlers()
    handler._tracer = tracer
    request = messaging.Request(
        None, 1, "variables",
        messaging.MessageDict(None, {"variablesReference": Container(frame).id}),
    )

    assert handler.variables_request(request)["variables"][0]["value"] == "formatted"
    assert timers[0].cancelled
    assert tracer._stop_coordinator.should_suspend_locked(peer)
    assert not tracer._stop_coordinator.temporary_permissions


@pytest.mark.parametrize("frame", [None, SimpleNamespace(thread=None)])
def test_unowned_inspection_does_not_unblock_peers(monkeypatch, frame):
    handler = _InspectionHandlers()

    def unexpected_timer(*args):
        pytest.fail("Inspection without an owning thread must not release peers")

    handler._tracer = SimpleNamespace(inspection_timer=unexpected_timer)
    with handler._unblock_other_threads(frame, 0):
        pass


def test_inspection_timer_reuses_scheduler_cancels_cleanly_and_joins_in_flight():
    import gc
    import weakref

    class ClosurePayload:
        pass

    tracer = type(global_tracer)()
    entered = threading.Event()
    release = threading.Event()
    gc_was_enabled = gc.isenabled()
    try:
        payload = ClosurePayload()
        payload_ref = weakref.ref(payload)
        t1 = tracer.inspection_timer(60.0, lambda p=payload: bool(p))
        t2 = tracer.inspection_timer(60.0, lambda: None)
        t1.start()
        t2.start()
        assert t1.ident is not None
        assert t1._scheduler is t2._scheduler
        assert t1.is_alive() and t2.is_alive()

        gc.collect()
        gc.disable()
        del payload
        t1.cancel()
        t2.cancel()
        t1.join(1.0)
        t2.join(1.0)
        assert not t1.is_alive() and not t2.is_alive()
        assert payload_ref() is None
        if gc_was_enabled:
            gc.enable()

        def blocking_callback():
            entered.set()
            assert release.wait(5.0)

        t3 = tracer.inspection_timer(0.0, blocking_callback)
        t3.start()
        assert entered.wait(5.0)
        assert t3.is_alive()
        t3.cancel()
        t3.join(0.02)
        assert t3.is_alive()
        release.set()
        t3.join(5.0)
        assert not t3.is_alive()
    finally:
        release.set()
        if gc_was_enabled and not gc.isenabled():
            gc.enable()
        tracer.stop_thread_reaper()
        if tracer._inspection_timers is not None:
            tracer._inspection_timers.join(5.0)


@pytest.mark.parametrize(
    "operation",
    ["step_over", "step_in", "step_out", "continue", "legacy_step"],
)
@pytest.mark.parametrize(
    "peer_kind, expected_all_continued",
    [
        pytest.param("live", False, id="live-unregistered-peer"),
        pytest.param("starting", False, id="starting-limbo-peer"),
        pytest.param("hidden", True, id="hidden-debugpy-peer"),
        pytest.param("untraced", True, id="explicitly-untraced-peer"),
        pytest.param("none", True, id="no-peer"),
    ],
)
def test_single_thread_resume_syncs_unregistered_live_peer(
    monkeypatch, operation, peer_kind, expected_all_continued
):
    class PythonThread(threading.Thread):
        def __init__(self, ident, *, hidden=False, name="worker"):
            super().__init__(name=name)
            self._ident = ident
            if hidden:
                self.is_debugpy_thread = True

        def is_alive(self):
            return self._ident is not None

    tracer = type(global_tracer)()
    messages = []

    class Stream:
        name = "single-thread-sync"

        def write_json(self, message):
            messages.append(message)

    handlers = _ExecutionControlHandlers()
    handlers._execution = tracer
    channel = messaging.JsonMessageChannel(Stream(), handlers)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)

    owner_pythread = PythonThread(1001, name="owner")
    owner = Thread.from_python_thread(owner_pythread)
    live_threads = [owner_pythread]
    peer_pythread = None
    untraced_thread = None

    if peer_kind == "live":
        peer_pythread = PythonThread(2002, name="unregistered-worker")
        live_threads.append(peer_pythread)
    elif peer_kind == "starting":
        peer_pythread = PythonThread(None, name="starting-worker")
        live_threads.append(peer_pythread)
    elif peer_kind == "hidden":
        peer_pythread = PythonThread(2002, hidden=True, name="hidden-worker")
        live_threads.append(peer_pythread)
    elif peer_kind == "untraced":
        peer_pythread = PythonThread(2002, name="untraced-worker")
        untraced_thread = Thread.from_python_thread(peer_pythread)
        untraced_thread.is_traced = False
        live_threads.append(peer_pythread)

    enumerated = 0

    def enumerate_threads():
        nonlocal enumerated
        assert not _cvar._is_owned()
        enumerated += 1
        return list(live_threads)

    monkeypatch.setattr(threading, "enumerate", enumerate_threads)
    tracer._begin_stop(owner, "breakpoint", python_frame=fake_frame())
    messages.clear()

    # Side-effect-free query must match without mutating Thread._all.
    registered_before = set(Thread._all)
    assert (
        tracer.all_threads_continued_after_resume(owner)
        is expected_all_continued
    )
    assert set(Thread._all) == registered_before
    assert enumerated == 1

    if operation == "continue":
        request = messaging.Request(
            channel,
            1,
            "continue",
            messaging.MessageDict(None, {"threadId": owner.id, "singleThread": True}),
        )
        request._handle()
        assert request.response.success
        assert request.response.body["allThreadsContinued"] is expected_all_continued
    elif operation == "legacy_step":
        tracer.stepping_resumes_all_threads = False
        tracer.step_over(owner)
    else:
        getattr(tracer, operation)(owner, single_thread=True)

    assert enumerated == 2
    continued_events = [
        message["body"]
        for message in messages
        if message["type"] == "event" and message["event"] == "continued"
    ]
    assert continued_events == [
        {"threadId": owner.id, "allThreadsContinued": expected_all_continued}
    ]
    coordinator = tracer._stop_coordinator
    if expected_all_continued:
        assert coordinator.global_publication is None
        assert tracer._stopped_by is None
    else:
        assert coordinator.global_publication is not None
        assert not coordinator.should_suspend_locked(owner)
    if peer_kind == "live":
        peers = [
            thread
            for thread in Thread.enumerate()
            if thread.python_thread is peer_pythread
        ]
        assert len(peers) == 1
        assert coordinator.should_suspend_locked(peers[0])
    elif peer_kind in ("starting", "hidden"):
        assert all(
            thread.python_thread is not peer_pythread
            for thread in Thread._all.values()
        )
    elif peer_kind == "untraced":
        assert untraced_thread not in Thread.enumerate()


@pytest.mark.parametrize("command", ["step_over", "step_in", "step_out"])
def test_all_thread_step_skips_live_thread_sync(monkeypatch, command):
    tracer = type(global_tracer)()
    thread = _make_thread()
    events = []
    monkeypatch.setattr(
        server,
        "adapter",
        lambda: FakeAdapter(
            SimpleNamespace(send_event=lambda *args: events.append(args))
        ),
    )
    monkeypatch.setattr(Thread, "_all", {thread.id: thread})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    monkeypatch.setattr(
        threading,
        "enumerate",
        lambda: pytest.fail("All-thread steps must not enumerate live threads"),
    )
    tracer._begin_stop(thread, "breakpoint", python_frame=fake_frame())
    events.clear()

    getattr(tracer, command)(thread)

    assert events == [
        ("continued", {"threadId": thread.id, "allThreadsContinued": True})
    ]


def test_write_json_ignores_post_flush_logging_error(monkeypatch):
    import io

    writer = io.BytesIO()
    stream = messaging.JsonIOStream(io.BytesIO(), writer, "post-flush-log")
    monkeypatch.setattr(
        stream,
        "_log_message",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            RecursionError("maximum recursion depth exceeded")
        ),
    )

    payload = {"type": "event", "event": "stopped", "body": {"reason": "exception"}}
    stream.write_json(payload)

    assert b'"event": "stopped"' in writer.getvalue()


def test_end_stop_holds_parked_thread_until_refresh_and_continued(monkeypatch):
    tracer = type(global_tracer)()
    tracer._started = True
    thread = _make_thread()
    frame = fake_frame()
    parked = threading.Event()
    refresh_started = threading.Event()
    release_refresh = threading.Event()
    waited_during_refresh = threading.Event()
    continued_started = threading.Event()
    release_continued = threading.Event()
    waited_during_continued = threading.Event()
    resumed = threading.Event()
    observed = {}
    errors = []
    original_wait = _cvar.wait
    in_resume = False

    def wait(*args, **kwargs):
        parked.set()
        if continued_started.is_set():
            waited_during_continued.set()
        elif refresh_started.is_set():
            waited_during_refresh.set()
        return original_wait(*args, **kwargs)

    class Channel:
        def send_event(self, event, body):
            if event == "continued":
                continued_started.set()
                assert release_continued.wait(5)

    def on_execution_state_changed():
        if not in_resume:
            return
        with _cvar:
            observed["has_active_stop"] = tracer._has_active_stop()
            if hasattr(tracer._engine, "_requested_event_demand_locked"):
                demand = tracer._engine._requested_event_demand_locked(active_idents=())
                observed["demand"] = demand
        refresh_started.set()
        assert release_refresh.wait(5)

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(Thread, "_all", {thread.id: thread})
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(
        tracer._engine, "on_execution_state_changed", on_execution_state_changed
    )
    monkeypatch.setattr(_cvar, "wait", wait)

    token = tracer._begin_stop(thread, "breakpoint", python_frame=frame)

    def suspend():
        try:
            assert tracer._suspend_this_thread(frame, token)
            resumed.set()
        except BaseException as exc:
            errors.append(exc)

    def run_resume():
        try:
            tracer.resume()
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=suspend, daemon=True)
    resumer = threading.Thread(target=run_resume, daemon=True)
    worker.start()
    try:
        assert parked.wait(5)
        in_resume = True
        resumer.start()
        assert refresh_started.wait(5)
        assert observed["has_active_stop"] is False
        if "demand" in observed:
            assert observed["demand"].stop_entry_lines is False
            assert observed["demand"].global_events == 0
        with _cvar:
            _cvar.notify_all()
        assert waited_during_refresh.wait(5)
        assert not resumed.is_set()
        assert thread.current_frame is None
        assert thread not in tracer._suspended_thread_tokens

        release_refresh.set()
        assert continued_started.wait(5)
        with _cvar:
            _cvar.notify_all()
        assert waited_during_continued.wait(5)
        assert not resumed.is_set()
        assert thread.current_frame is None

        release_continued.set()
        resumer.join(5)
        worker.join(5)
    finally:
        release_refresh.set()
        release_continued.set()
        if resumer.ident is not None:
            resumer.join(5)
        tracer.resume()
        worker.join(5)

    assert not worker.is_alive()
    assert not resumer.is_alive()
    assert not errors
    assert resumed.is_set()
    assert not tracer._stop_coordinator.pending_releases
    assert not tracer._stop_coordinator.global_release_barriers


@pytest.mark.parametrize("with_before_resume", [False, True])
def test_single_thread_resume_holds_target_until_refresh_and_continued(
    monkeypatch, with_before_resume
):
    tracer = type(global_tracer)()
    target = _make_thread(123)
    peer = _make_thread(456)
    frame = fake_frame()
    parked = threading.Event()
    refresh_started = threading.Event()
    release_refresh = threading.Event()
    waited_during_refresh = threading.Event()
    continued_started = threading.Event()
    release_continued = threading.Event()
    waited_during_continued = threading.Event()
    resumed = threading.Event()
    observed = {}
    errors = []
    original_wait = _cvar.wait
    in_resume = False

    def wait(*args, **kwargs):
        parked.set()
        if continued_started.is_set() and not with_before_resume:
            waited_during_continued.set()
        elif refresh_started.is_set():
            waited_during_refresh.set()
        return original_wait(*args, **kwargs)

    class Channel:
        def send_event(self, event, body):
            if event == "continued" and not with_before_resume:
                continued_started.set()
                assert release_continued.wait(5)

    def on_execution_state_changed():
        if not in_resume:
            return
        with _cvar:
            observed["has_active_stop"] = tracer._has_active_stop()
            observed["peer_should_wait"] = tracer._stop_coordinator.should_wait_locked(
                peer
            )
        refresh_started.set()
        assert release_refresh.wait(5)

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(Thread, "_all", {target.id: target})
    monkeypatch.setattr(tracer, "_this_thread", lambda: target)
    monkeypatch.setattr(
        tracer._engine, "on_execution_state_changed", on_execution_state_changed
    )
    monkeypatch.setattr(_cvar, "wait", wait)

    token = tracer._begin_stop(target, "breakpoint", python_frame=frame)

    def suspend():
        try:
            assert tracer._suspend_this_thread(frame, token)
            resumed.set()
        except BaseException as exc:
            errors.append(exc)

    def run_resume():
        try:
            tracer.resume(
                target,
                before_resume=(lambda _all: None) if with_before_resume else None,
            )
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=suspend, daemon=True)
    resumer = threading.Thread(target=run_resume, daemon=True)
    worker.start()
    try:
        assert parked.wait(5)
        in_resume = True
        resumer.start()
        assert refresh_started.wait(5)
        assert observed == {"has_active_stop": False, "peer_should_wait": False}
        with _cvar:
            _cvar.notify_all()
        assert waited_during_refresh.wait(5)
        assert not resumed.is_set()
        assert target.current_frame is None

        release_refresh.set()
        if not with_before_resume:
            assert continued_started.wait(5)
            with _cvar:
                _cvar.notify_all()
            assert waited_during_continued.wait(5)
            assert not resumed.is_set()
            release_continued.set()
        resumer.join(5)
        worker.join(5)
    finally:
        release_refresh.set()
        release_continued.set()
        if resumer.ident is not None:
            resumer.join(5)
        tracer.resume()
        worker.join(5)

    assert not worker.is_alive()
    assert not resumer.is_alive()
    assert not errors
    assert resumed.is_set()
    assert not tracer._stop_coordinator.pending_resumes
    assert not tracer._stop_coordinator.pending_releases
    assert not tracer._stop_coordinator.global_release_barriers


@pytest.mark.parametrize("resume_all", [False, True])
def test_step_resume_holds_threads_until_refresh_and_continued(monkeypatch, resume_all):
    tracer = type(global_tracer)()
    tracer.stepping_resumes_all_threads = resume_all
    target = _make_thread(123)
    peer = _make_thread(456)
    frame = fake_frame()
    parked = threading.Event()
    phase2_refresh_started = threading.Event()
    release_phase2_refresh = threading.Event()
    waited_during_refresh = threading.Event()
    continued_started = threading.Event()
    release_continued = threading.Event()
    waited_during_continued = threading.Event()
    resumed = threading.Event()
    observed = {}
    errors = []
    original_wait = _cvar.wait
    step_refresh_calls = 0
    in_step = False

    def wait(*args, **kwargs):
        parked.set()
        if continued_started.is_set():
            waited_during_continued.set()
        elif phase2_refresh_started.is_set():
            waited_during_refresh.set()
        return original_wait(*args, **kwargs)

    class Channel:
        def send_event(self, event, body):
            if event == "continued":
                continued_started.set()
                assert release_continued.wait(5)

    def on_execution_state_changed():
        nonlocal step_refresh_calls
        if not in_step:
            return
        step_refresh_calls += 1
        if step_refresh_calls == 2:
            with _cvar:
                observed["has_active_stop"] = tracer._has_active_stop()
            phase2_refresh_started.set()
            assert release_phase2_refresh.wait(5)

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(Thread, "_all", {target.id: target, peer.id: peer})
    monkeypatch.setattr(tracer, "_this_thread", lambda: target)
    monkeypatch.setattr(tracer._engine, "enable_frames_tracing", lambda frames: None)
    monkeypatch.setattr(
        tracer._engine, "on_execution_state_changed", on_execution_state_changed
    )
    monkeypatch.setattr(_cvar, "wait", wait)

    token = tracer._begin_stop(target, "breakpoint", python_frame=frame)

    def suspend():
        try:
            assert tracer._suspend_this_thread(frame, token)
            resumed.set()
        except BaseException as exc:
            errors.append(exc)

    def run_step():
        try:
            tracer.step_over(target)
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=suspend, daemon=True)
    stepper = threading.Thread(target=run_step, daemon=True)
    worker.start()
    try:
        assert parked.wait(5)
        in_step = True
        stepper.start()
        assert phase2_refresh_started.wait(5)
        assert observed["has_active_stop"] is (not resume_all)
        with _cvar:
            _cvar.notify_all()
        assert waited_during_refresh.wait(5)
        assert not resumed.is_set()
        assert target.current_frame is None

        release_phase2_refresh.set()
        assert continued_started.wait(5)
        with _cvar:
            _cvar.notify_all()
        assert waited_during_continued.wait(5)
        assert not resumed.is_set()

        release_continued.set()
        stepper.join(5)
        worker.join(5)
    finally:
        release_phase2_refresh.set()
        release_continued.set()
        if stepper.ident is not None:
            stepper.join(5)
        tracer.resume()
        worker.join(5)

    assert not worker.is_alive()
    assert not stepper.is_alive()
    assert not errors
    assert resumed.is_set()
    assert not tracer._stop_coordinator.pending_releases
    assert not tracer._stop_coordinator.global_release_barriers


def test_failed_step_holds_thread_during_cleanup_refresh(monkeypatch):
    tracer = type(global_tracer)()
    target = _make_thread(123)
    frame = fake_frame()
    parked = threading.Event()
    cleanup_refresh_started = threading.Event()
    release_cleanup_refresh = threading.Event()
    waited_during_cleanup = threading.Event()
    resumed = threading.Event()
    errors = []
    original_wait = _cvar.wait
    refresh_calls = 0
    in_step = False

    def wait(*args, **kwargs):
        parked.set()
        if cleanup_refresh_started.is_set():
            waited_during_cleanup.set()
        return original_wait(*args, **kwargs)

    class Channel:
        def send_event(self, event, body):
            pass

    def fail_arm(frames):
        with _cvar:
            tracer._stop_coordinator.end_stop_locked(tracer._active_stop_token)
        raise RuntimeError("arm failed")

    def on_execution_state_changed():
        nonlocal refresh_calls
        if not in_step:
            return
        refresh_calls += 1
        if refresh_calls == 2:
            cleanup_refresh_started.set()
            assert release_cleanup_refresh.wait(5)

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(Thread, "_all", {target.id: target})
    monkeypatch.setattr(tracer, "_this_thread", lambda: target)
    monkeypatch.setattr(tracer._engine, "enable_frames_tracing", fail_arm)
    monkeypatch.setattr(
        tracer._engine, "on_execution_state_changed", on_execution_state_changed
    )
    monkeypatch.setattr(_cvar, "wait", wait)

    token = tracer._begin_stop(target, "breakpoint", python_frame=frame)

    def suspend():
        try:
            assert tracer._suspend_this_thread(frame, token)
            resumed.set()
        except BaseException as exc:
            errors.append(exc)

    def run_step():
        try:
            tracer.step_over(target)
        except RuntimeError as exc:
            errors.append(exc)

    worker = threading.Thread(target=suspend, daemon=True)
    stepper = threading.Thread(target=run_step, daemon=True)
    worker.start()
    try:
        assert parked.wait(5)
        in_step = True
        stepper.start()
        assert cleanup_refresh_started.wait(5)
        with _cvar:
            _cvar.notify_all()
        assert waited_during_cleanup.wait(5)
        assert not resumed.is_set()
        release_cleanup_refresh.set()
        stepper.join(5)
        worker.join(5)
    finally:
        release_cleanup_refresh.set()
        if stepper.ident is not None:
            stepper.join(5)
        tracer.resume()
        worker.join(5)

    assert not worker.is_alive()
    assert not stepper.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], RuntimeError)
    assert resumed.is_set()
    assert not tracer._stop_coordinator.pending_releases
    assert not tracer._stop_coordinator.global_release_barriers


def test_release_barrier_handles_concurrent_drainer_and_refresh_error(monkeypatch):
    # Case 1: Concurrent drainer completes continued before on_execution_state_changed
    # finishes, even while an unrelated barrier exists for another thread.
    tracer = type(global_tracer)()
    thread = _make_thread(123)
    other = _make_thread(456)
    frame = fake_frame()
    parked = threading.Event()
    refresh_started = threading.Event()
    release_refresh = threading.Event()
    waited_after_drain = threading.Event()
    continued_sent = threading.Event()
    resumed = threading.Event()
    errors = []
    original_wait = _cvar.wait
    in_resume = False

    def wait(*args, **kwargs):
        parked.set()
        if continued_sent.is_set():
            waited_after_drain.set()
        return original_wait(*args, **kwargs)

    class Channel:
        def send_event(self, event, body):
            if event == "continued":
                continued_sent.set()

    def on_execution_state_changed():
        if not in_resume:
            return
        refresh_started.set()
        assert release_refresh.wait(5)

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(Thread, "_all", {thread.id: thread})
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(
        tracer._engine, "on_execution_state_changed", on_execution_state_changed
    )
    monkeypatch.setattr(_cvar, "wait", wait)

    token = tracer._begin_stop(thread, "breakpoint", python_frame=frame)
    unrelated_barrier = object()
    with _cvar:
        tracer._stop_coordinator.add_release_barrier_locked(
            unrelated_barrier, threads=(other,)
        )

    def suspend():
        try:
            assert tracer._suspend_this_thread(frame, token)
            resumed.set()
        except BaseException as exc:
            errors.append(exc)

    def run_resume():
        try:
            tracer.resume()
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=suspend, daemon=True)
    resumer = threading.Thread(target=run_resume, daemon=True)
    worker.start()
    try:
        assert parked.wait(5)
        in_resume = True
        resumer.start()
        assert refresh_started.wait(5)

        # Drain the queued continued event from another thread while refresh blocks.
        with _cvar:
            queued = tracer._execution_event_publisher._events[0]
        tracer._execution_event_publisher.publish(queued)
        assert continued_sent.is_set()
        assert waited_after_drain.wait(5)
        assert not resumed.is_set()

        release_refresh.set()
        resumer.join(5)
        worker.join(5)
    finally:
        release_refresh.set()
        with _cvar:
            tracer._stop_coordinator.remove_release_barrier_locked(unrelated_barrier)
            _cvar.notify_all()
        if resumer.ident is not None:
            resumer.join(5)
        tracer.resume()
        worker.join(5)

    assert not worker.is_alive()
    assert not resumer.is_alive()
    assert not errors
    assert resumed.is_set()
    assert not tracer._stop_coordinator.pending_releases
    assert not tracer._stop_coordinator.global_release_barriers

    # Case 2: Exception in on_execution_state_changed cleans up all release barriers.
    tracer2 = type(global_tracer)()
    thread2 = _make_thread(789)
    frame2 = fake_frame()
    parked2 = threading.Event()
    resumed2 = threading.Event()
    errors2 = []
    fail_refresh = False

    def wait2(*args, **kwargs):
        parked2.set()
        return original_wait(*args, **kwargs)

    def maybe_fail_refresh():
        if fail_refresh:
            raise RuntimeError("refresh failed")

    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(Channel()))
    monkeypatch.setattr(Thread, "_all", {thread2.id: thread2})
    monkeypatch.setattr(tracer2, "_this_thread", lambda: thread2)
    monkeypatch.setattr(
        tracer2._engine, "on_execution_state_changed", maybe_fail_refresh
    )
    monkeypatch.setattr(_cvar, "wait", wait2)

    token2 = tracer2._begin_stop(thread2, "breakpoint", python_frame=frame2)

    def suspend2():
        try:
            assert tracer2._suspend_this_thread(frame2, token2)
            resumed2.set()
        except BaseException as exc:
            errors2.append(exc)

    worker2 = threading.Thread(target=suspend2, daemon=True)
    worker2.start()
    try:
        assert parked2.wait(5)
        fail_refresh = True
        with pytest.raises(RuntimeError, match="refresh failed"):
            tracer2.resume()
        worker2.join(5)
    finally:
        fail_refresh = False
        tracer2.resume()
        worker2.join(5)

    assert not worker2.is_alive()
    assert not errors2
    assert resumed2.is_set()
    assert not tracer2._stop_coordinator.pending_releases
    assert not tracer2._stop_coordinator.global_release_barriers


def test_stale_stop_token_and_unstopped_arrival_with_release_barrier(monkeypatch):
    tracer = type(global_tracer)()
    stopped_thread = _make_thread(123)
    arriving_thread = _make_thread(456)
    frame = fake_frame()
    stale_entered = threading.Event()
    arriving_entered = threading.Event()
    results = {}
    errors = []
    original_wait = _cvar.wait
    physical_thread = threading.local()

    def wait(*args, **kwargs):
        if getattr(physical_thread, "role", None) == "stale":
            stale_entered.set()
        elif getattr(physical_thread, "role", None) == "arriving":
            arriving_entered.set()
        return original_wait(*args, **kwargs)

    monkeypatch.setattr(
        tracer, "_this_thread", lambda: getattr(physical_thread, "dap_thread", None)
    )
    monkeypatch.setattr(_cvar, "wait", wait)

    barrier = object()
    with _cvar:
        tracer._stop_coordinator.add_release_barrier_locked(
            barrier,
            threads=(stopped_thread,),
            global_excluded=frozenset(),
        )

    def run_stale():
        physical_thread.role = "stale"
        physical_thread.dap_thread = stopped_thread
        try:
            results["stale"] = tracer._suspend_this_thread(frame, object())
        except BaseException as exc:
            errors.append(exc)

    def run_arriving():
        physical_thread.role = "arriving"
        physical_thread.dap_thread = arriving_thread
        try:
            results["arriving"] = tracer._suspend_this_thread(frame)
        except BaseException as exc:
            errors.append(exc)

    stale_worker = threading.Thread(target=run_stale, daemon=True)
    arriving_worker = threading.Thread(target=run_arriving, daemon=True)
    stale_worker.start()
    arriving_worker.start()
    try:
        assert stale_entered.wait(5)
        assert arriving_entered.wait(5)
        assert not results
        with _cvar:
            tracer._stop_coordinator.remove_release_barrier_locked(barrier)
            _cvar.notify_all()
        stale_worker.join(5)
        arriving_worker.join(5)
    finally:
        with _cvar:
            tracer._stop_coordinator.remove_release_barrier_locked(barrier)
            _cvar.notify_all()
        stale_worker.join(5)
        arriving_worker.join(5)

    assert not stale_worker.is_alive()
    assert not arriving_worker.is_alive()
    assert not errors
    # Neither thread suspended for an active stop, so both return False
    # (preserving breakpoint evaluation for arriving threads in _trace_line).
    assert results == {"stale": False, "arriving": False}

    # Fork reset clears any inherited release barriers.
    fork_barrier = object()
    with _cvar:
        tracer._stop_coordinator.add_release_barrier_locked(
            fork_barrier,
            threads=(stopped_thread,),
            global_excluded=frozenset(),
        )
    tracer.reset_for_fork()
    assert not tracer._stop_coordinator.pending_releases
    assert not tracer._stop_coordinator.global_release_barriers
    assert not tracer._stop_coordinator.has_release_barrier_token_locked(fork_barrier)


def test_validate_debug_console_breakpoints_option():
    from debugpy.common.configuration import validate_integration_options

    assert validate_integration_options({}) is None
    assert validate_integration_options({"debugConsoleBreakpoints": False}) is None
    assert validate_integration_options({"debugConsoleBreakpoints": True}) is None
    for invalid in ("true", "false", 1, 0, None, []):
        with pytest.raises(ValueError, match="debugConsoleBreakpoints"):
            validate_integration_options({"debugConsoleBreakpoints": invalid})


def test_evaluation_stop_scope_coordinator_invariants(monkeypatch):
    from debugpy.server.tracing.tracer import (
        _EvaluationStopScope,
        _SuspendedThreadWork,
    )

    tracer = type(global_tracer)()
    coordinator = tracer._stop_coordinator
    main_thread = _make_thread(101)
    peer_thread = _make_thread(202)
    channel = SimpleNamespace(send_event=lambda *args: None)
    monkeypatch.setattr(server, "adapter", lambda: FakeAdapter(channel))
    monkeypatch.setattr(Thread, "_all", {101: main_thread, 202: peer_thread})
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)

    outer_frame = fake_frame(filename="/app/outer.py")
    inner_frame = fake_frame(filename="/app/inner.py", f_back=outer_frame)
    deeper_frame = fake_frame(filename="/app/deeper.py", f_back=inner_frame)

    with _cvar:
        s0 = coordinator.begin_stop_locked(main_thread, channel, all_threads=True)
        assert coordinator.all_threads_stopped_locked()
        assert coordinator.thread_publication_locked(main_thread) is s0
        assert coordinator.thread_publication_locked(peer_thread) is s0

        work1 = _SuspendedThreadWork(
            main_thread,
            s0.token,
            channel,
            lambda: None,
            lambda result, error: None,
            None,
            -1,
            allow_breakpoints=True,
        )
        scope1 = _EvaluationStopScope(
            work=work1,
            outer_publication=s0,
            outer_python_frame=outer_frame,
            outer_synthetic_frames=[],
            outer_fine_grained_stop=False,
            outer_exception=None,
            outer_exception_line=None,
            outer_exception_frame=None,
            outer_return_values={},
            outer_step_in_targets={},
            outer_frames=(),
            outer_pending_cleanup=s0.token,
            outer_pending_work=None,
        )
        coordinator.push_evaluation_scope_locked(main_thread, scope1)
        assert coordinator.thread_publication_locked(main_thread) is None
        assert not coordinator.should_suspend_locked(main_thread)
        assert coordinator.thread_publication_locked(peer_thread) is s0
        assert coordinator.should_suspend_locked(peer_thread)
        assert not coordinator.all_threads_stopped_locked()
        assert coordinator.outer_publication_for_scope_locked(main_thread, scope1) is s0

        s1 = coordinator.begin_stop_locked(main_thread, channel, all_threads=True)
        assert scope1.inner_publication is s1
        assert scope1.had_inner_stop
        assert coordinator.global_publication is s0
        assert coordinator.thread_publication_locked(main_thread) is s1
        assert coordinator.thread_publication_locked(peer_thread) is s0
        assert coordinator.all_threads_stopped_locked()
        assert not coordinator.all_threads_continued_after_locked(main_thread)
        assert s1.token in coordinator.stop_tokens_locked()
        assert s0.token in coordinator.stop_tokens_locked()

        # Recursive nested evaluation scope (S0 -> scope1/S1 -> scope2/S2).
        work2 = _SuspendedThreadWork(
            main_thread,
            s1.token,
            channel,
            lambda: None,
            lambda result, error: None,
            None,
            -1,
            allow_breakpoints=True,
        )
        scope2 = _EvaluationStopScope(
            work=work2,
            outer_publication=s1,
            outer_python_frame=inner_frame,
            outer_synthetic_frames=[],
            outer_fine_grained_stop=False,
            outer_exception=None,
            outer_exception_line=None,
            outer_exception_frame=None,
            outer_return_values={},
            outer_step_in_targets={},
            outer_frames=(),
            outer_pending_cleanup=s1.token,
            outer_pending_work=None,
        )
        coordinator.push_evaluation_scope_locked(main_thread, scope2)
        assert coordinator.outer_publication_for_scope_locked(main_thread, scope2) is s1
        s2 = coordinator.begin_stop_locked(main_thread, channel, all_threads=True)
        assert scope2.inner_publication is s2
        assert coordinator.thread_publication_locked(main_thread) is s2

        # Rollback of inner stop S2 preserves S1 and S0.
        owns_active, owns_cleanup = coordinator.rollback_failed_stop_locked(s2)
        assert owns_active and owns_cleanup
        assert scope2.inner_publication is None
        assert scope1.inner_publication is s1
        assert coordinator.global_publication is s0

        # New inner stop S2b resumes cleanly without touching S1 or S0.
        s2b = coordinator.begin_stop_locked(main_thread, channel, all_threads=True)
        assert coordinator.resume_thread_locked(main_thread) is s2b
        assert scope2.inner_publication is None
        assert not coordinator.threads_allowed_to_run
        assert coordinator.pop_evaluation_scope_locked(main_thread, scope2)
        assert coordinator.thread_publication_locked(main_thread) is s1

        # Resuming S1 preserves S0 and parked peer_thread.
        assert coordinator.resume_thread_locked(main_thread) is s1
        assert scope1.inner_publication is None
        assert coordinator.global_publication is s0
        assert coordinator.thread_publication_locked(peer_thread) is s0
        assert not coordinator.threads_allowed_to_run

        # Single-threaded inner stop reports all_threads_continued_after_locked == True.
        monkeypatch.setattr(Thread, "_all", {101: main_thread})
        s1_single = coordinator.begin_stop_locked(
            main_thread, channel, all_threads=True
        )
        assert coordinator.all_threads_continued_after_locked(main_thread)

        # release_all cancels scopes and releases both inner and outer stops.
        ended = coordinator.end_stop_locked(s1_single.token, release_all=True)
        assert ended is s1_single
        assert scope1.cancelled
        assert scope1.inner_publication is None
        assert coordinator.global_publication is None
        assert coordinator.active_publication is None
        assert deeper_frame.f_back is inner_frame

        # Normal resume() targets active inner stops; reset_session_events() +
        # zero-arg resume() (disconnect/teardown) releases both inner and outer stops.
        assert coordinator.pop_evaluation_scope_locked(main_thread, scope1)
        scope1.cancelled = False
        s0_again = coordinator.begin_stop_locked(main_thread, channel, all_threads=True)
        assert coordinator.global_publication is s0_again
        scope1.outer_publication = s0_again
        coordinator.push_evaluation_scope_locked(main_thread, scope1)
        s1_again = coordinator.begin_stop_locked(main_thread, channel, all_threads=True)
        assert scope1.inner_publication is s1_again
    tracer.resume()
    with _cvar:
        assert not scope1.cancelled
        assert scope1.inner_publication is None
        assert coordinator.global_publication is s0_again
        s1_teardown = coordinator.begin_stop_locked(
            main_thread, channel, all_threads=True
        )
        assert scope1.inner_publication is s1_teardown
    tracer.reset_session_events()
    tracer.resume()
    with _cvar:
        assert scope1.cancelled
        assert scope1.inner_publication is None
        assert coordinator.global_publication is None
        assert coordinator.active_publication is None

