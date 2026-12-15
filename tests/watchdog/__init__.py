# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""A watchdog process for debuggee processes spawned by tests.

The IPC worker acknowledges commands over stdio. A separate guardian owns orphan
cleanup through a durable registration ledger, even if a timeout kills the worker.
"""

__all__ = ["start", "register_spawn", "unregister_spawn"]

import atexit
from dataclasses import dataclass
import json
import os
import psutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Optional

from debugpy.common import log, messaging
from tests.watchdog import worker

WATCHDOG_TIMEOUT = 3


_name = f"watchdog-{os.getpid()}"
_stream = None
_process = None
_guardian = None
_worker_log_filename = None
_invoke_lock = threading.Lock()
_state_lock = threading.Lock()
_registry_lock = threading.Lock()
_registry = {}
_registry_filename = None
_failure = None
_failure_reported = False
_failure_filename = None
_stopped = False
_log_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "_logs", "watchdog")


@dataclass(frozen=True)
class Failure:
    command: str
    args: tuple
    problem: str
    test: str
    worker_pid: Optional[int]
    elapsed: float
    worker_log_filename: Optional[str]
    diagnostic_filename: Optional[str]
    operation: str = ""

    def __str__(self):
        return (
            f"{_name}.{self.command}{self.args!r} {self.problem} "
            f"after {self.elapsed:.3f}s.\n"
            f"Test: {self.test}\n"
            f"Worker PID: {self.worker_pid}\n"
            f"Worker log: {self.worker_log_filename}\n"
            f"Diagnostics: {self.diagnostic_filename}"
            + (f"\n{self.operation}" if self.operation else "")
        )


class WatchdogError(RuntimeError):
    def __init__(self, failure):
        self.failure = failure
        super().__init__(str(failure))


class _WatchdogStream(messaging.JsonIOStream):
    def _log_message(self, direction, data, logger=log.info):
        # Parent logging locks and sinks are not evidence of worker liveness.
        # The worker has its own protocol log. Preserve error/raise behavior.
        if logger is not log.info:
            return super()._log_message(direction, data, logger=logger)


class _Operation:
    def __init__(self, exchange):
        self._exchange = exchange
        self._condition = threading.Condition()
        self.started = time.monotonic()
        self.phases = [("thread_start", 0.0)]
        self.initiating_thread = self._thread_info()
        self.io_thread = "<not started>"
        self.state = "pending"
        self.result = None
        self.error = None

    @staticmethod
    def _thread_info():
        thread = threading.current_thread()
        return f"{thread.name!r} (ident={thread.ident}, native_id={thread.native_id})"

    def phase(self, name):
        with self._condition:
            if self.state == "pending":
                self.phases.append((name, time.monotonic() - self.started))

    def describe(self):
        # Snapshot before retirement can unblock an outstanding read. Do not log
        # or walk other threads here: neither belongs in the liveness deadline.
        with self._condition:
            phases = ", ".join(
                f"{name}={elapsed:.3f}s" for name, elapsed in self.phases
            )
            return (
                f"Operation phases: {phases}\n"
                f"Initiating thread: {self.initiating_thread}\n"
                f"I/O thread: {self.io_thread}"
            )

    def run(self):
        with self._condition:
            self.io_thread = self._thread_info()
        self.phase("running")
        try:
            result = self._exchange(self.phase)
        except BaseException as exc:
            result, error = None, exc
        else:
            error = None

        with self._condition:
            if self.state == "pending":
                self.result, self.error = result, error
                self.state = "completed" if error is None else "failed"
                self.phases.append((self.state, time.monotonic() - self.started))
                self._condition.notify_all()

    def wait(self, timeout):
        with self._condition:
            if not self._condition.wait_for(
                lambda: self.state != "pending", timeout=timeout
            ):
                self.state = "timed_out"
                self.phases.append(("timed_out", time.monotonic() - self.started))
            return self.state


def configure(log_dir):
    global _log_dir
    _log_dir = os.path.join(os.path.abspath(log_dir), "watchdog")


def get_failure():
    with _state_lock:
        return _failure


def _check_available():
    failure = get_failure()
    if failure is not None:
        raise WatchdogError(failure)
    if _stopped:
        raise RuntimeError(f"{_name} has been stopped")
    if _guardian is not None and _guardian.poll() is not None:
        failure = _latch_failure(
            "guardian",
            (),
            f"exited with code {_guardian.returncode}",
            _guardian,
            time.monotonic(),
            os.path.join(
                os.path.dirname(_registry_filename),
                "tests.watchdog.guardian.log",
            ),
        )
        with _registry_lock:
            registrations = tuple(_registry.values())
        _report_failure(failure, worker.cleanup_processes(registrations))
        raise WatchdogError(failure)


def _latch_failure(
    command,
    args,
    problem,
    process,
    started,
    worker_log_filename,
    test=None,
    operation=None,
):
    global _failure
    with _state_lock:
        if _failure is None:
            _failure = Failure(
                command,
                tuple(args),
                problem,
                test
                if test is not None
                else os.environ.get("PYTEST_CURRENT_TEST", "<outside a test>"),
                process.pid if process is not None else None,
                time.monotonic() - started,
                worker_log_filename,
                _failure_filename,
                operation.describe() if operation is not None else "",
            )
        return _failure


def _report_failure(failure, errors):
    global _failure_reported
    with _state_lock:
        if _failure_reported:
            for error in errors:
                log.error("Additional watchdog cleanup error: {0}", error)
            return
        _failure_reported = True
    diagnostic = str(failure)
    if failure.worker_log_filename is not None:
        try:
            with open(
                failure.worker_log_filename, encoding="utf-8", errors="backslashreplace"
            ) as f:
                worker_log = f.read()
        except OSError as exc:
            diagnostic += f"\nCould not retrieve worker log: {exc}"
        else:
            diagnostic += f"\n\nWatchdog worker process log:\n\n{worker_log}"

    for error in errors:
        diagnostic += f"\n{error}"
    if failure.diagnostic_filename is not None:
        try:
            with open(failure.diagnostic_filename, "w", encoding="utf-8") as f:
                f.write(diagnostic)
        except OSError:
            log.swallow_exception("Could not persist watchdog failure:")
    log.error("{0}", diagnostic)


def _retire_worker(process, stream, thread):
    errors = []
    # Closing a pipe from another thread cannot interrupt Windows ReadFile().
    try:
        process.kill()
    except psutil.NoSuchProcess:
        pass
    except Exception as exc:
        return [f"Could not terminate watchdog worker: {exc!r}"]

    try:
        process.wait(timeout=WATCHDOG_TIMEOUT)
    except Exception as exc:
        errors.append(f"Could not reap watchdog worker: {exc!r}")

    if thread is not None and thread.ident is not None:
        thread.join(timeout=WATCHDOG_TIMEOUT)
    if thread is not None and thread.is_alive():
        errors.append("Watchdog I/O thread did not exit after worker termination.")
    else:
        try:
            stream.close()
        except Exception as exc:
            errors.append(f"Could not close watchdog stream: {exc!r}")
    return errors


def _run_operation(command, args, process, stream, exchange, worker_log_filename):
    test = os.environ.get("PYTEST_CURRENT_TEST", "<outside a test>")
    operation = _Operation(exchange)
    started = operation.started
    thread = threading.Thread(
        target=operation.run, name=f"{_name}.{command}", daemon=True
    )
    try:
        thread.start()
        state = operation.wait(WATCHDOG_TIMEOUT)
    except BaseException as exc:
        with operation._condition:
            operation.state = "failed"
        problem = f"failed: {exc!r}" if isinstance(exc, Exception) else "interrupted"
        failure = _latch_failure(
            command,
            args,
            problem,
            process,
            started,
            worker_log_filename,
            test,
            operation,
        )
        _report_failure(failure, _retire_worker(process, stream, thread))
        if isinstance(exc, Exception):
            raise WatchdogError(failure) from exc
        raise

    if state == "completed":
        thread.join()
        return operation.result

    problem = "timed out" if state == "timed_out" else f"failed: {operation.error!r}"
    failure = _latch_failure(
        command,
        args,
        problem,
        process,
        started,
        worker_log_filename,
        test,
        operation,
    )
    _report_failure(failure, _retire_worker(process, stream, thread))
    raise WatchdogError(failure) from operation.error


def _write_registry():
    records = [
        {"pid": proc.pid, "created": proc.create_time(), "name": name}
        for proc, name in _registry.values()
    ]
    temporary = _registry_filename + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(records, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, _registry_filename)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def start():
    with _invoke_lock:
        _check_available()
        if _stream is not None:
            return
        started = time.monotonic()
        try:
            _start_locked()
        except WatchdogError:
            raise
        except Exception as exc:
            failure = _latch_failure(
                "start",
                (),
                f"failed: {exc!r}",
                _process,
                started,
                _worker_log_filename,
            )
            errors = []
            if _process is not None:
                errors = _retire_worker(_process, _stream, None)
            _report_failure(failure, errors)
            raise WatchdogError(failure) from exc


def _start_locked():
    global _stream, _process, _guardian, _worker_log_filename
    global _registry_filename, _failure_filename

    os.makedirs(_log_dir, exist_ok=True)
    run_dir = tempfile.mkdtemp(prefix=f"{_name}-", dir=_log_dir)
    _registry_filename = os.path.join(run_dir, "registrations.json")
    _failure_filename = os.path.join(run_dir, "failure.log")
    _worker_log_filename = os.path.join(run_dir, "tests.watchdog.log")
    guardian_log_filename = os.path.join(run_dir, "tests.watchdog.guardian.log")
    with _registry_lock:
        _write_registry()

    env = dict(os.environ, DEBUGPY_LOG_DIR=run_dir)
    args = [
        sys.executable,
        worker.__file__,
        "--guardian",
        str(os.getpid()),
        str(psutil.Process().create_time()),
        _registry_filename,
        guardian_log_filename,
    ]
    _guardian = psutil.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, env=env, bufsize=0
    )
    guardian_stream = _WatchdogStream(
        _guardian.stdout, _guardian.stdout, f"{_name} guardian"
    )

    def ready(phase):
        phase("read")
        response = guardian_stream.read_json()
        phase("validate")
        assert response == ["guardian"], response

    _run_operation(
        "start_guardian",
        (),
        _guardian,
        guardian_stream,
        ready,
        guardian_log_filename,
    )
    guardian_stream.close()

    args = [sys.executable, worker.__file__, str(os.getpid()), _worker_log_filename]
    log.info("Spawning {0} for tests-{1}: {2!r}", _name, os.getpid(), args)
    _process = psutil.Popen(
        args,
        bufsize=0,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=env,
    )
    _stream = _WatchdogStream(_process.stdout, _process.stdin, _name)

    def welcome(phase):
        phase("read")
        response = _stream.read_json()
        phase("validate")
        assert (
            len(response) == 2
            and response[0] == "watchdog"
            and os.path.normcase(os.path.abspath(response[1]))
            == os.path.normcase(os.path.abspath(_worker_log_filename))
        ), response

    _run_operation("start", (), _process, _stream, welcome, _worker_log_filename)
    atexit.register(stop)


def _invoke(command, *args):
    with _invoke_lock:
        return _invoke_locked(command, *args)


def _invoke_locked(command, *args):
    _check_available()
    process, stream = _process, _stream

    def exchange(phase):
        phase("write")
        stream.write_json([command, *args])
        phase("read")
        response = stream.read_json()
        phase("validate")
        assert response == ["ok"], f"{_name} {response!r}"

    return _run_operation(
        command, args, process, stream, exchange, _worker_log_filename
    )


def stop():
    global _stopped
    with _invoke_lock:
        if _stream is None or _stopped or get_failure() is not None:
            return
        try:
            _invoke_locked("stop")
            _stream.close()
            _process.wait(timeout=WATCHDOG_TIMEOUT)
        except WatchdogError:
            raise
        except Exception as exc:
            failure = _latch_failure(
                "stop",
                (),
                f"failed: {exc!r}",
                _process,
                time.monotonic(),
                _worker_log_filename,
            )
            _report_failure(failure, _retire_worker(_process, _stream, None))
            raise WatchdogError(failure) from exc
        finally:
            _stopped = True


def _registry_failed(command, args, error, started):
    failure = _latch_failure(
        command,
        args,
        f"could not persist registrations: {error!r}",
        _process,
        started,
        _worker_log_filename,
    )
    # A registration that could not reach the ledger still needs an owner.
    errors = worker.cleanup_processes(tuple(_registry.values()))
    _report_failure(failure, errors)
    raise WatchdogError(failure) from error


def register_spawn(pid, name):
    if _registry_filename is None:
        start()
    started = time.monotonic()
    try:
        process = psutil.Process(pid)
        process.create_time()
    except psutil.NoSuchProcess:
        _check_available()
        log.info("{0} exited before watchdog registration.", name)
        return
    with _registry_lock:
        _registry[pid] = worker.ProcessInfo(process, name)
        try:
            _write_registry()
        except OSError as exc:
            _registry_failed("register_spawn", (pid, name), exc, started)
    _invoke("register_spawn", pid, name)


def unregister_spawn(pid, name):
    started = time.monotonic()
    with _registry_lock:
        registration = _registry.get(pid)
    _invoke("unregister_spawn", pid, name)
    with _registry_lock:
        if registration is not None and _registry.get(pid) is registration:
            del _registry[pid]
            try:
                _write_registry()
            except OSError as exc:
                _registry_failed("unregister_spawn", (pid, name), exc, started)
