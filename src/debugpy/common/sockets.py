# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import ipaddress
import os
import socket
import struct
import sys
import threading
import weakref

from debugpy.common import log
from debugpy.common._real_threading import _real_allocate_lock
from debugpy.common.util import hide_thread_from_debugger


ALLOW_REMOTE_ENV = "DEBUGPY_ALLOW_REMOTE"
"""Operators set this (to a truthy value) to opt in to binding debug listeners
to non-loopback interfaces, which exposes a code-execution endpoint to other
hosts."""


def is_loopback_host(host):
    """Return True if binding to ``host`` only exposes the local machine.

    ``None``, the empty string and ``"localhost"`` are treated as loopback, as
    are any numeric addresses in the loopback range (127.0.0.0/8, ::1). Any
    other hostname is conservatively treated as non-loopback, since we cannot
    prove where it resolves.
    """
    if host is None:
        return True
    h = host.strip().lower()
    if h in ("", "localhost"):
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def remote_listening_allowed():
    """Return True if the operator has opted in to non-loopback debug listeners."""
    value = os.environ.get(ALLOW_REMOTE_ENV, "").strip().lower()
    return value not in ("", "0", "false", "no", "off")


def can_bind_ipv4_localhost():
    """Return True if we can bind to IPv4 localhost (127.0.0.1)."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", 0))
        finally:
            sock.close()
        return True
    except (socket.error, OSError, AttributeError):
        return False


def can_bind_ipv6_localhost():
    """Return True if we can bind to IPv6 localhost (::1)."""
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("::1", 0))
        finally:
            sock.close()
        return True
    except (socket.error, OSError, AttributeError):
        return False


def get_default_localhost():
    """Return the default loopback address to bind/connect to.

    Defaults to IPv4 ``"127.0.0.1"``, but falls back to IPv6 ``"::1"`` if IPv4
    loopback is unavailable. If neither can be bound, IPv4 is still returned as
    a last resort (a very unusual situation).
    """
    if can_bind_ipv4_localhost():
        return "127.0.0.1"
    if can_bind_ipv6_localhost():
        return "::1"
    return "127.0.0.1"


def is_ipv6_host(host):
    """Return True if ``host`` is an IPv6 literal (e.g. ``"::1"``)."""
    return host is not None and host.count(":") > 1


def get_address(sock):
    """Return the ``(host, port)`` pair for a socket.

    Unlike ``sock.getsockname()``, this also works for IPv6 sockets, whose
    address is a 4-tuple ``(host, port, flowinfo, scopeid)``.
    """
    try:
        host, port = sock.getsockname()[:2]
    except Exception as exc:
        log.swallow_exception("Failed to get socket address:")
        raise RuntimeError(f"Failed to get socket address: {exc}") from exc
    return host, port


def enforce_listen_policy(component, host, has_access_token):
    """Guard a listener bind against silently exposing a remote code-execution endpoint.

    A debug listener accepts connections that can evaluate arbitrary code in the
    debuggee, so binding one to a non-loopback interface is a deliberate,
    security-sensitive act. Loopback binds are always allowed. Non-loopback
    binds are refused unless the operator opts in via ``DEBUGPY_ALLOW_REMOTE``;
    even then, binding without an access token logs a prominent warning because
    any reachable host could take control of the debuggee.

    Raises:
        RuntimeError: if ``host`` is non-loopback and the operator has not
            opted in.
    """
    if is_loopback_host(host):
        return
    if not remote_listening_allowed():
        raise RuntimeError(
            f"Refusing to bind {component} to non-loopback address {host!r}: this "
            f"exposes a debug endpoint that can execute arbitrary code in the "
            f"debuggee to other hosts. Bind to 127.0.0.1 (and tunnel over SSH if "
            f"you need remote access), or set {ALLOW_REMOTE_ENV}=1 to opt in "
            f"deliberately."
        )
    if not has_access_token:
        log.warning(
            "SECURITY: {0} is bound to non-loopback address {1!r} with no access "
            "token. Any host that can reach this port can execute arbitrary code "
            "in the debuggee. Restrict access with a firewall or SSH tunnel, and "
            "prefer configuring an access token.",
            component,
            host,
        )


def create_server(host, port=0, backlog=socket.SOMAXCONN, timeout=None):
    """Return a local server socket listening on the given port."""

    assert backlog > 0
    if host is None:
        host = get_default_localhost()
    if port is None:
        port = 0
    ipv6 = is_ipv6_host(host)

    try:
        server = _new_sock(ipv6)
        if sys.platform == "win32":
            # Windows SO_REUSEADDR permits competing live listeners, even on
            # loopback. Require exclusive ownership, including ephemeral ports.
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif port != 0:
            # If binding to a specific port, allow the port to be reused after the
            # previous socket closes (including TIME_WAIT state), so that the user
            # doesn't have to wait for the OS to time out before reconnecting after
            # a crash or disconnect on non-Windows platforms.
            try:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            except (AttributeError, OSError):  # pragma: no cover
                pass  # Not available everywhere
        server.bind((host, port))
        if timeout is not None:
            server.settimeout(timeout)
        server.listen(backlog)
    except Exception:  # pragma: no cover
        server.close()
        raise
    return server


def create_client(ipv6=False):
    """Return a client socket that may be connected to a remote address.

    Pass ``ipv6=True`` (or use ``create_client_for_host``) when the target
    address is an IPv6 literal.
    """
    return _new_sock(ipv6)


def create_client_for_host(host):
    """Return a client socket suitable for connecting to ``host``.

    Chooses an IPv6 socket when ``host`` is an IPv6 literal, otherwise IPv4.
    """
    return _new_sock(is_ipv6_host(host))


def _new_sock(ipv6=False):
    address_family = socket.AF_INET6 if ipv6 else socket.AF_INET
    sock = socket.socket(address_family, socket.SOCK_STREAM, socket.IPPROTO_TCP)

    # Set TCP keepalive on an open socket.
    # It activates after 1 second (TCP_KEEPIDLE,) of idleness,
    # then sends a keepalive ping once every 3 seconds (TCP_KEEPINTVL),
    # and closes the connection after 5 failed ping (TCP_KEEPCNT), or 15 seconds
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except (AttributeError, OSError):  # pragma: no cover
        pass  # May not be available everywhere.
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 1)
    except (AttributeError, OSError):  # pragma: no cover
        pass  # May not be available everywhere.
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 3)
    except (AttributeError, OSError):  # pragma: no cover
        pass  # May not be available everywhere.
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 5)
    except (AttributeError, OSError):  # pragma: no cover
        pass  # May not be available everywhere.
    return sock


class _SocketCloseState:
    __slots__ = ("lock", "closed", "generation")

    def __init__(self, generation=0):
        self.lock = _real_allocate_lock()
        self.closed = False
        self.generation = generation


_close_states = weakref.WeakKeyDictionary()
_close_states_lock = _real_allocate_lock()
_close_states_generation = 0


def _reset_close_states_after_fork():
    global _close_states, _close_states_lock, _close_states_generation
    _close_states = weakref.WeakKeyDictionary()
    _close_states_lock = _real_allocate_lock()
    _close_states_generation += 1


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_close_states_after_fork)


def _get_close_state(sock):
    with _close_states_lock:
        try:
            state = _close_states.get(sock)
            if state is None:
                state = _SocketCloseState(_close_states_generation)
                _close_states[sock] = state
            return state
        except TypeError:
            state = getattr(sock, "_debugpy_close_state", None)
            if state is None or state.generation != _close_states_generation:
                state = _SocketCloseState(_close_states_generation)
                sock._debugpy_close_state = state
            return state


def shut_down(sock, how=socket.SHUT_RDWR):
    """Shut down the given socket."""
    sock.shutdown(how)


def close_socket(sock):
    """Shutdown and close the socket at most once."""
    state = _get_close_state(sock)
    with state.lock:
        if state.closed:
            return
        state.closed = True
        try:
            shut_down(sock)
        except Exception:  # pragma: no cover
            pass
        try:
            sock.close()
        except Exception:  # pragma: no cover
            pass


def serve(name, handler, host, port=0, backlog=socket.SOMAXCONN, timeout=None):
    """Accepts TCP connections on the specified host and port, and invokes the
    provided handler function for every new connection.

    Returns the created server socket.
    """

    assert backlog > 0

    try:
        listener = create_server(host, port, backlog, timeout)
    except Exception:  # pragma: no cover
        log.reraise_exception(
            "Error listening for incoming {0} connections on {1}:{2}:", name, host, port
        )
    host, port = get_address(listener)
    log.info("Listening for incoming {0} connections on {1}:{2}...", name, host, port)

    def accept_worker():
        while True:
            try:
                sock, address = listener.accept()
                other_host, other_port = address[:2]
            except (ConnectionAbortedError, ConnectionResetError):
                if listener.fileno() == -1:
                    break
                log.info(
                    "Incoming {0} connection aborted before accept completed.",
                    name,
                )
                continue
            except (OSError, socket.error):
                # Listener socket has been closed.
                break

            log.info(
                "Accepted incoming {0} connection from {1}:{2}.",
                name,
                other_host,
                other_port,
            )
            try:
                handler(sock)
            except Exception:
                # One failed connection (e.g. a peer that already left) must not
                # stop the listener from accepting later connections.
                log.swallow_exception(
                    "Error handling incoming {0} connection from {1}:{2}:",
                    name,
                    other_host,
                    other_port,
                    level="warning",
                )
                close_socket(sock)

    thread = threading.Thread(target=accept_worker)
    thread.daemon = True
    hide_thread_from_debugger(thread)
    thread.start()

    return listener


def get_peer_socket_info(sock) -> tuple[int | None, int | None]:
    """On Linux, returns the inode and the owner UID of the socket at the other end
    of a local TCP connection, as recorded by the kernel in /proc/net/tcp[6].

    Returns (None, None) if they can't be determined, or on other platforms. Returns
    (None, -1) if the other end is on this host, but no process holds its socket,
    either anymore or not yet if the connection hasn't been accepted, so whoever is
    behind it can't be identified.
    """
    if sys.platform != "linux":
        return None, None
    if getattr(sock, "family", None) not in (socket.AF_INET, socket.AF_INET6):
        return None, None

    def normalize(packed_ip, port):
        # Treat IPv4-mapped IPv6 addresses as IPv4, since the two ends of the same
        # connection can be in different address families.
        if packed_ip[:12] == b"\0" * 10 + b"\xff\xff":
            packed_ip = packed_ip[12:]
        return packed_ip, port

    def from_sockaddr(addr):
        host, port = addr[0], addr[1]
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        return normalize(socket.inet_pton(family, host), port)

    def from_proc(field):
        ip_hex, port_hex = field.split(":")
        # Every 32-bit word of the address is printed in host byte order.
        packed_ip = b"".join(
            struct.pack("=I", int(ip_hex[i : i + 8], 16))
            for i in range(0, len(ip_hex), 8)
        )
        return normalize(packed_ip, int(port_hex, 16))

    try:
        local = from_sockaddr(sock.getsockname())
        peer = from_sockaddr(sock.getpeername())
        peer_is_loopback = ipaddress.ip_address(peer[0]).is_loopback
        # Try twice, since /proc/net/tcp[6] isn't read atomically.
        for _ in range(2):
            listed = False
            found = set()
            for path in ("/proc/net/tcp", "/proc/net/tcp6"):
                try:
                    with open(path) as f:
                        lines = f.readlines()[1:]
                except OSError:
                    continue
                for line in lines:
                    # sl local_address rem_address st tx:rx tr:when retrnsmt uid timeout inode
                    fields = line.split()
                    if len(fields) <= 9:
                        continue
                    listed = True
                    # Look for the other end of this connection: same endpoints, but
                    # swapped, in a state where it is connected or closing, but not yet
                    # in TIME_WAIT: ESTABLISHED, FIN_WAIT1, FIN_WAIT2, CLOSE_WAIT,
                    # LAST_ACK or CLOSING.
                    if (
                        fields[3] in ("01", "04", "05", "08", "09", "0B")
                        and from_proc(fields[1]) == peer
                        and from_proc(fields[2]) == local
                    ):
                        found.add((int(fields[9]), int(fields[7])))
            if len(found) == 1:
                inode, uid = found.pop()
                # An inode of 0 means that no process holds that socket anymore, or
                # not yet if the connection hasn't been accepted, and its UID is then
                # not reliable.
                return (inode, uid) if inode else (None, -1)
            if not (listed and peer_is_loopback):
                return None, None
        # The other end of a loopback connection is on this host, and in the same
        # network namespace, so it should have been listed if it were still open.
        return None, -1
    except Exception:
        log.swallow_exception("Failed to find the peer socket of {0!r}", sock, level="info")
        return None, None
