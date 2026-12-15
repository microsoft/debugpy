# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import psutil
import pytest
import socket
import time
from json import JSONDecodeError

from debugpy.common import json, messaging, sockets
from tests import debug, timeline
from tests.debug import runners, targets
from tests.patterns import some


_ipv6_hosts = [
    "127.0.0.1",
    pytest.param(
        "::1",
        marks=pytest.mark.skipif(
            not sockets.can_bind_ipv6_localhost(),
            reason="IPv6 loopback not available",
        ),
    ),
]


def _attach_pid_available():
    """Check if attach-to-pid is available (and reliable in CI) on this platform."""
    return runners.attach_pid_available()


@pytest.mark.parametrize("run", runners.all_attach_connect)
def test_attach_connect_uses_independent_published_ports(pyfile, run):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(debuggee.session_id)
        assert backchannel.receive() == "exit"

    with debug.Session() as first, debug.Session() as second:
        for session in (first, second):
            session.open_backchannel()

            def before_connect(address, session=session):
                client = json.loads(session.adapter_endpoints.read())["client"]
                assert address == (client["host"], client["port"])
                assert session.config["connect"] == client

            session.before_connect = before_connect
            with run(session, targets.Program(code_to_debug)):
                pass
            assert session.backchannel.receive() == session.id

        assert first.config["connect"]["port"] > 0
        assert second.config["connect"]["port"] > 0
        assert first.config["connect"]["port"] != second.config["connect"]["port"]
        first.backchannel.send("exit")
        second.backchannel.send("exit")


def test_cli_attach_after_port_readiness_check(pyfile):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send("attached")

    with debug.Session() as session:
        backchannel = session.open_backchannel()

        def check_port(address):
            with socket.create_connection(address, timeout=5):
                pass

        session.before_connect = check_port
        with runners.attach_connect["cli"](session, targets.Program(code_to_debug)):
            pass
        assert backchannel.receive() == "attached"


@pytest.mark.parametrize("run", runners.all_attach_connect)
def test_attach_connect_occupied_port_fails_with_startup_diagnostics(
    pyfile, monkeypatch, run
):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

    with sockets.create_server(runners.attach_connect.host) as owner:
        host, port = sockets.get_address(owner)
        monkeypatch.setattr(runners.attach_connect, "port", port)
        with pytest.raises(RuntimeError, match="debuggee exited with code") as error:
            with debug.Session() as session:
                with run(session, targets.Program(code_to_debug)):
                    pass

        diagnostic = str(error.value)
        assert "Can't listen for client connections:" in diagnostic
        assert "Captured stderr:" in diagnostic
        assert str(port) in diagnostic
        assert session.debuggee.poll() is not None
        assert not session.adapter_endpoints.check()
        assert sockets.get_address(owner) == (host, port)


@pytest.mark.parametrize("capture", [set(), {"stderr"}], ids=["uncaptured", "stderr"])
def test_attach_startup_exit_before_endpoints(pyfile, capture):
    @pyfile
    def code_to_debug():
        import sys
        from debuggee import backchannel

        backchannel.send("ready")
        assert backchannel.receive() == "exit"
        print("original startup diagnostic", file=sys.stderr, flush=True)
        sys.exit(23)

    with pytest.raises(RuntimeError, match="debuggee exited with code 23") as error:
        with debug.Session() as session:
            session.captured_output = capture
            backchannel = session.open_backchannel()
            session.spawn_debuggee([code_to_debug])
            assert backchannel.receive() == "ready"
            backchannel.send("exit")
            session.wait_for_adapter_socket()

    assert session.debuggee.poll() == 23
    assert not session.adapter_endpoints.check()
    if capture:
        assert "original startup diagnostic" in str(error.value)
    else:
        assert "Captured stderr:\n<not captured>" in str(error.value)


