# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import psutil
import pytest

from debugpy.common import json, messaging, sockets
from tests.debug import comms, output, session as session_module


@pytest.fixture
def startup_session(tmpdir, monkeypatch):
    session = session_module.Session.__new__(session_module.Session)
    session.id = 1
    session.adapter_endpoints = tmpdir / "adapter_endpoints"
    session.debuggee = Mock(pid=1234)
    session.debuggee.poll.return_value = None
    session.config = {"connect": {"host": "127.0.0.1", "port": 0}}
    session.log_dir = tmpdir / "logs"
    session.captured_output = set()
    session._adapter_tracker = None

    clock = SimpleNamespace(now=0)
    clock.monotonic = lambda: clock.now

    def sleep(duration):
        clock.now += duration

    clock.sleep = sleep
    monkeypatch.setattr(session_module, "time", clock)
    return session, clock


def test_startup_waits_for_complete_endpoint_publication(startup_session):
    session, clock = startup_session
    publications = iter(
        ["", '{"client":', '{"client": {"host": "::1", "port": 43210}}']
    )
    sleep = clock.sleep

    def publish(duration):
        sleep(duration)
        session.adapter_endpoints.write(next(publications))

    clock.sleep = publish
    assert session.wait_for_adapter_socket(timeout=1) == ("::1", 43210)


@pytest.mark.parametrize(
    "contents", [None, "", '{"client":'], ids=["missing", "empty", "partial"]
)
def test_startup_deadline_includes_missing_and_incomplete_files(
    startup_session, contents
):
    session, clock = startup_session
    if contents is not None:
        session.adapter_endpoints.write(contents)

    with pytest.raises(RuntimeError, match="timed out after 0.25s") as error:
        session.wait_for_adapter_socket(timeout=0.25)

    assert clock.now == pytest.approx(0.25)
    assert session.adapter_endpoints.strpath in str(error.value)
    if contents is not None:
        assert "last publication error" in str(error.value)


@pytest.mark.parametrize(
    "contents, message",
    [
        ('{"error": "original startup failure"}', "original startup failure"),
        ("[]", "invalid client endpoint"),
        ('{"client": {"host": "127.0.0.1", "port": 0}}', "invalid client endpoint"),
        ('{"client": {"host": "127.0.0.1", "port": true}}', "invalid client endpoint"),
    ],
    ids=["startup-error", "invalid-document", "unassigned-port", "boolean-port"],
)
def test_startup_rejects_invalid_endpoints(startup_session, contents, message):
    session, clock = startup_session
    session.adapter_endpoints.write(contents)

    with pytest.raises(RuntimeError, match=message):
        session.wait_for_adapter_socket()

    assert clock.now == 0


@pytest.mark.parametrize("capture_stderr", [False, True])
def test_startup_exit_reports_final_stderr_without_waiting_for_endpoints(
    startup_session, capture_stderr
):
    session, clock = startup_session
    if capture_stderr:
        rfd, wfd = os.pipe()
        session.captured_output = output.CapturedOutput(session, stderr=rfd)
        try:
            session.captured_output.wait(timeout=0)
            os.write(wfd, b"original startup error: \xff\n")
        finally:
            os.close(wfd)

    session.debuggee.poll.return_value = 23
    with pytest.raises(RuntimeError, match="debuggee exited with code 23") as error:
        session.wait_for_adapter_socket()

    assert clock.now == 0
    diagnostic = str(error.value)
    assert "Debuggee PID: 1234" in diagnostic
    assert session.log_dir.strpath in diagnostic
    if capture_stderr:
        assert "original startup error: \ufffd" in diagnostic
        assert not session.captured_output._worker_threads
    else:
        assert "Captured stderr:\n<not captured>" in diagnostic


def test_startup_reports_ownership_handshake_failure(startup_session):
    session, clock = startup_session
    session._adapter_tracker = Mock()
    session._adapter_tracker.check.side_effect = RuntimeError("invalid ownership token")

    with pytest.raises(RuntimeError, match="invalid ownership token") as error:
        session.wait_for_adapter_socket()

    assert clock.now == 0
    assert "startup failed" in str(error.value)


def test_adapter_tracker_waits_for_zombie_leaders_remaining_threads():
    process = Mock(spec=psutil.Process)
    process.is_running.return_value = True
    process.status.return_value = psutil.STATUS_ZOMBIE
    process.num_threads.side_effect = [3, 2, 1]

    assert comms.AdapterTracker._is_running(process)
    assert comms.AdapterTracker._is_running(process)
    assert not comms.AdapterTracker._is_running(process)


