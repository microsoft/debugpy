# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import errno
import pytest
import socket
import sys

from debugpy.common import sockets

_UNAVAILABLE_ADDRESS_ERRNOS = frozenset(
    {
        errno.EADDRNOTAVAIL,
        errno.EAFNOSUPPORT,
    }
)


def _can_bind_ipv4_address(host):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((host, 0))
        return True
    except OSError as exc:
        if exc.errno in _UNAVAILABLE_ADDRESS_ERRNOS:
            return False
        raise


def _get_distinct_ipv4_loopback_hosts(host1="127.0.0.1", host2="127.0.0.2"):
    if not (_can_bind_ipv4_address(host1) and _can_bind_ipv4_address(host2)):
        pytest.skip(
            "Distinct non-overlapping IPv4 loopback addresses "
            f"({host1}, {host2}) are not bindable on this host"
        )
    return host1, host2


@pytest.fixture
def distinct_ipv4_loopback_hosts():
    return _get_distinct_ipv4_loopback_hosts(
        TestSocketServerReuse.HOST1,
        TestSocketServerReuse.HOST2,
    )


@pytest.fixture(
    params=[
        (socket.AF_INET, "127.0.0.1"),
        pytest.param(
            (socket.AF_INET6, "::1"),
            marks=pytest.mark.skipif(
                not sockets.can_bind_ipv6_localhost(),
                reason="IPv6 loopback not available",
            ),
        ),
    ]
)
def loopback_address(request):
    return request.param


@pytest.fixture
def unused_port(loopback_address):
    family, host = loopback_address
    with socket.socket(family, socket.SOCK_STREAM) as reservation:
        reservation.bind((host, 0))
        return reservation.getsockname()[1]


def assert_address_conflict(error):
    if sys.platform == "win32":
        assert error.winerror in (10013, 10048)
    else:
        assert error.errno == errno.EADDRINUSE


class TestSocketServerReuse(object):
    HOST1 = "127.0.0.1"
    HOST2 = "127.0.0.2"

    def test_reuse_same_address_port(self):
        with sockets.create_server(self.HOST1) as sock1:
            _, port = sockets.get_address(sock1)
            with pytest.raises(OSError) as error:
                with sockets.create_server(self.HOST1, port):
                    pass
            assert_address_conflict(error.value)

    def test_reuse_same_port(self, distinct_ipv4_loopback_hosts):
        host1, host2 = distinct_ipv4_loopback_hosts
        with sockets.create_server(host1) as sock1:
            _, port = sockets.get_address(sock1)
            with sockets.create_server(host2, port) as sock2:
                assert sockets.get_address(sock1) == (host1, port)
                assert sockets.get_address(sock2) == (host2, port)

    @pytest.mark.parametrize("port", ["fixed", 0, None])
    def test_reuse_enabled_socket_cannot_share_listener(
        self, loopback_address, unused_port, port
    ):
        family, host = loopback_address
        if port == "fixed":
            port = unused_port
        with sockets.create_server(host, port) as listener:
            address = sockets.get_address(listener)
            # A second create_server() would also request exclusivity, masking
            # whether the first listener is protected against a reuse-enabled peer.
            with socket.socket(family, socket.SOCK_STREAM) as competitor:
                competitor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                with pytest.raises(OSError) as error:
                    competitor.bind(address)
                assert_address_conflict(error.value)

    def test_reuse_enabled_listener_prevents_server_start(self, loopback_address):
        family, host = loopback_address
        with socket.socket(family, socket.SOCK_STREAM) as competitor:
            competitor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            competitor.bind((host, 0))
            competitor.listen(1)
            _, port = sockets.get_address(competitor)
            with pytest.raises(OSError) as error:
                with sockets.create_server(host, port):
                    pass
            assert_address_conflict(error.value)

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows socket options")
    @pytest.mark.parametrize("port", ["fixed", 0, None])
    def test_windows_listener_options(self, loopback_address, unused_port, port):
        _, host = loopback_address
        if port == "fixed":
            port = unused_port
        with sockets.create_server(host, port) as listener:
            assert listener.getsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE)
            assert not listener.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR)

    def test_rebind_after_close_without_connections(
        self, loopback_address, unused_port
    ):
        _, host = loopback_address
        with sockets.create_server(host, unused_port):
            pass
        with sockets.create_server(host, unused_port) as listener:
            assert sockets.get_address(listener) == (host, unused_port)


def test_distinct_loopback_skips_when_second_address_unavailable(monkeypatch):
    probed = []

    class FakeSocket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def bind(self, address):
            probed.append(address)
            if address[0] == "127.0.0.2":
                raise OSError(errno.EADDRNOTAVAIL, "Can't assign requested address")

    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: FakeSocket())
    with pytest.raises(pytest.skip.Exception):
        _get_distinct_ipv4_loopback_hosts()
    assert probed == [("127.0.0.1", 0), ("127.0.0.2", 0)]


def test_can_bind_ipv4_address_propagates_unexpected_oserror(monkeypatch):
    class FakeSocket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def bind(self, address):
            raise OSError(errno.EMFILE, "Too many open files")

    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: FakeSocket())
    with pytest.raises(OSError) as error:
        _can_bind_ipv4_address("127.0.0.2")
    assert error.value.errno == errno.EMFILE
