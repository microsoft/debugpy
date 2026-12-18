# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import ipaddress
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from typing import Callable, Union, cast

import debugpy
from debugpy import adapter
from debugpy.common import json, log, messaging, sockets
from debugpy.adapter import components, sessions
import traceback
import io

access_token = None
"""Access token used to authenticate with the servers."""

listener: Union[socket.socket, None] = None
"""Listener socket that accepts server connections."""

_lock = threading.RLock()

_connections = []
"""All servers that are connected to this adapter, in order in which they connected.
"""

_connections_changed = threading.Event()

_injected_server_uids: set[int] = set()
"""On Linux, UIDs of the processes that a debug server was injected into via inject(),
which are allowed to connect in addition to the adapter's own user and root.
"""


class Connection(object):
    """A debug server that is connected to the adapter.

    Servers that are not participating in a debug session are managed directly by the
    corresponding Connection instance.

    Servers that are participating in a debug session are managed by that sessions's
    Server component instance, but Connection object remains, and takes over again
    once the session ends.
    """

    disconnected: bool

    process_replaced: bool
    """Whether this is a connection to a process that is being replaced in situ
    by another process, e.g. via exec().
    """

    server: Server | None
    """The Server component, if this debug server belongs to Session.
    """

    pid: int | None

    ppid: int | None

    peer_socket_inode: int | None
    """On Linux, the inode of the server's end of the connection, or None if it
    couldn't be determined.
    """

    peer_uid: int | None
    """On Linux, the UID that owns the server's end of the connection, or None if it
    couldn't be determined.
    """

    channel: messaging.JsonMessageChannel

    def __init__(self, sock: socket.socket):
        from debugpy.adapter import sessions

        self.disconnected = False

        self.process_replaced = False

        self.server = None

        self.pid = None

        self.peer_socket_inode, self.peer_uid = _get_peer_socket_info(sock)

        stream = messaging.JsonIOStream.from_socket(sock, str(self))
        self.channel = messaging.JsonMessageChannel(stream, self)
        self.channel.start()

        try:
            self.authenticate()
            info = self.channel.request("pydevdSystemInfo")
            # channel.request() either returns a non-exception result or raises, so
            # assert (rather than silently skipping) to fail fast and to narrow the
            # type, keeping pid/ppid unconditionally assigned before they're read.
            assert not isinstance(info, Exception)
            process_info: Callable[..., int] = cast(Callable[..., int], info("process", json.object()))
            self.pid = process_info("pid", int)
            self.ppid = process_info("ppid", int, optional=True)
            if self.ppid == ():
                self.ppid = None
            self.channel.name = stream.name = str(self)

            with _lock:
                # The server can disconnect concurrently before we get here, e.g. if
                # it was force-killed. If the disconnect() handler has already run,
                # don't register this server or report it, since there's nothing to
                # deregister it.
                if self.disconnected:
                    return

                # An existing connection with the same PID and process_replaced == True
                # corresponds to the process that replaced itself with this one, so it's
                # not an error.
                if any(
                    conn.pid == self.pid and not conn.process_replaced
                    for conn in _connections
                ):
                    raise KeyError(f"{self} is already connected to this adapter")

                is_first_server = len(_connections) == 0
                _connections.append(self)
                _connections_changed.set()

        except Exception:
            log.swallow_exception("Failed to accept incoming server connection:")
            self.channel.close()

            # If this was the first server to connect, and the main thread is inside
            # wait_until_disconnected(), we want to unblock it and allow it to exit.
            dont_wait_for_first_connection()

            # If we couldn't retrieve all the necessary info from the debug server,
            # or there's a PID clash, we don't want to track this debuggee anymore,
            # but we want to continue accepting connections.
            return

        parent_session = sessions.get(self.ppid)
        if parent_session is None:
            parent_session = sessions.get(self.pid)
        if parent_session is None:
            log.info("No active debug session for parent process of {0}.", self)
        else:
            if self.pid == parent_session.pid:
                with _lock:
                    # The connection can be attached to a session as soon as it
                    # is published above, before this constructor gets a chance to
                    # classify it. If that already happened, the connection is
                    # established and must not be treated as an unexpected
                    # replacement.
                    if self.server is not None:
                        return
                    parent_server = parent_session.server
                    if not (
                        parent_server and parent_server.connection.process_replaced
                    ):
                        log.error("{0} is not expecting replacement.", parent_session)
                        self.channel.close()
                        return
            try:
                parent_session.client.notify_of_subprocess(self)
                return
            except Exception:
                # This might fail if the client concurrently disconnects from the parent
                # session. We still want to keep the connection around, in case the
                # client reconnects later. If the parent session was "launch", it'll take
                # care of closing the remaining server connections.
                log.swallow_exception(
                    "Failed to notify parent session about {0}:", self
                )

        # If we got to this point, the subprocess notification was either not sent,
        # or not delivered successfully. For the first server, this is expected, since
        # it corresponds to the root process, and there is no other debug session to
        # notify. But subsequent server connections represent subprocesses, and those
        # will not start running user code until the client tells them to. Since there
        # isn't going to be a client without the notification, such subprocesses have
        # to be unblocked.
        if is_first_server:
            return
        log.info("No clients to wait for - unblocking {0}.", self)
        try:
            self.channel.request("initialize", {"adapterID": "debugpy"})
            self.channel.request("attach", {"subProcessId": self.pid})
            self.channel.request("configurationDone")
            self.channel.request("disconnect")
        except Exception:
            log.swallow_exception("Failed to unblock orphaned subprocess:")
            self.channel.close()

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
            "pydevdAuthorize", {"debugServerAccessToken": access_token}
        )
        # Fail closed: if the authorization request didn't yield a normal result,
        # treat the server as unauthorized rather than skipping the token check.
        if isinstance(auth, Exception):
            self.channel.close()
            raise RuntimeError("Failed to authorize with debug server.") from auth
        if auth["clientAccessToken"] != adapter.access_token:
            self.channel.close()
            raise RuntimeError('Mismatched "clientAccessToken"; server not authorized.')

    def request(self, request):
        raise request.isnt_valid(
            "Requests from the debug server to the client are not allowed."
        )

    def event(self, event):
        pass

    def terminated_event(self, event):
        self.channel.close()

    def disconnect(self):
        with _lock:
            self.disconnected = True
            if self.server is not None:
                # If the disconnect happened while Server was being instantiated,
                # we need to tell it, so that it can clean up via Session.finalize().
                # It will also take care of deregistering the connection in that case.
                self.server.disconnect()
            elif self in _connections:
                _connections.remove(self)
                _connections_changed.set()

    def attach_to_session(self, session):
        """Attaches this server to the specified Session as a Server component.

        Raises ValueError if the server already belongs to some session.
        """

        with _lock:
            if self.server is not None:
                raise ValueError
            log.info("Attaching {0} to {1}", self, session)
            self.server = Server(session, self)


