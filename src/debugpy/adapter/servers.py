# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import ipaddress
import os
import socket
import struct
import sys
import textwrap
import threading
import time
from typing import Literal

from debugpy import adapter, common
from debugpy.common import capabilities, json, log, messaging, pid_attach, sockets
from debugpy.common.typing import override
from debugpy.common.util import tokens_equal
from debugpy.adapter import _bootstrap, components, sessions

access_token = None
"""Access token used to authenticate with the servers."""

listener = None
"""Listener socket that accepts server connections."""

spawned_by_server = False
"""Whether this adapter was spawned by a debug server (debugpy.listen / --listen)."""

_lock = threading.RLock()

_connections = []
"""All servers that are connected to this adapter, in order in which they connected.
"""

_connections_changed = threading.Event()
_pid_attach_requests = {}

_injected_server_uids: set[int] = set()
"""On Linux, UIDs of the processes that a debug server was injected into via inject(),
which are allowed to connect in addition to the adapter's own user and root.
"""

_ORPHAN_RECOVERY_TIMEOUT = 5


def _validate_pid_attach(candidate):
    if not isinstance(candidate, dict) or (
        candidate.get("version") != 1
        or candidate.get("backend") not in ("remote_exec", "native")
        or candidate.get("owner") not in ("cli", "adapter")
        or type(candidate.get("pid")) is not int
        or type(candidate.get("generation")) is not int
        or candidate["generation"]
        != (0 if candidate["backend"] == "remote_exec" else 1)
        or not isinstance(candidate.get("attempt"), str)
        or not isinstance(candidate.get("identity"), list)
    ):
        raise RuntimeError("Invalid private PID attach correlation")
    if candidate["owner"] == "cli":
        return
    with _lock:
        entry = _pid_attach_requests.get(candidate["attempt"])
    if entry is None:
        raise RuntimeError("Stale adapter PID attach attempt")
    session, attachment, request = entry
    if session is not None:
        with session:
            if (
                session.is_finalizing
                or session.pid_attach_attempt is not attachment
                or session.pid_attach_request is not request
            ):
                raise RuntimeError("PID attach request no longer owns this Session")
    if not attachment.attempt.matches(candidate):
        raise RuntimeError("PID attach candidate was not admitted by its current owner")


