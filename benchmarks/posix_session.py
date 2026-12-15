# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Own a fresh POSIX session, including groups created by the launcher.

By default only foreground, non-daemonizing workloads are admitted. When
``contain_detached=True`` is requested (for opt-in out-of-process
``debugpy.listen()`` diagnostics), detached ``setsid()`` descendants are also
owned via ``PR_SET_CHILD_SUBREAPER`` + ``/proc`` ancestry on Linux and via a
pre-verified exclusive working-directory vnode on macOS.
"""

from __future__ import annotations

from contextlib import suppress
import ctypes
import errno
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import time


_DARWIN_PROC_ALL_PIDS = 1
_DARWIN_PROC_PIDTBSDINFO = 3
_DARWIN_PROC_PIDVNODEPATHINFO = 9
_DARWIN_SZOMB = 5
_DARWIN_MAXCOMLEN = 16
_DARWIN_MAXPATHLEN = 1024


class _DarwinProcBsdInfo(ctypes.Structure):
    _fields_ = [
        ("pbi_flags", ctypes.c_uint32),
        ("pbi_status", ctypes.c_uint32),
        ("pbi_xstatus", ctypes.c_uint32),
        ("pbi_pid", ctypes.c_uint32),
        ("pbi_ppid", ctypes.c_uint32),
        ("pbi_uid", ctypes.c_uint32),
        ("pbi_gid", ctypes.c_uint32),
        ("pbi_ruid", ctypes.c_uint32),
        ("pbi_rgid", ctypes.c_uint32),
        ("pbi_svuid", ctypes.c_uint32),
        ("pbi_svgid", ctypes.c_uint32),
        ("rfu_1", ctypes.c_uint32),
        ("pbi_comm", ctypes.c_char * _DARWIN_MAXCOMLEN),
        ("pbi_name", ctypes.c_char * (2 * _DARWIN_MAXCOMLEN)),
        ("pbi_nfiles", ctypes.c_uint32),
        ("pbi_pgid", ctypes.c_uint32),
        ("pbi_pjobc", ctypes.c_uint32),
        ("e_tdev", ctypes.c_uint32),
        ("e_tpgid", ctypes.c_uint32),
        ("pbi_nice", ctypes.c_int32),
        ("pbi_start_tvsec", ctypes.c_uint64),
        ("pbi_start_tvusec", ctypes.c_uint64),
    ]


class _DarwinVinfoStat(ctypes.Structure):
    _fields_ = [
        ("vst_dev", ctypes.c_uint32),
        ("vst_mode", ctypes.c_uint16),
        ("vst_nlink", ctypes.c_uint16),
        ("vst_ino", ctypes.c_uint64),
        ("vst_uid", ctypes.c_uint32),
        ("vst_gid", ctypes.c_uint32),
        ("vst_atime", ctypes.c_int64),
        ("vst_atimensec", ctypes.c_int64),
        ("vst_mtime", ctypes.c_int64),
        ("vst_mtimensec", ctypes.c_int64),
        ("vst_ctime", ctypes.c_int64),
        ("vst_ctimensec", ctypes.c_int64),
        ("vst_birthtime", ctypes.c_int64),
        ("vst_birthtimensec", ctypes.c_int64),
        ("vst_size", ctypes.c_int64),
        ("vst_blocks", ctypes.c_int64),
        ("vst_blksize", ctypes.c_int32),
        ("vst_flags", ctypes.c_uint32),
        ("vst_gen", ctypes.c_uint32),
        ("vst_rdev", ctypes.c_uint32),
        ("vst_qspare", ctypes.c_int64 * 2),
    ]


class _DarwinVnodeInfo(ctypes.Structure):
    _fields_ = [
        ("vi_stat", _DarwinVinfoStat),
        ("vi_type", ctypes.c_int32),
        ("vi_pad", ctypes.c_int32),
        ("vi_fsid", ctypes.c_int32 * 2),
    ]


class _DarwinVnodeInfoPath(ctypes.Structure):
    _fields_ = [
        ("vip_vi", _DarwinVnodeInfo),
        ("vip_path", ctypes.c_char * _DARWIN_MAXPATHLEN),
    ]


class _DarwinProcVnodePathInfo(ctypes.Structure):
    _fields_ = [
        ("pvi_cdir", _DarwinVnodeInfoPath),
        ("pvi_rdir", _DarwinVnodeInfoPath),
    ]


class _DarwinContainment:
    def __init__(self, session):
        self.session = session
        self.uid = os.getuid()
        self.libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        self.libproc.proc_listpids.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_int,
        ]
        self.libproc.proc_listpids.restype = ctypes.c_int
        self.libproc.proc_pidinfo.argtypes = [
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint64,
            ctypes.c_void_p,
            ctypes.c_int,
        ]
        self.libproc.proc_pidinfo.restype = ctypes.c_int

        cwd_stat = os.stat(".")
        expected_vnode = (cwd_stat.st_dev & 0xFFFFFFFF, cwd_stat.st_ino)
        self_bsd = self.bsdinfo(session)
        self_vnode = self.cwd_vnode(session)
        if (
            self_bsd is None
            or int(self_bsd.pbi_pid) != session
            or int(self_bsd.pbi_uid) != self.uid
            or self_vnode != expected_vnode
        ):
            raise OSError("Cannot verify macOS libproc containment metadata")
        self.start_tv = (int(self_bsd.pbi_start_tvsec), int(self_bsd.pbi_start_tvusec))
        self.owned_vnode = expected_vnode

        for pid in self.pids():
            if pid == session:
                continue
            bsd = self.bsdinfo(pid)
            if bsd is None or int(bsd.pbi_uid) != self.uid:
                continue
            if int(bsd.pbi_status) == _DARWIN_SZOMB:
                continue
            if self.cwd_vnode(pid) == self.owned_vnode:
                raise OSError(
                    f"Detached POSIX containment directory already in use by PID {pid}"
                )

    def pids(self):
        needed = self.libproc.proc_listpids(_DARWIN_PROC_ALL_PIDS, 0, None, 0)
        if needed <= 0:
            raise OSError(ctypes.get_errno(), "proc_listpids size query failed")
        count = max(needed // ctypes.sizeof(ctypes.c_int32), 256) + 64
        buf = (ctypes.c_int32 * count)()
        used = self.libproc.proc_listpids(
            _DARWIN_PROC_ALL_PIDS, 0, buf, ctypes.sizeof(buf)
        )
        if used < 0:
            raise OSError(ctypes.get_errno(), "proc_listpids failed")
        limit = min(count, used // ctypes.sizeof(ctypes.c_int32))
        return [int(buf[index]) for index in range(limit) if buf[index] > 0]

    def bsdinfo(self, pid):
        info = _DarwinProcBsdInfo()
        size = ctypes.sizeof(info)
        read = self.libproc.proc_pidinfo(
            pid, _DARWIN_PROC_PIDTBSDINFO, 0, ctypes.byref(info), size
        )
        return info if read == size else None

    def cwd_vnode(self, pid):
        info = _DarwinProcVnodePathInfo()
        size = ctypes.sizeof(info)
        read = self.libproc.proc_pidinfo(
            pid, _DARWIN_PROC_PIDVNODEPATHINFO, 0, ctypes.byref(info), size
        )
        if read != size:
            return None
        stat = info.pvi_cdir.vip_vi.vi_stat
        return (int(stat.vst_dev), int(stat.vst_ino))

    def members(self):
        found = []
        for pid in self.pids():
            if pid == self.session:
                continue
            bsd = self.bsdinfo(pid)
            if (
                bsd is None
                or int(bsd.pbi_uid) != self.uid
                or int(bsd.pbi_status) == _DARWIN_SZOMB
            ):
                continue
            try:
                in_session = os.getsid(pid) == self.session
            except ProcessLookupError:
                continue
            if in_session:
                found.append((pid, int(bsd.pbi_pgid), False, None))
                continue
            started = (int(bsd.pbi_start_tvsec), int(bsd.pbi_start_tvusec))
            if started >= self.start_tv and self.cwd_vnode(pid) == self.owned_vnode:
                found.append((pid, int(bsd.pbi_pgid), True, started))
        return found

    def kill_detached(self, pid, expected_start):
        bsd = self.bsdinfo(pid)
        if (
            bsd is None
            or int(bsd.pbi_uid) != self.uid
            or int(bsd.pbi_status) == _DARWIN_SZOMB
        ):
            return False
        started = (int(bsd.pbi_start_tvsec), int(bsd.pbi_start_tvusec))
        if started != expected_start or self.cwd_vnode(pid) != self.owned_vnode:
            return False
        try:
            os.kill(pid, signal.SIGKILL)
            return True
        except ProcessLookupError:
            return False


def _send(sock, value):
    sock.sendall(json.dumps(value).encode("ascii") + b"\n")


def _receive(stream):
    line = stream.readline()
    if not line:
        raise EOFError("POSIX supervisor control channel closed")
    return json.loads(line)


def _linux_read_stat(pid):
    try:
        fields = Path(f"/proc/{pid}/stat").read_bytes().rpartition(b") ")[2].split()
        return (
            fields[0],
            int(fields[1]),
            int(fields[2]),
            int(fields[3]),
            int(fields[19]),
        )
    except (
        FileNotFoundError,
        ProcessLookupError,
        PermissionError,
        IndexError,
        ValueError,
    ):
        return None


def _linux_is_descendant(pid, session, supervisor_start, table=None):
    visited = set()
    current = pid
    while current not in visited and current > 1:
        visited.add(current)
        entry = _linux_read_stat(current) if table is None else table.get(current)
        if entry is None:
            return False
        _, ppid, _, _, starttime = entry
        if starttime < supervisor_start:
            return False
        if ppid == session:
            return True
        current = ppid
    return False


def _linux_kill_detached(pid, session, supervisor_start, uid):
    try:
        if os.stat(f"/proc/{pid}").st_uid != uid:
            return False
    except OSError:
        return False
    if hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal"):
        try:
            pidfd = os.pidfd_open(pid, 0)
        except ProcessLookupError:
            return False
        except OSError as exc:
            if exc.errno != errno.ENOSYS:
                return False
            pidfd = None
        if pidfd is not None:
            try:
                if not _linux_is_descendant(pid, session, supervisor_start):
                    return False
                signal.pidfd_send_signal(pidfd, signal.SIGKILL)
                return True
            except ProcessLookupError:
                return False
            finally:
                os.close(pidfd)
    if not _linux_is_descendant(pid, session, supervisor_start):
        return False
    try:
        os.kill(pid, signal.SIGKILL)
        return True
    except ProcessLookupError:
        return False


def _members(session, *, contain_detached=False, supervisor_start=0, darwin=None):
    # Linux provides state, ppid, process group, session, and start time in /proc.
    if sys.platform == "linux":
        table = {}
        for path in Path("/proc").iterdir():
            if not path.name.isdigit():
                continue
            pid = int(path.name)
            entry = _linux_read_stat(pid)
            if entry is not None:
                table[pid] = entry
        members = []
        for pid, (state, _, group, sid, starttime) in table.items():
            if pid == session or state in (b"Z", b"X"):
                continue
            if sid == session:
                members.append((pid, group, False, starttime))
            elif contain_detached and _linux_is_descendant(
                pid, session, supervisor_start, table
            ):
                members.append((pid, group, True, starttime))
        return members

    if darwin is not None:
        return darwin.members()

    # Darwin does not expose /proc. The parent stays alive as session leader
    # while we verify session membership for each same-user process.
    output = subprocess.check_output(
        ["/bin/ps", "-x", "-U", str(os.getuid()), "-o", "pid=,state="],
        stdin=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=3,
    )
    members = []
    for row in output.splitlines():
        pid, state = row.split()
        pid = int(pid)
        if pid == session or state.startswith(b"Z"):
            continue
        try:
            if os.getsid(pid) == session:
                members.append((pid, os.getpgid(pid), False, None))
        except ProcessLookupError:
            pass
    return members


def _kill_group(group):
    # Never signal a numeric group observed in a snapshot. Joining is an atomic
    # same-session check: an exited/reused group in another session cannot be
    # joined, and kill(0) then acts on the caller's own group, not a stale ID.
    child = os.fork()
    if not child:
        try:
            os.setpgid(0, group)
        except (PermissionError, ProcessLookupError):
            os._exit(0)
        os.kill(0, signal.SIGKILL)
        os._exit(1)
    _, status = os.waitpid(child, 0)
    if os.waitstatus_to_exitcode(status) not in (0, -signal.SIGKILL):
        raise OSError("POSIX session cleanup worker failed")


def _serve(sock, stream, command, *, contain_detached=False):
    session = os.getpid()
    uid = os.getuid()
    if os.getsid(0) != session or os.getpgrp() != session:
        raise OSError("POSIX supervisor does not own its session")
    subreaper = sys.platform == "linux"
    supervisor_start = 0
    darwin = None
    detached_scope = None
    if subreaper:
        # Reap/account for orphaned children even when the adapter exits first.
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
            raise OSError(ctypes.get_errno(), "Cannot establish benchmark subreaper")
        self_stat = _linux_read_stat(session)
        if self_stat is None:
            raise OSError("Cannot read Linux supervisor /proc stat")
        supervisor_start = self_stat[4]
        if contain_detached:
            detached_scope = "linux_subreaper"
    elif sys.platform == "darwin" and contain_detached:
        darwin = _DarwinContainment(session)
        detached_scope = "darwin_cwd_vnode"
    elif contain_detached:
        raise OSError(f"Detached POSIX containment is unsupported on {sys.platform}")

    _send(sock, {"ready": True})
    if _receive(stream) != ["start"]:
        raise OSError("Expected POSIX supervisor start")
    started_ns = time.perf_counter_ns()
    # This process is single-threaded. Start the command in its own group
    # without starting another session; the launcher may create more groups.
    root = subprocess.Popen(command, preexec_fn=os.setpgrp)
    cpu_ns = 0

    def current_members():
        return _members(
            session,
            contain_detached=contain_detached,
            supervisor_start=supervisor_start,
            darwin=darwin,
        )

    def reap():
        nonlocal cpu_ns
        while True:
            try:
                pid, status, usage = os.wait4(-1, os.WNOHANG)
            except ChildProcessError:
                return True
            if not pid:
                return False
            if pid == root.pid:
                root.returncode = os.waitstatus_to_exitcode(status)
            cpu_ns += round((usage.ru_utime + usage.ru_stime) * 1e9)

    def finish(timeout, force):
        deadline = time.monotonic() + timeout
        forced = False
        scope = "contained_tree" if subreaper else "root_and_waited_descendants"
        extra = {"detached_scope": detached_scope} if detached_scope else {}
        members = []
        while True:
            no_children = reap()
            if not force and root.returncode not in (None, 0):
                return {
                    "returncode": root.returncode,
                    "forced": False,
                    **extra,
                }
            if force or root.returncode is not None:
                members = current_members()
                if root.returncode is not None and not members and no_children:
                    return {
                        "returncode": root.returncode,
                        "forced": forced,
                        "cpu_time_ns": cpu_ns,
                        "cpu_scope": scope,
                        **extra,
                    }
                if force:
                    groups = {
                        group for _, group, detached, _ in members if not detached
                    }
                    if session in groups:
                        raise OSError("Workload joined the supervisor's process group")
                    for group in groups:
                        _kill_group(group)
                    forced |= bool(groups)
                    for pid, _, detached, token in members:
                        if not detached:
                            continue
                        if subreaper:
                            forced |= _linux_kill_detached(
                                pid, session, supervisor_start, uid
                            )
                        elif darwin is not None:
                            forced |= darwin.kill_detached(pid, token)
            if time.monotonic() >= deadline:
                members = current_members()
                return {
                    "timeout": True,
                    "returncode": root.returncode,
                    "forced": forced,
                    "remaining_pids": [pid for pid, _, _, _ in members],
                    "cpu_time_ns": cpu_ns,
                    "cpu_scope": scope,
                    **extra,
                }
            if force:
                time.sleep(0.01)
            elif select.select([sock], [], [], 0.01)[0]:
                raise EOFError(
                    "Controller disconnected while waiting for POSIX session"
                )

    complete = False
    try:
        with open(os.devnull, "r+b", buffering=0) as null:
            for fd in (0, 1, 2):
                os.dup2(null.fileno(), fd)
        _send(sock, {"pid": root.pid, "started_ns": started_ns})
        while True:
            operation, *args = _receive(stream)
            if operation == "wait":
                _send(sock, finish(args[0], False))
            elif operation == "close":
                result = finish(10, True)
                complete = not result.get("timeout", False)
                _send(sock, result)
                return
            elif operation == "snapshot":
                members = current_members()
                _send(sock, {"pids": [pid for pid, _, _, _ in members]})
            elif operation == "owns":
                (target_pid,) = args
                owned = any(pid == target_pid for pid, _, _, _ in current_members())
                _send(sock, {"owned": owned})
            else:
                raise OSError(f"Unknown POSIX supervisor operation: {operation}")
    except (EOFError, BrokenPipeError, ConnectionResetError):
        pass  # The controller died; it no longer owns the control socket.
    finally:
        if not complete and finish(10, True).get("timeout"):
            raise TimeoutError("POSIX session cleanup did not complete")


class SessionProcess:
    def __init__(self, command, env, cwd, *, contain_detached=False):
        self.args = command
        self.contain_detached = contain_detached
        self.returncode = None
        self.pid = None
        self._closed = False
        self._supervisor = None
        self._socket, child = socket.socketpair()
        self._stream = self._socket.makefile("rb")
        try:
            with child:
                self._supervisor = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-S",
                        str(Path(__file__).resolve()),
                        str(child.fileno()),
                        "1" if contain_detached else "0",
                        *command,
                    ],
                    env=env,
                    cwd=cwd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                    pass_fds=(child.fileno(),),
                    bufsize=0,
                )
            stdin, stdout, stderr = (
                self._supervisor.stdin,
                self._supervisor.stdout,
                self._supervisor.stderr,
            )
            assert stdin is not None and stdout is not None and stderr is not None
            self.stdin, self.stdout, self.stderr = stdin, stdout, stderr
            self.session = self._supervisor.pid
            if self._receive(10) != {"ready": True}:
                raise OSError("POSIX supervisor did not establish ownership")
            result = self._request(["start"], 10)
            self.pid = result["pid"]
            self.started_ns = result["started_ns"]
        except BaseException:
            self.close()
            raise

    def _receive(self, timeout):
        self._socket.settimeout(timeout)
        try:
            result = _receive(self._stream)
        except EOFError as exc:
            raise OSError(str(exc)) from exc
        if "error" in result:
            raise OSError(result["error"])
        return result

    def _request(self, command, timeout):
        self._socket.settimeout(timeout)
        _send(self._socket, command)
        result = self._receive(timeout)
        if "returncode" in result:
            self.returncode = result["returncode"]
        return result

    def wait(self, timeout):
        result = self._request(["wait", timeout], timeout + 4)
        if result.get("timeout"):
            raise subprocess.TimeoutExpired(self.args, timeout)
        return self.returncode

    def snapshot(self):
        return self._request(["snapshot"], 4)

    def owns(self, pid):
        try:
            if os.getsid(pid) == self.session:
                return True
        except ProcessLookupError:
            return False
        if not self.contain_detached or self._closed:
            return False
        return bool(self._request(["owns", pid], 4).get("owned"))

    def finish(self):
        supervisor = self._supervisor
        assert supervisor is not None
        result = self._request(["close"], 14)
        if result.get("timeout"):
            remaining = result.get("remaining_pids", [])
            err = TimeoutError(
                f"Benchmark POSIX session did not exit; remaining PIDs: {remaining}"
            )
            err.cleanup_result = result  # type: ignore[attr-defined]
            raise err
        if supervisor.wait(timeout=4) != 0:
            err = OSError("Benchmark POSIX supervisor failed to exit")
            err.cleanup_result = result  # type: ignore[attr-defined]
            raise err
        return result

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._stream.close()
        self._socket.close()
        if self._supervisor is not None:
            # EOF also triggers cleanup if startup or a control request failed.
            try:
                self._supervisor.wait(timeout=18)
            finally:
                for pipe in (
                    self._supervisor.stdin,
                    self._supervisor.stdout,
                    self._supervisor.stderr,
                ):
                    if pipe is not None:
                        pipe.close()


def main():
    fd, detached_flag, *command = sys.argv[1:]
    with socket.socket(fileno=int(fd)) as sock, sock.makefile("rb") as stream:
        try:
            _serve(
                sock,
                stream,
                command,
                contain_detached=(detached_flag == "1"),
            )
        except (OSError, EOFError, subprocess.SubprocessError) as exc:
            with suppress(BrokenPipeError, ConnectionResetError):
                _send(sock, {"error": str(exc)})
            raise


if __name__ == "__main__":
    main()
