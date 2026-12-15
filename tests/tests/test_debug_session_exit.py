# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import io
from types import SimpleNamespace
from unittest.mock import Mock

import psutil
import pytest

from debugpy.common import json, messaging
from tests import watchdog
from tests.debug.session import Session
from tests.patterns import some


@pytest.fixture
def session_exit(monkeypatch):
    session = Session.__new__(Session)
    session.id = 1
    session.debuggee = None
    session.debuggee_is_launcher = False
    session.exit_code = 0
    session.expected_exit_code = 0
    session.exit_code_unavailable = None
    session.timeline = SimpleNamespace(freeze=Mock())
    session.wait_for_terminated = Mock()
    session.all_events = Mock(return_value=[{"exitCode": 0}])
    session.expect_realized = Mock()
    monkeypatch.setattr(watchdog, "unregister_spawn", Mock())
    return session


def test_wait_for_exit_requires_exit_event(session_exit):
    session_exit.exit_code = None
    session_exit.all_events.return_value = []
    with pytest.raises(AssertionError, match='exactly one "exited"'):
        session_exit.wait_for_exit()


@pytest.mark.parametrize(
    ("command", "launcher"), [("attach", False), ("launch", False), ("launch", True)]
)
def test_wait_for_exit_after_forced_termination(session_exit, command, launcher):
    session_exit.start_command = command
    session_exit.debuggee_is_launcher = launcher
    session_exit.exit_code = None
    session_exit.expected_exit_code = 1
    session_exit.all_events.return_value = []
    session_exit.debuggee = SimpleNamespace(
        pid=123,
        returncode=1,
        wait=Mock(side_effect=[psutil.TimeoutExpired(10), None]),
        kill=Mock(),
    )

    if command == "attach" or launcher:
        assert session_exit.wait_for_exit() is None
        assert session_exit.exit_code_unavailable == (
            "The attached debuggee was forcibly killed after an exit timeout."
            if command == "attach"
            else "The launcher supervisor was forcibly killed after an exit timeout."
        )
    else:
        with pytest.raises(AssertionError, match='exactly one "exited"'):
            session_exit.wait_for_exit()
        assert session_exit.exit_code_unavailable is None
    session_exit.debuggee.kill.assert_called_once_with()
    session_exit.debuggee.wait.assert_any_call(timeout=5)


@pytest.mark.parametrize(
    ("platform", "returncode", "arrival", "expected", "should_pass"),
    [
        ("win32", 15, "during_kill", some.int, True),
        ("win32", 15, "during_terminated", some.int, True),
        ("linux", -9, "during_terminated", some.int, True),
        ("linux", 247, "during_terminated", some.int, False),
        ("win32", 15, "during_terminated", 0, False),
    ],
)
def test_launcher_timeout_kill_with_late_dap_exit(
    monkeypatch, session_exit, platform, returncode, arrival, expected, should_pass
):
    monkeypatch.setattr("tests.debug.session.sys.platform", platform)
    if platform == "linux":
        monkeypatch.setattr("tests.debug.session.signal.SIGKILL", 9, raising=False)
    session_exit.start_command = "launch"
    session_exit.debuggee_is_launcher = True
    session_exit.exit_code = None
    session_exit.expected_exit_code = expected
    session_exit.all_events.return_value = []
    session_exit.observe = Mock()
    session_exit.timeline.record_event = Mock()

    def receive_exit():
        event = messaging.Event(
            None, 1, "exited", messaging.MessageDict(None, {"exitCode": 0})
        )
        session_exit._process_event(event)
        session_exit.all_events.return_value = [event]

    def kill():
        if arrival == "during_kill":
            receive_exit()
        session_exit.debuggee.returncode = returncode

    if arrival == "during_terminated":
        session_exit.wait_for_terminated.side_effect = receive_exit
    session_exit.debuggee = SimpleNamespace(
        pid=123,
        returncode=None,
        wait=Mock(side_effect=[psutil.TimeoutExpired(10), returncode]),
        kill=Mock(side_effect=kill),
    )

    if should_pass:
        assert session_exit.wait_for_exit() == 0
    else:
        with pytest.raises(AssertionError):
            session_exit.wait_for_exit()
    session_exit.debuggee.kill.assert_called_once_with()
    session_exit.debuggee.wait.assert_any_call(timeout=5)
    assert session_exit.exit_code == 0