def test_attach_startup_live_process_has_bounded_wait(pyfile):
    @pyfile
    def code_to_debug():
        from debuggee import backchannel

        backchannel.send("ready")
        backchannel.receive()

    with pytest.raises(RuntimeError, match="timed out after 0.2s"):
        with debug.Session() as session:
            backchannel = session.open_backchannel()
            session.spawn_debuggee([code_to_debug])
            assert backchannel.receive() == "ready"
            session.wait_for_adapter_socket(timeout=0.2)

    assert session.debuggee.poll() is not None
    assert session.backchannel is None
    assert not session.adapter_endpoints.check()


@pytest.mark.parametrize("method", ["cli", "api"])
@pytest.mark.parametrize("fault", ["endpoints", "late-ownership"])
def test_attach_startup_cleans_up_owned_and_late_adapters(
    pyfile, tmpdir, method, fault
):
    @pyfile
    def adapter_wrapper():
        import builtins
        import json
        import os
        import sys
        import time

        from debugpy.adapter import __main__, clients
        from debugpy.common import sockets

        original_open = builtins.open
        probe = os.environ["OWNERSHIP_PROBE"]
        release = os.environ["OWNERSHIP_RELEASE"]
        fault = os.environ["OWNERSHIP_FAULT"]

        def report(address=None):
            with original_open(probe, "w") as f:
                json.dump({"pid": os.getpid(), "address": address}, f)

        serve = clients.serve

        def record_bind(*args, **kwargs):
            with original_open(probe + ".bound", "w") as f:
                f.write("binding")
            return serve(*args, **kwargs)

        clients.serve = record_bind

        if fault == "late-ownership":
            register = __main__._report_test_adapter

            def delayed_registration():
                report()
                while not os.path.exists(release):
                    time.sleep(0.01)
                register()

            __main__._report_test_adapter = delayed_registration
        else:
            endpoints = os.environ["DEBUGPY_ADAPTER_ENDPOINTS"]

            def stalled_publication(path, mode="r", *args, **kwargs):
                if path == endpoints and mode == "w":
                    report(sockets.get_address(clients.listener))
                    while True:
                        time.sleep(0.1)
                return original_open(path, mode, *args, **kwargs)

            builtins.open = stalled_publication

        __main__.main(__main__._parse_argv(sys.argv))

    @pyfile
    def code_to_debug():
        import subprocess
        import sys

        import debugpy
        from debugpy.server import api, cli

        wrapper, method = sys.argv[1:]
        popen = subprocess.Popen

        def spawn_adapter(args, *pargs, **kwargs):
            if len(args) > 1 and args[1] == api._adapter_dir():
                args = [args[0], wrapper, *args[2:]]
            return popen(args, *pargs, **kwargs)

        subprocess.Popen = spawn_adapter
        if method == "api":
            debugpy.listen(("127.0.0.1", 0))
            debugpy.wait_for_client()
        else:
            sys.argv = [
                "debugpy",
                "--listen",
                "127.0.0.1:0",
                "--wait-for-client",
                "-c",
                "pass",
            ]
            cli.main()

    probe = tmpdir / "adapter_probe.json"
    release = tmpdir / "release_adapter"
    adapter = None
    try:
        with pytest.raises(RuntimeError, match="timed out after 0.2s"):
            with debug.Session() as session:
                session.spawn_debuggee.env.update(
                    OWNERSHIP_PROBE=probe.strpath,
                    OWNERSHIP_RELEASE=release.strpath,
                    OWNERSHIP_FAULT=fault,
                )
                session.spawn_debuggee([code_to_debug, adapter_wrapper, method])
                deadline = time.monotonic() + 20
                while True:
                    try:
                        with open(probe.strpath, encoding="utf-8") as f:
                            data = json.loads(f.read())
                        break
                    except (FileNotFoundError, JSONDecodeError):
                        assert session.debuggee.poll() is None
                        assert time.monotonic() < deadline, "adapter never reached gate"
                        time.sleep(0.01)
                adapter = psutil.Process(data["pid"])
                owned_pids = [
                    process.pid for process in session._adapter_tracker.processes
                ]
                assert owned_pids == ([adapter.pid] if fault == "endpoints" else [])
                session.wait_for_adapter_socket(timeout=0.2)

        assert session.debuggee.poll() is not None
        assert not session.adapter_endpoints.check()
        release.ensure()
        deadline = time.monotonic() + 5
        while session._adapter_tracker._is_running(adapter):
            assert time.monotonic() < deadline, "adapter survived failed startup"
            time.sleep(0.01)
        if fault == "endpoints":
            with sockets.create_client_for_host(data["address"][0]) as sock:
                sock.settimeout(1)
                assert sock.connect_ex(tuple(data["address"])) != 0
        else:
            assert not (tmpdir / "adapter_probe.json.bound").check()
    finally:
        release.ensure()
        if adapter is not None and session._adapter_tracker._is_running(adapter):
            adapter.kill()