def test_adapter_tracker_handles_exit_during_zombie_thread_check():
    process = Mock(spec=psutil.Process)
    process.is_running.return_value = True
    process.status.return_value = psutil.STATUS_ZOMBIE
    process.num_threads.side_effect = psutil.NoSuchProcess(1234)

    assert not comms.AdapterTracker._is_running(process)


@pytest.fixture
def teardown_session(startup_session, monkeypatch):
    session, clock = startup_session
    session.adapter = None
    session.debuggee = None
    session.timeline = Mock(is_frozen=False)
    session.expected_exit_code = 0
    session.wait_for_exit = Mock()
    session.disconnect = Mock()
    session.backchannel = Mock()

    process = Mock(spec=psutil.Process, pid=1234)
    process.is_running.return_value = True
    process.status.return_value = psutil.STATUS_RUNNING
    process.wait.return_value = 0

    def kill():
        process.is_running.side_effect = None
        process.is_running.return_value = False

    process.kill.side_effect = kill
    tracker = comms.AdapterTracker.__new__(comms.AdapterTracker)
    tracker.session = session
    tracker._lock = threading.Lock()
    tracker._closed = False
    tracker._connections = set()
    tracker._processes = [process]
    tracker._listener = Mock()
    session._adapter_tracker = tracker
    monkeypatch.setattr(comms, "time", clock)
    monkeypatch.setattr(comms.watchdog, "unregister_spawn", Mock())
    return session, clock, process


@pytest.mark.parametrize(
    "status_error",
    [psutil.TimeoutExpired(0, pid=1234), psutil.AccessDenied(1234)],
    ids=["unreaped-zombie", "access-denied"],
)
def test_adapter_tracker_distinguishes_unavailable_exit_status_from_errors(
    teardown_session, monkeypatch, status_error
):
    session, _, process = teardown_session
    process.status.return_value = psutil.STATUS_ZOMBIE
    process.num_threads.return_value = 1
    process.wait.side_effect = status_error
    info = Mock()
    error = Mock()
    monkeypatch.setattr(comms.log, "info", info)
    monkeypatch.setattr(comms.log, "swallow_exception", error)

    session._adapter_tracker.close()

    process.wait.assert_called_once_with(timeout=0)
    process.kill.assert_not_called()
    assert not session._adapter_tracker.processes
    comms.watchdog.unregister_spawn.assert_called_once_with(1234, session.adapter_id)
    if isinstance(status_error, psutil.TimeoutExpired):
        error.assert_not_called()
        info.assert_any_call(
            "Owned {0} with PID={1} has exited; exit status is unavailable.",
            session.adapter_id,
            1234,
        )
    else:
        error.assert_called_once_with(
            "Could not read exit status for owned {0} with PID={1}:",
            session.adapter_id,
            1234,
        )


def test_teardown_waits_for_exit_before_delayed_endpoint_cleanup(teardown_session):
    session, clock, process = teardown_session
    sleep = clock.sleep
    published = False

    def publish_and_exit(duration):
        nonlocal published
        sleep(duration)
        if not published:
            session.adapter_endpoints.write("{}")
            published = True
        else:
            session.adapter_endpoints.remove()
            process.is_running.return_value = False

    clock.sleep = publish_and_exit
    assert not session.adapter_endpoints.check()
    session.__exit__(None, None, None)

    assert published
    assert not session.adapter_endpoints.check()
    assert not session._adapter_tracker.processes
    process.kill.assert_not_called()
    assert session.backchannel is None


def test_adapter_tracker_wait_uses_one_deadline_for_all_processes(teardown_session):
    session, clock, process = teardown_session
    other = Mock(spec=psutil.Process, pid=5678)
    other.is_running.return_value = True
    other.status.return_value = psutil.STATUS_RUNNING
    session._adapter_tracker._processes.append(other)
    process.is_running.side_effect = lambda: clock.now < 0.2

    with pytest.raises(RuntimeError, match=r"after 0.25s.*PIDs: \[5678\]"):
        session._adapter_tracker.wait(timeout=0.25)

    assert clock.now == pytest.approx(0.25)
    process.kill.assert_not_called()
    other.kill.assert_not_called()


