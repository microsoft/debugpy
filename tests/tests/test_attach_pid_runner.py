import builtins
import contextlib
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from debugpy.common import messaging
from tests.debug import comms, runners


def test_attach_pid_runner_skips_native_macos_injection(monkeypatch):
    monkeypatch.setattr(runners.sys, "platform", "darwin")
    monkeypatch.delattr(runners.sys, "remote_exec", raising=False)

    with pytest.raises(pytest.skip.Exception, match="macOS with Python 3.14"):
        with runners.attach_pid(None, None):
            pass


def test_attach_pid_runner_allows_remote_exec_on_macos(monkeypatch):
    monkeypatch.setattr(runners.sys, "platform", "darwin")
    monkeypatch.setattr(runners.sys, "remote_exec", object(), raising=False)

    assert runners.attach_pid_available()


def test_attach_pid_runner_allows_remote_exec_without_windows_dlls(monkeypatch):
    windows = SimpleNamespace(
        _get_attach_dll=Mock(side_effect=RuntimeError("Missing attach DLL")),
        is_python_64bit=Mock(return_value=True),
    )
    monkeypatch.setitem(
        runners.sys.modules, "debugpy.server.injection.windows", windows
    )
    monkeypatch.setattr(runners.sys, "platform", "win32")
    monkeypatch.setattr(runners.sys, "remote_exec", object(), raising=False)
    monkeypatch.delenv("DEBUGPY_USE_INJECTION", raising=False)

    assert runners.attach_pid_available()
    windows.is_python_64bit.assert_not_called()
    windows._get_attach_dll.assert_not_called()

    monkeypatch.setenv("DEBUGPY_USE_INJECTION", "1")
    assert not runners.attach_pid_available()
    windows.is_python_64bit.assert_called_once_with()
    windows._get_attach_dll.assert_called_once_with(True)


@pytest.mark.parametrize("startup", ["ready", "exited", "timeout", "no-wait"])
def test_attach_pid_runner_waits_for_debuggee_setup(monkeypatch, tmpdir, startup):
    monkeypatch.setattr(runners, "attach_pid_available", lambda: True)
    ready = tmpdir / "attach_pid_ready"
    release = tmpdir / "attach_pid_release"
    target = SimpleNamespace(
        code="debuggee.setup()", configure=Mock(), cli=Mock(return_value=[])
    )
    session = SimpleNamespace(
        config={},
        tmpdir=tmpdir,
        scratchpad={},
        debuggee=Mock(pid=12345),
        spawn_debuggee=Mock(),
        spawn_adapter=Mock(),
        expect_server_socket=Mock(),
        request_attach=Mock(side_effect=contextlib.nullcontext),
    )
    session.spawn_debuggee.env = {}
    session.debuggee.poll.return_value = 23 if startup == "exited" else None
    clock = SimpleNamespace(now=0, ready=False)
    clock.monotonic = lambda: clock.now

    def finish_setup(duration):
        clock.now += duration
        if startup == "ready":
            ready.ensure(file=True)
            clock.ready = True

    clock.sleep = finish_setup
    monkeypatch.setattr(runners, "time", clock, raising=False)

    def spawn_adapter():
        assert clock.ready == (startup == "ready")

    session.spawn_adapter.side_effect = spawn_adapter

    if startup in ("exited", "timeout"):
        message = "exited with code 23" if startup == "exited" else "Timed out waiting"
        with pytest.raises(RuntimeError, match=message):
            with runners.attach_pid(session, target):
                pytest.fail("Attach started before debuggee setup")
        session.spawn_adapter.assert_not_called()
        session.request_attach.assert_not_called()
        assert not session.scratchpad
        assert not release.exists()
    else:
        with runners.attach_pid(session, target, wait=startup != "no-wait"):
            session.spawn_adapter.assert_called_once_with()
        if startup == "ready":
            assert release.check(file=True)
            assert session.scratchpad == {}
        else:
            assert session.spawn_debuggee.call_args.kwargs["setup"] is None
            assert clock.now == 0
            assert not release.exists()


