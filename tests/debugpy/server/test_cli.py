# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import json
import os
import pickle
import pytest
import subprocess
import sys

# This is used for mocking environment variables
# See https://docs.python.org/3/library/unittest.mock-examples.html for more info
from unittest import mock

from debugpy.common import log
from tests.patterns import some

@pytest.fixture
def cli(pyfile):
    @pyfile
    def cli_parser():
        import os
        import pickle
        import sys
        from debugpy.server import cli

        try:
            cli.parse_args()
        except Exception as exc:
            os.write(1, pickle.dumps(exc))
            sys.exit(1)

        # Check that sys.argv has the correct type after parsing - there should be no bytes.
        assert all(isinstance(s, str) for s in sys.argv)

        # We only care about options that correspond to public switches.
        options = {
            name: getattr(cli.options, name)
            for name in [
                "address",
                "config",
                "log_to",
                "log_to_stderr",
                "mode",
                "target",
                "target_kind",
                "wait_for_client",
                "parent_session_pid",
                "linux_attach_prefer_lldb",
            ]
        }

        # Serialize the command line args and the options to stdout
        serialized_data = pickle.dumps([sys.argv[1:], options])
        os.write(1, serialized_data)
        # Ensure all data is written before process exits
        sys.stdout.flush()

    def parse(args):
        log.debug("Parsing argv: {0!r}", args)
        try:
            try:
                # Run the CLI parser in a subprocess, and capture its output.
                output = subprocess.check_output(
                    [sys.executable, "-u", cli_parser.strpath] + args,
                    stderr=subprocess.PIPE  # Capture stderr to help with debugging
                )

                # Deserialize the output and return the parsed argv and options.
                try:
                    argv, options = pickle.loads(output)
                except Exception as e:
                    log.debug("Failed to deserialize output: {0}, Output was: {1!r}", e, output)
                    raise
            except subprocess.CalledProcessError as exc:
                log.debug("Process exited with code {0}. Output: {1!r}, Error: {2!r}",
                         exc.returncode, exc.output, exc.stderr)
                raise pickle.loads(exc.output)
        except EOFError:
            # We may have just been shutting down. If so, return an empty argv and options.
            argv, options = [], {}

        log.debug("Adjusted sys.argv: {0!r}", argv)
        log.debug("Parsed options: {0!r}", options)
        return argv, options

    return parse


# Test a combination of command line switches
@pytest.mark.parametrize("target_kind", ["file", "module", "code"])
@pytest.mark.parametrize("mode", ["listen", "connect"])
@pytest.mark.parametrize("address", ["8888", "localhost:8888", "[::1]:8888"])
@pytest.mark.parametrize("wait_for_client", ["", "wait_for_client"])
@pytest.mark.parametrize("script_args", ["", "script_args"])
def test_targets(cli, target_kind, mode, address, wait_for_client, script_args):
    expected_options = {
        "mode": mode,
        "target_kind": target_kind,
        "wait_for_client": False
    }

    args = ["--" + mode, address]

    host, sep, port = address.rpartition(":")
    host = host.strip("[]")
    if sep:
        expected_options["address"] = (host, int(port))
    else:
        expected_options["address"] = ("127.0.0.1", int(address))

    if wait_for_client:
        args += ["--wait-for-client"]
        expected_options["wait_for_client"] = True

    if target_kind == "file":
        target = "spam.py"
        args += [target]
    elif target_kind == "module":
        target = "spam"
        args += ["-m", target]
    elif target_kind == "code":
        target = "123"
        args += ["-c", target]
    else:
        pytest.fail(target_kind)
    expected_options["target"] = target

    if script_args:
        script_args = [
            "ham",
            "--listen",
            "--wait-for-client",
            "-y",
            "spam",
            "--",
            "--connect",
            "-c",
            "--something",
            "-m",
        ]
        args += script_args
    else:
        script_args = []

    argv, options = cli(args)
    assert argv == script_args
    assert options == some.dict.containing(expected_options)

