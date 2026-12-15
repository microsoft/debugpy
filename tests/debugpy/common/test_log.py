# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import io
import os
import subprocess
import sys
import threading
import types
from importlib import metadata
from pathlib import Path

import pytest

import debugpy
from debugpy.common import log


def test_log_file_header_depends_on_destination_levels(monkeypatch, tmp_path):
    probes = []

    def probe():
        probes.append(None)
        return ("test-platform", "test-machine")

    monkeypatch.setattr(log, "_get_platform_info", probe)
    info_path = tmp_path / "info.log"
    warning_path = tmp_path / "warning.log"
    with log.to_file(str(info_path), levels=("info",)):
        with log.to_file(str(warning_path), levels=("warning", "error")):
            log.warning("test warning")

    assert len(probes) == 1
    info_text = info_path.read_text(encoding="utf-8")
    assert "test-platform test-machine" in info_text
    assert f"debugpy {debugpy.__version__}" in info_text
    warning_text = warning_path.read_text(encoding="utf-8")
    assert "test warning" in warning_text
    assert "test-platform" not in warning_text


@pytest.mark.parametrize("verbose", [False, True])
def test_stderr_header_depends_on_initial_levels(verbose):
    env = os.environ.copy()
    if verbose:
        env["DEBUGPY_LOG_STDERR"] = "info"
    else:
        env.pop("DEBUGPY_LOG_STDERR", None)
    package_root = Path(debugpy.__file__).resolve().parents[1]
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            "-c",
            """\
import platform
import sys

def probe():
    print("header probe")
    return "TestPy"

def forbid(*args, **kwargs):
    raise AssertionError("WMI platform probe must not run on Windows")

platform.python_implementation = probe
if sys.platform == "win32":
    platform.platform = forbid
    platform.machine = forbid
sys.path.insert(0, sys.argv[1])
from debugpy.common import log

log.warning("test warning")
""",
            str(package_root),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    if verbose:
        assert result.stdout.splitlines() == ["header probe"]
        header = result.stderr.split("\n\n", 1)[0]
        assert "TestPy" in header
        assert header.splitlines()[-1].strip() == f"debugpy {debugpy.__version__}"
    else:
        assert not result.stdout
        assert "test warning" in result.stderr


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-specific log header path")
def test_windows_log_header_avoids_wmi_queries(monkeypatch, tmp_path):
    def forbid(*args, **kwargs):
        raise AssertionError("platform.platform/machine must not be called on Windows")

    monkeypatch.setattr(log.platform, "platform", forbid)
    monkeypatch.setattr(log.platform, "machine", forbid)

    workstation = types.SimpleNamespace(
        major=10,
        minor=0,
        build=26300,
        platform_version=(10, 0, 26100),
        product_type=1,
        service_pack_major=0,
        service_pack_minor=0,
    )
    monkeypatch.setattr(log.sys, "getwindowsversion", lambda: workstation)
    monkeypatch.delenv("PROCESSOR_ARCHITEW6432", raising=False)
    monkeypatch.setenv("PROCESSOR_ARCHITECTURE", "AMD64")
    assert log._get_platform_info() == ("Windows-10.0.26300-SP0", "AMD64")

    server = types.SimpleNamespace(
        major=6,
        minor=2,
        build=9200,
        platform_version=(10, 0, 26100),
        product_type=3,
        service_pack_major=1,
        service_pack_minor=2,
    )
    monkeypatch.setattr(log.sys, "getwindowsversion", lambda: server)
    monkeypatch.setenv("PROCESSOR_ARCHITEW6432", "ARM64")
    assert log._get_platform_info() == ("Windows-Server-10.0.26100-SP1.2", "ARM64")

    monkeypatch.undo()
    monkeypatch.setattr(log.platform, "platform", forbid)
    monkeypatch.setattr(log.platform, "machine", forbid)
    monkeypatch.delenv("PROCESSOR_ARCHITEW6432", raising=False)
    monkeypatch.delenv("PROCESSOR_ARCHITECTURE", raising=False)

    log_path = tmp_path / "windows.log"
    with log.to_file(str(log_path), levels=("info",)):
        pass

    header = log_path.read_text(encoding="utf-8").split("\n\n", 1)[0]
    first_line = header.splitlines()[0]
    assert "Windows-" in first_line
    assert first_line.split()[-1] in {"x86", "ARM", "IA64", "AMD64", "ARM64"}


