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
    # pid -> (ppid, start time)
    processes = {
        1000: (1, "start-1000"),
        # Verified at connect time, and reparented since.
        2000: (1, "start-2000"),
        # Not verified at connect time, but still a descendant of the original root.
        3000: (1000, "start-3000"),
        # Verified at connect time, but the PID was reused by another process since.
        4000: (1000, "start-4000-reused"),
        5555: (1, "start-5555"),
    }
    monkeypatch.setattr(
        sessions,
        "_get_process_info",
        lambda: (
            lambda pid: processes.get(pid, (None, None))[0],
            lambda pid: processes.get(pid, (None, None))[1],
        ),
    )
    killed = []
    # Exercise the pinned pidfd termination path deterministically across all platforms.
    monkeypatch.setattr(sessions.sys, "platform", "linux")
    monkeypatch.setattr(os, "pidfd_open", lambda pid: 10000 + pid, raising=False)
    monkeypatch.setattr(
        sessions.signal,
        "pidfd_send_signal",
        lambda fd, sig: killed.append(fd - 10000),
        raising=False,
    )
    monkeypatch.setattr(os, "close", lambda fd: None)
    monkeypatch.setattr(
        os,
        "kill",
        lambda pid, sig: pytest.fail(f"unpinned os.kill({pid}, {sig}) called"),
    )
    monkeypatch.setattr(servers, "stop_serving", lambda: None)
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", lambda: None)

    class DummyChannel:
        def __init__(self):
            self.closed = False
            self.sent_requests = []

        def send_request(self, command, arguments=None):
            self.sent_requests.append((command, arguments))

        def close(self):
            self.closed = True

    class DummyConn:
        def __init__(self, pid, start_time):
            self.pid = pid
            self.launch_descendant_start_time = start_time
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
        pid_start_time = "start-1000"

    verified_at_connect = DummyConn(2000, "start-2000")
    verified_at_finalize = DummyConn(3000, None)
    reused = DummyConn(4000, "start-4000")
    unrelated = DummyConn(5555, None)
    monkeypatch.setattr(
        servers,
        "connections",
        lambda: [verified_at_connect, verified_at_finalize, reused, unrelated],
    )

    session = sessions.Session()
    session.client = DummyClient()
    session.launcher = DummyLauncher()
    session.finalize("test", terminate_debuggee=terminate_debuggee)

    # Remaining debuggee subprocesses are still cleaned up at the end of a "launch"
    # session, but a self-reported PID outside the debuggee's tree is never signaled,
    # and neither is a PID that no longer refers to the process that was verified.
    assert sorted(killed) == [2000, 3000]
    assert not verified_at_connect.channel.closed
    assert not verified_at_finalize.channel.closed
    assert reused.channel.closed
    assert reused.channel.sent_requests == []
    assert unrelated.channel.closed
    assert unrelated.channel.sent_requests == []


def test_finalize_rejects_descendant_of_reused_launch_root(monkeypatch):
    # If the original launcher PID exited and was reused by an unrelated process,
    # late ancestry checks must not trust descendants of the replacement process.
    processes = {
        1000: (1, "start-1000-reused"),
        3000: (1000, "start-3000"),
    }
    monkeypatch.setattr(
        sessions,
        "_get_process_info",
        lambda: (
            lambda pid: processes.get(pid, (None, None))[0],
            lambda pid: processes.get(pid, (None, None))[1],
        ),
    )
    assert sessions.get_descendant_start_time(1000, {1000: "start-1000"}) is None
    assert sessions.get_descendant_start_time(3000, {1000: "start-1000"}) is None

    monkeypatch.setattr(
        sessions,
        "terminate_process",
        lambda pid, st: pytest.fail(f"unexpected terminate_process({pid}, {st})"),
    )
    monkeypatch.setattr(servers, "stop_serving", lambda: None)
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", lambda: None)

    class DummyChannel:
        def __init__(self):
            self.closed = False
            self.sent_requests = []

        def send_request(self, command, arguments=None):
            self.sent_requests.append((command, arguments))

        def close(self):
            self.closed = True

    class DummyConn:
        def __init__(self, pid):
            self.pid = pid
            self.launch_descendant_start_time = None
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
        pid_start_time = "start-1000"

    late_child = DummyConn(3000)
    monkeypatch.setattr(servers, "connections", lambda: [late_child])

    session = sessions.Session()
    session.client = DummyClient()
    session.launcher = DummyLauncher()
    session.finalize("test", terminate_debuggee=True)

    assert late_child.channel.closed
    assert late_child.channel.sent_requests == []


