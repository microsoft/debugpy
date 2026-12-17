# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import socket
import subprocess
import sys
import threading

import pytest

from debugpy import adapter
from debugpy.adapter import servers, sessions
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

    def request(self, command, arguments=None):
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
    # A server reports its own PID, which the adapter may later signal; values such as
    # 0 or -1 would target whole process groups, so they must be rejected outright.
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


@pytest.mark.parametrize(
    "expected_token, response, should_succeed, missing_token",
    [
        ("secret-token", {"clientAccessToken": "secret-token"}, True, False),
        ("café-token", {"clientAccessToken": "café-token"}, True, False),
        ("secret-token", {"clientAccessToken": "café-token"}, False, False),
        ("secret-token", {"clientAccessToken": "wrong-token"}, False, False),
        ("secret-token", {"clientAccessToken": 123}, False, False),
        ("secret-token", {"clientAccessToken": None}, False, True),
        ("secret-token", {}, False, True),
        ("secret-token", ["not", "a", "dict"], False, False),
        (None, {"clientAccessToken": None}, True, False),
        (None, {"clientAccessToken": "unexpected"}, False, False),
    ],
)
def test_authenticate_validates_client_access_token(
    monkeypatch, expected_token, response, should_succeed, missing_token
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
    monkeypatch.setattr(servers, "missing_client_access_token", False)

    if should_succeed:
        conn.authenticate()
        assert not conn.channel.closed
    else:
        with pytest.raises(RuntimeError):
            conn.authenticate()
        assert conn.channel.closed
    assert servers.missing_client_access_token is missing_token


@pytest.mark.parametrize("terminate_debuggee", [None, True, False])
def test_finalize_kills_only_verified_descendants(monkeypatch, terminate_debuggee):
    killed = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: killed.append(pid))
    monkeypatch.setattr(servers, "stop_serving", lambda: None)
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", lambda: None)
    monkeypatch.setattr(
        sessions, "is_descendant_pid", lambda pid, roots: pid == 3000 and roots == {1000}
    )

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

    verified_at_connect = DummyConn(2000, verified=True)
    verified_at_finalize = DummyConn(3000, verified=False)
    unrelated = DummyConn(5555, verified=False)
    monkeypatch.setattr(
        servers,
        "connections",
        lambda: [verified_at_connect, verified_at_finalize, unrelated],
    )

    session = sessions.Session()
    session.client = DummyClient()
    session.launcher = DummyLauncher()
    session.finalize("test", terminate_debuggee=terminate_debuggee)

    # Remaining debuggee subprocesses are still cleaned up at the end of a "launch"
    # session, but a self-reported PID outside the debuggee's tree is never signaled.
    assert sorted(killed) == [2000, 3000]
    assert unrelated.channel.closed
    assert not verified_at_connect.channel.closed


def test_is_descendant_pid(monkeypatch):
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert sessions.is_descendant_pid(os.getpid(), {os.getpid()})
        assert sessions.is_descendant_pid(proc.pid, {os.getpid()})
        assert not sessions.is_descendant_pid(os.getpid(), {proc.pid})
        assert not sessions.is_descendant_pid(-1, {os.getpid()})
        assert not sessions.is_descendant_pid(0, {os.getpid()})
        assert not sessions.is_descendant_pid(proc.pid, set())
    finally:
        proc.terminate()
        proc.wait(timeout=10)

    # A failure to inspect the process tree must not be treated as a match.
    def fail(*_):
        raise OSError("process lookup failed")

    monkeypatch.setattr(sessions, "_get_parent_pid_linux", fail)
    monkeypatch.setattr(sessions, "_get_ppid_map_windows", fail)
    monkeypatch.setattr(sessions, "_get_ppid_map_ps", fail)
    assert not sessions.is_descendant_pid(12345, {os.getpid()})


def test_get_parent_pid_linux_parses_comm_with_spaces_and_parens(monkeypatch, tmp_path):
    stat_file = tmp_path / "stat"
    stat_file.write_text("42 (my (app) 1) S 10 10 10 0 -1 0\n", encoding="utf-8")

    def fake_open(path, *args, **kwargs):
        assert path == "/proc/42/stat"
        return open(stat_file, *args, **kwargs)

    monkeypatch.setattr(sessions, "open", fake_open, raising=False)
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

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    try:
        monkeypatch.setattr(servers, "listener", listener)
        monkeypatch.setattr(adapter, "access_token", "inject-secret-token")
        monkeypatch.setattr(servers.subprocess, "Popen", fake_popen)

        servers.inject(12345, [], lambda _category, _output: None)
    finally:
        listener.close()

    assert "--adapter-access-token" not in captured["cmdline"]
    assert all("inject-secret-token" not in arg for arg in captured["cmdline"])
    assert captured["env"]["DEBUGPY_ADAPTER_ACCESS_TOKEN"] == "inject-secret-token"


def test_json_io_stream_redacts_tokens_in_logs():
    payload = {
        "type": "request",
        "command": "launch",
        "arguments": {
            "program": "app.py",
            "adapterAccessToken": "secret-adapter-token",
            "debugServerAccessToken": "secret-server-token",
            "env": {
                "debugpy_adapter_access_token": "secret-adapter-env-token",
                "PATH": "/usr/bin",
            },
        },
        "body": {"clientAccessToken": "secret-client-token"},
    }

    redacted = messaging.JsonIOStream._redact_for_log(payload)

    assert redacted["arguments"]["adapterAccessToken"] == "<redacted>"
    assert redacted["arguments"]["debugServerAccessToken"] == "<redacted>"
    assert redacted["arguments"]["env"]["debugpy_adapter_access_token"] == "<redacted>"
    assert redacted["arguments"]["env"]["PATH"] == "/usr/bin"
    assert redacted["arguments"]["program"] == "app.py"
    assert redacted["body"]["clientAccessToken"] == "<redacted>"
    # The message that is actually sent must not be modified.
    assert payload["arguments"]["adapterAccessToken"] == "secret-adapter-token"
    assert payload["body"]["clientAccessToken"] == "secret-client-token"
