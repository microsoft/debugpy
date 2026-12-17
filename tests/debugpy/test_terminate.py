# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os

import psutil
import pytest

from tests import debug, timeline
from tests.debug import runners, targets
from tests.patterns import some


_cli_sessions = [
    runners.launch["internalConsole"],
    runners.attach_connect["cli"],
    runners.attach_listen["cli"],
]


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM Stop requires POSIX")
@pytest.mark.parametrize("stopped", [False, True], ids=["running", "breakpoint"])
def test_sigterm_stop_runs_handler_and_reports_exit_status(
    pyfile, stopped, tracing_backend
):
    @pyfile
    def code_to_debug():
        import signal
        import sys
        import threading
        import time

        import debuggee
        from debuggee import backchannel

        def handle_sigterm(number, frame):
            assert number == signal.SIGTERM
            assert threading.current_thread() is threading.main_thread()
            print("SIGTERM handler ran", flush=True)
            sys.exit(23)

        debuggee.setup()
        signal.signal(signal.SIGTERM, handle_sigterm)
        backchannel.send("ready")
        while True:
            time.sleep(0.01)  # @before

    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config.update({"onTerminate": "SIGTERM", "subProcess": False})
        backchannel = session.open_backchannel()
        run = runners.launch["internalConsole"]
        with run(session, targets.Program(code_to_debug)):
            if stopped:
                session.set_breakpoints(code_to_debug, ["before"])
        assert backchannel.receive() == "ready"
        if stopped:
            session.wait_for_stop("breakpoint")

        session.request("terminate")
        session.wait_for_exit()
        assert session.all_events("exited") == [{"exitCode": 23}]
        assert session.output("stdout") == "SIGTERM handler ran\n"


def _debuggee_process(session, spawned_process):
    pid = session.all_events("process")[-1]["systemProcessId"]
    # A second Process.wait() can reap the child before its Popen caches the status.
    if spawned_process is not None and spawned_process.pid == pid:
        return spawned_process
    return psutil.Process(pid)


@pytest.mark.parametrize("run", _cli_sessions)
@pytest.mark.parametrize("stopped", [False, True], ids=["running", "breakpoint"])
def test_terminate_runs_application_cleanup(pyfile, run, stopped, tracing_backend):
    @pyfile
    def code_to_debug():
        import time

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        try:
            backchannel.send("ready")
            while True:
                time.sleep(0.01)  # @before
        except KeyboardInterrupt:
            print("received KeyboardInterrupt", flush=True)
        finally:
            print("cleanup executed", flush=True)

    with debug.Session() as session:
        session.config.update(
            {
                "onTerminate": "KeyboardInterrupt",
                "redirectOutput": True,
                "subProcess": False,
            }
        )
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            if stopped:
                session.set_breakpoints(code_to_debug, ["before"])
        assert backchannel.receive() == "ready"
        if stopped:
            session.wait_for_stop("breakpoint")

        session.request("terminate")
        session.wait_for_exit()
        assert session.all_events("exited") == [{"exitCode": 0}]
        assert session.output("stdout").replace("\r\n", "\n") == (
            "received KeyboardInterrupt\ncleanup executed\n"
        )
        output = session.all_occurrences_of(
            timeline.Event("output", some.dict.containing({"category": "stdout"}))
        )
        session.expect_realized(
            output[-1] >> timeline.Event("exited") >> timeline.Event("terminated")
        )


@pytest.mark.parametrize(
    "run",
    _cli_sessions + [runners.attach_connect["api"], runners.attach_pid],
)
@pytest.mark.parametrize("stopped", [False, True], ids=["running", "breakpoint"])
def test_caught_termination_remains_debuggable(pyfile, run, stopped, tracing_backend):
    @pyfile
    def code_to_debug():
        import threading
        import time

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        caught = False
        try:
            backchannel.send("ready")
            while True:
                time.sleep(0.01)  # @before
        except KeyboardInterrupt:
            caught = threading.current_thread() is threading.main_thread()
        finally:
            print("cleanup executed", flush=True)
        backchannel.send(("caught", caught))
        assert backchannel.receive() == "after"
        value = 41  # @after
        value += 1  # @step
        backchannel.send(("alive", value))
        assert backchannel.receive() == "exit"

    with debug.Session() as session:
        session.config.update(
            {
                "onTerminate": "KeyboardInterrupt",
                "redirectOutput": True,
                "subProcess": False,
            }
        )
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            session.set_breakpoints(
                code_to_debug, ["before", "after"] if stopped else ["after"]
            )
        assert backchannel.receive() == "ready"
        if stopped:
            session.wait_for_stop("breakpoint")

        session.request("terminate")
        assert backchannel.receive() == ["caught", True]
        assert session.all_events("terminated") == []
        assert session.all_events("exited") == []
        backchannel.send("after")
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "after")]
        )
        assert (
            session.request(
                "evaluate",
                {"expression": "caught", "frameId": stop.frame_id, "context": "watch"},
            )["result"]
            == "True"
        )
        session.request("next", {"threadId": stop.thread_id})
        session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, "step")]
        )
        session.request_continue()
        assert backchannel.receive() == ["alive", 42]
        backchannel.send("exit")
        session.wait_for_exit()


