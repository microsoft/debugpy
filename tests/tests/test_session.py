# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os

import pytest

import debugpy
from debugpy.common import messaging, util
from tests.debug import config as debug_config
from tests.debug import runners, targets
from tests.debug import session as debug_session
from tests.debug.session import DEBUGGEE_PYTHONPATH, Session
from tests.patterns import some
from tests.timeline import Event, Timeline


CLIENT = {"host": "127.0.0.1", "port": 5678, "internal": False}
SERVER = {"host": "127.0.0.1", "port": 5679, "internal": True}


@pytest.fixture
def socket_session():
    session = Session.__new__(Session)
    session.id = 1
    session.config = {"subProcessId": 123}
    session.start_command = "attach"
    session.expected_adapter_sockets = {
        "client": {"host": some.str, "port": CLIENT["port"], "internal": False}
    }
    session.expect_server_socket(SERVER["port"])
    session.timeline = Timeline("socket-inventory")
    try:
        yield session
    finally:
        session.timeline.finalize()
        session.timeline.observe_all(Event("debugpySockets") | Event("terminated"))
        session.timeline.close()


def sockets_event(sockets, seq=1):
    event = messaging.Event(None, seq, "debugpySockets", None)
    event.body = messaging.MessageDict(
        event,
        {"sockets": [messaging.MessageDict(event, socket) for socket in sockets]},
    )
    return event


@pytest.mark.parametrize(
    "sockets,error",
    [
        pytest.param([CLIENT, SERVER], None, id="valid"),
        pytest.param([CLIENT], "Expected server socket", id="missing-server"),
        pytest.param([SERVER], "Expected client socket", id="missing-client"),
        pytest.param(
            [CLIENT, dict(SERVER, port=5680)],
            "Expected server socket",
            id="wrong-server-port",
        ),
        pytest.param(
            [SERVER, dict(CLIENT, port=5680)],
            "Expected client socket",
            id="wrong-client-port",
        ),
        pytest.param(
            [CLIENT, dict(SERVER, internal=False)],
            "Expected server socket",
            id="wrong-role",
        ),
        pytest.param(
            [CLIENT, SERVER, dict(SERVER, port=5680)],
            "Unexpected sockets",
            id="extra",
        ),
        pytest.param(
            [CLIENT, SERVER, SERVER], "Unexpected sockets", id="duplicate"
        ),
    ],
)
def test_debugpy_sockets_inventory(socket_session, sockets, error):
    event = sockets_event(sockets)
    if error is None:
        socket_session._process_event(event)
    else:
        with pytest.raises(AssertionError, match=error):
            socket_session._process_event(event)


def test_debugpy_sockets_inventory_after_termination(socket_session):
    event = messaging.Event(None, 1, "terminated", None)
    event.body = messaging.MessageDict(event)
    socket_session._process_event(event)
    socket_session._process_event(sockets_event([CLIENT], seq=2))


def _make_env_session():
    session = Session.__new__(Session)
    session.id = 1
    session.backchannel = None
    session._init_log_dir = lambda: False
    session.config = debug_config.DebugConfig()
    session.expect_server_socket = lambda *args, **kwargs: None
    session._request_start = lambda command: command
    return session


@pytest.mark.parametrize(
    "console,expected_target",
    [
        pytest.param("internalConsole", "adapter", id="internalConsole"),
        pytest.param("integratedTerminal", "debuggee", id="integratedTerminal"),
        pytest.param("externalTerminal", "debuggee", id="externalTerminal"),
        pytest.param(None, "debuggee", id="default-console"),
    ],
)
def test_launch_runner_routes_module_pythonpath_without_mutating_config(
    tmp_path, console, expected_target
):
    module_file = tmp_path / "sample_mod.py"
    module_file.write_text("x = 1\n", encoding="utf-8")

    session = _make_env_session()
    session.spawn_adapter = lambda *args, **kwargs: None
    session.spawn_adapter.env = util.Env()
    session.spawn_debuggee = lambda *args, **kwargs: None
    session.spawn_debuggee.env = util.Env()
    session.request_launch = lambda: "started"

    result = runners.launch(session, targets.Module(str(module_file)), console=console)

    assert result == "started"
    assert "env" not in session.config
    if expected_target == "adapter":
        assert session.spawn_adapter.env["PYTHONPATH"] == str(tmp_path)
        assert "PYTHONPATH" not in session.spawn_debuggee.env
    else:
        assert session.spawn_debuggee.env["PYTHONPATH"] == str(tmp_path)
        assert "PYTHONPATH" not in session.spawn_adapter.env