def test_get_platform_info_uses_platform_module_off_windows(monkeypatch):
    monkeypatch.setattr(log.sys, "platform", "linux")
    monkeypatch.setattr(log.platform, "platform", lambda: "Linux-test")
    monkeypatch.setattr(log.platform, "machine", lambda: "x86_64")
    assert log._get_platform_info() == ("Linux-test", "x86_64")


@pytest.mark.parametrize("enabled", [False, True])
def test_reraise_exception_formats_only_when_enabled(monkeypatch, enabled):
    formatted = []
    messages = []

    class Exit(SystemExit):
        def __str__(self):
            formatted.append(self)
            return super().__str__()

    monkeypatch.setattr(log, "_levels", frozenset({"debug"} if enabled else ()))
    monkeypatch.setattr(log, "write", lambda level, text, files: messages.append(text))
    original = Exit(23)
    with pytest.raises(Exit) as raised:
        try:
            raise original
        except Exit:
            log.reraise_exception("Exiting", level="debug")

    assert raised.value is original
    assert bool(formatted) is enabled
    if enabled:
        (message,) = messages
        assert message.startswith("Exiting\n")
        assert "Stack where logged:" in message
    else:
        assert not messages


def test_environment_description_handles_missing_os_file():
    # When the "os" module is imported as a frozen module (e.g. under `conda run`
    # on some Python builds), os.__file__ is not set. The environment description
    # used for diagnostics must not crash in that case.
    # See https://github.com/microsoft/debugpy/issues/1944.
    had_file = hasattr(os, "__file__")
    saved = getattr(os, "__file__", None)
    if had_file:
        del os.__file__
    try:
        description = log.get_environment_description("env")
    finally:
        if had_file:
            os.__file__ = saved

    assert isinstance(description, str)
    # os.__file__ is reported as missing rather than raising.
    assert "os.__file__" in description
    assert "<missing>" in description
    # The stdlib location is derived from threading.__file__/sysconfig, so other
    # paths are still reported normally.
    assert "threading.__file__" in description


def test_environment_description_normal():
    description = log.get_environment_description("env")
    assert isinstance(description, str)
    assert "os.__file__" in description
    assert "<missing>" not in description.split("os.__file__", 1)[1].split("\n", 1)[0]


def test_environment_description_missing_real_prefix_no_attribute_error_settrace(
    monkeypatch,
):
    __import__("site")
    __import__("sysconfig")
    monkeypatch.delattr(sys, "real_prefix", raising=False)
    attribute_errors = []

    def trace(frame, event, arg):
        if event == "exception":
            exc_type, exc_value, _ = arg
            if issubclass(exc_type, AttributeError):
                attribute_errors.append((frame.f_code.co_filename, str(exc_value)))
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        description = log.get_environment_description("env", package_description="")
    finally:
        sys.settrace(previous)

    assert "    sys.real_prefix: <missing>" in description.splitlines()
    assert attribute_errors == []


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="Requires sys.monitoring")
def test_environment_description_missing_real_prefix_no_attribute_error_monitoring(
    monkeypatch,
):
    __import__("site")
    __import__("sysconfig")
    monkeypatch.delattr(sys, "real_prefix", raising=False)
    monitoring = sys.monitoring
    tool_id = next(
        (
            candidate
            for candidate in (
                monitoring.PROFILER_ID,
                3,
                4,
                monitoring.DEBUGGER_ID,
                monitoring.COVERAGE_ID,
                monitoring.OPTIMIZER_ID,
            )
            if monitoring.get_tool(candidate) is None
        ),
        None,
    )
    if tool_id is None:
        pytest.skip("No free sys.monitoring tool ID available")

    test_thread_id = threading.get_ident()
    attribute_errors = []

    def on_raise(code, instruction_offset, exception):
        if threading.get_ident() == test_thread_id and isinstance(
            exception, AttributeError
        ):
            attribute_errors.append((code.co_filename, str(exception)))

    monitoring.use_tool_id(tool_id, "test_log_real_prefix")
    try:
        monitoring.register_callback(tool_id, monitoring.events.RAISE, on_raise)
        monitoring.set_events(tool_id, monitoring.events.RAISE)
        description = log.get_environment_description("env", package_description="")
    finally:
        monitoring.set_events(tool_id, 0)
        monitoring.register_callback(tool_id, monitoring.events.RAISE, None)
        monitoring.free_tool_id(tool_id)

    assert "    sys.real_prefix: <missing>" in description.splitlines()
    assert attribute_errors == []


