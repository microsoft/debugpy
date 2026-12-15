# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from contextlib import contextmanager
import io
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from xml.etree import ElementTree

import psutil
import pytest

from debugpy.common import log, messaging
from tests import watchdog


def wait(event):
    assert event.wait(10), "Watchdog regression synchronization timed out"


def packet(value):
    body = json.dumps(value).encode("utf-8")
    return b"Content-Length: %d\r\n\r\n%s" % (len(body), body)


class Process:
    pid = 12345

    def __init__(self, kill=lambda: None):
        self.on_kill = kill
        self.kills = 0

    def kill(self):
        self.kills += 1
        self.on_kill()

    def wait(self, timeout):
        return -1


@pytest.fixture
def watchdog_state(monkeypatch, tmp_path):
    @contextmanager
    def isolate(data=packet(["ok"]) * 2, process=None):
        threads = []
        stream = watchdog._WatchdogStream(
            io.BytesIO(data), io.BytesIO(), "watchdog test"
        )
        close = stream.close

        def thread(*args, **kwargs):
            result = threading.Thread(*args, **kwargs)
            threads.append(result)
            return result

        with monkeypatch.context() as patch:
            for name, value in {
                "_stream": stream,
                "_process": process or Process(),
                "_guardian": None,
                "_worker_log_filename": None,
                "_invoke_lock": threading.Lock(),
                "_state_lock": threading.Lock(),
                "_registry_lock": threading.Lock(),
                "_registry": {},
                "_registry_filename": str(tmp_path / "registrations.json"),
                "_failure": None,
                "_failure_reported": False,
                "_failure_filename": str(tmp_path / "failure.log"),
                "_stopped": False,
                "threading": SimpleNamespace(
                    Thread=thread,
                    Condition=threading.Condition,
                    current_thread=threading.current_thread,
                ),
            }.items():
                patch.setattr(watchdog, name, value)
            watchdog._write_registry()
            try:
                yield SimpleNamespace(
                    patch=patch,
                    stream=stream,
                    process=watchdog._process,
                    registry=tmp_path / "registrations.json",
                    diagnostic=tmp_path / "failure.log",
                )
            finally:
                for thread in threads:
                    thread.join(timeout=10)
                    assert not thread.is_alive()
                close()

    return isolate


def test_completed_commands_cannot_be_retired_by_an_expired_deadline(watchdog_state):
    with watchdog_state() as state:
        original_wait = watchdog._Operation.wait

        def expired_wait(operation, timeout):
            with operation._condition:
                assert operation._condition.wait_for(
                    lambda: operation.state != "pending", timeout=10
                )
            return original_wait(operation, 0)

        state.patch.setattr(watchdog._Operation, "wait", expired_wait)
        watchdog._invoke("register_spawn", 42, "child")
        watchdog._invoke("unregister_spawn", 42, "child")

        assert state.process.kills == 0
        assert not state.stream._closed
        assert watchdog.get_failure() is None