def test_debugpy_source_pythonpath_excludes_site_and_stdlib(tmp_path, monkeypatch):
    source_root = tmp_path / "checkout" / "src"
    site_root = tmp_path / "venv" / "site-packages"
    dist_root = tmp_path / "venv" / "dist-packages"
    purelib_root = tmp_path / "custom_purelib"

    monkeypatch.setattr(debug_session.site, "getsitepackages", lambda: [])
    monkeypatch.setattr(debug_session.site, "getusersitepackages", lambda: "")
    monkeypatch.setattr(
        debug_session.sysconfig,
        "get_path",
        lambda key: str(purelib_root) if key == "purelib" else None,
    )

    monkeypatch.setattr(
        debugpy, "__file__", str(source_root / "debugpy" / "__init__.py")
    )
    assert debug_session._debugpy_source_pythonpath() == str(source_root)

    for excluded_root in (site_root, dist_root, purelib_root):
        monkeypatch.setattr(
            debugpy, "__file__", str(excluded_root / "debugpy" / "__init__.py")
        )
        assert debug_session._debugpy_source_pythonpath() is None

    monkeypatch.setattr(debugpy, "__file__", None)
    assert debug_session._debugpy_source_pythonpath() is None


def test_make_env_preserves_and_resolves_debugpy_source_pythonpath(
    tmp_path, monkeypatch
):
    source_root = str(tmp_path / "src")
    module_dir = str(tmp_path / "mod")
    session = _make_env_session()

    monkeypatch.setattr(
        debug_session, "_debugpy_source_pythonpath", lambda: source_root
    )

    monkeypatch.delenv("PYTHONPATH", raising=False)
    env = session._make_env({"PYTHONPATH": module_dir}, codecov=False)
    assert env["PYTHONPATH"].split(os.path.pathsep) == [
        DEBUGGEE_PYTHONPATH.strpath,
        module_dir,
        source_root,
    ]

    monkeypatch.setenv("PYTHONPATH", source_root)
    env = session._make_env({"PYTHONPATH": module_dir}, codecov=False)
    assert env["PYTHONPATH"].split(os.path.pathsep) == [
        DEBUGGEE_PYTHONPATH.strpath,
        module_dir,
        source_root,
    ]

    monkeypatch.setenv("PYTHONPATH", "src")
    env = session._make_env({"PYTHONPATH": module_dir}, codecov=False)
    assert env["PYTHONPATH"].split(os.path.pathsep) == [
        DEBUGGEE_PYTHONPATH.strpath,
        module_dir,
        "src",
        source_root,
    ]

    monkeypatch.setattr(debug_session, "_debugpy_source_pythonpath", lambda: None)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    env = session._make_env({"PYTHONPATH": module_dir}, codecov=False)
    assert env["PYTHONPATH"].split(os.path.pathsep) == [
        DEBUGGEE_PYTHONPATH.strpath,
        module_dir,
    ]


def test_request_launch_adjusts_explicit_config_pythonpath(tmp_path, monkeypatch):
    source_root = str(tmp_path / "src")
    user_dir = str(tmp_path / "user")

    monkeypatch.setattr(
        debug_session, "_debugpy_source_pythonpath", lambda: source_root
    )
    session = _make_env_session()
    session.config.env["PYTHONPATH"] = user_dir
    assert session.request_launch() == "launch"
    assert session.config.env["PYTHONPATH"].split(os.path.pathsep) == [
        DEBUGGEE_PYTHONPATH.strpath,
        user_dir,
        source_root,
    ]

    session = _make_env_session()
    session.config.env["PYTHONPATH"] = source_root
    session.request_launch()
    assert session.config.env["PYTHONPATH"].split(os.path.pathsep) == [
        DEBUGGEE_PYTHONPATH.strpath,
        source_root,
    ]

    session = _make_env_session()
    session.config.env["PYTHONPATH"] = None
    session.request_launch()
    assert session.config.env["PYTHONPATH"] is None

    monkeypatch.setattr(debug_session, "_debugpy_source_pythonpath", lambda: None)
    session = _make_env_session()
    session.config.env["PYTHONPATH"] = ""
    session.request_launch()
    assert session.config.env["PYTHONPATH"] == DEBUGGEE_PYTHONPATH.strpath

    monkeypatch.setattr(
        debug_session, "_debugpy_source_pythonpath", lambda: source_root
    )
    monkeypatch.setattr(debug_session.sys, "platform", "win32")
    session = _make_env_session()
    session.config.env["pythonpath"] = user_dir
    session.request_launch()
    assert session.config.env["pythonpath"].split(os.path.pathsep) == [
        DEBUGGEE_PYTHONPATH.strpath,
        user_dir,
        source_root,
    ]

    session = _make_env_session()
    session.config.env["PYTHONPATH"] = user_dir
    session.config.env["pythonpath"] = source_root
    session.request_launch()
    assert session.config.env["PYTHONPATH"] == user_dir
    assert session.config.env["pythonpath"] == source_root