def test_attach_listen_refuses_remote_without_opt_in():
    with debug.Session() as session:
        session.expected_exit_code = None
        session.spawn_adapter.env[sockets.ALLOW_REMOTE_ENV] = "0"
        session.spawn_adapter()

        with pytest.raises(
            messaging.MessageHandlingError, match="DEBUGPY_ALLOW_REMOTE=1"
        ):
            session.request("attach", {"listen": {"host": "0.0.0.0", "port": 0}})

        assert session.adapter.poll() is None


def test_attach_listen_allows_remote_with_opt_in(pyfile):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        import debugpy

        debuggee.setup()
        debugpy.connect(("127.0.0.1", int(sys.argv[1])))
        debugpy.wait_for_client()

    with debug.Session() as session:
        session.exit_code_unavailable = "API attach does not own the entry point."
        session.spawn_adapter.env[sockets.ALLOW_REMOTE_ENV] = "1"
        session.config["listen"] = {"host": "0.0.0.0", "port": 0}

        def spawn_debuggee(occ):
            session.spawn_debuggee([code_to_debug, str(occ.body["port"])])

        session.timeline.when(timeline.Event("debugpyWaitingForServer"), spawn_debuggee)
        session.spawn_adapter()
        with session.request_attach():
            pass


@pytest.mark.parametrize(
    ("target_type", "expected_name"),
    [
        (targets.Program, lambda path: path.strpath),
        (targets.Module, lambda path: path.purebasename),
        (targets.Code, lambda path: "-c"),
    ],
)
@pytest.mark.parametrize(
    "run",
    [
        runners.launch.with_options(console="internalConsole"),
        runners.attach_connect["cli"],
    ],
)
def test_attach_process_name(pyfile, run, target_type, expected_name):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

    with debug.Session() as session:
        with run(session, target_type(code_to_debug)):
            pass

        process = session.all_events("process")[-1]
        assert process["name"] == expected_name(code_to_debug)


@pytest.mark.parametrize("target", targets.all_named)
def test_wait_for_client_waits_for_process_event(pyfile, target):
    @pyfile
    def code_to_debug():
        import sys
        import threading

        import debuggee
        import debugpy
        from debuggee import backchannel
        from debugpy.common import messaging

        debuggee.setup()
        debugpy.configure(subProcess=False)
        process_published = threading.Event()
        send_event = messaging.JsonMessageChannel.send_event

        def gated_send_event(channel, event, body=None):
            if event == "process":
                backchannel.send(
                    {"publishing": True, "connected": debugpy.is_client_connected()}
                )
                assert backchannel.receive() == "publish"
            send_event(channel, event, body)
            if event == "process":
                process_published.set()

        messaging.JsonMessageChannel.send_event = gated_send_event
        debugpy.connect((sys.argv[1], int(sys.argv[2])))
        backchannel.send("waiting")
        debugpy.wait_for_client()
        backchannel.send({"finished": process_published.is_set()})

    with debug.Session() as session:
        session.exit_code_unavailable = "API attach does not own the entry point."
        backchannel = session.open_backchannel()
        session.config["listen"] = {"host": runners.attach_listen.host, "port": 0}

        def spawn_debuggee(occ):
            debug_target = target(
                code_to_debug, args=[occ.body["host"], str(occ.body["port"])]
            )
            session.spawn_debuggee(debug_target.cli(session.spawn_debuggee.env))

        session.timeline.when(timeline.Event("debugpyWaitingForServer"), spawn_debuggee)
        session.spawn_adapter()
        session.expect_server_socket()
        session.config.normalize()
        attach = session.send_request("attach", session.config)
        session.wait_for_next_event("initialized")
        assert backchannel.receive() == "waiting"

        # Drive configuration explicitly so a regression cannot strand the
        # configuration context waiting for a process event that will never arrive.
        configuration_done = session.send_request("configurationDone")
        assert backchannel.receive() == {"publishing": True, "connected": False}
        assert session.debuggee.poll() is None
        backchannel.send("publish")
        configuration_done.wait_for_response(freeze=False)
        attach.wait_for_response(freeze=False)

        startup = session.wait_for_next(
            timeline.Event("process") | timeline.Event("terminated")
        )
        assert startup.event == "process"
        assert backchannel.receive() == {"finished": True}
        session.wait_for_exit()
        session.expect_realized(
            timeline.Event("process") >> timeline.Event("terminated")
        )


