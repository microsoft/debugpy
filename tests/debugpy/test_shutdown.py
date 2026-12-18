# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Tests for clean debuggee shutdown.

Regression coverage for parity with upstream debugpy#1826 ("Suppress warning on
exit by properly closing pydevd socket"): a debuggee that finished a debug
session must not leak its connection to the adapter as an unclosed socket, which
would surface as a ResourceWarning during interpreter shutdown.
"""

import json
import os
import socket
import subprocess
import sys

import pytest

import debugpy
from debugpy.common import messaging
from tests import debug, timeline
from tests.debug import comms, output, runners, targets
from tests.debug.session import normalize_exit_code
from tests.patterns import some


@pytest.mark.parametrize(
    "run", [runners.attach_listen["cli"], runners.attach_connect["cli"]]
)
def test_cli_exit_status_with_startup_exit_handler(pyfile, run):
    @pyfile
    def sitecustomize():
        import atexit
        import os
        import sys

        sys._debugpy_test_early_exit_handler = True

        @atexit.register
        def startup_exit():
            print(f"startup-exit-output-{os.getpid()}", flush=True)

    @pyfile
    def code_to_debug():
        import sys

        import debuggee

        debuggee.setup()
        assert sys._debugpy_test_early_exit_handler
        print("target-output", flush=True)

    with debug.Session() as session:
        session.config.update({"redirectOutput": True, "subProcess": False})
        session.spawn_debuggee.env.prepend_to("PYTHONPATH", sitecustomize.dirname)
        with run(session, targets.Program(code_to_debug)):
            pass

        session.wait_for_exit()
        assert session.all_events("exited") == [{"exitCode": 0}]
        assert session.output("stdout").replace("\r\n", "\n") == "target-output\n"
        assert isinstance(session.captured_output, output.CapturedOutput)
        session.captured_output.wait(timeout=5)
        native_stdout = session.captured_stdout("utf-8")
        assert isinstance(native_stdout, str)
        debuggee_pid = session.all_events("process")[-1]["systemProcessId"]
        assert f"startup-exit-output-{debuggee_pid}" in native_stdout.splitlines()
        stdout_events = session.all_occurrences_of(
            timeline.Event("output", some.dict.containing({"category": "stdout"}))
        )
        session.expect_realized(
            stdout_events[-1]
            >> timeline.Event("exited")
            >> timeline.Event("terminated")
        )


@pytest.mark.parametrize(
    "run",
    [
        runners.launch["internalConsole"],
        runners.attach_listen["cli"],
        pytest.param(
            runners.attach_connect["cli"].with_options(adapter_startup_timeout=60)
            if sys.platform == "win32"
            else runners.attach_connect["cli"],
            id="attach_connect(cli)",
        ),
    ],
)
@pytest.mark.parametrize("target", targets.all)
@pytest.mark.parametrize(
    ("exit_statement", "exit_code"),
    [
        pytest.param("pass", 0, id="normal"),
        pytest.param("raise SystemExit(None)", 0, id="exit-none"),
        pytest.param("raise SystemExit(0)", 0, id="exit-zero"),
        pytest.param("raise SystemExit(True)", 1, id="exit-bool"),
        pytest.param("raise SystemExit(23)", 23, id="exit-code"),
        pytest.param(
            "raise SystemExit(256)",
            256 if sys.platform == "win32" else 0,
            id="exit-truncated",
        ),
        pytest.param(
            "raise SystemExit(-1)",
            -1 if sys.platform == "win32" else 255,
            id="exit-negative",
        ),
        pytest.param(
            "raise SystemExit(-1073741510)",
            -1073741510 if sys.platform == "win32" else 58,
            id="exit-control-c-status",
        ),
        pytest.param(
            "raise SystemExit(2147483647)",
            2147483647 if sys.platform == "win32" else 255,
            id="exit-int32-max",
        ),
        pytest.param("raise SystemExit('message')", 1, id="exit-message"),
        pytest.param("raise RuntimeError('failure')", 1, id="uncaught"),
    ],
)
def test_exit_status(pyfile, target, run, exit_statement, exit_code):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee

        debuggee.setup()
        exec(sys.argv[1])

    with debug.Session() as session:
        session.expected_exit_code = exit_code
        with run(session, target(code_to_debug, args=[exit_statement])):
            pass

        session.wait_for_exit()
        assert session.exit_code == exit_code
        assert session.all_events("exited") == [{"exitCode": exit_code}]
        session.expect_realized(
            timeline.Event("exited", {"exitCode": exit_code})
            >> timeline.Event("terminated")
        )


@pytest.mark.parametrize(
    "run",
    [
        runners.launch["internalConsole"],
        runners.attach_listen["cli"],
        runners.attach_connect["cli"],
    ],
)
@pytest.mark.parametrize(
    "selection, exit_code, should_stop, expected_exit_code",
    [
        pytest.param([0], 256, False, 256 if sys.platform == "win32" else 0, id="raw-unselected"),
        pytest.param([256], 256, True, 256 if sys.platform == "win32" else 0, id="raw-selected"),
        pytest.param(
            [-1], -1, True, -1 if sys.platform == "win32" else 255, id="negative"
        ),
        pytest.param([], "error", True, 1, id="noninteger"),
    ],
)
def test_systemexit_selection_preserves_exit_status(
    pyfile, run, selection, exit_code, should_stop, expected_exit_code
):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        assert backchannel.receive() == "exit"
        sys.exit(eval(sys.argv[1]))  # @exit

    with debug.Session() as session:
        session.config["breakOnSystemExit"] = selection
        session.expected_exit_code = expected_exit_code
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug, args=[repr(exit_code)])):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        backchannel.send("exit")
        if should_stop:
            session.wait_for_stop(
                "exception",
                expected_frames=[some.dap.frame(code_to_debug, line="exit")],
            )
            session.request_continue()
        session.wait_for_exit()
        assert session.all_events("exited") == [{"exitCode": expected_exit_code}]


@pytest.mark.parametrize(
    "run", [runners.attach_listen["cli"], runners.attach_connect["cli"]]
)
@pytest.mark.parametrize("exit_code", [0, 23])
def test_cli_exit_status_live_publisher(pyfile, run, exit_code):
    @pyfile
    def code_to_debug():
        import sys
        import threading

        import debuggee
        from debugpy.common import messaging

        debuggee.setup()
        original_send_event = messaging.JsonMessageChannel.send_event

        def callback_engines():
            frame = sys._current_frames()[threading.main_thread().ident]
            engines = []
            while frame is not None:
                if (
                    frame.f_code.co_name == "_trace_line"
                    and frame.f_globals["__name__"] == "debugpy.server.tracing.tracer"
                ):
                    engines.append(type(frame.f_locals["self"]._engine).__name__)
                elif (
                    frame.f_code.co_name == "_trace_callback"
                    and frame.f_globals["__name__"]
                    == "debugpy.server.tracing.settrace_engine"
                ):
                    engines.append(type(frame.f_locals["self"]).__name__)
                frame = frame.f_back
            return engines

        def observe_exit(self, event, body=None, *, close_write=False):
            if event == "exited":
                publisher = sys._getframe(1)
                reported_code = body["exitCode"]
                assert publisher.f_code.co_name == "report_exit"  # @publish
                assert reported_code == publisher.f_locals["exit_code"]
            return original_send_event(self, event, body, close_write=close_write)

        messaging.JsonMessageChannel.send_event = observe_exit
        raise SystemExit(int(sys.argv[1]))

    expected_engine = (
        "SettraceEngine"
        if sys.version_info < (3, 12) or os.getenv("DEBUGPY_USE_SETTRACE") == "1"
        else "MonitoringEngine"
    )
    with debug.Session() as session:
        session.expected_exit_code = exit_code
        with run(session, targets.Program(code_to_debug, args=[str(exit_code)])):
            session.set_breakpoints(code_to_debug, ["publish"])

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "publish")]
        )
        for expression, expected in {
            "reported_code": str(exit_code),
            "publisher.f_code.co_name": "'report_exit'",
            "publisher.f_globals['__name__']": "'debugpy.server.cli'",
            "publisher.f_locals['exit_code']": str(exit_code),
            "publisher.f_locals['adapter']._has_started": "True",
            "publisher.f_locals['adapter'].channel is self": "True",
            "callback_engines()": repr([expected_engine]),
        }.items():
            result = session.request(
                "evaluate",
                {"expression": expression, "frameId": stop.frame_id, "context": "watch"},
            )
            assert result["result"] == expected

        session.request_continue()
        session.wait_for_exit()
        assert session.all_events("exited") == [{"exitCode": exit_code}]
        session.expect_realized(
            timeline.Event("stopped")
            >> timeline.Event("continued")
            >> timeline.Event("exited")
            >> timeline.Event("terminated")
        )


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="Requires sys.monitoring")
@pytest.mark.parametrize("exit_code", [0, 3])
def test_cli_exit_status_during_monitoring_registry_update(
    pyfile, monkeypatch, exit_code
):
    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.delenv("DEBUGPY_TRACE_DEBUGPY", raising=False)

    @pyfile
    def code_to_debug():
        import sys
        import threading
        from types import SimpleNamespace
        from weakref import WeakValueDictionary

        import debuggee
        from debugpy.common import util
        from debugpy.server.adapters import Adapter
        from debugpy.server.tracing import _state, monitoring_engine, tracer

        debuggee.setup()
        engine = tracer._engine
        assert isinstance(engine, monitoring_engine.MonitoringEngine)
        lock = _state._cvar
        iterating = threading.Event()
        registered_or_blocked = threading.Event()
        registered = threading.Event()
        codes = [
            compile(f"value = {i}", f"<exit-registry-{i}>", "exec") for i in range(4)
        ]
        state = SimpleNamespace(armed=False, exercised=False)

        class ObservedLock:
            def __init__(self, observed):
                self._lock = observed

            def __enter__(self):
                if not self._lock.acquire(False):
                    if threading.get_ident() == worker.ident:
                        registered_or_blocked.set()
                    self._lock.acquire()

            def __exit__(self, *args):
                self._lock.release()

        class PausingCodes(WeakValueDictionary):
            def values(self):
                for code in super().values():
                    yield code
                    if state.armed and not state.exercised:
                        assert lock._is_owned()
                        state.exercised = True
                        iterating.set()
                        assert registered_or_blocked.wait(5)

        def register():
            engine.suspend_current_thread_tracing()
            assert iterating.wait(10)
            engine.enable_code_tracing(codes[3])
            registered.set()
            registered_or_blocked.set()

        worker = threading.Thread(target=register, daemon=True)
        util.hide_thread_from_debugger(worker)
        worker.start()
        # Selective monitoring can block the writer before it reaches the registry.
        monitoring_engine._monitoring_lock = ObservedLock(_state._monitoring_lock)
        monitoring_engine._cvar = ObservedLock(lock)
        original_disconnect = Adapter.disconnect
        requested = engine._requested_local_events
        monitoring = sys.monitoring
        engine._requested_local_events = lambda code: (
            monitoring.events.LINE if code is codes[3] else requested(code)
        )

        def disconnect(self):
            # Clearing breakpoints refreshes code with stale instruction events.
            with engine._locked_codes():
                engine._codes = PausingCodes({id(code): code for code in codes[:3]})
            for code in codes[:3]:
                monitoring.set_local_events(monitoring.DEBUGGER_ID, code, monitoring.events.INSTRUCTION)
            state.armed = True
            result = original_disconnect(self)
            assert state.exercised
            assert registered.wait(5)
            assert all(not monitoring.get_local_events(monitoring.DEBUGGER_ID, code) for code in codes[:3])
            print("disconnect-completed", flush=True)
            return result

        Adapter.disconnect = disconnect
        raise SystemExit(int(sys.argv[1]))

    with debug.Session() as session:
        # A wrong exit must fail this test, not the channel's fail-fast handler.
        monkeypatch.setattr(session, "expected_exit_code", some.int)
        with runners.attach_connect["cli"](
            session, targets.Program(code_to_debug, args=[str(exit_code)])
        ):
            pass

        session.wait_for_exit()
        assert session.exit_code == exit_code
        assert session.all_events("exited") == [{"exitCode": exit_code}]
        assert isinstance(session.captured_output, output.CapturedOutput)
        session.captured_output.wait(timeout=5)
        native_stdout = session.captured_stdout("utf-8")
        assert isinstance(native_stdout, str)
        assert "disconnect-completed" in native_stdout.splitlines()


@pytest.mark.parametrize(
    "run",
    [
        runners.launch["internalConsole"],
        runners.attach_listen["cli"],
        runners.attach_connect["cli"],
    ],
)
def test_exit_status_after_shutdown(pyfile, run):
    @pyfile
    def code_to_debug():
        import atexit
        import sys
        import threading

        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        def worker():
            backchannel.send("thread")
            assert backchannel.receive() == "finish-thread"

        def on_exit():
            backchannel.send("atexit")
            assert backchannel.receive() == "finish-atexit"
            sys.stdout.write("atexit-output\n")
            sys.stdout.flush()

        atexit.register(on_exit)
        threading.Thread(target=worker).start()

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            pass

        assert backchannel.receive() == "thread"
        backchannel.send("finish-thread")
        assert backchannel.receive() == "atexit"
        # A response drains earlier server events before checking the timeline.
        session.request("threads")
        assert session.all_events("exited") == []
        assert session.all_events("terminated") == []
        backchannel.send("finish-atexit")

        session.wait_for_exit()
        assert session.all_events("exited") == [{"exitCode": 0}]
        assert session.output("stdout").replace("\r\n", "\n") == "atexit-output\n"
        stdout_events = session.all_occurrences_of(
            timeline.Event("output", some.dict.containing({"category": "stdout"}))
        )
        session.expect_realized(
            stdout_events[-1]
            >> timeline.Event("exited")
            >> timeline.Event("terminated")
        )


@pytest.mark.parametrize(
    "run",
    [
        runners.attach_listen["api"],
        runners.attach_connect["api"],
        runners.attach_pid,
    ],
)
@pytest.mark.parametrize(
    ("exit_statement", "exit_code"),
    [
        pytest.param("pass", 0, id="normal"),
        pytest.param("raise SystemExit(23)", 23, id="exit-code"),
        pytest.param("raise RuntimeError('failure')", 1, id="uncaught"),
    ],
)
def test_attach_exit_status_unavailable(
    pyfile, run, exit_statement, exit_code, monkeypatch
):
    if run is runners.attach_pid:
        original_setitem = comms.ScratchPad.__setitem__

        def set_scratchpad(scratchpad, key, value):
            if key != "_attach_pid":
                return original_setitem(scratchpad, key, value)
            # The old release must remain unacknowledged until process exit.
            expression = (
                f"sys.modules['debuggee'].scratchpad[{key!r}] = {value!r}; "
                "__import__('threading').Event().wait()"
            )
            scratchpad.session.request(
                "evaluate", {"context": "repl", "expression": expression}
            )

        monkeypatch.setattr(comms.ScratchPad, "__setitem__", set_scratchpad)

    @pyfile
    def code_to_debug():
        import sys

        import debuggee

        debuggee.setup()
        exec(sys.argv[1])

    with debug.Session() as session:
        session.expected_exit_code = exit_code
        with run(session, targets.Program(code_to_debug, args=[exit_statement])):
            pass

        assert session.exit_code_unavailable is not None
        session.wait_for_exit()
        assert session.all_events("exited") == []
        assert session.debuggee.returncode == exit_code


@pytest.mark.parametrize(
    "run", [runners.attach_listen["cli"], runners.attach_connect["cli"]]
)
@pytest.mark.parametrize(
    "exit_statement",
    [
        pytest.param("import os; os._exit(23)", id="hard-exit"),
        pytest.param("raise KeyboardInterrupt", id="interrupt"),
        pytest.param("raise SystemExit(2**100)", id="exit-overflow"),
    ],
)
def test_cli_exit_status_unavailable(pyfile, run, exit_statement):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee

        debuggee.setup()
        exec(sys.argv[1])

    reference = subprocess.run(
        [sys.executable, "-c", exit_statement], capture_output=True, timeout=10
    )

    with debug.Session() as session:
        session.expected_exit_code = normalize_exit_code(reference.returncode)
        session.exit_code_unavailable = (
            "Abrupt or interpreter-dependent exit: " + exit_statement
        )
        with run(session, targets.Program(code_to_debug, args=[exit_statement])):
            pass

        session.wait_for_exit()
        assert session.all_events("exited") == []


@pytest.mark.parametrize("run", runners.all_attach_socket)
def test_no_unclosed_socket_warning_on_exit(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        print("done")  # @bp

    with debug.Session() as session:
        # Run the debuggee in development mode so that ResourceWarnings (which are
        # hidden by default) are emitted to stderr when the interpreter shuts down.
        session.spawn_debuggee.env["PYTHONDEVMODE"] = "1"

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["bp"])

        session.wait_for_stop()
        session.request_continue()

    stderr = session.captured_stderr("utf-8")
    offending = [
        line
        for line in stderr.splitlines()
        if "ResourceWarning" in line and "socket" in line
    ]
    assert not offending, (
        "Debuggee leaked an unclosed socket on exit:\n" + "\n".join(offending)
    )


@pytest.mark.timeout(30)
@pytest.mark.parametrize("mode", ["connect", "in_process"])
@pytest.mark.parametrize("traffic", ["idle", "queued"])
def test_api_attach_process_event_survives_immediate_exit(pyfile, mode, traffic):
    @pyfile
    def child():
        import json
        import os
        import sys

        import debugpy

        mode = sys.argv[1]
        debugpy.configure(subProcess=False)
        if mode == "in_process":
            _, port = debugpy.listen(("127.0.0.1", 0), in_process_debug_adapter=True)
            print(
                json.dumps(
                    {
                        "debugpy_file": debugpy.__file__,
                        "pid": os.getpid(),
                        "port": port,
                    }
                ),
                flush=True,
            )
        else:
            port = int(sys.argv[2])
            print(
                json.dumps({"debugpy_file": debugpy.__file__, "pid": os.getpid()}),
                flush=True,
            )
            debugpy.connect(("127.0.0.1", port))
        debugpy.wait_for_client()

    listener = None
    if mode == "connect":
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        command = [
            sys.executable,
            "-Xfrozen_modules=off",
            str(child),
            mode,
            str(listener.getsockname()[1]),
        ]
    else:
        command = [sys.executable, "-Xfrozen_modules=off", str(child), mode]

    try:
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as process:
            try:
                assert process.stdout is not None
                first_line = process.stdout.readline()
                assert first_line, process.stderr.read().decode(errors="replace")
                metadata = json.loads(first_line)
                assert os.path.normcase(metadata["debugpy_file"]) == os.path.normcase(
                    debugpy.__file__
                )

                if mode == "connect":
                    assert listener is not None
                    sock = listener.accept()[0]
                else:
                    sock = socket.create_connection(
                        ("127.0.0.1", metadata["port"]), timeout=5
                    )

                with sock:
                    sock.settimeout(5)
                    peer = messaging.JsonIOStream.from_socket(sock)
                    try:
                        peer.write_json(
                            {
                                "seq": 1,
                                "type": "request",
                                "command": "initialize",
                                "arguments": {"adapterID": "debugpy"},
                            }
                        )
                        init_response = peer.read_json()
                        assert init_response["type"] == "response"
                        assert init_response["command"] == "initialize"
                        assert init_response["success"] is True

                        peer.write_json(
                            {
                                "seq": 2,
                                "type": "request",
                                "command": "attach",
                                "arguments": {},
                            }
                        )
                        attach_messages = [peer.read_json(), peer.read_json()]
                        assert any(
                            msg.get("type") == "response"
                            and msg.get("command") == "attach"
                            and msg.get("success") is True
                            for msg in attach_messages
                        ), attach_messages
                        assert any(
                            msg.get("type") == "event"
                            and msg.get("event") == "initialized"
                            for msg in attach_messages
                        ), attach_messages

                        peer.write_json(
                            {
                                "seq": 3,
                                "type": "request",
                                "command": "configurationDone",
                                "arguments": {},
                            }
                        )
                        if traffic == "queued":
                            peer.write_json(
                                {
                                    "seq": 4,
                                    "type": "request",
                                    "command": "threads",
                                    "arguments": {},
                                }
                            )

                        # Delay reading until after the child process exits so any
                        # ungraceful TCP teardown (e.g. WinError 10054) surfaces.
                        _, stderr = process.communicate(timeout=5)
                        assert process.returncode == 0, stderr.decode(errors="replace")
                        assert stderr == b""

                        received = []
                        while True:
                            try:
                                received.append(peer.read_json())
                            except messaging.NoMoreMessages as exc:
                                assert exc.cause is None
                                break

                        assert any(
                            msg.get("type") == "response"
                            and msg.get("command") == "configurationDone"
                            and msg.get("success") is True
                            for msg in received
                        ), received
                        process_events = [
                            msg
                            for msg in received
                            if msg.get("type") == "event"
                            and msg.get("event") == "process"
                        ]
                        assert len(process_events) == 1, received
                        assert process_events[0]["body"] == some.dict.containing(
                            {
                                "startMethod": "attach",
                                "isLocalProcess": True,
                                "systemProcessId": metadata["pid"],
                            }
                        )
                        assert not any(
                            msg.get("type") == "event" and msg.get("event") == "exited"
                            for msg in received
                        ), received
                    finally:
                        peer.close()
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate(timeout=5)
    finally:
        if listener is not None:
            listener.close()
