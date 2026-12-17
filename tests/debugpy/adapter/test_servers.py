# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import pytest
import socket
import subprocess
import sys
import threading
from typing import Any

from debugpy import adapter, launcher as launcher_pkg
from debugpy.adapter import __main__ as adapter_main, launchers, servers, sessions
from debugpy.common import messaging


class FakeMessage:
    def __init__(self, values):
        self.values = values

    def __call__(self, name, _validator, optional=False):
        if optional and name not in self.values:
            return ()
        return self.values[name]


class FakeStream:
    name = "fake stream"


class FakeChannel:
    def __init__(self, stream, pid):
        self.stream = stream
        self.handlers = None
        self.pid = pid
        self.name = "fake channel"
        self.closed = False

    def start(self):
        pass

    def request(self, command, arguments=None) -> Any:
        assert command == "pydevdSystemInfo"
        return FakeMessage({"process": FakeMessage({"pid": self.pid})})

    def close(self):
        self.closed = True


def test_connection_waits_for_actual_session_attachment(monkeypatch):
    # Attaching a connection stamps session.pid with the connection's pid, so a
    # connection attached in the window after publication but before __init__
    # classifies it by pid must survive classification rather than be closed.
    pid = 1234
    stream = FakeStream()
    channel = FakeChannel(stream, pid)
    session = sessions.Session()
    attachment_complete = threading.Event()
    connections = []
    errors = []

    def attach_like_a_client():
        # Mirror the real client attach path.
        try:
            conn = servers.wait_for_connection(
                session, lambda c: c.pid == pid, timeout=None
            )
            conn.attach_to_session(session)
        except Exception as exc:
            errors.append(exc)
        finally:
            attachment_complete.set()

    def create_connection():
        try:
            connections.append(servers.Connection(object()))
        except Exception as exc:
            errors.append(exc)

    def get_session(candidate_pid):
        if candidate_pid != pid:
            return None
        # Block classification until the attach completes, forcing the race.
        assert attachment_complete.wait(5)
        return session

    monkeypatch.setattr(adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_connections", [])
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(
        servers.messaging.JsonIOStream, "from_socket", lambda *_: stream
    )
    monkeypatch.setattr(servers.messaging, "JsonMessageChannel", lambda *_: channel)
    monkeypatch.setattr(sessions, "get", get_session)

    attach_thread = threading.Thread(target=attach_like_a_client, daemon=True)
    connection_thread = threading.Thread(target=create_connection, daemon=True)
    attach_thread.start()
    connection_thread.start()
    attach_thread.join(5)
    connection_thread.join(5)

    assert not attach_thread.is_alive()
    assert not connection_thread.is_alive()
    assert not errors
    assert len(connections) == 1
    assert connections[0].server is session.server
    assert not channel.closed


@pytest.mark.parametrize("bad_pid", [0, -1, -42])
def test_connection_rejects_non_positive_pid(monkeypatch, bad_pid):
    stream = FakeStream()
    channel = FakeChannel(stream, bad_pid)
    connections = []

    monkeypatch.setattr(adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_connections", connections)
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(
        servers.messaging.JsonIOStream, "from_socket", lambda *_: stream
    )
    monkeypatch.setattr(servers.messaging, "JsonMessageChannel", lambda *_: channel)

    servers.Connection(object())

    assert channel.closed
    assert connections == []


@pytest.mark.parametrize("has_launcher", [True, False])
def test_connection_orphaned_channel_lifecycle(monkeypatch, has_launcher):
    class OrphanChannel(FakeChannel):
        def __init__(self, stream, pid):
            super().__init__(stream, pid)
            self.commands = []

        def request(self, command, arguments=None):
            self.commands.append(command)
            if command == "pydevdSystemInfo":
                return FakeMessage({"process": FakeMessage({"pid": self.pid, "ppid": 1})})
            return {}

    existing = object.__new__(servers.Connection)
    existing.pid = 9999
    existing.process_replaced = False
    connections = [existing]

    stream = FakeStream()
    channel = OrphanChannel(stream, 2345)

    monkeypatch.setattr(adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_connections", connections)
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(
        servers.messaging.JsonIOStream, "from_socket", lambda *_: stream
    )
    monkeypatch.setattr(servers.messaging, "JsonMessageChannel", lambda *_: channel)
    monkeypatch.setattr(sessions, "get", lambda _pid: None)
    monkeypatch.setattr(sessions, "has_launcher", lambda: has_launcher)
    monkeypatch.setattr(sessions, "is_launch_descendant", lambda _pid: False)

    servers.Connection(object())

    assert channel.commands == [
        "pydevdSystemInfo",
        "initialize",
        "attach",
        "configurationDone",
        "disconnect",
    ]
    assert channel.closed is has_launcher


@pytest.mark.parametrize(
    "expected_token, response, should_succeed",
    [
        ("secret-token", {"clientAccessToken": "secret-token"}, True),
        ("café-token", {"clientAccessToken": "café-token"}, True),
        ("secret-token", {"clientAccessToken": "café-token"}, False),
        ("secret-token", {"clientAccessToken": "wrong-token"}, False),
        ("secret-token", {"clientAccessToken": None}, False),
        ("secret-token", {"clientAccessToken": 123}, False),
        ("secret-token", {}, False),
        ("secret-token", ["not", "a", "dict"], False),
        (None, {"clientAccessToken": None}, True),
        (None, {"clientAccessToken": "unexpected"}, False),
    ],
)
def test_authenticate_validates_client_access_token(
    monkeypatch, expected_token, response, should_succeed
):
    class AuthChannel:
        def __init__(self):
            self.closed = False

        def request(self, command, arguments=None):
            assert command == "pydevdAuthorize"
            return response

        def close(self):
            self.closed = True

    conn = object.__new__(servers.Connection)
    conn.channel = AuthChannel()

    monkeypatch.setattr(adapter, "access_token", expected_token)
    monkeypatch.setattr(servers, "access_token", "server-token")

    if should_succeed:
        conn.authenticate()
        assert not conn.channel.closed
    else:
        with pytest.raises(
            RuntimeError, match=r"server not authorized|Invalid authorization response"
        ):
            conn.authenticate()
        assert conn.channel.closed


def test_finalize_skips_unverified_pids_and_respects_terminate_debuggee(monkeypatch):
    killed = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: killed.append((pid, sig)))
    monkeypatch.setattr(servers, "stop_serving", lambda: None)
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", lambda: None)

    class DummyChannel:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    class DummyConn:
        def __init__(self, pid, verified):
            self.pid = pid
            self.is_verified_launch_descendant = verified
            self.channel = DummyChannel()

        def __str__(self):
            return f"Server[pid={self.pid}]"

    class DummyStartRequest:
        command = "launch"

    class DummyClient:
        is_connected = False
        restart_requested = False
        start_request = DummyStartRequest()

    class DummyLauncher:
        is_connected = False
        pid = 1000

    unverified = DummyConn(5555, verified=False)
    verified = DummyConn(2000, verified=True)
    monkeypatch.setattr(servers, "connections", lambda: [unverified, verified])
    monkeypatch.setattr(sessions, "is_descendant_pid", lambda pid, roots: False)

    # When terminate_debuggee is False, nothing should be killed.
    session_no_term = sessions.Session()
    session_no_term.client = DummyClient()
    session_no_term.launcher = DummyLauncher()
    session_no_term.finalize("test", terminate_debuggee=False)
    assert killed == []
    assert not unverified.channel.closed

    # When terminate_debuggee is True, only verified descendants are killed;
    # unverified connections are closed without calling os.kill.
    session_term = sessions.Session()
    session_term.client = DummyClient()
    session_term.launcher = DummyLauncher()
    session_term.finalize("test", terminate_debuggee=True)
    assert [pid for pid, _ in killed] == [2000]
    assert unverified.channel.closed


def test_is_descendant_pid_and_linux_stat_parser(monkeypatch, tmp_path):
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert sessions.is_descendant_pid(os.getpid(), {os.getpid()})
        assert sessions.is_descendant_pid(proc.pid, {os.getpid()})
        assert not sessions.is_descendant_pid(-1, {os.getpid()})
        assert not sessions.is_descendant_pid(0, {os.getpid()})
        assert not sessions.is_descendant_pid(os.getpid(), {proc.pid})
    finally:
        proc.terminate()
        proc.wait(timeout=10)

    # Verify Linux /proc/<pid>/stat parsing with spaces and parentheses in comm.
    stat_file = tmp_path / "stat"
    stat_file.write_text("42 (my (app) 1) S 10 10 10 0 -1 0\n", encoding="utf-8")
    real_open = open

    def fake_open(path, *args, **kwargs):
        if path == "/proc/42/stat":
            return real_open(stat_file, *args, **kwargs)
        raise FileNotFoundError(path)

    monkeypatch.setattr("builtins.open", fake_open)
    assert sessions._get_parent_pid_linux(42) == 10


def test_inject_passes_adapter_access_token_via_env(monkeypatch):
    captured = {}

    class DummyPipe:
        def readline(self):
            return b""

    class DummyProc:
        stdout = DummyPipe()

        def poll(self):
            return 0

    def fake_popen(cmdline, **kwargs):
        captured["cmdline"] = list(cmdline)
        captured["env"] = dict(kwargs["env"])
        return DummyProc()

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    try:
        monkeypatch.setattr(servers, "listener", s)
        monkeypatch.setattr(adapter, "access_token", "inject-secret-token")
        monkeypatch.setattr(servers.subprocess, "Popen", fake_popen)

        servers.inject(12345, [], lambda _cat, _out: None)

        assert "--adapter-access-token" not in captured["cmdline"]
        assert "inject-secret-token" not in captured["cmdline"]
        assert captured["env"]["DEBUGPY_ADAPTER_ACCESS_TOKEN"] == "inject-secret-token"
    finally:
        s.close()


def test_launcher_authentication_rejects_unauthorized_peers(monkeypatch):
    spawned = {}
    peer_errors = []
    peer_thread_holder = []
    session = sessions.Session()

    class DummyStartRequest:
        command = "launch"
        arguments = {}

        def cant_handle(self, fmt, *args):
            return RuntimeError(fmt.format(*args))

    class DummyClient:
        is_connected = True
        restart_requested = False
        channel = None
        start_request = None

        def propagate_after_start(self, event):
            pass

    session.client = DummyClient()
    session.no_debug = True

    def fake_popen(cmdline, **kwargs):
        spawned["cmdline"] = list(cmdline)
        spawned["env"] = dict(kwargs["env"])
        sep = cmdline.index("--")
        port = int(cmdline[sep - 1])
        token = spawned["env"]["DEBUGPY_LAUNCHER_ACCESS_TOKEN"]

        def run_peers():
            stalled = None
            stream = None
            try:
                # 1. Slow/stalled unauthorized peer that sends nothing.
                stalled = socket.create_connection(("127.0.0.1", port), timeout=5)
                # 2. Peer sending wrong token.
                bad = socket.create_connection(("127.0.0.1", port), timeout=5)
                try:
                    bad.sendall(b"wrong-token\n")
                    bad.settimeout(2)
                    assert bad.recv(16) == b""
                finally:
                    bad.close()

                # 3. Legitimate launcher connecting with the real token succeeds.
                good = socket.create_connection(("127.0.0.1", port), timeout=5)
                good.sendall(token.encode("ascii") + b"\n")
                resp = b""
                while not resp.endswith(b"\n"):
                    chunk = good.recv(1)
                    assert chunk
                    resp += chunk
                assert resp == b"OK\n"

                stream = launchers.messaging.JsonIOStream.from_socket(good, "Adapter")
                req = stream.read_json()
                assert req["command"] == "launch"
                stream.write_json(
                    {
                        "type": "event",
                        "seq": 1,
                        "event": "process",
                        "body": {"systemProcessId": os.getpid()},
                    }
                )
                stream.write_json(
                    {
                        "type": "response",
                        "seq": 2,
                        "request_seq": req["seq"],
                        "command": "launch",
                        "success": True,
                        "body": {},
                    }
                )
            except Exception as exc:
                peer_errors.append(exc)
            finally:
                if stream is not None:
                    stream.close()
                if stalled is not None:
                    stalled.close()

        t = threading.Thread(target=run_peers, daemon=True)
        peer_thread_holder.append(t)
        t.start()
        return object()

    monkeypatch.setattr(launchers.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(sessions, "report_sockets", lambda: None)

    # Invoke under `with session:` just like @Component.message_handler does in production
    # to verify there is no lock-ordering deadlock between session.lock and launcher auth.
    with session:
        launchers.spawn_debuggee(
            session=session,
            start_request=DummyStartRequest(),
            python=["python"],
            launcher_path=os.path.dirname(launcher_pkg.__file__),
            adapter_host="127.0.0.1",
            args=["script.py"],
            shell_expand_args=False,
            cwd=None,
            console="internalConsole",
            console_title="Test",
            sudo=False,
        )

    assert len(peer_thread_holder) == 1
    peer_thread_holder[0].join(timeout=5)
    assert not peer_thread_holder[0].is_alive()
    assert not peer_errors

    # Cleanly close launcher channel before returning so teardown does not run on a stale session.
    session.client.is_connected = False
    if session.launcher and session.launcher.channel is not None:
        session.launcher.channel.close()

    assert session.launcher.pid == os.getpid()
    assert "--token-file" not in spawned["cmdline"]
    assert "DEBUGPY_LAUNCHER_ACCESS_TOKEN" in spawned["env"]
    assert launchers.listener is None


def test_spawn_debuggee_no_deadlock_on_error_while_holding_session_lock(monkeypatch):
    # Regression test: if spawn_debuggee raises inside `with session:` while a peer is
    # concurrently authenticating, cleanup in `finally:` must not deadlock on session.lock.
    session = sessions.Session()

    class DummyStartRequest:
        command = "launch"
        arguments = {}

        def cant_handle(self, fmt, *args):
            return RuntimeError(fmt.format(*args))

    class DummyClient:
        is_connected = True
        restart_requested = False
        channel = None
        start_request = None

    session.client = DummyClient()
    session.no_debug = True

    peer_connected = threading.Event()
    peer_done = threading.Event()

    def failing_popen(cmdline, **kwargs):
        sep = cmdline.index("--")
        port = int(cmdline[sep - 1])
        token = kwargs["env"]["DEBUGPY_LAUNCHER_ACCESS_TOKEN"]

        def connect_peer():
            try:
                sock = socket.create_connection(("127.0.0.1", port), timeout=5)
                peer_connected.set()
                sock.sendall(token.encode("ascii") + b"\n")
                sock.recv(16)
                sock.close()
            except OSError:
                pass
            finally:
                peer_done.set()

        threading.Thread(target=connect_peer, daemon=True).start()
        assert peer_connected.wait(timeout=5)
        raise OSError("simulated spawn failure")

    monkeypatch.setattr(launchers.subprocess, "Popen", failing_popen)
    monkeypatch.setattr(sessions, "report_sockets", lambda: None)

    with session:
        with pytest.raises(RuntimeError, match="Failed to spawn launcher"):
            launchers.spawn_debuggee(
                session=session,
                start_request=DummyStartRequest(),
                python=["python"],
                launcher_path=os.path.dirname(launcher_pkg.__file__),
                adapter_host="127.0.0.1",
                args=["script.py"],
                shell_expand_args=False,
                cwd=None,
                console="internalConsole",
                console_title="Test",
                sudo=False,
            )

    assert peer_done.wait(timeout=5)
    assert launchers.listener is None


def test_adapter_parse_argv_rejects_empty_access_tokens():
    with pytest.raises(SystemExit):
        adapter_main._parse_argv(["adapter", "--access-token", ""])

    with pytest.raises(SystemExit):
        adapter_main._parse_argv(["adapter", "--server-access-token", ""])

    args = adapter_main._parse_argv(["adapter", "--access-token", "explicit-token"])
    assert args.access_token == "explicit-token"


def test_json_io_stream_redacts_tokens_in_logs():
    payload = {
        "type": "request",
        "command": "launch",
        "arguments": {
            "program": "app.py",
            "adapterAccessToken": "secret-adapter-token",
            "debugServerAccessToken": "secret-server-token",
            "env": {
                "DEBUGPY_LAUNCHER_ACCESS_TOKEN": "secret-launcher-token",
                "debugpy_adapter_access_token": "secret-adapter-env-token",
                "PATH": "/usr/bin",
            },
        },
        "body": {"clientAccessToken": "secret-client-token"},
    }
    redacted = messaging.JsonIOStream._redact_for_log(payload)
    assert redacted["arguments"]["adapterAccessToken"] == "<redacted>"
    assert redacted["arguments"]["debugServerAccessToken"] == "<redacted>"
    assert redacted["arguments"]["env"]["DEBUGPY_LAUNCHER_ACCESS_TOKEN"] == "<redacted>"
    assert redacted["arguments"]["env"]["debugpy_adapter_access_token"] == "<redacted>"
    assert redacted["arguments"]["env"]["PATH"] == "/usr/bin"
    assert redacted["body"]["clientAccessToken"] == "<redacted>"
    assert redacted["arguments"]["program"] == "app.py"
    # Original wire payload must remain untouched.
    assert payload["arguments"]["adapterAccessToken"] == "secret-adapter-token"
    assert payload["arguments"]["debugServerAccessToken"] == "secret-server-token"
    assert (
        payload["arguments"]["env"]["DEBUGPY_LAUNCHER_ACCESS_TOKEN"]
        == "secret-launcher-token"
    )
    assert payload["body"]["clientAccessToken"] == "secret-client-token"


def test_launcher_main_rejects_empty_token_file_and_unknown_arg(tmp_path):
    empty_file = tmp_path / "empty-token"
    empty_file.write_text("   \n", encoding="utf-8")

    proc_empty = subprocess.run(
        [
            sys.executable,
            os.path.dirname(launcher_pkg.__file__),
            "12345",
            "--token-file",
            str(empty_file),
            "--",
            "app.py",
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc_empty.returncode != 0
    assert "Launcher token file is empty" in proc_empty.stderr

    proc_unknown = subprocess.run(
        [
            sys.executable,
            os.path.dirname(launcher_pkg.__file__),
            "12345",
            "--bogus-flag",
            "--",
            "app.py",
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc_unknown.returncode != 0
    assert "Unrecognized launcher argument" in proc_unknown.stderr
