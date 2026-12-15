# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

import contextlib
import mmap
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from tests.debug import attach_import
from tests.debug.attach_import import (
    target,
    validate,
    validate_main_thread,
    validate_shutdown_during_registration,
)

if sys.platform == "win32":
    from debugpy.server.injection import windows


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows DLL injection")


@pytest.mark.parametrize(
    "state", ["debugpy", "debugpy.common.log", "unloaded", "loaded"]
)
def test_native_bootstrap_during_import(state):
    validate((state,))


@pytest.mark.parametrize("state", ["no_threading", "loaded"])
def test_native_bootstrap_preserves_main_thread_registration(state):
    validate_main_thread(state)


@pytest.mark.parametrize("invalid", ["token", "identity"])
def test_denied_native_preamble_does_not_import_threading(tmp_path, invalid):
    from debugpy.common import pid_attach
    from debugpy.common.pid_attach_session import Attempt
    from debugpy.server import attach_to_pid

    with target("no_threading") as child:
        decision = pid_attach.resolve_pid_attach_action("1", True)
        attempt = Attempt(child.identity["pid"], decision, 15)
        script = tmp_path / "denied-native-bootstrap.py"
        observation = child.directory / "denied-state.json"
        try:
            descriptor = attempt.descriptor()
            if invalid == "token":
                descriptor["claim_token"] = "invalid"
            else:
                descriptor["candidate"] = dict(
                    descriptor["candidate"], identity=["win32", "different-instance"]
                )
            script.write_text(
                attach_to_pid._generate_attach_script(
                    {
                        "server_dir": str(Path(attach_to_pid.__file__).parent),
                        "adapter_access_token": None,
                    },
                    descriptor,
                    str(script),
                ),
                encoding="utf-8",
            )
            with pytest.raises(RuntimeError, match="coordination denied"):
                windows.inject_windows(
                    child.identity["pid"],
                    attach_to_pid._native_payload(str(script)),
                    expected_identity=attempt.target.identity,
                    deadline=attempt.deadline,
                )
            windows.inject_windows(
                child.identity["pid"],
                "import sys, json; "
                f"open({str(observation)!r}, 'w').write(json.dumps({{"
                "'threading': 'threading' in sys.modules, "
                "'debugpy': 'debugpy' in sys.modules, "
                "'attach_module': 'attach_pid_injected' in sys.modules"
                "}))",
            )
            import json

            assert json.loads(observation.read_text()) == {
                "threading": False,
                "debugpy": False,
                "attach_module": False,
            }
            assert attempt.snapshot()["admitted"] is None
        finally:
            attempt.close()
            script.unlink(missing_ok=True)


def test_native_bootstrap_registration_from_another_package(tmp_path):
    import debugpy

    package_root = tmp_path / "injector"
    shutil.copytree(
        Path(debugpy.__file__).parent,
        package_root / "debugpy",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    helper = Path(attach_import.__file__).resolve()
    script = """
import importlib.util
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
import debugpy
assert Path(debugpy.__file__).resolve() == (
    Path(sys.argv[1]) / "debugpy" / "__init__.py"
).resolve()
spec = importlib.util.spec_from_file_location("attach_import", sys.argv[2])
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
fixture.validate_main_thread("no_threading")
fixture.validate_main_thread("loaded")
"""
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("DEBUGPY_") and name not in ("PYTHONPATH", "PYTHONHOME")
    }
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-Xfrozen_modules=off",
            "-c",
            script,
            str(package_root),
            str(helper),
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not result.stdout, result.stdout
    assert not result.stderr, result.stderr


@pytest.mark.skipif(
    sys.version_info >= (3, 13), reason="Legacy main-thread sentinel shutdown"
)
@pytest.mark.parametrize("after_check", [False, True])
def test_main_thread_registration_during_shutdown(after_check):
    validate_shutdown_during_registration(after_check)


