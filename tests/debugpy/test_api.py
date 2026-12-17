# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import io
import os
import re
import socket
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call

import pytest

from debugpy import common
from debugpy.common import json, log, messaging, sockets
from debugpy.common._real_threading import RealCondition
from debugpy.server import api, filtering, frameworks
from debugpy.server.adapters import Adapter
from debugpy.server.tracing import Source, tracer
from debugpy.server.tracing.exception_handler import SystemExitSelection
from tests import debug
from tests.debug import comms, runners, targets
from tests.patterns import some
from tests.tests._frames import fake_frame


@pytest.fixture(autouse=True)
def isolate_startup_reservation(monkeypatch):
    # Several tests replace _settrace with a successful fake.
    monkeypatch.setattr(api, "_startup_owner", None)
    monkeypatch.setattr(api, "_startup_starting", False)
    monkeypatch.setattr(api, "_startup_adapter", None)
    monkeypatch.setattr(api, "_startup_endpoint", None)


@pytest.mark.parametrize("started", [False, True])
def test_configuration_arms_callers_after_settrace_install(monkeypatch, started):
    calls = []
    monkeypatch.setattr(
        api, "_ensure_settrace_on_this_thread", lambda: calls.append("install")
    )
    monkeypatch.setattr(tracer, "_started", started)
    monkeypatch.setattr(
        tracer,
        "_engine",
        SimpleNamespace(
            enable_breakpointed_code_tracing=lambda frame: calls.append(frame.f_code)
        ),
    )

    api._ensure_tracing_on_this_thread()

    expected = ["install"]
    if started:
        expected.append(test_configuration_arms_callers_after_settrace_install.__code__)
    assert calls == expected


@pytest.mark.parametrize("wait", [False, True])
def test_connect_arms_callers_after_configuration_wait(monkeypatch, wait):
    calls = []
    adapter = SimpleNamespace(
        wait_for_subprocess_startup=lambda: calls.append("wait") or True,
    )

    def settrace(**kwargs):
        assert kwargs["subprocess_bootstrap"] is wait
        calls.append("connect")
        return adapter

    settrace.called = False
    monkeypatch.setattr(api, "_settrace", settrace)
    monkeypatch.setattr(
        api, "_ensure_tracing_on_this_thread", lambda: calls.append("arm")
    )

    assert api.connect(("127.0.0.1", 5678), _subprocess_bootstrap=wait) == (
        "127.0.0.1", 5678
    )
    assert calls == (["connect", "wait", "arm"] if wait else ["connect"])


@pytest.mark.parametrize(
    "host, allocation",
    [
        ("127.0.0.1", "collision"),
        ("0.0.0.0", "collision"),
        pytest.param(
            "::1",
            "collision",
            marks=pytest.mark.skipif(
                not sockets.can_bind_ipv6_localhost(),
                reason="IPv6 loopback not available",
            ),
        ),
        ("127.0.0.1", "fixed"),
        ("127.0.0.1", "dynamic"),
    ],
)
def test_listen_handshake_allocation(pyfile, host, allocation):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        import debugpy
        from debuggee import backchannel
        from debugpy.common import sockets

        debuggee.setup()
        _, host, allocation = sys.argv
        localhost = sockets.get_default_localhost()
        create_server = sockets.create_server
        initial = create_server(localhost, 0, timeout=10)
        initial_port = sockets.get_address(initial)[1]
        if allocation == "collision":
            port = initial_port
        elif allocation == "fixed":
            with create_server(host) as reservation:
                port = sockets.get_address(reservation)[1]
        else:
            port = 0

        listeners = []
        handshake_ports = []

        def allocate(host, port=0, **kwargs):
            assert host == localhost and port == 0
            if not listeners:
                listener = initial
            else:
                # The rejected endpoint must stay reserved during replacement.
                assert initial.fileno() != -1
                listener = create_server(host, port, **kwargs)
            listeners.append(listener)
            handshake_ports.append(sockets.get_address(listener)[1])
            return listener

        sockets.create_server = allocate
        try:
            endpoint = debugpy.listen((host, port))
            assert all(listener.fileno() == -1 for listener in listeners)
        finally:
            sockets.create_server = create_server
            initial.close()

        assert debugpy.get_debugger_endpoint() == endpoint
        backchannel.send(
            {"requested": port, "endpoint": endpoint, "handshake": handshake_ports}
        )
        debugpy.wait_for_client()
        assert debugpy.is_client_connected()

    with debug.Session() as session:
        session.exit_code_unavailable = "API attach does not own the entry point."
        if host == "0.0.0.0":
            session.spawn_debuggee.env[sockets.ALLOW_REMOTE_ENV] = "1"
        backchannel = session.open_backchannel(timeout=20)
        session.spawn_debuggee([code_to_debug, host, allocation])
        result = backchannel.receive()
        client_host, client_port = result["endpoint"]
        assert client_host == host
        assert client_port != 0
        if allocation == "dynamic":
            assert result["requested"] == 0
        else:
            assert client_port == result["requested"]
        if allocation == "collision":
            assert result["handshake"][0] == client_port
            assert len(result["handshake"]) == 2
            assert result["handshake"][1] != client_port
        else:
            assert len(result["handshake"]) == 1

        connect_host = "127.0.0.1" if host == "0.0.0.0" else host
        session.config["connect"] = {"host": connect_host, "port": client_port}
        session.expect_server_socket()
        session.connect_to_adapter((connect_host, client_port))
        with session.request_attach():
            pass

    assert not session.adapter_endpoints.check()


def test_listen_teardown_waits_for_delayed_endpoint_publication(
    pyfile, tmpdir, monkeypatch
):
    @pyfile
    def adapter_wrapper():
        import builtins
        import os
        import sys
        import time

        from debugpy.adapter import __main__

        original_open = builtins.open
        endpoints = os.environ["DEBUGPY_ADAPTER_ENDPOINTS"]

        def delayed_publication(path, mode="r", *args, **kwargs):
            if path == endpoints and mode == "w":
                with original_open(os.environ["PUBLICATION_READY"], "w"):
                    pass
                deadline = time.monotonic() + 20
                while not os.path.exists(os.environ["PUBLICATION_RELEASE"]):
                    assert time.monotonic() < deadline, "publication was never released"
                    time.sleep(0.01)
            return original_open(path, mode, *args, **kwargs)

        builtins.open = delayed_publication
        __main__.main(__main__._parse_argv(sys.argv))

    @pyfile
    def code_to_debug():
        import subprocess
        import sys

        import debuggee
        import debugpy
        from debuggee import backchannel
        from debugpy.server import api

        debuggee.setup()
        popen = subprocess.Popen
        wrapper = sys.argv[1]

        def spawn_adapter(args, *pargs, **kwargs):
            if len(args) > 1 and args[1] == api._adapter_dir():
                args = [args[0], wrapper, *args[2:]]
            return popen(args, *pargs, **kwargs)

        subprocess.Popen = spawn_adapter
        backchannel.send(debugpy.listen(("127.0.0.1", 0)))
        debugpy.wait_for_client()

    ready = tmpdir / "publication_ready"
    release = tmpdir / "publication_release"
    waited = False
    adapter = None
    try:
        with debug.Session() as session:
            session.exit_code_unavailable = "API attach does not own the entry point."
            session.spawn_debuggee.env.update(
                PUBLICATION_READY=ready.strpath,
                PUBLICATION_RELEASE=release.strpath,
            )
            backchannel = session.open_backchannel()
            session.spawn_debuggee([code_to_debug, adapter_wrapper])
            address = tuple(backchannel.receive())
            deadline = time.monotonic() + 20
            while not ready.check():
                assert session.debuggee.poll() is None
                assert time.monotonic() < deadline, "adapter never reached publication"
                time.sleep(0.01)

            tracker = session._adapter_tracker
            (adapter,) = tracker.processes
            wait = tracker.wait

            def release_and_wait(timeout):
                nonlocal waited
                assert not session.adapter_endpoints.check()
                waited = True
                release.ensure()
                return wait(timeout=timeout)

            monkeypatch.setattr(tracker, "wait", release_and_wait)
            session.config["connect"] = {"host": address[0], "port": address[1]}
            session.expect_server_socket()
            session.connect_to_adapter(address)
            with session.request_attach():
                pass

        assert waited
        assert not tracker._is_running(adapter)
        # POSIX adapters are daemonized non-children with no available exit status.
        if sys.platform == "win32":
            assert adapter.wait(timeout=0) in (None, 0)
        assert not session.adapter_endpoints.check()
    finally:
        release.ensure()
        if adapter is not None and tracker._is_running(adapter):
            adapter.kill()
            adapter.wait(timeout=5)


@pytest.mark.parametrize(
    "failure, message",
    [
        ("collision", "client port 5678"),
        ("allocation", "replacement bind failed"),
        ("address", "replacement address failed"),
        ("spawn", "error spawning debug adapter"),
    ],
)
def test_listen_handshake_failure_closes_candidates(monkeypatch, failure, message):
    first = Mock(spec=socket.socket)
    first.getsockname.return_value = ("127.0.0.1", 5678)
    second = Mock(spec=socket.socket)
    second.getsockname.return_value = (
        "127.0.0.1",
        5678 if failure == "collision" else 5679,
    )
    candidates = [first, second]
    if failure == "allocation":
        candidates[1] = OSError("replacement bind failed")
    elif failure == "address":
        second.getsockname.side_effect = OSError("replacement address failed")
    create_server = Mock(side_effect=candidates)
    popen = Mock(side_effect=OSError("spawn failed"))
    monkeypatch.setattr(sockets, "get_default_localhost", lambda: "127.0.0.1")
    monkeypatch.setattr(sockets, "create_server", create_server)
    monkeypatch.setattr(subprocess, "Popen", popen)
    settrace = _install_fake_settrace(monkeypatch)

    with pytest.raises(RuntimeError, match=message):
        api.listen(("127.0.0.1", 5678))

    assert create_server.call_count == 2
    first.close.assert_called_once_with()
    if failure == "allocation":
        second.close.assert_not_called()
    else:
        second.close.assert_called_once_with()
    assert popen.call_count == (1 if failure == "spawn" else 0)
    if failure == "spawn":
        kwargs = popen.call_args.kwargs
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["stdout"] == subprocess.DEVNULL
        assert kwargs["stderr"] == subprocess.DEVNULL
        assert kwargs["close_fds"] is True
    assert not settrace.called