def test_attach_breakpoint_during_readiness_publication(pyfile):
    @pyfile
    def code_to_debug():
        import sys
        import threading

        import debuggee
        import debugpy
        from debuggee import backchannel
        from debugpy.common import messaging, util
        from debugpy.server import api
        from debugpy.server.adapters import Adapter

        debuggee.setup()
        debugpy.configure(subProcess=False)
        publish_readiness = threading.Event()
        begin_release = threading.Event()
        checking_readiness = threading.local()
        set_connected = Adapter.connected_event.set
        is_connected = Adapter.connected_event.is_set
        enter_channel = messaging.JsonMessageChannel.__enter__
        is_client_connected = api.is_client_connected

        def gated_set_connected():
            backchannel.send("readiness-pending")
            assert publish_readiness.wait(30)
            set_connected()

        def observed_enter_channel(channel):
            if getattr(checking_readiness, "active", False):
                acquired = channel._lock.acquire(blocking=False)
                if acquired:
                    channel._lock.release()
                backchannel.send({"readiness-locked": not acquired})
            return enter_channel(channel)

        def observed_is_connected():
            connected = is_connected()
            if getattr(checking_readiness, "active", False):
                backchannel.send({"connected": connected})
            return connected

        def observed_is_client_connected():
            checking_readiness.active = True
            try:
                return is_client_connected()
            finally:
                checking_readiness.active = False

        Adapter.connected_event.set = gated_set_connected
        Adapter.connected_event.is_set = observed_is_connected
        messaging.JsonMessageChannel.__enter__ = observed_enter_channel
        api.is_client_connected = observed_is_client_connected

        def release_readiness():
            assert begin_release.wait(30)
            assert backchannel.receive() == "publish-readiness"
            publish_readiness.set()

        release_thread = threading.Thread(target=release_readiness, daemon=True)
        util.hide_thread_from_debugger(release_thread)
        release_thread.start()
        debugpy.listen((sys.argv[1], int(sys.argv[2])))
        # Register before the gate, so a thread-started event cannot acquire the
        # channel lock before the readiness check we are exercising.
        debugpy.debug_this_thread()
        backchannel.send("breakpoint?")
        assert backchannel.receive() == "proceed"
        begin_release.set()
        debugpy.breakpoint()
        backchannel.send("continued")  # @breakpoint
        release_thread.join()

    with debug.Session() as session:
        session.exit_code_unavailable = "API attach does not own the entry point."
        host, port = runners.attach_connect.host, runners.attach_connect.port
        session.config["connect"] = {"host": host, "port": port}
        backchannel = session.open_backchannel()
        session.spawn_debuggee([code_to_debug, host, port])
        host, port = session.wait_for_adapter_socket()
        session.config["connect"] = {"host": host, "port": port}
        assert backchannel.receive() == "breakpoint?"
        session.expect_server_socket()
        session.connect_to_adapter((host, port))
        with session.request_attach():
            pass

        assert backchannel.receive() == "readiness-pending"
        backchannel.send("proceed")
        try:
            # An unsynchronized read reports False instead; unprotected startup
            # leaves the channel unlocked. Release the publisher on any outcome.
            assert backchannel.receive() == {"readiness-locked": True}
        finally:
            backchannel.send("publish-readiness")
        assert backchannel.receive() == {"connected": True}
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "breakpoint")]
        )
        session.request_continue()
        assert backchannel.receive() == "continued"