def test_environment_description_reports_real_prefix(monkeypatch, tmp_path):
    real_dir = os.path.realpath(str(tmp_path / "real_env"))
    sub_dir = os.path.join(real_dir, "sub")
    os.makedirs(sub_dir)

    monkeypatch.setattr(sys, "real_prefix", real_dir, raising=False)
    description = log.get_environment_description("env", package_description="")
    assert f"    sys.real_prefix: {real_dir}" in description.splitlines()

    alias_path = os.path.join(sub_dir, "..")
    assert alias_path != real_dir
    assert os.path.realpath(alias_path) == real_dir

    monkeypatch.setattr(sys, "real_prefix", alias_path, raising=False)
    description = log.get_environment_description("env", package_description="")
    assert f"    sys.real_prefix: {alias_path}({real_dir})" in description.splitlines()


def test_environment_description_enumerates_packages(monkeypatch):
    monkeypatch.setattr(
        metadata,
        "distributions",
        lambda: [
            types.SimpleNamespace(name="somepkg", version="1.2.3"),
            types.SimpleNamespace(name="otherpkg", version="4.5.6"),
        ],
    )

    description = log.get_environment_description("env")
    assert isinstance(description, str)
    assert "somepkg==1.2.3" in description
    assert "otherpkg==4.5.6" in description


@pytest.mark.parametrize("enabled", [False, True])
def test_describe_environment_runs_only_when_info_enabled(monkeypatch, enabled):
    calls = []
    messages = []

    def fake_description(header, *, package_description=None):
        calls.append((header, package_description))
        return f"{header}\npackages"

    monkeypatch.setattr(log, "_levels", frozenset({"info"} if enabled else ()))
    monkeypatch.setattr(log, "get_environment_description", fake_description)
    monkeypatch.setattr(log, "write", lambda level, text, files: messages.append(text))

    log.describe_environment("Pre-launch environment:")

    if enabled:
        assert calls == [("Pre-launch environment:", None)]
        assert len(messages) == 1
        assert "Pre-launch environment:" in messages[0]
    else:
        assert calls == []
        assert messages == []


def test_environment_package_snapshot_keeps_paths_current(monkeypatch):
    snapshots = []

    def distributions():
        snapshots.append(None)
        return [types.SimpleNamespace(name="somepkg", version="1.2.3")]

    monkeypatch.setattr(metadata, "distributions", distributions)
    packages = log.get_package_description("Installed packages (startup snapshot):")
    first = log.get_environment_description("env", package_description=packages)
    monkeypatch.setattr(sys, "executable", os.path.abspath("changed-python"))
    second = log.get_environment_description("env", package_description=packages)
    assert snapshots == [None]
    assert "somepkg==1.2.3" in first and "somepkg==1.2.3" in second
    assert "Installed packages (startup snapshot):" in second
    assert sys.executable in second
    assert sys.executable not in first
    log.get_environment_description("fresh")
    assert snapshots == [None, None]