@pytest.mark.parametrize("operation", ["write", "read", "start_guardian", "start"])
@pytest.mark.parametrize("logging_enabled", [True, False], ids=["logging", "control"])
def test_parent_logging_cannot_timeout_responsive_worker(
    tmp_path, operation, logging_enabled
):
    startup = operation in ("start_guardian", "start")
    response = {
        "write": 'direction == "<--" and data[0] == "register_spawn"',
        "read": 'direction == "-->" and data == ["ok"]',
        "start_guardian": 'direction == "-->" and data == ["guardian"]',
        "start": 'direction == "-->" and data[0] == "watchdog"',
    }[operation]
    result, _ = run_pytest(
        tmp_path,
        f"""
import subprocess, sys, threading
from debugpy.common import log
from tests import watchdog

def test_registration():
    sink = log.to_file({str(tmp_path / "parent.log")!r})
    levels = {("info", "warning", "error") if logging_enabled else ("warning", "error")!r}
    log.stderr.levels = sink.levels = levels
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    arrived, held, release = (threading.Event() for _ in range(3))
    original_message = watchdog._WatchdogStream._log_message
    original_failure = watchdog._latch_failure
    original_operation = watchdog._run_operation

    def message(self, direction, data, logger=log.info):
        if {response}:
            arrived.set()
            assert held.wait(10)
        return original_message(self, direction, data, logger=logger)

    def run_operation(*args, **kwargs):
        result = original_operation(*args, **kwargs)
        if {startup!r} and args[0] == {operation!r}:
            release.set()
        return result

    def failure(*args, **kwargs):
        result = original_failure(*args, **kwargs)
        release.set()
        return result

    def contend():
        assert arrived.wait(10)
        with log._lock:
            held.set()
            assert release.wait(10)

    watchdog._WatchdogStream._log_message = message
    watchdog._latch_failure = failure
    watchdog._run_operation = run_operation
    holder = threading.Thread(target=contend, daemon=True)
    holder.start()
    try:
        watchdog.start()
        if not {startup!r}:
            watchdog.register_spawn(child.pid, "logging-contention-child")
        assert held.is_set()
        assert release.is_set() == {startup!r}
        assert watchdog.get_failure() is None
        assert watchdog._process.poll() is None
    finally:
        release.set()
        holder.join(timeout=10)
        watchdog._WatchdogStream._log_message = original_message
        watchdog._latch_failure = original_failure
        watchdog._run_operation = original_operation
        child.terminate()
        child.wait(timeout=10)
        watchdog.stop()
        sink.close()
    assert not holder.is_alive()
""",
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_watchdog_stream_preserves_serialization_and_write_errors(watchdog_state):
    with watchdog_state() as state:
        with pytest.raises(TypeError):
            state.stream.write_json(object(), encoder=json.JSONEncoder())

        def broken_write(data):
            raise OSError("broken watchdog pipe")

        state.patch.setattr(state.stream._writer, "write", broken_write)
        with pytest.raises(messaging.JsonIOError, match="broken watchdog pipe"):
            state.stream.write_json(["stop"])


@pytest.mark.parametrize("pause", ["diagnostic", "kill"])
def test_timeout_wins_even_when_a_valid_response_arrives(watchdog_state, pause):
    timeout_entered = threading.Event()
    release_timeout = threading.Event()
    release_response = threading.Event()
    response_read = threading.Event()

    def pause_timeout():
        timeout_entered.set()
        wait(release_timeout)

    process = Process(pause_timeout if pause == "kill" else lambda: None)
    with watchdog_state(process=process) as state:
        original_wait = watchdog._Operation.wait
        state.patch.setattr(
            watchdog._Operation,
            "wait",
            lambda operation, timeout: original_wait(operation, 0),
        )
        state.patch.setenv("PYTEST_CURRENT_TEST", "initiating-test (call)")
        read_json = state.stream.read_json

        def response():
            wait(release_response)
            value = read_json()
            response_read.set()
            return value

        state.patch.setattr(state.stream, "read_json", response)
        if pause == "diagnostic":
            latch = watchdog._latch_failure

            def latch_and_pause(*args):
                failure = latch(*args)
                pause_timeout()
                return failure

            state.patch.setattr(watchdog, "_latch_failure", latch_and_pause)

        with ThreadPoolExecutor(max_workers=1) as executor:
            invocation = executor.submit(
                watchdog._invoke, "register_spawn", 42, "child"
            )
            try:
                wait(timeout_entered)
                release_response.set()
                wait(response_read)
            finally:
                release_response.set()
                release_timeout.set()
            with pytest.raises(watchdog.WatchdogError, match="timed out") as error:
                invocation.result(timeout=10)

        assert error.value.failure.command == "register_spawn"
        assert error.value.failure.args == (42, "child")
        assert error.value.failure.test == "initiating-test (call)"
        assert state.process.kills == 1
        assert state.stream._closed
        assert "initiating-test" in state.diagnostic.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "data",
    [b"", packet(["error", "original worker error"])],
    ids=["eof", "worker-error"],
)
def test_failure_is_latched_instead_of_reusing_the_stream(watchdog_state, data):
    with watchdog_state(data) as state:
        state.patch.setattr(
            watchdog, "_worker_log_filename", str(state.registry.parent / "missing.log")
        )
        with pytest.raises(watchdog.WatchdogError) as first:
            watchdog._invoke("register_spawn", 42, "first child")
        diagnostic = state.diagnostic.read_text(encoding="utf-8")

        for invoke in (
            watchdog.start,
            lambda: watchdog._invoke("unregister_spawn", 99, "later child"),
        ):
            with pytest.raises(watchdog.WatchdogError) as later:
                invoke()
            assert later.value.failure is first.value.failure
        watchdog.stop()
        watchdog.stop()

        assert state.process.kills == 1
        assert state.diagnostic.read_text(encoding="utf-8") == diagnostic
        assert "first child" in diagnostic
        assert "later child" not in diagnostic
        assert "Could not retrieve worker log" in diagnostic
        if data:
            assert "original worker error" in diagnostic
        else:
            assert isinstance(first.value.__cause__, messaging.NoMoreMessages)


