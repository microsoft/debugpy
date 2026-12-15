# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import builtins
import importlib.util
import io
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from debugpy.common import log, messaging


@pytest.fixture
def subprocess_bootstrap(monkeypatch, tmp_path):
    from debugpy import server

    bootstrap_path = os.path.join(
        os.path.dirname(server.__file__), "_subprocess_bootstrap", "sitecustomize.py"
    )
    monkeypatch.delenv("DEBUGPY_SUBPROCESS_NOTIFY", raising=False)
    monkeypatch.setattr(log, "to_file", lambda **kwargs: None)
    spec = importlib.util.spec_from_file_location(
        "subprocess_bootstrap", bootstrap_path
    )
    bootstrap = importlib.util.module_from_spec(spec)
    (tmp_path / "sitecustomize.py").write_text("", encoding="utf-8")
    with monkeypatch.context() as patch:
        patch.syspath_prepend(str(tmp_path))
        spec.loader.exec_module(bootstrap)
    return bootstrap


@pytest.mark.parametrize("unsupported", [False, True], ids=["supported", "unsupported"])
def test_bootstrap_chains_application_sitecustomize_on_startup(
    subprocess_bootstrap, tmp_path, unsupported
):
    original_sitecustomize = tmp_path / "sitecustomize.py"
    marker = tmp_path / "customization-ran"
    original_sitecustomize.write_text(
        f"with open({str(marker)!r}, 'a') as stream:\n    stream.write('customized')\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [os.path.dirname(subprocess_bootstrap.__file__), str(tmp_path)]
    )
    env.pop("DEBUGPY_SUBPROCESS_NOTIFY", None)
    env.pop("DEBUGPY_SUBPROCESS_TOKEN", None)
    code = (
        "import sys; "
        "assert sys.modules['sitecustomize'].__file__ == "
        f"{subprocess_bootstrap.__file__!r}; "
        "assert 'debugpy' not in sys.modules; print('child ran')"
    )
    command = [sys.executable, "-Xfrozen_modules=off"]
    if unsupported:
        env["DEBUGPY_SUBPROCESS_NOTIFY"] = "bootstrap-must-not-run"
        command.append("-S")
        # Enter the real startup import with an unsupported version, rather than
        # requiring an unsupported interpreter in the CI matrix.
        code = (
            "import sys; sys.version_info = (3, 9); "
            "import site; site.execsitecustomize(); " + code
        )
    command.extend(["-c", code])
    result = subprocess.run(
        command, env=env, capture_output=True, text=True, timeout=15
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "child ran\n"
    assert result.stderr == ""
    assert marker.read_text(encoding="utf-8") == "customized"


@pytest.mark.parametrize(
    "notify_addr, stage, error_type",
    [
        ("127.0.0.1:bootstrap-credential-canary", "parsing", "ValueError"),
        ("127.0.0.1:5678", "connecting", "ConnectionRefusedError"),
    ],
)
def test_bootstrap_reports_failure_without_credentials(
    monkeypatch, subprocess_bootstrap, notify_addr, stage, error_type
):
    from debugpy.server import api

    token = "bootstrap-credential-canary"
    monkeypatch.setenv("DEBUGPY_SUBPROCESS_NOTIFY", notify_addr)
    monkeypatch.setenv("DEBUGPY_SUBPROCESS_TOKEN", token)

    def fail_connect(*args):
        raise ConnectionRefusedError("connection failed with " + token)

    monkeypatch.setattr(api, "_configure_and_connect_subprocess", fail_connect)
    output = io.StringIO()
    with log.LogFile("subprocess-bootstrap", output, close_file=False):
        subprocess_bootstrap._bootstrap()

    diagnostic = output.getvalue()
    assert "subprocess bootstrap failed while " + stage in diagnostic
    assert error_type in diagnostic
    assert "Continuing subprocess startup." in diagnostic
    assert token not in diagnostic
    assert notify_addr not in diagnostic


def test_bootstrap_reports_unavailable_debugpy(
    monkeypatch, subprocess_bootstrap, capsys
):
    token = "bootstrap-credential-canary"
    monkeypatch.setenv("DEBUGPY_SUBPROCESS_NOTIFY", "127.0.0.1:5678")
    monkeypatch.setenv("DEBUGPY_SUBPROCESS_TOKEN", token)
    original_import = builtins.__import__

    def import_without_debugpy(name, *args, **kwargs):
        if name.startswith("debugpy"):
            raise ImportError("debugpy unavailable with " + token)
        return original_import(name, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "__import__", import_without_debugpy)
        subprocess_bootstrap._bootstrap()

    diagnostic = capsys.readouterr().err
    assert (
        "subprocess bootstrap failed while importing debugpy (ImportError)"
        in diagnostic
    )
    assert "Continuing subprocess startup." in diagnostic
    assert token not in diagnostic


@pytest.mark.parametrize("stderr_available", [False, True])
def test_bootstrap_diagnostics_cannot_prevent_startup(
    monkeypatch, subprocess_bootstrap, stderr_available
):
    token = "bootstrap-credential-canary"
    monkeypatch.setenv("DEBUGPY_SUBPROCESS_NOTIFY", "127.0.0.1:" + token)

    def fail_logging(*args, **kwargs):
        raise OSError("logging failed with " + token)

    output = io.StringIO()
    monkeypatch.setattr(log, "warning", fail_logging)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stderr", output if stderr_available else None)
        subprocess_bootstrap._bootstrap()

    if stderr_available:
        diagnostic = output.getvalue()
        assert "subprocess bootstrap failed while parsing" in diagnostic
        assert token not in diagnostic


@pytest.mark.parametrize("error_type", ["ImportError", "RuntimeError"])
def test_bootstrap_reports_chained_sitecustomize_failure(
    monkeypatch, subprocess_bootstrap, tmp_path, error_type
):
    token = "bootstrap-credential-canary"
    original_sitecustomize = tmp_path / "sitecustomize.py"
    original_sitecustomize.write_text('raise {}("{}")\n'.format(error_type, token))
    monkeypatch.syspath_prepend(str(tmp_path))
    original_path = sys.path[:]
    output = io.StringIO()
    with log.LogFile("subprocess-bootstrap", output, close_file=False):
        subprocess_bootstrap._chain_sitecustomize()

    assert sys.path == original_path
    diagnostic = output.getvalue()
    assert (
        "subprocess bootstrap failed while running the original sitecustomize"
        in diagnostic
    )
    assert error_type in diagnostic
    assert token not in diagnostic


@pytest.mark.parametrize("file_logging", [False, True])
def test_bootstrap_warning_is_visible_and_child_keeps_running(
    subprocess_bootstrap, tmp_path, file_logging
):
    token = "bootstrap-credential-canary"
    env = os.environ.copy()
    env["PYTHONPATH"] = os.path.dirname(subprocess_bootstrap.__file__)
    env["DEBUGPY_SUBPROCESS_NOTIFY"] = "127.0.0.1:" + token
    env["DEBUGPY_SUBPROCESS_TOKEN"] = token
    env.pop("DEBUGPY_LOG_STDERR", None)
    env.pop("DEBUGPY_LOG_DIR", None)
    log_dir = tmp_path / "logs"
    if file_logging:
        env["DEBUGPY_LOG_DIR"] = str(log_dir)

    result = subprocess.run(
        [sys.executable, "-Xfrozen_modules=off", "-c", 'print("child ran")'],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "child ran\n"
    assert "subprocess bootstrap failed while parsing" in result.stderr
    assert "(ValueError)" in result.stderr
    assert token not in result.stderr
    if file_logging:
        logs = list(log_dir.glob("debugpy.server-*.log"))
        assert len(logs) == 1
        diagnostic = logs[0].read_text(encoding="utf-8")
        assert "subprocess bootstrap failed while parsing" in diagnostic
        assert token not in diagnostic


@pytest.mark.parametrize("token", [None, "", "launcher-credential-canary"])
@pytest.mark.parametrize(
    "extra_argv",
    [None, "", "--connect 5678 --adapter-access-token extra-argv-credential-canary"],
)
def test_launcher_masks_debugger_environment_secrets(monkeypatch, token, extra_argv):
    from debugpy.launcher import debuggee

    cmdline = ["python", "app.py"]
    env = {
        "PATH": "user-path",
        "access_token": "application-metadata",
        "DEBUGPY_SUBPROCESS_TOKEN_COUNT": "42",
        "DEBUGPY_EXTRA_ARGV_COUNT": "43",
    }
    if token is not None:
        env["DEBUGPY_SUBPROCESS_TOKEN"] = token
    if extra_argv is not None:
        env["DEBUGPY_EXTRA_ARGV"] = extra_argv
    original_env = env.copy()
    calls = []

    def fail_spawn(args, **kwargs):
        calls.append((args, kwargs["env"]))
        raise OSError("simulated spawn failure")

    monkeypatch.setattr(debuggee.subprocess, "Popen", fail_spawn)
    output = io.StringIO()
    with log.LogFile("subprocess-environment", output, close_file=False):
        with pytest.raises(
            messaging.MessageHandlingError, match="simulated spawn failure"
        ):
            debuggee.spawn("test", cmdline, env, redirect_output=False)

    assert calls == [(cmdline, original_env)]
    assert calls[0][0] is cmdline
    assert calls[0][1] is env
    assert env == original_env
    expected_log_env = original_env.copy()
    if token is not None:
        expected_log_env["DEBUGPY_SUBPROCESS_TOKEN"] = "<redacted>"
    if extra_argv is not None:
        expected_log_env["DEBUGPY_EXTRA_ARGV"] = "<redacted>"
    assert repr(expected_log_env) in output.getvalue()
    if token:
        assert token not in output.getvalue()
    if extra_argv:
        assert extra_argv not in output.getvalue()
        assert "extra-argv-credential-canary" not in output.getvalue()


@pytest.mark.parametrize("token", [None, "", "current-credential"])
@pytest.mark.parametrize("legacy_marker", [False, True])
@pytest.mark.parametrize("stale_token", [False, True])
def test_subprocess_environment_replaces_stale_credentials(
    monkeypatch, token, legacy_marker, stale_token
):
    from debugpy.server import api

    monkeypatch.setenv("PYTHONPATH", "user-path")
    monkeypatch.setenv("DEBUGPY_SUBPROCESS_NOTIFY", "old-host:1234")
    if stale_token:
        monkeypatch.setenv("DEBUGPY_SUBPROCESS_TOKEN", "old-credential")
    else:
        monkeypatch.delenv("DEBUGPY_SUBPROCESS_TOKEN", raising=False)
    if legacy_marker:
        monkeypatch.setenv("DEBUGPY_SUBPROCESS_CONNECTED", "1")
    else:
        monkeypatch.delenv("DEBUGPY_SUBPROCESS_CONNECTED", raising=False)
    monkeypatch.setattr(api.Adapter, "adapter_access_token", "retained-credential")

    for _ in range(2):
        api._setup_subprocess_environment("127.0.0.1", 5678, token)
        assert os.environ["DEBUGPY_SUBPROCESS_NOTIFY"] == "127.0.0.1:5678"
        if token:
            assert os.environ["DEBUGPY_SUBPROCESS_TOKEN"] == token
        else:
            assert "DEBUGPY_SUBPROCESS_TOKEN" not in os.environ

    bootstrap_dir = os.path.join(os.path.dirname(api.__file__), "_subprocess_bootstrap")
    assert os.environ["PYTHONPATH"].split(os.pathsep) == [bootstrap_dir, "user-path"]
    assert api.Adapter.adapter_access_token == "retained-credential"


def test_multiprocessing_name_is_added_only_during_process_start(monkeypatch):
    from debugpy.server import process_name
    from debugpy.server import subprocess as subprocess_support

    commands = []

    def get_command_line():
        command = ["python", "-c", "spawn_main()", "--multiprocessing-fork"]
        commands.append(command)
        return command

    def start(process):
        subprocess_support._multiprocessing_command_line_wrapper()

    monkeypatch.setattr(
        subprocess_support,
        "_original_funcs",
        {
            "BaseProcess.start": start,
            "spawn.get_command_line": get_command_line,
        },
    )
    monkeypatch.setattr(process_name, "_multiprocessing_name_hint", None)
    process = SimpleNamespace(name="worker")

    subprocess_support._multiprocessing_start_wrapper(process)
    subprocess_support._multiprocessing_command_line_wrapper()

    assert len(commands[0]) == 5
    process_name.set_multiprocessing_name_from_argv(commands[0])
    assert process_name.get_process_names()[0] == "worker"
    assert len(commands[1]) == 4

    monkeypatch.setattr(subprocess_support.sys, "frozen", True, raising=False)
    subprocess_support._multiprocessing_start_wrapper(process)
    assert len(commands[2]) == 4


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Requires POSIX os.fork")
def test_multiprocessing_name_is_available_during_fork_reconnect(monkeypatch):
    from debugpy.server import process_name
    from debugpy.server import subprocess as subprocess_support

    reconnect_names = []

    def start(process):
        subprocess_support._fork_wrapper()

    monkeypatch.setattr(
        subprocess_support,
        "_original_funcs",
        {
            "BaseProcess.start": start,
            "fork": lambda: 0,
        },
    )
    monkeypatch.setattr(process_name, "_multiprocessing_name_hint", None)
    monkeypatch.setattr(
        subprocess_support,
        "_child_after_fork",
        lambda: reconnect_names.append(process_name.get_process_name()),
    )

    subprocess_support._multiprocessing_start_wrapper(
        SimpleNamespace(name="named-child")
    )

    assert reconnect_names == ["named-child"]
