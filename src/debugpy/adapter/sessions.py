# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import itertools
from contextlib import contextmanager
from enum import Enum
import os
import signal
import threading
import time
from typing import TYPE_CHECKING, Literal

from debugpy import common
from debugpy.common import log, util
from debugpy.adapter import components, launchers, servers

if TYPE_CHECKING:
    from debugpy.adapter import clients


_lock = threading.RLock()
_sessions = set()
_sessions_changed = threading.Event()


class SessionProfile(Enum):
    """Required component roles after startup, not their connection state."""

    DEBUG_LAUNCH = "debug launch"
    DEBUG_ATTACH = "debug attach"
    NO_DEBUG_LAUNCH = "noDebug launch"

    @property
    def requires_launcher(self) -> bool:
        return self is not SessionProfile.DEBUG_ATTACH

    @property
    def requires_server(self) -> bool:
        return self is not SessionProfile.NO_DEBUG_LAUNCH


class Session(util.Observable):
    """A debug session involving a client, an adapter, a launcher, and a debug server.

    The client and the adapter are always present, and at least one of launcher and debug
    server is present, depending on the scenario.
    """

    _counter = itertools.count(1)

    def __init__(self):
        super().__init__()

        self.lock = threading.RLock()
        self.id = next(self._counter)
        self._changed_condition = threading.Condition(self.lock)

        self.client: clients.Client | None = None
        """The client component, installed before registration."""

        self.launcher: launchers.Launcher | None = None
        """The launcher component, installed asynchronously for launch."""

        self.server: servers.Server | None = None
        """The session-bound server, absent in a noDebug launch."""

        self._profile: SessionProfile | None = None

        self.pid = None
        """Process ID of the debuggee process."""

        self.debug_options = {}
        """Debug options as specified by "launch" or "attach" request."""

        self.is_finalizing = False
        """Whether finalize() has been invoked."""
        self.pid_attach_attempt = None
        self.pid_attach_request = None
        self._replacement_wait_done: threading.Event | None = None
        self._replacement_attach_done: threading.Event | None = None

        self.observers += [lambda *_: self.notify_changed()]

    def __str__(self):
        return f"Session[{self.id}]"

    @property
    def profile(self) -> SessionProfile | None:
        return self._profile

    @property
    def no_debug(self) -> bool | None:
        return None if self.profile is None else not self.profile.requires_server

    def select_profile(self, profile: SessionProfile) -> None:
        with self:
            if self.is_finalizing:
                raise ValueError("Session is finalizing")
            if self.profile is not None and self.profile is not profile:
                raise ValueError("Session profile is already selected")
            self._profile = profile

    def check_component(self, role: Literal["client", "launcher", "server"]) -> None:
        """Validate admission before a constructor changes channel ownership."""
        with self:
            if self.is_finalizing:
                raise ValueError("Session is finalizing")
            if getattr(self, role) is not None:
                raise ValueError(f"{role.capitalize()} is already present")
            if role == "client":
                return
            if self.profile is None:
                raise ValueError("Session profile is not selected")
            required = (
                self.profile.requires_launcher
                if role == "launcher"
                else self.profile.requires_server
            )
            if not required:
                raise ValueError(
                    f"{role.capitalize()} is not allowed in {self.profile.value}"
                )

    def bind_client(self, client: clients.Client) -> None:
        with self:
            self.check_component("client")
            self.client = client

    def bind_launcher(self, launcher: launchers.Launcher) -> None:
        with self:
            self.check_component("launcher")
            self.launcher = launcher

    def bind_server(self, server: servers.Server) -> None:
        with self:
            self.check_component("server")
            self.server = server

    def require_client(self) -> clients.Client:
        from debugpy.adapter import clients

        if self.client is None:
            raise components.ComponentNotAvailable(clients.Client)
        return self.client

    def require_launcher(self) -> launchers.Launcher:
        if self.launcher is None:
            raise components.ComponentNotAvailable(launchers.Launcher)
        return self.launcher

    def require_server(self) -> servers.Server:
        if self.server is None:
            raise components.ComponentNotAvailable(servers.Server)
        return self.server

    def validate_components(self) -> None:
        with self:
            if self.profile is None:
                raise ValueError("Session profile is not selected")
            self.require_client()
            if self.profile.requires_launcher:
                self.require_launcher()
            elif self.launcher is not None:
                raise ValueError("Launcher is not allowed in an attach session")
            if self.profile.requires_server:
                self.require_server()
            elif self.server is not None:
                raise ValueError("Server is not allowed in a noDebug session")

    def __enter__(self):
        """Lock the session for exclusive access."""
        self.lock.acquire()
        return self

    def __exit__(self, exc_type, exc_value, exc_tb):
        """Unlock the session."""
        self.lock.release()

    @contextmanager
    def unlocked(self):
        """Release all recursive acquisitions around owned blocking PID work."""
        state = self.lock._release_save()
        try:
            yield
        finally:
            self.lock._acquire_restore(state)

    def register(self):
        self.require_client()
        with _lock:
            _sessions.add(self)
            _sessions_changed.set()

    def notify_changed(self):
        with self:
            self._changed_condition.notify_all()

        # A session is considered ended once all components disconnect, and there
        # are no further incoming messages from anything to handle.
        components = self.client, self.launcher, self.server
        if all(com is None or not com.is_connected for com in components):
            with _lock:
                if self in _sessions:
                    log.info("{0} has ended.", self)
                    _sessions.remove(self)
                    _sessions_changed.set()

    def wait_for(self, predicate, timeout=None):
        """Waits until predicate() becomes true.

        The predicate is invoked with the session locked. If satisfied, the method
        returns immediately. Otherwise, the lock is released (even if it was held
        at entry), and the method blocks waiting for some attribute of either self,
        self.client, self.server, or self.launcher to change. On every change, session
        is re-locked and predicate is re-evaluated, until it is satisfied.

        While the session is unlocked, message handlers for components other than
        the one that is waiting can run, but message handlers for that one are still
        blocked.

        If timeout is not None, the method will unblock and return after that many
        seconds regardless of whether the predicate was satisfied. The method returns
        False if it timed out, and True otherwise.
        """

        deadline = None if timeout is None else time.monotonic() + timeout
        with self:
            while not predicate():
                if deadline is None:
                    self._changed_condition.wait()
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return False
                    self._changed_condition.wait(remaining)
            return True

    def finalize(self, why, terminate_debuggee=None):
        """Finalizes the debug session.

        If the server is present, requests disconnection or termination, allows
        already-received messages to be handled, and detaches it. A surviving
        server connection remains available for a later session.

        If the launcher is present, sends "terminate" request to it, regardless of the
        value of terminate; waits for it to disconnect, allowing any remaining messages
        from it to be handled; and closes the launcher channel.

        If the client is present, sends "terminated" event to it.

        If terminate_debuggee=None, it is treated as True if the session has a Launcher
        component, and False otherwise.
        """

        if self.is_finalizing:
            return
        self.is_finalizing = True
        if self._replacement_wait_done is not None:
            self._replacement_wait_done.set()
        self.finish_replacement_attach()
        if self.pid_attach_attempt is not None:
            self.pid_attach_attempt.cancel()
        log.info("{0}; finalizing {1}.", why, self)

        if terminate_debuggee is None:
            terminate_debuggee = self.launcher is not None

        try:
            self._finalize(why, terminate_debuggee)
        except Exception:
            # Finalization should never fail, and if it does, the session is in an
            # indeterminate and likely unrecoverable state, so just fail fast.
            log.swallow_exception("Fatal error while finalizing {0}", self)
            os._exit(1)

        log.info("{0} finalized.", self)

    def finish_replacement_attach(self):
        if self._replacement_attach_done is not None:
            self._replacement_attach_done.set()
            self._replacement_attach_done = None

    def _finalize(self, why, terminate_debuggee):
        # The main thread may still be blocked waiting for the first server connection.
        # A server-spawned adapter belongs to the debug server that spawned it, so a
        # client that leaves before "launch" or "attach" (e.g. a port-readiness check)
        # must not end it. Otherwise, unblock the main thread so that we can exit.
        if self.profile is not None or not servers.spawned_by_server:
            servers.dont_wait_for_first_connection()

        if self.server:
            if self.server.is_connected:
                if terminate_debuggee and self.launcher and self.launcher.is_connected:
                    # If we were specifically asked to terminate the debuggee, and we
                    # can ask the launcher to kill it, do so instead of disconnecting
                    # from the server to prevent debuggee from running any more code.
                    self.launcher.terminate_debuggee()
                else:
                    # Otherwise, let the server handle it the best it can.
                    try:
                        self.server.channel.request(
                            "disconnect", {"terminateDebuggee": terminate_debuggee}
                        )
                    except Exception:
                        pass
            self.server.detach_from_session()

        if self.launcher and self.launcher.is_connected:
            # If there was a server, we just disconnected from it above, which should
            # cause the debuggee process to exit, unless it is being replaced in situ -
            # so let's wait for that first.
            if self.server and not self.server.connection.process_replaced:
                log.info('{0} waiting for "exited" event...', self)
                if not self.wait_for(
                    lambda: self.launcher.exit_code is not None,
                    timeout=common.PROCESS_EXIT_TIMEOUT,
                ):
                    log.warning('{0} timed out waiting for "exited" event.', self)

            # Terminate the debuggee process if it's still alive for any reason -
            # whether it's because there was no server to handle graceful shutdown,
            # or because the server couldn't handle it for some reason - unless the
            # process is being replaced in situ.
            if not (self.server and self.server.connection.process_replaced):
                self.launcher.terminate_debuggee()

            # Wait until the launcher message queue fully drains. There is no timeout
            # for the initial wait, because the final "terminated" event will only come
            # after reading user input in wait-on-exit scenarios. In addition, if the
            # process was replaced in situ, the launcher might still have more output to
            # capture from its replacement.
            #
            # However, if the launcher gets stuck (e.g. the output-capture write to the
            # client socket blocks for an extended period), we add a generous fallback
            # timeout so finalization can still proceed and "terminated" reaches the
            # client.  The force-close makes the launcher's message loop exit, which
            # unblocks any blocked write and causes disconnect() to fire.
            log.info("{0} waiting for {1} to disconnect...", self, self.launcher)
            LAUNCHER_DISCONNECT_TIMEOUT = float(
                os.getenv("DEBUGPY_LAUNCHER_DISCONNECT_TIMEOUT", 30)
            )
            if not self.wait_for(
                lambda: not self.launcher.is_connected,
                timeout=LAUNCHER_DISCONNECT_TIMEOUT,
            ):
                log.warning(
                    "{0} timed out waiting for {1} to disconnect; force-closing.",
                    self,
                    self.launcher,
                )

            try:
                self.launcher.channel.close()
            except Exception:
                log.swallow_exception()

        if self.client:
            if self.client.is_connected:
                # Tell the client that debugging is over, but don't close the channel until it
                # tells us to, via the "disconnect" request.
                body = {}
                if self.client.restart_requested:
                    body["restart"] = True
                try:
                    self.client.channel.send_event("terminated", body)
                except Exception:
                    pass

            if (
                self.client.start_request is not None
                and self.client.start_request.command == "launch"
                and not (self.server and self.server.connection.process_replaced)
            ):
                servers.stop_serving()
                log.info(
                    '"launch" session ended - killing remaining debuggee processes.'
                )

                pids_killed = set()
                if self.launcher and self.launcher.pid is not None:
                    # Already killed above.
                    pids_killed.add(self.launcher.pid)

                while True:
                    conns = [
                        conn
                        for conn in servers.connections()
                        if conn.pid not in pids_killed
                    ]
                    if not len(conns):
                        break
                    for conn in conns:
                        if not conn.can_signal_reported_pid:
                            # Close the connection instead, so that the adapter doesn't
                            # keep waiting for it to disconnect before it can exit.
                            log.warning(
                                "Not killing {0}, because its PID couldn't be verified; closing the connection instead.",
                                conn,
                            )
                            try:
                                conn.channel.close()
                            except Exception:
                                log.swallow_exception("Failed to close {0}", conn)
                            pids_killed.add(conn.pid)
                            continue
                        log.info("Killing {0}", conn)
                        try:
                            os.kill(conn.pid, signal.SIGTERM)
                        except Exception:
                            log.swallow_exception("Failed to kill {0}", conn)
                        pids_killed.add(conn.pid)


def get(pid):
    with _lock:
        return next((session for session in _sessions if session.pid == pid), None)


def wait_until_ended():
    """Blocks until all sessions have ended.

    A session ends when all components that it manages disconnect from it.
    """
    while True:
        with _lock:
            if not len(_sessions):
                return
            _sessions_changed.clear()
        _sessions_changed.wait()


def report_sockets():
    with _lock:
        session = min(_sessions, key=lambda session: session.id, default=None)
    if session is not None and session.client:
        # Listener changes belong to the primary session, not its subprocesses.
        session.client.report_sockets()