@pytest.mark.timeout(30)
def test_listen_closes_expired_listener_before_logging(monkeypatch):
    listener = Mock(spec=socket.socket)
    listener.getsockname.return_value = ("127.0.0.1", 5679)
    listener.accept.side_effect = socket.timeout()
    create_server = Mock(return_value=listener)
    monkeypatch.setattr(common, "PROCESS_SPAWN_TIMEOUT", 1.5)
    monkeypatch.setattr(sockets, "get_default_localhost", lambda: "127.0.0.1")
    monkeypatch.setattr(sockets, "create_server", create_server)
    monkeypatch.setattr(api, "_adapter_process", None)
    monkeypatch.setattr(subprocess, "Popen", Mock())
    settrace = _install_fake_settrace(monkeypatch)

    def log_timeout(*args, **kwargs):
        assert listener.close.called, "expired listener was still open during logging"

    swallow_exception = Mock(side_effect=log_timeout)
    monkeypatch.setattr(log, "swallow_exception", swallow_exception)
    with pytest.raises(RuntimeError, match="timed out waiting for adapter to connect"):
        api.listen(("127.0.0.1", 0))

    create_server.assert_called_once_with("127.0.0.1", 0, timeout=1.5)
    swallow_exception.assert_called_once()
    assert not settrace.called


@pytest.mark.timeout(30)
def test_listen_releases_parent_stdio_pipes_while_adapter_lives():
    """Child processes calling debugpy.listen() must release captured stdout/stderr
    pipes on exit even while the detached adapter remains alive."""
    child_code = """
import json
import socket
import sys
import debugpy

host, port = debugpy.listen(("127.0.0.1", 0))
with socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=15) as sock:
    sock.sendall(json.dumps([host, port]).encode("utf-8") + b"\\n")
    assert sock.recv(1) == b"!"
sys.stdout.write("child-stdout\\n")
sys.stdout.flush()
sys.stderr.write("child-stderr\\n")
sys.stderr.flush()
"""
    env = os.environ.copy()
    for name in ("DEBUGPY_ADAPTER_ENDPOINTS", "DEBUGPY_LOG_DIR", "DEBUGPY_LOG_STDERR"):
        env.pop(name, None)

    tracker = comms.AdapterTracker(SimpleNamespace(adapter_id="test-adapter"))
    env["DEBUGPY_TEST_ADAPTER_OWNER"] = tracker.endpoint
    client_sock = None
    client_stream = None
    child = None
    try:
        with sockets.create_server("127.0.0.1", 0, timeout=15) as sync_listener:
            _, sync_port = sockets.get_address(sync_listener)
            child = subprocess.Popen(
                [
                    sys.executable,
                    "-Xfrozen_modules=off",
                    "-c",
                    child_code,
                    str(sync_port),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )

            sync_sock, _ = sync_listener.accept()
            with sync_sock:
                sync_sock.settimeout(15)
                with sync_sock.makefile("r", encoding="utf-8") as sync_file:
                    line = sync_file.readline()
                host, port = json.loads(line)

                # Hold an active DAP client session so the adapter stays alive
                # after the child debuggee exits.
                client_sock = socket.create_connection((host, port), timeout=10)
                client_sock.settimeout(10)
                client_stream = messaging.JsonIOStream.from_socket(client_sock)
                client_stream.write_json(
                    {
                        "seq": 1,
                        "type": "request",
                        "command": "initialize",
                        "arguments": {"adapterID": "debugpy", "clientID": "test"},
                    }
                )
                while True:
                    response = client_stream.read_json()
                    if (
                        response.get("type") == "response"
                        and response.get("request_seq") == 1
                    ):
                        assert response["success"], response
                        break

                sync_sock.sendall(b"!")

            stdout, stderr = child.communicate(timeout=10)
            assert child.returncode == 0
            assert stdout == "child-stdout\n"
            assert stderr == "child-stderr\n"

            tracker.check()
            (adapter,) = tracker.processes
            assert tracker._is_running(adapter)
    finally:
        if client_stream is not None:
            try:
                client_stream.close()
            except Exception:
                pass
        elif client_sock is not None:
            sockets.close_socket(client_sock)
        if child is not None and child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        tracker.close(kill=True)


def test_listen_handshake_collision_preserves_remote_policy(monkeypatch):
    first = Mock(spec=socket.socket)
    first.getsockname.return_value = ("127.0.0.1", 5678)
    second = Mock(spec=socket.socket)
    second.getsockname.return_value = ("127.0.0.1", 5679)
    create_server = Mock(side_effect=[first, second])
    popen = Mock()
    monkeypatch.delenv(sockets.ALLOW_REMOTE_ENV, raising=False)
    monkeypatch.setattr(sockets, "get_default_localhost", lambda: "127.0.0.1")
    monkeypatch.setattr(sockets, "create_server", create_server)
    monkeypatch.setattr(subprocess, "Popen", popen)
    _install_fake_settrace(monkeypatch)

    with pytest.raises(RuntimeError, match="Refusing to bind.*non-loopback"):
        api.listen(("0.0.0.0", 5678))

    assert create_server.call_count == 2
    first.close.assert_called_once_with()
    second.close.assert_called_once_with()
    popen.assert_not_called()


def test_listen_occupied_client_port_reports_bind_error(pyfile):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy
        from debuggee import backchannel
        from debugpy.common import sockets

        debuggee.setup()
        host = sockets.get_default_localhost()
        with sockets.create_server(host) as owner:
            address = sockets.get_address(owner)
            try:
                with sockets.create_server(*address):
                    raise AssertionError("Competing listener unexpectedly succeeded")
            except OSError as exc:
                bind_error = str(exc)

            try:
                debugpy.listen(address)
            except RuntimeError as exc:
                backchannel.send(
                    {"error": str(exc), "bind_error": bind_error, "port": address[1]}
                )
            else:
                raise AssertionError("listen() unexpectedly changed the client port")
            assert owner.fileno() != -1

    with debug.Session() as session:
        # Failed startup has no DAP session to send a terminated event.
        session.expected_exit_code = None
        backchannel = session.open_backchannel(timeout=20)
        session.spawn_debuggee([code_to_debug])
        result = backchannel.receive()
        assert result["error"] == (
            "Can't listen for client connections: " + result["bind_error"]
        )
        assert session.debuggee.wait(timeout=10) == 0


@pytest.mark.parametrize("port_kind", ["ephemeral", "fixed"])
def test_listen_in_process_debug_adapter(pyfile, port_kind):
    @pyfile
    def code_to_debug():
        import os
        import sys

        import debugpy
        from debuggee import backchannel
        from debugpy.common import sockets

        def reject_spawn(event, args):
            if event == "subprocess.Popen" and "--for-server" in args[1]:
                raise AssertionError("in-process listen must not spawn a broker")

        def check_listener_owns_startup():
            for start in (
                lambda: debugpy.listen(0, in_process_debug_adapter=True),
                lambda: debugpy.connect(address),
                lambda: debugpy.configure(subProcess=False),
            ):
                try:
                    start()
                except RuntimeError as exc:
                    assert "debug adapter" in str(exc), exc
                else:
                    raise AssertionError("startup was not reserved by the listener")

        sys.addaudithook(reject_spawn)
        requested = 0
        if sys.argv[1] == "fixed":
            with sockets.create_server(sockets.get_default_localhost()) as occupied:
                requested = sockets.get_address(occupied)
                try:
                    debugpy.listen(requested, in_process_debug_adapter=True)
                except OSError:
                    assert debugpy.get_debugger_endpoint() is None
                else:
                    raise AssertionError("in-process listen accepted an occupied port")

        address = debugpy.listen(requested, in_process_debug_adapter=True)
        assert address[0] == sockets.get_default_localhost() and address[1] > 0
        assert requested == 0 or address == requested
        assert debugpy.get_debugger_endpoint() == address
        assert "DEBUGPY_SUBPROCESS_NOTIFY" not in os.environ
        check_listener_owns_startup()
        backchannel.send(address)

        for iteration in range(3):
            debugpy.wait_for_client()
            assert debugpy.is_client_connected()
            value = iteration  # @bp
            assert not debugpy.is_client_connected()
            assert debugpy.get_debugger_endpoint() == address
            assert "debugpy.adapter" not in sys.modules
            check_listener_owns_startup()
            backchannel.send(value)
            assert backchannel.receive() == "next"

    with debug.Session() as session:
        session.expected_exit_code = None
        backchannel = session.open_backchannel(timeout=20)
        session.spawn_debuggee([code_to_debug, port_kind])
        host, port = backchannel.receive()
        assert isinstance(host, str) and isinstance(port, int)
        address = (host, port)
        line = code_to_debug.lines["bp"]

        # A probe that closes without initializing must not consume the listener.
        with socket.create_connection(address, timeout=10):
            pass
        for iteration in range(3):
            with socket.create_connection(address, timeout=10) as sock:
                stream = messaging.JsonIOStream.from_socket(sock, "in-process client")
                sock.settimeout(10)
                try:
                    _exercise_in_process_attach(
                        stream, str(code_to_debug), line, disconnect=iteration != 1
                    )
                    if iteration != 1:
                        with pytest.raises(messaging.NoMoreMessages) as eof:
                            stream.read_json()
                        assert eof.value.cause is None
                finally:
                    stream.close()
            assert backchannel.receive() == iteration
            backchannel.send("next")
        assert session.debuggee is not None
        assert session.debuggee.wait(timeout=10) == 0


def _exercise_in_process_attach(
    stream, path, line, *, disconnect, attach_arguments=None
):
    seq = 0
    events = {}

    def read():
        message = stream.read_json()
        assert isinstance(message, dict), message
        if message["type"] == "event":
            events[message["event"]] = message.get("body", {})
        return message

    def request(command, arguments=None):
        nonlocal seq
        seq += 1
        stream.write_json(
            {
                "type": "request",
                "seq": seq,
                "command": command,
                "arguments": arguments or {},
            }
        )
        while True:
            response = read()
            if response["type"] == "response":
                assert response["request_seq"] == seq and response["success"], response
                return response.get("body", {})

    request("initialize", {"adapterID": "debugpy", "clientID": "test"})
    request("attach", attach_arguments)
    assert "initialized" in events
    response = request(
        "setBreakpoints", {"source": {"path": path}, "breakpoints": [{"line": line}]}
    )
    assert response["breakpoints"][0]["verified"], response
    request("configurationDone")
    while "stopped" not in events:
        read()
    assert events["stopped"]["reason"] == "breakpoint", events
    thread = {"threadId": events["stopped"]["threadId"]}
    assert request("stackTrace", thread)["stackFrames"][0]["line"] == line
    if disconnect:
        request("disconnect", {"terminateDebuggee": False})


@pytest.mark.skipif(
    sys.platform not in ("linux", "darwin", "win32"), reason="no local transport"
)
def test_listen_local_without_tcp(pyfile):
    @pyfile
    def code_to_debug():
        import socket
        import sys
        from pathlib import Path

        import debugpy

        def no_tcp(event, args):
            if event == "subprocess.Popen":
                raise AssertionError("local attach started an external adapter")
            if event == "socket.__new__" and args[1] in (
                socket.AF_INET,
                socket.AF_INET6,
            ):
                raise AssertionError("an IP socket was created for local attach")

        sys.addaudithook(no_tcp)
        endpoint = sys.argv[1]
        assert debugpy.listen(endpoint, in_process_debug_adapter=True) == endpoint
        assert debugpy.get_debugger_endpoint() is None
        Path(sys.argv[2]).touch()
        for iteration in range(2):
            debugpy.wait_for_client()
            _value = iteration  # @bp
            assert sys.stdin.readline() == "next\n"

    driver = r"""
import socket
import sys

from debugpy.common.messaging import JsonIOStream
from tests.debugpy.test_api import _exercise_in_process_attach

def no_tcp(event, args):
    if event == "socket.__new__" and args[1] in (socket.AF_INET, socket.AF_INET6):
        raise AssertionError("an IP socket was created for local attach")

sys.addaudithook(no_tcp)
endpoint, source, line = sys.argv[1:]
arguments = {"connect": {"path": endpoint}}
if sys.platform == "win32":
    with open(endpoint, "r+b", buffering=0) as pipe:
        stream = JsonIOStream(pipe, pipe, "local test client")
        try:
            _exercise_in_process_attach(
                stream, source, int(line), disconnect=True, attach_arguments=arguments
            )
        finally:
            stream.close()
else:
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        sock.connect(endpoint)
        stream = JsonIOStream.from_socket(sock, "local test client")
        sock.settimeout(10)
        try:
            _exercise_in_process_attach(
                stream, source, int(line), disconnect=True, attach_arguments=arguments
            )
        finally:
            stream.close()
"""
    with tempfile.TemporaryDirectory(prefix="dpy-") as directory:
        path = Path(directory).resolve()
        ready = path / "ready"
        endpoint = (
            rf"\\.\pipe\debugpy-test-{uuid.uuid4().hex}"
            if sys.platform == "win32"
            else str(path / "debug.sock")
        )
        env = os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)}
        with subprocess.Popen(
            [
                sys.executable,
                "-Xfrozen_modules=off",
                str(code_to_debug),
                endpoint,
                str(ready),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        ) as debuggee:
            try:
                deadline = time.monotonic() + 15
                while not ready.exists() and debuggee.poll() is None:
                    assert time.monotonic() < deadline, "local listener did not start"
                    time.sleep(0.01)
                assert ready.exists(), debuggee.communicate(timeout=1)
                for _ in range(2):
                    subprocess.run(
                        [
                            sys.executable,
                            "-Xfrozen_modules=off",
                            "-c",
                            driver,
                            endpoint,
                            str(code_to_debug),
                            str(code_to_debug.lines["bp"]),
                        ],
                        timeout=15,
                        check=True,
                        env=env,
                    )
                    assert debuggee.stdin is not None
                    debuggee.stdin.write("next\n")
                    debuggee.stdin.flush()
                stdout, stderr = debuggee.communicate(timeout=10)
                assert debuggee.returncode == 0, (stdout, stderr)
            finally:
                if debuggee.poll() is None:
                    debuggee.kill()
                    debuggee.communicate()
        if sys.platform == "win32":
            with pytest.raises(FileNotFoundError):
                with open(endpoint, "r+b", buffering=0):
                    pass
        else:
            assert not (path / "debug.sock").exists()


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="POSIX paths only")
def test_local_socket_refuses_preexisting_paths_and_preserves_a_replacement():
    from debugpy.server import _local_listener

    with tempfile.TemporaryDirectory(prefix="dpy-") as directory:
        parent = Path(directory).resolve()
        path = parent / "debug.sock"
        with pytest.raises(ValueError, match="requires in_process_debug_adapter"):
            api.listen(str(path))
        with socket.socket(socket.AF_UNIX) as original:
            original.bind(str(path))
            identity = path.stat().st_ino
            with pytest.raises(OSError):
                _local_listener.create(str(path))
            assert path.stat().st_ino == identity
        path.unlink()

        preexisting = parent / "file"
        preexisting.write_text("unchanged")
        path.symlink_to(preexisting)
        with pytest.raises(OSError):
            _local_listener.create(str(path))
        assert path.is_symlink() and preexisting.read_text() == "unchanged"
        path.unlink()

        nonprivate = parent / "shared"
        nonprivate.mkdir()
        nonprivate.chmod(0o755)
        with pytest.raises(PermissionError):
            _local_listener.create(str(nonprivate / "debug.sock"))
        listener = _local_listener.create(str(path))
        try:
            assert path.stat().st_mode & 0o777 == 0o600
            path.unlink()
            path.write_text("replacement")
        finally:
            listener.close()
        assert path.read_text() == "replacement"


