# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
from pathlib import Path
import signal
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import debugpy
from debugpy.common import messaging
from debugpy.server.adapters import Adapter
from debugpy.server.tracing import Breakpoint, tracer
from debugpy.server.tracing.interrupts import MainThreadInterrupt
from debugpy.server.tracing.settrace_engine import SettraceEngine
from debugpy.server.tracing.tracer import _ThreadReaper


def request(command, arguments=None):
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    message = messaging.Request(
        channel, 1, command, messaging.MessageDict(None, arguments or {})
    )
    message.arguments.message = message
    return message


@pytest.fixture
def adapter(monkeypatch):
    adapter = Adapter.__new__(Adapter)
    adapter._tracer = Mock(spec=type(tracer))
    adapter._on_terminate = "KeyboardInterrupt"
    adapter._interrupt_requested = False
    adapter._stop_auto_reload = Mock()
    adapter._disable_output_redirection = Mock()
    adapter._reset_session_state = Mock()
    monkeypatch.setattr(Breakpoint, "clear", Mock())
    return adapter


def test_first_termination_preserves_session_state(adapter):
    message = request("terminate")
    adapter._tracer.interrupt_main_thread.side_effect = lambda acknowledge, signum: (
        acknowledge()
    )
    adapter.terminate_request(message)
    assert message.response is not None
    assert adapter._interrupt_requested
    adapter._stop_auto_reload.assert_not_called()
    adapter._disable_output_redirection.assert_not_called()
    adapter._reset_session_state.assert_not_called()
    Breakpoint.clear.assert_not_called()


def test_failed_preparation_does_not_acknowledge_or_consume_attempt(adapter):
    message = request("terminate")

    def fail_before_acknowledgement(acknowledge, signum):
        assert message.response is None
        raise RuntimeError("queue full")

    adapter._tracer.interrupt_main_thread.side_effect = fail_before_acknowledgement
    with pytest.raises(messaging.MessageHandlingError, match="queue full"):
        adapter.terminate_request(message)
    assert not message.response.success
    assert not adapter._interrupt_requested


@pytest.mark.parametrize(
    "command, already_interrupted",
    [("terminate", True), ("disconnect", False), ("disconnect", True)],
)
def test_forceful_requests_do_not_resume_application(
    adapter, monkeypatch, command, already_interrupted
):
    adapter._interrupt_requested = already_interrupted
    message = request(command, {"terminateDebuggee": True})

    class ProcessExit(BaseException):
        pass

    def exit_process(code):
        assert code == 0
        assert message.response is not None
        raise ProcessExit()

    adapter._stop_auto_reload.side_effect = (
        adapter._tracer.cancel_main_thread_interrupt.assert_called_once_with
    )
    monkeypatch.setattr("debugpy.server.adapters._core.os._exit", exit_process)
    with pytest.raises(ProcessExit):
        getattr(adapter, command + "_request")(message)
    adapter._tracer.cancel_main_thread_interrupt.assert_called_once_with()
    adapter._tracer.resume.assert_not_called()
    adapter._reset_session_state.assert_not_called()


def test_detach_cancels_interruption_before_teardown(adapter):
    adapter._stop_auto_reload.side_effect = (
        adapter._tracer.cancel_main_thread_interrupt.assert_called_once_with
    )
    assert (
        adapter.disconnect_request(request("disconnect", {"terminateDebuggee": False}))
        == {}
    )
    adapter._tracer.resume.assert_called_once_with()


@pytest.mark.parametrize("command", ["launch", "attach"])
@pytest.mark.parametrize("value", [True, None, [], {}, "unknown"])
def test_server_rejects_invalid_policy_before_startup(adapter, command, value):
    adapter._is_initialized = True
    adapter._start_request = None
    with pytest.raises(messaging.InvalidMessageError, match="onTerminate"):
        getattr(adapter, command + "_request")(request(command, {"onTerminate": value}))
    assert adapter._start_request is None
    adapter._tracer.check_main_thread_interrupt_support.assert_not_called()


def test_interruption_waits_for_acknowledgement_and_evaluation():
    engine = SimpleNamespace(
        is_current_thread_tracing_suspended=Mock(return_value=False)
    )
    interrupt = MainThreadInterrupt(engine, signal.SIGINT)
    assert interrupt._claim() is False
    interrupt.arm()
    engine.is_current_thread_tracing_suspended.return_value = True
    assert interrupt._claim() is False
    engine.is_current_thread_tracing_suspended.return_value = False
    assert interrupt._claim() == signal.SIGINT
    assert interrupt._claim() is None


def test_cancelled_interruption_cannot_be_rearmed():
    interrupt = MainThreadInterrupt(
        SimpleNamespace(is_current_thread_tracing_suspended=lambda: False),
        signal.SIGINT,
    )
    interrupt.cancel()
    interrupt.arm()
    assert interrupt._claim() is None


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Requires fork")
def test_fork_cancellation_preserves_owned_dispatch_lock():
    interrupt = MainThreadInterrupt(
        SimpleNamespace(is_current_thread_tracing_suspended=lambda: False),
        signal.SIGINT,
    )
    with interrupt._dispatch_lock:
        interrupt.cancel_after_fork()
    assert interrupt._claim() is None


