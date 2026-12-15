# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import json
import os
import subprocess
import sys

import pytest

from tests import debug
from tests.debug import runners, targets
from tests.patterns import some
from tests.patterns.dap import frame as dap_frame


def test_late_breakpoints_rearm_idle_code(pyfile, tracing_backend):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        from debuggee import backchannel
        from debugpy.server.tracing import tracer

        debuggee.setup()

        def unrelated():
            return 42

        def running():
            frame = sys._getframe()
            monitoring = getattr(sys, "monitoring", None)
            if monitoring is not None and monitoring.get_tool(monitoring.DEBUGGER_ID) == "debugpy":
                tool = monitoring.DEBUGGER_ID
                assert monitoring.get_events(tool) == monitoring.events.PY_UNWIND
                assert not monitoring.get_local_events(tool, frame.f_code)
            elif getattr(sys, "_is_gil_enabled", lambda: True)():
                assert frame.f_trace is None
            assert not tracer._code_tracing_info(frame.f_code).line_breakpoints
            backchannel.send("running")
            assert backchannel.receive() == "continue"
            assert unrelated() == 42
            if monitoring is not None:
                assert not monitoring.get_local_events(monitoring.DEBUGGER_ID, unrelated.__code__)
            value = 1  # @late
            assert tracer._code_tracing_info(frame.f_code).line_breakpoints
            assert unrelated() > value

        running()

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with runners.launch["internalConsole"](session, targets.Program(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})

        assert backchannel.receive() == "running"
        session.set_breakpoints(code_to_debug, ["late"])
        backchannel.send("continue")
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "late")]
        )
        session.request("setFunctionBreakpoints", {"breakpoints": [{"name": "unrelated"}]})
        session.request_continue()
        session.wait_for_stop("function breakpoint")
        session.request_continue()


def test_steps_keep_code_metadata(pyfile, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee
        from debugpy.server.tracing import tracer

        debuggee.setup()

        def work():
            info = tracer._code_tracing_info(work.__code__)
            first = 1  # @breakpoint
            second = 2  # @first_step
            total = first + second  # @second_step
            assert tracer._code_tracing_info(work.__code__) is info
            assert total == 3

        work()

    with debug.Session() as session:
        with runners.launch["internalConsole"](session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["breakpoint"])

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "breakpoint")]
        )
        for marker in ("first_step", "second_step"):
            session.request("next", {"threadId": stop.thread_id})
            stop = session.wait_for_stop(
                "step", expected_frames=[some.dap.frame(code_to_debug, marker)]
            )
        session.request_continue()


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="Requires sys.monitoring")
def test_monitoring_breakpoint_after_dap_worker_execution(pyfile, monkeypatch):
    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.delenv("DEBUGPY_TRACE_DEBUGPY", raising=False)

    @pyfile
    def code_to_debug():
        import socket
        import sys
        import threading

        import debuggee  # pyright: ignore[reportMissingImports]
        from debugpy.common import messaging
        from debugpy.server.tracing import tracer

        debuggee.setup()

        def shared():
            value = 42  # @breakpoint
            return value

        handled = threading.Event()
        results = []

        def probe_event(event):
            results.append(shared())
            handled.set()

        monitoring = sys.monitoring
        tool = monitoring.DEBUGGER_ID
        expected_local = (
            monitoring.events.LINE
            if getattr(tracer._engine, "_code_watcher_active", False)
            else 0
        )
        assert monitoring.get_local_events(tool, shared.__code__) == expected_local
        reader, writer = socket.socketpair()
        handlers = messaging.MessageHandlers(probe_event=probe_event)
        channel = messaging.JsonMessageChannel(
            messaging.JsonIOStream.from_socket(reader), handlers
        )
        peer = messaging.JsonIOStream.from_socket(writer)
        try:
            channel.start()
            peer.write_json({"seq": 1, "type": "event", "event": "probe"})
            assert handled.wait(5)
        finally:
            peer.close()
            channel.wait(timeout=5)
        assert results == [42]
        assert monitoring.get_local_events(tool, shared.__code__) == expected_local
        assert shared() == 42  # @application

    with debug.Session() as session:
        with runners.launch["internalConsole"](session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["breakpoint"])

        stop = session.wait_for_stop(
            expected_frames=[
                dap_frame(code_to_debug, "breakpoint"),
                dap_frame(code_to_debug, "application"),
            ],
        )
        assert stop.body["reason"] == "breakpoint"
        session.request_continue()