@pytest.mark.skipif(sys.platform not in ("linux", "darwin"), reason="POSIX paths only")
def test_local_socket_fork_cleanup_keeps_parent_path():
    from debugpy.server import _local_listener

    with tempfile.TemporaryDirectory(prefix="dpy-") as directory:
        path = Path(directory).resolve() / "debug.sock"
        listener = _local_listener.create(str(path))
        try:
            pid = os.fork()
            if pid == 0:
                try:
                    listener.close()
                except BaseException:
                    os._exit(1)
                os._exit(0)
            assert os.waitpid(pid, 0) == (pid, 0)
            assert path.exists()
        finally:
            listener.close()
        assert not path.exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS extended ACLs only")
def test_local_socket_refuses_macos_allow_acl():
    from debugpy.server import _local_listener

    with tempfile.TemporaryDirectory(prefix="dpy-") as directory:
        parent = Path(directory).resolve()
        endpoint = parent / "debug.sock"
        subprocess.run(
            ["/bin/chmod", "+a", "everyone allow search", str(parent)], check=True
        )
        try:
            assert parent.stat().st_mode & 0o077 == 0
            with pytest.raises(PermissionError, match="allow ACL"):
                _local_listener.create(str(endpoint))
            assert not endpoint.exists()
        finally:
            subprocess.run(["/bin/chmod", "-N", str(parent)], check=True)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows named pipes only")
def test_local_pipe_preserves_reply_for_client_that_reads_after_close():
    from debugpy.server import _local_listener

    endpoint = rf"\\.\pipe\debugpy-test-{uuid.uuid4().hex}"
    listener = _local_listener.create(endpoint)
    try:
        with pytest.raises(OSError):
            _local_listener.create(endpoint)
        with open(endpoint, "r+b", buffering=0) as pipe:
            server = listener.accept()
            message = {"seq": 1, "type": "response", "request_seq": 1, "success": True}
            server.write_json(message)
            server.close_write()
            server.close()
            client = messaging.JsonIOStream(pipe, pipe, "local test client")
            assert client.read_json() == message
    finally:
        listener.close()


@pytest.mark.parametrize("host", ["0.0.0.0", ""])
def test_listen_in_process_requires_remote_opt_in(monkeypatch, host):
    monkeypatch.delenv(sockets.ALLOW_REMOTE_ENV, raising=False)
    bind = Mock()
    monkeypatch.setattr(sockets, "create_server", bind)

    with pytest.raises(RuntimeError, match="Refusing to bind.*non-loopback"):
        api.listen((host, 0), in_process_debug_adapter=True)

    bind.assert_not_called()


def test_connect_returns_address(monkeypatch):
    # debugpy.connect() is documented to return the (host, port) of the adapter
    # it connected to (public_api.connect is annotated -> Endpoint), but it used
    # to return None, so callers unpacking the result got
    # "TypeError: cannot unpack non-iterable NoneType object"
    # (microsoft/debugpy#1529). connect() always uses the address passed in, so
    # the return value must echo it back.
    captured = {}

    def fake_settrace(host, port, **kwargs):
        captured["host"] = host
        captured["port"] = port

    # _settrace carries a `.called` guard that the @_starts_debugging wrapper
    # checks before allowing connect() to proceed; preserve it on the fake.
    fake_settrace.called = False
    monkeypatch.setattr(api, "_settrace", fake_settrace)

    result = api.connect(("127.0.0.1", 5678), access_token="secret")

    assert result == ("127.0.0.1", 5678)
    # Sanity check that the server was actually wired up to that address.
    assert (captured["host"], captured["port"]) == ("127.0.0.1", 5678)


