# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import io
import os
import socket
import struct
import sys
import threading
import time

import pytest

from debugpy import adapter
from debugpy.adapter import servers, sessions
from debugpy.common import sockets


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


def _proc_net_addr(host, port):
    # Format an address the way /proc/net/tcp[6] does: every 32-bit word of the
    # address in host byte order, followed by the port.
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    packed_ip = socket.inet_pton(family, host)
    words = struct.unpack("=%dI" % (len(packed_ip) // 4), packed_ip)
    return "".join("%08X" % w for w in words) + ":%04X" % port


def _proc_net_entry(local, remote, st, uid, inode):
    return "0: %s %s %s 0:0 0:0 0 %d 0 %d\n" % (
        _proc_net_addr(*local),
        _proc_net_addr(*remote),
        st,
        uid,
        inode,
    )


_PROC_NET_HEADER = "sl local_address rem_address st tx_queue rx_queue tr tm->when retrnsmt uid timeout inode\n"


class FakePeerSocket:
    def __init__(self, local, peer):
        self.local = local
        self.peer = peer

    def getsockname(self):
        return self.local

    def getpeername(self):
        return self.peer


@pytest.mark.parametrize("peer_state", ["01", "05", "08"])
@pytest.mark.parametrize("peer_family", ["ipv4", "ipv4_mapped"])
def test_get_peer_socket_info_finds_other_end_of_connection(
    monkeypatch, peer_family, peer_state
):
    server_addr = ("127.0.0.1", 5678)
    peer_addr = ("127.0.0.1", 40000)
    files = {
        "/proc/net/tcp": _PROC_NET_HEADER
        # The adapter's own end of the connection.
        + _proc_net_entry(server_addr, peer_addr, "01", 1000, 111)
        # A stale TIME_WAIT entry for the same endpoints.
        + _proc_net_entry(peer_addr, server_addr, "06", 0, 0)
        # The server's end of the connection, which can also be closing already,
        # e.g. after shutdown(SHUT_WR).
        + _proc_net_entry(peer_addr, server_addr, peer_state, 1001, 222),
        "/proc/net/tcp6": _PROC_NET_HEADER,
    }
    if peer_family == "ipv4_mapped":
        sock = FakePeerSocket(
            ("::ffff:" + server_addr[0], server_addr[1], 0, 0),
            ("::ffff:" + peer_addr[0], peer_addr[1], 0, 0),
        )
    else:
        sock = FakePeerSocket(server_addr, peer_addr)

    monkeypatch.setattr(servers.sys, "platform", "linux")
    monkeypatch.setattr(
        sockets, "open", lambda path: io.StringIO(files[path]), raising=False
    )
    assert sockets.get_peer_socket_info(sock) == (222, 1001)


@pytest.mark.parametrize(
    "peer_host, peer_entry, expected",
    [
        # No process holds the other end anymore, and its UID is then reported as 0.
        ("127.0.0.1", ("05", 0, 0), (None, -1)),
        # The other end of a loopback connection isn't listed.
        ("127.0.0.1", None, (None, -1)),
        # The other end of a non-loopback connection can be on another host.
        ("192.0.2.1", None, (None, None)),
    ],
)
def test_get_peer_socket_info_of_closed_or_missing_peer(
    monkeypatch, peer_host, peer_entry, expected
):
    server_addr = ("127.0.0.1", 5678)
    peer_addr = (peer_host, 40000)
    tcp = _PROC_NET_HEADER + _proc_net_entry(server_addr, peer_addr, "08", 1000, 111)
    if peer_entry is not None:
        tcp += _proc_net_entry(peer_addr, server_addr, *peer_entry)
    files = {"/proc/net/tcp": tcp, "/proc/net/tcp6": _PROC_NET_HEADER}

    monkeypatch.setattr(servers.sys, "platform", "linux")
    monkeypatch.setattr(
        sockets, "open", lambda path: io.StringIO(files[path]), raising=False
    )
    assert sockets.get_peer_socket_info(FakePeerSocket(server_addr, peer_addr)) == expected


def test_get_peer_socket_info_without_proc_net_tcp(monkeypatch):
    # E.g. on WSL1, where /proc/net/tcp[6] are empty.
    monkeypatch.setattr(servers.sys, "platform", "linux")
    monkeypatch.setattr(
        sockets, "open", lambda path: io.StringIO(_PROC_NET_HEADER), raising=False
    )
    sock = FakePeerSocket(("127.0.0.1", 5678), ("127.0.0.1", 40000))
    assert sockets.get_peer_socket_info(sock) == (None, None)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux only")
@pytest.mark.parametrize("client_action", ["none", "shutdown", "close"])
def test_get_peer_socket_info_of_real_connection(client_action):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    client = socket.create_connection(listener.getsockname())
    sock, _ = listener.accept()
    try:
        client_inode = os.fstat(client.fileno()).st_ino
        if client_action == "shutdown":
            client.shutdown(socket.SHUT_WR)
        elif client_action == "close":
            client.close()
        time.sleep(0.1)

        inode, uid = sockets.get_peer_socket_info(sock)
        if client_action == "close":
            assert (inode, uid) == (None, -1)
        else:
            assert (inode, uid) == (client_inode, os.geteuid())
            assert servers._process_has_socket(os.getpid(), inode)
            assert not servers._process_has_socket(os.getppid(), inode)
            assert not servers._process_has_socket(-1, inode)
    finally:
        sock.close()
        client.close()
        listener.close()


class FakeAuthChannel:
    def __init__(self, client_access_token):
        self.client_access_token = client_access_token
        self.requests = []
        self.closed = False

    def request(self, command, arguments=None):
        self.requests.append(command)
        return {"clientAccessToken": self.client_access_token}

    def close(self):
        self.closed = True


def _connection_from(peer_uid, token):
    conn = object.__new__(servers.Connection)
    conn.peer_uid = peer_uid
    conn.channel = FakeAuthChannel(token)
    return conn


@pytest.mark.parametrize("platform", ["linux", "win32"])
@pytest.mark.parametrize("token", ["token", None])
@pytest.mark.parametrize("peer_uid", [1000, 0, None, 1001, -1])
def test_authenticate_rejects_servers_of_other_users(
    monkeypatch, platform, token, peer_uid
):
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(adapter, "access_token", token)
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_injected_server_uids", set())
    conn = _connection_from(peer_uid, token)

    if token is not None and platform == "linux" and peer_uid in (1001, -1):
        # Rejected before anything is sent to the server.
        with pytest.raises(RuntimeError):
            conn.authenticate()
        assert conn.channel.requests == []
        assert conn.channel.closed
    else:
        # Without an access token (i.e. "listen" mode), any server is accepted.
        conn.authenticate()
        assert conn.channel.requests == (["pydevdAuthorize"] if token else [])
        assert not conn.channel.closed


def test_authenticate_accepts_servers_injected_into_processes_of_other_users(
    monkeypatch,
):
    # An adapter running as root injects a debug server into a process of UID 33.
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(adapter, "access_token", "token")
    monkeypatch.setattr(servers, "access_token", None)
    monkeypatch.setattr(servers, "_injected_server_uids", set())
    monkeypatch.setattr(servers, "listener", object())
    monkeypatch.setattr(
        servers.sockets, "get_address", lambda sock: ("127.0.0.1", 5678)
    )
    status = "Name:\tpython3\nUid:\t1000\t33\t33\t33\nGid:\t33\t33\t33\t33\n"
    monkeypatch.setattr(
        servers, "open", lambda path: io.StringIO(status), raising=False
    )

    def dont_spawn(*args, **kwargs):
        raise OSError("not spawning the injector in this test")

    monkeypatch.setattr(servers.subprocess, "Popen", dont_spawn)
    with pytest.raises(servers.messaging.MessageHandlingError):
        servers.inject(1234, [], lambda category, output: None)

    _connection_from(33, "token").authenticate()
    with pytest.raises(RuntimeError):
        _connection_from(1000, "token").authenticate()


@pytest.mark.parametrize("platform", ["linux", "win32", "darwin", "freebsd14"])
def test_finalize_kills_only_processes_that_own_server_connection(
    monkeypatch, platform
):
    monkeypatch.setattr(sys, "platform", platform)
    # pid -> inodes of the sockets that process has open
    processes = {2000: {222}, 3000: {333}, 4000: {999}}
    monkeypatch.setattr(
        servers,
        "_process_has_socket",
        lambda pid, inode: inode in processes.get(pid, ()),
    )
    killed = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: killed.append(pid))
    monkeypatch.setattr(servers, "stop_serving", lambda: None)
    monkeypatch.setattr(servers, "dont_wait_for_first_connection", lambda: None)

    class DummyChannel:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    class DummyConn:
        can_signal_reported_pid = servers.Connection.can_signal_reported_pid

        def __init__(self, pid, peer_socket_inode):
            self.pid = pid
            self.peer_socket_inode = peer_socket_inode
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
        pid = 1

    conns = [
        DummyConn(2000, 222),
        DummyConn(3000, 333),
        # Reports the PID of a process that isn't on the other end of its connection.
        DummyConn(4000, 444),
        # Its end of the connection couldn't be found.
        DummyConn(5000, None),
        # All processes of the user, and the adapter's own process group.
        DummyConn(-1, 666),
        DummyConn(0, 777),
    ]
    monkeypatch.setattr(servers, "connections", lambda: conns)

    session = sessions.Session()
    session.client = DummyClient()
    session.launcher = DummyLauncher()
    session.finalize("test")

    if platform == "linux":
        expected_killed = [2000, 3000]
    elif platform in ("win32", "darwin"):
        expected_killed = [2000, 3000, 4000, 5000]
    else:
        # The reported PID can't be verified on other platforms.
        expected_killed = []
    assert sorted(killed) == expected_killed
    # Connections that weren't killed are closed, so that the adapter can exit
    # without waiting for those processes to exit on their own.
    assert sorted(conn.pid for conn in conns if conn.channel.closed) == sorted(
        conn.pid for conn in conns if conn.pid not in expected_killed
    )
