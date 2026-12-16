# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import socket
import threading
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from debugpy.common import messaging, sockets


@pytest.fixture
def listener(monkeypatch):
    server = Mock(spec=socket.socket)
    monkeypatch.setattr(sockets, "_new_sock", lambda ipv6: server)
    # Exercise Windows policy on non-Windows hosts without touching real sockets.
    monkeypatch.setattr(
        socket,
        "SO_EXCLUSIVEADDRUSE",
        getattr(socket, "SO_EXCLUSIVEADDRUSE", object()),
        raising=False,
    )
    return server


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
@pytest.mark.parametrize("port", [5678, 0, None])
def test_listener_option_precedes_bind(monkeypatch, listener, platform, port):
    monkeypatch.setattr(sockets, "sys", SimpleNamespace(platform=platform))

    result = sockets.create_server("127.0.0.1", port, backlog=2, timeout=1)

    if platform == "win32":
        option_calls = [
            call.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        ]
    elif port:
        option_calls = [call.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)]
    else:
        option_calls = []
    assert result is listener
    assert listener.method_calls == option_calls + [
        call.bind(("127.0.0.1", port or 0)),
        call.settimeout(1),
        call.listen(2),
    ]


@pytest.mark.parametrize("port", [5678, 0, None])
@pytest.mark.parametrize("error_type", [AttributeError, OSError])
def test_windows_exclusivity_failure_closes_without_binding(
    monkeypatch, listener, port, error_type
):
    monkeypatch.setattr(sockets, "sys", SimpleNamespace(platform="win32"))
    failure = error_type("exclusive binding unavailable")
    listener.setsockopt.side_effect = failure

    with pytest.raises(error_type) as error:
        sockets.create_server("127.0.0.1", port)

    assert error.value is failure
    assert listener.method_calls == [
        call.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1),
        call.close(),
    ]


@pytest.mark.parametrize("platform", ["linux", "darwin"])
@pytest.mark.parametrize("error_type", [AttributeError, OSError])
def test_non_windows_reuse_remains_optional(
    monkeypatch, listener, platform, error_type
):
    monkeypatch.setattr(sockets, "sys", SimpleNamespace(platform=platform))
    listener.setsockopt.side_effect = error_type("reuse unavailable")

    assert sockets.create_server("127.0.0.1", 5678, backlog=2) is listener
    assert listener.method_calls == [
        call.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1),
        call.bind(("127.0.0.1", 5678)),
        call.listen(2),
    ]


def test_serve_keeps_accepting_after_handler_error(monkeypatch):
    error = Mock()
    monkeypatch.setattr(sockets.log, "swallow_exception", error)
    handled = threading.Event()
    connections = []

    def handler(sock):
        connections.append(sock)
        if len(connections) == 1:
            # E.g. a port-readiness check that closed before the handler replied.
            raise RuntimeError("peer has already disconnected")
        sockets.close_socket(sock)
        handled.set()

    server = sockets.serve("Test", handler, "127.0.0.1")
    try:
        address = sockets.get_address(server)
        for _ in range(2):
            socket.create_connection(address, timeout=5).close()
        assert handled.wait(timeout=5)
    finally:
        sockets.close_socket(server)
    error.assert_called_once()


@pytest.mark.parametrize("close_raises", [False, True])
def test_close_socket_and_stream_close_underlying_socket_at_most_once(close_raises):
    sock = Mock(
        spec=socket.socket,
        family=socket.AF_INET,
        type=socket.SOCK_STREAM,
        proto=0,
    )
    if close_raises:
        sock.close.side_effect = OSError("already closed")

    stream = messaging.JsonIOStream.from_socket(sock, "test-sock")
    barrier = threading.Barrier(8)
    errors = []

    def worker(index):
        try:
            barrier.wait(timeout=5)
            if index % 2 == 0:
                stream.close()
            else:
                sockets.close_socket(sock)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()

    assert errors == []
    sock.shutdown.assert_called_once_with(socket.SHUT_RDWR)
    sock.close.assert_called_once_with()