def test_get_debugger_endpoint_connect_lifecycle(pyfile):
    @pyfile
    def code_to_debug():
        import sys
        import time

        import debugpy

        assert "debugpy.server" not in sys.modules
        assert debugpy.get_debugger_endpoint() is None

        from debuggee import backchannel

        debugpy.configure(subProcess=False)
        endpoint = ("127.0.0.1", int(sys.argv[1]))
        assert debugpy.connect(endpoint, access_token="test-token") == endpoint
        assert debugpy.get_debugger_endpoint() == endpoint
        assert not debugpy.is_client_connected()
        backchannel.send("connected")
        assert backchannel.receive() == "closed"

        deadline = time.monotonic() + 10
        while debugpy.get_debugger_endpoint() is not None:
            assert time.monotonic() < deadline, "endpoint survived adapter EOF"
            time.sleep(0.01)
        backchannel.send("inactive")

    with sockets.create_server("127.0.0.1", 0, timeout=15) as listener:
        with debug.Session() as session:
            session.expected_exit_code = None
            backchannel = session.open_backchannel(timeout=20)
            session.spawn_debuggee([code_to_debug, str(listener.getsockname()[1])])
            with listener.accept()[0]:
                assert backchannel.receive() == "connected"
            backchannel.send("closed")
            assert backchannel.receive() == "inactive"
            assert session.debuggee is not None
            assert session.debuggee.wait(timeout=10) == 0


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan"), True])
def test_connect_rejects_invalid_timeout(monkeypatch, timeout):
    import debugpy

    create_socket = Mock()
    monkeypatch.setattr(sockets, "create_client_for_host", create_socket)
    with pytest.raises(ValueError, match="timeout must be a positive finite number"):
        debugpy.connect(("127.0.0.1", 5678), timeout=timeout)
    create_socket.assert_not_called()


def test_connect_tcp_timeout_allows_retry(pyfile):
    @pyfile
    def code_to_debug():
        import socket
        import time
        from contextlib import ExitStack
        from unittest.mock import patch

        import debugpy
        from debugpy.common import messaging, sockets
        from debugpy.server.adapters import Adapter

        debugpy.configure(subProcess=False)
        timeout = 0.25
        attempts = []
        create_socket = sockets.create_client_for_host

        def track_socket(host):
            sock = create_socket(host)
            attempts.append(sock)
            return sock

        with ExitStack() as stack:
            pending = stack.enter_context(
                sockets.create_server("127.0.0.1", 0, backlog=1)
            ).getsockname()
            retry_listener = stack.enter_context(
                sockets.create_server("127.0.0.1", 0, timeout=5)
            )
            # Kernels differ in how many connections they queue. Keep each
            # filler open and confirm saturation without accepting any of them.
            for _ in range(32):
                filler = stack.enter_context(socket.socket())
                filler.settimeout(timeout)
                try:
                    filler.connect(pending)
                except TimeoutError:
                    filler.close()
                    break
            else:
                raise AssertionError("Could not saturate the owned listener")

            stack.enter_context(
                patch.object(sockets, "create_client_for_host", track_socket)
            )
            start = time.monotonic()
            try:
                debugpy.connect(pending, access_token="expired", timeout=timeout)
            except TimeoutError:
                elapsed = time.monotonic() - start
            else:
                raise AssertionError(
                    "Connect to the saturated listener did not time out"
                )

            assert timeout * 0.8 <= elapsed < timeout + 1, elapsed
            assert len(attempts) == 1 and attempts[0].fileno() == -1
            assert Adapter.instance is None
            assert Adapter.adapter_access_token is None
            assert debugpy.get_debugger_endpoint() is None
            assert not debugpy.is_client_connected()

            retry = retry_listener.getsockname()
            assert debugpy.connect(retry, access_token="retry", timeout=timeout) == retry
            peer, _ = retry_listener.accept()
            stack.enter_context(peer)
            assert len(attempts) == 2 and attempts[1].gettimeout() is None
            assert debugpy.get_debugger_endpoint() == retry
            stream = messaging.JsonIOStream.from_socket(peer)
            stack.callback(stream.close)
            peer.settimeout(5)
            stream.write_json(
                {"seq": 1, "type": "request", "command": "debugpyAuthorize"}
            )
            response = stream.read_json()
            assert response["request_seq"] == 1 and response["success"], response
            assert response["body"]["clientAccessToken"] == "retry"

    with debug.Session() as session:
        session.expected_exit_code = None
        session.spawn_debuggee([code_to_debug])
        assert session.debuggee is not None
        assert session.debuggee.wait(timeout=15) == 0


def test_get_debugger_endpoint_clears_after_listener_shutdown(pyfile):
    @pyfile
    def code_to_debug():
        import time

        import debugpy
        from debuggee import backchannel

        debugpy.configure(subProcess=False)
        endpoint = debugpy.listen(("127.0.0.1", 0))
        assert endpoint[0] == "127.0.0.1" and endpoint[1] > 0
        assert debugpy.get_debugger_endpoint() == endpoint
        backchannel.send(endpoint)
        assert backchannel.receive() == "detached"
        assert debugpy.get_debugger_endpoint() == endpoint
        backchannel.send("listening")
        assert backchannel.receive() == "stopped"

        deadline = time.monotonic() + 10
        while debugpy.get_debugger_endpoint() is not None:
            assert time.monotonic() < deadline, "endpoint survived listener shutdown"
            time.sleep(0.01)

    with debug.Session() as session:
        # Check the debuggee's exit directly after detaching and stopping the broker.
        session.expected_exit_code = None
        backchannel = session.open_backchannel(timeout=20)
        session.spawn_debuggee([code_to_debug])
        host, port = backchannel.receive()

        # listen() can return while the broker is still authorizing the server.
        # Complete an attach and detach before killing the now-idle broker.
        session.config["connect"] = {"host": host, "port": port}
        session.expect_server_socket()
        session.connect_to_adapter((host, port))
        with session.request_attach():
            pass
        session.disconnect()
        backchannel.send("detached")
        assert backchannel.receive() == "listening"

        tracker = session._adapter_tracker
        tracker.check()
        (adapter,) = tracker.processes
        adapter.kill()
        tracker.wait(timeout=10)

        backchannel.send("stopped")
        assert session.debuggee is not None
        assert session.debuggee.wait(timeout=15) == 0


def _install_fake_settrace(monkeypatch):
    """Replace api._settrace with a fake that flips its `.called` guard.

    The real `_settrace` sets `_settrace.called = True` once a debug adapter has
    been started; the `@_starts_debugging` wrapper reads that flag to reject a
    second attempt. The fake reproduces only that flag-flipping behavior so the
    guard can be exercised without standing up a real adapter/socket.
    """

    def fake_settrace(host, port, **kwargs):
        fake_settrace.called = True

    fake_settrace.called = False
    monkeypatch.setattr(api, "_settrace", fake_settrace)
    return fake_settrace


def test_listen_after_connect_raises(monkeypatch):
    # Calling debugpy.listen() (or connect()) a second time in the same process
    # must fail explicitly rather than silently spawning a second adapter or
    # failing late/ambiguously (microsoft/debugpy#460). The @_starts_debugging
    # wrapper enforces this via the _settrace.called guard.
    _install_fake_settrace(monkeypatch)

    # First call succeeds and arms the "already debugging" guard.
    assert api.connect(("127.0.0.1", 5678)) == ("127.0.0.1", 5678)

    # Second call must raise, not return.
    with pytest.raises(RuntimeError):
        api.listen(("127.0.0.1", 5679), in_process_debug_adapter=True)


def test_second_connect_raises(monkeypatch):
    # A second connect must not replace the existing debug adapter.
    _install_fake_settrace(monkeypatch)

    assert api.connect(("127.0.0.1", 5678)) == ("127.0.0.1", 5678)

    with pytest.raises(RuntimeError):
        api.connect(("127.0.0.1", 5680))


def test_configure_after_debugging_started_raises(monkeypatch):
    # configure() shares the same "already running" guard, so configuration must
    # be rejected once a debug adapter has been started (microsoft/debugpy#460).
    _install_fake_settrace(monkeypatch)

    assert api.connect(("127.0.0.1", 5678)) == ("127.0.0.1", 5678)

    with pytest.raises(RuntimeError):
        api.configure(subProcess=False)


@pytest.fixture
def configured_defaults(monkeypatch):
    monkeypatch.setattr(api, "_config", dict(api._config))
    monkeypatch.setattr(api._settrace, "called", False)
    monkeypatch.setattr(api, "ensure_logging", lambda: None)
    return api._config


def test_configure_startup_options_copies_rules(configured_defaults):
    rules = [{"module": "vendor", "include": False}]
    api.configure(redirectOutput=True, rules=rules, maxExceptionStackFrames=-2)
    rules[0]["include"] = True
    rules.append({"module": "app", "include": False})

    assert configured_defaults["redirectOutput"] is True
    assert configured_defaults["maxExceptionStackFrames"] == -2
    assert configured_defaults["rules"] == [{"module": "vendor", "include": False}]


def test_configure_startup_options_copies_path_mappings(configured_defaults):
    mappings = [{"localRoot": "project", "remoteRoot": "sandbox"}]
    api.configure(pathMappings=mappings)
    mappings[0]["remoteRoot"] = "other"
    mappings.append({"localRoot": "second", "remoteRoot": "another"})

    assert configured_defaults["pathMappings"] == [
        {"localRoot": "project", "remoteRoot": "sandbox"}
    ]
    assert (
        api.parse_config_value(
            "pathMappings",
            '[{"localRoot":"project","remoteRoot":"sandbox"}]',
            coerce_from_str=True,
        )
        == configured_defaults["pathMappings"]
    )