@pytest.mark.parametrize("value", [True, False])
def test_configure_subProcess(cli, value):
    args = ["--listen", "8888", "--configure-subProcess", str(value), "spam.py"]
    _, options = cli(args)

    assert options["config"]["subProcess"] == value

@pytest.mark.parametrize("value", [True, False])
def test_configure_subProcess_from_environment(cli, value):
    args = ["--listen", "8888", "spam.py"]
    with mock.patch.dict(os.environ, {"DEBUGPY_EXTRA_ARGV": "--configure-subProcess " + str(value)}):
        _, options = cli(args)

        assert options["config"]["subProcess"] == value

def test_unsupported_switch(cli):
    with pytest.raises(ValueError) as ex:
        cli(["--listen", "8888", "--xyz", "123", "spam.py"])

    assert "unrecognized switch --xyz" in str(ex.value)

def test_unsupported_switch_from_environment(cli):
    with pytest.raises(ValueError) as ex:
        with mock.patch.dict(os.environ, {"DEBUGPY_EXTRA_ARGV": "--xyz 123"}):
            cli(["--listen", "8888", "spam.py"])

    assert "unrecognized switch --xyz" in str(ex.value)

def test_unsupported_configure(cli):
    with pytest.raises(ValueError) as ex:
        cli(["--connect", "127.0.0.1:8888", "--configure-xyz", "123", "spam.py"])

    assert "unknown property 'xyz'" in str(ex.value)

def test_unsupported_configure_from_environment(cli):
    with pytest.raises(ValueError) as ex:
        with mock.patch.dict(os.environ, {"DEBUGPY_EXTRA_ARGV": "--configure-xyz 123"}):
            cli(["--connect", "127.0.0.1:8888", "spam.py"])

    assert "unknown property 'xyz'" in str(ex.value)

def test_address_required(cli):
    with pytest.raises(ValueError) as ex:
        cli(["-m", "spam"])

    assert "either --listen or --connect is required" in str(ex.value)

def test_missing_target(cli):
    with pytest.raises(ValueError) as ex:
        cli(["--listen", "8888"])

    assert "missing target" in str(ex.value)

def test_duplicate_switch(cli):
    with pytest.raises(ValueError) as ex:
        cli(["--listen", "8888", "--listen", "9999", "spam.py"])

    assert "duplicate switch on command line: --listen" in str(ex.value)

def test_duplicate_switch_from_environment(cli):
    with pytest.raises(ValueError) as ex:
        with mock.patch.dict(os.environ, {"DEBUGPY_EXTRA_ARGV": "--listen 8888 --listen 9999"}):
            cli(["spam.py"])

    assert "duplicate switch from environment: --listen" in str(ex.value)

# Test that switches can be read from the environment
def test_read_switches_from_environment(cli):
    args = ["spam.py"]

    with mock.patch.dict(os.environ, {"DEBUGPY_EXTRA_ARGV": "--connect 5678"}):
        _, options = cli(args)

        assert options["mode"] == "connect"
        assert options["address"] == ("127.0.0.1", 5678)
        assert options["target"] == "spam.py"

# Test that command line switches override environment variables
def test_override_environment_switch(cli):
    args = ["--connect", "8888", "spam.py"]

    with mock.patch.dict(os.environ, {"DEBUGPY_EXTRA_ARGV": "--connect 5678"}):
        _, options = cli(args)

        assert options["mode"] == "connect"
        assert options["address"] == ("127.0.0.1", 8888)
        assert options["target"] == "spam.py"


# Test that the value of an overridden environment switch is skipped along with it
def test_override_environment_switch_with_module_target(cli):
    args = ["--connect", "8888", "-m", "spam"]

    with mock.patch.dict(os.environ, {"DEBUGPY_EXTRA_ARGV": "--connect 5678"}):
        _, options = cli(args)

        assert options["address"] == ("127.0.0.1", 8888)
        assert options["target_kind"] == "module"
        assert options["target"] == "spam"