class Connection(object):
    """A debug server that is connected to the adapter.

    Servers that are not participating in a debug session are managed directly by the
    corresponding Connection instance.

    Servers that are participating in a debug session are managed by that sessions's
    Server component instance, but Connection object remains, and takes over again
    once the session ends.
    """

    disconnected = False
    _subprocess_starting = False
    replaces: Connection | None = None
    _replacement: Connection | None = None

    server: Server | None
    """The Server component, if this debug server belongs to Session.
    """

    pid: int | None

    ppid: int | None

    process_name: str | None
    """The multiprocessing process name reported by the server, if any
    (e.g. "MainProcess", "Process-1", or a user-assigned name).
    """

    peer_socket_inode: int | None = None
    """On Linux, the inode of the server's end of the connection, or None if it
    couldn't be determined.
    """

    peer_uid: int | None = None
    """On Linux, the UID that owns the server's end of the connection, or None if it
    couldn't be determined.
    """

    channel: messaging.JsonMessageChannel

    def __init__(self, sock):
        self.disconnected = False

        self._pending_execs = 0
        self._replacement_done = threading.Event()
        self._orphan_recovery: Literal["pending", "complete"] | None = None

        self.server = None
        self._was_attached = False

        self.pid = None

        self.process_name = None
        self.pid_attach = None
        self.receipt_complete = False

        self.peer_socket_inode, self.peer_uid = _get_peer_socket_info(sock)

        stream = messaging.JsonIOStream.from_socket(sock, str(self))
        self.channel = messaging.JsonMessageChannel(stream, self)
        self.channel.start()

        try:
            self.authenticate()
            info = self.channel.request("debugpyServerInfo", {"pidAttachVersion": 1})
            process_info = info("process", json.object())
            self.pid = process_info("pid", int)
            self.ppid = process_info("ppid", int, optional=True)
            if self.ppid == ():
                self.ppid = None
            self.process_name = process_info("processName", str, optional=True)
            if self.process_name == ():
                self.process_name = None
            self._subprocess_bootstrap = (
                info("subprocessBootstrap", bool, optional=True) is True
            )
            self.pid_attach = info.get("pidAttach")
            if self.pid_attach is not None:
                _validate_pid_attach(self.pid_attach)
                if self.pid_attach["pid"] != self.pid:
                    raise RuntimeError("PID attach connection has a different target")
            self.channel.name = stream.name = str(self)

            with _lock:
                # The server can disconnect concurrently before we get here, e.g. if
                # it was force-killed or exited immediately after sending its info.
                # If the disconnect() handler has already run, don't register this
                # server or report it, since there's nothing to deregister it, but
                # still signal _connections_changed so wait_until_disconnected() is
                # not left waiting on a first connection that already disconnected.
                if self.disconnected:
                    _connections_changed.set()
                    return

                # An existing connection with the same PID and process_replaced == True
                # corresponds to the process that replaced itself with this one, so it's
                # not an error.
                if any(
                    conn.pid == self.pid and not conn.process_replaced
                    for conn in _connections
                ):
                    raise KeyError(f"{self} is already connected to this adapter")

                is_first_server = not _connections and not self._subprocess_bootstrap
                for previous in reversed(_connections):
                    if previous.pid == self.pid and previous.process_replaced:
                        self.replaces = previous
                        previous._replacement = self
                        break
                self._subprocess_starting = self._subprocess_bootstrap
                _connections.append(self)
                if self.pid_attach is None:
                    self.receipt_complete = True
                    _connections_changed.set()

            if self.pid_attach is not None:
                receipt = self.channel.request(
                    "debugpyAttachAccepted", {"pidAttach": self.pid_attach}
                )
                if receipt.get("pidAttach") != self.pid_attach:
                    raise RuntimeError(
                        "Incompatible private PID attach acceptance receipt"
                    )
                _validate_pid_attach(self.pid_attach)
                with _lock:
                    if self.disconnected:
                        raise RuntimeError(
                            "PID attach connection disconnected during acceptance"
                        )
                    self.receipt_complete = True
                    _connections_changed.set()

        except Exception:
            with _lock:
                if self in _connections:
                    _connections.remove(self)
                _connections_changed.set()
            log.swallow_exception("Failed to accept incoming server connection:")
            self.channel.close()

            # If this was the first server to connect, and the main thread is inside
            # wait_until_disconnected(), we want to unblock it and allow it to exit.
            dont_wait_for_first_connection()

            # If we couldn't retrieve all the necessary info from the debug server,
            # or there's a PID clash, we don't want to track this debuggee anymore,
            # but we want to continue accepting connections.
            return

        if self._notify_parent(is_first_server, accepting=True) or is_first_server:
            return
        self.cancel_unclaimed_replacement()
        if self._unblock_orphaned_subprocess():
            # A parent may have attached while the child was not yet available.
            self._notify_parent(False)

    @property
    def process_replaced(self) -> bool:
        """Whether this connection has an exec attempt that has not failed."""
        return self._pending_execs > 0

    @property
    def can_attach(self):
        return (
            self.receipt_complete
            and not self.disconnected
            and not self.process_replaced
            and not self._subprocess_starting
            and self._orphan_recovery != "pending"
        )

    def allow_attach(self):
        # Publishing the offer under the parent's session lock must not also
        # acquire the server registry lock.
        if self._subprocess_starting:
            self._subprocess_starting = False
            _connections_changed.set()

    def _notify_parent(self, is_first_server, *, accepting=False):
        previous = self.replaces
        if previous is None:
            parent_session = _find_parent_session(self.ppid, is_first_server)
            if parent_session is None:
                parent_session = sessions.get(self.pid)
        else:
            previous_server = previous.server
            parent_session = (
                None if previous_server is None else previous_server.session
            )
        if parent_session is None:
            if accepting:
                log.info("No active debug session for parent process of {0}.", self)
            return False

        if self.pid == parent_session.pid:
            with _lock:
                # A real attach can win as soon as the connection is published.
                if self.server is not None:
                    return True
                parent_server = parent_session.server
                if not (parent_server and parent_server.connection.process_replaced):
                    log.error("{0} is not expecting replacement.", parent_session)
                    self.channel.close()
                    return True
                # The session can outlive its registry entry. Without that exact
                # predecessor, no handoff worker owns recovery for this connection.
                if (
                    previous is not parent_server.connection
                    or previous not in _connections
                ):
                    log.info("No registered predecessor for same-PID offer: {0}.", self)
                    return False

        try:
            notified = parent_session.require_client().notify_of_subprocess(
                self, accepting=accepting
            )
        except (messaging.JsonIOError, RuntimeError):
            log.swallow_exception("Failed to notify parent session about {0}:", self)
            return False
        # Preserve the legacy routing decision for peers without bootstrap metadata.
        return notified or not self._subprocess_bootstrap

    def _unblock_orphaned_subprocess(self):
        with _lock:
            if (
                self.server is not None
                or self.disconnected
                or self._orphan_recovery is not None
                or (self.replaces is not None and self._was_attached)
            ):
                return False
            # An accept worker can clear _subprocess_starting while reporting the
            # offer. Keep the reservation independent of that publication.
            self._orphan_recovery = "pending"

        log.info("No clients to wait for - unblocking {0}.", self)
        deadline = time.monotonic() + _ORPHAN_RECOVERY_TIMEOUT

        def request(command: str, arguments: dict[str, object] | None = None) -> None:
            response_ready = threading.Event()
            outgoing = self.channel.send_request(command, arguments)
            outgoing.on_response(lambda _: response_ready.set())
            if not response_ready.wait(deadline - time.monotonic()):
                raise TimeoutError(f"Orphan recovery timed out waiting for {command}")
            outgoing.wait_for_response()

        try:
            request("initialize", {"adapterID": "debugpy"})
            request("attach", {"subProcessId": self.pid})
            request("configurationDone")
            request("disconnect")
        except (messaging.JsonIOError, messaging.MessageHandlingError, TimeoutError):
            log.swallow_exception("Failed to unblock orphaned subprocess:")
            self.channel.close()
            return False
        with _lock:
            self._subprocess_starting = False
            self._orphan_recovery = "complete"
            _connections_changed.set()
        return True

    def finish_replacement(self):
        previous = self.replaces
        if previous is not None:
            previous._replacement_done.set()

    def cancel_unclaimed_replacement(self):
        # Once claimed, only configuration or teardown may complete the handoff.
        with _lock:
            if not self._was_attached:
                self.finish_replacement()

    def __str__(self):
        return "Server" + ("[?]" if self.pid is None else f"[pid={self.pid}]")

    @property
    def can_signal_reported_pid(self) -> bool:
        """Whether the adapter may send a signal to the PID reported by this server.

        The PID is self-reported. Non-positive PIDs are never trusted, since they
        designate process groups or all processes of the user. On Windows and macOS,
        other users can't read the access token from process command lines, so the
        token is enough to trust the PID. Elsewhere, only trust it if that process is
        the one holding the server's end of this connection, which can currently
        only be verified on Linux.
        """
        if self.pid is None or self.pid <= 0:
            return False
        if sys.platform in ("win32", "darwin"):
            return True
        return (
            sys.platform == "linux"
            and self.peer_socket_inode is not None
            and _process_has_socket(self.pid, self.peer_socket_inode)
        )

    def authenticate(self):
        if access_token is None and adapter.access_token is None:
            return
        # On Linux, other users can read the access token from process command lines,
        # so also require a local server to run as the same user as the adapter, or as
        # root, or as the owner of a process that the adapter injected it into. Check
        # that before sending anything to the server.
        if sys.platform == "linux" and self.peer_uid is not None:
            with _lock:
                allowed = (
                    self.peer_uid in (0, os.geteuid())
                    or self.peer_uid in _injected_server_uids
                )
            if not allowed:
                self.channel.close()
                user = "an unknown user" if self.peer_uid < 0 else f"UID {self.peer_uid}"
                raise RuntimeError(
                    f"Server runs as {user}, which isn't allowed; server not authorized."
                )
        auth = self.channel.request(
            "debugpyAuthorize", {"debugServerAccessToken": access_token}
        )
        if not tokens_equal(adapter.access_token, auth["clientAccessToken"]):
            self.channel.close()
            raise RuntimeError('Mismatched "clientAccessToken"; server not authorized.')

    def request(self, request):
        raise request.isnt_valid(
            "Requests from the debug server to the client are not allowed."
        )

    def event(self, event):
        pass

    def exited_event(self, event):
        if event("debugpyReason", str, optional=True) == "processReplaced":
            with _lock:
                if not self.process_replaced:
                    self._replacement_done = threading.Event()
                self._pending_execs += 1

    def debugpyProcessReplaceFailed_event(self, event):
        with _lock:
            if self.process_replaced:
                self._pending_execs -= 1
                if not self.process_replaced:
                    _connections_changed.set()

    def terminated_event(self, event):
        self.channel.close()

    def disconnect(self):
        with _lock:
            self.disconnected = True
            server = self.server
            replacement = self._replacement
            if server is None and self in _connections:
                _connections.remove(self)
                _connections_changed.set()
        self.finish_replacement()
        # The channel may have picked this handler just before ownership changed.
        # Server.disconnect can wait, so never call it with the registry locked.
        if server is not None:
            server.disconnect()
        elif replacement is not None:
            replacement._unblock_orphaned_subprocess()

    def attach_to_session(self, session, *, pid_attach=None, request=None):
        """Attaches this server to the specified Session as a Server component.

        Raises ValueError if the server is already attached or not available.
        """

        with session:
            if session.is_finalizing:
                raise ValueError("Session is finalizing")
            if pid_attach is not None and (
                session.pid_attach_attempt is not pid_attach
                or session.pid_attach_request is not request
                or not self.receipt_complete
                or not pid_attach.attempt.matches(self.pid_attach)
            ):
                raise ValueError("Stale PID attach request")
            session.check_component("server")
            with _lock:
                if self.server is not None or not self.can_attach:
                    raise ValueError
                log.info("Attaching {0} to {1}", self, session)
                self.server = Server(session, self)
                self._was_attached = True
                if self.replaces is not None:
                    session._replacement_attach_done = self.replaces._replacement_done