def test_configure_remote_root_and_environment_precedence(
    configured_defaults, monkeypatch
):
    monkeypatch.delenv("DEBUGPY_REMOTE_ROOT", raising=False)
    monkeypatch.delenv("PYDEVD_REMOTE_ROOT", raising=False)
    assert api.session_remote_root() is None
    monkeypatch.setenv("PYDEVD_REMOTE_ROOT", "legacy")
    assert api.session_remote_root() == "legacy"
    monkeypatch.setenv("DEBUGPY_REMOTE_ROOT", "preferred")
    assert api.session_remote_root() == "preferred"
    api.configure(remoteRoot="explicit")
    assert configured_defaults["remoteRoot"] == "explicit"
    assert api.session_remote_root() == "explicit"
    assert api.parse_config_value("remoteRoot", "cli", coerce_from_str=True) == "cli"
    with pytest.raises(ValueError, match="remoteRoot"):
        api.configure(remoteRoot=123)


def test_remote_root_without_known_client_root_keeps_sources_remote(
    session_adapter, configured_defaults, monkeypatch, tmp_path
):
    adapter = session_adapter
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    source = sandbox / "app.py"
    source.write_text("value = 42\n", encoding="utf-8")
    monkeypatch.chdir(cwd)
    api.configure(remoteRoot=str(sandbox))
    adapter.initialize_request(_session_request(adapter, "initialize"))
    adapter.attach_request(_session_request(adapter, "attach"))

    assert adapter._path_mapper is None
    state = adapter._sources.source(Source(str(source)))
    assert state["path"] == str(source)
    assert state["sourceReference"] > 0
    assert adapter._sources.content(state["sourceReference"])[0] == "value = 42\n"


def test_subprocess_path_defaults_are_serialized_and_validated(
    configured_defaults, monkeypatch
):
    monkeypatch.setenv("PYTHONPATH", "user-path")
    monkeypatch.setenv(api._SUBPROCESS_NOTIFY_VAR, "old-host:1234")
    monkeypatch.setenv(api._SUBPROCESS_TOKEN_VAR, "old-token")
    monkeypatch.setenv(api._SUBPROCESS_LISTENER_VAR, "old-listener")
    monkeypatch.setenv(api._SUBPROCESS_PATH_DEFAULTS_VAR, "old-defaults")
    monkeypatch.delenv(api._SUBPROCESS_PATH_DEFAULTS_VAR)
    assert api._subprocess_path_defaults() == {}
    mappings = [{"localRoot": "project", "remoteRoot": "sandbox"}]
    api.configure(pathMappings=mappings, remoteRoot="sandbox")
    api._setup_subprocess_environment("127.0.0.1", 5678)
    assert os.environ[api._SUBPROCESS_NOTIFY_VAR] == "127.0.0.1:5678"
    assert api._SUBPROCESS_TOKEN_VAR not in os.environ
    assert api._SUBPROCESS_LISTENER_VAR not in os.environ
    assert json.loads(os.environ[api._SUBPROCESS_PATH_DEFAULTS_VAR]) == {
        "pathMappings": mappings,
        "remoteRoot": "sandbox",
    }
    assert api._subprocess_path_defaults() == {
        "pathMappings": mappings,
        "remoteRoot": "sandbox",
    }
    monkeypatch.setenv(api._SUBPROCESS_PATH_DEFAULTS_VAR, '{"subProcess": false}')
    with pytest.raises(ValueError, match="Invalid subprocess path defaults"):
        api._subprocess_path_defaults()
    monkeypatch.setenv(api._SUBPROCESS_PATH_DEFAULTS_VAR, '{"pathMappings": "bad"}')
    with pytest.raises(ValueError, match="pathMappings"):
        api._subprocess_path_defaults()


@pytest.mark.parametrize(
    "name, value",
    [
        ("redirectOutput", 1),
        ("redirectOutput", "true"),
        ("maxExceptionStackFrames", True),
        ("maxExceptionStackFrames", 1.5),
        ("maxExceptionStackFrames", "2"),
        ("rules", {}),
        ("rules", ["vendor"]),
        ("rules", [{"module": "vendor"}]),
        ("rules", [{"module": "vendor", "include": 0}]),
        ("rules", [{"include": False}]),
        ("rules", [{"path": "", "include": False}]),
        ("rules", [{"module": 1, "include": False}]),
        ("rules", [{"module": "vendor", "include": False, "extra": []}]),
        ("pathMappings", {}),
        ("pathMappings", ["project"]),
        ("pathMappings", [{"localRoot": "project"}]),
        ("pathMappings", [{"localRoot": "project", "remoteRoot": ""}]),
        ("pathMappings", [{"localRoot": 1, "remoteRoot": "sandbox"}]),
        (
            "pathMappings",
            [{"localRoot": "project", "remoteRoot": "sandbox", "extra": 1}],
        ),
    ],
)
def test_configure_rejects_invalid_startup_options(configured_defaults, name, value):
    previous = configured_defaults[name]
    with pytest.raises(ValueError, match=name):
        api.configure({name: value})
    assert configured_defaults[name] == previous


@pytest.mark.parametrize(
    "options, message",
    [
        ({"qt": True}, "'qt' must be one of"),
        ({"qt": "pyqt5"}, "'qt' must be one of"),
        ({"guiEventLoop": "qt5"}, "'guiEventLoop' must be one of"),
        ({"guiEventLoop": None}, "'guiEventLoop' must be one of"),
    ],
)
def test_configure_rejects_unsupported_gui_options(
    configured_defaults, options, message
):
    with pytest.raises(ValueError, match=message):
        api.configure(options)


def test_configure_gui_options_only_store_startup_defaults(configured_defaults):
    api.configure(qt="auto", guiEventLoop="matplotlib")
    assert configured_defaults["qt"] == "auto"
    assert configured_defaults["guiEventLoop"] == "matplotlib"


@pytest.mark.parametrize("value", [True, False])
def test_configure_rejects_gevent(configured_defaults, value):
    previous = dict(configured_defaults)
    with pytest.raises(ValueError, match="Unknown property 'gevent'"):
        api.configure(gevent=value)
    assert configured_defaults == previous


@pytest.fixture
def session_adapter(monkeypatch, configured_defaults):
    adapter = Adapter.__new__(Adapter)
    adapter.channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    adapter._template_locations = SimpleNamespace(close=lambda: None)
    adapter._tracer = adapter._execution = type(tracer)()
    adapter._is_initialized = False
    adapter._has_started = False
    adapter._start_request = None
    adapter._send_telemetry = False
    adapter._redirect_output = False
    adapter._output_redirection_active = False
    adapter._original_stdout = None
    adapter._original_stderr = None
    monkeypatch.setattr(adapter._tracer, "start", lambda: None)
    monkeypatch.setattr(adapter._tracer, "resume", lambda: None)
    monkeypatch.setattr(adapter._tracer, "abandon_step", lambda: None)
    monkeypatch.setattr(adapter.channel, "send_event", Mock())
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(Adapter, "connected_event", threading.Event())
    monkeypatch.setattr(filtering, "_files_filtering", filtering.FilesFiltering())
    monkeypatch.setattr(frameworks, "activate", lambda *args: None)
    monkeypatch.setattr(frameworks, "deactivate", lambda *args: None)
    yield adapter
    adapter._disable_output_redirection()
    adapter._template_locations.close()


def _session_request(adapter, command, arguments=None):
    return messaging.Request(
        adapter.channel, 1, command, messaging.MessageDict(None, arguments or {})
    )


@pytest.mark.parametrize("command", ["launch", "attach"])
def test_startup_path_mappings_survive_session_overrides(
    session_adapter, configured_defaults, tmp_path, command
):
    adapter = session_adapter
    project = str(tmp_path / "project")
    sandbox = str(tmp_path / "sandbox")
    override = str(tmp_path / "override")
    startup = [{"localRoot": project, "remoteRoot": sandbox}]
    explicit = [{"localRoot": override, "remoteRoot": sandbox}]
    api.configure(pathMappings=startup)

    for arguments, expected in [
        ({}, project),
        ({"pathMappings": explicit}, override),
        ({"pathMappings": []}, None),
        ({}, project),
    ]:
        adapter.initialize_request(_session_request(adapter, "initialize"))
        getattr(adapter, command + "_request")(
            _session_request(adapter, command, arguments)
        )
        if expected is not None:
            assert adapter._path_mapper is not None
            assert adapter._path_mapper.remote_to_local(
                os.path.join(sandbox, "app.py")
            ) == os.path.join(expected, "app.py")
        else:
            assert adapter._path_mapper is None
        adapter.disconnect_request(_session_request(adapter, "disconnect"))
        assert adapter._path_mapper is None
        assert configured_defaults["pathMappings"] == startup


@pytest.mark.parametrize("command", ["launch", "attach"])
def test_startup_options_activate_and_reset_per_session(session_adapter, command):
    adapter = session_adapter
    rules = [{"module": "vendor", "include": False}]
    api.configure(redirectOutput=True, rules=rules, maxExceptionStackFrames=-2)
    originals = sys.stdout, sys.stderr
    ff = filtering.get_files_filtering()
    frame = fake_frame(f_globals={"__name__": "vendor.child"})
    overrides = {"redirectOutput": False, "rules": [], "maxExceptionStackFrames": 0}

    for arguments, redirected, limit in [
        ({}, True, -2),
        (overrides, False, 0),
        (overrides, False, 0),
        ({}, True, -2),
    ]:
        adapter.initialize_request(_session_request(adapter, "initialize"))
        getattr(adapter, command + "_request")(
            _session_request(adapter, command, arguments)
        )
        assert (sys.stdout, sys.stderr) == originals
        assert adapter._tracer.max_exception_stack_frames is None
        assert not ff.is_frame_excluded(frame)

        responses = []
        adapter.configurationDone_request(SimpleNamespace(respond=responses.append))
        assert responses == [{}]
        assert adapter._tracer.max_exception_stack_frames == limit
        assert ff.is_frame_excluded(frame) is redirected
        assert (sys.stdout is not originals[0]) is redirected
        assert (sys.stderr is not originals[1]) is redirected
        if redirected:
            adapter.channel.send_event.reset_mock()
            sys.stdout.write("stdout once\n")
            sys.stderr.write("stderr once\n")
            assert adapter.channel.send_event.call_args_list == [
                call("output", {"category": "stdout", "output": "stdout once\n"}),
                call("output", {"category": "stderr", "output": "stderr once\n"}),
            ]

        adapter.disconnect_request(_session_request(adapter, "disconnect"))
        assert (sys.stdout, sys.stderr) == originals
        assert adapter._tracer.max_exception_stack_frames is None
        assert not ff.is_frame_excluded(frame)
        assert api._config["redirectOutput"] is True
        assert api._config["rules"] == rules
        assert api._config["maxExceptionStackFrames"] == -2