@pytest.mark.parametrize("stopped", [False, True])
@pytest.mark.parametrize("when", ["acknowledge", "arm"])
def test_interruption_does_not_resume_a_new_stop(monkeypatch, stopped, when):
    coordinator = type(tracer)()
    initial_stop = object() if stopped else None
    subsequent_stop = object()
    publication = SimpleNamespace(token=initial_stop) if stopped else None
    coordinator._stop_coordinator.active_publication = publication
    coordinator._breakpoint_requested = True
    coordinator._pause_requested = True
    coordinator.abandon_step = Mock()
    acknowledged = []

    def create_new_stop():
        coordinator._stop_coordinator.active_publication = SimpleNamespace(
            token=subsequent_stop
        )

    def acknowledge():
        acknowledged.append(True)
        if when == "acknowledge":
            create_new_stop()

    def arm():
        assert acknowledged == [True]
        assert not coordinator._breakpoint_requested
        assert not coordinator._pause_requested
        coordinator.abandon_step.assert_called_once_with()
        if when == "arm":
            create_new_stop()

    interrupt = Mock(arm=arm)
    monkeypatch.setattr(
        coordinator._engine, "prepare_main_thread_interrupt", lambda signum: interrupt
    )
    coordinator.interrupt_main_thread(acknowledge, signal.SIGINT)
    assert coordinator._active_stop_token is subsequent_stop


def test_queue_failure_precedes_acknowledgement(monkeypatch):
    from debugpy.server.tracing import _interrupt

    coordinator = type(tracer)()
    acknowledge = Mock()
    monkeypatch.setattr(
        _interrupt, "queue", Mock(side_effect=RuntimeError("queue full"))
    )
    coordinator._end_stop = Mock()
    with pytest.raises(RuntimeError, match="queue full"):
        coordinator.interrupt_main_thread(acknowledge, signal.SIGINT)
    acknowledge.assert_not_called()
    coordinator._end_stop.assert_not_called()
    assert coordinator._engine._main_thread_interrupt is None


def test_failed_acknowledgement_cancels_prepared_interruption(monkeypatch):
    from debugpy.server.tracing import _interrupt

    queued = []
    monkeypatch.setattr(_interrupt, "queue", queued.append)
    coordinator = type(tracer)()
    coordinator._end_stop = Mock()
    with pytest.raises(RuntimeError, match="closed"):
        coordinator.interrupt_main_thread(
            Mock(side_effect=RuntimeError("closed")), signal.SIGINT
        )
    assert len(queued) == 1
    assert queued[0]._claim() is None
    assert coordinator._engine._main_thread_interrupt is None
    coordinator._end_stop.assert_not_called()


def test_missing_helper_rejects_opt_in_before_startup(adapter):
    adapter._is_initialized = True
    adapter._start_request = None
    adapter._tracer.check_main_thread_interrupt_support.side_effect = RuntimeError(
        "native helper unavailable"
    )
    message = request("attach", {"onTerminate": "KeyboardInterrupt"})
    with pytest.raises(
        messaging.MessageHandlingError, match="native helper unavailable"
    ):
        adapter.attach_request(message)
    assert not message.response.success
    assert adapter._start_request is None


def test_cancelling_prepared_interruption_prevents_delivery(monkeypatch):
    from debugpy.server.tracing import _interrupt

    queue = Mock()
    monkeypatch.setattr(_interrupt, "queue", queue)
    engine = SettraceEngine(None)
    interrupt = engine.prepare_main_thread_interrupt(signal.SIGINT)
    interrupt.arm()
    interrupt._defer()
    engine.cancel_main_thread_interrupt()
    interrupt.retry()
    assert interrupt._claim() is None
    queue.assert_called_once_with(interrupt)


def test_arming_retries_a_deferred_interruption_once(monkeypatch):
    from debugpy.server.tracing import _interrupt

    queue = Mock()
    monkeypatch.setattr(_interrupt, "queue", queue)
    interrupt = MainThreadInterrupt(
        SimpleNamespace(is_current_thread_tracing_suspended=lambda: False),
        signal.SIGINT,
    )
    interrupt._defer()
    interrupt.arm()
    interrupt.retry()
    queue.assert_called_once_with(interrupt)


def test_deferred_interruption_wakes_housekeeping():
    wake = Mock()
    interrupt = MainThreadInterrupt(
        SimpleNamespace(
            _tracer=SimpleNamespace(wake_thread_reaper=wake),
            is_current_thread_tracing_suspended=lambda: False,
        ),
        signal.SIGINT,
    )
    interrupt._defer()
    wake.assert_called_once_with()


