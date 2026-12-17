# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for debugpy.adapter client and server behavior.

These exercise the handler logic directly with lightweight stand-ins for the
session, channel, and request, so no real sockets or debuggee processes are
involved.
"""

from __future__ import annotations

import io
import contextlib
import os
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import psutil
import pytest

import debugpy
from debugpy import common
from debugpy.adapter import clients, components, launchers, servers, sessions
from debugpy.common import configuration, json, messaging
from debugpy.common import pid_attach


class _FakeSession(sessions.Session):
    """Context-managed session stub - message_handler locks the session."""

    def __init__(self):
        super().__init__()
        self.finalized = None
        self.id = 1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def finalize(self, why, terminate_debuggee=None):
        self.finalized = (why, terminate_debuggee)
        self.is_finalizing = True

    def notify_changed(self):
        pass

    def unlocked(self):
        return contextlib.nullcontext()


class _FakeChannel:
    def __init__(self):
        self.closed = False
        self.events = []

    def close(self):
        self.closed = True

    def delegate(self, request):
        return {}

    def propagate(self, event):
        pass

    def send_event(self, event, body):
        self.events.append((event, body))


class _FakeRequest:
    def __init__(self, arguments=None, command=None):
        self.arguments = arguments or {}
        self.command = command
        self.response = None

    def __call__(self, name, type=None, optional=False):
        if name in self.arguments:
            return self.arguments[name]
        return () if optional else None

    def respond(self, body):
        assert self.response is None
        self.response = body

    def cant_handle(self, message, *args, **kwargs):
        raise AssertionError(message.format(*args))


class _FakeConnection:
    can_attach = True

    def __init__(self, pid, ppid):
        self.pid = pid
        self.ppid = ppid
        self.server = None
        self.process_name = None


class _FakeProcess:
    def __init__(self, parent_pid):
        self.parent_pid = parent_pid

    def ppid(self):
        return self.parent_pid


class _FakeMessage:
    def __init__(self, values):
        self.values = values

    def __call__(self, name, _validator, optional=False):
        if optional and name not in self.values:
            return ()
        return self.values[name]

    def get(self, name, default=None):
        return self.values.get(name, default)


class _FakeStream:
    name = "fake stream"


class _FakeClientChannel(_FakeChannel):
    def __init__(self, stream, handlers):
        super().__init__()
        self.stream = stream
        self.handlers = handlers

    def start(self):
        pass

    def send_event(self, event, body):
        assert sessions._lock.acquire(blocking=False), "Channel I/O under registry lock"
        sessions._lock.release()
        if self.closed:
            raise messaging.NoMoreMessages(stream=self.stream)
        super().send_event(event, body)


class _FakeListener:
    def __init__(self, host, port):
        self.address = host, port
        self.closed = False

    def getsockname(self):
        return self.address

    def close(self):
        self.closed = True


@pytest.fixture
def start_client(monkeypatch):
    monkeypatch.setattr(sessions, "_lock", threading.Lock())
    monkeypatch.setattr(sessions, "_sessions", set())
    monkeypatch.setattr(sessions, "_sessions_changed", threading.Event())
    for module in clients, launchers, servers:
        monkeypatch.setattr(module, "listener", None, raising=False)
    monkeypatch.setattr(messaging.JsonIOStream, "from_socket", lambda *_: _FakeStream())
    monkeypatch.setattr(messaging, "JsonMessageChannel", _FakeClientChannel)
    return lambda: clients.Client(object())


class _FakeServerChannel:
    def __init__(self, stream, pid):
        self.stream = stream
        self.handlers = None
        self.pid = pid
        self.name = "fake channel"
        self.closed = False

    def start(self):
        pass

    def request(self, command, arguments=None):
        assert command == "debugpyServerInfo"
        return _FakeMessage({"process": _FakeMessage({"pid": self.pid})})

    def close(self):
        self.closed = True


def _set_process_tree(monkeypatch, parent_pids):
    def process(pid):
        return _FakeProcess(parent_pids[pid])

    monkeypatch.setattr(psutil, "Process", process)


def _make_client(using_stdio=False):
    client = clients.Client.__new__(clients.Client)
    client.session = _FakeSession()
    client.channel = _FakeChannel()
    client.is_connected = True
    client.using_stdio = using_stdio
    client.has_started = False
    client.start_request = None
    client.restart_requested = False
    client.known_subprocesses = set()
    client.capabilities = {"supportsStartDebuggingRequest": False}
    client._deferred_events = []
    client.session.client = client
    return client


@pytest.mark.parametrize("profile", list(sessions.SessionProfile))
def test_profile_admission_allows_partial_startup(profile):
    session = sessions.Session()
    session.select_profile(profile)
    session.bind_client(SimpleNamespace(is_connected=True))
    with pytest.raises(components.ComponentNotAvailable):
        session.validate_components()

    if profile.requires_launcher:
        session.bind_launcher(SimpleNamespace(is_connected=True))
    if profile.requires_server:
        session.bind_server(SimpleNamespace(is_connected=True))
    session.validate_components()


@pytest.mark.parametrize("role", ["launcher", "server"])
@pytest.mark.parametrize(
    "state", ["unselected", "forbidden", "duplicate", "finalizing"]
)
def test_component_admission_rejects_before_channel_mutation(monkeypatch, role, state):
    session = sessions.Session()
    profile = sessions.SessionProfile.DEBUG_LAUNCH
    if state == "forbidden":
        profile = (
            sessions.SessionProfile.DEBUG_ATTACH
            if role == "launcher"
            else sessions.SessionProfile.NO_DEBUG_LAUNCH
        )
    if state != "unselected":
        session.select_profile(profile)
    if state == "duplicate":
        getattr(session, "bind_" + role)(SimpleNamespace(is_connected=True))
    if state == "finalizing":
        session.is_finalizing = True

    create_channel = Mock()
    monkeypatch.setattr(messaging, "JsonMessageChannel", create_channel)
    stream = SimpleNamespace(name="unbound")
    handlers = object()
    connection = SimpleNamespace(
        server=None,
        pid=1234,
        channel=SimpleNamespace(name="unbound", stream=stream, handlers=handlers),
    )
    with pytest.raises(ValueError):
        if role == "launcher":
            launchers.Launcher(session, stream)
        else:
            servers.Server(session, connection)
    create_channel.assert_not_called()
    assert connection.channel.handlers is handlers
    assert connection.channel.name == stream.name == "unbound"
    assert session.pid is None


@pytest.mark.parametrize("no_debug", [False, True], ids=["before-start", "noDebug"])
@pytest.mark.parametrize("command", ["threads", "evaluate", "pause", "continue"])
def test_missing_server_requests_preserve_error_response(no_debug, command):
    client = _make_client()
    client.client_id = "vscode"
    if no_debug:
        client.session.select_profile(sessions.SessionProfile.NO_DEBUG_LAUNCH)
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    request = messaging.Request(channel, 1, command, messaging.MessageDict(None, {}))
    handler = getattr(client, command + "_request", client.request)
    with pytest.raises(messaging.MessageHandlingError, match="Server is not available"):
        handler(request)
    assert not request.response.success
    channel.stream.write_json.assert_called_once()


@pytest.mark.parametrize("installed_launcher", [False, True])
def test_partial_launch_termination_default_uses_installed_launcher(
    monkeypatch, installed_launcher
):
    session = sessions.Session()
    session.select_profile(sessions.SessionProfile.DEBUG_LAUNCH)
    if installed_launcher:
        session.bind_launcher(SimpleNamespace(is_connected=True))
    finalize = Mock()
    monkeypatch.setattr(session, "_finalize", finalize)
    session.finalize("partial startup")
    session.finalize("duplicate finalization")
    finalize.assert_called_once_with("partial startup", installed_launcher)


@pytest.mark.parametrize(
    "spawned_by_server, started, releases",
    [
        pytest.param(False, False, True, id="standalone"),
        pytest.param(True, False, False, id="listen-before-start"),
        pytest.param(True, True, True, id="listen-after-start"),
    ],
)
def test_client_finalization_releases_first_server_wait(
    monkeypatch, spawned_by_server, started, releases
):
    monkeypatch.setattr(servers, "spawned_by_server", spawned_by_server, raising=False)
    release = Mock()
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", release)
    session = sessions.Session()
    if started:
        session.select_profile(sessions.SessionProfile.DEBUG_ATTACH)

    session.finalize("Client has disconnected")

    assert release.call_count == int(releases)


def test_required_server_retains_disconnected_component():
    session = sessions.Session()
    session.select_profile(sessions.SessionProfile.DEBUG_ATTACH)
    server = SimpleNamespace(is_connected=False)
    session.bind_server(server)
    assert session.require_server() is server


@pytest.mark.parametrize(
    "command, arguments",
    [
        ("launch", {"noDebug": True}),
        ("launch", {"program": "app.py", "module": "app"}),
        ("attach", {"noDebug": True}),
        ("attach", {"listen": {}, "connect": {}}),
        ("attach", {"listen": {"port": "invalid"}}),
        ("attach", {"processId": "invalid"}),
    ],
)
def test_invalid_start_keeps_profile_unselected(monkeypatch, command, arguments):
    client = _make_client()
    client._initialize_request = object()
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    acquire = Mock()
    for module, name in [
        (servers, "serve"),
        (servers, "inject"),
        (servers, "wait_for_connection"),
        (servers, "dont_wait_for_first_connection"),
        (launchers, "spawn_debuggee"),
    ]:
        monkeypatch.setattr(module, name, acquire)
    monkeypatch.setattr(servers, "connections", lambda: [])
    monkeypatch.setattr(servers, "is_serving", lambda: False)
    request = messaging.Request(
        channel, 1, command, messaging.MessageDict(None, arguments)
    )
    if "listen" in arguments:
        request.arguments["listen"] = messaging.MessageDict(
            request, arguments["listen"]
        )
    with pytest.raises(messaging.InvalidMessageError):
        getattr(client, command + "_request")(request)
    assert client.session.profile is None
    assert client.session.no_debug is None
    acquire.assert_not_called()


def test_failed_acquisition_retains_profile_for_late_components(monkeypatch):
    client = _make_client()
    client._initialize_request = object()
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    monkeypatch.setattr(servers, "connections", lambda: [])
    monkeypatch.setattr(servers, "serve", Mock())

    def fail(session, request, *_):
        raise request.cant_handle("Launcher did not connect")

    spawn = Mock(side_effect=fail)
    monkeypatch.setattr(launchers, "spawn_debuggee", spawn)
    request = messaging.Request(
        channel, 1, "launch", messaging.MessageDict(None, {"program": "app.py"})
    )
    with pytest.raises(messaging.MessageHandlingError, match="did not connect"):
        client.launch_request(request)
    assert client.session.launcher is None
    assert client.session.profile is sessions.SessionProfile.DEBUG_LAUNCH
    retry = messaging.Request(
        channel,
        2,
        "launch",
        messaging.MessageDict(None, {"program": "app.py", "noDebug": True}),
    )
    with pytest.raises(messaging.InvalidMessageError, match="already started"):
        client.launch_request(retry)
    spawn.assert_called_once()
    client.session.bind_launcher(SimpleNamespace(is_connected=True))
    assert client.session.profile is sessions.SessionProfile.DEBUG_LAUNCH


def test_no_debug_start_flushes_events_after_early_exit(monkeypatch):
    client = _make_client()
    client._initialize_request = object()
    client._propagate_deferred_events = Mock()
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    client.channel = channel
    monkeypatch.setattr(servers, "connections", lambda: [])
    monkeypatch.setattr(servers, "serve", Mock())
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", Mock())

    def spawn(session, *_):
        session.bind_launcher(SimpleNamespace(is_connected=False))
        session.is_finalizing = True

    monkeypatch.setattr(launchers, "spawn_debuggee", spawn)
    request = messaging.Request(
        channel,
        1,
        "launch",
        messaging.MessageDict(None, {"program": "app.py", "noDebug": True}),
    )
    client.launch_request(request)
    assert request.response.success
    assert client.has_started
    client._propagate_deferred_events.assert_called_once()


@pytest.mark.parametrize("client_id", ["vscode", "visualstudio", "vsformac"])
def test_single_thread_capability_is_client_specific(start_client, client_id):
    client = start_client()
    request = messaging.Request(
        client.channel,
        1,
        "initialize",
        messaging.MessageDict(None, {"clientID": client_id}),
    )
    capabilities = client.initialize_request(request)

    assert capabilities["supportsSingleThreadExecutionRequests"] is (
        client_id == "vscode"
    )
    assert clients.adapter.CAPABILITIES["supportsSingleThreadExecutionRequests"]


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({}, id="omitted"),
        pytest.param({"threadId": "*"}, id="all"),
        pytest.param({"threadId": -123}, id="numeric"),
    ],
)
def test_pause_always_targets_all_threads(arguments):
    client = _make_client()
    client.client_id = "vscode"
    channel = Mock()
    client.session.server = SimpleNamespace(channel=channel)
    request = _FakeRequest(arguments.copy(), "pause")

    client.pause_request(request)

    channel.delegate.assert_called_once_with(request)
    assert request.arguments["threadId"] == "*"


@pytest.mark.parametrize("client_id", ["vscode", "visualstudio", "vsformac"])
def test_continue_preserves_thread_id_except_for_legacy_clients(client_id):
    client = _make_client()
    client.client_id = client_id
    channel = Mock()
    client.session.server = SimpleNamespace(channel=channel)
    request = _FakeRequest({"threadId": -123, "singleThread": True}, "continue")

    client.continue_request(request)

    channel.delegate.assert_called_once_with(request)
    assert request.arguments["threadId"] == (-123 if client_id == "vscode" else "*")
    assert request.arguments["singleThread"] is (client_id == "vscode")


@pytest.mark.parametrize("single_thread", [False, True])
def test_disconnected_continue_does_not_claim_unrelated_threads_resumed(single_thread):
    client = _make_client()
    client.client_id = "vscode"
    channel = Mock()
    channel.delegate.side_effect = messaging.NoMoreMessages(stream=object())
    client.session.server = SimpleNamespace(channel=channel)
    request = _FakeRequest(
        {"threadId": -123, "singleThread": single_thread}, "continue"
    )

    assert client.continue_request(request) == {
        "allThreadsContinued": not single_thread
    }


@pytest.mark.parametrize("component", ["adapter", "launcher"])
@pytest.mark.parametrize(
    "options",
    [
        {"qt": "pyqt5"},
        {"guiEventLoop": "qt5"},
        {"debugConsoleFormatter": "pretty"},
        {"dictKeyOrder": "alphabetical"},
        {"dictKeyOrder": True},
        {"dictKeyOrder": None},
    ],
)
def test_invalid_launch_options_are_rejected_before_spawning(
    monkeypatch, component, options
):
    from debugpy.launcher import debuggee, handlers

    spawn_launcher = Mock()
    spawn_debuggee = Mock()
    monkeypatch.setattr(launchers, "spawn_debuggee", spawn_launcher)
    monkeypatch.setattr(debuggee, "spawn", spawn_debuggee)
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    request = messaging.Request(
        channel, 1, "launch", messaging.MessageDict(None, options)
    )
    if component == "adapter":
        client = _make_client()
        client._initialize_request = object()
        client.session.launcher = None
        handler = client.launch_request
    else:
        handler = handlers.launch_request

    with pytest.raises(messaging.InvalidMessageError, match="must be one of"):
        handler(request)

    spawn_launcher.assert_not_called()
    spawn_debuggee.assert_not_called()


@pytest.mark.parametrize("value", ["alphabetical", True, None, 1, []])
def test_invalid_dict_key_order_is_rejected_on_attach(monkeypatch, value):
    wait = Mock()
    monkeypatch.setattr(servers, "wait_for_connection", wait)
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    client = _make_client()
    client._initialize_request = object()
    client.session.launcher = None
    request = messaging.Request(
        channel,
        1,
        "attach",
        messaging.MessageDict(None, {"dictKeyOrder": value, "connect": {}}),
    )

    with pytest.raises(messaging.InvalidMessageError, match="dictKeyOrder"):
        client.attach_request(request)

    wait.assert_not_called()


@pytest.mark.parametrize(
    "component, command",
    [("adapter", "launch"), ("adapter", "attach"), ("launcher", "launch")],
)
@pytest.mark.parametrize("value", ["yes", "true", 1, 0, None, []])
def test_invalid_debug_console_breakpoints_is_rejected_before_spawning(
    monkeypatch, component, command, value
):
    from debugpy.launcher import debuggee, handlers

    spawn_launcher = Mock()
    spawn_debuggee = Mock()
    wait = Mock()
    monkeypatch.setattr(launchers, "spawn_debuggee", spawn_launcher)
    monkeypatch.setattr(debuggee, "spawn", spawn_debuggee)
    monkeypatch.setattr(servers, "wait_for_connection", wait)

    options = {"debugConsoleBreakpoints": value}
    if command == "attach":
        options["connect"] = {}
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    request = messaging.Request(
        channel, 1, command, messaging.MessageDict(None, options)
    )
    if component == "adapter":
        client = _make_client()
        client._initialize_request = object()
        client.session.launcher = None
        handler = getattr(client, f"{command}_request")
    else:
        handler = handlers.launch_request

    with pytest.raises(
        messaging.InvalidMessageError,
        match="debugConsoleBreakpoints.*boolean",
    ):
        handler(request)

    spawn_launcher.assert_not_called()
    spawn_debuggee.assert_not_called()
    wait.assert_not_called()


def test_evaluate_request_ignores_client_disconnect_before_response(monkeypatch):
    client = _make_client()
    response_handlers = []

    class _FakePropagated:
        def on_response(self, handler):
            response_handlers.append(handler)

    server_channel = SimpleNamespace(propagate=Mock(return_value=_FakePropagated()))
    client.session.server = SimpleNamespace(is_connected=True, channel=server_channel)

    stream = SimpleNamespace(name="client")
    request = SimpleNamespace(
        respond=Mock(side_effect=messaging.NoMoreMessages(stream=stream))
    )
    swallow = Mock()
    monkeypatch.setattr(clients.log, "swallow_exception", swallow)

    assert client.evaluate_request(request) is messaging.NO_RESPONSE
    assert len(response_handlers) == 1

    response_handlers[0](SimpleNamespace(body={"result": "42"}))
    request.respond.assert_called_once_with({"result": "42"})
    swallow.assert_called_once()


@pytest.mark.parametrize(
    "component, command",
    [("adapter", "launch"), ("adapter", "attach"), ("launcher", "launch")],
)
@pytest.mark.parametrize("no_debug", [False, True])
@pytest.mark.parametrize("value", [True, None, 0, 1, 0.0, "", "true", "false", [], {}])
def test_gevent_is_rejected_before_acquisition(
    monkeypatch, component, command, no_debug, value
):
    from debugpy.launcher import debuggee, handlers

    acquire = []
    for module, name in [
        (launchers, "spawn_debuggee"),
        (debuggee, "spawn"),
        (servers, "serve"),
        (servers, "inject"),
        (servers, "wait_for_connection"),
        (servers, "dont_wait_for_first_connection"),
    ]:
        callback = Mock()
        monkeypatch.setattr(module, name, callback)
        acquire.append(callback)

    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    client = _make_client()
    client.channel = channel
    client._initialize_request = object()
    client._forward_terminate_request = False
    client.session.launcher = None
    client.session.debug_options = {"existing"}
    request = messaging.Request(
        channel,
        1,
        command,
        messaging.MessageDict(
            None,
            {"gevent": value, "noDebug": no_debug, "processId": 12345},
        ),
    )
    handler = (
        getattr(client, command + "_request")
        if component == "adapter"
        else handlers.launch_request
    )
    with pytest.raises(messaging.InvalidMessageError, match="gevent") as exc_info:
        handler(request)

    assert exc_info.value.applies_to(request)
    assert request.response.body is exc_info.value
    channel.stream.write_json.assert_called_once()
    assert channel.stream.write_json.call_args.args[0]["success"] is False
    for callback in acquire:
        callback.assert_not_called()
    assert not client.session.no_debug
    assert client.session.debug_options == {"existing"}
    assert not client._forward_terminate_request
    assert client._initialize_request is not None
    assert client.start_request is None
    assert not client.has_started


@pytest.mark.parametrize(
    "command, no_debug", [("launch", False), ("launch", True), ("attach", False)]
)
@pytest.mark.parametrize("options", [{}, {"gevent": False}], ids=["omitted", "false"])
def test_gevent_compatibility_start_after_rejection(
    monkeypatch, command, no_debug, options
):
    monkeypatch.setattr(servers, "connections", lambda: [])
    monkeypatch.setattr(servers, "serve", Mock())
    monkeypatch.setattr(servers, "is_serving", lambda: True)
    monkeypatch.setattr(servers, "listener", _FakeListener("127.0.0.1", 5678))
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", Mock())
    server = SimpleNamespace(
        channel=Mock(),
        initialize=Mock(),
        capabilities={"supportsDataBreakpoints": False},
    )

    def spawn_components(session, *_):
        session.bind_launcher(SimpleNamespace(is_connected=True))
        if not session.no_debug:
            session.bind_server(server)

    spawn = Mock(side_effect=spawn_components)
    monkeypatch.setattr(launchers, "spawn_debuggee", spawn)

    def attach(session):
        session.bind_server(server)

    connection = SimpleNamespace(attach_to_session=attach)
    wait = Mock(return_value=connection)
    monkeypatch.setattr(servers, "wait_for_connection", wait)
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    client = _make_client()
    client.channel = channel
    client._initialize_request = object()
    client.session.launcher = None
    handler = getattr(client, command + "_request")
    invalid = messaging.Request(
        channel, 1, command, messaging.MessageDict(None, {"gevent": True})
    )
    with pytest.raises(messaging.InvalidMessageError, match="gevent"):
        handler(invalid)
    channel.stream.write_json.assert_called_once()
    channel.stream.write_json.reset_mock()
    spawn.assert_not_called()
    wait.assert_not_called()

    arguments = dict(options, noDebug=no_debug)
    arguments.update({"program": "app.py"} if command == "launch" else {"connect": {}})
    request = messaging.Request(
        channel, 2, command, messaging.MessageDict(None, arguments)
    )
    result = handler(request)
    assert client.start_request is request
    assert client.session.no_debug is no_debug
    assert client.session.profile is (
        sessions.SessionProfile.DEBUG_ATTACH
        if command == "attach"
        else (
            sessions.SessionProfile.NO_DEBUG_LAUNCH
            if no_debug
            else sessions.SessionProfile.DEBUG_LAUNCH
        )
    )
    if command == "launch":
        spawn.assert_called_once()
        wait.assert_not_called()
    else:
        wait.assert_called_once()
        spawn.assert_not_called()
        server.initialize.assert_called_once()
        server.channel.request.assert_called_once_with(command, request.arguments)
    messages = [call.args[0] for call in channel.stream.write_json.call_args_list]
    assert sum(message["type"] == "response" for message in messages) == int(no_debug)
    assert sum(message.get("event") == "initialized" for message in messages) == int(
        not no_debug
    )
    assert client.has_started is no_debug
    assert result is (None if no_debug else messaging.NO_RESPONSE)


@pytest.mark.parametrize("options", [{}, {"gevent": False}], ids=["omitted", "false"])
@pytest.mark.parametrize("no_debug", [False, True])
@pytest.mark.parametrize(
    "inherited, changes, expected",
    [
        (None, {}, None),
        ("parent-owned", {}, "parent-owned"),
        (None, {"GEVENT_SUPPORT": "app-owned"}, "app-owned"),
        ("parent-owned", {"GEVENT_SUPPORT": "app-owned"}, "app-owned"),
        ("parent-owned", {"GEVENT_SUPPORT": ""}, ""),
        ("parent-owned", {"GEVENT_SUPPORT": None}, None),
        pytest.param(
            "parent-owned",
            {"gevent_support": "MixedCase"},
            "MixedCase",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="Windows casing"),
            id="windows-override",
        ),
        pytest.param(
            "parent-owned",
            {"gevent_support": None},
            None,
            marks=pytest.mark.skipif(sys.platform != "win32", reason="Windows casing"),
            id="windows-delete",
        ),
    ],
)
def test_launcher_preserves_application_gevent_environment(
    monkeypatch, options, no_debug, inherited, changes, expected
):
    from debugpy.launcher import debuggee, handlers

    monkeypatch.delenv("GEVENT_SUPPORT", raising=False)
    if inherited is not None:
        monkeypatch.setenv("GEVENT_SUPPORT", inherited)
    monkeypatch.setattr(sys, "argv", ["launcher", "app.py"])
    monkeypatch.setattr(handlers.launcher, "adapter_host", "127.0.0.1", raising=False)
    spawn = Mock()
    monkeypatch.setattr(debuggee, "spawn", spawn)
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    arguments = dict(
        options,
        python=["python"],
        port=5678,
        console="internalConsole",
        redirectOutput=False,
        noDebug=no_debug,
        env=changes,
    )
    request = messaging.Request(
        channel, 1, "launch", messaging.MessageDict(None, arguments)
    )

    assert handlers.launch_request(request) == {}
    spawn.assert_called_once()
    environment = spawn.call_args.args[2]
    assert environment.get("GEVENT_SUPPORT") == expected
    if expected is None:
        assert "GEVENT_SUPPORT" not in environment
    if sys.platform == "win32":
        assert "gevent_support" not in environment
    assert os.environ.get("GEVENT_SUPPORT") == inherited
    channel.stream.write_json.assert_not_called()


@pytest.mark.parametrize("command", ["launch", "attach"])
@pytest.mark.parametrize(
    "value", [True, False, None, 1, [], {}, "", "keyboardinterrupt", "SIGKILL"]
)
def test_invalid_termination_policy_is_rejected(monkeypatch, command, value):
    spawn = Mock()
    monkeypatch.setattr(launchers, "spawn_debuggee", spawn)
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    client = _make_client()
    client._initialize_request = object()
    client.session.launcher = None
    request = messaging.Request(
        channel, 1, command, messaging.MessageDict(None, {"onTerminate": value})
    )
    request.arguments.message = request
    with pytest.raises(messaging.InvalidMessageError, match="onTerminate"):
        getattr(client, command + "_request")(request)
    spawn.assert_not_called()


@pytest.mark.parametrize(
    "command,platform,extra,diagnostic",
    [
        ("launch", "nt", {}, "only supported on POSIX"),
        ("attach", "posix", {"processId": 123}, "only supported for debug launches"),
        ("launch", "posix", {"noDebug": True}, "only supported for debug launches"),
    ],
)
def test_sigterm_policy_rejects_unsupported_sessions(
    monkeypatch, command, platform, extra, diagnostic
):
    monkeypatch.setattr(configuration, "os", SimpleNamespace(name=platform))
    spawn = Mock()
    monkeypatch.setattr(launchers, "spawn_debuggee", spawn)
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    client = _make_client()
    client._initialize_request = object()
    client.session.launcher = None
    request = messaging.Request(
        channel,
        1,
        command,
        messaging.MessageDict(None, {"onTerminate": "SIGTERM", **extra}),
    )
    request.arguments.message = request

    with pytest.raises(messaging.InvalidMessageError, match=diagnostic):
        getattr(client, command + "_request")(request)
    spawn.assert_not_called()
    assert client.start_request is None


@pytest.mark.parametrize("command", ["launch", "attach"])
@pytest.mark.parametrize(
    "arguments, expected",
    [
        ({}, False),
        ({"onTerminate": "kill"}, False),
        ({"onTerminate": "KeyboardInterrupt"}, True),
    ],
)
def test_termination_policy_is_shared_by_launch_and_attach(
    monkeypatch, command, arguments, expected
):
    monkeypatch.setattr(servers, "connections", lambda: [])
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    client = _make_client()
    client._initialize_request = object()
    client.session.launcher = None
    conflicting = (
        {"program": "script.py", "module": "module"}
        if command == "launch"
        else {"listen": {}, "connect": {}}
    )
    request = messaging.Request(
        channel, 1, command, messaging.MessageDict(None, dict(arguments, **conflicting))
    )
    request.arguments.message = request
    with pytest.raises(messaging.InvalidMessageError, match="mutually exclusive"):
        getattr(client, command + "_request")(request)
    assert client._forward_terminate_request is expected


def test_no_debug_launch_does_not_forward_graceful_termination(monkeypatch):
    class Parsed(Exception):
        pass

    monkeypatch.setattr(
        servers, "dont_wait_for_first_connection", Mock(side_effect=Parsed())
    )
    monkeypatch.setattr(servers, "connections", lambda: [])
    monkeypatch.setattr(servers, "serve", Mock())
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    client = _make_client()
    client._initialize_request = object()
    client.session.launcher = None
    request = messaging.Request(
        channel,
        1,
        "launch",
        messaging.MessageDict(
            None,
            {
                "program": "app.py",
                "noDebug": True,
                "onTerminate": "KeyboardInterrupt",
            },
        ),
    )
    with pytest.raises(Parsed):
        client.launch_request(request)
    assert client._forward_terminate_request is False


@pytest.mark.parametrize("old_client_state", [None, "disconnecting", "closed"])
def test_client_startup_reports_sockets_to_new_client(
    monkeypatch, start_client, old_client_state
):
    monkeypatch.setattr(clients, "listener", _FakeListener("127.0.0.1", 5678))
    monkeypatch.setattr(launchers, "listener", _FakeListener("127.0.0.1", 5679))
    monkeypatch.setattr(servers, "listener", _FakeListener("127.0.0.1", 5680))

    old_client = None
    if old_client_state is not None:
        old_client = start_client()
        # Keep cleanup pending even after the old client channel has closed.
        old_client.session.server = SimpleNamespace(is_connected=True)
        old_client.session.is_finalizing = True
        if old_client_state == "closed":
            old_client.channel.close()
            old_client.is_connected = False
        old_client.channel.events.clear()

    new_client = start_client()

    assert new_client.channel.events == [
        (
            "output",
            {
                "category": "telemetry",
                "output": name,
                "data": {"packageVersion": debugpy.__version__},
            },
        )
        for name in ("ptvsd", "debugpy")
    ] + [
        (
            "debugpySockets",
            {
                "sockets": [
                    {"host": "127.0.0.1", "port": 5678, "internal": False},
                    {"host": "127.0.0.1", "port": 5679, "internal": True},
                    {"host": "127.0.0.1", "port": 5680, "internal": True},
                ],
            },
        )
    ]
    assert new_client.session in sessions._sessions
    if old_client is not None:
        assert old_client.session.id < new_client.session.id
        assert old_client.session in sessions._sessions
        assert old_client.channel.events == []

        old_client.is_connected = False
        old_client.session.server.is_connected = False
        old_client.session.notify_changed()
        assert old_client.session not in sessions._sessions
        assert len(new_client.channel.events) == 3


@pytest.mark.parametrize("fail_on_call", [1, 2])
def test_client_startup_telemetry_disconnect_closes_channel_without_raising(
    monkeypatch, start_client, fail_on_call
):
    monkeypatch.setattr(clients, "listener", _FakeListener("127.0.0.1", 5678))
    warning = Mock()
    monkeypatch.setattr(clients.log, "swallow_exception", warning)
    created_channels = []
    calls = 0

    class DisconnectingChannel(_FakeClientChannel):
        def __init__(self, stream, handlers):
            super().__init__(stream, handlers)
            created_channels.append(self)

        def send_event(self, event, body):
            nonlocal calls
            calls += 1
            if calls == fail_on_call:
                raise messaging.JsonIOError(
                    stream=self.stream, cause=ConnectionResetError("probe reset")
                )
            super().send_event(event, body)

    monkeypatch.setattr(messaging, "JsonMessageChannel", DisconnectingChannel)

    client = clients.Client(object())

    assert created_channels == [client.channel]
    assert client.channel.closed is True
    assert calls == fail_on_call
    assert len(client.channel.events) == fail_on_call - 1
    warning.assert_called_once()


def test_client_startup_unexpected_error_closes_started_channel(
    monkeypatch, start_client
):
    created_channels = []

    class TrackingChannel(_FakeClientChannel):
        def __init__(self, stream, handlers):
            super().__init__(stream, handlers)
            created_channels.append(self)

    monkeypatch.setattr(messaging, "JsonMessageChannel", TrackingChannel)
    monkeypatch.setattr(
        clients.Client,
        "report_sockets",
        Mock(side_effect=RuntimeError("unexpected startup error")),
    )

    with pytest.raises(RuntimeError, match="unexpected startup error"):
        clients.Client(object())

    assert len(created_channels) == 1
    assert created_channels[0].closed is True


@pytest.mark.parametrize("listener_module", [clients, servers])
def test_listener_updates_report_only_to_oldest_session(
    monkeypatch, start_client, listener_module
):
    monkeypatch.delenv(clients.sockets.ALLOW_REMOTE_ENV, raising=False)
    primary_client = start_client()
    secondary_client = start_client()
    primary_client.channel.events.clear()
    secondary_client.channel.events.clear()
    listener = _FakeListener("127.0.0.1", 5678)
    monkeypatch.setattr(clients.sockets, "serve", lambda *args, **kwargs: listener)
    monkeypatch.setattr(clients.adapter, "access_token", None)

    assert listener_module.serve("127.0.0.1", 5678) == listener.address
    assert primary_client.channel.events == [
        (
            "debugpySockets",
            {
                "sockets": [
                    {
                        "host": "127.0.0.1",
                        "port": 5678,
                        "internal": listener_module is servers,
                    }
                ]
            },
        )
    ]
    assert secondary_client.channel.events == []

    listener_module.stop_serving()
    assert listener.closed
    assert primary_client.channel.events[-1] == ("debugpySockets", {"sockets": []})
    assert len(primary_client.channel.events) == 2
    assert secondary_client.channel.events == []

    primary_client.is_connected = False
    assert primary_client.session not in sessions._sessions
    monkeypatch.setattr(launchers, "listener", _FakeListener("127.0.0.1", 5679))
    sessions.report_sockets()
    assert secondary_client.channel.events == [
        (
            "debugpySockets",
            {"sockets": [{"host": "127.0.0.1", "port": 5679, "internal": True}]},
        )
    ]
    monkeypatch.setattr(launchers, "listener", None)
    sessions.report_sockets()
    assert secondary_client.channel.events[-1] == ("debugpySockets", {"sockets": []})
    assert len(secondary_client.channel.events) == 2
    assert len(primary_client.channel.events) == 2


@pytest.mark.parametrize("state", ["finalizing", "disconnected", "eof", "write_error"])
def test_listener_shutdown_does_not_reroute_unavailable_primary(
    monkeypatch, start_client, state
):
    primary = start_client()
    secondary = start_client()
    primary.channel.events.clear()
    secondary.channel.events.clear()
    primary.session.server = SimpleNamespace(is_connected=True)
    listener = _FakeListener("127.0.0.1", 5680)
    monkeypatch.setattr(servers, "listener", listener)
    warning = Mock()
    monkeypatch.setattr(clients.log, "swallow_exception", warning)
    if state == "finalizing":
        primary.session.is_finalizing = True
    elif state == "disconnected":
        primary.is_connected = False
    elif state == "eof":
        primary.channel.close()
    else:
        monkeypatch.setattr(
            primary.channel,
            "send_event",
            Mock(
                side_effect=messaging.JsonIOError(
                    stream=primary.channel.stream, cause=BrokenPipeError()
                )
            ),
        )

    servers.stop_serving()

    assert listener.closed
    assert servers.listener is None
    assert primary.session in sessions._sessions
    assert primary.channel.events == []
    assert secondary.channel.events == []
    assert warning.call_count == int(state in ("eof", "write_error"))


def test_socket_updates_with_no_available_client(start_client):
    client = start_client()
    client.channel.events.clear()
    client.session.is_finalizing = True

    sessions.report_sockets()

    assert client.channel.events == []


@pytest.mark.parametrize("opt_in", [None, "0"])
def test_server_listener_refuses_remote_without_opt_in(monkeypatch, opt_in):
    if opt_in is None:
        monkeypatch.delenv(clients.sockets.ALLOW_REMOTE_ENV, raising=False)
    else:
        monkeypatch.setenv(clients.sockets.ALLOW_REMOTE_ENV, opt_in)
    monkeypatch.setattr(servers, "listener", None)
    monkeypatch.setattr(clients.adapter, "access_token", "adapter-token")
    bind = Mock(side_effect=AssertionError("Server listener must not bind"))
    report_sockets = Mock()
    monkeypatch.setattr(clients.sockets, "serve", bind)
    monkeypatch.setattr(sessions, "report_sockets", report_sockets)

    with pytest.raises(RuntimeError, match="non-loopback.*0.0.0.0"):
        servers.serve("0.0.0.0", 5678)

    bind.assert_not_called()
    report_sockets.assert_not_called()
    assert servers.listener is None


@pytest.mark.parametrize(
    "adapter_token, server_token, expect_warning",
    [
        (None, None, True),
        (None, "server-token", True),
        ("adapter-token", None, False),
    ],
)
def test_server_listener_remote_warning_uses_incoming_server_token(
    monkeypatch, adapter_token, server_token, expect_warning
):
    monkeypatch.setenv(clients.sockets.ALLOW_REMOTE_ENV, "1")
    monkeypatch.setattr(servers, "listener", None)
    monkeypatch.setattr(clients.adapter, "access_token", adapter_token)
    monkeypatch.setattr(servers, "access_token", server_token)
    listener = _FakeListener("0.0.0.0", 5678)
    bind = Mock(return_value=listener)
    warning = Mock()
    monkeypatch.setattr(clients.sockets, "serve", bind)
    monkeypatch.setattr(clients.log, "warning", warning)
    monkeypatch.setattr(sessions, "report_sockets", Mock())

    assert servers.serve(*listener.address) == listener.address

    bind.assert_called_once_with("Server", servers.Connection, *listener.address)
    if expect_warning:
        warning.assert_called_once()
        assert "SECURITY:" in warning.call_args.args[0]
    else:
        warning.assert_not_called()


@pytest.mark.parametrize(
    "opt_in, bind_error, expected_error",
    [
        (None, None, "DEBUGPY_ALLOW_REMOTE=1"),
        ("1", OSError("Address already in use"), "Address already in use"),
    ],
)
def test_attach_listen_failure_preserves_token(
    monkeypatch, start_client, opt_in, bind_error, expected_error
):
    if opt_in is None:
        monkeypatch.delenv(clients.sockets.ALLOW_REMOTE_ENV, raising=False)
    else:
        monkeypatch.setenv(clients.sockets.ALLOW_REMOTE_ENV, opt_in)
    monkeypatch.setattr(clients.adapter, "access_token", "adapter-token")
    client = start_client()
    client._initialize_request = object()
    arguments = messaging.MessageDict(
        None,
        {"listen": messaging.MessageDict(None, {"host": "0.0.0.0", "port": 0})},
    )
    request = messaging.Request(client.channel, 1, "attach", arguments)
    respond = Mock()
    monkeypatch.setattr(request, "respond", respond)
    bind = Mock(
        side_effect=bind_error or AssertionError("Server listener must not bind")
    )
    wait_for_connection = Mock()
    monkeypatch.setattr(clients.sockets, "serve", bind)
    monkeypatch.setattr(servers, "wait_for_connection", wait_for_connection)

    with pytest.raises(
        messaging.MessageHandlingError, match=expected_error
    ) as exc_info:
        client.attach_request(request)

    assert exc_info.value.applies_to(request)
    respond.assert_called_once_with(exc_info.value)
    assert clients.adapter.access_token == "adapter-token"
    assert servers.listener is None
    assert not client.channel.closed
    if bind_error is None:
        bind.assert_not_called()
    else:
        bind.assert_called_once_with("Server", servers.Connection, "0.0.0.0", 0)
    wait_for_connection.assert_not_called()


@pytest.mark.parametrize("injector_status", [0, 1])
def test_pid_attach_timeout_retains_backend_failures(
    monkeypatch, start_client, injector_status
):
    client = start_client()
    client._initialize_request = object()
    monkeypatch.setattr(servers, "listener", _FakeListener("127.0.0.1", 5678))
    error = RuntimeError(
        "Can't send commands from a Python 3.15 process to a Python 3.14 process"
    )

    def inject(pid, args, on_output, session, sudo, diagnostics, on_error, request):
        assert isinstance(on_error.__self__, servers.InjectionStatus)
        diagnostics.attachment = _pid_attachment(pid)
        session.pid_attach_attempt = diagnostics.attachment
        diagnostics.record_failure(pid_attach.RemoteExecFailure(error).format())
        diagnostics.record_exit(injector_status)
        if injector_status:
            diagnostics.record_output("RuntimeError: native injection failed\n")
            diagnostics.take_output()
        diagnostics.finish_output()
        return pid

    monkeypatch.setattr(servers, "inject", inject)
    monkeypatch.setattr(servers, "wait_for_connection", Mock(return_value=None))
    request = messaging.Request(
        client.channel, 1, "attach", messaging.MessageDict(None, {"processId": 12345})
    )
    respond = Mock()
    monkeypatch.setattr(request, "respond", respond)

    with pytest.raises(messaging.MessageHandlingError) as raised:
        client.attach_request(request)

    text = str(raised.value)
    assert "Timed out waiting for debug server to connect" in text
    assert "matching major and minor versions" in text
    assert str(error) in text
    if injector_status:
        assert "status 1" in text
        assert "native injection failed" in text
    else:
        assert "PID injector completed" in text
        assert "injection failed" not in text
    respond.assert_called_once_with(raised.value)


def test_pid_attach_with_connection_does_not_report_diagnostic_history_as_failure(
    monkeypatch, start_client
):
    client = start_client()
    client._initialize_request = object()
    monkeypatch.setattr(client.channel, "send_event", Mock())
    monkeypatch.setattr(servers, "listener", _FakeListener("127.0.0.1", 5678))
    injected = []

    def inject(pid, args, on_output, session, sudo, diagnostics, on_error, request):
        assert isinstance(on_error.__self__, servers.InjectionStatus)
        diagnostics.attachment = _pid_attachment(pid)
        injected.append(diagnostics.attachment)
        session.pid_attach_attempt = diagnostics.attachment
        diagnostics.record_failure("Earlier remote-execution failure")
        diagnostics.record_exit(0)
        return pid

    server = SimpleNamespace(
        channel=Mock(),
        initialize=Mock(),
        capabilities={"supportsDataBreakpoints": False},
    )
    connection = SimpleNamespace(
        attach_to_session=Mock(
            side_effect=lambda session, **_: session.bind_server(server)
        )
    )
    monkeypatch.setattr(servers, "inject", inject)
    monkeypatch.setattr(servers, "wait_for_connection", Mock(return_value=connection))
    request = messaging.Request(
        client.channel, 1, "attach", messaging.MessageDict(None, {"processId": 12345})
    )

    assert client.attach_request(request) is messaging.NO_RESPONSE

    connection.attach_to_session.assert_called_once_with(
        client.session,
        pid_attach=injected[0],
        request=request,
    )
    assert not client.session.is_finalizing
    assert client.start_request is request


@pytest.mark.parametrize(
    "arguments,expected_args",
    [
        ({"processId": 12345}, []),
        ({"processId": 12345, "linuxAttachPreferLldb": False}, []),
        (
            {"processId": 12345, "linuxAttachPreferLldb": True},
            ["--linux-attach-prefer-lldb"],
        ),
        (
            {
                "processId": 12345,
                "debugpyArgs": ["--log-to", "logs"],
                "linuxAttachPreferLldb": True,
            },
            ["--log-to", "logs", "--linux-attach-prefer-lldb"],
        ),
        (
            {
                "processId": 12345,
                "debugpyArgs": ["--linux-attach-prefer-lldb"],
                "linuxAttachPreferLldb": True,
            },
            ["--linux-attach-prefer-lldb"],
        ),
    ],
)
def test_pid_attach_forwards_linux_attach_prefer_lldb(
    monkeypatch, start_client, arguments, expected_args
):
    client = start_client()
    client._initialize_request = object()
    monkeypatch.setattr(client.channel, "send_event", Mock())
    monkeypatch.setattr(servers, "listener", _FakeListener("127.0.0.1", 5678))
    seen_args = []

    def inject(pid, args, on_output, session, sudo, diagnostics, on_error, request):
        seen_args.append(list(args))
        diagnostics.attachment = _pid_attachment(pid)
        session.pid_attach_attempt = diagnostics.attachment
        diagnostics.finish_output()
        return pid

    server = SimpleNamespace(
        channel=Mock(),
        initialize=Mock(),
        capabilities={"supportsDataBreakpoints": False},
    )
    connection = SimpleNamespace(
        attach_to_session=Mock(
            side_effect=lambda session, **_: session.bind_server(server)
        )
    )
    monkeypatch.setattr(servers, "inject", inject)
    monkeypatch.setattr(servers, "wait_for_connection", Mock(return_value=connection))
    request = messaging.Request(
        client.channel, 1, "attach", messaging.MessageDict(None, arguments)
    )

    assert client.attach_request(request) is messaging.NO_RESPONSE
    assert seen_args == [expected_args]


@pytest.mark.parametrize("value", ["yes", 1, None, [], {}])
def test_pid_attach_rejects_non_bool_linux_attach_prefer_lldb(monkeypatch, value):
    client = _make_client()
    client._initialize_request = object()
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    inject = Mock()
    monkeypatch.setattr(servers, "inject", inject)
    request = messaging.Request(
        channel,
        1,
        "attach",
        messaging.MessageDict(
            None, {"processId": 12345, "linuxAttachPreferLldb": value}
        ),
    )
    request.arguments.message = request

    with pytest.raises(messaging.InvalidMessageError, match="linuxAttachPreferLldb"):
        client.attach_request(request)

    inject.assert_not_called()


@pytest.mark.parametrize(
    "outcome", ["connected", "timeout", "inject-error", "wait-error", "output-error"]
)
def test_pid_attach_always_closes_bootstrap_feedback(
    monkeypatch, start_client, outcome
):
    client = start_client()
    client._initialize_request = object()
    monkeypatch.setattr(client.channel, "send_event", Mock())
    monkeypatch.setattr(servers, "listener", _FakeListener("127.0.0.1", 5678))
    receiver = SimpleNamespace(close=Mock())
    diagnostic_history = []
    injection_statuses = []

    def inject(pid, args, on_output, session, sudo, diagnostics, on_error, request):
        assert isinstance(on_error.__self__, servers.InjectionStatus)
        diagnostics.attachment = _pid_attachment(pid)
        session.pid_attach_attempt = diagnostics.attachment
        injection_statuses.append(on_error.__self__)
        diagnostics._bootstrap_receiver = receiver
        diagnostics.record_failure("RuntimeError: bootstrap initialization failed")
        diagnostic_history.append(diagnostics)
        if outcome == "inject-error":
            raise RuntimeError("scheduling failed")
        return pid

    server = SimpleNamespace(
        channel=Mock(),
        initialize=Mock(),
        capabilities={"supportsDataBreakpoints": False},
    )
    connection = SimpleNamespace(
        attach_to_session=Mock(
            side_effect=lambda session, **_: session.bind_server(server)
        )
    )

    def wait(session, predicate, timeout, injection_status):
        assert injection_status is injection_statuses[0]
        receiver.close.assert_not_called()
        assert predicate(
            SimpleNamespace(
                pid=12345,
                pid_attach=diagnostic_history[0].attachment.attempt.correlation(),
            )
        )
        assert timeout == common.PROCESS_SPAWN_TIMEOUT
        if outcome == "wait-error":
            raise RuntimeError("connection wait interrupted")
        return None if outcome == "timeout" else connection

    monkeypatch.setattr(servers, "inject", inject)
    monkeypatch.setattr(servers, "wait_for_connection", wait)
    if outcome == "output-error":

        def send_event(event, body):
            if event == "debugpyWaitingForServer":
                raise messaging.NoMoreMessages(stream=client.channel.stream)

        monkeypatch.setattr(client.channel, "send_event", send_event)
    request = messaging.Request(
        client.channel, 1, "attach", messaging.MessageDict(None, {"processId": 12345})
    )
    monkeypatch.setattr(request, "respond", Mock())

    if outcome in ("timeout", "output-error", "inject-error"):
        with pytest.raises(messaging.MessageHandlingError) as raised:
            client.attach_request(request)
        if outcome == "timeout":
            assert "Timed out waiting" in str(raised.value)
            assert "bootstrap initialization failed" in str(raised.value)
        elif outcome == "inject-error":
            assert "scheduling failed" in str(raised.value)
            assert client.session.is_finalizing
            request.respond.assert_called_once_with(raised.value)
    elif outcome == "wait-error":
        with pytest.raises(RuntimeError, match="connection wait interrupted"):
            client.attach_request(request)
    else:
        client.attach_request(request)
        connection.attach_to_session.assert_called_once_with(
            client.session,
            pid_attach=diagnostic_history[0].attachment,
            request=request,
        )
        assert not client.session.is_finalizing

    receiver.close.assert_called_once()
    assert len(diagnostic_history) == 1


def _pid_attachment(pid):
    return SimpleNamespace(
        attempt=SimpleNamespace(
            id="unit-pid-attempt",
            history=[],
            remaining=lambda: common.PROCESS_SPAWN_TIMEOUT,
            correlation=lambda: {"pid": pid, "attempt": "unit-pid-attempt"},
        ),
        worker=None,
        error=None,
        wait=Mock(),
        close=Mock(),
        cancel=Mock(),
    )


def test_disconnect_request_closes_client_channel():
    # Regression coverage for https://github.com/microsoft/debugpy/pull/1859:
    # after responding to "disconnect", the adapter must close the client
    # channel from its own end rather than leaving the connection open.
    client = _make_client()
    request = _FakeRequest()

    client.disconnect_request(request)

    assert request.response == {}
    assert client.session.finalized is not None
    assert client.channel.closed is True
    assert client.restart_requested is False


def test_disconnect_request_passes_terminate_debuggee():
    client = _make_client()
    request = _FakeRequest({"terminateDebuggee": True})

    client.disconnect_request(request)

    why, terminate_debuggee = client.session.finalized
    assert terminate_debuggee is True
    assert client.channel.closed is True


@pytest.mark.parametrize("failure", [None, "response", "sockets", "unexpected"])
def test_stdio_disconnect_always_closes_connections(monkeypatch, failure):
    client = _make_client(using_stdio=True)
    stream = messaging.JsonIOStream(io.BytesIO(), io.BytesIO(), "client")
    client.channel = messaging.JsonMessageChannel(stream, client)
    request = messaging.Request(
        client.channel, 1, "disconnect", messaging.MessageDict(None, {})
    )
    respond = Mock(wraps=request.respond)
    monkeypatch.setattr(request, "respond", respond)
    stop_serving = Mock()
    monkeypatch.setattr(servers, "stop_serving", stop_serving)
    connections = [SimpleNamespace(channel=_FakeChannel()) for _ in range(2)]
    monkeypatch.setattr(servers, "connections", lambda: connections)
    if failure == "response":
        respond.side_effect = messaging.NoMoreMessages(stream=stream)
    elif failure == "sockets":
        stop_serving.side_effect = messaging.JsonIOError(stream=stream)
    elif failure == "unexpected":
        stop_serving.side_effect = RuntimeError("unexpected cleanup failure")

    if failure == "unexpected":
        with pytest.raises(RuntimeError, match="unexpected cleanup failure"):
            request._handle()
    else:
        request._handle()

    respond.assert_called_once_with({})
    stop_serving.assert_called_once_with()
    assert all(conn.channel.closed for conn in connections)
    assert client.channel._closed
    if failure == "response":
        assert request.response is None
    else:
        assert request.response.success


@pytest.mark.parametrize(
    "failure",
    [
        "transport_before_response",
        "transport_after_response",
        "unexpected_after_response",
    ],
)
def test_message_handler_errors_preserve_response(monkeypatch, failure):
    client = _make_client()
    stream = messaging.JsonIOStream(io.BytesIO(), io.BytesIO(), "client")
    client.channel = messaging.JsonMessageChannel(stream)
    request = messaging.Request(
        client.channel, 1, "test", messaging.MessageDict(None, {})
    )
    respond = Mock(wraps=request.respond)
    monkeypatch.setattr(request, "respond", respond)

    @components.Component.message_handler
    def handler(self, request):
        if failure != "transport_before_response":
            request.respond({})
        if failure == "unexpected_after_response":
            raise RuntimeError("unexpected handler failure")
        raise messaging.JsonIOError(stream=stream)

    client.channel.handlers = SimpleNamespace(
        test_request=lambda request: handler(client, request)
    )
    try:
        if failure == "unexpected_after_response":
            with pytest.raises(RuntimeError, match="unexpected handler failure"):
                request._handle()
        else:
            request._handle()

        respond.assert_called_once()
        assert request.response.success == (failure != "transport_before_response")
    finally:
        client.channel.close()


@pytest.mark.parametrize("shutdown", ["eof", "finalize", "launcher", "timeout"])
def test_server_eof_drains_continued_before_termination(monkeypatch, shutdown):
    received = []
    dispatch_pending = threading.Event()
    release_dispatch = threading.Event()
    session = sessions.Session()
    session.select_profile(
        sessions.SessionProfile.DEBUG_LAUNCH
        if shutdown == "launcher"
        else sessions.SessionProfile.DEBUG_ATTACH
    )
    session.client = SimpleNamespace(
        is_connected=True,
        client_id="vscode",
        start_request=None,
        restart_requested=False,
        channel=SimpleNamespace(send_event=lambda name, body: received.append(name)),
        propagate_after_start=lambda event: received.append(event.event),
    )
    payload = json.dumps(
        {
            "seq": 17,
            "type": "event",
            "event": "continued",
            "body": {"threadId": -2, "allThreadsContinued": True},
        }
    ).encode("utf-8")
    frame = f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii") + payload
    stream = messaging.JsonIOStream(io.BytesIO(frame), io.BytesIO(), "memory")
    connection = servers.Connection.__new__(servers.Connection)
    connection.pid, connection.ppid = 123456789, None
    connection.server = None
    connection._pending_execs = 0
    connection.disconnected = False
    channel = connection.channel = messaging.JsonMessageChannel(stream, connection)
    connection.server = servers.Server(session, connection)
    monkeypatch.setattr(servers, "_connections", [connection])
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", lambda: None)
    warning = Mock()
    monkeypatch.setattr(servers.log, "warning", warning)
    if shutdown == "timeout":
        monkeypatch.setattr(common, "PROCESS_EXIT_TIMEOUT", 0.01)
    else:
        wait_for = session.wait_for

        def allow_dispatch_while_waiting(*args, **kwargs):
            # Keep lookup pending until finalization actually waits for handlers.
            release_dispatch.set()
            return wait_for(*args, **kwargs)

        monkeypatch.setattr(session, "wait_for", allow_dispatch_while_waiting)

    get_handler = channel._get_handler_for

    def gated_get_handler(kind, name):
        if (kind, name) == ("event", "continued"):
            dispatch_pending.set()
            release_dispatch.wait()
        return get_handler(kind, name)

    monkeypatch.setattr(channel, "_get_handler_for", gated_get_handler)
    handler_thread = None
    try:
        channel.start()
        assert dispatch_pending.wait(5)
        handler_thread = channel._handler_thread
        channel._parser_thread.join(5)
        assert not channel._parser_thread.is_alive()
        assert channel._closed
        if shutdown == "launcher":
            launcher = launchers.Launcher.__new__(launchers.Launcher)
            launcher.session = session
            launcher.channel = _FakeChannel()
            launcher.is_connected = True
            launcher.exit_code = 0
            launcher.observers = [lambda *_: session.notify_changed()]
            session.launcher = launcher
            with session:
                launcher.terminated_event(
                    messaging.Event(launcher.channel, 1, "terminated", {})
                )
                launcher.disconnect()
        elif shutdown != "eof":
            with session:
                session.finalize("launcher disconnected", terminate_debuggee=False)
    finally:
        release_dispatch.set()
        if handler_thread is not None:
            handler_thread.join(5)
            assert not handler_thread.is_alive()

    if shutdown == "timeout":
        assert received == ["terminated"]
        warning.assert_called_once_with(
            "{0} timed out draining pending messages.", session.server
        )
    else:
        assert received == (
            ["continued", "exited", "terminated"]
            if shutdown == "launcher"
            else ["continued", "terminated"]
        )
        warning.assert_not_called()
    assert connection not in servers.connections()


def test_find_parent_session_returns_direct_match_without_walking_ancestors(
    monkeypatch,
):
    parent_pid = 100
    parent_session = object()
    monkeypatch.setattr(
        servers.sessions,
        "get",
        lambda pid: parent_session if pid == parent_pid else None,
    )
    _set_process_tree(monkeypatch, {})

    result = servers._find_parent_session(
        parent_pid,
        is_first_server=False,
    )

    assert result is parent_session


def test_find_parent_session_returns_match_beyond_intermediary_processes(
    monkeypatch,
):
    child_pid = 400
    intermediary_pid = 300
    parent_pid = 200
    parent_session = object()
    monkeypatch.setattr(
        servers.sessions,
        "get",
        lambda pid: parent_session if pid == parent_pid else None,
    )
    _set_process_tree(
        monkeypatch,
        {
            child_pid: intermediary_pid,
            intermediary_pid: parent_pid,
        },
    )

    result = servers._find_parent_session(
        child_pid,
        is_first_server=False,
    )

    assert result is parent_session


def test_find_parent_session_does_not_walk_ancestors_for_first_server(
    monkeypatch,
):
    child_pid = 300
    parent_pid = 200
    parent_session = object()
    monkeypatch.setattr(
        servers.sessions,
        "get",
        lambda pid: parent_session if pid == parent_pid else None,
    )
    _set_process_tree(monkeypatch, {child_pid: parent_pid})

    result = servers._find_parent_session(
        child_pid,
        is_first_server=True,
    )

    assert result is None


def test_server_connection_survives_concurrent_session_attachment(monkeypatch):
    pid = 1234
    stream = _FakeStream()
    channel = _FakeServerChannel(stream, pid)
    session = servers.sessions.Session()
    session.select_profile(sessions.SessionProfile.DEBUG_ATTACH)
    attachment_complete = threading.Event()
    connections = []
    errors = []

    def attach_like_a_client():
        try:
            connection = servers.wait_for_connection(
                session, lambda candidate: candidate.pid == pid
            )
            connection.attach_to_session(session)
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
        assert attachment_complete.wait(5)
        return session

    monkeypatch.setattr(servers.adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_connections", [])
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(
        servers.messaging.JsonIOStream, "from_socket", lambda *_: stream
    )
    monkeypatch.setattr(
        servers.messaging,
        "JsonMessageChannel",
        lambda *_: channel,
    )
    monkeypatch.setattr(servers.sessions, "get", get_session)

    attach_thread = threading.Thread(target=attach_like_a_client, daemon=True)
    connection_thread = threading.Thread(target=create_connection, daemon=True)
    attach_thread.start()
    connection_thread.start()
    attach_thread.join(5)
    connection_thread.join(5)

    assert not attach_thread.is_alive()
    assert not connection_thread.is_alive()
    assert not errors
    assert connections == [session.server.connection]
    assert channel.closed is False


def test_automatic_subprocess_waits_for_orphan_handshake_before_attach(monkeypatch):
    client = _make_client()
    client.session.pid = 100
    client.session.is_finalizing = True
    client.start_request = _FakeRequest(
        {"connect": {"host": "127.0.0.1", "port": 5678}}, command="attach"
    )
    child_pid = 200
    stream = _FakeStream()
    channel = _FakeServerChannel(stream, child_pid)
    attach_session = sessions.Session()
    attach_session.select_profile(sessions.SessionProfile.DEBUG_ATTACH)
    requests = []

    channel.request = Mock(
        return_value=_FakeMessage(
            {
                "process": _FakeMessage({"pid": child_pid, "ppid": client.session.pid}),
                "subprocessBootstrap": True,
            }
        )
    )

    def send_request(command, arguments=None):
        requests.append(command)
        (connection,) = servers.connections()
        # A late offer can finish publishing while orphan recovery is in progress.
        connection.allow_attach()
        assert servers.wait_for_connection(attach_session, lambda conn: True, 0) is None
        with pytest.raises(ValueError):
            connection.attach_to_session(attach_session)
        assert attach_session.server is None
        return SimpleNamespace(
            on_response=lambda callback: callback(None),
            wait_for_response=lambda: {},
        )

    channel.send_request = send_request
    monkeypatch.setattr(servers.adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_connections", [])
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(messaging.JsonIOStream, "from_socket", lambda *_: stream)
    monkeypatch.setattr(messaging, "JsonMessageChannel", lambda *_: channel)
    monkeypatch.setattr(
        sessions,
        "get",
        lambda pid: client.session if pid == client.session.pid else None,
    )

    connection = servers.Connection(object())

    channel.request.assert_called_once_with(
        "debugpyServerInfo", {"pidAttachVersion": 1}
    )
    assert requests == [
        "initialize",
        "attach",
        "configurationDone",
        "disconnect",
    ]
    assert client.channel.events == []
    ready = servers.wait_for_connection(attach_session, lambda conn: True, 0)
    assert ready is connection


def test_exec_offer_skipped_after_replacement_claim_does_not_finish_handoff(
    monkeypatch,
):
    client = _make_client()
    client.session.pid = pid = 1234
    done = threading.Event()
    previous = SimpleNamespace(
        pid=pid,
        process_replaced=True,
        _replacement_done=done,
        server=SimpleNamespace(session=client.session),
    )
    client.session.server = previous.server
    client.session.server.connection = previous
    stream = _FakeStream()
    channel = _FakeServerChannel(stream, pid)
    channel.request = Mock(
        return_value=_FakeMessage(
            {"process": _FakeMessage({"pid": pid}), "subprocessBootstrap": True}
        )
    )
    replacement_session = sessions.Session()
    replacement_session.select_profile(sessions.SessionProfile.DEBUG_ATTACH)
    allow_attach = servers.Connection.allow_attach

    def claim_after_publish(connection):
        allow_attach(connection)
        # Force the other session's claim before notify_of_subprocess checks availability.
        connection.attach_to_session(replacement_session)

    monkeypatch.setattr(servers.adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_connections", [previous])
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(messaging.JsonIOStream, "from_socket", lambda *_: stream)
    monkeypatch.setattr(messaging, "JsonMessageChannel", lambda *_: channel)
    monkeypatch.setattr(servers.Connection, "allow_attach", claim_after_publish)

    replacement = servers.Connection(object())

    assert replacement.server is replacement_session.server
    assert not done.is_set()
    channel.request.assert_called_once_with(
        "debugpyServerInfo", {"pidAttachVersion": 1}
    )
    replacement_session.finish_replacement_attach()
    assert done.is_set()


def test_exec_replacement_arriving_after_expiry_uses_orphan_recovery(monkeypatch):
    client = _make_client()
    client.session.pid = pid = 1234
    client.start_request = _FakeRequest(
        {"connect": {"host": "127.0.0.1", "port": 5678}}, command="attach"
    )
    previous = servers.Connection.__new__(servers.Connection)
    previous.pid = pid
    previous._pending_execs = 1
    previous._replacement_done = Mock(spec=threading.Event)
    previous._replacement_done.wait.return_value = False
    server = servers.Server.__new__(servers.Server)
    server.connection = previous
    server.session = client.session
    previous.server = client.session.server = server

    stream = _FakeStream()
    channel = _FakeServerChannel(stream, pid)
    channel.request = Mock(
        return_value=_FakeMessage(
            {"process": _FakeMessage({"pid": pid}), "subprocessBootstrap": True}
        )
    )
    channel.send_request = Mock(
        return_value=SimpleNamespace(
            on_response=lambda callback: callback(None),
            wait_for_response=lambda: {},
        )
    )
    monkeypatch.setattr(servers.adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_connections", [previous])
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(messaging.JsonIOStream, "from_socket", lambda *_: stream)
    monkeypatch.setattr(messaging, "JsonMessageChannel", lambda *_: channel)
    monkeypatch.setattr(
        sessions, "get", lambda candidate: client.session if candidate == pid else None
    )

    def accept_before_finalization(component):
        assert component is server
        previous._replacement_done.wait.assert_called_once_with(timeout=30)
        assert previous not in servers.connections()
        assert not client.session.is_finalizing
        replacement = servers.Connection(object())
        assert replacement.replaces is None
        assert client.channel.events == []
        assert [call.args[0] for call in channel.send_request.call_args_list] == [
            "initialize",
            "attach",
            "configurationDone",
            "disconnect",
        ]
        assert replacement.can_attach

    monkeypatch.setattr(components.Component, "disconnect", accept_before_finalization)
    server.disconnect()


def test_first_server_early_disconnect_unblocks_wait_until_disconnected(monkeypatch):
    s_adapter, s_debuggee = socket.socketpair()
    debuggee_done = threading.Event()
    disconnect_ran = threading.Event()
    wait_returned = threading.Event()

    def run_debuggee():
        stream = messaging.JsonIOStream.from_socket(s_debuggee, "Debuggee")
        ch = messaging.JsonMessageChannel(stream)

        class Handlers:
            def debugpyServerInfo_request(self, req):
                req.respond({"process": {"pid": 4321}})
                ch.close()
                debuggee_done.set()
                return messaging.NO_RESPONSE

        ch.handlers = Handlers()
        ch.start()
        try:
            assert debuggee_done.wait(5)
            ch.wait(timeout=5)
        finally:
            ch.close()

    orig_disconnect = servers.Connection.disconnect

    def track_disconnect(self):
        try:
            orig_disconnect(self)
        finally:
            disconnect_ran.set()

    orig_request = messaging.JsonMessageChannel.request

    def wait_for_disconnect_after_info(self, command, arguments=None):
        result = orig_request(self, command, arguments)
        if command == "debugpyServerInfo":
            assert disconnect_ran.wait(5)
        return result

    notify_parent = Mock()
    unblock_orphan = Mock()
    swallow_exception = Mock()

    monkeypatch.setattr(servers.adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_connections", [])
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(servers.Connection, "disconnect", track_disconnect)
    monkeypatch.setattr(servers.Connection, "_notify_parent", notify_parent)
    monkeypatch.setattr(
        servers.Connection, "_unblock_orphaned_subprocess", unblock_orphan
    )
    monkeypatch.setattr(servers.log, "swallow_exception", swallow_exception)
    monkeypatch.setattr(
        messaging.JsonMessageChannel, "request", wait_for_disconnect_after_info
    )

    debuggee_thread = threading.Thread(target=run_debuggee, daemon=True)
    wait_thread = threading.Thread(
        target=lambda: (servers.wait_until_disconnected(), wait_returned.set()),
        daemon=True,
    )
    debuggee_thread.start()
    wait_thread.start()
    try:
        conn = servers.Connection(s_adapter)
        assert wait_returned.wait(5), "wait_until_disconnected() hung"
        assert conn.disconnected is True
        assert conn.can_attach is False
        assert servers.connections() == []
        notify_parent.assert_not_called()
        unblock_orphan.assert_not_called()
        swallow_exception.assert_not_called()
    finally:
        servers.dont_wait_for_first_connection()
        wait_thread.join(5)
        debuggee_thread.join(5)
        s_adapter.close()
        s_debuggee.close()


def test_secondary_server_early_disconnect_keeps_wait_until_disconnected_waiting(
    monkeypatch,
):
    existing = servers.Connection.__new__(servers.Connection)
    existing.pid = 100
    existing.server = None
    existing._pending_execs = 0
    existing.disconnected = False

    stream = _FakeStream()
    channel = _FakeServerChannel(stream, 200)

    def request(command, arguments=None):
        assert command == "debugpyServerInfo"
        channel.handlers.disconnect()
        return _FakeMessage({"process": _FakeMessage({"pid": 200})})

    channel.request = request

    def make_channel(_stream, handlers):
        channel.handlers = handlers
        return channel

    class TrackingEvent(threading.Event):
        def __init__(self):
            super().__init__()
            self.wait_calls = 0
            self.second_wait = threading.Event()

        def wait(self, timeout=None):
            self.wait_calls += 1
            if self.wait_calls == 2:
                self.second_wait.set()
            return super().wait(timeout)

    tracked_event = TrackingEvent()
    wait_returned = threading.Event()

    monkeypatch.setattr(servers.adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_connections", [existing])
    monkeypatch.setattr(servers, "_connections_changed", tracked_event)
    monkeypatch.setattr(messaging.JsonIOStream, "from_socket", lambda *_: stream)
    monkeypatch.setattr(messaging, "JsonMessageChannel", make_channel)

    wait_thread = threading.Thread(
        target=lambda: (servers.wait_until_disconnected(), wait_returned.set()),
        daemon=True,
    )
    wait_thread.start()
    try:
        conn = servers.Connection(object())
        assert conn.disconnected is True
        assert servers.connections() == [existing]
        assert tracked_event.second_wait.wait(5)
        assert not wait_returned.is_set()
        assert wait_thread.is_alive()

        existing.disconnect()
        assert wait_returned.wait(5)
        assert servers.connections() == []
    finally:
        servers.dont_wait_for_first_connection()
        wait_thread.join(5)


def test_ordinary_server_connection_registers_atomically_without_pid_attach_error(
    monkeypatch,
):
    stream = _FakeStream()
    channel = _FakeServerChannel(stream, 300)

    def make_channel(_stream, handlers):
        channel.handlers = handlers
        return channel

    real_lock = threading.RLock()
    release_observations = []

    class HookedLock:
        def __enter__(self):
            real_lock.acquire()
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            real_lock.release()
            conn = channel.handlers
            if conn is not None and len(release_observations) == 0:
                release_observations.append(
                    (conn.receipt_complete, servers._connections_changed.is_set())
                )
                conn.disconnect()
            return False

    swallow_exception = Mock()

    monkeypatch.setattr(servers.adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_lock", HookedLock())
    monkeypatch.setattr(servers, "_connections", [])
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(servers.log, "swallow_exception", swallow_exception)
    monkeypatch.setattr(messaging.JsonIOStream, "from_socket", lambda *_: stream)
    monkeypatch.setattr(messaging, "JsonMessageChannel", make_channel)
    monkeypatch.setattr(sessions, "get", lambda _pid: None)

    conn = servers.Connection(object())

    assert release_observations == [(True, True)]
    assert conn.disconnected is True
    assert servers.connections() == []
    swallow_exception.assert_not_called()


def test_pid_attach_connection_disconnect_during_acceptance_cleans_up_and_unblocks(
    monkeypatch,
):
    candidate = {
        "version": 1,
        "backend": "remote_exec",
        "owner": "cli",
        "pid": 400,
        "generation": 0,
        "attempt": "attempt-1",
        "identity": [400],
    }
    stream = _FakeStream()
    channel = _FakeServerChannel(stream, 400)
    seen_during_acceptance = []

    def request(command, arguments=None):
        if command == "debugpyServerInfo":
            return _FakeMessage(
                {
                    "process": _FakeMessage({"pid": 400}),
                    "pidAttach": candidate,
                }
            )
        assert command == "debugpyAttachAccepted"
        conn = channel.handlers
        seen_during_acceptance.append(
            (conn in servers.connections(), conn.receipt_complete, conn.can_attach)
        )
        conn.disconnect()
        return {"pidAttach": candidate}

    channel.request = request

    def make_channel(_stream, handlers):
        channel.handlers = handlers
        return channel

    swallowed_errors = []

    def record_swallow(*_args, **_kwargs):
        swallowed_errors.append(sys.exc_info()[1])

    wait_returned = threading.Event()

    monkeypatch.setattr(servers.adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_connections", [])
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(servers.log, "swallow_exception", record_swallow)
    monkeypatch.setattr(messaging.JsonIOStream, "from_socket", lambda *_: stream)
    monkeypatch.setattr(messaging, "JsonMessageChannel", make_channel)

    wait_thread = threading.Thread(
        target=lambda: (servers.wait_until_disconnected(), wait_returned.set()),
        daemon=True,
    )
    wait_thread.start()
    try:
        conn = servers.Connection(object())
        assert wait_returned.wait(5)
        assert seen_during_acceptance == [(True, False, False)]
        assert conn.disconnected is True
        assert conn.receipt_complete is False
        assert conn.can_attach is False
        assert servers.connections() == []
        assert channel.closed is True
        assert len(swallowed_errors) == 1
        assert isinstance(swallowed_errors[0], RuntimeError)
        assert "PID attach connection disconnected during acceptance" in str(
            swallowed_errors[0]
        )
    finally:
        servers.dont_wait_for_first_connection()
        wait_thread.join(5)


@pytest.mark.parametrize(
    "on_terminate,expected",
    [("SIGTERM", {}), ("KeyboardInterrupt", {"onTerminate": "KeyboardInterrupt"})],
)
@pytest.mark.parametrize(
    "connection_ppid,parent_pids",
    [
        pytest.param(100, {}, id="direct-child"),
        pytest.param(
            300,
            {
                300: 200,
                200: 100,
            },
            id="grandchild-through-intermediary",
        ),
    ],
)
def test_configuration_done_notifies_queued_descendant_once(
    monkeypatch,
    connection_ppid,
    parent_pids,
    on_terminate,
    expected,
):
    parent_pid = 100
    child_pid = 400
    adapter_host = "127.0.0.1"
    adapter_port = 5678
    client = _make_client()
    client.session.pid = parent_pid
    client.session.server = SimpleNamespace(channel=_FakeChannel())
    client.start_request = _FakeRequest(
        {
            "name": "Parent",
            "type": "python",
            "request": "launch",
            "onTerminate": on_terminate,
            "connect": {
                "host": adapter_host,
                "port": adapter_port,
            },
        },
        command="launch",
    )
    connection = _FakeConnection(child_pid, connection_ppid)
    configuration_done = _FakeRequest(command="configurationDone")
    monkeypatch.setattr(servers, "connections", lambda: [connection])
    monkeypatch.setattr(
        servers.sessions,
        "get",
        lambda pid: client.session if pid == parent_pid else None,
    )
    _set_process_tree(monkeypatch, parent_pids)

    client.configurationDone_request(configuration_done)

    assert client.channel.events == [
        (
            "debugpyAttach",
            {
                "name": "Subprocess {0}".format(child_pid),
                "type": "python",
                "connect": {
                    "host": adapter_host,
                    "port": adapter_port,
                },
                "subProcessId": child_pid,
                "request": "attach",
                **expected,
            },
        )
    ]
    assert connection in client.known_subprocesses
    assert configuration_done.response == {}
    assert client.start_request.response == {}


@pytest.mark.parametrize(
    "env,expected_process,expected_terminal",
    [
        ({}, 15.0, 180.0),
        ({"DEBUGPY_TERMINAL_SPAWN_TIMEOUT": "60"}, 15.0, 60.0),
        ({"DEBUGPY_TERMINAL_SPAWN_TIMEOUT": "0"}, 15.0, None),
        ({"DEBUGPY_PROCESS_SPAWN_TIMEOUT": "0"}, None, None),
        ({"DEBUGPY_PROCESS_SPAWN_TIMEOUT": "2"}, 2.0, 2.0),
        (
            {
                "DEBUGPY_PROCESS_SPAWN_TIMEOUT": "1",
                "DEBUGPY_TERMINAL_SPAWN_TIMEOUT": "10",
            },
            1.0,
            10.0,
        ),
    ],
)
def test_terminal_spawn_timeout_env_resolution(
    env, expected_process, expected_terminal
):
    process_timeout = common._parse_timeout_env(
        env, "DEBUGPY_PROCESS_SPAWN_TIMEOUT", common._DEFAULT_PROCESS_SPAWN_TIMEOUT
    )
    terminal_timeout = common._resolve_terminal_spawn_timeout(env, process_timeout)
    assert process_timeout == expected_process
    assert terminal_timeout == expected_terminal


@pytest.mark.parametrize(
    "console,sudo,config_timeout,expected",
    [
        ("internalConsole", False, (), 15.0),
        ("internalConsole", False, 45.0, 15.0),
        ("internalConsole", True, (), None),
        ("integratedTerminal", False, (), 180.0),
        ("externalTerminal", False, (), 180.0),
        ("integratedTerminal", True, (), None),
        ("integratedTerminal", False, 45.0, 45.0),
        ("integratedTerminal", False, None, None),
        ("integratedTerminal", True, 30.0, 30.0),
    ],
)
def test_resolve_launcher_connect_timeout_precedence(
    monkeypatch, console, sudo, config_timeout, expected
):
    monkeypatch.setattr(common, "PROCESS_SPAWN_TIMEOUT", 15.0)
    monkeypatch.setattr(common, "TERMINAL_SPAWN_TIMEOUT", 180.0)
    assert (
        launchers._resolve_launcher_connect_timeout(console, sudo, config_timeout)
        == expected
    )


@pytest.mark.parametrize(
    "value", [True, False, None, "10", -1, -0.1, float("inf"), float("nan"), []]
)
def test_invalid_terminal_launch_timeout_rejected_before_acquisition(
    monkeypatch, value
):
    client = _make_client()
    client._initialize_request = object()
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    spawn = Mock()
    serve = Mock()
    monkeypatch.setattr(launchers, "spawn_debuggee", spawn)
    monkeypatch.setattr(servers, "serve", serve)
    monkeypatch.setattr(servers, "connections", lambda: [])
    request = messaging.Request(
        channel,
        1,
        "launch",
        messaging.MessageDict(
            None, {"program": "app.py", "terminalLaunchTimeout": value}
        ),
    )
    request.arguments.message = request

    with pytest.raises(messaging.InvalidMessageError, match="terminalLaunchTimeout"):
        client.launch_request(request)

    assert client.session.profile is None
    serve.assert_not_called()
    spawn.assert_not_called()


@pytest.mark.parametrize(
    "raw_value,expected",
    [
        (None, ()),
        (0, None),
        (0.0, None),
        (45, 45.0),
        (12.5, 12.5),
    ],
)
def test_valid_terminal_launch_timeout_forwarded_to_spawn_debuggee(
    monkeypatch, raw_value, expected
):
    client = _make_client()
    client._initialize_request = object()
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=Mock())
    )
    client.channel = channel
    captured = {}

    def spawn(session, request, *args):
        captured["terminal_launch_timeout"] = args[-1]
        session.bind_launcher(SimpleNamespace(is_connected=True))

    monkeypatch.setattr(launchers, "spawn_debuggee", spawn)
    monkeypatch.setattr(servers, "serve", Mock())
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", Mock())
    monkeypatch.setattr(servers, "connections", lambda: [])

    payload = {"program": "app.py", "noDebug": True}
    if raw_value is not None:
        payload["terminalLaunchTimeout"] = raw_value
    request = messaging.Request(
        channel, 1, "launch", messaging.MessageDict(None, payload)
    )
    client.launch_request(request)

    assert request.response.success
    assert captured["terminal_launch_timeout"] == expected


def test_client_request_releases_session_lock_for_concurrent_server_events(monkeypatch):
    monkeypatch.setattr(clients.adapter, "access_token", None)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_lock", threading.RLock())
    monkeypatch.setattr(servers, "_connections", [])
    monkeypatch.setattr(servers, "_connections_changed", threading.Event())
    monkeypatch.setattr(sessions, "_lock", threading.RLock())
    monkeypatch.setattr(sessions, "_sessions", set())
    monkeypatch.setattr(sessions, "_sessions_changed", threading.Event())
    for module in clients, launchers, servers:
        monkeypatch.setattr(module, "listener", None, raising=False)

    client_sock, client_peer_sock = socket.socketpair()
    server_sock, server_peer_sock = socket.socketpair()

    client_saw_thread_event = threading.Event()
    received_events = []

    class IdeHandlers:
        def thread_event(self, event):
            received_events.append((event.event, dict(event.body)))
            client_saw_thread_event.set()

        def event(self, event):
            pass

    class DebuggeeHandlers:
        def debugpyServerInfo_request(self, request):
            return {"process": {"pid": 424242, "ppid": 1}}

        def threads_request(self, request):
            server_peer.send_event("thread", {"reason": "started", "threadId": 7})
            assert client_saw_thread_event.wait(2), (
                "Server event blocked on session lock while Client.request awaited response"
            )
            return {"threads": [{"id": 7, "name": "MainThread"}]}

        def customFail_request(self, request):
            raise request.isnt_valid("bad custom argument")

        def disconnect_request(self, request):
            return {}

        def event(self, event):
            pass

    ide = messaging.JsonMessageChannel(
        messaging.JsonIOStream.from_socket(client_peer_sock, "IDE"),
        IdeHandlers(),
    )
    server_peer = messaging.JsonMessageChannel(
        messaging.JsonIOStream.from_socket(server_peer_sock, "Debuggee"),
        DebuggeeHandlers(),
    )
    ide.start()
    server_peer.start()

    client = None
    connection = None
    try:
        client = clients.Client(client_sock)
        connection = servers.Connection(server_sock)
        with client.session:
            client.session.select_profile(sessions.SessionProfile.DEBUG_ATTACH)
            connection.attach_to_session(client.session)
            client._deferred_events = None
            client.has_started = True

        resp = ide.request("threads")
        assert resp == {"threads": [{"id": 7, "name": "MainThread"}]}
        assert received_events == [("thread", {"reason": "started", "threadId": 7})]

        with pytest.raises(messaging.InvalidMessageError, match="bad custom argument"):
            ide.request("customFail")
    finally:
        try:
            ide.close()
            if client is not None:
                client.channel.close()
                client.channel.wait(timeout=5)
        finally:
            try:
                server_peer.close()
                if connection is not None:
                    connection.channel.close()
                    connection.channel.wait(timeout=5)
            finally:
                try:
                    ide.wait(timeout=5)
                finally:
                    try:
                        server_peer.wait(timeout=5)
                    finally:
                        client_sock.close()
                        client_peer_sock.close()
                        server_sock.close()
                        server_peer_sock.close()

    assert not sessions._sessions
    assert not servers._connections


def test_initialize_advertises_cancel_and_cancel_request_succeeds(start_client):
    client = start_client()
    init_request = messaging.Request(
        client.channel,
        1,
        "initialize",
        messaging.MessageDict(None, {"clientID": "vscode"}),
    )
    capabilities = client.initialize_request(init_request)

    assert capabilities["supportsCancelRequest"] is True
    assert "supportsCancelRequest" not in clients.adapter.CAPABILITIES

    cancel_request = messaging.Request(
        client.channel,
        2,
        "cancel",
        messaging.MessageDict(None, {"requestId": 99}),
    )
    assert client.cancel_request(cancel_request) == {}


def test_session_wait_for_does_not_leak_timeout_thread():
    session = sessions.Session()
    ready = False

    def signal_ready():
        nonlocal ready
        time.sleep(0.05)
        with session:
            ready = True
            session.notify_changed()

    worker = threading.Thread(target=signal_ready, daemon=True)
    worker.start()
    try:
        assert session.wait_for(lambda: ready, timeout=60) is True
    finally:
        worker.join(5)

    assert not any(
        t.name == "Session.wait_for() timeout" and t.is_alive()
        for t in threading.enumerate()
    )


@contextlib.contextmanager
def _socket_channel_pair():
    left_sock, right_sock = socket.socketpair()
    left_stream = messaging.JsonIOStream.from_socket(left_sock, name="adapter-side")
    right_stream = messaging.JsonIOStream.from_socket(right_sock, name="client-side")
    handlers = SimpleNamespace(
        request=lambda _req: {},
        event=lambda _ev: None,
        disconnect=lambda: None,
    )
    adapter_channel = messaging.JsonMessageChannel(left_stream, handlers=handlers)
    adapter_channel.start()
    try:
        yield adapter_channel, right_stream
    finally:
        adapter_channel.close()
        right_stream.close()
        adapter_channel.wait(timeout=5, wait_for_handlers=False)


def _make_wait_session(adapter_channel, *, supports_progress=True):
    session = sessions.Session()
    session.select_profile(sessions.SessionProfile.DEBUG_LAUNCH)
    client_stub = SimpleNamespace(
        channel=adapter_channel,
        capabilities={
            "supportsRunInTerminalRequest": True,
            "supportsProgressReporting": supports_progress,
        },
        is_connected=True,
    )
    session.bind_client(client_stub)
    start_request = messaging.Request(
        adapter_channel,
        7,
        "launch",
        messaging.MessageDict(None, {"program": "app.py"}),
    )
    return session, start_request


def test_terminal_wait_succeeds_past_process_spawn_timeout_and_emits_progress(
    monkeypatch,
):
    monkeypatch.setattr(common, "PROCESS_SPAWN_TIMEOUT", 0.1)
    monkeypatch.setattr(common, "TERMINAL_SPAWN_TIMEOUT", 5.0)

    with _socket_channel_pair() as (adapter_channel, peer_stream):
        session, start_request = _make_wait_session(
            adapter_channel, supports_progress=True
        )
        progress_id = f"debugpy.launcher.{session.id}.{start_request.seq}"
        wait_state = launchers._LauncherWaitState(start_request.seq, progress_id)
        received_events = []

        def fake_client():
            msg = peer_stream.read_json()
            assert msg["command"] == "runInTerminal"
            peer_stream.write_json(
                {
                    "seq": 1,
                    "type": "response",
                    "request_seq": msg["seq"],
                    "command": "runInTerminal",
                    "success": True,
                    "body": {},
                }
            )
            start_ev = peer_stream.read_json()
            received_events.append(start_ev)
            session.bind_launcher(SimpleNamespace(is_connected=True))
            end_ev = peer_stream.read_json()
            received_events.append(end_ev)

        peer_thread = threading.Thread(target=fake_client, daemon=True)
        peer_thread.start()
        try:
            with adapter_channel.watch_incoming(
                lambda m: wait_state.observe_incoming(m, session)
            ):
                adapter_channel.send_request(
                    "runInTerminal",
                    {"kind": "integrated", "args": ["python"]},
                    on_before_send=wait_state.set_run_in_terminal_request,
                )
                launchers._wait_for_launcher_connection(
                    session,
                    start_request,
                    "integratedTerminal",
                    False,
                    5.0,
                    wait_state,
                )
        finally:
            peer_thread.join(5)

        assert not peer_thread.is_alive()
        assert len(received_events) == 2
        assert received_events[0]["event"] == "progressStart"
        assert received_events[0]["body"]["progressId"] == progress_id
        assert received_events[0]["body"]["cancellable"] is True
        assert received_events[0]["body"]["requestId"] == start_request.seq
        assert received_events[1]["event"] == "progressEnd"
        assert received_events[1]["body"]["progressId"] == progress_id


@pytest.mark.parametrize("mode", ["unsupported", "fast_connect"])
def test_terminal_wait_skips_progress_when_unsupported_or_fast(monkeypatch, mode):
    monkeypatch.setattr(
        common, "PROCESS_SPAWN_TIMEOUT", 0.1 if mode == "unsupported" else 5.0
    )
    monkeypatch.setattr(common, "TERMINAL_SPAWN_TIMEOUT", 5.0)

    with _socket_channel_pair() as (adapter_channel, peer_stream):
        session, start_request = _make_wait_session(
            adapter_channel, supports_progress=(mode == "fast_connect")
        )
        wait_state = launchers._LauncherWaitState(start_request.seq, "prog-1")
        sent_events = []
        orig_send_event = adapter_channel.send_event

        def record_event(event, body=None, **kwargs):
            sent_events.append((event, body))
            return orig_send_event(event, body, **kwargs)

        monkeypatch.setattr(adapter_channel, "send_event", record_event)

        def fake_client():
            msg = peer_stream.read_json()
            peer_stream.write_json(
                {
                    "seq": 1,
                    "type": "response",
                    "request_seq": msg["seq"],
                    "command": "runInTerminal",
                    "success": True,
                    "body": {},
                }
            )
            if mode == "unsupported":
                time.sleep(0.2)
            session.bind_launcher(SimpleNamespace(is_connected=True))

        peer_thread = threading.Thread(target=fake_client, daemon=True)
        peer_thread.start()
        try:
            with adapter_channel.watch_incoming(
                lambda m: wait_state.observe_incoming(m, session)
            ):
                adapter_channel.send_request(
                    "runInTerminal",
                    {"kind": "integrated", "args": ["python"]},
                    on_before_send=wait_state.set_run_in_terminal_request,
                )
                launchers._wait_for_launcher_connection(
                    session,
                    start_request,
                    "integratedTerminal",
                    False,
                    5.0,
                    wait_state,
                )
        finally:
            peer_thread.join(5)

        assert not peer_thread.is_alive()
        assert sent_events == []


def test_terminal_wait_fails_fast_on_run_in_terminal_error():
    with _socket_channel_pair() as (adapter_channel, peer_stream):
        session, start_request = _make_wait_session(adapter_channel)
        wait_state = launchers._LauncherWaitState(start_request.seq, "prog-err")

        def fake_client():
            msg = peer_stream.read_json()
            peer_stream.write_json(
                {
                    "seq": 1,
                    "type": "response",
                    "request_seq": msg["seq"],
                    "command": "runInTerminal",
                    "success": False,
                    "message": "Terminal failed to spawn",
                }
            )

        peer_thread = threading.Thread(target=fake_client, daemon=True)
        peer_thread.start()
        started = time.monotonic()
        try:
            with adapter_channel.watch_incoming(
                lambda m: wait_state.observe_incoming(m, session)
            ):
                adapter_channel.send_request(
                    "runInTerminal",
                    {"kind": "integrated", "args": ["python"]},
                    on_before_send=wait_state.set_run_in_terminal_request,
                )
                with pytest.raises(
                    messaging.MessageHandlingError, match="Terminal failed to spawn"
                ):
                    launchers._wait_for_launcher_connection(
                        session,
                        start_request,
                        "integratedTerminal",
                        False,
                        30.0,
                        wait_state,
                    )
        finally:
            peer_thread.join(5)

        assert time.monotonic() - started < 5.0


@pytest.mark.parametrize(
    "console,pid_field,expected_match",
    [
        ("integratedTerminal", "shellProcessId", "Terminal shell"),
        ("externalTerminal", "processId", "Launcher process"),
    ],
)
def test_terminal_wait_fails_fast_when_tracked_pid_exits(
    console, pid_field, expected_match
):
    short_proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(0.1)"]
    )
    try:
        with _socket_channel_pair() as (adapter_channel, peer_stream):
            session, start_request = _make_wait_session(adapter_channel)
            wait_state = launchers._LauncherWaitState(start_request.seq, "prog-pid")

            def fake_client():
                msg = peer_stream.read_json()
                peer_stream.write_json(
                    {
                        "seq": 1,
                        "type": "response",
                        "request_seq": msg["seq"],
                        "command": "runInTerminal",
                        "success": True,
                        "body": {pid_field: short_proc.pid},
                    }
                )

            peer_thread = threading.Thread(target=fake_client, daemon=True)
            peer_thread.start()
            started = time.monotonic()
            try:
                with adapter_channel.watch_incoming(
                    lambda m: wait_state.observe_incoming(m, session)
                ):
                    adapter_channel.send_request(
                        "runInTerminal",
                        {"kind": "integrated", "args": ["python"]},
                        on_before_send=wait_state.set_run_in_terminal_request,
                    )
                    with pytest.raises(
                        messaging.MessageHandlingError, match=expected_match
                    ):
                        launchers._wait_for_launcher_connection(
                            session,
                            start_request,
                            console,
                            False,
                            30.0,
                            wait_state,
                        )
            finally:
                peer_thread.join(5)

            assert time.monotonic() - started < 5.0
    finally:
        short_proc.wait(timeout=5)


def test_external_terminal_ignores_exited_shell_pid():
    short_proc = subprocess.Popen([sys.executable, "-c", "pass"])
    short_proc.wait(timeout=5)

    with _socket_channel_pair() as (adapter_channel, peer_stream):
        session, start_request = _make_wait_session(adapter_channel)
        wait_state = launchers._LauncherWaitState(start_request.seq, "prog-ext")

        def fake_client():
            msg = peer_stream.read_json()
            peer_stream.write_json(
                {
                    "seq": 1,
                    "type": "response",
                    "request_seq": msg["seq"],
                    "command": "runInTerminal",
                    "success": True,
                    "body": {"shellProcessId": short_proc.pid},
                }
            )
            time.sleep(0.4)
            session.bind_launcher(SimpleNamespace(is_connected=True))

        peer_thread = threading.Thread(target=fake_client, daemon=True)
        peer_thread.start()
        try:
            with adapter_channel.watch_incoming(
                lambda m: wait_state.observe_incoming(m, session)
            ):
                adapter_channel.send_request(
                    "runInTerminal",
                    {"kind": "external", "args": ["python"]},
                    on_before_send=wait_state.set_run_in_terminal_request,
                )
                launchers._wait_for_launcher_connection(
                    session,
                    start_request,
                    "externalTerminal",
                    False,
                    5.0,
                    wait_state,
                )
        finally:
            peer_thread.join(5)

        assert session.launcher is not None


def test_internal_console_wait_fails_fast_when_popen_exits():
    proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(42)"])
    try:
        with _socket_channel_pair() as (adapter_channel, _peer_stream):
            session, start_request = _make_wait_session(adapter_channel)
            wait_state = launchers._LauncherWaitState(start_request.seq, "prog-int")
            started = time.monotonic()
            with adapter_channel.watch_incoming(
                lambda m: wait_state.observe_incoming(m, session)
            ):
                with pytest.raises(
                    messaging.MessageHandlingError,
                    match="exited with code 42 before connecting",
                ):
                    launchers._wait_for_launcher_connection(
                        session,
                        start_request,
                        "internalConsole",
                        False,
                        30.0,
                        wait_state,
                        launcher_proc=proc,
                    )
            assert time.monotonic() - started < 5.0
    finally:
        proc.wait(timeout=5)


@pytest.mark.parametrize(
    "abort_kind,expected_match",
    [
        ("cancel_by_progress", "cancelled"),
        ("cancel_by_request", "cancelled"),
        ("disconnect", 'Client sent "disconnect"'),
        ("terminate", 'Client sent "terminate"'),
        ("eof", "Client disconnected"),
    ],
    ids=["cancel_by_progress", "cancel_by_request", "disconnect", "terminate", "eof"],
)
def test_terminal_wait_aborts_immediately_even_under_sudo(
    monkeypatch, abort_kind, expected_match
):
    monkeypatch.setattr(common, "PROCESS_SPAWN_TIMEOUT", 0.05)

    with _socket_channel_pair() as (adapter_channel, peer_stream):
        session, start_request = _make_wait_session(
            adapter_channel, supports_progress=True
        )
        progress_id = f"debugpy.launcher.{session.id}.{start_request.seq}"
        wait_state = launchers._LauncherWaitState(start_request.seq, progress_id)
        received_events = []

        def fake_client():
            msg = peer_stream.read_json()
            peer_stream.write_json(
                {
                    "seq": 1,
                    "type": "response",
                    "request_seq": msg["seq"],
                    "command": "runInTerminal",
                    "success": True,
                    "body": {},
                }
            )
            start_ev = peer_stream.read_json()
            received_events.append(start_ev)
            if abort_kind == "cancel_by_progress":
                peer_stream.write_json(
                    {
                        "seq": 2,
                        "type": "request",
                        "command": "cancel",
                        "arguments": {"progressId": progress_id},
                    }
                )
            elif abort_kind == "cancel_by_request":
                peer_stream.write_json(
                    {
                        "seq": 2,
                        "type": "request",
                        "command": "cancel",
                        "arguments": {"requestId": start_request.seq},
                    }
                )
            elif abort_kind in ("disconnect", "terminate"):
                peer_stream.write_json(
                    {
                        "seq": 2,
                        "type": "request",
                        "command": abort_kind,
                        "arguments": {},
                    }
                )
            elif abort_kind == "eof":
                peer_stream.close()
                return

            while True:
                try:
                    incoming = peer_stream.read_json()
                except messaging.NoMoreMessages:
                    break
                if incoming.get("event") == "progressEnd":
                    received_events.append(incoming)
                    break

        peer_thread = threading.Thread(target=fake_client, daemon=True)
        peer_thread.start()
        started = time.monotonic()
        try:
            with adapter_channel.watch_incoming(
                lambda m: wait_state.observe_incoming(m, session)
            ):
                adapter_channel.send_request(
                    "runInTerminal",
                    {"kind": "integrated", "args": ["python"]},
                    on_before_send=wait_state.set_run_in_terminal_request,
                )
                with pytest.raises(
                    messaging.MessageHandlingError, match=expected_match
                ):
                    launchers._wait_for_launcher_connection(
                        session,
                        start_request,
                        "integratedTerminal",
                        True,
                        None,
                        wait_state,
                    )
        finally:
            peer_thread.join(5)

        assert time.monotonic() - started < 5.0
        assert received_events[0]["event"] == "progressStart"
        if abort_kind != "eof":
            assert received_events[1]["event"] == "progressEnd"


def test_terminal_wait_grants_post_response_window_after_slow_run_in_terminal(
    monkeypatch,
):
    monkeypatch.setattr(common, "PROCESS_SPAWN_TIMEOUT", 0.6)

    with _socket_channel_pair() as (adapter_channel, peer_stream):
        session, start_request = _make_wait_session(
            adapter_channel, supports_progress=False
        )
        wait_state = launchers._LauncherWaitState(start_request.seq, "prog-slow")

        def fake_client():
            msg = peer_stream.read_json()
            time.sleep(0.6)
            peer_stream.write_json(
                {
                    "seq": 1,
                    "type": "response",
                    "request_seq": msg["seq"],
                    "command": "runInTerminal",
                    "success": True,
                    "body": {},
                }
            )
            time.sleep(0.35)
            session.bind_launcher(SimpleNamespace(is_connected=True))

        peer_thread = threading.Thread(target=fake_client, daemon=True)
        peer_thread.start()
        try:
            with adapter_channel.watch_incoming(
                lambda m: wait_state.observe_incoming(m, session)
            ):
                adapter_channel.send_request(
                    "runInTerminal",
                    {"kind": "integrated", "args": ["python"]},
                    on_before_send=wait_state.set_run_in_terminal_request,
                )
                launchers._wait_for_launcher_connection(
                    session,
                    start_request,
                    "integratedTerminal",
                    False,
                    0.8,
                    wait_state,
                )
        finally:
            peer_thread.join(5)

        assert session.launcher is not None


def _make_fake_kqueue_select(control_fn):
    class FakeKqueue:
        def __init__(self):
            self.closed = False
            self.calls = []

        def control(self, changelist, max_events, timeout):
            self.calls.append((changelist, max_events, timeout))
            return control_fn(self, changelist, max_events, timeout)

        def close(self):
            self.closed = True

    created = []

    def kqueue():
        kq = FakeKqueue()
        created.append(kq)
        return kq

    def kevent(ident, filter=0, flags=0, fflags=0):
        return SimpleNamespace(ident=ident, filter=filter, flags=flags, fflags=fflags)

    fake_select = SimpleNamespace(
        kqueue=kqueue,
        kevent=kevent,
        KQ_FILTER_PROC=-5,
        KQ_EV_ADD=1,
        KQ_EV_ENABLE=4,
        KQ_EV_ONESHOT=16,
        KQ_NOTE_EXIT=0x80000000,
    )
    return fake_select, created


def test_process_monitor_kqueue_detects_exit_and_closes(monkeypatch):
    polls = iter([[], [SimpleNamespace(fflags=0x80000000)]])

    def control_fn(_kq, changelist, max_events, timeout):
        if changelist is not None:
            assert max_events == 0
            assert timeout == 0
            return []
        assert max_events == 1
        assert timeout == 0
        return next(polls)

    fake_select, created = _make_fake_kqueue_select(control_fn)
    monkeypatch.setattr(launchers.sys, "platform", "darwin")
    monkeypatch.setitem(sys.modules, "select", fake_select)

    monitor = launchers._ProcessMonitor(12345)
    try:
        assert len(created) == 1
        assert not created[0].closed
        assert monitor.has_exited() is False
        assert monitor.has_exited() is True
        assert created[0].closed is True
        assert monitor.has_exited() is True
    finally:
        monitor.close()


@pytest.mark.parametrize(
    ("kill_behavior", "expected_exited"),
    [
        ("zombie", True),
        ("reaped", True),
        ("other_user", False),
    ],
)
def test_process_monitor_kqueue_esrch_distinguishes_zombie_from_eperm(
    monkeypatch, kill_behavior, expected_exited
):
    import errno

    def control_fn(_kq, changelist, _max_events, _timeout):
        assert changelist is not None
        raise ProcessLookupError(errno.ESRCH, "No such process")

    def fake_kill(_pid, _sig):
        if kill_behavior == "reaped":
            raise ProcessLookupError(errno.ESRCH, "No such process")
        if kill_behavior == "other_user":
            raise PermissionError(errno.EPERM, "Operation not permitted")
        return None

    fake_select, created = _make_fake_kqueue_select(control_fn)
    monkeypatch.setattr(launchers.sys, "platform", "darwin")
    monkeypatch.setitem(sys.modules, "select", fake_select)
    monkeypatch.setattr(launchers.os, "kill", fake_kill)

    monitor = launchers._ProcessMonitor(12345)
    try:
        assert len(created) == 1
        assert created[0].closed is True
        assert monitor.has_exited() is expected_exited
    finally:
        monitor.close()


def test_process_monitor_kqueue_permission_error_falls_back_to_kill(monkeypatch):
    import errno

    def control_fn(_kq, changelist, _max_events, _timeout):
        assert changelist is not None
        raise PermissionError(errno.EPERM, "Operation not permitted")

    kill_calls = []

    def fake_kill(pid, sig):
        kill_calls.append((pid, sig))
        raise PermissionError(errno.EPERM, "Operation not permitted")

    fake_select, created = _make_fake_kqueue_select(control_fn)
    monkeypatch.setattr(launchers.sys, "platform", "darwin")
    monkeypatch.setitem(sys.modules, "select", fake_select)
    monkeypatch.setattr(launchers.os, "kill", fake_kill)

    monitor = launchers._ProcessMonitor(12345)
    try:
        assert len(created) == 1
        assert created[0].closed is True
        assert monitor.has_exited() is False
        assert kill_calls == [(12345, 0)]
    finally:
        monitor.close()