@pytest.mark.parametrize("command", ["launch", "attach"])
def test_request_telemetry_opt_in_is_session_local(session_adapter, command):
    adapter = session_adapter
    for arguments, enabled in [
        ({"sendTelemetry": True}, True),
        ({}, False),
        ({"sendTelemetry": False}, False),
    ]:
        adapter.initialize_request(_session_request(adapter, "initialize"))
        getattr(adapter, command + "_request")(
            _session_request(adapter, command, arguments)
        )
        adapter.configurationDone_request(SimpleNamespace(respond=lambda body: None))
        adapter.channel.send_event.reset_mock()

        adapter._on_request_handled("evaluate", 250)
        assert adapter.channel.send_event.call_count == int(enabled)

        adapter.disconnect_request(_session_request(adapter, "disconnect"))
        adapter.channel.send_event.reset_mock()
        adapter._on_request_handled("evaluate", 250)
        adapter.channel.send_event.assert_not_called()


@pytest.mark.parametrize(
    "arguments, redirected",
    [
        ({"isOutputRedirected": True}, False),
        ({"isOutputRedirected": True, "redirectOutput": True}, False),
        ({"isOutputRedirected": False, "redirectOutput": False}, False),
        ({"isOutputRedirected": False}, True),
    ],
)
def test_launcher_output_ownership_overrides_startup_capture(
    session_adapter, arguments, redirected
):
    adapter = session_adapter
    api.configure(redirectOutput=True)
    originals = sys.stdout, sys.stderr
    adapter.initialize_request(_session_request(adapter, "initialize"))
    adapter.launch_request(_session_request(adapter, "launch", arguments))
    adapter.configurationDone_request(SimpleNamespace(respond=lambda body: None))
    assert (sys.stdout is not originals[0]) is redirected
    assert (sys.stderr is not originals[1]) is redirected


def test_output_capture_restores_missing_streams(session_adapter, monkeypatch):
    adapter = session_adapter
    for stdout, stderr in [(None, None), (sys.stdout, None), (None, sys.stderr)]:
        with monkeypatch.context() as stdio:
            stdio.setattr(sys, "stdout", stdout)
            stdio.setattr(sys, "stderr", stderr)
            adapter._enable_output_redirection()
            adapter._disable_output_redirection()
            restored = sys.stdout, sys.stderr
        assert restored == (stdout, stderr)


@pytest.mark.parametrize("command", ["launch", "attach"])
@pytest.mark.parametrize(
    "options",
    [
        {"qt": "pyside2"},
        {"guiEventLoop": "wx"},
        {"debugConsoleFormatter": "pretty"},
        {"debugConsoleFormatter": True},
        {"variablePresentation": {"numpyArraySummary": "sample"}},
        {"variablePresentation": {"numpyArraySummary": True}},
    ],
)
def test_server_rejects_invalid_options_before_start(session_adapter, command, options):
    adapter = session_adapter
    adapter.initialize_request(_session_request(adapter, "initialize"))
    with pytest.raises(messaging.InvalidMessageError, match="must be one of"):
        getattr(adapter, command + "_request")(
            _session_request(adapter, command, options)
        )
    assert adapter._start_request is None
    adapter.channel.send_event.assert_not_called()


def test_rich_debug_console_formatter_resets_on_reattach(session_adapter):
    adapter = session_adapter
    for options, expected in [
        ({"debugConsoleFormatter": "rich"}, "literal"),
        ({}, "'literal'"),
    ]:
        adapter.initialize_request(_session_request(adapter, "initialize"))
        adapter.attach_request(_session_request(adapter, "attach", options))
        adapter.configurationDone_request(
            _session_request(adapter, "configurationDone")
        )
        result = adapter.evaluate_request(
            _session_request(
                adapter, "evaluate", {"expression": "'literal'", "context": "repl"}
            )
        )
        assert result["result"] == expected
        adapter.disconnect_request(_session_request(adapter, "disconnect"))


def test_rich_debug_console_missing_dependency_falls_back(session_adapter, monkeypatch):
    monkeypatch.setitem(sys.modules, "rich.console", None)
    diagnostic = Mock()
    monkeypatch.setattr(log, "swallow_exception", diagnostic)

    adapter = session_adapter
    adapter.initialize_request(_session_request(adapter, "initialize"))
    adapter.launch_request(
        _session_request(adapter, "launch", {"debugConsoleFormatter": "rich"})
    )
    adapter.configurationDone_request(_session_request(adapter, "configurationDone"))
    result = adapter.evaluate_request(
        _session_request(
            adapter, "evaluate", {"expression": "'literal'", "context": "repl"}
        )
    )
    assert result["result"] == "'literal'"
    diagnostic.assert_called_once()
    assert "install or repair Rich in the debuggee" in diagnostic.call_args.args[0]
    adapter.disconnect_request(_session_request(adapter, "disconnect"))


@pytest.mark.parametrize("command", ["launch", "attach"])
@pytest.mark.parametrize(
    "value", [True, None, 0, 1, 0.0, "", "true", "false", [], {}]
)
def test_server_rejects_gevent_before_start(session_adapter, command, value):
    adapter = session_adapter
    adapter.initialize_request(_session_request(adapter, "initialize"))
    request = _session_request(adapter, command, {"gevent": value})
    with pytest.raises(messaging.InvalidMessageError, match="gevent") as exc_info:
        getattr(adapter, command + "_request")(request)
    assert exc_info.value.applies_to(request)
    assert request.response.body is exc_info.value
    adapter.channel.stream.write_json.assert_called_once()
    assert adapter._start_request is None
    assert not adapter._has_started
    adapter.channel.send_event.assert_not_called()


@pytest.mark.parametrize("command", ["launch", "attach"])
@pytest.mark.parametrize("options", [{}, {"gevent": False}], ids=["omitted", "false"])
def test_server_accepts_gevent_compatibility_after_rejection(
    session_adapter, command, options
):
    adapter = session_adapter
    adapter.initialize_request(_session_request(adapter, "initialize"))
    with pytest.raises(messaging.InvalidMessageError, match="gevent"):
        getattr(adapter, command + "_request")(
            _session_request(adapter, command, {"gevent": True})
        )
    adapter.channel.send_event.assert_not_called()

    request = _session_request(adapter, command, options)
    assert getattr(adapter, command + "_request")(request) == {}
    assert adapter._start_request is request
    adapter.channel.send_event.assert_called_once_with("initialized")
    adapter.configurationDone_request(_session_request(adapter, "configurationDone"))
    assert adapter._has_started
    adapter.disconnect_request(_session_request(adapter, "disconnect"))


def test_gui_defaults_are_validated_in_target_after_session_override(
    session_adapter, configured_defaults, monkeypatch
):
    from debugpy.server import gui

    adapter = session_adapter
    available = Mock(return_value=False)
    monkeypatch.setattr(gui, "_available", available)
    monkeypatch.setattr(gui.sysconfig, "get_config_var", lambda _: 0)
    api.configure(qt="pyside6", guiEventLoop="qt")

    def initialize():
        adapter.initialize_request(_session_request(adapter, "initialize"))

    def attach(arguments=None):
        return adapter.attach_request(_session_request(adapter, "attach", arguments))

    initialize()
    with pytest.raises(messaging.MessageHandlingError, match="requires PySide6"):
        attach()
    assert adapter._start_request is None
    available.assert_called_once_with("PySide6")
    available.reset_mock()

    attach({"qt": "none", "guiEventLoop": "none"})
    adapter.configurationDone_request(_session_request(adapter, "configurationDone"))
    assert adapter._tracer._gui_session is None
    available.assert_not_called()
    adapter.disconnect_request(_session_request(adapter, "disconnect"))

    assert configured_defaults["qt"] == "pyside6"
    assert configured_defaults["guiEventLoop"] == "qt"
    initialize()
    with pytest.raises(messaging.MessageHandlingError, match="requires PySide6"):
        attach()


@pytest.mark.skipif(
    not sysconfig.get_config_var("Py_GIL_DISABLED"),
    reason="Requires a free-threaded Python build",
)
@pytest.mark.parametrize("options", [{"qt": "auto"}, {"guiEventLoop": "tk"}])
def test_gui_options_reject_free_threaded_debuggee(session_adapter, options):
    adapter = session_adapter
    adapter.initialize_request(_session_request(adapter, "initialize"))
    with pytest.raises(messaging.MessageHandlingError, match="GIL-enabled Python"):
        adapter.attach_request(_session_request(adapter, "attach", options))

    adapter.attach_request(
        _session_request(adapter, "attach", {"qt": "none", "guiEventLoop": "none"})
    )
    adapter.configurationDone_request(_session_request(adapter, "configurationDone"))
    assert adapter._tracer._gui_session is None


def test_gui_session_retires_hooks_if_configuration_fails(session_adapter, monkeypatch):
    from debugpy.server import gui

    adapter = session_adapter
    monkeypatch.setattr(gui, "_available", lambda _: True)
    monkeypatch.setattr(gui.sysconfig, "get_config_var", lambda _: 0)
    monkeypatch.setattr(
        adapter, "_finish_configuration", Mock(side_effect=RuntimeError("failed"))
    )
    adapter.initialize_request(_session_request(adapter, "initialize"))
    adapter.attach_request(_session_request(adapter, "attach", {"qt": "auto"}))
    finders = list(sys.meta_path)
    with pytest.raises(RuntimeError, match="failed"):
        adapter.configurationDone_request(_session_request(adapter, "configurationDone"))
    assert sys.meta_path == finders
    assert adapter._tracer._gui_session is None