def test_launcher_still_running_after_timeout_kill(session_exit):
    session_exit.start_command = "launch"
    session_exit.debuggee_is_launcher = True
    session_exit.expected_exit_code = some.int
    reap_timeout = psutil.TimeoutExpired(5)
    session_exit.debuggee = SimpleNamespace(
        pid=123,
        returncode=None,
        wait=Mock(side_effect=[psutil.TimeoutExpired(10), reap_timeout]),
        kill=Mock(),
    )

    with pytest.raises(psutil.TimeoutExpired) as exc:
        session_exit.wait_for_exit()

    assert exc.value is reap_timeout
    watchdog.unregister_spawn.assert_not_called()


def test_run_in_terminal_tracks_launcher_supervisor(session_exit):
    session_exit.spawn_debuggee = Mock()
    session_exit.spawn_debuggee.env = {}

    assert session_exit.run_in_terminal(["python", "launcher"], None, {}) == {}

    assert session_exit.debuggee_is_launcher
    session_exit.spawn_debuggee.assert_called_once_with(
        ["launcher"], None, exe="python"
    )


@pytest.mark.parametrize("unavailable", [None, "Entry point is not owned."])
def test_wait_for_exit_rejects_duplicate_exit_events(session_exit, unavailable):
    session_exit.exit_code_unavailable = unavailable
    session_exit.all_events.return_value *= 2
    with pytest.raises(AssertionError):
        session_exit.wait_for_exit()


@pytest.mark.parametrize("returncode", [0, 23])
def test_unavailable_exit_still_checks_process_status(session_exit, returncode):
    session_exit.exit_code = None
    session_exit.exit_code_unavailable = "Entry point is not owned."
    session_exit.all_events.return_value = []
    session_exit.debuggee = SimpleNamespace(pid=123, returncode=returncode, wait=Mock())
    if returncode == 0:
        assert session_exit.wait_for_exit() is None
    else:
        with pytest.raises(AssertionError):
            session_exit.wait_for_exit()


@pytest.mark.parametrize(
    ("platform", "returncode", "exit_code"),
    [
        ("win32", 0xFFFFFFFF, -1),
        ("win32", 0xC000013A, -1073741510),
        ("win32", -1073741510, -1073741510),
        ("linux", -2, 254),
        ("linux", 23, 23),
    ],
)
def test_wait_for_exit_normalizes_native_status(
    monkeypatch, session_exit, platform, returncode, exit_code
):
    monkeypatch.setattr("tests.debug.session.sys.platform", platform)
    session_exit.exit_code = session_exit.expected_exit_code = exit_code
    session_exit.all_events.return_value = [{"exitCode": exit_code}]
    session_exit.debuggee = SimpleNamespace(pid=123, returncode=returncode, wait=Mock())
    assert session_exit.wait_for_exit() == exit_code
    session_exit.expect_realized.assert_called_once()


# Remove after Python 3.10 support ends in debugpy 2 (python/cpython#105400).
@pytest.mark.parametrize(
    (
        "platform",
        "version_info",
        "is_launcher",
        "returncode",
        "exit_code",
        "expected_exit_code",
        "should_pass",
    ),
    [
        ("win32", (3, 10, 11), True, 0xC0000005, 0, 0, True),
        ("win32", (3, 10, 11), True, -1073741819, 42, 42, True),
        ("win32", (3, 10, 11), True, -1073741819, 0, some.int, True),
        ("win32", (3, 10, 11), True, -1073741819, 0, None, True),
        ("win32", (3, 11, 0), True, -1073741819, 0, 0, False),
        ("linux", (3, 10, 11), True, -1073741819, 0, 0, False),
        ("win32", (3, 10, 11), False, -1073741819, 0, 0, False),
        ("win32", (3, 10, 11), True, 1, 0, 0, False),
        ("win32", (3, 10, 11), True, -1073741819, 1, 0, False),
    ],
)
def test_launcher_teardown_access_violation_is_scoped_to_win32_py310(
    monkeypatch,
    session_exit,
    platform,
    version_info,
    is_launcher,
    returncode,
    exit_code,
    expected_exit_code,
    should_pass,
):
    monkeypatch.setattr("tests.debug.session.sys.platform", platform)
    monkeypatch.setattr("tests.debug.session.sys.version_info", version_info)
    session_exit.debuggee_is_launcher = is_launcher
    session_exit.exit_code = exit_code
    session_exit.expected_exit_code = expected_exit_code
    session_exit.all_events.return_value = [{"exitCode": exit_code}]
    session_exit.debuggee = SimpleNamespace(pid=123, returncode=returncode, wait=Mock())

    if should_pass:
        assert session_exit.wait_for_exit() == exit_code
    else:
        with pytest.raises(AssertionError):
            session_exit.wait_for_exit()