def test_terminate_process_fails_closed_without_pinned_handle(monkeypatch):
    processes = {
        1000: (1, "start-1000"),
        2000: (1, "start-2000"),
        4000: (1000, "start-4000-reused"),
    }
    monkeypatch.setattr(
        sessions,
        "_get_process_info",
        lambda: (
            lambda pid: processes.get(pid, (None, None))[0],
            lambda pid: processes.get(pid, (None, None))[1],
        ),
    )
    monkeypatch.setattr(
        os,
        "kill",
        lambda pid, sig: pytest.fail(f"unpinned os.kill({pid}, {sig}) called"),
    )

    # Platform without pidfd (e.g. macOS): must fail closed without os.kill().
    monkeypatch.setattr(sessions.sys, "platform", "darwin")
    monkeypatch.delattr(os, "pidfd_open", raising=False)
    assert not sessions.terminate_process(2000, "start-2000")

    # Linux kernel where pidfd_open fails with OSError (e.g. ENOSYS): must also fail closed.
    monkeypatch.setattr(sessions.sys, "platform", "linux")
    monkeypatch.setattr(
        os,
        "pidfd_open",
        lambda pid: (_ for _ in ()).throw(OSError("ENOSYS")),
        raising=False,
    )
    monkeypatch.setattr(
        sessions.signal, "pidfd_send_signal", lambda fd, sig: None, raising=False
    )
    assert not sessions.terminate_process(2000, "start-2000")

    # Linux pidfd_send_signal PermissionError (e.g. sudo debuggee): must return False
    # cleanly so _finalize can still fall back to DAP terminate and close the channel.
    closed_fds = []
    monkeypatch.setattr(os, "pidfd_open", lambda pid: 10000 + pid, raising=False)
    monkeypatch.setattr(os, "close", lambda fd: closed_fds.append(fd))
    monkeypatch.setattr(
        sessions.signal,
        "pidfd_send_signal",
        lambda fd, sig: (_ for _ in ()).throw(PermissionError("EPERM")),
        raising=False,
    )
    assert not sessions.terminate_process(2000, "start-2000")
    assert closed_fds == [12000]

    # During finalize on a non-pinning platform, verified matching peers are asked to
    # exit over DAP instead of signaling an unpinned OS PID; reused peers are just closed.
    monkeypatch.setattr(servers, "stop_serving", lambda: None)
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", lambda: None)

    class DummyChannel:
        def __init__(self):
            self.closed = False
            self.sent_requests = []

        def send_request(self, command, arguments=None):
            self.sent_requests.append((command, arguments))
            return None

        def close(self):
            self.closed = True

    class DummyConn:
        def __init__(self, pid, start_time):
            self.pid = pid
            self.launch_descendant_start_time = start_time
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
        pid_start_time = "start-1000"

    verified = DummyConn(2000, "start-2000")
    reused = DummyConn(4000, "start-4000")
    monkeypatch.setattr(servers, "connections", lambda: [verified, reused])

    session = sessions.Session()
    session.client = DummyClient()
    session.launcher = DummyLauncher()
    session.finalize("test", terminate_debuggee=True)

    assert verified.channel.sent_requests == [
        ("terminate", {"terminateChildProcesses": False, "onTerminate": "kill"})
    ]
    assert verified.channel.closed
    assert reused.channel.sent_requests == []
    assert reused.channel.closed