def test_gui_qt_auto_retires_hooks_when_second_binding_loads(
    session_adapter, monkeypatch
):
    from debugpy.server import gui
    from debugpy.server.tracing.settrace_engine import SettraceEngine

    class Thread:
        def start(self):
            pass

    class Pool:
        def start(self, runnable):
            pass

        def tryStart(self, runnable):
            pass

    adapter = session_adapter
    monkeypatch.setattr(adapter._tracer, "_engine", SettraceEngine(adapter._tracer))
    monkeypatch.setattr(gui.sysconfig, "get_config_var", lambda _: 0)
    monkeypatch.setitem(
        sys.modules,
        "PySide6.QtCore",
        SimpleNamespace(
            __name__="PySide6.QtCore",
            QCoreApplication=object(),
            QThread=Thread,
            QThreadPool=Pool,
        ),
    )
    monkeypatch.delitem(sys.modules, "PyQt6.QtCore", raising=False)
    monkeypatch.setattr(gui, "_available", lambda name: name == "PySide6")
    original = Thread.start, Pool.start, Pool.tryStart
    adapter.initialize_request(_session_request(adapter, "initialize"))
    adapter.attach_request(_session_request(adapter, "attach", {"qt": "auto"}))
    try:
        adapter.configurationDone_request(_session_request(adapter, "configurationDone"))
        assert all(
            patched is not method
            for patched, method in zip((Thread.start, Pool.start, Pool.tryStart), original)
        )
        monkeypatch.setitem(
            sys.modules,
            "PyQt6.QtCore",
            SimpleNamespace(__name__="PyQt6.QtCore", QCoreApplication=object()),
        )
        adapter._tracer._gui_session._qt_threads._observe_bindings()
        assert (Thread.start, Pool.start, Pool.tryStart) == original
        args, _ = adapter.channel.send_event.call_args
        assert args[0] == "output"
        assert args[1]["category"] == "important"
        assert "Select qt='pyside6' or qt='pyqt6' explicitly" in args[1]["output"]
    finally:
        adapter.disconnect_request(_session_request(adapter, "disconnect"))


@pytest.mark.parametrize(
    "run",
    [
        runners.attach_connect["api"],
        runners.attach_connect["cli"],
        runners.attach_listen["api"],
        runners.attach_listen["cli"],
    ],
)
def test_startup_configuration_reaches_debug_session(pyfile, run, tracing_backend):
    @pyfile
    def startup_vendor():
        def invoke(callback):
            callback()

    @pyfile
    def code_to_debug():
        import debuggee
        from startup_vendor import invoke

        debuggee.setup()

        def outer():
            invoke(middle)

        def middle():
            inner()

        def inner():
            raise RuntimeError("startup configuration")  # @raise

        print("configured output")
        outer()

    startup_config = {
        "redirectOutput": True,
        "rules": [{"module": "startup_vendor", "include": False}],
        "maxExceptionStackFrames": -2,
    }
    with debug.Session() as session:
        session.expected_exit_code = some.int
        with run(
            session, targets.Program(code_to_debug), startup_config=startup_config
        ):
            assert not set(startup_config).intersection(session.config)
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})

        stop = session.wait_for_stop("exception")
        assert [frame["name"] for frame in stop.frames] == [
            "inner", "middle", "outer", "<module>"
        ]
        details = session.request("exceptionInfo", {"threadId": stop.thread_id})[
            "details"
        ]
        names = re.findall(
            r"^  File .+, line \d+, in (\w+)$", details["stackTrace"], re.MULTILINE
        )
        assert names == ["middle", "inner"]
        assert session.output("stdout") == "configured output\n"
        session.request_continue()


@pytest.mark.parametrize("command", ["launch", "attach"])
def test_process_event_failure_does_not_signal_client_connected(monkeypatch, command):
    failure = messaging.NoMoreMessages(stream=object())

    def send_event(event, body):
        assert event == "process"
        raise failure

    adapter = Adapter.__new__(Adapter)
    adapter.channel = messaging.JsonMessageChannel(SimpleNamespace(name="test"))
    adapter._subprocess_startup_done = threading.Event()
    monkeypatch.setattr(adapter.channel, "send_event", send_event)
    adapter._tracer = SimpleNamespace(start=lambda: None)
    adapter._start_request = messaging.Request(
        adapter.channel, 1, command, messaging.MessageDict(None, {})
    )
    adapter._has_started = False
    adapter._redirect_output = False
    responses = []
    request = SimpleNamespace(respond=responses.append)
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(Adapter, "connected_event", threading.Event())
    monkeypatch.setattr(api, "_config", dict(api._config))
    monkeypatch.setattr(frameworks, "activate", lambda *args: None)

    with pytest.raises(messaging.NoMoreMessages) as exc_info:
        adapter.configurationDone_request(request)

    assert exc_info.value is failure
    assert responses == [{}]
    assert adapter._has_started
    assert not adapter._subprocess_startup_done.is_set()
    assert not api.is_client_connected()


def test_wait_for_client_remembers_configuration_after_disconnect(
    monkeypatch, session_adapter
):
    adapter = session_adapter
    condition = RealCondition()
    waiting = threading.Event()
    arm = Mock()
    original_wait = condition.wait

    def observed_wait(timeout=None):
        waiting.set()
        return original_wait(timeout)

    monkeypatch.setattr(condition, "wait", observed_wait)
    monkeypatch.setattr(Adapter, "_readiness_condition", condition)
    monkeypatch.setattr(Adapter, "_readiness_generation", 0)
    monkeypatch.setattr(Adapter, "_cancel_client_wait", None)
    monkeypatch.setattr(api, "_ensure_tracing_on_this_thread", arm)

    adapter.initialize_request(_session_request(adapter, "initialize"))
    adapter.attach_request(_session_request(adapter, "attach"))
    first = threading.Thread(target=api.wait_for_client, daemon=True)
    first.start()
    try:
        assert waiting.wait(5)
        # Don't let the notified waiter recheck readiness until after disconnect.
        with condition:
            adapter.configurationDone_request(
                _session_request(adapter, "configurationDone")
            )
            assert api.is_client_connected()
            adapter.disconnect_request(_session_request(adapter, "disconnect"))
            assert not api.is_client_connected()
        first.join(5)
        assert not first.is_alive()
        arm.assert_called_once_with()
    finally:
        if first.is_alive():
            api.wait_for_client.cancel()
            first.join(5)

    waiting.clear()
    second = threading.Thread(target=api.wait_for_client, daemon=True)
    second.start()
    try:
        assert waiting.wait(5)
    finally:
        api.wait_for_client.cancel()
        second.join(5)
    assert not second.is_alive()
    arm.assert_called_once_with()


def test_reattach_waits_for_configuration_before_signaling_readiness(monkeypatch):
    adapter = Adapter.__new__(Adapter)
    adapter.channel = messaging.JsonMessageChannel(SimpleNamespace(name="test"))
    adapter._template_locations = SimpleNamespace(close=lambda: None)
    adapter._execution = SimpleNamespace(supports_data_breakpoints=False)
    adapter._tracer = SimpleNamespace(
        break_on_system_exit=None,
        cancel_main_thread_interrupt=lambda: None,
        configure_debugger_properties=lambda properties: None,
        reset_session_events=lambda: None,
        _trace_paths={},
    )
    connected_event = threading.Event()
    connected_event.set()
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(Adapter, "connected_event", connected_event)
    monkeypatch.setattr(api._settrace, "called", True)
    monkeypatch.setattr(frameworks, "deactivate", lambda *args: None)

    assert api.is_client_connected()
    adapter._reset_session_state()
    assert not api.is_client_connected()
    assert not connected_event.is_set()

    request = messaging.Request(
        adapter.channel, 1, "initialize", messaging.MessageDict(None, {})
    )
    adapter.initialize_request(request)
    assert not api.is_client_connected()
    assert not connected_event.is_set()


@pytest.mark.parametrize("method", ["disconnect_request", "terminate_request", "disconnect"])
def test_disconnect_resets_session_before_resuming_threads(monkeypatch, method):
    adapter = Adapter.__new__(Adapter)
    adapter.channel = messaging.JsonMessageChannel(SimpleNamespace(name="test"))
    adapter._template_locations = SimpleNamespace(close=lambda: None)
    connected_event = threading.Event()
    connected_event.set()
    resumed = []
    closed_channels = []

    def close_gui_session(channel):
        assert api.is_client_connected()
        assert Adapter.instance is adapter
        assert api._settrace.called
        closed_channels.append(channel)

    def resume():
        assert closed_channels == [adapter.channel]
        assert not api.is_client_connected()
        assert Adapter.instance is None
        assert not api._settrace.called
        resumed.append(True)

    adapter._tracer = SimpleNamespace(
        resume=resume,
        close_gui_session=close_gui_session,
        abandon_step=lambda: None,
        cancel_main_thread_interrupt=lambda: None,
        configure_debugger_properties=lambda properties: None,
        reset_session_events=lambda: None,
        _trace_paths={},
    )
    monkeypatch.setattr(adapter, "_disable_output_redirection", lambda: None)
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(Adapter, "connected_event", connected_event)
    monkeypatch.setattr(api._settrace, "called", True)
    monkeypatch.setattr(frameworks, "deactivate", lambda *args: None)
    monkeypatch.setattr("debugpy.server.adapters._core.Breakpoint.clear", lambda: None)
    monkeypatch.setattr(
        "debugpy.server.adapters._core.tracer.stop_thread_reaper", lambda: None
    )

    if method == "disconnect":
        adapter.disconnect()
    else:
        request = messaging.Request(
            adapter.channel, 1, method.removesuffix("_request"),
            messaging.MessageDict(None, {}),
        )
        getattr(adapter, method)(request)

    assert resumed == [True]


