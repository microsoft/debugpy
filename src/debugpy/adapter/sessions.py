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


def _get_proc_stat_field(pid: int, index: int) -> Union[int, None]:
    """Returns a numeric field of /proc/<pid>/stat, where index 0 corresponds to
    field 3 as numbered in proc_pid_stat(5).
    """
    try:
        with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="replace") as f:
            stat = f.read()
    except OSError:
        return None
    # Field 2 is the parenthesized process name, which can itself contain spaces and
    # parentheses.
    rparen = stat.rfind(")")
    if rparen == -1:
        return None
    try:
        return int(stat[rparen + 1 :].split()[index])
    except (IndexError, ValueError):
        return None


def _linux_process_info():
    # Fields 4 (ppid) and 22 (starttime).
    return (
        lambda pid: _get_proc_stat_field(pid, 1),
        lambda pid: _get_proc_stat_field(pid, 19),
    )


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


def _get_process_times_windows(kernel32, handle) -> Union[int, None]:
    from ctypes import wintypes

    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [
        ctypes.POINTER(wintypes.FILETIME)
    ] * 4
    kernel32.GetProcessTimes.restype = wintypes.BOOL

    times = [wintypes.FILETIME() for _ in range(4)]
    if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
        return None
    creation_time = times[0]
    return (creation_time.dwHighDateTime << 32) | creation_time.dwLowDateTime


def _get_start_time_windows(pid: int) -> Union[int, None]:
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        return _get_process_times_windows(kernel32, handle)
    finally:
        kernel32.CloseHandle(handle)


def _terminate_process_windows(pid: int, start_time) -> bool:
    from ctypes import wintypes

    PROCESS_TERMINATE = 0x0001
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    # Pin the process with one handle for both identity verification and termination,
    # so the PID can't be reused between the check and TerminateProcess().
    handle = kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE, False, pid
    )
    if not handle:
        return False
    try:
        if _get_process_times_windows(kernel32, handle) != start_time:
            return False
        return bool(kernel32.TerminateProcess(handle, int(signal.SIGTERM)))
    finally:
        kernel32.CloseHandle(handle)


def _windows_process_info():
    ppid_map = None

    def get_parent_pid(pid):
        nonlocal ppid_map
        if ppid_map is None:
            ppid_map = _get_ppid_map_windows()
        ppid = ppid_map.get(pid)
        if ppid is None:
            return None
        # Windows doesn't update the parent PID of a process when its parent exits,
        # so it might refer to an unrelated process that reused the PID afterwards,
        # which would have been created after the child.
        child_start_time = _get_start_time_windows(pid)
        parent_start_time = _get_start_time_windows(ppid)
        if (
            child_start_time is None
            or parent_start_time is None
            or parent_start_time > child_start_time
        ):
            return None
        return ppid

    return get_parent_pid, _get_start_time_windows


def _ps_process_info():
    # A single snapshot is used for both lookups, so that they are consistent.
    table = None

    def get(pid, index):
        nonlocal table
        if table is None:
            table = {}
            try:
                output = subprocess.check_output(
                    ["ps", "-axo", "pid=,ppid=,lstart="],
                    stdin=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=5,
                )
            except Exception:
                output = ""
            for line in output.splitlines():
                parts = line.split()
                if len(parts) < 3:
                    continue
                try:
                    table[int(parts[0])] = (int(parts[1]), " ".join(parts[2:]))
                except ValueError:
                    continue
        entry = table.get(pid)
        return None if entry is None else entry[index]

    return (lambda pid: get(pid, 0)), (lambda pid: get(pid, 1))


def _get_process_info():
    """Returns functions that look up the parent PID and the start time of a process.

    The start time identifies a process even if its PID is reused later.
    """
    if sys.platform.startswith("linux") and os.path.isdir("/proc"):
        return _linux_process_info()
    if sys.platform == "win32":
        return _windows_process_info()
    return _ps_process_info()