def test_pydevd_terminate_request_honors_terminate_child_processes_false():
    import json as stdlib_json
    import debugpy.server  # noqa: F401
    from _pydevd_bundle._debug_adapter import pydevd_base_schema
    from _pydevd_bundle.pydevd_process_net_command_json import PyDevJsonCommandProcessor

    class DummyPyDB:
        terminate_child_processes = True
        terminate_keyboard_interrupt = False
        keyboard_interrupt_requested = False

    class DummyAPI:
        def __init__(self):
            self.terminated_with_children = None
            self.terminated_with_kb_interrupt = None

        def set_terminate_child_processes(self, py_db, value):
            py_db.terminate_child_processes = value

        def set_terminate_keyboard_interrupt(self, py_db, value):
            py_db.terminate_keyboard_interrupt = value

        def request_terminate_process(self, py_db):
            self.terminated_with_children = py_db.terminate_child_processes
            self.terminated_with_kb_interrupt = py_db.terminate_keyboard_interrupt

    processor = PyDevJsonCommandProcessor(None)
    processor.api = DummyAPI()

    # Force-kill with terminateChildProcesses=False overrides KeyboardInterrupt and
    # disables child-process termination.
    py_db = DummyPyDB()
    py_db.terminate_keyboard_interrupt = True
    req_no_children = pydevd_base_schema.from_json(
        stdlib_json.dumps(
            {
                "seq": 1,
                "type": "request",
                "command": "terminate",
                "arguments": {"terminateChildProcesses": False, "onTerminate": "kill"},
            }
        ),
        update_ids_from_dap=True,
    )
    processor.on_terminate_request(py_db, req_no_children)
    assert py_db.terminate_child_processes is False
    assert py_db.terminate_keyboard_interrupt is False
    assert processor.api.terminated_with_children is False
    assert processor.api.terminated_with_kb_interrupt is False

    # Soft KeyboardInterrupt terminate without onTerminate=kill must not permanently
    # mutate terminate_child_processes.
    py_db_soft = DummyPyDB()
    py_db_soft.terminate_keyboard_interrupt = True
    req_soft = pydevd_base_schema.from_json(
        stdlib_json.dumps(
            {
                "seq": 2,
                "type": "request",
                "command": "terminate",
                "arguments": {"terminateChildProcesses": False},
            }
        ),
        update_ids_from_dap=True,
    )
    processor.on_terminate_request(py_db_soft, req_soft)
    assert py_db_soft.terminate_child_processes is True

    py_db_default = DummyPyDB()
    req_default = pydevd_base_schema.from_json(
        stdlib_json.dumps({"seq": 3, "type": "request", "command": "terminate"}),
        update_ids_from_dap=True,
    )
    processor.on_terminate_request(py_db_default, req_default)
    assert py_db_default.terminate_child_processes is True
    assert processor.api.terminated_with_children is True


def test_descendant_start_time_identifies_process(monkeypatch):
    me = os.getpid()
    me_start_time = sessions.get_process_start_time(me)
    assert me_start_time is not None
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert sessions.get_descendant_start_time(me, {me: me_start_time}) == me_start_time
        assert sessions.get_descendant_start_time(me, {me: "wrong-root-start"}) is None
        start_time = sessions.get_descendant_start_time(proc.pid, {me: me_start_time})
        assert start_time is not None
        assert sessions.is_same_process(proc.pid, start_time)
        assert sessions.get_descendant_start_time(proc.pid, {me: "wrong-root-start"}) is None
        assert sessions.get_descendant_start_time(me, {proc.pid: start_time}) is None
        assert sessions.get_descendant_start_time(-1, {me: me_start_time}) is None
        assert sessions.get_descendant_start_time(0, {me: me_start_time}) is None
        assert sessions.get_descendant_start_time(proc.pid, {}) is None

        assert not sessions.terminate_process(proc.pid, "not its start time")
        assert proc.poll() is None

        can_pin = sys.platform == "win32" or (
            hasattr(os, "pidfd_open") and hasattr(sessions.signal, "pidfd_send_signal")
        )
        if can_pin:
            assert sessions.terminate_process(proc.pid, start_time)
            proc.wait(timeout=10)
        else:
            assert not sessions.terminate_process(proc.pid, start_time)
            assert proc.poll() is None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)

    # A failure to inspect the process tree must not be treated as a match.
    def fail():
        raise OSError("process lookup failed")

    monkeypatch.setattr(sessions, "_get_process_info", fail)
    assert sessions.get_descendant_start_time(12345, {me: me_start_time}) is None
    assert not sessions.is_same_process(me, "any")