# Test that script args (passed to target) are preserved
def test_script_args(cli):
    args = ["--listen", "8888", "spam.py", "arg1", "arg2"]
    argv, options = cli(args)

    assert argv == ["arg1", "arg2"]
    assert options["target"] == "spam.py"

# Tests that --parent-session-pid fails with --listen
def test_script_parent_pid_with_listen_failure(cli):
    with pytest.raises(ValueError) as ex:
        cli(["--listen", "8888", "--parent-session-pid", "1234", "spam.py"])

    assert "--parent-session-pid requires --connect" in str(ex.value)


# Tests that --linux-attach-prefer-lldb is parsed, and defaults to off.
@pytest.mark.parametrize("prefer_lldb", ["", "prefer_lldb"])
def test_linux_attach_prefer_lldb(cli, prefer_lldb):
    args = ["--listen", "8888"]
    if prefer_lldb:
        args += ["--linux-attach-prefer-lldb"]
    args += ["spam.py"]

    _, options = cli(args)

    assert options["linux_attach_prefer_lldb"] == bool(prefer_lldb)


def test_linux_attach_prefer_lldb_from_environment(cli):
    args = ["--listen", "8888", "spam.py"]
    with mock.patch.dict(
        os.environ, {"DEBUGPY_EXTRA_ARGV": "--linux-attach-prefer-lldb"}
    ):
        _, options = cli(args)

    assert options["linux_attach_prefer_lldb"]


@pytest.mark.parametrize("prefer_lldb", [True, False])
def test_attach_to_pid_propagates_lldb_preference(prefer_lldb):
    """attach_to_pid() must set PYDEVD_ATTACH_PREFER_LLDB for the injector when, and
    only when, --linux-attach-prefer-lldb was passed. add_code_to_python_process reads
    that variable at call time to choose between lldb and gdb."""
    from debugpy.server import cli

    # Stub out the injector module so that no debugger is actually spawned. It is
    # imported by bare name inside attach_to_pid(), after sys.path is extended.
    fake_injector = mock.MagicMock()

    original_options = {
        attr: getattr(cli.options, attr)
        for attr in (
            "mode",
            "address",
            "wait_for_client",
            "log_to",
            "adapter_access_token",
            "disable_sys_remote_exec",
            "linux_attach_prefer_lldb",
            "target",
        )
    }
    try:
        cli.options.mode = "connect"
        cli.options.address = ("127.0.0.1", 5678)
        cli.options.wait_for_client = False
        cli.options.log_to = None
        cli.options.adapter_access_token = None
        # Force the gdb/lldb code path rather than the PEP 768 sys.remote_exec one.
        cli.options.disable_sys_remote_exec = True
        cli.options.linux_attach_prefer_lldb = prefer_lldb
        cli.options.target = os.getpid()

        # os.environ is mutated in place by attach_to_pid(), so isolate it.
        with mock.patch.dict(os.environ, clear=False) as env:
            env.pop("PYDEVD_ATTACH_PREFER_LLDB", None)
            # attach_to_pid() derives show_debug_info from this, so clear it to keep
            # the assertion below deterministic regardless of the ambient environment.
            env.pop("DEBUGPY_ATTACH_BY_PID_DEBUG_INFO", None)
            with mock.patch.dict(
                sys.modules, {"add_code_to_python_process": fake_injector}
            ):
                cli.attach_to_pid()

            if prefer_lldb:
                assert os.environ["PYDEVD_ATTACH_PREFER_LLDB"] == "1"
            else:
                assert "PYDEVD_ATTACH_PREFER_LLDB" not in os.environ
    finally:
        for attr, value in original_options.items():
            setattr(cli.options, attr, value)

    fake_injector.run_python_code.assert_called_once_with(
        os.getpid(),
        some.str,
        connect_debugger_tracing=True,
        show_debug_info=0,
    )