def test_launcher_teardown_access_violation_not_ignored_after_timeout_kill(
    monkeypatch, session_exit
):
    monkeypatch.setattr("tests.debug.session.sys.platform", "win32")
    monkeypatch.setattr("tests.debug.session.sys.version_info", (3, 10, 11))
    session_exit.start_command = "launch"
    session_exit.debuggee_is_launcher = True
    session_exit.exit_code = 0
    session_exit.expected_exit_code = 0
    session_exit.all_events.return_value = [{"exitCode": 0}]
    session_exit.debuggee = SimpleNamespace(
        pid=123,
        returncode=-1073741819,
        wait=Mock(side_effect=[psutil.TimeoutExpired(10), None]),
        kill=Mock(),
    )

    with pytest.raises(AssertionError):
        session_exit.wait_for_exit()


@pytest.mark.timeout(10)
@pytest.mark.parametrize("with_telemetry", [False, True])
@pytest.mark.parametrize("packet", [b"", b"ontent-Length: 2\r\n\r\n{}"])
def test_startup_disconnect_surfaces_without_global_timeout(
    packet, with_telemetry
):
    telemetry = b""
    if with_telemetry:
        for seq, output in enumerate(["ptvsd", "debugpy"], 1):
            body = json.dumps(
                {
                    "seq": seq,
                    "type": "event",
                    "event": "output",
                    "body": {
                        "category": "telemetry",
                        "output": output,
                        "data": {"packageVersion": "2"},
                    },
                }
            ).encode()
            telemetry += f"Content-Length: {len(body)}\r\n\r\n".encode() + body
    with Session() as session:
        session.expected_exit_code = None
        stream = messaging.JsonIOStream(
            io.BytesIO(telemetry + packet), io.BytesIO(), "failed adapter"
        )
        with pytest.raises(RuntimeError, match="disconnected during startup") as exc:
            session._start_channel(stream)
        assert exc.value.__cause__ is session.channel.disconnect_reason


@pytest.mark.timeout(10)
@pytest.mark.parametrize("ending", ["terminated", "disconnect"])
def test_wait_for_process_fails_fast_when_session_ends_without_process(ending):
    from tests import timeline

    session = Session.__new__(Session)
    session.start_request = SimpleNamespace(command="attach")
    session.timeline = timeline.Timeline()
    if ending == "terminated":
        session.timeline.record_event(
            messaging.Event(None, 1, "terminated", messaging.MessageDict(None, {}))
        )
    else:
        session.timeline.mark("disconnect")

    with pytest.raises(AssertionError, match="Expected 'process' event"):
        session.wait_for_process()


@pytest.mark.timeout(10)
def test_wait_for_process_prefers_process_before_terminated():
    from tests import timeline

    session = Session.__new__(Session)
    session.start_request = SimpleNamespace(command="attach")
    session.timeline = timeline.Timeline()
    session.timeline.record_event(
        messaging.Event(
            None,
            1,
            "process",
            messaging.MessageDict(
                None,
                {
                    "startMethod": "attach",
                    "name": "test.py",
                    "isLocalProcess": True,
                    "systemProcessId": 1234,
                },
            ),
        )
    )
    session.timeline.record_event(
        messaging.Event(None, 2, "terminated", messaging.MessageDict(None, {}))
    )

    session.wait_for_process()
    assert not session.timeline.is_frozen
