# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for how the adapter and the launcher verify each other's user."""

from __future__ import annotations

import os
import socket
import sys
import threading
from types import SimpleNamespace

import pytest

from debugpy import common
from debugpy.adapter import clients, launchers, servers, sessions  # noqa: F401
from debugpy.common import messaging, sockets


class FakeProcess:
    def poll(self):
        return None


@pytest.mark.parametrize("intruder_uid", [1001, -1])
@pytest.mark.parametrize("launcher_uid", [1000, 0])
def test_launcher_listener_rejects_other_users(monkeypatch, launcher_uid, intruder_uid):
    # The adapter runs as UID 1000, and a connection from another user arrives before
    # the actual launcher connects.
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(common, "PROCESS_SPAWN_TIMEOUT", 10)

    uids = {}
    monkeypatch.setattr(
        sockets,
        "get_peer_socket_info",
        lambda sock: (None, uids[sock.getpeername()[1]]),
    )

    intruder_received = []
    launch_requests = []
    connections = []
    errors = []

    def connect(uid):
        # Record the UID before connecting, since the adapter can look it up as soon
        # as it accepts the connection.
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        connections.append(sock)
        sock.bind(("127.0.0.1", 0))
        uids[sock.getsockname()[1]] = uid
        sock.connect(sockets.get_address(launchers.listener))
        return sock

    def launcher_side():
        try:
            intruder = connect(intruder_uid)
            intruder.settimeout(10)
            intruder_received.append(intruder.recv(65536))

            # The listener must still be open for the actual launcher.
            stream = messaging.JsonIOStream.from_socket(connect(launcher_uid))
            request = stream.read_json()
            launch_requests.append(request)
            stream.write_json(
                {
                    "seq": 1,
                    "type": "response",
                    "request_seq": request["seq"],
                    "command": request["command"],
                    "success": True,
                    "body": {},
                }
            )
            stream.write_json(
                {
                    "seq": 2,
                    "type": "event",
                    "event": "process",
                    "body": {"systemProcessId": 4321},
                }
            )
        except Exception as exc:
            errors.append(exc)

    cmdlines = []

    def fake_popen(cmdline, *args, **kwargs):
        cmdlines.append(cmdline)
        threading.Thread(target=launcher_side, daemon=True).start()
        return FakeProcess()

    monkeypatch.setattr(launchers.subprocess, "Popen", fake_popen)

    client_sock, peer_sock = socket.socketpair()
    client_channel = messaging.JsonMessageChannel(
        messaging.JsonIOStream.from_socket(client_sock, name="client"),
        handlers=SimpleNamespace(
            request=lambda request: {},
            event=lambda event: None,
            disconnect=lambda: None,
        ),
    )
    client_channel.start()

    session = sessions.Session()
    session.select_profile(sessions.SessionProfile.NO_DEBUG_LAUNCH)
    session.bind_client(
        SimpleNamespace(
            channel=client_channel,
            capabilities={"supportsRunInTerminalRequest": True},
            is_connected=True,
            restart_requested=False,
            start_request=None,
            propagate_after_start=lambda event: None,
        )
    )
    start_request = messaging.Request(
        client_channel,
        7,
        "launch",
        messaging.MessageDict(None, {"program": "program.py", "env": {"SECRET": "value"}}),
    )
    try:
        with session:
            launchers.spawn_debuggee(
                session,
                start_request,
                [sys.executable],
                "launcher",
                "127.0.0.1",
                ["program.py"],
                False,
                None,
                "internalConsole",
                "",
                False,
            )

        assert not errors
        # The launcher is told which user the adapter runs as.
        assert cmdlines[0][-4:] == ["--adapter-uid", "1000", "--", "program.py"]
        assert intruder_received == [b""]
        assert [r["command"] for r in launch_requests] == ["launch"]
        assert launch_requests[0]["arguments"]["env"] == {"SECRET": "value"}
        assert session.launcher.pid == 4321
    finally:
        # Don't let the launcher disconnecting finalize the session.
        session.is_finalizing = True
        if session.launcher is not None:
            session.launcher.channel.close()
        client_channel.close()
        peer_sock.close()
        for sock in connections:
            sock.close()


@pytest.mark.parametrize(
    "euid, adapter_uid, peer_uids, allowed",
    [
        (1000, None, [1000], True),
        (1000, None, [0], True),
        (1000, None, [None], True),
        # The adapter hasn't accepted the connection yet.
        (1000, None, [-1, -1, 1000], True),
        (1000, None, [1001], False),
        (1000, None, [-1], False),
        # Running as root, e.g. via sudo, for an adapter of another user.
        (0, 1000, [1000], True),
        (0, 1000, [0], True),
        (0, 1000, [1001], False),
        (0, None, [1000], False),
        (0, -1, [-1], False),
    ],
)
def test_launcher_verifies_adapter_user(
    monkeypatch, euid, adapter_uid, peer_uids, allowed
):
    from debugpy import launcher

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "geteuid", lambda: euid, raising=False)
    monkeypatch.setattr(launcher, "ADAPTER_ACCEPT_TIMEOUT", 0.2)

    remaining = list(peer_uids)

    def get_peer_socket_info(sock):
        uid = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        return None, uid

    monkeypatch.setattr(sockets, "get_peer_socket_info", get_peer_socket_info)

    if allowed:
        launcher._verify_adapter_user(object(), adapter_uid)
    else:
        with pytest.raises(RuntimeError, match="isn't allowed"):
            launcher._verify_adapter_user(object(), adapter_uid)


@pytest.mark.parametrize(
    "launcher_argv, adapter_uid",
    [(["5678"], None), (["5678", "--adapter-uid", "1000"], 1000)],
)
def test_launcher_main_passes_adapter_uid(monkeypatch, launcher_argv, adapter_uid):
    from debugpy import launcher
    from debugpy.common import log
    from debugpy.launcher import __main__ as launcher_main

    class Connected(Exception):
        pass

    def connect(host, port, adapter_uid=None):
        raise Connected(port, adapter_uid)

    # Don't start a launcher log file or change signal handling in the test process.
    monkeypatch.setattr(log, "log_dir", None)
    monkeypatch.setattr(launcher_main.signal, "signal", lambda *args: None)
    monkeypatch.setattr(launcher, "connect", connect)
    monkeypatch.setattr(sys, "argv", ["launcher"] + launcher_argv + ["--", "program.py"])
    with pytest.raises(Connected) as exc_info:
        launcher_main.main()
    assert exc_info.value.args == (5678, adapter_uid)
    assert sys.argv == ["launcher", "program.py"]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux only")
@pytest.mark.parametrize("accept", [True, False])
def test_launcher_verifies_adapter_user_of_real_connection(monkeypatch, accept):
    from debugpy import launcher

    monkeypatch.setattr(launcher, "ADAPTER_ACCEPT_TIMEOUT", 1)

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    client = socket.create_connection(listener.getsockname())
    accepted = []

    def accept_later():
        accepted.append(listener.accept()[0])

    timer = threading.Timer(0.2, accept_later)
    try:
        if accept:
            # The owner of the adapter's end is only known once it accepts.
            timer.start()
            launcher._verify_adapter_user(client, None)
        else:
            with pytest.raises(RuntimeError, match="unknown user"):
                launcher._verify_adapter_user(client, None)
    finally:
        timer.cancel()
        if timer.is_alive():
            timer.join()
        for sock in accepted:
            sock.close()
        client.close()
        listener.close()