def test_worker_package_snapshot_refreshes_when_discovery_changes(
    worker_packages, monkeypatch, tmp_path
):
    calls = []

    def distributions():
        calls.append(None)
        return [types.SimpleNamespace(name="somepkg", version=str(len(calls)))]

    monkeypatch.setattr(metadata, "distributions", distributions)
    monkeypatch.setattr(sys, "path", [*sys.path, str(tmp_path)])
    first = worker_packages()
    assert "somepkg==1" in first
    assert worker_packages() == first
    sys.path.append(str(tmp_path / "other"))
    assert "somepkg==2" in worker_packages()
    monkeypatch.setattr(sys, "meta_path", [*sys.meta_path, object()])
    assert "somepkg==3" in worker_packages()
    monkeypatch.chdir(tmp_path)
    assert "somepkg==4" in worker_packages()
    assert calls == [None, None, None, None]


def test_nonblocking_skips_write_when_lock_owned_by_other_thread():
    stream = io.StringIO()
    with log.LogFile(
        "<memory-nonblocking>", stream, levels=("info",), close_file=False
    ):
        with log.nonblocking():
            assert log.info("free-write") == "free-write"
        assert "free-write" in stream.getvalue()

        with log._lock:
            with log.nonblocking():
                assert log.info("reentrant-write") == "reentrant-write"
        assert "reentrant-write" in stream.getvalue()

        acquired = threading.Event()
        release = threading.Event()

        def hold_lock():
            with log._lock:
                acquired.set()
                release.wait(5)

        holder = threading.Thread(target=hold_lock, daemon=True)
        holder.start()
        assert acquired.wait(2)

        returned = []
        errors = []

        def try_nonblocking_log():
            try:
                with log.nonblocking():
                    returned.append(log.info("dropped-while-locked"))
            except BaseException as exc:
                errors.append(exc)

        caller = threading.Thread(target=try_nonblocking_log, daemon=True)
        try:
            caller.start()
            caller.join(2)
        finally:
            release.set()
            holder.join(2)

        assert not caller.is_alive(), "nonblocking log.info blocked on log._lock"
        assert not errors
        assert returned == ["dropped-while-locked"]
        assert "dropped-while-locked" not in stream.getvalue()

        assert log.info("after-release") == "after-release"
        assert "after-release" in stream.getvalue()


def test_nonblocking_restores_state_on_nesting_and_exception():
    assert not getattr(log._tls, "nonblocking", False)
    with log.nonblocking():
        assert getattr(log._tls, "nonblocking", False)
        with pytest.raises(RuntimeError):
            with log.nonblocking():
                assert getattr(log._tls, "nonblocking", False)
                raise RuntimeError("boom")
        assert getattr(log._tls, "nonblocking", False)
    assert not getattr(log._tls, "nonblocking", False)


def test_prefixed_formats_lazily_and_nests(monkeypatch):
    calls = []

    class Describable:
        def __init__(self, label):
            self._label = label

        @property
        def description(self):
            calls.append(self._label)
            return self._label

    monkeypatch.setattr(log, "_levels", frozenset())
    monkeypatch.setattr(log, "_files", {})
    with log.prefixed("/handling {0.description}/\n", Describable("silent")):
        log.info("not written")
    assert calls == []
    assert getattr(log._tls, "prefix", "") == ""

    stream = io.StringIO()
    with log.LogFile("<memory-prefixed>", stream, levels=("info",), close_file=False):
        with log.prefixed("outer({0.description}) ", Describable("A")):
            with log.prefixed("inner({0.description}) ", Describable("B")):
                log.info("first")
                log.info("second")
            log.info("third")

    assert calls == ["B", "A"]
    text = stream.getvalue()
    assert "inner(B) outer(A) first" in text
    assert "inner(B) outer(A) second" in text
    assert "outer(A) third" in text
    assert getattr(log._tls, "prefix", "") == ""
