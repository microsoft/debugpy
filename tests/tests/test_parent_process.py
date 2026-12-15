# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import json
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock, call
import venv

import pytest

import debugpy
from debugpy.common import log
from debugpy.server import parent_process, process_name
from debugpy.server.adapters import Adapter
from debugpy.server.adapters import _core as adapter_core


def _communicate(process):
    try:
        return process.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise


@pytest.fixture
def python_env():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(debugpy.__file__).parent.parent)
    env.pop("__PYVENV_LAUNCHER__", None)
    env.pop("DEBUGPY_SUBPROCESS_NOTIFY", None)
    env.pop("DEBUGPY_SUBPROCESS_TOKEN", None)
    return env


def test_subprocess_timeout_kills_and_drains():
    error = subprocess.TimeoutExpired("python", 30)
    process = Mock()
    process.communicate.side_effect = [error, ("", "")]

    with pytest.raises(subprocess.TimeoutExpired) as raised:
        _communicate(process)

    assert raised.value is error
    assert process.mock_calls == [
        call.communicate(timeout=30),
        call.kill(),
        call.communicate(),
    ]


@pytest.mark.parametrize("override", [0, 12345])
def test_server_info_preserves_parent_session_pid(monkeypatch, override):
    def unexpected_lookup():
        pytest.fail("An explicit parent_session_pid must bypass parent lookup")

    monkeypatch.setattr(parent_process, "get_parent_pid", unexpected_lookup)

    info = Adapter.debugpyServerInfo_request(
        SimpleNamespace(parent_session_pid=override, _subprocess_startup_done=None),
        None,
    )

    assert info["process"]["ppid"] == override


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_parent_pid_platform_policy(monkeypatch, platform):
    monkeypatch.setattr(parent_process, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(os, "getppid", lambda: 123)

    def windows_parent(ppid):
        assert platform == "win32"
        assert ppid == 123
        return 456

    monkeypatch.setattr(parent_process, "_get_windows_parent_pid", windows_parent)

    info = Adapter.debugpyServerInfo_request(
        SimpleNamespace(
            parent_session_pid=None,
            _windows_parent_pid=None,
            _subprocess_startup_done=None,
        ),
        None,
    )

    assert info["process"]["ppid"] == (456 if platform == "win32" else 123)


@pytest.mark.parametrize(
    ("platform", "override", "lookup_before_start", "expected_parent"),
    [
        ("win32", None, True, 456),
        ("win32", 0, False, 0),
        ("win32", 123, False, 123),
        ("linux", None, False, 456),
    ],
)
def test_process_info_preparation_precedes_message_handler(
    monkeypatch, platform, override, lookup_before_start, expected_parent
):
    lookup = Mock(return_value=456)
    prepare = Mock()
    monkeypatch.setattr(parent_process, "get_parent_pid", lookup)
    monkeypatch.setattr(process_name, "prepare", prepare, raising=False)
    monkeypatch.setattr(Adapter, "parent_session_pid", override)
    monkeypatch.setattr(adapter_core, "sys", SimpleNamespace(platform=platform))
    channel = Mock()

    def make_channel(*args):
        prepare.assert_called_once_with()
        return channel

    def start():
        assert lookup.call_count == int(lookup_before_start)

    channel.start.side_effect = start
    monkeypatch.setattr(adapter_core.messaging, "JsonMessageChannel", make_channel)
    adapter = Adapter(Mock())

    # Restore the real sys module for the rest of the server-info response.
    monkeypatch.setattr(adapter_core, "sys", sys)
    info = Adapter.debugpyServerInfo_request(adapter, None)

    assert info["process"]["ppid"] == expected_parent
    assert lookup.call_count == int(override is None)


def test_unavailable_windows_parent_retains_os_parent_and_logs(monkeypatch):
    monkeypatch.setattr(parent_process, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(os, "getppid", lambda: 123)

    def unavailable_parent(ppid):
        raise PermissionError("process inspection denied")

    monkeypatch.setattr(parent_process, "_get_windows_parent_pid", unavailable_parent)
    output = io.StringIO()
    with log.LogFile("parent-process", output, close_file=False):
        assert parent_process.get_parent_pid() == 123

    assert "using OS parent PID 123" in output.getvalue()
    assert "process inspection denied" in output.getvalue()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process images")
def test_windows_interpreter_image_is_not_a_launcher(monkeypatch):
    import _winapi

    executable = _winapi.GetModuleFileName(0)
    monkeypatch.setattr(parent_process, "sys", SimpleNamespace(executable=executable))

    def unexpected_open(*args):
        pytest.fail("An interpreter image must not be treated as a launcher")

    monkeypatch.setattr(_winapi, "OpenProcess", unexpected_open)

    assert parent_process._get_windows_parent_pid(123) == 123


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process inspection")
@pytest.mark.parametrize("launch_path", ["base", "venv"])
def test_windows_parent_lookup_does_not_import_on_daemon_thread(
    pyfile, python_env, launch_path
):
    @pyfile
    def child():
        import json
        import sys
        import threading

        from debugpy.server import parent_process

        class NoDaemonImports:
            def find_spec(self, fullname, path=None, target=None):
                if threading.current_thread().daemon:
                    raise AssertionError(f"Import on daemon thread: {fullname}")

        sys.meta_path.insert(0, NoDaemonImports())
        results, errors = [], []

        def lookup():
            try:
                results.append(parent_process.get_parent_pid())
            except BaseException as exc:
                errors.append(repr(exc))

        thread = threading.Thread(target=lookup, daemon=True)
        thread.start()
        thread.join(10)
        assert not thread.is_alive(), "Parent lookup did not finish"
        assert not errors, errors
        print(json.dumps(results))

    executable = sys._base_executable if launch_path == "base" else sys.executable
    with subprocess.Popen(
        [executable, "-Xfrozen_modules=off", str(child)],
        env=python_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as process:
        stdout, stderr = _communicate(process)
        assert process.returncode == 0, stderr

    assert json.loads(stdout) == [os.getpid()]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows module inspection")
@pytest.mark.parametrize("failure", ["snapshot", "first", "next"])
def test_windows_module_inspection_failure_is_conservative(monkeypatch, failure):
    import _winapi
    import ctypes

    from debugpy.server.injection.windows import _has_python_dll

    snapshot = ctypes.wintypes.HANDLE(-1).value if failure == "snapshot" else 123
    native = SimpleNamespace(
        CreateToolhelp32Snapshot=Mock(return_value=snapshot),
        Module32First=Mock(return_value=failure != "first"),
        Module32Next=Mock(return_value=False),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: native)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5)
    close_handle = Mock()
    monkeypatch.setattr(_winapi, "CloseHandle", close_handle)

    output = io.StringIO()
    with log.LogFile("module-inspection", output, close_file=False):
        assert _has_python_dll(456) is True

    assert "Windows error 5" in output.getvalue()
    assert "treating it as a Python interpreter" in output.getvalue()
    if failure == "snapshot":
        close_handle.assert_not_called()
    else:
        close_handle.assert_called_once_with(snapshot)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows venv launchers")
@pytest.mark.parametrize("launch_path", ["base", "venv", "venv-direct"])
@pytest.mark.parametrize("override", [None, 12345])
def test_windows_server_info_parent(
    pyfile, tmp_path, python_env, launch_path, override
):
    @pyfile
    def child():
        import json
        import os
        import sys
        from types import SimpleNamespace

        from debugpy.server.adapters import Adapter

        info = Adapter.debugpyServerInfo_request(
            SimpleNamespace(
                parent_session_pid=json.loads(sys.argv[1]),
                _windows_parent_pid=None,
                _subprocess_startup_done=None,
            ),
            None,
        )
        print(json.dumps({"process": info["process"], "os_ppid": os.getppid()}))

    executable = sys._base_executable
    if launch_path != "base":
        venv_dir = tmp_path / "venv with spaces \u03b1"
        venv.EnvBuilder(with_pip=False).create(venv_dir)
        venv_executable = str(venv_dir / "Scripts" / "python.exe")
        if launch_path == "venv":
            executable = venv_executable
        else:
            # multiprocessing can start the interpreter directly while retaining
            # the venv identity, so being in a venv alone must not skip a parent.
            python_env["__PYVENV_LAUNCHER__"] = venv_executable

    with subprocess.Popen(
        [executable, "-Xfrozen_modules=off", str(child), json.dumps(override)],
        env=python_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as process:
        stdout, stderr = _communicate(process)
        assert process.returncode == 0, stderr

    info = json.loads(stdout)
    if launch_path == "venv":
        assert info["os_ppid"] == process.pid
        assert info["process"]["pid"] != process.pid
    else:
        assert info["os_ppid"] == os.getpid()
    assert info["process"]["ppid"] == (os.getpid() if override is None else override)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows multiprocessing launch")
def test_copied_interpreter_venv_multiprocessing_parent(pyfile, tmp_path, python_env):
    import _winapi

    @pyfile
    def parent():
        import json
        import multiprocessing
        import os

        def child():
            from types import SimpleNamespace

            from debugpy.server.adapters import Adapter

            info = Adapter.debugpyServerInfo_request(
                SimpleNamespace(
                    parent_session_pid=None,
                    _windows_parent_pid=None,
                    _subprocess_startup_done=None,
                ),
                None,
            )
            print(json.dumps({"process": info["process"], "os_ppid": os.getppid()}))

        if __name__ == "__main__":
            print(json.dumps({"parent_pid": os.getpid()}), flush=True)
            process = multiprocessing.get_context("spawn").Process(target=child)
            process.start()
            try:
                process.join(15)
                assert process.exitcode == 0
            finally:
                if process.is_alive():
                    process.kill()
                    process.join()

    venv_dir = tmp_path / "copied interpreter"
    venv.EnvBuilder(with_pip=False).create(venv_dir)
    scripts = venv_dir / "Scripts"
    # getpath uses the interpreter's filename to locate the base executable.
    executable = scripts / Path(sys._base_executable).name
    shutil.copy2(sys._base_executable, executable)
    python_dll = Path(_winapi.GetModuleFileName(sys.dllhandle))
    shutil.copy2(python_dll, scripts / python_dll.name)
    for name in (
        "python3.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
    ):
        dll = Path(sys.base_prefix) / name
        if dll.is_file():
            shutil.copy2(dll, scripts / name)

    with subprocess.Popen(
        [str(executable), "-Xfrozen_modules=off", str(parent)],
        env=python_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as process:
        stdout, stderr = _communicate(process)
        assert process.returncode == 0, stderr

    parent_info, child_info = [json.loads(line) for line in stdout.splitlines()]
    assert child_info["os_ppid"] == parent_info["parent_pid"]
    assert child_info["process"]["ppid"] == parent_info["parent_pid"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows parent process imports")
def test_windows_parent_process_import_skips_injection_and_shutil(python_env):
    with subprocess.Popen(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-c",
            (
                "import json, sys\n"
                "import debugpy.server.parent_process\n"
                "loaded = [\n"
                "    m for m in ('debugpy.server.injection', 'shutil')\n"
                "    if m in sys.modules\n"
                "]\n"
                "print(json.dumps(loaded))\n"
            ),
        ],
        env=python_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as process:
        stdout, stderr = _communicate(process)
        assert process.returncode == 0, stderr

    assert json.loads(stdout) == []
