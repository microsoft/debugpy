# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from debugpy.server.tracing import _cvar, tracer as global_tracer


@pytest.mark.parametrize("state", ["suspended", "untraced", "missing", "traced"])
def test_instruction_callback_checks_thread_before_resolving_code(monkeypatch, state):
    tracer = type(global_tracer)()
    thread = None if state == "missing" else SimpleNamespace(is_traced=state == "traced")
    resolved = []
    monkeypatch.setattr(
        tracer._engine, "is_current_thread_tracing_suspended",
        lambda: state == "suspended",
    )
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(tracer, "_has_instruction_work", lambda: True)

    def needs_instructions(code):
        resolved.append(code)
        return False

    monkeypatch.setattr(tracer, "_needs_instruction_events", needs_instructions)
    frame = sys._getframe()
    tracer._trace_instruction(frame.f_code, frame.f_lasti)
    assert resolved == ([frame.f_code] if state == "traced" else [])


@pytest.mark.parametrize("operation", ["pause", "breakpoint"])
@pytest.mark.parametrize("has_threads", [False, True])
def test_request_enumerates_outside_tracing_lock(monkeypatch, operation, has_threads):
    tracer = type(global_tracer)()
    flag = "_pause_requested" if operation == "pause" else "_breakpoint_requested"
    calls = []
    caller = sys._getframe()

    def enumerate_threads():
        assert not _cvar._is_owned(), "Thread registry lock acquired under _cvar"
        calls.append("enumerate")
        return [threading.current_thread()] if has_threads else []

    notify_all = _cvar.notify_all

    def notify():
        assert _cvar._is_owned()
        assert getattr(tracer, flag)
        calls.append("notify")
        notify_all()

    def enable_all():
        assert not _cvar._is_owned()
        assert tracer._pause_requested
        calls.append("all")

    def enable_caller(frame):
        assert not _cvar._is_owned()
        assert tracer._breakpoint_requested
        assert frame is caller
        calls.append("caller")

    def changed():
        assert not _cvar._is_owned()
        calls.append("changed")

    monkeypatch.setattr(threading, "enumerate", enumerate_threads)
    monkeypatch.setattr(_cvar, "notify_all", notify)
    tracer._engine = SimpleNamespace(
        enable_all_code_tracing=enable_all,
        enable_caller_code_tracing=enable_caller,
        on_execution_state_changed=changed,
    )

    if not has_threads:
        with pytest.raises(ValueError, match=r"^No threads to pause\.$"):
            getattr(tracer, operation)()
        assert calls == ["enumerate"]
        assert not tracer._pause_requested
        assert not tracer._breakpoint_requested
        return

    getattr(tracer, operation)()

    assert calls == [
        "enumerate",
        "notify",
        "all" if operation == "pause" else "caller",
        "changed",
    ]
    assert tracer._pause_requested is (operation == "pause")
    assert tracer._breakpoint_requested is (operation == "breakpoint")


@pytest.mark.skipif(sys.version_info < (3, 12), reason="Requires sys.monitoring")
@pytest.mark.parametrize("operation", ["pause", "breakpoint"])
def test_monitoring_request_while_thread_registry_lock_is_owned(operation):
    # Isolate a genuine lock cycle so its failure cannot hang the pytest process.
    code = """
import faulthandler
import sys
import threading
import time

sys.path.insert(0, sys.argv[1])
from debugpy.server.tracing import Thread, _cvar, tracer

def monitored_code():
    pass

def starting_thread():
    # Model monitoring during threading's registry-locked startup bookkeeping.
    with threading._active_limbo_lock:
        ready.set()
        deadline = time.monotonic() + 1
        while _cvar.acquire(False):
            _cvar.release()
            if time.monotonic() >= deadline:
                break
            time.sleep(0.001)
        thread.is_debugpy_thread = False
        monitored_code()
        thread.is_debugpy_thread = True

# The request caller models an untraced DAP handler.
threading.current_thread().is_debugpy_thread = True
tracer._engine.install()
tracer._started = True
assert sys.monitoring.get_tool(sys.monitoring.DEBUGGER_ID) == "debugpy"
sys.monitoring.set_local_events(
    sys.monitoring.DEBUGGER_ID, monitored_code.__code__, sys.monitoring.events.LINE
)
ready = threading.Event()
thread = threading.Thread(target=starting_thread, daemon=True)
# Delay its first real monitoring callback until the request owns _cvar.
thread.is_debugpy_thread = True
faulthandler.dump_traceback_later(5, exit=True)
thread.start()
assert ready.wait(2), "Worker did not reach the startup window"
request = sys.argv[2]
print("Calling tracer." + request + "()", flush=True)
getattr(tracer, request)()
thread.join(2)
assert not thread.is_alive(), "Worker did not finish"
# Only the real monitoring callback creates this entry, not the test itself.
with _cvar:
    assert any(item.python_thread is thread for item in Thread._all.values())
# A real callback may already have consumed the request. The synchronous test
# above checks the request flags and engine-hook ordering without that race.
tracer._engine.shutdown()
faulthandler.cancel_dump_traceback_later()
print(request + " returned", flush=True)
"""
    result = subprocess.run(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-I",
            "-B",
            "-c",
            code,
            str(Path(__file__).resolve().parents[2] / "src"),
            operation,
        ],
        env={**os.environ, "DEBUGPY_USE_SETTRACE": "0"},
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == f"Calling tracer.{operation}()\n{operation} returned\n"