@pytest.mark.parametrize("published", [False, True], ids=["missing", "published"])
def test_teardown_timeout_forces_cleanup_and_reports_failure(
    teardown_session, published
):
    session, clock, process = teardown_session
    if published:
        session.adapter_endpoints.write("{}")
    backchannel = session.backchannel

    with pytest.raises(RuntimeError, match="Timed out after 30s") as error:
        session.__exit__(None, None, None)

    assert clock.now == pytest.approx(30)
    diagnostic = str(error.value)
    assert "PIDs: [1234]" in diagnostic
    assert session.adapter_endpoints.strpath in diagnostic
    assert f"Endpoints file exists: {published}" in diagnostic
    assert session.log_dir.strpath in diagnostic
    process.kill.assert_called_once_with()
    assert not session._adapter_tracker.processes
    backchannel.close.assert_called_once_with()
    assert session.backchannel is None


def test_teardown_reports_endpoints_left_after_process_exit(teardown_session):
    session, _, process = teardown_session
    session.adapter_endpoints.write("{}")
    process.is_running.return_value = False

    with pytest.raises(RuntimeError, match="Endpoints file remains after adapter"):
        session.__exit__(None, None, None)

    assert session.adapter_endpoints.check()
    process.kill.assert_not_called()
    assert session.backchannel is None


def test_teardown_preserves_adapters_for_reattachment(teardown_session):
    session, clock, process = teardown_session
    session.expected_exit_code = None
    session.adapter_endpoints.write("{}")
    session._adapter_tracker.wait = Mock()

    session.__exit__(None, None, None)

    session.wait_for_exit.assert_not_called()
    session._adapter_tracker.wait.assert_not_called()
    process.kill.assert_not_called()
    assert process.is_running()
    assert session.adapter_endpoints.check()
    assert clock.now == 0


@pytest.mark.parametrize(
    "status_error",
    [None, psutil.NoSuchProcess(1234)],
    ids=["status", "status-unavailable"],
)
def test_exceptional_teardown_does_not_wait_or_mask_original_error(
    teardown_session, status_error
):
    session, clock, process = teardown_session
    session.adapter_endpoints.write("{}")
    session._adapter_tracker.wait = Mock()
    process.wait.side_effect = status_error
    original = ValueError("original test failure")

    with pytest.raises(ValueError) as error:
        with session:
            raise original

    assert error.value is original
    session._adapter_tracker.wait.assert_not_called()
    process.kill.assert_called_once_with()
    assert clock.now == 0
    assert session.backchannel is None


def test_adapter_tracker_rejects_untrusted_process_registration(startup_session):
    session, _ = startup_session
    tracker = comms.AdapterTracker(session)
    try:
        owner = json.loads(tracker.endpoint)
        with sockets.create_client() as sock:
            sock.connect(("127.0.0.1", owner["port"]))
            stream = messaging.JsonIOStream.from_socket(sock)
            sock.settimeout(1)
            try:
                stream.write_json({"pid": os.getpid(), "token": "wrong-token"})
                with pytest.raises(messaging.NoMoreMessages):
                    stream.read_json()
            finally:
                stream.close()
        with pytest.raises(RuntimeError, match="Invalid adapter ownership message"):
            tracker.check()
        assert not tracker.processes
    finally:
        tracker.close()


@pytest.mark.timeout(20)
@pytest.mark.parametrize("ack_delay", [None, 5.7], ids=["missing", "slow"])
def test_adapter_ownership_acknowledgment(monkeypatch, daemon, ack_delay):
    from debugpy.adapter import __main__ as adapter_main

    if ack_delay is None:
        monkeypatch.setattr(adapter_main, "_TEST_ADAPTER_ACK_TIMEOUT", 0.5)

    release = threading.Event()
    with sockets.create_server("127.0.0.1") as listener:
        _, port = sockets.get_address(listener)
        monkeypatch.setenv(
            "DEBUGPY_TEST_ADAPTER_OWNER",
            json.dumps({"port": port, "token": "test-token"}),
        )

        def handle_registration():
            sock, _ = listener.accept()
            stream = messaging.JsonIOStream.from_socket(sock)
            sock.settimeout(1)
            try:
                assert stream.read_json() == {"pid": os.getpid(), "token": "test-token"}
                if ack_delay is None:
                    assert release.wait(timeout=8)
                elif not release.wait(timeout=ack_delay):
                    stream.write_json({"pid": os.getpid()})
            finally:
                stream.close()

        thread = daemon(handle_registration)
        try:
            if ack_delay is None:
                with pytest.raises(messaging.NoMoreMessages, match="timed out"):
                    adapter_main._report_test_adapter()
            else:
                adapter_main._report_test_adapter()
        finally:
            release.set()
            thread.join(timeout=2)


