# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import subprocess
import sys

import pytest

from tests import debug
from tests.debug import runners


def test_cli_options_with_no_debugger():
    import debugpy

    cli_options = debugpy.get_cli_options()
    assert cli_options is None


def test_cli_options_under_file_connect(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import dataclasses
        import debugpy

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(dataclasses.asdict(debugpy.get_cli_options()))

    with debug.Session() as session:
        backchannel = session.open_backchannel()

        with run(session, target(code_to_debug)):
            pass

        cli_options = backchannel.receive()
        assert cli_options['mode'] == 'connect'
        assert cli_options['target_kind'] == 'file'


@pytest.mark.parametrize("target_kind", ["file", "module", "code"])
@pytest.mark.parametrize("python_flag", ["-I", "-P"])
def test_safe_sys_path_modes(pyfile, tmpdir, target_kind, python_flag):
    # In isolated mode (-I) and safe-path mode (-P / PYTHONSAFEPATH), Python does
    # not prepend the script directory (for a file target) or the current directory
    # (for -m and -c) to sys.path, and neither should debugpy.
    # https://github.com/microsoft/debugpy/issues/1916
    if python_flag == "-P" and sys.version_info < (3, 11):
        pytest.skip("-P / PYTHONSAFEPATH requires Python 3.11+")

    import debugpy

    @pyfile
    def code_to_debug():
        import sys

        print(repr(sys.path[0]))

    debugpy_root = os.path.dirname(os.path.dirname(os.path.abspath(debugpy.__file__)))

    code = "import sys; print(repr(sys.path[0]))"
    cli_args = ["--listen", "127.0.0.1:0"]
    if target_kind == "file":
        cli_args += [code_to_debug.strpath]
        not_expected = os.path.dirname(code_to_debug.strpath)
    elif target_kind == "module":
        tmpdir.join("debuggee_module.py").write(code)
        cli_args += ["-m", "debuggee_module"]
        not_expected = ""
    else:
        cli_args += ["-c", code]
        not_expected = ""

    # -I / -P do not block explicit sys.path edits, so make debugpy (and the module
    # target) importable by inserting their locations before invoking the CLI, the
    # same way they would be resolved from site-packages of an installed copy.
    wrapper = (
        "import sys; "
        "sys.path.insert(0, {tmpdir!r}); "
        "sys.path.insert(0, {debugpy_root!r}); "
        "sys.argv[1:] = {cli_args!r}; "
        "from debugpy.server import cli; cli.main()".format(
            tmpdir=tmpdir.strpath, debugpy_root=debugpy_root, cli_args=cli_args
        )
    )

    # Use subprocess.run so we can set an explicit timeout and keep stderr for
    # diagnostics on Windows py312, where the CLI child occasionally hangs or
    # prints useful warnings on the error stream.
    try:
        completed = subprocess.run(
            [sys.executable, python_flag, "-c", wrapper],
            cwd=tmpdir.strpath,
            capture_output=True,
            timeout=30,
            check=True,
        )
    except subprocess.TimeoutExpired as e:
        pytest.fail(
            "debugpy CLI timed out after 30s.\n"
            "stdout so far:\n"
            f"{(e.stdout or b'').decode('utf-8', errors='replace')}\n"
            "stderr so far:\n"
            f"{(e.stderr or b'').decode('utf-8', errors='replace')}"
        )
    except subprocess.CalledProcessError as e:
        pytest.fail(
            f"debugpy CLI exited with code {e.returncode}.\n"
            "stdout:\n"
            f"{(e.stdout or b'').decode('utf-8', errors='replace')}\n"
            "stderr:\n"
            f"{(e.stderr or b'').decode('utf-8', errors='replace')}"
        )

    stderr_text = (
        completed.stderr.decode("utf-8", errors="replace") if completed.stderr else ""
    )

    assert completed.stdout, (
        f"Subprocess produced no stdout. returncode={completed.returncode}\n"
        f"stderr:\n{stderr_text}"
    )
    sys_path_0 = completed.stdout.decode("utf-8").strip().splitlines()[-1]
    assert sys_path_0 != repr(not_expected), (
        f"Expected sys.path[0] != {not_expected!r}, got {sys_path_0!r}.\n"
        f"stderr:\n{stderr_text}"
    )


@pytest.mark.parametrize("run", runners.all_launch)
def test_launch_keeps_adapter_access_token_out_of_cmdline_and_env(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import os
        import psutil
        import debugpy

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        cli_opts = debugpy.get_cli_options()
        backchannel.send(
            {
                "cmdline": psutil.Process(os.getpid()).cmdline(),
                "has_token_env": "DEBUGPY_ADAPTER_ACCESS_TOKEN" in os.environ,
                "cli_token": cli_opts.adapter_access_token if cli_opts else None,
            }
        )

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            pass
        info = backchannel.receive()

    # The debuggee received the token, but it is neither on its command line (where
    # other users could read it) nor left in the environment for its subprocesses.
    assert isinstance(info["cli_token"], str) and len(info["cli_token"]) == 64
    assert "--adapter-access-token" not in info["cmdline"]
    assert all(info["cli_token"] not in arg for arg in info["cmdline"])
    assert not info["has_token_env"]