@pytest.mark.parametrize("run", _cli_sessions)
@pytest.mark.parametrize(
    "command, interrupted",
    [("terminate", True), ("disconnect", False), ("disconnect", True)],
    ids=["second-terminate", "force-disconnect", "force-disconnect-after-interrupt"],
)
def test_forceful_termination_does_not_run_cleanup(
    pyfile, run, command, interrupted, tracing_backend
):
    @pyfile
    def code_to_debug():
        import pathlib
        import sys
        import time

        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        def loop():
            count = 0
            while True:
                count += 1  # @before

        try:
            backchannel.send("ready")
            loop()
        except KeyboardInterrupt:
            backchannel.send("caught")
            while True:
                time.sleep(0.01)  # @after
        finally:
            pathlib.Path(sys.argv[1]).write_text("cleanup")

    marker = code_to_debug.dirpath("cleanup.txt")
    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config.update({"onTerminate": "KeyboardInterrupt", "subProcess": False})
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug, args=[str(marker)])):
            session.set_breakpoints(code_to_debug, ["before", "after"])
        assert backchannel.receive() == "ready"
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "before")]
        )
        process = _debuggee_process(session, session.debuggee)
        if interrupted:
            session.request("terminate")
            session.wait_for_stop(
                "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "after")]
            )
            assert backchannel.receive() == "caught"
        session.request(
            command, {"terminateDebuggee": True} if command == "disconnect" else {}
        )
        process.wait(timeout=10)
        session.wait_for_exit()
    assert not marker.check()


@pytest.mark.parametrize("run", _cli_sessions)
@pytest.mark.parametrize("policy", [None, "kill"], ids=["omitted", "kill"])
def test_default_termination_is_forceful(pyfile, run, policy, tracing_backend):
    @pyfile
    def code_to_debug():
        import pathlib
        import sys
        import time

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        try:
            backchannel.send("ready")
            time.sleep(0.01)  # @before
        finally:
            pathlib.Path(sys.argv[1]).write_text("cleanup")

    marker = code_to_debug.dirpath("cleanup.txt")
    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config["subProcess"] = False
        if policy is not None:
            session.config["onTerminate"] = policy
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug, args=[str(marker)])):
            session.set_breakpoints(code_to_debug, ["before"])
        assert backchannel.receive() == "ready"
        session.wait_for_stop("breakpoint")
        process = _debuggee_process(session, session.debuggee)
        session.request("terminate")
        process.wait(timeout=10)
        session.wait_for_exit()
    assert not marker.check()


@pytest.mark.parametrize(
    "run", [runners.launch["internalConsole"], runners.attach_connect["cli"]]
)
@pytest.mark.parametrize("handler", ["custom", "ignore"])
@pytest.mark.parametrize("stopped", [False, True], ids=["running", "breakpoint"])
def test_termination_respects_sigint_handler(
    pyfile, run, handler, stopped, tracing_backend
):
    @pyfile
    def code_to_debug():
        import os
        import signal
        import sys
        import threading
        import time

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        calls = []

        def handle_sigint(signum, frame):
            is_main = threading.current_thread() is threading.main_thread()  # @handler
            calls.append(is_main)
            backchannel.send("handled")

        signal.signal(
            signal.SIGINT, handle_sigint if sys.argv[1] == "custom" else signal.SIG_IGN
        )
        backchannel.send("ready")
        while True:
            time.sleep(0.01)  # @before
            if os.path.exists(sys.argv[2]):
                object()  # @after

    stop_file = code_to_debug.dirpath("stop.txt")
    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config.update({"onTerminate": "KeyboardInterrupt", "subProcess": False})
        backchannel = session.open_backchannel()
        with run(
            session, targets.Program(code_to_debug, args=[handler, str(stop_file)])
        ):
            if stopped:
                session.set_breakpoints(code_to_debug, ["before"])
        assert backchannel.receive() == "ready"
        if stopped:
            session.wait_for_stop("breakpoint")
        session.set_breakpoints(
            code_to_debug, ["handler", "after"] if handler == "custom" else ["after"]
        )
        session.request("terminate")
        if handler == "custom":
            session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(code_to_debug, "handler")],
            )
            session.request_continue()
            assert backchannel.receive() == "handled"
        stop_file.write("stop")
        stop = session.wait_for_stop("breakpoint")
        assert session.request(
            "evaluate",
            {"expression": "calls", "frameId": stop.frame_id, "context": "watch"},
        )["result"] == ("[True]" if handler == "custom" else "[]")
        assert session.all_events("terminated") == []
        process = _debuggee_process(session, session.debuggee)
        session.request("terminate")
        process.wait(timeout=10)
        session.wait_for_exit()