def test_pep_768_remote_exec_called_with_backslash_path():
    """Test that attach_to_pid() calls sys.remote_exec and writes valid Python
    to the temp file even when the temp path contains backslashes (Windows)."""
    import contextlib
    from debugpy.server import cli

    mock_windows_tmp_path = r"C:\Users\test\AppData\Local\Temp\tmp0_vuee4s"
    pid = os.getpid()

    # A fake file object that captures writes via a side_effect list.
    # Using MagicMock avoids the BytesIO.close() issue where getvalue()
    # raises ValueError on a closed buffer.
    written_chunks = []
    fake_file = mock.MagicMock()
    fake_file.name = mock_windows_tmp_path
    fake_file.write.side_effect = written_chunks.append

    fake_file_cm = mock.MagicMock()
    fake_file_cm.__enter__ = mock.Mock(return_value=fake_file)
    fake_file_cm.__exit__ = mock.Mock(return_value=False)

    # Configure cli.options with the minimum fields attach_to_pid() needs.
    original_options = {
        attr: getattr(cli.options, attr)
        for attr in ("mode", "address", "wait_for_client", "log_to",
                     "adapter_access_token", "disable_sys_remote_exec", "target")
    }
    try:
        cli.options.mode = "connect"
        cli.options.address = ("127.0.0.1", 5678)
        cli.options.wait_for_client = False
        cli.options.log_to = None
        cli.options.adapter_access_token = None
        cli.options.disable_sys_remote_exec = False
        cli.options.target = pid

        with contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch("tempfile.NamedTemporaryFile", return_value=fake_file_cm)
            )
            mock_remote_exec = stack.enter_context(
                mock.patch.object(sys, "remote_exec", create=True)
            )
            cli.attach_to_pid()

        # sys.remote_exec must have been called with the original (backslash) path
        # because that is the actual path created on disk.
        mock_remote_exec.assert_called_once_with(pid, mock_windows_tmp_path)

        # The Python code written to the temp file must be syntactically valid.
        injected_code = b"".join(written_chunks).decode()
        compile(injected_code, "<string>", "exec")

        # The os.remove() call inside the injected code must use the repr of the path
        # so that it is a valid Python string literal on all platforms.
        assert "import os;os.remove({});".format(repr(mock_windows_tmp_path)) in injected_code
    finally:
        for attr, value in original_options.items():
            setattr(cli.options, attr, value)


def test_run_code_runs_as_main(monkeypatch):
    """run_code() must run the -c code as the __main__ module, like "python -c" does,
    so that __name__ == "__main__" checks pass and the classes it defines can be
    pickled. It must also put the original __main__ module back afterwards."""
    import types
    from debugpy.server import cli

    # The code records what it sees as attributes of this module.
    result = types.ModuleType("debugpy_run_code_result")
    monkeypatch.setitem(sys.modules, "debugpy_run_code_result", result)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(cli, "start_debugging", lambda argv_0: None)
    monkeypatch.setattr(
        cli.options,
        "target",
        "import pickle, sys\n"
        "import debugpy_run_code_result as result\n"
        "class Point: pass\n"
        "result.name = __name__\n"
        "result.is_main = sys.modules['__main__'].__dict__ is globals()\n"
        "result.unpickled = type(pickle.loads(pickle.dumps(Point()))) is Point\n",
    )

    original_main = sys.modules["__main__"]
    cli.run_code()

    assert result.name == "__main__"
    assert result.is_main
    assert result.unpickled
    assert sys.modules["__main__"] is original_main


def test_adapter_access_token_from_environment(pyfile):
    @pyfile
    def runner():
        import json
        import os
        from debugpy.server import cli

        cli.parse_args()
        print(
            json.dumps(
                {
                    "token": cli.options.adapter_access_token,
                    "env_present": "DEBUGPY_ADAPTER_ACCESS_TOKEN" in os.environ,
                }
            )
        )

    env = os.environ.copy()
    env["DEBUGPY_ADAPTER_ACCESS_TOKEN"] = "secret-env-token"
    output = subprocess.check_output(
        [sys.executable, runner.strpath, "--connect", "127.0.0.1:5678", "spam.py"],
        env=env,
        text=True,
    )
    data = json.loads(output)
    assert data == {"token": "secret-env-token", "env_present": False}