class Server(components.Component):
    """Handles the debug server side of a debug session."""

    message_handler = components.Component.message_handler

    connection: Connection

    class Capabilities(components.Capabilities):
        PROPERTIES = {
            "supportsCompletionsRequest": False,
            "supportsConditionalBreakpoints": False,
            "supportsConfigurationDoneRequest": False,
            "supportsDataBreakpoints": False,
            "supportsDelayedStackTraceLoading": False,
            "supportsDisassembleRequest": False,
            "supportsEvaluateForHovers": False,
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

    def __init__(self, session: sessions.Session, connection):
        assert connection.server is None
        with session:
            assert not session.server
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

            session.server = self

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
        if request is not None:
            request.wait_for_response()
            self.capabilities = self.Capabilities(self, request.response)

    # Generic request handler, used if there's no specific handler below.
    @message_handler
    def request(self, request: messaging.Message):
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
        # pydevd doesn't send it, but the adapter will send its own in any case.
        pass

    @message_handler
    def process_event(self, event):
        # If there is a launcher, it's handling the process event.
        if not self.launcher:
            self.client.propagate_after_start(event)

    @message_handler
    def continued_event(self, event):
        # https://github.com/microsoft/ptvsd/issues/1530
        #
        # DAP specification says that a step request implies that only the thread on
        # which that step occurred is resumed for the duration of the step. However,
        # for VS compatibility, pydevd can operate in a mode that resumes all threads
        # instead. This is set according to the value of "steppingResumesAllThreads"
        # in "launch" or "attach" request, which defaults to true. If explicitly set
        # to false, pydevd will only resume the thread that was stepping.
        #
        # To ensure that the client is aware that other threads are getting resumed in
        # that mode, pydevd sends a "continued" event with "allThreadsResumed": true.
        # when responding to a step request. This ensures correct behavior in VSCode
        # and other DAP-conformant clients.
        #
        # On the other hand, VS does not follow the DAP specification in this regard.
        # When it requests a step, it assumes that all threads will be resumed, and
        # does not expect to see "continued" events explicitly reflecting that fact.
        # If such events are sent regardless, VS behaves erratically. Thus, we have
        # to suppress them specifically for VS.
        if self.client.client_id not in ("visualstudio", "vsformac"):
            self.client.propagate_after_start(event)

    @message_handler
    def exited_event(self, event: messaging.Event):
        if event("pydevdReason", str, optional=True) == "processReplaced":
            # The parent process used some API like exec() that replaced it with another
            # process in situ. The connection will shut down immediately afterwards, but
            # we need to keep the corresponding session alive long enough to report the
            # subprocess to it.
            self.connection.process_replaced = True
        else:
            # If there is a launcher, it's handling the exit code.
            if not self.launcher:
                self.client.propagate_after_start(event)

    @message_handler
    def terminated_event(self, event):
        # Do not propagate this, since we'll report our own.
        self.channel.close()

    def detach_from_session(self):
        with _lock:
            self.is_connected = False
            self.channel.handlers = self.connection
            self.channel.name = self.channel.stream.name = str(self.connection)
            self.connection.server = None

    def disconnect(self):
        if self.connection.process_replaced:
            # Wait for the replacement server to connect to the adapter, and to report
            # itself to the client for this session if there is one.
            log.info("{0} is waiting for replacement subprocess.", self)
            session = self.session
            if not session.client or not session.client.is_connected:
                wait_for_connection(
                    session, lambda conn: conn.pid == self.pid, timeout=60
                )
            else:
                self.wait_for(
                    lambda: (
                        not session.client
                        or not session.client.is_connected
                        or any(
                            conn.pid == self.pid
                            for conn in session.client.known_subprocesses
                        )
                    ),
                    timeout=60,
                )
        with _lock:
            _connections.remove(self.connection)
            _connections_changed.set()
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


def serve(host="127.0.0.1", port=0):
    global listener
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


def wait_for_connection(
    session,
    predicate,
    timeout: Union[float, None] = None,
    *,
    client_channel: Union[messaging.JsonMessageChannel, None] = None,
):
    """Waits until there is a server matching the specified predicate connected to
    this adapter, and returns the corresponding Connection.

    If there is more than one server connection already available, returns the oldest
    one. Returns None if the timeout expires or the supplied client channel closes.
    """

    def wait_for_timeout():
        if timeout is not None:
            time.sleep(timeout)
        wait_for_timeout.timed_out = True # pyright: ignore[reportFunctionMemberAccess]
        with _lock:
            _connections_changed.set()

    wait_for_timeout.timed_out = timeout == 0 # pyright: ignore[reportFunctionMemberAccess]
    if timeout:
        thread = threading.Thread(
            target=wait_for_timeout, name="servers.wait_for_connection() timeout"
        )
        thread.daemon = True
        thread.start()

    if timeout != 0:
        log.info("{0} waiting for connection from debug server...", session)
    while True:
        if client_channel is not None and client_channel.is_closed:
            return None
        with _lock:
            _connections_changed.clear()
            conns = (conn for conn in _connections if predicate(conn))
            conn = next(conns, None)
            if (
                conn is not None or wait_for_timeout.timed_out
            ):  # pyright: ignore[reportFunctionMemberAccess]
                return conn
        # The client disconnect handler cannot run while attach is waiting, so
        # periodically check whether the channel's reader has closed it.
        _connections_changed.wait(0.25 if client_channel is not None else None)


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


def inject(pid, debugpy_args, on_output):
    # inject() is only reached for attach-by-PID, where the server listener must be
    # serving so the injected debug server can connect back. Fail fast if it isn't,
    # rather than spawning an injector that connects to ":0" and never attaches.
    assert listener is not None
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

    cmdline = [
        sys.executable,
        os.path.dirname(debugpy.__file__),
        "--connect",
        host + ":" + str(port),
    ]
    if adapter.access_token is not None:
        cmdline += ["--adapter-access-token", adapter.access_token]
    cmdline += debugpy_args
    cmdline += ["--pid", str(pid)]

    log.info("Spawning attach-to-PID debugger injector: {0!r}", cmdline)
    try:
        injector = subprocess.Popen(
            cmdline,
            bufsize=0,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except Exception as exc:
        log.swallow_exception(
            "Failed to inject debug server into process with PID={0}", pid
        )
        raise messaging.MessageHandlingError(
            "Failed to inject debug server into process with PID={0}: {1}".format(
                pid, exc
            )
        )

    # We need to capture the output of the injector - needed so that it doesn't 
    # get blocked on a write() syscall (besides showing it to the user if it
    # is taking longer than expected).

    output_collected = []
    output_collected.append("--- Starting attach to pid: {0} ---\n".format(pid))

    def capture(stream):
        nonlocal output_collected
        try:
            while True:
                line = stream.readline()
                if not line:
                    break
                line = line.decode("utf-8", "replace")
                output_collected.append(line)
                log.info("Injector[PID={0}] output: {1}", pid, line.rstrip())
            log.info("Injector[PID={0}] exited.", pid)
        except Exception:
            s = io.StringIO()
            traceback.print_exc(file=s)
            on_output("stderr", s.getvalue())

    threading.Thread(
        target=capture,
        name=f"Injector[PID={pid}] stdout",
        args=(injector.stdout,),
        daemon=True,
    ).start()

    def info_on_timeout():
        nonlocal output_collected
        taking_longer_than_expected = False
        initial_time = time.time()
        while True:
            time.sleep(1)
            returncode = injector.poll()
            if returncode is not None:
                if returncode != 0:
                    # Something didn't work out. Let's print more info to the user.
                    on_output(
                        "stderr",
                        "Attach to PID failed.\n\n",
                    )
                    
                    old = output_collected
                    output_collected = []
                    contents = "".join(old)
                    on_output("stderr", "".join(contents))
                break

            elapsed = time.time() - initial_time
            on_output(
                "stdout", "Attaching to PID: %s (elapsed: %.2fs).\n" % (pid, elapsed)
            )

            if not taking_longer_than_expected:
                if elapsed > 10:
                    taking_longer_than_expected = True
                    if sys.platform in ("linux", "linux2"):
                        on_output(
                            "stdout",
                            "\nThe attach to PID is taking longer than expected.\n",
                        )
                        on_output(
                            "stdout",
                            "On Linux it's possible to customize the value of\n",
                        )
                        on_output(
                            "stdout",
                            "`PYDEVD_GDB_SCAN_SHARED_LIBRARIES` so that fewer libraries.\n",
                        )
                        on_output(
                            "stdout",
                            "are scanned when searching for the needed symbols.\n\n",
                        )
                        on_output(
                            "stdout",
                            "i.e.: set in your environment variables (and restart your editor/client\n",
                        )
                        on_output(
                            "stdout",
                            "so that it picks up the updated environment variable value):\n\n",
                        )
                        on_output(
                            "stdout",
                            "PYDEVD_GDB_SCAN_SHARED_LIBRARIES=libdl, libltdl, libc, libfreebl3\n\n",
                        )
                        on_output(
                            "stdout",
                            "-- the actual library may be different (the gdb output typically\n",
                        )
                        on_output(
                            "stdout",
                            "-- writes the libraries that will be used, so, it should be possible\n",
                        )
                        on_output(
                            "stdout",
                            "-- to test other libraries if the above doesn't work).\n\n",
                        )
            if taking_longer_than_expected:
                # If taking longer than expected, start showing the actual output to the user.
                old = output_collected
                output_collected = []
                contents = "".join(old)
                if contents:
                    on_output("stderr", contents)                

    threading.Thread(
        target=info_on_timeout, name=f"Injector[PID={pid}] info on timeout", daemon=True
    ).start()
