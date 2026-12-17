# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import ctypes
import itertools
import os
import signal
import subprocess
import sys
import threading
import time
from typing import Union

from debugpy import common
from debugpy.common import log, util
from debugpy.adapter import components, launchers, servers


_lock = threading.RLock()
_sessions = set()
_sessions_changed = threading.Event()
_MAX_ANCESTOR_DEPTH = 64


def _get_parent_pid_linux(pid: int) -> Union[int, None]:
    try:
        with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="replace") as f:
            stat = f.read()
    except OSError:
        return None
    rparen = stat.rfind(")")
    if rparen == -1:
        return None
    fields = stat[rparen + 1 :].split()
    if len(fields) < 2:
        return None
    try:
        return int(fields[1])
    except ValueError:
        return None


def _get_ppid_map_windows() -> dict[int, int]:
    from ctypes import wintypes

    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(PROCESSENTRY32W),
    ]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(PROCESSENTRY32W),
    ]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == INVALID_HANDLE_VALUE:
        return {}

    ppid_map: dict[int, int] = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            while True:
                ppid_map[entry.th32ProcessID] = entry.th32ParentProcessID
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snapshot)
    return ppid_map


def _get_ppid_map_ps() -> dict[int, int]:
    try:
        output = subprocess.check_output(
            ["ps", "-axo", "pid=,ppid="], text=True, timeout=5
        )
    except Exception:
        return {}
    ppid_map: dict[int, int] = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        try:
            ppid_map[int(parts[0])] = int(parts[1])
        except ValueError:
            continue
    return ppid_map


def is_descendant_pid(pid: int, ancestor_pids: set[int]) -> bool:
    """Returns True if pid is in ancestor_pids or is an OS process-tree descendant."""
    roots = {p for p in ancestor_pids if isinstance(p, int) and p > 0}
    if not isinstance(pid, int) or pid <= 0 or not roots:
        return False
    if pid in roots:
        return True

    if sys.platform.startswith("linux") and os.path.isdir("/proc"):
        current: Union[int, None] = pid
        visited: set[int] = set()
        for _ in range(_MAX_ANCESTOR_DEPTH):
            if current is None or current <= 1 or current in visited:
                return False
            visited.add(current)
            ppid = _get_parent_pid_linux(current)
            if ppid is None or ppid <= 0:
                return False
            if ppid in roots:
                return True
            current = ppid
        return False

    ppid_map = (
        _get_ppid_map_windows() if sys.platform == "win32" else _get_ppid_map_ps()
    )
    current = pid
    visited = set()
    for _ in range(_MAX_ANCESTOR_DEPTH):
        if current <= 0 or current in visited:
            return False
        visited.add(current)
        ppid = ppid_map.get(current)
        if ppid is None or ppid <= 0:
            return False
        if ppid in roots:
            return True
        current = ppid
    return False


def has_launcher() -> bool:
    with _lock:
        return any(bool(session.launcher) for session in _sessions)


def launch_root_pids() -> set[int]:
    with _lock:
        return {
            session.launcher.pid
            for session in _sessions
            if session.launcher
            and isinstance(session.launcher.pid, int)
            and session.launcher.pid > 0
        }


def is_launch_descendant(pid: int) -> bool:
    return is_descendant_pid(pid, launch_root_pids())