def test_adapter_access_token_cli_overrides_environment(pyfile):
    @pyfile
    def runner():
        import json
        import os
        from debugpy.server import cli

        cli.parse_args()
        print(
            json.dumps(
                {
                    "token": cli.options.adapter_access_token,
                    "env_present": "DEBUGPY_ADAPTER_ACCESS_TOKEN" in os.environ,
                }
            )
        )

    env = os.environ.copy()
    env["DEBUGPY_ADAPTER_ACCESS_TOKEN"] = "secret-env-token"
    output = subprocess.check_output(
        [
            sys.executable,
            runner.strpath,
            "--connect",
            "127.0.0.1:5678",
            "--adapter-access-token",
            "cli-token",
            "spam.py",
        ],
        env=env,
        text=True,
    )
    data = json.loads(output)
    assert data == {"token": "cli-token", "env_present": False}


def test_adapter_access_token_from_environment_ignored_without_connect(pyfile):
    # The token is only meaningful for --connect; a stray environment variable must
    # neither break --listen nor be inherited by the debuggee's own subprocesses.
    @pyfile
    def runner():
        import json
        import os
        from debugpy.server import cli

        cli.parse_args()
        print(
            json.dumps(
                {
                    "token": cli.options.adapter_access_token,
                    "env_present": "DEBUGPY_ADAPTER_ACCESS_TOKEN" in os.environ,
                }
            )
        )

    env = os.environ.copy()
    env["DEBUGPY_ADAPTER_ACCESS_TOKEN"] = "secret-env-token"
    output = subprocess.check_output(
        [sys.executable, runner.strpath, "--listen", "8888", "spam.py"],
        env=env,
        text=True,
    )
    assert json.loads(output) == {"token": None, "env_present": False}


def test_pydev_monkey_passes_tokens_via_env_not_argv(monkeypatch):
    # Import debugpy.server first so vendored pydevd is on sys.path.
    import debugpy.server  # noqa: F401
    import pydevd
    from _pydev_bundle import pydev_monkey

    setup = {
        "client": "127.0.0.1",
        "port": 5678,
        "multiprocess": True,
        "access-token": "server-secret-token",
        "client-access-token": "adapter-secret-token",
    }
    monkeypatch.setattr(pydevd.SetupHolder, "setup", setup)

    script_args = pydev_monkey.patch_args([sys.executable, "child.py"])
    assert "--access-token" not in script_args
    assert "--client-access-token" not in script_args
    assert all("server-secret-token" not in str(a) for a in script_args)
    assert all("adapter-secret-token" not in str(a) for a in script_args)

    code_args = pydev_monkey.patch_args([sys.executable, "-c", "print(1)"])
    assert all("server-secret-token" not in str(a) for a in code_args)
    assert all("adapter-secret-token" not in str(a) for a in code_args)

    original_env = {"PATH": "/usr/bin"}
    patched_env = pydev_monkey._with_pydevd_tokens_env(original_env)
    assert patched_env["PYDEVD_ACCESS_TOKEN"] == "server-secret-token"
    assert patched_env["PYDEVD_CLIENT_ACCESS_TOKEN"] == "adapter-secret-token"
    assert "PYDEVD_ACCESS_TOKEN" not in original_env

    patched_list = pydev_monkey._with_pydevd_tokens_env_list(
        [b"PATH=/usr/bin", b"PYDEVD_CLIENT_ACCESS_TOKEN=stale"]
    )
    assert b"PYDEVD_CLIENT_ACCESS_TOKEN=stale" not in patched_list
    assert b"PYDEVD_ACCESS_TOKEN=server-secret-token" in patched_list
    assert b"PYDEVD_CLIENT_ACCESS_TOKEN=adapter-secret-token" in patched_list

    # Unpatched Windows commands with quotes must keep the exact original string object
    # so create_CreateProcess doesn't inject tokens into processes where pydevd won't run.
    unpatched_cmd = '"C:\\Program Files\\Python312\\python.exe" --version'
    assert pydev_monkey.patch_arg_str_win(unpatched_cmd) is unpatched_cmd