def test_housekeeping_retries_interrupt_before_pruning_and_latches_wakes(monkeypatch):
    calls = []

    def prune():
        calls.append("prune")
        if calls.count("prune") == 2:
            reaper.stop()
        else:
            reaper.wake()

    reaper = _ThreadReaper(
        SimpleNamespace(
            sys=SimpleNamespace(is_finalizing=lambda: False),
            prune_threads=prune,
            _engine=SimpleNamespace(
                retry_main_thread_interrupt=lambda: calls.append("retry")
            ),
        )
    )

    def unexpected_wait(timeout):
        pytest.fail("Housekeeping waited despite a pending wake")

    monkeypatch.setattr(reaper.condition, "wait", unexpected_wait)
    reaper.wake()
    reaper.run()
    assert calls == ["retry", "prune", "retry", "prune"]


def test_retry_queue_failure_cancels_and_reports_error(monkeypatch):
    from debugpy.server.tracing import _interrupt

    error = RuntimeError("queue full")
    queue = Mock(side_effect=error)
    report = Mock()
    monkeypatch.setattr(_interrupt, "queue", queue)
    monkeypatch.setattr("debugpy.server.tracing.interrupts.log.error", report)
    interrupt = MainThreadInterrupt(
        SimpleNamespace(is_current_thread_tracing_suspended=lambda: False),
        signal.SIGINT,
    )
    interrupt.arm()
    interrupt._defer()
    interrupt.retry()
    queue.assert_called_once_with(interrupt)
    report.assert_called_once_with(
        "Could not deliver termination interruption: {0!r}", error
    )
    assert interrupt._claim() is None


def test_missing_native_helper_reports_rebuild_requirement(monkeypatch):
    import sys
    from debugpy.server import tracing

    monkeypatch.delattr(tracing, "_interrupt", raising=False)
    monkeypatch.setitem(sys.modules, "debugpy.server.tracing._interrupt", None)
    with pytest.raises(RuntimeError, match="Rebuild or reinstall"):
        SettraceEngine(None).check_main_thread_interrupt_support("KeyboardInterrupt")


@pytest.mark.parametrize("hook", ["trace", "profile"])
@pytest.mark.parametrize("outcome", ["interrupt", "failure", "handler"])
def test_deferred_native_callbacks_preserve_runtime_hook(hook, outcome):
    code = """
import faulthandler
import signal
import sys
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, sys.argv[1])
from debugpy.server.tracing import _interrupt
from debugpy.server.tracing.interrupts import MainThreadInterrupt

faulthandler.dump_traceback_later(5, exit=True)
readiness_events = []
marker_events = []
handler_events = []
failures = []

class Request(MainThreadInterrupt):
    claims = 0

    def _claim(self):
        self.claims += 1
        if self.claims == 1:
            return False
        if sys.argv[3] == "failure":
            raise RuntimeError("deferred failure")
        return super()._claim()

    def _failed(self, error):
        self.cancel()
        failures.append(str(error))

def marker():
    pass

def handler(signum, frame):
    raise KeyboardInterrupt

def callback(frame, event, arg):
    if frame.f_code in (Request._claim.__code__, Request._failed.__code__):
        readiness_events.append(event)
    if frame.f_code is marker.__code__:
        marker_events.append(event)
    if frame.f_code is handler.__code__:
        handler_events.append(event)
    return callback

def queue():
    time.sleep(0.01)
    _interrupt.queue(request)
    while not request._cancelled:
        request.retry()
        time.sleep(0.001)

# Keep this loop in its own frame to avoid CPython skipping exception handlers.
# https://github.com/python/cpython/issues/130279
# Remove this workaround once all supported affected Python versions have the fix.
def wait_for_outcome():
    while not failures:
        pass

set_hook = getattr(sys, "set" + sys.argv[2])
get_hook = getattr(sys, "get" + sys.argv[2])
request = Request(
    SimpleNamespace(is_current_thread_tracing_suspended=lambda: False), signal.SIGINT
)
request.arm()
if sys.argv[3] == "handler":
    signal.signal(signal.SIGINT, handler)
worker = threading.Thread(target=queue)
set_hook(callback)
caught = False
try:
    worker.start()
    wait_for_outcome()
except KeyboardInterrupt:
    caught = True
finally:
    assert get_hook() is callback
    marker()
    set_hook(None)
worker.join(2)
assert not worker.is_alive()
assert caught == (sys.argv[3] != "failure"), "Unexpected interruption outcome"
assert failures == ([] if caught else ["deferred failure"]), failures
assert readiness_events == [], readiness_events
assert marker_events, "Runtime hook was not restored after delivery"
if sys.argv[3] == "handler":
    assert handler_events, "SIGINT handler was not traced"
faulthandler.cancel_dump_traceback_later()
"""
    result = subprocess.run(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-c",
            code,
            str(Path(debugpy.__file__).resolve().parent.parent),
            hook,
            outcome,
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stdout + result.stderr