class Server(components.Component):
    """Handles the debug server side of a debug session."""

    message_handler = components.Component.message_handler

    connection: Connection

    class Capabilities(components.Capabilities):
        PROPERTIES = {
            "supportsCompletionsRequest": False,
            "supportsConditionalBreakpoints": False,
            "supportsConfigurationDoneRequest": False,
            "supportsDataBreakpoints": capabilities.CAPABILITIES["supportsDataBreakpoints"],
            "supportsDelayedStackTraceLoading": False,
            "supportsDisassembleRequest": False,
            "supportsEvaluateForHovers": False,
            "supportsExceptionFilterOptions": False,
            "supportsExceptionInfoRequest": False,
            "supportsExceptionOptions": False,
            "supportsFunctionBreakpoints": False,
            "supportsGotoTargetsRequest": False,
            "supportsHitConditionalBreakpoints": False,
            "supportsLoadedSourcesRequest": False,
            "supportsLogPoints": False,
            "supportsModulesRequest": False,
            "supportsReadMemoryRequest": False,
            "supportsRestartFrame": False,
            "supportsRestartRequest": False,
            "supportsSetExpression": False,
            "supportsSetVariable": False,
            "supportsStepBack": False,
            "supportsStepInTargetsRequest": False,
            "supportsTerminateRequest": True,
            "supportsTerminateThreadsRequest": False,
            "supportsValueFormattingOptions": False,
            "exceptionBreakpointFilters": [],
            "additionalModuleColumns": [],
            "supportedChecksumAlgorithms": [],
        }

    def __init__(self, session, connection):
        assert connection.server is None
        with session:
            session.check_component("server")
            super().__init__(session, channel=connection.channel)

            self.connection = connection

            assert self.session.pid is None
            if self.session.launcher and self.session.launcher.pid != self.pid:
                log.info(
                    "Launcher reported PID={0}, but server reported PID={1}",
                    self.session.launcher.pid,
                    self.pid,
                )
            self.session.pid = self.pid

            session.bind_server(self)

    @property
    def pid(self):
        """Process ID of the debuggee process, as reported by the server."""
        return self.connection.pid

    @property
    def ppid(self):
        """Parent process ID of the debuggee process, as reported by the server."""
        return self.connection.ppid

    def initialize(self, request):
        assert request.is_request("initialize")
        self.connection.authenticate()
        request = self.channel.propagate(request)
        request.wait_for_response()
        self.capabilities = self.Capabilities(self, request.response)

    # Generic request handler, used if there's no specific handler below.
    @message_handler
    def request(self, request):
        # Do not delegate requests from the server by default. There is a security
        # boundary between the server and the adapter, and we cannot trust arbitrary
        # requests sent over that boundary, since they may contain arbitrary code
        # that the client will execute - e.g. "runInTerminal". The adapter must only
        # propagate requests that it knows are safe.
        raise request.isnt_valid(
            "Requests from the debug server to the client are not allowed."
        )

    # Generic event handler, used if there's no specific handler below.
    @message_handler
    def event(self, event):
        self.client.propagate_after_start(event)

    @message_handler
    def initialized_event(self, event):
        # The adapter sends its own "initialized" event to the client.
        pass

    @message_handler
    def process_event(self, event):
        profile = self.session.profile
        assert profile is not None
        if not profile.requires_launcher:
            self.client.propagate_after_start(event)

    @message_handler
    def continued_event(self, event):
        # https://github.com/microsoft/ptvsd/issues/1530
        #
        # DAP spec says a step request implies only the stepped thread is resumed.
        # However, "steppingResumesAllThreads" (defaults to true) can resume all
        # threads during a step. The server sends "continued" with
        # "allThreadsResumed": true to inform DAP-conformant clients.
        #
        # VS (not VS Code) does not follow the DAP spec here — it assumes all
        # threads resume on step and does not expect explicit "continued" events.
        # Sending them causes erratic behavior, so we suppress them for VS.
        if self.client.client_id not in ("visualstudio", "vsformac"):
            self.client.propagate_after_start(event)

    @message_handler
    def exited_event(self, event: messaging.Event):
        if event("debugpyReason", str, optional=True) == "processReplaced":
            self.connection.exited_event(event)
            self.session._replacement_wait_done = self.connection._replacement_done
        else:
            profile = self.session.profile
            assert profile is not None
            if not profile.requires_launcher:
                self.client.propagate_after_start(event)

    @message_handler
    def debugpyProcessReplaceFailed_event(self, event):
        self.connection.debugpyProcessReplaceFailed_event(event)
        if not self.connection.process_replaced:
            self.session._replacement_wait_done = None

    @message_handler
    def terminated_event(self, event):
        # Do not propagate this, since we'll report our own.
        self.channel.close()

    def wait_for_pending_messages(self):
        """Drains already-received messages with the session unlocked while waiting."""
        # A handler cannot wait for its own channel. Server.disconnect() already
        # runs after all incoming messages preceding EOF have been handled.
        if threading.current_thread() is self.channel._handler_thread:
            return

        handled = False

        def notify_handled():
            nonlocal handled
            with self.session:
                handled = True
                self.session.notify_changed()

        self.channel.on_pending_messages_handled(notify_handled)
        if not handled and not self.wait_for(
            lambda: handled, timeout=common.PROCESS_EXIT_TIMEOUT or 5
        ):
            log.warning("{0} timed out draining pending messages.", self)

    def detach_from_session(self):
        self.wait_for_pending_messages()
        with _lock:
            self.is_connected = False
            self.channel.handlers = self.connection
            self.channel.name = self.channel.stream.name = str(self.connection)
            self.connection.server = None

    @override
    def disconnect(self):
        connection = self.connection
        connection.finish_replacement()
        if connection.process_replaced:
            # Only the replacement's attach or cancellation ends the handoff;
            # an offer (even one the client acknowledges) is not attachment.
            log.info("{0} is waiting for replacement subprocess.", self)
            connection._replacement_done.wait(timeout=30)
        with _lock:
            connection.disconnected = True
            replacement = connection._replacement
            connection.replaces = None
            if connection in _connections:
                _connections.remove(connection)
                _connections_changed.set()
        # The launcher may wait for this same PID to finish. Release its bootstrap
        # before finalization waits for the launcher.
        if replacement is not None:
            replacement._unblock_orphaned_subprocess()
        super().disconnect()