@pytest.mark.parametrize(
    "code, diagnostic",
    [
        (
            "raise RuntimeError('original bootstrap failure')",
            "original bootstrap failure",
        ),
        ("raise SystemExit(23)", "SystemExit"),
        ("if", "SyntaxError"),
    ],
)
def test_native_bootstrap_reports_failure(code, diagnostic):
    with target("loaded") as child:
        with pytest.raises(RuntimeError, match=diagnostic):
            windows.inject_windows(child.identity["pid"], code)
        assert child.process.poll() is None
    assert child.process.returncode == 0, child.stderr
    assert diagnostic in child.stderr


def test_native_bootstrap_can_retry_after_failure():
    with target("loaded") as child:
        pid = child.identity["pid"]
        with pytest.raises(RuntimeError, match="retry original"):
            windows.inject_windows(pid, "raise ValueError('retry original')")
        for number in range(3):
            marker = child.directory / f"retry-{number}"
            code = f"from pathlib import Path; Path({str(marker)!r}).touch()"
            assert windows.inject_windows(pid, code) == pid
            assert marker.exists()
    assert child.process.returncode == 0, child.stderr


@pytest.fixture
def mocked_injector(monkeypatch):
    monkeypatch.setattr(windows, "_has_python_dll", lambda pid: True)
    monkeypatch.setattr(windows, "_get_target_process_bits", lambda pid: 64)
    monkeypatch.setattr(windows, "_get_attach_dll", lambda is_64bit: "unused.dll")
    monkeypatch.setattr(windows, "_inject_dll", lambda pid, path: None)
    monkeypatch.setattr(windows, "_mutex", lambda pid: contextlib.nullcontext())


def test_completion_timeout_is_failure(monkeypatch, mocked_injector):
    monkeypatch.setattr(
        windows,
        "_shared_memory",
        lambda code, pid: contextlib.nullcontext(lambda: None),
    )
    monkeypatch.setattr(
        windows,
        "_completion_event",
        lambda pid: contextlib.nullcontext(SimpleNamespace(wait=lambda: False)),
    )
    with pytest.raises(TimeoutError, match="completion"):
        windows.inject_windows(1234, "pass")


def test_completion_without_execution_status_is_failure(monkeypatch, mocked_injector):
    monkeypatch.setattr(
        windows,
        "_completion_event",
        lambda pid: contextlib.nullcontext(SimpleNamespace(wait=lambda: True)),
    )
    with pytest.raises(RuntimeError, match="execution result"):
        windows.inject_windows(os.getpid(), "pass")


@pytest.mark.parametrize(
    "status, diagnostic",
    [
        (0, None),
        (-1, "original diagnostic \N{GREEK SMALL LETTER PI}"),
        (5, "Python is not initialized"),
    ],
    ids=["success", "python-error", "native-error"],
)
def test_shared_memory_execution_result(status, diagnostic):
    pid = os.getpid()
    with windows._shared_memory("pass", pid) as check_result:
        assert callable(check_result), "shared memory has no execution result reader"
        with mmap.mmap(
            -1, windows.BUFSIZE * 2, tagname=f"__debugpy_pid_code_to_run__{pid}"
        ) as mapping:
            assert mapping[:5] == b"pass\0"
            mapping[windows.BUFSIZE : windows.BUFSIZE + 4] = struct.pack("<i", status)
            if diagnostic is not None:
                encoded = diagnostic.encode("utf-8") + b"\0"
                start = windows.BUFSIZE + 4
                mapping[start : start + len(encoded)] = encoded
            if status == 0:
                check_result()
            else:
                with pytest.raises(RuntimeError, match=diagnostic):
                    check_result()


def test_shared_memory_collision_does_not_overwrite_payload():
    pid = os.getpid()
    with mmap.mmap(
        -1, windows.BUFSIZE * 2, tagname=f"__debugpy_pid_code_to_run__{pid}"
    ) as mapping:
        mapping[:8] = b"existing"
        with pytest.raises(RuntimeError, match="already exists"):
            with windows._shared_memory("do not disclose this payload", pid):
                pytest.fail("an existing mapping was accepted")
        assert mapping[:8] == b"existing"