@pytest.mark.skipif(sys.version_info < (3, 12), reason="Requires sys.monitoring")
def test_pause_during_housekeeping_bootstrap():
    code = """
import faulthandler
import sys
import threading
from types import SimpleNamespace

sys.path.insert(0, sys.argv[1])
from debugpy import server
from debugpy.server.tracing import Thread, tracer
from debugpy.server.tracing.tracer import _ThreadReaper

controller = threading.current_thread()
controller.is_debugpy_thread = True
request_start = threading.Event()
first_enumerated = threading.Event()
inside_registry = threading.Event()
pause_armed = threading.Event()
response_ready = threading.Event()
stopped = threading.Event()
request_finished = threading.Event()
stops = []

class Channel:
    def send_event(self, event, body):
        if event == "stopped":
            thread = Thread.get(body["threadId"])
            stops.append((
                body["reason"],
                thread.python_thread,
                thread.current_frame.f_code,
                threading._active_limbo_lock._is_owned(),
            ))
            stopped.set()

server.adapter = lambda: SimpleNamespace(channel=Channel())

def request_pause():
    assert request_start.wait(5)
    tracer.pause()
    response_ready.set()
    assert stopped.wait(5), "No user-code stop"
    tracer.resume()
    request_finished.set()

request = threading.Thread(target=request_pause, daemon=True)
request.is_debugpy_thread = True
request.start()
reaper = _ThreadReaper(tracer)
original_enumerate = threading.enumerate

def enumerate_threads():
    threads = original_enumerate()
    if threading.get_ident() == request.ident and not first_enumerated.is_set():
        first_enumerated.set()
        assert inside_registry.wait(5), "Bootstrap did not acquire the registry lock"
    return threads

threading.enumerate = enumerate_threads
original_enable = tracer._engine.enable_all_code_tracing

def enable_all():
    pause_armed.set()
    original_enable()

tracer._engine.enable_all_code_tracing = enable_all

def schedule_bootstrap(code, line):
    if sys._getframe(1).f_locals.get("self") is not reaper:
        return
    if inside_registry.is_set():
        return
    if not threading._active_limbo_lock._is_owned():
        assert first_enumerated.wait(5), "Pause did not enumerate before bootstrap"
    elif threading.get_ident() not in threading._active:
        inside_registry.set()
        assert pause_armed.wait(5), "Pause was not armed during bootstrap"

# A separate tool gates startup without changing the debugger callback's frame.
monitoring = sys.monitoring
tool = monitoring.PROFILER_ID
monitoring.use_tool_id(tool, "housekeeping bootstrap regression")
monitoring.register_callback(tool, monitoring.events.LINE, schedule_bootstrap)
monitoring.set_local_events(
    tool, threading.Thread._bootstrap_inner.__code__, monitoring.events.LINE
)
tracer._engine.install()
tracer._started = True
faulthandler.dump_traceback_later(10, exit=True)
request_start.set()
reaper.start()
if not response_ready.wait(5):
    faulthandler.dump_traceback()
    raise AssertionError("Pause blocked during housekeeping bootstrap")
assert inside_registry.is_set(), "Bootstrap lock window was not exercised"
assert not stops, "Pause stopped an internal bootstrap frame"

def user_code():
    tracer._engine.resume_current_thread_tracing(False)
    marker = 1
    return marker

tracer._engine.suspend_current_thread_tracing()
controller.is_debugpy_thread = False
tracer._engine.enable_code_tracing(user_code.__code__)
user_code()
tracer._engine.suspend_current_thread_tracing()
controller.is_debugpy_thread = True
assert request_finished.wait(5), "User-code stop did not resume"
assert stops == [("pause", controller, user_code.__code__, False)]

threading.enumerate = original_enumerate
request.join(5)
assert not request.is_alive()
reaper.stop()
reaper.join(5)
assert not reaper.is_alive()
tracer._engine.shutdown()
monitoring.free_tool_id(tool)
monitoring.free_tool_id(monitoring.DEBUGGER_ID)
faulthandler.cancel_dump_traceback_later()
print("pause returned and stopped user code", flush=True)
"""
    result = subprocess.run(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-I",
            "-B",
            "-c",
            code,
            str(Path(__file__).resolve().parents[2] / "src"),
        ],
        env={**os.environ, "DEBUGPY_USE_SETTRACE": "0"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "pause returned and stopped user code\n"


def test_pause_does_not_repeat_an_existing_all_thread_stop(monkeypatch):
    tracer = type(global_tracer)()
    calls = []
    python_thread = threading.current_thread()
    with _cvar:
        publication = tracer._stop_coordinator.begin_stop_locked(
            Mock(id=123), None, all_threads=True
        )

    def enumerate_threads():
        assert not _cvar._is_owned(), "Thread registry lock acquired under _cvar"
        calls.append("enumerate")
        return [python_thread]

    monkeypatch.setattr(threading, "enumerate", enumerate_threads)
    monkeypatch.setattr(_cvar, "notify_all", lambda: calls.append("notify"))
    tracer._engine = SimpleNamespace(
        enable_all_code_tracing=lambda: calls.append("all"),
        on_execution_state_changed=lambda: calls.append("changed"),
    )

    tracer.pause()

    assert calls == ["enumerate"]
    assert not tracer._pause_requested
    assert tracer._active_stop_token is publication.token


@pytest.mark.skipif(sys.version_info < (3, 12), reason="Requires sys.monitoring")
@pytest.mark.parametrize("new_state", ["pause", "stop", "resume"])
def test_monitoring_revalidates_delayed_event_mask(monkeypatch, new_state):
    from debugpy.server.tracing.monitoring_engine import MonitoringEngine, monitoring

    tracer = type(global_tracer)()
    tracer._started = True
    tracer._pause_requested = new_state != "resume"
    engine = MonitoringEngine(tracer)
    old_update_ready = threading.Event()
    release_old_update = threading.Event()
    masks = [0 if new_state == "resume" else monitoring.events.LINE]
    errors = []

    def set_events(tool_id, events):
        assert not _cvar._is_owned(), "Monitoring update performed under _cvar"
        if threading.current_thread() is worker and not old_update_ready.is_set():
            old_update_ready.set()
            assert release_old_update.wait(5), "New-state update did not finish"
        masks.append(events)

    def restart_events():
        assert not _cvar._is_owned(), "Monitoring restart performed under _cvar"

    monkeypatch.setattr(monitoring, "set_events", set_events)
    monkeypatch.setattr(monitoring, "get_events", lambda tool: masks[-1])
    monkeypatch.setattr(monitoring, "restart_events", restart_events)

    def delayed_update():
        try:
            engine.on_execution_state_changed()
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=delayed_update)
    engine.on_execution_state_changed()
    tracer._pause_requested = new_state == "resume"
    worker.start()
    try:
        assert old_update_ready.wait(5), "Old-state update did not start"
        with _cvar:
            tracer._pause_requested = new_state == "pause"
            if new_state == "stop":
                tracer._stop_coordinator.begin_stop_locked(Mock(id=123), None)
        engine.on_execution_state_changed()
    finally:
        release_old_update.set()
        worker.join(5)
    assert not worker.is_alive()
    assert not errors
    assert bool(masks[-1] & monitoring.events.LINE) is (new_state != "resume")