@pytest.mark.timeout(10)
@pytest.mark.parametrize("handoff", ["acknowledged", "unacknowledged", "direct"])
def test_adapter_startup_environment_logging_runs_before_serving(
    monkeypatch, tmp_path, daemon, handoff
):
    from debugpy import adapter
    from debugpy.adapter import __main__ as adapter_main, clients, servers, sessions
    from debugpy.common import log

    events = []
    endpoints_file = tmp_path / "adapter_endpoints"
    received = {}
    received_event = threading.Event()
    for_server = handoff != "direct"

    def run_adapter(for_server_port):
        monkeypatch.delenv("DEBUGPY_TEST_ADAPTER_OWNER", raising=False)
        monkeypatch.setenv("DEBUGPY_ADAPTER_ENDPOINTS", str(endpoints_file))
        if for_server:
            monkeypatch.setattr(
                adapter_main,
                "_detach_stdio",
                lambda *, keep_stderr=False: events.append(
                    ("detach_stdio", keep_stderr)
                ),
            )
            if os.name == "posix":
                monkeypatch.setattr(os, "getsid", lambda pid: pid)
                monkeypatch.setattr(os, "fork", lambda: 0)
        monkeypatch.setattr(log, "to_file", lambda **kwargs: events.append("to_file"))

        def fake_describe_environment(header, *, package_description=None):
            assert not received_event.is_set()
            assert not endpoints_file.exists()
            events.append(("describe_environment", header, package_description))

        monkeypatch.setattr(log, "describe_environment", fake_describe_environment)
        monkeypatch.setattr(adapter, "access_token", adapter.access_token)
        monkeypatch.setattr(servers, "access_token", servers.access_token)

        def fake_clients_serve(host, port):
            events.append("clients.serve")
            return ("127.0.0.1", 50001)

        def fake_servers_serve(host):
            events.append("servers.serve")
            return ("127.0.0.1", 50002)

        monkeypatch.setattr(clients, "serve", fake_clients_serve)
        monkeypatch.setattr(servers, "serve", fake_servers_serve)
        monkeypatch.setattr(servers, "wait_until_disconnected", lambda: None)
        monkeypatch.setattr(sessions, "wait_until_ended", lambda: None)
        monkeypatch.setattr(adapter_main.atexit, "register", lambda fn: None)

        args = SimpleNamespace(
            for_server=for_server_port,
            host="127.0.0.1",
            port=0,
            server_access_token=None,
            log_dir=None,
            log_stderr=False,
        )
        adapter_main.main(args)

    if for_server:
        with sockets.create_server("127.0.0.1") as listener:
            _, for_server_port = sockets.get_address(listener)

            def accept_endpoints():
                sock, _ = listener.accept()
                try:
                    sock.settimeout(5)
                    chunks = []
                    while chunk := sock.recv(4096):
                        chunks.append(chunk)
                    received["payload"] = json.loads(b"".join(chunks).decode("utf-8"))
                    assert not endpoints_file.exists()
                    events.append("sent_endpoints")
                    if handoff == "acknowledged":
                        sock.sendall(b"\x06")
                finally:
                    sockets.close_socket(sock)
                    received_event.set()

            thread = daemon(accept_endpoints)
            try:
                if handoff == "unacknowledged":
                    with pytest.raises(RuntimeError, match="did not acknowledge"):
                        run_adapter(for_server_port)
                    assert not endpoints_file.exists()
                else:
                    run_adapter(for_server_port)
                    assert endpoints_file.exists()
            finally:
                thread.join(timeout=2)

        assert received["payload"] == {
            "client": {"host": "127.0.0.1", "port": 50001},
            "server": {"host": "127.0.0.1", "port": 50002},
        }
        assert events == [
            ("detach_stdio", False),
            "to_file",
            ("describe_environment", "debugpy.adapter startup environment:", ""),
            "clients.serve",
            "servers.serve",
            "sent_endpoints",
        ]
    else:
        run_adapter(None)
        assert events == [
            "to_file",
            ("describe_environment", "debugpy.adapter startup environment:", None),
            "clients.serve",
        ]