@pytest.mark.parametrize("stop_method", ["breakpoint", "pause"])
@pytest.mark.parametrize("is_client_connected", ["is_client_connected", ""])
@pytest.mark.parametrize("host", _ipv6_hosts)
@pytest.mark.parametrize("wait_for_client", ["wait_for_client", ""])
def test_attach_api(pyfile, host, wait_for_client, is_client_connected, stop_method):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy
        import sys
        import time
        from debuggee import backchannel, scratchpad

        # Test different ways of calling configure(). 
        debugpy.configure(qt="none", subProcess=True, python=sys.executable)
        debugpy.configure({"qt": "none", "subProcess": True, "python": sys.executable})
        debugpy.configure({"qt": "none"}, python=sys.executable)

        debuggee.setup()
        _, host, port, wait_for_client, is_client_connected, stop_method = sys.argv
        port = int(port)
        debugpy.listen(address=(host, port))

        if wait_for_client:
            backchannel.send("wait_for_client")
            debugpy.wait_for_client()

        if is_client_connected:
            backchannel.send("is_client_connected")
            while not debugpy.is_client_connected():
                print("looping until is_client_connected()")
                time.sleep(0.1)

        if stop_method == "breakpoint":
            backchannel.send("breakpoint?")
            assert backchannel.receive() == "proceed"
            debugpy.breakpoint()
            print("break")  # @breakpoint
        else:
            scratchpad["paused"] = False
            backchannel.send("loop?")
            assert backchannel.receive() == "proceed"
            while not scratchpad["paused"]:
                print("looping until paused")
                time.sleep(0.1)

    with debug.Session() as session:
        session.exit_code_unavailable = "API attach does not own the entry point."
        host = runners.attach_connect.host if host == "127.0.0.1" else host
        port = runners.attach_connect.port
        session.config.update({"connect": {"host": host, "port": port}})

        backchannel = session.open_backchannel()
        session.spawn_debuggee(
            [
                code_to_debug,
                host,
                port,
                wait_for_client,
                is_client_connected,
                stop_method,
            ]
        )
        host, port = session.wait_for_adapter_socket()
        session.config["connect"] = {"host": host, "port": port}

        session.expect_server_socket()
        session.connect_to_adapter((host, port))
        with session.request_attach():
            pass

        assert session.all_events("process")[-1]["name"] == code_to_debug.strpath

        if wait_for_client:
            assert backchannel.receive() == "wait_for_client"

        if is_client_connected:
            assert backchannel.receive() == "is_client_connected"

        if stop_method == "breakpoint":
            assert backchannel.receive() == "breakpoint?"
            backchannel.send("proceed")
            session.wait_for_stop(
                expected_frames=[some.dap.frame(code_to_debug, "breakpoint")]
            )
        elif stop_method == "pause":
            assert backchannel.receive() == "loop?"
            backchannel.send("proceed")
            session.request("pause", freeze=False)
            session.wait_for_stop("pause")
            session.scratchpad["paused"] = True
        else:
            pytest.fail(stop_method)

        session.request_continue()