def test_detaching_cancels_pending_interruption(pyfile, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee
        from debugpy.server.tracing import tracer
        from debuggee import backchannel

        debuggee.setup()
        try:
            previous = tracer._engine.suspend_current_thread_tracing()
            try:
                backchannel.send("ready")
                assert backchannel.receive() == "continue"
            finally:
                tracer._engine.resume_current_thread_tracing(previous)
        except KeyboardInterrupt:
            backchannel.send("interrupted")
        else:
            backchannel.send("continued")

    with debug.Session() as session:
        session.config.update({"onTerminate": "KeyboardInterrupt", "subProcess": False})
        backchannel = session.open_backchannel()
        with runners.attach_connect["cli"](session, targets.Program(code_to_debug)):
            pass
        assert backchannel.receive() == "ready"
        session.request("terminate")
        session.disconnect()
        backchannel.send("continue")
        assert backchannel.receive() == "continued"
        session.debuggee.wait(timeout=10)


@pytest.mark.parametrize(
    "policy", [None, "KeyboardInterrupt"], ids=["default", "opt-in"]
)
def test_reattachment_resets_termination_policy_and_attempt(
    pyfile, policy, tracing_backend
):
    @pyfile
    def code_to_debug():
        import time

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        for attempt in range(2):
            try:
                backchannel.send(("ready", attempt))
                while True:
                    time.sleep(0.01)  # @before
            except KeyboardInterrupt:
                backchannel.send(("caught", attempt))
                assert backchannel.receive() == "continue"

    with debug.Session() as first:
        first.expected_exit_code = None
        first.captured_output = set()
        first.config.update({"onTerminate": "KeyboardInterrupt", "subProcess": False})
        backchannel = first.open_backchannel()
        with runners.attach_connect["cli"](first, targets.Program(code_to_debug)):
            first.set_breakpoints(code_to_debug, ["before"])
        assert backchannel.receive() == ["ready", 0]
        first.wait_for_stop("breakpoint")
        first.request("terminate")
        assert backchannel.receive() == ["caught", 0]
        expected_sockets = first.expected_adapter_sockets.copy()
        exit_code_unavailable = first.exit_code_unavailable
        first.disconnect()

        with debug.Session() as second:
            second.expected_exit_code = some.int
            second.exit_code_unavailable = exit_code_unavailable
            second.config.update(first.config)
            del second.config["onTerminate"]
            if policy is not None:
                second.config["onTerminate"] = policy
            second.expected_adapter_sockets = expected_sockets
            second.connect_to_adapter(
                (second.config["connect"]["host"], second.config["connect"]["port"])
            )
            with second.request_attach():
                second.set_breakpoints(code_to_debug, ["before"])
            backchannel.send("continue")
            assert backchannel.receive() == ["ready", 1]
            second.wait_for_stop("breakpoint")
            process = _debuggee_process(second, first.debuggee)
            second.request("terminate")
            if policy is not None:
                assert backchannel.receive() == ["caught", 1]
                assert second.all_events("terminated") == []
                backchannel.send("continue")
            process.wait(timeout=10)
            second.wait_for_exit()
        first.wait_for_exit()


def test_termination_interrupts_main_thread_when_worker_is_stopped(
    pyfile, tracing_backend
):
    @pyfile
    def code_to_debug():
        import threading
        import time

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        start = threading.Event()
        finish = threading.Event()

        def worker():
            start.wait()
            while not finish.is_set():
                time.sleep(0.01)  # @worker

        thread = threading.Thread(target=worker)
        try:
            thread.start()
            backchannel.send("ready")
            start.set()
            while True:
                time.sleep(0.01)
        except KeyboardInterrupt:
            backchannel.send(threading.current_thread() is threading.main_thread())
        finally:
            finish.set()
        thread.join()

    with debug.Session() as session:
        session.config.update({"onTerminate": "KeyboardInterrupt", "subProcess": False})
        backchannel = session.open_backchannel()
        with runners.attach_connect["cli"](session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["worker"])
        assert backchannel.receive() == "ready"
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "worker")]
        )
        session.set_breakpoints(code_to_debug, [])
        session.request("terminate")
        assert backchannel.receive() is True
        session.debuggee.wait(timeout=10)


@pytest.mark.parametrize("run", _cli_sessions)
def test_uncaught_interruption_runs_cleanup_without_fabricating_exit_status(
    pyfile, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import time

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        try:
            backchannel.send("ready")
            while True:
                time.sleep(0.01)
        finally:
            print("cleanup executed", flush=True)

    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config.update(
            {
                "onTerminate": "KeyboardInterrupt",
                "redirectOutput": True,
                "subProcess": False,
            }
        )
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            pass
        assert backchannel.receive() == "ready"
        process = _debuggee_process(session, session.debuggee)
        session.request("terminate")
        process.wait(timeout=10)
        session.wait_for_exit()
        assert session.output("stdout").replace("\r\n", "\n") == "cleanup executed\n"
        if run.request == "launch":
            assert session.exit_code != 0
        else:
            assert session.all_events("exited") == []
            assert session.debuggee.returncode != 0
