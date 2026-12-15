# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Owned native-injection targets with explicit import/start/exit handshakes."""

import _thread
import contextlib
import importlib.machinery
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]


def _wait(predicate, process=None, timeout=20):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert process is None or process.poll() is None, (
            "target exited before readiness"
        )
        assert time.monotonic() < deadline, "native injection handshake timed out"
        time.sleep(0.01)


def _read_ready(path, process):
    deadline = time.monotonic() + 20
    while True:
        try:
            return json.loads(path.read_text())
        except (FileNotFoundError, PermissionError) as error:
            if process.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError(f"Cannot read target readiness: {path}") from error
        time.sleep(0.01)


def _run_target(state, directory):
    sys.path.insert(0, str(ROOT / "src"))

    def ready():
        temporary = directory / "ready.tmp"
        threading = sys.modules.get("threading")
        temporary.write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "debugpy": getattr(sys.modules.get("debugpy"), "__file__", None),
                    "main_thread": _thread.get_ident(),
                    "threading_loaded": threading is not None,
                    "gil_enabled": getattr(sys, "_is_gil_enabled", lambda: True)(),
                    "main_thread_instance": (
                        id(threading.main_thread()) if threading is not None else None
                    ),
                }
            )
        )
        temporary.replace(directory / "ready")

    class Loader:
        def __init__(self, loader):
            self.loader = loader

        def create_module(self, spec):
            return self.loader.create_module(spec)

        def exec_module(self, module):
            assert module.__spec__._initializing
            ready()
            _wait(lambda: (directory / "started").exists())
            self.loader.exec_module(module)

    class Finder:
        def find_spec(self, fullname, path, target=None):
            if fullname == state:
                spec = importlib.machinery.PathFinder.find_spec(fullname, path)
                assert spec is not None
                spec.loader = Loader(spec.loader)
                return spec
            return None

    if state not in ("unloaded", "loaded", "no_threading"):
        sys.meta_path.insert(0, Finder())
    if state not in ("unloaded", "no_threading"):
        import debugpy
        from debugpy.common import log

        assert callable(debugpy.connect) and callable(log.info)
    if state == "no_threading":
        assert "threading" not in sys.modules, "target preloaded threading"
    if state in ("unloaded", "loaded", "no_threading"):
        ready()

    _wait(lambda: (directory / "exit").exists(), timeout=30)
    debugpy = sys.modules.get("debugpy")
    threading = sys.modules.get("threading")
    print(
        json.dumps(
            {
                "debugpy": getattr(debugpy, "__file__", None),
                "version": sys.version,
                "platform": sys.platform,
                "gil_enabled": getattr(sys, "_is_gil_enabled", lambda: True)(),
                "main_thread_ident": (
                    threading.main_thread().ident if threading is not None else None
                ),
                "main_thread_native_id": (
                    threading.main_thread().native_id if threading is not None else None
                ),
                "current_is_main": (
                    threading.current_thread() is threading.main_thread()
                    if threading is not None
                    else None
                ),
                "main_thread_alive": (
                    threading.main_thread().is_alive()
                    if threading is not None
                    else None
                ),
                "main_thread_instance": (
                    id(threading.main_thread()) if threading is not None else None
                ),
            }
        ),
        flush=True,
    )