def test_attach_to_pid_passes_token_via_private_file(monkeypatch):
    import types
    import debugpy
    import debugpy.server  # noqa: F401
    import pydevd
    from debugpy.server import attach_pid_injected, cli

    secret = "attach-pid-super-secret-token"
    encoded_secret = ",".join(map(str, secret.encode("utf-8")))
    captured = {}

    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(pydevd, "get_global_debugger", lambda: None)

    def fake_run_python_code(pid, python_code, **kwargs):
        captured["pid"] = pid
        captured["python_code"] = python_code
        # Execute the injected snippet's decoding to extract setup and verify the
        # token file exists, is owner-only on POSIX, and is consumed by attach().
        ns = {}
        orig_connect = debugpy.connect
        connect_calls = []

        def fake_connect(address, access_token=None, **kw):
            connect_calls.append((address, access_token))

        monkeypatch.setattr(debugpy, "connect", fake_connect)
        try:
            exec(python_code, ns)
        finally:
            monkeypatch.setattr(debugpy, "connect", orig_connect)
        captured["setup"] = ns["setup"]
        captured["connect_calls"] = connect_calls

    fake_module = types.SimpleNamespace(run_python_code=fake_run_python_code)
    monkeypatch.setitem(sys.modules, "add_code_to_python_process", fake_module)
    monkeypatch.setattr(cli.options, "target", os.getpid())
    monkeypatch.setattr(cli.options, "mode", "connect")
    monkeypatch.setattr(cli.options, "address", ("127.0.0.1", 5678))
    monkeypatch.setattr(cli.options, "wait_for_client", False)
    monkeypatch.setattr(cli.options, "log_to", None)
    monkeypatch.setattr(cli.options, "adapter_access_token", secret)
    monkeypatch.setattr(cli.options, "disable_sys_remote_exec", True)
    monkeypatch.setattr(cli.options, "linux_attach_prefer_lldb", False)

    # Intercept attach_pid_injected.attach only to check file permissions before it
    # reads and deletes the token file.
    orig_attach = attach_pid_injected.attach

    def spy_attach(setup):
        token_file = setup["adapter_access_token_file"]
        assert token_file is not None and os.path.exists(token_file)
        if os.name == "posix":
            assert (os.stat(token_file).st_mode & 0o777) == 0o600
        captured["token_file"] = token_file
        return orig_attach(setup)

    monkeypatch.setitem(sys.modules, "attach_pid_injected", attach_pid_injected)
    monkeypatch.setattr(attach_pid_injected, "attach", spy_attach)

    cli.attach_to_pid()

    assert secret not in captured["python_code"]
    assert encoded_secret not in captured["python_code"]
    assert len(captured["python_code"].encode("utf-8")) < 2047
    assert "adapter_access_token" not in captured["setup"]
    assert captured["connect_calls"] == [(["127.0.0.1", 5678], secret)]
    assert not os.path.exists(captured["token_file"])

    # If injection fails before attach_pid_injected runs, the token file is still removed.
    failed_token_file = {}

    def failing_run_python_code(pid, python_code, **kwargs):
        ns = {}
        # Decode setup without invoking attach_pid_injected.attach().
        exec(python_code.split("sys.path.insert")[0], ns)
        failed_token_file["path"] = ns["setup"]["adapter_access_token_file"]
        assert os.path.exists(failed_token_file["path"])
        raise RuntimeError("injector failed")

    monkeypatch.setitem(
        sys.modules,
        "add_code_to_python_process",
        types.SimpleNamespace(run_python_code=failing_run_python_code),
    )
    with pytest.raises(RuntimeError, match="injector failed"):
        cli.attach_to_pid()
    assert not os.path.exists(failed_token_file["path"])