def test_tracing(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()

        def func(expected_tracing):
            print(1)  # @inner1

            # Test nested change/restore. Going from False to True only works entirely
            # correctly on Python 3.6+; on earlier versions, if tracing wasn't enabled
            # when the function is entered, re-enabling it later will not cause the
            # breakpoints in this function to light up. However, it will allow hitting
            # breakpoints in functions called from here.

            def inner2():
                print(2)  # @inner2

            debugpy.trace_this_thread(not expected_tracing)
            inner2()
            debugpy.trace_this_thread(expected_tracing)

            print(3)  # @inner3

        debugpy.trace_this_thread(False)
        print(0)  # @outer1
        func(False)

        debugpy.trace_this_thread(True)
        print(0)  # @outer2
        func(True)

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop(expected_frames=[some.dap.frame(code_to_debug, "inner2")])
        session.request_continue()

        session.wait_for_stop(expected_frames=[some.dap.frame(code_to_debug, "outer2")])
        session.request_continue()

        session.wait_for_stop(expected_frames=[some.dap.frame(code_to_debug, "inner1")])
        session.request_continue()

        session.wait_for_stop(expected_frames=[some.dap.frame(code_to_debug, "inner3")])
        session.request_continue()


@pytest.mark.parametrize("backend", ["monitoring", "settrace"])
def test_retirement_finalizer_can_unblock_a_traced_peer(tmp_path, backend):
    if backend == "monitoring" and sys.version_info < (3, 12):
        pytest.skip("Requires sys.monitoring")
    code = """
import faulthandler
import inspect
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

from debugpy import server
from debugpy.server.tracing import Breakpoint, StackFrame, tracer, _cvar
from debugpy.server.tracing.breakpoints import Condition
from debugpy.server.tracing.frames import Source

faulthandler.dump_traceback_later(10, exit=True)
records = {}
peer_ready = threading.Event()
peer_go = threading.Event()
peer_done = threading.Event()

class Channel:
    def send_event(self, event, body):
        pass

class Finalizer:
    def __del__(self):
        records["lock_owned"] = _cvar._is_owned()
        peer_go.set()
        records["peer_progress"] = peer_done.wait(1)

def peer():
    peer_ready.set()
    peer_go.wait()
    peer_done.set()

def worker():
    value = Finalizer()
    StackFrame.from_python_frame(
        tracer._this_thread(), sys._getframe(), live_snapshot=True
    )
    return None

server.adapter = lambda: SimpleNamespace(channel=Channel())
tracer._start_thread_reaper = lambda: None
lines, first_line = inspect.getsourcelines(peer)
breakpoint_line = first_line + next(
    index for index, line in enumerate(lines) if "peer_done.set()" in line
)
Breakpoint(
    80001, Source(str(Path(__file__).resolve())), breakpoint_line,
    condition=Condition(80001, "False"),
)
tracer.start()
previous = tracer._engine.suspend_current_thread_tracing()
try:
    peer_thread = threading.Thread(target=peer, daemon=True)
    peer_thread.start()
    assert peer_ready.wait(5)
    worker_thread = threading.Thread(target=worker)
    worker_thread.start()
    worker_thread.join(5)
    assert not worker_thread.is_alive()
    records["cached_frames"] = sum(
        frame.thread.python_thread is worker_thread
        for frame in StackFrame._all.values()
    )
    records["finalized_before_prune"] = "lock_owned" in records
    tracer.prune_threads()
    records["finalized_during_prune"] = "lock_owned" in records
    peer_go.set()
    assert peer_done.wait(5)
    peer_thread.join(5)
    assert not peer_thread.is_alive()
    tracer._engine.shutdown()
finally:
    tracer._engine.resume_current_thread_tracing(previous)
faulthandler.cancel_dump_traceback_later()
print(json.dumps(records))
"""
    program = tmp_path / "retirement_finalizer.py"
    program.write_text(code, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-Xfrozen_modules=off", str(program)],
        env={**os.environ, "DEBUGPY_USE_SETTRACE": str(int(backend == "settrace"))},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    state = json.loads(result.stdout)
    assert state["cached_frames"] >= 1, state
    assert not state["finalized_before_prune"], state
    assert state["finalized_during_prune"], state
    assert not state["lock_owned"], state
    assert state["peer_progress"], state


@pytest.mark.skipif(sys.version_info < (3, 12), reason="Requires sys.monitoring")
@pytest.mark.parametrize("operation", ["step_over", "step_in", "step_out"])
@pytest.mark.parametrize("single_thread", [False, True])
def test_monitoring_step_after_pausing_existing_frames(operation, single_thread):
    code = """
import json
import sys
import threading
from types import SimpleNamespace

from debugpy import server
from debugpy.server.tracing import Thread, tracer

ready = threading.Event()
stopped = threading.Event()
advance = [False]
finished = [False]
records = []
errors = []

class Channel:
    def send_event(self, event, body):
        if event == "stopped":
            thread = Thread.get(body["threadId"])
            records.append({
                "reason": body["reason"],
                "thread": thread,
                "local_events": sys.monitoring.get_local_events(
                    sys.monitoring.DEBUGGER_ID, thread.current_frame.f_code
                ),
            })
            stopped.set()

adapter = SimpleNamespace(channel=Channel())
server.adapter = lambda: adapter

def controller():
    try:
        assert ready.wait(5), "Tracer did not start"
        tracer.pause()
        assert stopped.wait(5), "Pause did not stop"
        stopped.clear()
        if sys.argv[1] == "step_out":
            advance[0] = True
        getattr(tracer, sys.argv[1])(
            records[0]["thread"], single_thread=sys.argv[2] == "True"
        )
        assert stopped.wait(5), "Step did not complete"
    except BaseException as error:
        errors.append(repr(error))
    finally:
        tracer.resume()
        tracer.stop_thread_reaper()
        tracer._engine.shutdown()
        advance[0] = finished[0] = True

def existing_callee():
    tracer.start()
    ready.set()
    count = 0
    while not advance[0]:
        count += 1

def existing_caller():
    existing_callee()
    count = 0
    while not finished[0]:
        count += 1

worker = threading.Thread(target=controller, daemon=True)
worker.is_debugpy_thread = True
worker.start()
existing_caller()
worker.join(5)
assert not worker.is_alive(), "Controller did not finish"
print(json.dumps({
    "stops": [{"reason": item["reason"], "local_events": item["local_events"]}
              for item in records],
    "errors": errors,
}))
"""
    result = subprocess.run(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-I",
            "-B",
            "-c",
            code,
            operation,
            str(single_thread),
        ],
        env={**os.environ, "DEBUGPY_USE_SETTRACE": "0"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    state = json.loads(result.stdout)
    assert not state["errors"], state
    assert state["stops"][0]["local_events"] == 0, state
    assert [stop["reason"] for stop in state["stops"]] == ["pause", "step"], state