def _get_peer_socket_info(sock) -> tuple[int | None, int | None]:
    """On Linux, returns the inode and the owner UID of the socket at the other end
    of a local TCP connection, as recorded by the kernel in /proc/net/tcp[6].

    Returns (None, None) if they can't be determined, or on other platforms. Returns
    (None, -1) if the other end is on this host, but no process holds its socket
    anymore, so whoever is behind it can't be identified.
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
                # An inode of 0 means that no process holds that socket anymore, and
                # its UID is then not reliable.
                return (inode, uid) if inode else (None, -1)
            if not (listed and peer_is_loopback):
                return None, None
        # The other end of a loopback connection is on this host, and in the same
        # network namespace, so it should have been listed if it were still open.
        return None, -1
    except Exception:
        log.swallow_exception("Failed to find the peer socket of {0!r}", sock, level="info")
        return None, None


def _process_has_socket(pid, inode) -> bool:
    """On Linux, returns whether the process with the given PID has an open file
    descriptor for the socket with the given inode.
    """
    target = f"socket:[{inode}]"
    try:
        fds = os.listdir(f"/proc/{int(pid)}/fd")
    except Exception:
        return False
    for fd in fds:
        try:
            if os.readlink(f"/proc/{int(pid)}/fd/{fd}") == target:
                return True
        except OSError:
            pass
    return False


def serve(host=None, port=0):
    global listener
    if host is None:
        host = sockets.get_default_localhost()
    sockets.enforce_listen_policy(
        "the debug adapter server listener",
        host,
        has_access_token=adapter.access_token is not None,
    )
    listener = sockets.serve("Server", Connection, host, port)
    sessions.report_sockets()
    return sockets.get_address(listener)


def is_serving():
    return listener is not None


def stop_serving():
    global listener
    try:
        if listener is not None:
            listener.close()
            listener = None
    except Exception:
        log.swallow_exception(level="warning")
    sessions.report_sockets()


def connections():
    with _lock:
        return list(_connections)


def _find_parent_session(ppid, is_first_server):
    """Return the Session whose debuggee is an ancestor of the process with ppid.

    Checks the direct ppid first, then walks up to 3 levels of the process tree
    to handle intermediate launcher stubs (e.g. Windows venv python.exe) and
    multiprocessing 'spawn' intermediaries.  Only walks ancestors for non-first
    servers to avoid false positive matches in single-process scenarios.
    """
    if ppid is None:
        return None
    session = sessions.get(ppid)
    if session is not None:
        return session
    if is_first_server:
        return None
    try:
        import psutil
        pid = ppid
        for _ in range(3):
            try:
                ancestor_pid = psutil.Process(pid).ppid()
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                break
            log.debug(
                "_find_parent_session: ppid={0} -> ancestor={1}", ppid, ancestor_pid
            )
            session = sessions.get(ancestor_pid)
            if session is not None:
                log.info(
                    "_find_parent_session: found {0} via ancestor pid={1}",
                    session, ancestor_pid,
                )
                return session
            pid = ancestor_pid
    except ImportError:
        pass
    return None


class InjectionStatus:
    def __init__(self):
        self.error = None

    def fail(self, message):
        with _lock:
            self.error = message
            _connections_changed.set()


def wait_for_connection(session, predicate, timeout=None, injection_status=None):
    """Waits until there is a server matching the specified predicate connected to
    this adapter, and returns the corresponding Connection.

    If there is more than one server connection already available, returns the oldest
    one.
    """

    deadline = None if timeout is None else time.monotonic() + timeout

    if timeout != 0:
        log.info("{0} waiting for connection from debug server...", session)
    while True:
        with _lock:
            _connections_changed.clear()
            conns = (
                conn for conn in _connections if conn.can_attach and predicate(conn)
            )
            conn = next(conns, None)
            if conn is not None:
                return conn
            if injection_status is not None and injection_status.error is not None:
                raise messaging.MessageHandlingError(injection_status.error)
            left = None if deadline is None else max(0, deadline - time.monotonic())
            if left == 0:
                return None
        _connections_changed.wait(left)


def wait_until_disconnected():
    """Blocks until all debug servers disconnect from the adapter.

    If there are no server connections, waits until at least one is established first,
    before waiting for it to disconnect.
    """
    while True:
        _connections_changed.wait()
        with _lock:
            _connections_changed.clear()
            if not len(_connections):
                return


def dont_wait_for_first_connection():
    """Unblocks any pending wait_until_disconnected() call that is waiting on the
    first server to connect.
    """
    with _lock:
        _connections_changed.set()


class InjectionDiagnostics:
    """Request-local failure history, also written by the injector output worker."""

    def __init__(self):
        self._lock = threading.Lock()
        self._output_complete = threading.Event()
        self._failures = []
        self._output = []
        self._displayed = 0
        self._returncode = None
        self._bootstrap_receiver = None
        self._bootstrap_feedback_closed = False
        self._native_only = False
        self.attachment = None

    @property
    def native_only(self):
        with self._lock:
            return self._native_only

    def require_native(self):
        with self._lock:
            self._native_only = True

    def start_bootstrap_feedback(self, pid, on_output):
        def on_failure(summary, details):
            message = "PID attach {}: debugger initialization failed:\n{}".format(
                pid, summary
            )
            with self._lock:
                if self._bootstrap_feedback_closed:
                    return
                self._failures.append(message)
            log.warning("{0}\n{1}", message, details)
            try:
                on_output("stderr", message + "\n")
            except messaging.JsonIOError:
                log.swallow_exception(
                    "Client disconnected before bootstrap failure could be reported",
                    level="warning",
                )

        receiver = None
        try:
            receiver = _bootstrap.FailureReceiver(pid, adapter.access_token, on_failure)
            code = textwrap.indent(receiver.reporter_code(), "    ")
        except Exception:
            if receiver is not None:
                receiver.close()
            log.swallow_exception(
                "Bootstrap failure feedback is unavailable; PID attach will continue",
                level="warning",
            )
            return ""
        self._bootstrap_receiver = receiver
        return code

    def close(self):
        with self._lock:
            self._bootstrap_feedback_closed = True
        if self._bootstrap_receiver is not None:
            self._bootstrap_receiver.close()
        if self.attachment is not None:
            attachment = self.attachment
            attachment.cancel()
            with _lock:
                _pid_attach_requests.pop(attachment.attempt.id, None)
                stale = [
                    conn
                    for conn in _connections
                    if (
                        conn.server is None
                        and not getattr(conn, "_was_attached", False)
                        and getattr(conn, "pid_attach", None) is not None
                    )
                    and conn.pid_attach.get("attempt") == attachment.attempt.id
                ]
            for conn in stale:
                conn.channel.close()
            attachment.close()

    def record_failure(self, message):
        with self._lock:
            self._failures.append(message)

    def record_output(self, text):
        with self._lock:
            self._output.append(text)

    def take_output(self):
        with self._lock:
            text = "".join(self._output[self._displayed :])
            self._displayed = len(self._output)
            return text

    def record_exit(self, returncode):
        with self._lock:
            self._returncode = returncode

    def finish_output(self):
        self._output_complete.set()

    def format(self, wait_for_output=False):
        incomplete = False
        if wait_for_output:
            with self._lock:
                exited = self._returncode is not None
            # An inherited pipe can stay open after the injector exits.
            incomplete = exited and not self._output_complete.wait(timeout=1)
        with self._lock:
            lines = list(self._failures)
            if self.attachment is not None:
                lines.extend(self.attachment.attempt.history)
                if self.attachment.error is not None:
                    lines.append(str(self.attachment.error))
                if self.attachment.worker is not None and self.attachment.worker.output:
                    lines.append(self.attachment._redact(self.attachment.worker.output))
            if self._returncode == 0:
                lines.append(
                    "The PID injector completed, but a debugger connection "
                    "has not been established."
                )
            elif self._returncode is not None:
                lines.append(
                    "The PID injector exited with status {}.".format(self._returncode)
                )
            if self._output:
                lines.append("PID injector output:\n" + "".join(self._output))
            if incomplete:
                lines.append(
                    "PID injector output capture has not completed; "
                    "additional output may appear in the logs."
                )
            return "\n".join(lines)


def _launch_pid_worker_in_terminal(session, command, attempt, on_output):
    if session is None:
        raise RuntimeError("Elevated PID attach requires an owning client Session")
    with session:
        client = session.client
        if (
            session.is_finalizing
            or not client
            or not client.capabilities.get("supportsRunInTerminalRequest", False)
        ):
            raise RuntimeError(
                "Cannot elevate PID attach: the current client must support runInTerminal"
            )
        channel = client.channel
    on_output("console", "Requesting an elevated fixed-backend PID attach helper.\n")
    response_ready = threading.Event()
    request = channel.send_request(
        "runInTerminal",
        {
            "kind": "integrated",
            "title": "debugpy: sudo PID attach",
            "args": ["sudo", "-E", *command],
        },
    )
    request.on_response(lambda response: response_ready.set())
    if not response_ready.wait(attempt.remaining()):
        raise TimeoutError(
            "runInTerminal did not respond within the original PID attach budget"
        )
    request.wait_for_response()
    # Dispatch is not scheduling, helper completion, or debugger acceptance.


def _should_use_remote_exec():
    """Whether attach-to-PID should use sys.remote_exec instead of native injection.

    sys.remote_exec (PEP 768, CPython 3.14+) is an architecture-independent attach
    primitive provided by the interpreter itself, so it works on arm64 macOS (and
    any other supported platform) without a per-architecture native helper binary.
    We prefer it on every supported platform when available, unless the caller
    forces native injection via DEBUGPY_USE_INJECTION=1.
    """
    return pid_attach.resolve_pid_attach_action(
        os.environ.get("DEBUGPY_USE_INJECTION", ""), hasattr(sys, "remote_exec")
    ).action == "remote_exec"


def inject(
    pid,
    debugpy_args,
    on_output,
    session=None,
    sudo=False,
    diagnostics=None,
    on_error=None,
    request=None,
):
    from debugpy.server.attach_to_pid import (
        Attachment,
        ElevatedWorker,
        parse_debugpy_args,
    )

    if diagnostics is None:
        raise ValueError("PID attach requires request-owned diagnostics and cleanup")
    host, port = sockets.get_address(listener)

    if sys.platform == "linux":
        # The injected debug server connects as the user that owns the target process.
        try:
            with open(f"/proc/{int(pid)}/status") as f:
                for line in f:
                    if line.startswith("Uid:"):
                        # Real, effective, saved and filesystem UIDs. Sockets are owned
                        # by the latter.
                        with _lock:
                            _injected_server_uids.add(int(line.split()[4]))
                        break
        except Exception:
            log.swallow_exception("Failed to get the UID of process {0}", pid, level="info")

    config, log_to, linux_attach_prefer_lldb = parse_debugpy_args(debugpy_args)
    if sudo and sys.platform.startswith("linux"):

        def elevate(descriptor, attempt):
            return ElevatedWorker(
                descriptor,
                attempt,
                launch=lambda command: _launch_pid_worker_in_terminal(
                    session, command, attempt, on_output
                ),
            )
    else:
        elevate = ElevatedWorker if sys.platform == "darwin" else None
    attachment = Attachment(
        pid,
        "connect",
        (host, port),
        log_to=log_to,
        adapter_access_token=adapter.access_token,
        config=config,
        linux_attach_prefer_lldb=linux_attach_prefer_lldb,
        owner="adapter",
        on_output=on_output,
        elevate=elevate,
        force_elevation=bool(sudo and sys.platform.startswith("linux")),
    )
    diagnostics.attachment = attachment
    if session is not None:
        with session:
            if session.is_finalizing or session.pid_attach_request is not request:
                attachment.cancel()
                raise RuntimeError("PID attach request no longer owns this Session")
            session.pid_attach_attempt = attachment
    with _lock:
        _pid_attach_requests[attachment.attempt.id] = (session, attachment, request)
    attachment.start(on_error or diagnostics.record_failure)
    return attachment.pid