def test_real_pipe_timeout_terminates_the_peer_to_unblock_read(watchdog_state):
    process = psutil.Popen(
        [
            sys.executable,
            "-u",
            "-c",
            "import sys, threading; "
            "sys.stderr.write('ready\\n'); sys.stderr.flush(); "
            "threading.Event().wait()",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    )
    try:
        assert process.stderr.readline().rstrip(b"\r\n") == b"ready"
        with watchdog_state(process=process) as state:
            stream = watchdog._WatchdogStream.from_process(process, "blocking pipe")
            state.patch.setattr(watchdog, "_stream", stream)
            reading = threading.Event()
            read = stream.read_json
            original_wait = watchdog._Operation.wait

            def read_json():
                reading.set()
                return read()

            def expire(operation, timeout):
                wait(reading)
                return original_wait(operation, 0)

            state.patch.setattr(stream, "read_json", read_json)
            state.patch.setattr(watchdog._Operation, "wait", expire)
            with pytest.raises(watchdog.WatchdogError, match="timed out") as error:
                watchdog._invoke("register_spawn", 42, "pipe child")

            assert error.value.failure.args == (42, "pipe child")
            diagnostic = state.diagnostic.read_text(encoding="utf-8")
            assert "write=" in diagnostic
            assert "read=" in diagnostic
            assert "validate=" not in diagnostic
            assert "timed_out=" in diagnostic
            assert "Initiating thread: 'MainThread' (ident=" in diagnostic
            assert (
                f"I/O thread: '{watchdog._name}.register_spawn' (ident=" in diagnostic
            )
            assert "native_id=" in diagnostic
            assert process.wait(timeout=10) is not None
            assert stream._closed
    finally:
        if process.is_running():
            process.kill()
        process.wait(timeout=10)
        process.stdin.close()
        process.stdout.close()
        process.stderr.close()


@pytest.mark.parametrize("stage", ["kill", "close"])
def test_shutdown_errors_do_not_replace_the_original_failure(watchdog_state, stage):
    with watchdog_state(b"") as state:

        def broken():
            raise OSError("shutdown failure")

        state.patch.setattr(
            state.process if stage == "kill" else state.stream, stage, broken
        )
        with pytest.raises(watchdog.WatchdogError) as error:
            watchdog._invoke("register_spawn", 42, "original child")

        assert isinstance(error.value.__cause__, messaging.NoMoreMessages)
        diagnostic = state.diagnostic.read_text(encoding="utf-8")
        assert "original child" in diagnostic
        assert "shutdown failure" in diagnostic


class TrackedProcess:
    def __init__(self, pid):
        self.pid = pid

    def create_time(self):
        return 123.5


def fake_processes(state):
    state.patch.setattr(
        watchdog,
        "psutil",
        SimpleNamespace(Process=TrackedProcess, NoSuchProcess=psutil.NoSuchProcess),
    )


def test_ledger_precedes_registration_and_follows_unregistration_ack(watchdog_state):
    with watchdog_state() as state:
        fake_processes(state)
        write = state.stream.write_json
        expected = [{"pid": 42, "created": 123.5, "name": "child"}]

        def write_json(value):
            assert json.loads(state.registry.read_text(encoding="utf-8")) == expected
            write(value)

        state.patch.setattr(state.stream, "write_json", write_json)
        watchdog.register_spawn(42, "child")
        assert json.loads(state.registry.read_text(encoding="utf-8")) == expected
        watchdog.unregister_spawn(42, "child")
        assert json.loads(state.registry.read_text(encoding="utf-8")) == []


def test_failed_unregistration_retains_cleanup_ownership(watchdog_state):
    with watchdog_state(packet(["ok"])) as state:
        fake_processes(state)
        watchdog.register_spawn(42, "child")
        with pytest.raises(watchdog.WatchdogError):
            watchdog.unregister_spawn(42, "child")
        assert json.loads(state.registry.read_text(encoding="utf-8")) == [
            {"pid": 42, "created": 123.5, "name": "child"}
        ]


def test_failed_ledger_publication_preserves_the_last_snapshot(watchdog_state):
    with watchdog_state() as state:
        watchdog._registry[42] = watchdog.worker.ProcessInfo(
            TrackedProcess(42), "child"
        )

        def fail_replace(*args):
            raise OSError("ledger publication failed")

        state.patch.setattr(watchdog.os, "replace", fail_replace)
        with pytest.raises(OSError, match="ledger publication failed"):
            watchdog._write_registry()
        assert json.loads(state.registry.read_text(encoding="utf-8")) == []
        assert not Path(str(state.registry) + ".tmp").exists()


def test_failed_registration_publication_cleans_up_the_unpersisted_process(
    watchdog_state,
):
    child = psutil.Popen(
        [sys.executable, "-c", "import threading; threading.Event().wait()"]
    )
    try:
        with watchdog_state() as state:

            def fail_replace(*args):
                raise OSError("ledger publication failed")

            state.patch.setattr(watchdog.os, "replace", fail_replace)
            with pytest.raises(
                watchdog.WatchdogError, match="could not persist registrations"
            ) as error:
                watchdog.register_spawn(child.pid, "unpersisted child")
            child.wait(timeout=10)
            assert not child.is_running()
            assert watchdog.get_failure() is error.value.failure
            assert "ledger publication failed" in state.diagnostic.read_text(
                encoding="utf-8"
            )
    finally:
        if child.is_running():
            child.kill()
        child.wait(timeout=10)


def test_guardian_failure_stops_commands_and_cleans_up_owned_processes(watchdog_state):
    with watchdog_state() as state:
        registration = watchdog.worker.ProcessInfo(TrackedProcess(42), "child")
        watchdog._registry[42] = registration
        state.patch.setattr(
            watchdog,
            "_guardian",
            SimpleNamespace(poll=lambda: 1, returncode=1, pid=54321),
        )
        cleaned = []
        state.patch.setattr(
            watchdog.worker,
            "cleanup_processes",
            lambda registrations: cleaned.extend(registrations) or [],
        )
        with pytest.raises(
            watchdog.WatchdogError, match="guardian.*exited with code 1"
        ):
            watchdog._invoke("register_spawn", 99, "later child")
        assert cleaned == [registration]
        assert "guardian" in state.diagnostic.read_text(encoding="utf-8")
        assert state.stream._writer.getvalue() == b""


_GUARDIAN_RUNNER = r"""
import json, os, pathlib, subprocess, sys, threading
sys.path.insert(0, sys.argv[1])
from tests import watchdog
from debugpy.common import log
log.stderr.levels = set()
watchdog.configure(sys.argv[2])
watchdog.start()
mode = sys.argv[3]
child_code = (
    "import subprocess, sys, threading; "
    "child = subprocess.Popen([sys.executable, '-c', "
    "'import threading; threading.Event().wait()']); "
    "print(child.pid, flush=True); threading.Event().wait()"
)
child = subprocess.Popen(
    [sys.executable, "-u", "-c", child_code],
    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
)
grandchild = int(child.stdout.readline())
if mode != "unacknowledged":
    watchdog.register_spawn(child.pid, "child")
if mode == "unregistered":
    watchdog.unregister_spawn(child.pid, "child")
elif mode == "failed":
    watchdog._process.kill()
    watchdog._process.wait()
    try:
        watchdog.unregister_spawn(child.pid, "child")
    except watchdog.WatchdogError:
        pass
    else:
        raise AssertionError("Dead IPC worker was accepted")
elif mode == "stopped":
    watchdog.stop()
    watchdog.stop()
print(json.dumps({
    "worker": watchdog._process.pid,
    "guardian": watchdog._guardian.pid,
    "child": child.pid,
    "grandchild": grandchild,
    "registry": watchdog._registry_filename,
    "failure": watchdog._failure_filename,
    "worker_log": watchdog._worker_log_filename,
}), flush=True)
sys.stdin.readline()
if mode == "unacknowledged":
    watchdog._stream.read_json = lambda: os._exit(0)
    watchdog.register_spawn(child.pid, "child")
os._exit(0)
"""


@pytest.mark.parametrize(
    "mode", ["registered", "unacknowledged", "failed", "stopped", "unregistered"]
)
def test_guardian_preserves_cleanup_across_worker_and_runner_death(tmp_path, mode):
    runner = psutil.Popen(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-c",
            _GUARDIAN_RUNNER,
            str(Path(__file__).resolve().parents[2]),
            str(tmp_path),
            mode,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    processes = []
    try:
        line = runner.stdout.readline()
        assert line, runner.stderr.read().decode("utf-8", errors="replace")
        metadata = json.loads(line)
        guardian = psutil.Process(metadata["guardian"])
        children = [psutil.Process(metadata[key]) for key in ("child", "grandchild")]
        processes = [guardian, *children]
        assert guardian.is_running()
        assert all(process.is_running() for process in children)
        assert Path(metadata["worker_log"]).is_file()
        if mode == "failed":
            diagnostic = Path(metadata["failure"]).read_text(encoding="utf-8")
            assert "unregister_spawn" in diagnostic
            assert str(metadata["child"]) in diagnostic

        _, stderr = runner.communicate(b"exit\n", timeout=30)
        assert runner.returncode == 0, stderr.decode("utf-8", errors="replace")
        guardian.wait(timeout=10)
        if mode == "unregistered":
            assert all(process.is_running() for process in children)
        else:
            _, alive = psutil.wait_procs(children, timeout=10)
            assert not alive, [process.pid for process in alive]
    finally:
        if runner.is_running():
            runner.kill()
        runner.wait(timeout=10)
        for process in processes:
            if process.is_running():
                process.kill()
        psutil.wait_procs(processes, timeout=10)
        runner.stdin.close()
        runner.stdout.close()
        runner.stderr.close()


def test_guardian_does_not_kill_a_reused_pid(tmp_path, monkeypatch):
    from tests.watchdog import worker

    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps([{"pid": 42, "created": 1.0, "name": "old child"}]),
        encoding="utf-8",
    )
    process = SimpleNamespace(create_time=lambda: 2.0)
    registrations = []
    stream = SimpleNamespace(write_json=lambda value: None, close=lambda: None)
    with monkeypatch.context() as patch:
        patch.setattr(worker.psutil, "Process", lambda pid: process)
        patch.setattr(messaging.JsonIOStream, "from_stdio", lambda name: stream)
        patch.setattr(log, "to_file", lambda **kwargs: None)
        patch.setattr(
            worker, "cleanup_processes", lambda records: registrations.extend(records)
        )
        worker.guard(123, 0.0, str(registry), str(tmp_path / "guardian.log"))
    assert registrations == []


def run_pytest(tmp_path, source, *plugins):
    test_file = tmp_path / "test_watchdog_child.py"
    test_file.write_text(source, encoding="utf-8")
    log_dir = tmp_path / "logs"
    args = [
        sys.executable,
        "-Xfrozen_modules=off",
        "-m",
        "pytest",
        "-p",
        "tests.pytest_hooks",
    ]
    for plugin in plugins:
        args.extend(["-p", plugin])
    args.extend(
        [
            "--confcutdir",
            str(tmp_path),
            "--debugpy-log-dir",
            str(log_dir),
            "--junitxml",
            str(tmp_path / "results.xml"),
            "-o",
            "addopts=",
            "-q",
            str(test_file),
        ]
    )
    return subprocess.run(args, capture_output=True, text=True, timeout=60), log_dir


@pytest.mark.parametrize("phase", ["setup", "call", "teardown"])
def test_pytest_stops_after_an_even_caught_watchdog_failure(tmp_path, phase):
    marker = tmp_path / "should-not-exist"
    result, log_dir = run_pytest(
        tmp_path,
        f"""
from pathlib import Path
import pytest
from tests import watchdog

def fail():
    watchdog.start()
    watchdog._process.kill()
    watchdog._process.wait()
    try:
        watchdog._invoke("register_spawn", 42, "original operation")
    except watchdog.WatchdogError:
        pass

@pytest.fixture(autouse=True)
def infrastructure():
    if {phase!r} == "setup":
        fail()
    yield
    if {phase!r} == "teardown":
        fail()

def test_initiating_failure():
    if {phase!r} == "call":
        fail()

def test_must_not_run():
    Path({str(marker)!r}).touch()
""",
    )
    assert result.returncode != 0
    assert not marker.exists()
    assert "Watchdog infrastructure failure" in result.stdout
    assert "original operation" in result.stdout
    cases = ElementTree.parse(tmp_path / "results.xml").findall(".//testcase")
    assert len(cases) == 1
    assert any(cases[0].find(tag) is not None for tag in ("failure", "error"))
    assert list(log_dir.rglob("failure.log"))


def test_watchdog_logs_survive_passing_test_log_deletion(tmp_path):
    marker = tmp_path / "test-log-dir"
    result, log_dir = run_pytest(
        tmp_path,
        f"""
from pathlib import Path
from debugpy.common import log
from tests import watchdog

def test_passes():
    watchdog.start()
    Path({str(marker)!r}).write_text(log.log_dir, encoding="utf-8")
""",
        "tests.pytest_fixtures",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not Path(marker.read_text(encoding="utf-8")).exists()
    assert list(log_dir.rglob("tests.watchdog.log"))
    assert list(log_dir.rglob("tests.watchdog.guardian.log"))