class Session(util.Observable):
    """A debug session involving a client, an adapter, a launcher, and a debug server.

    The client and the adapter are always present, and at least one of launcher and debug
    server is present, depending on the scenario.
    """

    _counter = itertools.count(1)
    pid: Union[int, None] = None

    def __init__(self):
        from debugpy.adapter import clients

        super().__init__()

        self.lock = threading.RLock()
        self.id = next(self._counter)
        self._changed_condition = threading.Condition(self.lock)

        self.client = components.missing(self, clients.Client)
        """The client component. Always present."""

        self.launcher = components.missing(self, launchers.Launcher)
        """The launcher componet. Always present in "launch" sessions, and never
        present in "attach" sessions.
        """

        self.server = components.missing(self, servers.Server)
        """The debug server component. Always present, unless this is a "launch"
        session with "noDebug".
        """

        self.no_debug = None
        """Whether this is a "noDebug" session."""

        self.pid = None
        """Process ID of the debuggee process."""

        self.debug_options = {}
        """Debug options as specified by "launch" or "attach" request."""

        self.is_finalizing = False
        """Whether finalize() has been invoked."""

        self.observers = [*self.observers, lambda *_: self.notify_changed()]

    def __str__(self):
        return f"Session[{self.id}]"

    def __enter__(self):
        """Lock the session for exclusive access."""
        self.lock.acquire()
        return self

    def __exit__(self, exc_type, exc_value, exc_tb):
        """Unlock the session."""
        self.lock.release()

    def register(self):
        with _lock:
            _sessions.add(self)
            _sessions_changed.set()

    def notify_changed(self):
        with self:
            self._changed_condition.notify_all()

        # A session is considered ended once all components disconnect, and there
        # are no further incoming messages from anything to handle.
        components = self.client, self.launcher, self.server
        if all(not com or not com.is_connected for com in components):
            with _lock:
                if self in _sessions:
                    log.info("{0} has ended.", self)
                    _sessions.remove(self)
                    _sessions_changed.set()

    def wait_for(self, predicate, timeout: Union[float, None]=None):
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
        def wait_for_timeout():
            if timeout is not None:
                time.sleep(timeout)
            wait_for_timeout.timed_out = True # pyright: ignore[reportFunctionMemberAccess]
            self.notify_changed()

        wait_for_timeout.timed_out = False # pyright: ignore[reportFunctionMemberAccess]
        
        if timeout is not None:
            thread = threading.Thread(
                target=wait_for_timeout, name="Session.wait_for() timeout"
            )
            thread.daemon = True
            thread.start()

        with self:
            while not predicate():
                if wait_for_timeout.timed_out: # pyright: ignore[reportFunctionMemberAccess]
                    return False
                self._changed_condition.wait()
            return True

    def finalize(self, why, terminate_debuggee=None):
        """Finalizes the debug session.

        If the server is present, sends "disconnect" request with "terminateDebuggee"
        set as specified request to it; waits for it to disconnect, allowing any
        remaining messages from it to be handled; and closes the server channel.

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
        log.info("{0}; finalizing {1}.", why, self)

        if terminate_debuggee is None:
            terminate_debuggee = bool(self.launcher)

        try:
            self._finalize(why, terminate_debuggee)
        except Exception:
            # Finalization should never fail, and if it does, the session is in an
            # indeterminate and likely unrecoverable state, so just fail fast.
            log.swallow_exception("Fatal error while finalizing {0}", self)
            os._exit(1)

        log.info("{0} finalized.", self)

    def _finalize(self, why, terminate_debuggee):
        # If the client started a session, and then disconnected before issuing "launch"
        # or "attach", the main thread will be blocked waiting for the first server
        # connection to come in - unblock it, so that we can exit.
        servers.dont_wait_for_first_connection()

        if self.server:
            if self.server.is_connected:
                if terminate_debuggee and self.launcher and self.launcher.is_connected:
                    # If we were specifically asked to terminate the debuggee, and we
                    # can ask the launcher to kill it, do so instead of disconnecting
                    # from the server to prevent debuggee from running any more code.
                    self.launcher.terminate_debuggee()
                elif self.server.channel is not None:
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
            # here, because the final "terminated" event will only come after reading
            # user input in wait-on-exit scenarios. In addition, if the process was
            # replaced in situ, the launcher might still have more output to capture
            # from its replacement.
            log.info("{0} waiting for {1} to disconnect...", self, self.launcher)
            self.wait_for(lambda: not self.launcher.is_connected)

            try:
                if self.launcher.channel is not None:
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
                    if self.client.channel is not None:
                        self.client.channel.send_event("terminated", body)
                except Exception:
                    pass

            if (
                self.client.start_request is not None
                and self.client.start_request.command == "launch"
                and not (self.server and self.server.connection.process_replaced)
            ):
                servers.stop_serving()
                if terminate_debuggee:
                    log.info(
                        '"launch" session ended - killing remaining debuggee processes.'
                    )

                    pids_killed = set()
                    root_pids: set[int] = set()
                    if (
                        self.launcher
                        and isinstance(self.launcher.pid, int)
                        and self.launcher.pid > 0
                    ):
                        # Already killed above.
                        pids_killed.add(self.launcher.pid)
                        root_pids.add(self.launcher.pid)

                    while True:
                        conns = [
                            conn
                            for conn in servers.connections()
                            if conn.pid not in pids_killed
                        ]
                        if not len(conns):
                            break
                        for conn in conns:
                            pids_killed.add(conn.pid)
                            if conn.pid is None or conn.pid <= 0:
                                log.warning(
                                    "Refusing to kill {0} with invalid PID.", conn
                                )
                                continue
                            if (
                                not conn.is_verified_launch_descendant
                                and not is_descendant_pid(conn.pid, root_pids)
                            ):
                                log.warning(
                                    "Refusing to kill {0}: PID is not a verified "
                                    "descendant of {1}.",
                                    conn,
                                    self,
                                )
                                try:
                                    conn.channel.close()
                                except Exception:
                                    log.swallow_exception()
                                continue
                            log.info("Killing {0}", conn)
                            try:
                                os.kill(conn.pid, signal.SIGTERM)
                            except Exception:
                                log.swallow_exception("Failed to kill {0}", conn)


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
    if not _sessions:
        return
    session = sorted(_sessions, key=lambda session: session.id)[0]
    client = session.client
    if client is not None:
        client.report_sockets()