def get_process_start_time(pid: int):
    """Returns the OS start time identifying pid, or None if unavailable."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        _, get_start_time = _get_process_info()
        return get_start_time(pid)
    except Exception:
        log.swallow_exception(
            "Failed to get the start time of PID={0}:", pid, level="warning"
        )
        return None


def _has_ancestor(
    pid: int, roots: dict[int, object], get_parent_pid, get_start_time
) -> bool:
    current = pid
    current_start_time = get_start_time(pid)
    if current_start_time is None:
        return False
    visited: set[int] = set()
    for _ in range(_MAX_ANCESTOR_DEPTH):
        if current <= 1 or current in visited:
            return False
        visited.add(current)
        ppid = get_parent_pid(current)
        if ppid is None or ppid <= 0:
            return False
        parent_start_time = get_start_time(ppid)
        if parent_start_time is None:
            return False
        # When start times are comparable integers (Linux jiffies, Windows FILETIME),
        # an ancestor must not have been created after its child (PID reuse).
        if (
            isinstance(parent_start_time, int)
            and isinstance(current_start_time, int)
            and parent_start_time > current_start_time
        ):
            return False
        if ppid in roots:
            return parent_start_time == roots[ppid]
        current = ppid
        current_start_time = parent_start_time
    return False


def get_descendant_start_time(pid: int, ancestor_roots: dict[int, object]):
    """If pid refers to one of ancestor_roots (matching its recorded start time) or to
    an OS process-tree descendant of one of them, returns the start time of that
    process, which can be passed to is_same_process() / terminate_process() later.
    Otherwise, or if that can't be determined, returns None.
    """
    roots = {
        p: st
        for p, st in ancestor_roots.items()
        if isinstance(p, int) and p > 0 and st is not None
    }
    if not isinstance(pid, int) or pid <= 0 or not roots:
        return None
    try:
        get_parent_pid, get_start_time = _get_process_info()
        start_time = get_start_time(pid)
        if start_time is None:
            return None
        is_verified = (pid in roots and start_time == roots[pid]) or _has_ancestor(
            pid, roots, get_parent_pid, get_start_time
        )
        if not is_verified:
            return None
        # Make sure that the PID wasn't reused while its ancestry was being checked.
        return start_time if get_start_time(pid) == start_time else None
    except Exception:
        log.swallow_exception(
            "Failed to determine whether PID={0} is a descendant of {1}:",
            pid,
            sorted(roots),
            level="warning",
        )
        return None


def is_same_process(pid: int, start_time) -> bool:
    """Whether pid still refers to the process that had the specified start time."""
    if not isinstance(pid, int) or pid <= 0 or start_time is None:
        return False
    try:
        _, get_start_time = _get_process_info()
        return get_start_time(pid) == start_time
    except Exception:
        log.swallow_exception(
            "Failed to get the start time of PID={0}:", pid, level="warning"
        )
        return False


def terminate_process(pid: int, start_time) -> bool:
    """Terminates pid only if the process can be pinned by a stable OS handle and still
    refers to the process with the specified start time. Fails closed without signaling
    if the identity doesn't match or cannot be pinned on this platform.
    """
    if not isinstance(pid, int) or pid <= 0 or start_time is None:
        return False

    if sys.platform == "win32":
        return _terminate_process_windows(pid, start_time)

    pidfd_open = getattr(os, "pidfd_open", None)
    pidfd_send_signal = getattr(signal, "pidfd_send_signal", None)
    if pidfd_open is None or pidfd_send_signal is None:
        return False

    try:
        # Pin the process, so that its PID can't be reused by another process
        # between the identity check below and sending the signal.
        pidfd = pidfd_open(pid)
    except OSError:
        return False
    try:
        if not is_same_process(pid, start_time):
            return False
        try:
            pidfd_send_signal(pidfd, signal.SIGTERM)
        except OSError:
            return False
        return True
    finally:
        os.close(pidfd)


def _request_channel_terminate(channel, timeout: float = 1.0) -> None:
    """Asks a connected debug server to terminate itself over its own DAP channel,
    without signaling any OS PID or letting pydevd kill child PIDs unpinned.
    """
    done = threading.Event()
    req = channel.send_request(
        "terminate", {"terminateChildProcesses": False, "onTerminate": "kill"}
    )
    if hasattr(req, "on_response"):
        req.on_response(lambda _response: done.set())
        done.wait(timeout=timeout)


def launch_roots() -> dict[int, object]:
    with _lock:
        roots: dict[int, object] = {}
        for session in _sessions:
            launcher = session.launcher
            if (
                launcher
                and isinstance(launcher.pid, int)
                and launcher.pid > 0
                and getattr(launcher, "pid_start_time", None) is not None
            ):
                roots[launcher.pid] = launcher.pid_start_time
        return roots


def get_launch_descendant_start_time(pid: int):
    return get_descendant_start_time(pid, launch_roots())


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
                log.info(
                    '"launch" session ended - killing remaining debuggee processes.'
                )

                pids_killed = set()
                root_pids: dict[int, object] = {}
                if self.launcher and self.launcher.pid is not None:
                    # Already killed above.
                    pids_killed.add(self.launcher.pid)
                    launcher_start_time = getattr(
                        self.launcher, "pid_start_time", None
                    )
                    if launcher_start_time is not None:
                        root_pids[self.launcher.pid] = launcher_start_time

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
                        # The PID is self-reported by the debug server, so only signal
                        # processes that are verifiably part of the debuggee's tree.
                        start_time = conn.launch_descendant_start_time
                        if start_time is None:
                            start_time = get_descendant_start_time(conn.pid, root_pids)
                        if start_time is None:
                            log.warning(
                                "Not killing {0}: it is not a known descendant of "
                                "the debuggee.",
                                conn,
                            )
                            try:
                                conn.channel.close()
                            except Exception:
                                log.swallow_exception()
                            continue
                        log.info("Killing {0}", conn)
                        try:
                            # Pin the process by OS handle and re-verify its start time
                            # before terminating it so a reused PID is never signaled.
                            if not terminate_process(conn.pid, start_time):
                                if is_same_process(conn.pid, start_time):
                                    # Platform/kernel couldn't pin a process handle
                                    # (e.g. macOS); ask the connected server itself to
                                    # exit over DAP instead of signaling an unpinned PID.
                                    try:
                                        _request_channel_terminate(conn.channel)
                                    except Exception:
                                        log.swallow_exception(
                                            "Failed to request termination of {0}:",
                                            conn,
                                            level="warning",
                                        )
                                else:
                                    log.warning(
                                        "Not killing {0}: its PID no longer refers to "
                                        "the verified process.",
                                        conn,
                                    )
                                conn.channel.close()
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