@pytest.mark.parametrize("run", runners.all_attach_connect)
@pytest.mark.parametrize(
    "selection, should_stop",
    [
        pytest.param((), True, id="omitted"),
        pytest.param(None, True, id="null"),
        pytest.param([7], True, id="replaced"),
        pytest.param([8], False, id="excluded"),
    ],
)
def test_reattach(pyfile, target, run, selection, should_stop):
    @pyfile
    def code_to_debug():
        import time
        import debuggee
        import debugpy
        from debuggee import scratchpad

        debuggee.setup()
        debugpy.breakpoint()
        object()  # @first

        scratchpad["exit"] = False
        while not scratchpad["exit"]:
            time.sleep(0.1)
            debugpy.breakpoint()
            object()  # @second

        try:
            raise SystemExit(7)  # @exit
        except SystemExit:
            pass

    with debug.Session() as session1:
        session1.captured_output = set()
        session1.expected_exit_code = None  # not expected to exit on disconnect
        session1.config["breakOnSystemExit"] = []

        with run(session1, target(code_to_debug)):
            expected_adapter_sockets = session1.expected_adapter_sockets.copy()
            exit_code_unavailable = session1.exit_code_unavailable

        session1.wait_for_stop(expected_frames=[some.dap.frame(code_to_debug, "first")])
        session1.disconnect()

    with debug.Session() as session2:
        session2.exit_code_unavailable = exit_code_unavailable
        session2.config.update(session1.config)
        del session2.config["breakOnSystemExit"]
        if selection != ():
            session2.config["breakOnSystemExit"] = selection
        session2.expected_adapter_sockets = expected_adapter_sockets
        if "connect" in session2.config:
            session2.connect_to_adapter(
                (session2.config["connect"]["host"], session2.config["connect"]["port"])
            )

        with session2.request_attach():
            session2.request("setExceptionBreakpoints", {"filters": ["raised"]})

        session2.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "second")]
        )
        session2.scratchpad["exit"] = True
        session2.request_continue()
        if should_stop:
            session2.wait_for_stop(
                "exception", expected_frames=[some.dap.frame(code_to_debug, "exit")]
            )
            session2.request_continue()

    session1.wait_for_exit()


@pytest.mark.parametrize("pid_type", ["int", "str"])
@pytest.mark.skipif(
    not _attach_pid_available(),
    reason="attach-to-pid requires Linux/macOS (gdb/lldb), Python 3.14+ (remote_exec), or Windows with compiled DLLs",
)
def test_attach_pid_client(pyfile, target, pid_type):
    @pyfile
    def code_to_debug():
        import debuggee
        import time

        debuggee.setup()

        def do_something(i):
            time.sleep(0.2)
            proceed = True
            print(i)  # @bp
            return proceed

        for i in range(500):
            if not do_something(i):
                break

    def before_request(command, arguments):
        if command == "attach":
            assert isinstance(arguments["processId"], int)
            if pid_type == "str":
                arguments["processId"] = str(arguments["processId"])

    session1 = debug.Session()

    session1.before_request = before_request
    session1.config["redirectOutput"] = True

    session1.captured_output = set()
    session1.expected_exit_code = None  # not expected to exit on disconnect

    with session1.attach_pid(target(code_to_debug), wait=False):
        session1.set_breakpoints(code_to_debug, all)

    session1.wait_for_stop(expected_frames=[some.dap.frame(code_to_debug, "bp")])

    pid = session1.config["processId"]

    # Note: don't call session1.disconnect because it'd deadlock in channel.close()
    # (because the fd is in a read() in a different thread, we can't call close() on it).
    session1.request("disconnect")
    session1.wait_for_terminated()

    with debug.Session() as session2:
        with session2.attach_pid(pid, wait=False):
            session2.set_breakpoints(code_to_debug, all)

        stop = session2.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )

        # Remove breakpoint and continue.
        session2.set_breakpoints(code_to_debug, [])
        session2.request(
            "setExpression",
            {"frameId": stop.frame_id, "expression": "proceed", "value": "False"},
        )
        session2.scratchpad["exit"] = True
        session2.request_continue()


def test_cancel_wait(pyfile):
    @pyfile
    def code_to_debug():
        import debugpy
        import sys
        import threading
        import time

        from debuggee import backchannel

        def cancel():
            time.sleep(1)
            debugpy.wait_for_client.cancel()

        _, host, port = sys.argv
        port = int(port)
        debugpy.listen(address=(host, port))
        threading.Thread(target=cancel).start()
        debugpy.wait_for_client()
        backchannel.send("exit")

    with debug.Session() as session:
        host, port = runners.attach_connect.host, runners.attach_connect.port
        session.config.update({"connect": {"host": host, "port": port}})
        session.expected_exit_code = None

        backchannel = session.open_backchannel()
        session.spawn_debuggee(
            [
                code_to_debug,
                host,
                port,
            ]
        )

        assert backchannel.receive() == "exit"