@contextlib.contextmanager
def target(state):
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory(prefix="debugpy-import-attach-") as directory:
        directory = Path(directory)
        process = subprocess.Popen(
            [
                sys._base_executable,
                "-I",
                "-B",
                "-u",
                "-Xfrozen_modules=off",
                str(Path(__file__).resolve()),
                state,
                str(directory),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        child = SimpleNamespace(process=process, directory=directory)
        try:
            child.identity = _read_ready(directory / "ready", process)
            yield child
        finally:
            (directory / "started").touch()
            (directory / "exit").touch()
            try:
                child.stdout, child.stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                child.stdout, child.stderr = process.communicate(timeout=5)
                raise AssertionError(
                    f"Target did not exit after its handshake: {child.stderr}"
                )


def validate(states=("debugpy", "debugpy.common.log")):
    from debugpy.server.injection import windows

    for state in states:
        with target(state) as child:
            started = str(child.directory / "started")
            completed = child.directory / "completed"
            payload = (
                "from pathlib import Path; "
                f"Path({started!r}).touch(); "
                "import debugpy; from debugpy.common import log; import _thread; "
                "log.info('import-race validation'); "
                "assert callable(debugpy.connect); "
                f"Path({str(completed)!r}).write_text(str(_thread.get_ident()))"
            )
            pid = child.identity["pid"]
            assert windows.inject_windows(pid, payload) == pid
            finished = completed.exists()
            worker = int(completed.read_text()) if finished else None

        assert finished, child.stderr
        assert worker != child.identity["main_thread"]
        assert child.process.returncode == 0, child.stderr
        assert not child.stderr, child.stderr
        observed = json.loads(child.stdout)
        assert (
            Path(observed["debugpy"]).resolve()
            == (ROOT / "src" / "debugpy" / "__init__.py").resolve()
        )
        assert observed["platform"] == "win32"


def validate_main_thread(state="no_threading"):
    import debugpy
    from debugpy.server import attach_to_pid

    with target(state) as child:
        assert child.identity["threading_loaded"] is (state == "loaded")
        assert bool(child.identity["debugpy"]) is (state == "loaded")
        expected_debugpy = (
            child.identity["debugpy"] if state == "loaded" else debugpy.__file__
        )
        attachment = attach_to_pid.Attachment(
            child.identity["pid"],
            mode="listen",
            address=("127.0.0.1", 0),
            wait_for_client=False,
            log_to=None,
            adapter_access_token=None,
        )
        try:
            # This fixture specifically exercises the native bootstrap, even on
            # interpreters that also implement remote execution.
            if attachment.attempt.backend == "remote_exec":
                assert attachment.attempt.select_native(
                    attachment.attempt.decision, "Native main-thread regression fixture"
                )
            attachment.run()
        finally:
            attachment.close()

    assert child.process.returncode == 0, child.stderr
    assert not child.stderr, child.stderr
    observed = json.loads(child.stdout)
    assert observed["main_thread_ident"] == child.identity["main_thread"]
    assert observed["main_thread_native_id"] == child.identity["main_thread"]
    assert observed["current_is_main"] is True
    assert observed["main_thread_alive"] is True
    assert observed["gil_enabled"] == child.identity["gil_enabled"]
    if state == "loaded":
        assert (
            observed["main_thread_instance"] == child.identity["main_thread_instance"]
        )
    assert Path(observed["debugpy"]).resolve() == Path(expected_debugpy).resolve(), (
        observed
    )


def _run_shutdown_target(after_check):
    assert "threading" not in sys.modules
    sys.path.insert(0, str(ROOT / "src" / "debugpy" / "server"))
    import attach_pid_injected

    prepare = getattr(attach_pid_injected, "_prepare_threading", None)
    assert prepare is not None, "PID bootstrap has no main-thread preparation"
    ready = _thread.allocate_lock()
    ready.acquire()
    release = _thread.allocate_lock()
    release.acquire()
    completed = _thread.allocate_lock()
    completed.acquire()

    def pause_worker(frame, event, unused):
        if (
            event == "line"
            and frame.f_code is prepare.__code__
            and "threading" in frame.f_locals
            and (not after_check or "main" in frame.f_locals)
        ):
            sys.settrace(None)
            ready.release()
            assert release.acquire(timeout=6), "shutdown did not release the worker"
            return None
        return pause_worker

    def worker():
        result = None
        try:
            sys.settrace(pause_worker)
            prepare()
        except RuntimeError as error:
            result = {"error": str(error)}
        else:
            result = {"error": None}
        finally:
            sys.settrace(None)
            if result is not None:
                print(json.dumps(result), flush=True)
            completed.release()

    _thread.start_new_thread(worker, ())
    assert ready.acquire(timeout=5), "worker did not reach the registration transition"
    import threading

    def wait_for_worker():
        assert completed.acquire(timeout=6), "registration worker did not finish"

    def release_during_shutdown():
        deadline = time.monotonic() + 5
        while not threading._SHUTTING_DOWN:
            if time.monotonic() >= deadline:
                raise AssertionError("main did not reach natural shutdown")
            time.sleep(0.005)
        release.release()

    threading._register_atexit(wait_for_worker)
    _thread.start_new_thread(release_during_shutdown, ())


def validate_shutdown_during_registration(after_check):
    import subprocess

    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("DEBUGPY_") and name not in ("PYTHONPATH", "PYTHONHOME")
    }
    process = subprocess.Popen(
        [
            sys._base_executable,
            "-I",
            "-B",
            "-u",
            str(Path(__file__).resolve()),
            "shutdown",
            str(int(after_check)),
        ],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        process.terminate()
        stdout, stderr = process.communicate(timeout=5)
        raise AssertionError(
            f"Natural shutdown hung during registration: {stdout}\n{stderr}"
        )
    assert process.returncode == 0, stderr
    assert not stderr, stderr
    observed = json.loads(stdout)
    if after_check:
        assert observed["error"] is None, observed
    else:
        assert "shutting down" in observed["error"], observed


if __name__ == "__main__":
    if sys.argv[1] == "shutdown":
        _run_shutdown_target(bool(int(sys.argv[2])))
    else:
        _run_target(sys.argv[1], Path(sys.argv[2]))