def test_subprocess_startup_survives_disconnect_before_wait(monkeypatch):
    adapter = Adapter.__new__(Adapter)
    adapter.channel = messaging.JsonMessageChannel(SimpleNamespace(name="test"))
    adapter._subprocess_startup_done = threading.Event()
    adapter._template_locations = SimpleNamespace(close=lambda: None)
    adapter._tracer = SimpleNamespace(
        start=lambda: None,
        cancel_main_thread_interrupt=lambda: None,
        configure_debugger_properties=lambda properties: None,
        reset_session_events=lambda: None,
        _trace_paths={},
    )
    adapter._start_request = messaging.Request(
        adapter.channel, 1, "attach", messaging.MessageDict(None, {})
    )
    adapter._has_started = False
    adapter._redirect_output = False
    responses = []
    events = []
    installations = []

    def settrace(host, port, **kwargs):
        assert (host, port, kwargs["client_access_token"]) == (
            "127.0.0.1", 5678, "test-token"
        )
        adapter.configurationDone_request(SimpleNamespace(respond=responses.append))
        adapter._reset_session_state()
        assert adapter._subprocess_startup_done.is_set()
        return adapter

    def wait_for_client():
        pytest.fail("Subprocess startup must not wait on cleared session readiness")

    settrace.called = False
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(Adapter, "connected_event", threading.Event())
    monkeypatch.setattr(api, "_config", dict(api._config))
    monkeypatch.setattr(api, "_settrace", settrace)
    monkeypatch.setattr(api, "wait_for_client", wait_for_client)
    monkeypatch.setattr(
        api, "_ensure_settrace_on_this_thread", lambda: installations.append(True)
    )
    monkeypatch.setattr(
        adapter.channel, "send_event", lambda *args: events.append(args)
    )
    monkeypatch.setattr(frameworks, "activate", lambda *args: None)
    monkeypatch.setattr(frameworks, "deactivate", lambda *args: None)

    api._configure_and_connect_subprocess("127.0.0.1", 5678, "test-token")

    assert responses == [{}]
    assert events[0][0] == "process"
    assert adapter._subprocess_startup_done.is_set()
    assert not Adapter.connected_event.is_set()
    assert not api.is_client_connected()
    assert installations == [True]


def test_subprocess_startup_abandons_disconnected_channel(monkeypatch, session_adapter):
    adapter = session_adapter
    adapter._subprocess_startup_done = threading.Event()

    def settrace(**kwargs):
        adapter.channel._closed = True
        adapter.disconnect()
        assert adapter._subprocess_startup_done.is_set()
        # A disconnect handler can run before the startup owner publishes these.
        api._startup_adapter = Adapter.instance = adapter
        settrace.called = True
        return adapter

    settrace.called = False
    monkeypatch.setattr(api, "_settrace", settrace)
    arm = Mock()
    monkeypatch.setattr(api, "_ensure_tracing_on_this_thread", arm)

    with pytest.raises(RuntimeError, match="Adapter disconnected before configuring"):
        api._configure_and_connect_subprocess("127.0.0.1", 5678)

    arm.assert_not_called()
    assert api._startup_adapter is None
    assert Adapter.instance is None
    assert not api.is_client_connected()
    api.configure(subProcess=False)


@pytest.mark.parametrize("command", ["launch", "attach"])
@pytest.mark.parametrize(
    "arguments, expected",
    [
        ({}, None),
        ({"breakOnSystemExit": None}, None),
        ({"breakOnSystemExit": []}, SystemExitSelection(frozenset(), ())),
        (
            {"breakOnSystemExit": [None, 2, {"from": 10, "to": 20}]},
            SystemExitSelection(frozenset({None, 2}), ((10, 20),)),
        ),
    ],
)
def test_system_exit_selection_is_session_local(monkeypatch, command, arguments, expected):
    adapter = Adapter.__new__(Adapter)
    adapter.channel = messaging.JsonMessageChannel(SimpleNamespace(name="test"))
    adapter._template_locations = SimpleNamespace(close=lambda: None)
    adapter._tracer = type(tracer)()
    adapter._tracer.break_on_system_exit = SystemExitSelection(frozenset({7}), ())
    adapter._start_request = messaging.Request(
        adapter.channel, 1, command, messaging.MessageDict(None, arguments)
    )
    adapter._has_started = False
    adapter._redirect_output = False
    responses = []
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(Adapter, "connected_event", threading.Event())
    monkeypatch.setattr(api, "_config", dict(api._config))
    monkeypatch.setattr(api._settrace, "called", True)
    monkeypatch.setattr(adapter._tracer, "start", lambda: None)
    monkeypatch.setattr(adapter.channel, "send_event", lambda *args: None)
    monkeypatch.setattr(frameworks, "activate", lambda *args: None)
    monkeypatch.setattr(frameworks, "deactivate", lambda *args: None)

    adapter.configurationDone_request(SimpleNamespace(respond=responses.append))
    assert responses == [{}]
    assert adapter._tracer.break_on_system_exit == expected

    adapter._reset_session_state()
    assert adapter._tracer.break_on_system_exit is None


@pytest.mark.parametrize(
    "enabled,elapsed_ms,closed,should_send",
    [
        (False, 250, False, False),
        (True, 49.99, False, False),
        (True, 50, False, True),
        (True, 250.123, False, True),
        (True, 250, True, False),
    ],
)
def test_request_telemetry_opt_in_and_threshold(enabled, elapsed_ms, closed, should_send):
    send_event = Mock()
    adapter = SimpleNamespace(
        channel=SimpleNamespace(_closed=closed, send_event=send_event),
        _send_telemetry=enabled,
    )

    Adapter._on_request_handled(adapter, "evaluate", elapsed_ms)

    if should_send:
        send_event.assert_called_once_with(
            "output",
            {
                "category": "telemetry",
                "output": "request_handled",
                "data": {"command": "evaluate", "elapsedMs": round(elapsed_ms, 2)},
            },
        )
    else:
        send_event.assert_not_called()


def test_request_timing_log_includes_command_and_duration():
    adapter = SimpleNamespace(_send_telemetry=False)
    output = io.StringIO()
    with log.LogFile("request-timing", output, close_file=False):
        Adapter._on_request_handled(adapter, "evaluate", 250.123)

    assert "Request evaluate handled in 250.12 ms" in output.getvalue()


def test_ensure_logging_skips_package_enumeration(monkeypatch):
    monkeypatch.setattr(api.ensure_logging, "ensured", False)
    to_file = Mock()
    describe_environment = Mock()
    monkeypatch.setattr(log, "to_file", to_file)
    monkeypatch.setattr(log, "describe_environment", describe_environment)

    api.ensure_logging()
    api.ensure_logging()

    to_file.assert_called_once_with(prefix="debugpy.server")
    describe_environment.assert_called_once_with(
        "Initial environment:", package_description=""
    )


@pytest.mark.parametrize("source", ["instance", "startup"])
def test_adapter_exit_shutdown_closes_write_and_drains(monkeypatch, source):
    from debugpy.server.adapters import _core as adapters_core

    channel = MagicMock()
    channel._closed = False
    channel._closing = False
    adapter = SimpleNamespace(
        _pid=os.getpid(),
        channel=channel,
        _disable_output_redirection=Mock(),
    )
    monkeypatch.setattr(Adapter, "instance", adapter if source == "instance" else None)
    monkeypatch.setattr(
        api, "_startup_adapter", adapter if source == "startup" else None
    )

    adapters_core._shutdown_adapter_on_exit()

    adapter._disable_output_redirection.assert_called_once_with()
    channel.send_event.assert_not_called()
    channel.close_write.assert_called_once_with()
    assert channel.wait.call_args_list == [
        call(
            timeout=adapters_core._EXIT_GRACE_TIMEOUT,
            wait_for_handlers=False,
        ),
        call(timeout=adapters_core._EXIT_DISCONNECT_TIMEOUT),
    ]
    channel.close.assert_called_once_with()


@pytest.mark.parametrize("flag", ["_closed", "_closing"])
def test_adapter_exit_shutdown_skips_closed_or_closing_channel(monkeypatch, flag):
    from debugpy.server.adapters import _core as adapters_core

    channel = MagicMock()
    channel._closed = flag == "_closed"
    channel._closing = flag == "_closing"
    adapter = SimpleNamespace(
        _pid=os.getpid(),
        channel=channel,
        _disable_output_redirection=Mock(),
    )
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(api, "_startup_adapter", None)

    adapters_core._shutdown_adapter_on_exit()

    adapter._disable_output_redirection.assert_not_called()
    channel.close_write.assert_not_called()
    channel.wait.assert_not_called()
    channel.close.assert_not_called()


def test_adapter_exit_shutdown_closes_channel_after_io_error(monkeypatch):
    from debugpy.server.adapters import _core as adapters_core

    channel = MagicMock()
    channel._closed = False
    channel._closing = False
    channel.close_write.side_effect = messaging.NoMoreMessages(
        stream=SimpleNamespace(name="adapter")
    )
    adapter = SimpleNamespace(
        _pid=os.getpid(),
        channel=channel,
        _disable_output_redirection=Mock(),
    )
    swallow = Mock()
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(api, "_startup_adapter", None)
    monkeypatch.setattr(adapters_core.log, "swallow_exception", swallow)

    adapters_core._shutdown_adapter_on_exit()

    adapter._disable_output_redirection.assert_called_once_with()
    channel.close_write.assert_called_once_with()
    channel.wait.assert_not_called()
    swallow.assert_called_once_with(
        "Could not shut down debuggee exit channel", level="info"
    )
    channel.close.assert_called_once_with()


def test_adapter_exit_shutdown_ignores_inherited_parent_pid(monkeypatch):
    from debugpy.server.adapters import _core as adapters_core

    channel = MagicMock()
    channel._closed = False
    channel._closing = False
    adapter = SimpleNamespace(
        _pid=os.getpid() + 1,
        channel=channel,
        _disable_output_redirection=Mock(),
    )
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(api, "_startup_adapter", None)

    adapters_core._shutdown_adapter_on_exit()

    adapter._disable_output_redirection.assert_not_called()
    channel.close_write.assert_not_called()
    channel.close.assert_not_called()
