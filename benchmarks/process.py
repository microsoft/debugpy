# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Creation-owned containment for neutral benchmark processes."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from contextlib import ExitStack
import math
import os
import subprocess
import sys
import threading
import time


SUPPORTED_PLATFORMS = ("win32", "linux", "darwin")
_BASIC_ACCOUNTING = 1  # JobObjectBasicAccountingInformation
_PROCESS_ID_LIST = 3  # JobObjectBasicProcessIdList
_EXTENDED_LIMITS = 9  # JobObjectExtendedLimitInformation


class Job:
    def __init__(self):
        if sys.platform != "win32":
            raise OSError("Performance sessions currently require Windows Job Objects.")

        class IO(ctypes.Structure):
            _fields_ = [
                (name, ctypes.c_uint64)
                for name in (
                    "read_operations",
                    "write_operations",
                    "other_operations",
                    "read_bytes",
                    "write_bytes",
                    "other_bytes",
                )
            ]

        class Limits(ctypes.Structure):
            _fields_ = [
                ("process_time", ctypes.c_int64),
                ("job_time", ctypes.c_int64),
                ("flags", wintypes.DWORD),
                ("minimum_working_set", ctypes.c_size_t),
                ("maximum_working_set", ctypes.c_size_t),
                ("active_process_limit", wintypes.DWORD),
                ("affinity", ctypes.c_size_t),
                ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD),
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("basic", Limits),
                ("io", IO),
                ("process_memory", ctypes.c_size_t),
                ("job_memory", ctypes.c_size_t),
                ("peak_process_memory", ctypes.c_size_t),
                ("peak_job_memory", ctypes.c_size_t),
            ]

        class Accounting(ctypes.Structure):
            _fields_ = [
                ("user_time", ctypes.c_int64),
                ("kernel_time", ctypes.c_int64),
                ("period_user_time", ctypes.c_int64),
                ("period_kernel_time", ctypes.c_int64),
                ("page_faults", wintypes.DWORD),
                ("total_processes", wintypes.DWORD),
                ("active_processes", wintypes.DWORD),
                ("terminated_processes", wintypes.DWORD),
            ]

        self.accounting_type = Accounting
        self.extended_limits_type = ExtendedLimits
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        signatures = {
            "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            "SetInformationJobObject": (
                [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD],
                wintypes.BOOL,
            ),
            "QueryInformationJobObject": (
                [
                    wintypes.HANDLE,
                    ctypes.c_int,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                    ctypes.c_void_p,
                ],
                wintypes.BOOL,
            ),
            "OpenProcess": (
                [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD],
                wintypes.HANDLE,
            ),
            "AssignProcessToJobObject": (
                [wintypes.HANDLE, wintypes.HANDLE],
                wintypes.BOOL,
            ),
            "IsProcessInJob": (
                [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)],
                wintypes.BOOL,
            ),
            "TerminateJobObject": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
            "ResumeThread": ([wintypes.HANDLE], wintypes.DWORD),
            "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        }
        for name, (arguments, result) in signatures.items():
            function = getattr(self.api, name)
            function.argtypes = arguments
            function.restype = result
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.api.SetInformationJobObject(
            self.handle, _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def assign(self, pid):
        process = self.api.OpenProcess(0x0101, False, pid)
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not self.api.AssignProcessToJobObject(self.handle, process):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            if not self.api.CloseHandle(process):
                raise ctypes.WinError(ctypes.get_last_error())

    def _query(self, information_class, information_type):
        information = information_type()
        if not self.api.QueryInformationJobObject(
            self.handle,
            information_class,
            ctypes.byref(information),
            ctypes.sizeof(information),
            None,
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return information

    def active(self):
        return self._query(_BASIC_ACCOUNTING, self.accounting_type).active_processes

    def resources(self) -> dict[str, int]:
        accounting = self._query(_BASIC_ACCOUNTING, self.accounting_type)
        limits = self._query(_EXTENDED_LIMITS, self.extended_limits_type)
        return {
            "user_cpu_100ns": accounting.user_time,
            "kernel_cpu_100ns": accounting.kernel_time,
            "total_processes": accounting.total_processes,
            "active_processes": accounting.active_processes,
            "terminated_processes": accounting.terminated_processes,
            "peak_job_memory_bytes": limits.peak_job_memory,
        }

    def pids(self):
        class Pids(ctypes.Structure):
            _fields_ = [
                ("assigned", wintypes.DWORD),
                ("count", wintypes.DWORD),
                ("pids", ctypes.c_size_t * 256),
            ]

        value = self._query(_PROCESS_ID_LIST, Pids)
        if value.assigned != value.count:
            raise OSError("Incomplete benchmark job process list")
        return value.pids[: value.count]

    def owns(self, pid):
        process = self.api.OpenProcess(0x0400, False, pid)  # PROCESS_QUERY_INFORMATION
        if not process:
            error = ctypes.get_last_error()
            if error == 87:  # Process exited after enumeration.
                return False
            raise ctypes.WinError(error)
        try:
            result = wintypes.BOOL()
            if not self.api.IsProcessInJob(process, self.handle, ctypes.byref(result)):
                raise ctypes.WinError(ctypes.get_last_error())
            return bool(result.value)
        finally:
            if not self.api.CloseHandle(process):
                raise ctypes.WinError(ctypes.get_last_error())

    def terminate(self):
        if not self.api.TerminateJobObject(self.handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())

    def wait(self, timeout):
        deadline = time.monotonic() + timeout
        while self.active():
            if time.monotonic() >= deadline:
                raise TimeoutError("Benchmark process tree did not exit.")
            time.sleep(0.01)

    def close(self):
        if self.handle:
            handle, self.handle = self.handle, None
            if not self.api.CloseHandle(handle):
                raise ctypes.WinError(ctypes.get_last_error())


class _SuspendedProcess:
    """Keep the primary thread handle, which subprocess.Popen closes."""

    def __init__(self, args, env, cwd):
        import _winapi
        import msvcrt

        self.args = args
        self.returncode = None
        self._api = _winapi

        def pipe(mode):
            read, write = _winapi.CreatePipe(None, 0)
            parent, child = (write, read) if mode == "wb" else (read, write)
            child_handles.callback(_winapi.CloseHandle, child)
            try:
                fd = msvcrt.open_osfhandle(parent, os.O_BINARY | os.O_NOINHERIT)
            except OSError:
                _winapi.CloseHandle(parent)
                raise
            try:
                stream = os.fdopen(fd, mode, buffering=0)
            except BaseException:
                os.close(fd)
                raise
            resources.enter_context(stream)
            os.set_handle_inheritable(child, True)
            return stream, child

        with ExitStack() as resources, ExitStack() as child_handles:
            self.stdin, stdin = pipe("wb")
            self.stdout, stdout = pipe("rb")
            self.stderr, stderr = pipe("rb")
            startup = subprocess.STARTUPINFO(
                dwFlags=subprocess.STARTF_USESTDHANDLES,
                hStdInput=stdin,
                hStdOutput=stdout,
                hStdError=stderr,
                lpAttributeList={"handle_list": [stdin, stdout, stderr]},
            )
            CREATE_SUSPENDED = 0x4
            self._handle, self._thread, self.pid, _ = _winapi.CreateProcess(
                None,
                subprocess.list2cmdline(args),
                None,
                None,
                True,
                CREATE_SUSPENDED,
                env,
                os.fspath(cwd),
                startup,
            )
            resources.callback(_winapi.CloseHandle, self._handle)
            resources.callback(_winapi.CloseHandle, self._thread)
            try:
                child_handles.close()
            except BaseException:
                self.kill()
                self.wait(timeout=10)
                raise
            self._resources = resources.pop_all()

    def resume(self, kernel32):
        if kernel32.ResumeThread(self._thread) == wintypes.DWORD(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())

    def _wait(self, milliseconds):
        if (
            self.returncode is None
            and self._api.WaitForSingleObject(self._handle, milliseconds)
            == self._api.WAIT_OBJECT_0
        ):
            self.returncode = self._api.GetExitCodeProcess(self._handle)
        return self.returncode

    def wait(self, timeout):
        milliseconds = min(math.ceil(max(0, timeout) * 1000), self._api.INFINITE - 1)
        returncode = self._wait(milliseconds)
        if returncode is None:
            raise subprocess.TimeoutExpired(self.args, timeout)
        return returncode

    def poll(self):
        return self._wait(0)

    def kill(self):
        try:
            self._api.TerminateProcess(self._handle, 1)
        except PermissionError:
            if self.poll() is None:
                raise

    def close(self):
        self._resources.close()


class ProcessTree:
    def __init__(
        self,
        python,
        target,
        arguments,
        env,
        cwd,
        *,
        module=False,
        measure_resources=False,
        contain_detached=False,
    ):
        self.command = [
            str(python),
            "-s",
            "-u",
            "-Xfrozen_modules=off",
            *(("-m",) if module else ()),
            str(target),
            *map(str, arguments),
        ]
        self.env, self.cwd = env, cwd
        self.process = None
        self.job = None
        self._assigned = False
        self.readers = []
        self.measure_resources = measure_resources
        self.contain_detached = contain_detached
        self.stderr = bytearray()
        self.reader_errors = []
        self.cleanup = {"complete": False}
        self.resources = {
            "status": "not_collected",
            "reason": "The process tree did not reach final resource readout.",
        }
        self.session_resources = (
            self.resources if measure_resources and sys.platform == "win32" else {}
        )

    def __enter__(self):
        self.started_ns = time.perf_counter_ns()
        try:
            if sys.platform == "win32":
                self.job = Job()
                # A native venv launcher can spawn Python before a Python-level gate.
                self.process = _SuspendedProcess(self.command, self.env, self.cwd)
                self.job.assign(self.process.pid)
                self._assigned = True
                self.start_reader(self._read_stderr, "benchmark-stderr")
                self.process.resume(self.job.api)
            elif sys.platform in SUPPORTED_PLATFORMS:
                from benchmarks.posix_session import SessionProcess

                self.process = SessionProcess(
                    self.command,
                    self.env,
                    self.cwd,
                    contain_detached=self.contain_detached,
                )
                self.started_ns = self.process.started_ns
                self.start_reader(self._read_stderr, "benchmark-stderr")
            else:
                raise OSError(f"Unsupported benchmark process platform: {sys.platform}")
        except BaseException:
            self.close()
            raise
        return self

    def start_reader(self, function, name):
        thread = threading.Thread(target=function, name=name, daemon=True)
        thread.start()
        self.readers.append(thread)
        return thread

    def _read_stderr(self):
        process = self.process
        assert process is not None
        try:
            while True:
                chunk = process.stderr.read(65536)
                if not chunk:
                    return
                self.stderr.extend(chunk)
        except OSError as exc:
            self.reader_errors.append(str(exc))

    def wait(self, timeout):
        process = self.process
        assert process is not None
        deadline = time.monotonic() + timeout
        process.wait(timeout=timeout)
        if self.job is not None:
            self.job.wait(max(0, deadline - time.monotonic()))
        return process.returncode

    def owns(self, pid):
        if sys.platform == "win32":
            return False if self.job is None else self.job.owns(pid)
        process = self.process
        if process is None or isinstance(process, _SuspendedProcess):
            return False
        return process.owns(pid)

    def snapshot(self, *, cpu=False):
        import psutil

        if sys.platform == "win32":
            job = self.job
            assert job is not None
            pids, owns = job.pids(), job.owns
        else:
            session = self.process
            assert session is not None and not isinstance(session, _SuspendedProcess)
            pids, owns = session.snapshot()["pids"], session.owns
        process_count = rss_bytes = handles_or_fds = cpu_time_ns = 0
        measured_pids = []
        for pid in pids:
            try:
                process = psutil.Process(pid)
                if owns(pid):
                    with process.oneshot():
                        rss = process.memory_info().rss
                        handles = (
                            process.num_handles()
                            if sys.platform == "win32"
                            else process.num_fds()
                        )
                        times = process.cpu_times() if cpu else None
                    if process.is_running():
                        process_count += 1
                        rss_bytes += rss
                        handles_or_fds += handles
                        if times is not None:
                            measured_pids.append(pid)
                            cpu_time_ns += round((times.user + times.system) * 1e9)
            except (psutil.NoSuchProcess, ProcessLookupError):
                pass  # Exited between enumeration and measurement.
        metrics: dict[str, int | list[int]] = {
            "processes": process_count,
            "rss_bytes": rss_bytes,
            "handles_or_fds": handles_or_fds,
        }
        if cpu:
            metrics.update(pids=sorted(measured_pids), cpu_time_ns=cpu_time_ns)
        return metrics

    def close(self):
        job, self.job = self.job, None
        if job is None:
            process = self.process
            if (
                process is not None
                and not isinstance(process, _SuspendedProcess)
                and not self.cleanup["complete"]
            ):
                result = None
                cleanup_error = None
                try:
                    result = process.finish()
                    self._join_readers()
                except OSError as exc:
                    cleanup_error = exc
                    result = getattr(exc, "cleanup_result", None) or getattr(
                        process, "cleanup_result", None
                    )
                finally:
                    process.close()
                if result is not None and "cpu_time_ns" in result:
                    cpu = {key: result[key] for key in ("cpu_time_ns", "cpu_scope")}
                    self.resources = {"status": "collected", **cpu}
                    if self.measure_resources:
                        self.session_resources = cpu
                complete = cleanup_error is None and not (result or {}).get(
                    "timeout", False
                )
                self.cleanup = {
                    "complete": complete,
                    "containment": "posix_session",
                    "forced": bool(
                        (result or {}).get("forced", cleanup_error is not None)
                    ),
                    "root_reaped": (
                        True
                        if cleanup_error is None
                        else (result or {}).get("returncode") is not None
                    ),
                    "readers_joined": len(self.readers),
                    **(
                        {"detached_scope": result["detached_scope"]}
                        if result and "detached_scope" in result
                        else {}
                    ),
                    **(
                        {"remaining_pids": result["remaining_pids"]}
                        if result and result.get("remaining_pids")
                        else {}
                    ),
                    **(
                        {
                            "error": {
                                "type": type(cleanup_error).__name__,
                                "message": str(cleanup_error),
                            }
                        }
                        if cleanup_error is not None
                        else {}
                    ),
                }
                if cleanup_error is not None:
                    raise cleanup_error
            return
        try:
            forced = bool(job.active())
            if forced:
                job.terminate()
            # If assignment failed, the suspended root is not in the job.
            elif not self._assigned and isinstance(self.process, _SuspendedProcess):
                self.process.kill()
                forced = True
            job.wait(10)
            if self.process is not None:
                self.process.wait(timeout=10)
            self._join_readers()
            if self._assigned:
                self._collect_job_resources(job)
        finally:
            try:
                job.close()
            finally:
                if self.process is not None:
                    self.process.close()
        self.cleanup = {
            "complete": True,
            "containment": "windows_job",
            "forced": forced,
            "root_reaped": self.process is not None,
            "readers_joined": len(self.readers),
        }

    def _collect_job_resources(self, job):
        # The job retains lifetime counters after its last process exits.
        try:
            counters = job.resources()
        except OSError as exc:
            self.resources = {
                "status": "error",
                "error": {"type": type(exc).__name__, "message": str(exc)},
            }
            if self.measure_resources:
                self.session_resources = self.resources
        else:
            self.resources = {"status": "collected", **counters}
            if self.measure_resources:
                cpu_ticks = counters["user_cpu_100ns"] + counters["kernel_cpu_100ns"]
                self.session_resources = {
                    "cpu_scope": "contained_tree",
                    "cpu_time_ns": cpu_ticks * 100,
                    "peak_job_commit_bytes": counters["peak_job_memory_bytes"],
                    "total_processes": counters["total_processes"],
                }

    def _join_readers(self):
        deadline = time.monotonic() + 10
        for reader in self.readers:
            reader.join(max(0, deadline - time.monotonic()))
            if reader.is_alive():
                raise TimeoutError(f"Benchmark reader did not exit: {reader.name}")
        if self.reader_errors:
            raise OSError("; ".join(self.reader_errors))

    def __exit__(self, *_):
        self.close()