@pytest.mark.parametrize("wait", [True, False])
def test_attach_pid_runner_publishes_explicit_readiness(tmpdir, monkeypatch, wait):
    captured = {}
    monkeypatch.setattr(runners, "attach_pid_available", lambda: True)
    monkeypatch.setattr(runners, "_attach_common_config", lambda *args: None)

    def spawn_debuggee(args, cwd, setup):
        captured["setup"] = setup
        if setup is not None:
            ready.ensure(file=True)

    spawn_debuggee.env = {}
    ready = tmpdir / "attach_pid_ready"
    release = tmpdir / "attach_pid_release"

    def spawn_adapter():
        if wait:
            assert ready.check(file=True)

    session = SimpleNamespace(
        config={},
        tmpdir=tmpdir,
        debuggee=SimpleNamespace(pid=1234, poll=lambda: None),
        spawn_debuggee=spawn_debuggee,
        spawn_adapter=spawn_adapter,
        expect_server_socket=lambda: None,
        request_attach=contextlib.nullcontext,
        scratchpad={},
    )
    target = SimpleNamespace(cli=lambda env: [])

    with runners.attach_pid(session, target, wait=wait):
        assert not release.exists()

    if wait:
        # Keep the current-base import gate as well as explicit setup readiness.
        assert "sys.modules" in captured["setup"]
        assert ready.check(file=True)
        assert release.check(file=True)
    else:
        assert captured["setup"] is None
        assert not ready.exists()
        assert not release.exists()
    assert session.scratchpad == {}


@pytest.mark.parametrize("failure", [None, "attach", "configuration"])
def test_attach_pid_runner_releases_only_after_configuration(
    tmpdir, monkeypatch, failure
):
    monkeypatch.setattr(runners, "attach_pid_available", lambda: True)
    release = tmpdir / "attach_pid_release"
    waiting = threading.Event()
    resume = threading.Event()
    configured = threading.Event()
    setup_future = None

    def wait_for_release(duration):
        waiting.set()
        assert resume.wait(5)

    def import_setup_module(name, *args, **kwargs):
        if name == "time":
            return SimpleNamespace(sleep=wait_for_release)
        return builtins.__import__(name, *args, **kwargs)

    # Control only the injected setup's polling, not other threads' sleeps.
    setup_builtins = dict(vars(builtins), __import__=import_setup_module)

    def spawn_debuggee(args, cwd, setup):
        nonlocal setup_future
        setup_future = executor.submit(exec, setup, {"__builtins__": setup_builtins})
        assert waiting.wait(5)

    spawn_debuggee.env = {}

    @contextlib.contextmanager
    def request_attach():
        assert not release.exists()
        if failure == "attach":
            raise RuntimeError("attach failed")
        yield
        assert not release.exists()
        if failure == "configuration":
            raise RuntimeError("configuration failed")
        configured.set()

    session = SimpleNamespace(
        config={},
        tmpdir=tmpdir,
        scratchpad={},
        debuggee=SimpleNamespace(pid=12345, poll=lambda: None),
        spawn_debuggee=spawn_debuggee,
        spawn_adapter=Mock(),
        expect_server_socket=Mock(),
        request_attach=request_attach,
    )
    target = SimpleNamespace(
        code="debuggee.setup()", configure=Mock(), cli=Mock(return_value=[])
    )

    with ThreadPoolExecutor(max_workers=1) as executor:
        try:
            expected_error = (
                pytest.raises(RuntimeError, match=f"{failure} failed")
                if failure is not None
                else contextlib.nullcontext()
            )
            with expected_error:
                with runners.attach_pid(session, target):
                    assert not release.exists()
                    assert setup_future is not None
                    assert not setup_future.done()

            assert configured.is_set() == (failure is None)
            assert release.exists() == (failure is None)
            assert session.scratchpad == {}
        finally:
            release.ensure(file=True)
            resume.set()
            assert setup_future is not None
            setup_future.result(timeout=5)


@pytest.mark.parametrize(
    ("wait", "evaluation_error"), [(False, False), (True, False), (True, True)]
)
def test_attach_pid_runner_preserves_existing_pid(
    tmpdir, monkeypatch, wait, evaluation_error
):
    monkeypatch.setattr(runners, "attach_pid_available", lambda: True)
    session = SimpleNamespace(
        config={},
        tmpdir=tmpdir,
        spawn_debuggee=Mock(),
        spawn_adapter=Mock(),
        expect_server_socket=Mock(),
        request_attach=contextlib.nullcontext,
        request=Mock(
            side_effect=(
                messaging.MessageHandlingError("evaluate failed")
                if evaluation_error
                else None
            )
        ),
    )
    session.scratchpad = comms.ScratchPad(session)
    expected_error = (
        pytest.raises(messaging.MessageHandlingError, match="evaluate failed")
        if evaluation_error
        else contextlib.nullcontext()
    )
    with expected_error:
        with runners.attach_pid(session, 12345, wait=wait):
            pass

    session.spawn_debuggee.assert_not_called()
    assert session.config["processId"] == 12345
    assert not (tmpdir / "attach_pid_release").exists()
    if wait:
        session.request.assert_called_once_with(
            "evaluate",
            {
                "context": "repl",
                "expression": "sys.modules['debuggee'].scratchpad['_attach_pid'] = True",
            },
        )
    else:
        session.request.assert_not_called()