def test_shared_memory_payload_limit_counts_utf8_bytes():
    with pytest.raises(ValueError, match="too large"):
        with windows._shared_memory(
            "\N{GREEK SMALL LETTER PI}" * windows.BUFSIZE, os.getpid()
        ):
            pytest.fail("oversized UTF-8 payload was accepted")


def test_shared_memory_waits_for_dll_worker_exit(monkeypatch):
    calls = []
    close_handle = windows.CloseHandle

    def close(handle):
        calls.append(("close", handle))
        if handle != 43:
            close_handle(handle)

    monkeypatch.setattr(windows, "OpenThread", lambda *args: 43, raising=False)
    monkeypatch.setattr(
        windows,
        "WaitForSingleObject",
        lambda handle, timeout: calls.append(("wait", handle)) or windows.WAIT_OBJECT_0,
    )
    monkeypatch.setattr(windows, "CloseHandle", close)
    with windows._shared_memory("pass", os.getpid()) as check_result:
        assert callable(check_result), "shared memory has no execution result reader"
        with mmap.mmap(
            -1, windows.BUFSIZE * 2, tagname=f"__debugpy_pid_code_to_run__{os.getpid()}"
        ) as mapping:
            mapping[windows.BUFSIZE : windows.BUFSIZE + 4] = struct.pack("<i", 0)
            mapping[-4:] = struct.pack("<I", 1234)
            check_result()
            assert calls[:2] == [("wait", 43), ("close", 43)]


def test_completion_event_closes_handle_after_wait_failure(monkeypatch):
    closed = []
    monkeypatch.setattr(windows, "CreateEventA", lambda *args: 42)
    monkeypatch.setattr(
        windows, "WaitForSingleObject", lambda *args: windows.WAIT_FAILED
    )
    monkeypatch.setattr(windows, "CloseHandle", closed.append)
    monkeypatch.setattr(windows, "GetLastError", lambda: 6)
    with pytest.raises(RuntimeError, match="WaitForSingleObject"):
        with windows._completion_event(1234) as event:
            event.wait()
    assert closed == [42]


def test_native_boundary_validates_the_actual_opened_handle_before_memory(monkeypatch):
    from debugpy.common import _pid_attach_gate as gate

    opened, closed = [], []
    monkeypatch.setattr(windows, "OpenProcess", lambda *args: opened.append(args) or 42)
    monkeypatch.setattr(windows, "CloseHandle", closed.append)
    inspected = []
    monkeypatch.setattr(
        gate,
        "windows_identity",
        lambda kernel, handle: inspected.append(handle) or ["win32", "new-process"],
    )
    monkeypatch.setattr(
        windows,
        "VirtualAllocEx",
        lambda *args: pytest.fail("native memory work preceded actual handle identity"),
    )
    with pytest.raises(ProcessLookupError, match="identity changed"):
        windows._inject_dll(
            1234,
            "unused.dll",
            expected_identity=["win32", "original-process"],
        )
    assert len(opened) == 1
    assert inspected == [42]
    assert closed == [42]


def test_retained_process_identity_detects_exit_without_reopening_pid():
    from debugpy.common import _pid_attach_gate as gate

    with target("loaded") as child:
        retained = gate.Target(child.identity["pid"])
        try:
            assert retained.alive()
            assert retained.identity == gate.process_identity(child.identity["pid"])
            (child.directory / "exit").touch()
            child.process.wait(timeout=10)
            assert not retained.alive()
        finally:
            retained.close()


def test_native_completion_cancellation_closes_the_owned_event(monkeypatch):
    cancelled = threading.Event()
    closed = []
    monkeypatch.setattr(windows, "CreateEventA", lambda *args: 42)
    monkeypatch.setattr(windows, "CloseHandle", closed.append)

    def wait(handle, timeout):
        assert handle == 42
        cancelled.set()
        return windows.WAIT_TIMEOUT

    monkeypatch.setattr(windows, "WaitForSingleObject", wait)
    with pytest.raises(TimeoutError, match="cancelled"):
        with windows._completion_event(1234, cancel_event=cancelled) as event:
            event.wait()
    assert closed == [42]
