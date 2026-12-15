# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import psutil
import pytest
import subprocess
import sys
import threading

from debugpy.common import log, messaging
from tests import debug
from tests.debug import runners
from tests.patterns import some


@pytest.mark.parametrize(
    "scenario",
    ["normal-startup", "delayed-startup-inventory", "withheld-eof"],
)
def test_stdio_disconnect_and_client_eof(pyfile, scenario):
    @pyfile
    def adapter_script():
        import argparse
        import sys
        import threading

        from debugpy.adapter import __main__, clients, servers, sessions
        from debugpy.common import messaging

        scenario = sys.argv[2]
        if scenario == "delayed-startup-inventory":
            sockets_started = threading.Event()
            sockets_sent = threading.Event()
            client_eof = threading.Event()
            send_event = messaging.JsonMessageChannel.send_event
            read_json = messaging.JsonIOStream.read_json
            disconnect_request = clients.Client.disconnect_request

            def delayed_send_event(channel, event, body=None):
                if (
                    event == "debugpySockets"
                    and threading.current_thread() is threading.main_thread()
                ):
                    sockets_started.set()
                    if not client_eof.wait(timeout=10):
                        raise RuntimeError("Client EOF was not observed")
                    send_event(channel, event, body)
                    sockets_sent.set()
                else:
                    send_event(channel, event, body)

            def delayed_disconnect_request(client, request):
                if not sockets_started.wait(timeout=10):
                    raise RuntimeError("Initial socket inventory was not started")
                return disconnect_request(client, request)

            def delayed_read_json(stream, decoder=None):
                try:
                    return read_json(stream, decoder)
                except messaging.NoMoreMessages:
                    # Keep stdout open until the in-flight startup event is written.
                    client_eof.set()
                    if not sockets_sent.wait(timeout=10):
                        raise RuntimeError("Initial socket inventory was not sent")
                    raise

            messaging.JsonMessageChannel.send_event = delayed_send_event
            messaging.JsonIOStream.read_json = delayed_read_json
            clients.Client.disconnect_request = delayed_disconnect_request

        stop_serving = servers.stop_serving

        def stop_after_eof():
            if sessions._sessions:
                (session,) = sessions._sessions
                parser = session.client.channel._parser_thread
                parser.join(timeout=10)
                if parser.is_alive():
                    raise RuntimeError("Client EOF was not observed")
            stop_serving()

        if scenario != "withheld-eof":
            servers.stop_serving = stop_after_eof
        __main__.main(
            argparse.Namespace(
                port=None,
                host="127.0.0.1",
                for_server=None,
                server_access_token=None,
                log_stderr=False,
                log_dir=sys.argv[1],
            )
        )

    process = psutil.Popen(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            str(adapter_script),
            log.log_dir,
            scenario,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )

    def kill_adapter():
        try:
            owned = [process] + process.children(recursive=True)
        except psutil.NoSuchProcess:
            return
        for child in reversed(owned):
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass

    watchdog = threading.Timer(20, kill_adapter)
    watchdog.start()
    stream = messaging.JsonIOStream.from_process(process)
    responses = []
    try:
        for seq, command, arguments in [
            (1, "initialize", {"adapterID": "disconnect-eof"}),
            (2, "disconnect", {}),
        ]:
            stream.write_json(
                {
                    "seq": seq,
                    "type": "request",
                    "command": command,
                    "arguments": arguments,
                }
            )
            while True:
                message = stream.read_json()
                if message.get("type") == "response":
                    responses.append(message)
                    if message["request_seq"] == seq:
                        assert message["success"], message
                        break
        if scenario != "withheld-eof":
            process.stdin.close()
        assert process.wait(timeout=15) == 0
        trailing_events = []
        while True:
            try:
                message = stream.read_json()
            except messaging.NoMoreMessages:
                break
            if message.get("type") == "response":
                responses.append(message)
            else:
                assert message.get("type") == "event", message
                trailing_events.append(message["event"])
        assert [response["request_seq"] for response in responses] == [1, 2]
        if scenario == "delayed-startup-inventory":
            assert "debugpySockets" in trailing_events
    finally:
        watchdog.cancel()
        watchdog.join()
        if process.poll() is None:
            kill_adapter()
            process.wait(timeout=5)
        stream.close()


@pytest.mark.parametrize("run", runners.all_attach_socket)
def test_continue_on_disconnect_for_attach(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        def verify_detached():
            monitoring = getattr(sys, "monitoring", None)
            if monitoring is not None and monitoring.get_tool(monitoring.DEBUGGER_ID) == "debugpy":
                tool = monitoring.DEBUGGER_ID
                assert monitoring.get_events(tool) == 0
                assert monitoring.get_local_events(tool, sys._getframe(1).f_code) == 0

        verify_detached()  # @bp
        backchannel.send("continued")

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["bp"])
            session.request("setFunctionBreakpoints", {"breakpoints": [{"name": "unrelated"}]})
            session.request("setExceptionBreakpoints", {"filters": ["raised", "uncaught"]})

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        session.disconnect()
        assert "continued" == backchannel.receive()


@pytest.mark.parametrize("run", runners.all_launch)
def test_exit_on_disconnect_for_launch(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import sys

        debuggee.setup()
        filename = sys.argv[1]  # @bp
        # Disconnect happens here; subsequent lines should not run.
        with open(filename, "w") as f:
            f.write("failed")

    filename = (code_to_debug.dirpath() / "failed.txt").strpath

    with debug.Session() as session:
        session.expected_exit_code = some.int
        with run(session, target(code_to_debug, args=[filename])):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        session.disconnect()

    assert not os.path.exists(filename)


@pytest.mark.parametrize("run", runners.all_launch)
def test_terminate_debuggee_capability_advertised(pyfile, target, run):
    """The adapter must advertise supportTerminateDebuggee so clients know they
    may send terminateDebuggee on disconnect (port upstream debugpy #1824)."""

    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        print("ok")  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        assert session.initialize_response["supportTerminateDebuggee"] is True
        session.request_continue()


@pytest.mark.parametrize("run", runners.all_attach_socket)
def test_terminate_debuggee_on_disconnect_for_attach(pyfile, target, run):
    """When attached, disconnect with terminateDebuggee=True must terminate the
    debuggee rather than letting it continue (port upstream debugpy #1824)."""

    @pyfile
    def code_to_debug():
        import debuggee
        import sys

        debuggee.setup()
        filename = sys.argv[1]  # @bp
        # If the debuggee is terminated on disconnect, this line never runs.
        with open(filename, "w") as f:
            f.write("continued")

    filename = (code_to_debug.dirpath() / "continued.txt").strpath

    with debug.Session() as session:
        session.expected_exit_code = some.int
        with run(session, target(code_to_debug, args=[filename])):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        session.request("disconnect", {"terminateDebuggee": True})
        session.wait_for_terminated()
        session.debuggee.wait(timeout=10)

    assert not os.path.exists(filename)