def test_linux_process_info_parses_comm_with_spaces_and_parens(monkeypatch, tmp_path):
    stat_file = tmp_path / "stat"
    stat_file.write_text(
        "42 (my (app) 1) S 10 10 10 0 -1 4194304 100 0 0 0 1 2 0 0 20 0 1 0 "
        "123456 1000 200\n",
        encoding="utf-8",
    )

    def fake_open(path, *args, **kwargs):
        assert path == "/proc/42/stat"
        return open(stat_file, *args, **kwargs)

    monkeypatch.setattr(sessions, "open", fake_open, raising=False)
    get_parent_pid, get_start_time = sessions._linux_process_info()
    assert get_parent_pid(42) == 10
    assert get_start_time(42) == 123456


def test_ps_process_info_uses_one_snapshot(monkeypatch):
    calls = []

    def fake_check_output(args, **kwargs):
        calls.append(args)
        return "    1     0 Thu Dec 17 21:30:00 2026\n   42     1 Thu Dec 17 21:34:43 2026\n"

    monkeypatch.setattr(sessions.subprocess, "check_output", fake_check_output)
    get_parent_pid, get_start_time = sessions._ps_process_info()
    assert get_parent_pid(42) == 1
    assert get_start_time(42) == "Thu Dec 17 21:34:43 2026"
    assert get_parent_pid(7) is None
    assert get_start_time(7) is None
    assert calls == [["ps", "-axo", "pid=,ppid=,lstart="]]


@pytest.mark.parametrize("parent_start_time, expected", [(5, 100), (50, None)])
def test_windows_parent_must_predate_child(monkeypatch, parent_start_time, expected):
    # Windows keeps the original parent PID of a process after its parent exits, so a
    # parent that was created after the child is a different process that reused it.
    monkeypatch.setattr(sessions, "_get_ppid_map_windows", lambda: {200: 100})
    monkeypatch.setattr(
        sessions,
        "_get_start_time_windows",
        lambda pid: {100: parent_start_time, 200: 10}.get(pid),
    )
    get_parent_pid, _ = sessions._windows_process_info()
    assert get_parent_pid(200) == expected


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
                "PYDEVD_CLIENT_ACCESS_TOKEN": "secret-pydevd-env-token",
                "PATH": "/usr/bin",
            },
        },
        "body": {"clientAccessToken": "secret-client-token"},
    }

    redacted = messaging.JsonIOStream._redact_for_log(payload)

    assert redacted["arguments"]["adapterAccessToken"] == "<redacted>"
    assert redacted["arguments"]["debugServerAccessToken"] == "<redacted>"
    assert redacted["arguments"]["env"]["debugpy_adapter_access_token"] == "<redacted>"
    assert redacted["arguments"]["env"]["PYDEVD_CLIENT_ACCESS_TOKEN"] == "<redacted>"
    assert redacted["arguments"]["env"]["PATH"] == "/usr/bin"
    assert redacted["arguments"]["program"] == "app.py"
    assert redacted["body"]["clientAccessToken"] == "<redacted>"
    # The message that is actually sent must not be modified.
    assert payload["arguments"]["adapterAccessToken"] == "secret-adapter-token"
    assert payload["body"]["clientAccessToken"] == "secret-client-token"