@pytest.mark.parametrize(
    ("keep_stderr", "devnull_fd", "expected_closed", "expected_ops"),
    [
        pytest.param(
            False,
            7,
            ["stdin", "stdout", "stderr"],
            [("dup2", 7, 0), ("dup2", 7, 1), ("dup2", 7, 2), ("close", 7)],
            id="detach-all",
        ),
        pytest.param(
            True,
            7,
            ["stdin", "stdout"],
            [("dup2", 7, 0), ("dup2", 7, 1), ("close", 7)],
            id="keep-stderr",
        ),
        pytest.param(
            False,
            0,
            ["stdin", "stdout", "stderr"],
            [("set_inheritable", 0, True), ("dup2", 0, 1), ("dup2", 0, 2)],
            id="devnull-reuses-fd0",
        ),
        pytest.param(
            False,
            2,
            ["stdin", "stdout", "stderr"],
            [("dup2", 2, 0), ("dup2", 2, 1), ("set_inheritable", 2, True)],
            id="devnull-reuses-fd2",
        ),
        pytest.param(
            True,
            2,
            ["stdin", "stdout"],
            [("dup2", 2, 0), ("dup2", 2, 1), ("close", 2)],
            id="keep-stderr-devnull-reuses-fd2",
        ),
    ],
)
def test_detach_stdio_redirects_posix_fds(
    monkeypatch, keep_stderr, devnull_fd, expected_closed, expected_ops
):
    from debugpy.adapter import __main__ as adapter_main

    closed = []
    ops = []

    def make_stream(name):
        return SimpleNamespace(close=lambda: closed.append(name))

    fake_sys = SimpleNamespace(
        stdin=make_stream("stdin"),
        stdout=make_stream("stdout"),
        stderr=make_stream("stderr"),
    )
    fake_os = SimpleNamespace(
        name="posix",
        devnull="/dev/null",
        O_RDWR=os.O_RDWR,
        open=lambda path, flags: (ops.append(("open", path, flags)), devnull_fd)[1],
        dup2=lambda src, dst: ops.append(("dup2", src, dst)),
        set_inheritable=lambda fd, inheritable: ops.append(
            ("set_inheritable", fd, inheritable)
        ),
        close=lambda fd: ops.append(("close", fd)),
    )
    monkeypatch.setattr(adapter_main, "sys", fake_sys)
    monkeypatch.setattr(adapter_main, "os", fake_os)

    adapter_main._detach_stdio(keep_stderr=keep_stderr)

    assert closed == expected_closed
    assert ops == [("open", "/dev/null", os.O_RDWR), *expected_ops]


def test_detach_stdio_tolerates_close_errors_and_skips_fds_on_nt(monkeypatch):
    from debugpy.adapter import __main__ as adapter_main

    ops = []
    monkeypatch.setattr(
        adapter_main,
        "sys",
        SimpleNamespace(
            stdin=None,
            stdout=SimpleNamespace(close=Mock(side_effect=BrokenPipeError())),
            stderr=SimpleNamespace(close=Mock(side_effect=ValueError("closed"))),
        ),
    )
    monkeypatch.setattr(
        adapter_main,
        "os",
        SimpleNamespace(
            name="posix",
            devnull="/dev/null",
            O_RDWR=os.O_RDWR,
            open=lambda path, flags: 9,
            dup2=lambda src, dst: ops.append(("dup2", src, dst)),
            close=lambda fd: ops.append(("close", fd)),
        ),
    )

    adapter_main._detach_stdio(keep_stderr=False)
    assert ops == [("dup2", 9, 0), ("dup2", 9, 1), ("dup2", 9, 2), ("close", 9)]

    open_mock = Mock(side_effect=AssertionError("os.open should not run on nt"))
    closed = []
    monkeypatch.setattr(
        adapter_main,
        "sys",
        SimpleNamespace(
            stdin=SimpleNamespace(close=lambda: closed.append(0)),
            stdout=SimpleNamespace(close=lambda: closed.append(1)),
            stderr=SimpleNamespace(close=lambda: closed.append(2)),
        ),
    )
    monkeypatch.setattr(
        adapter_main,
        "os",
        SimpleNamespace(
            name="nt",
            devnull="nul",
            O_RDWR=os.O_RDWR,
            open=open_mock,
        ),
    )

    adapter_main._detach_stdio(keep_stderr=False)
    assert closed == [0, 1, 2]
    open_mock.assert_not_called()
