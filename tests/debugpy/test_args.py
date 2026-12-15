# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import sys

import pytest

from debugpy.common import log
from tests import debug
from tests.debug import runners, targets
from tests.patterns import some


@pytest.mark.parametrize("target", targets.all)
@pytest.mark.parametrize("run", runners.all)
def test_args(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import sys
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(sys.argv)
        # Let attach_pid receive its evaluate response before the debuggee exits.
        assert backchannel.receive() == "continue"

    args = ["--arg1", "arg2", "-arg3", "--", "arg4", "-a"]

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug, args=args)):
            pass
        argv = backchannel.receive()
        assert argv == [some.str] + args
        backchannel.send("continue")


@pytest.mark.parametrize("target", targets.all)
@pytest.mark.parametrize("run", runners.all_launch)
def test_shell_expansion_preserve(pyfile, target, run):
    """Test that arguments passed as a list are preserved unchanged."""

    @pyfile
    def code_to_debug():
        import sys
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(sys.argv)

    argslist = ["0", "$1", "2"]
    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug, args=argslist)):
            pass

        argv = backchannel.receive()

    assert argv == [some.str] + argslist


@pytest.mark.parametrize("target", targets.all)
@pytest.mark.parametrize("run", runners.all_launch_terminal)
def test_shell_expansion_expand(pyfile, target, run):
    """Test shell expansion when arguments are passed as a string.
    
    Only applicable to terminal modes (integrated/external) since
    internalConsole has no shell to perform expansion.
    """

    @pyfile
    def code_to_debug():
        import sys
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(sys.argv)

    def expand(args):
        log.info("Before expansion: {0}", args)
        for i, arg in enumerate(args):
            if arg.startswith("$"):
                args[i] = arg[1:]
        log.info("After expansion: {0}", args)

    class Session(debug.Session):
        def run_in_terminal(self, args, cwd, env):
            expand(args)
            return super().run_in_terminal(args, cwd, env)

    argslist = ["0", "$1", "2"]
    args = " ".join(argslist)
    with Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug, args=args)):
            pass

        argv = backchannel.receive()

    expand(argslist)
    assert argv == [some.str] + argslist


@pytest.mark.parametrize("run", runners.all_launch_terminal)
@pytest.mark.parametrize("expansion", ["preserve", "expand"])
def test_python_executable_with_space(pyfile, tmpdir, run, expansion):
    """A python interpreter path containing a space must be quoted in
    runInTerminal so the shell does not split it (upstream debugpy #1982)."""

    @pyfile
    def code_to_debug():
        import sys
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(sys.argv)

    def expand(args):
        if expansion != "expand":
            return
        for i, arg in enumerate(args):
            if arg.startswith("$"):
                args[i] = arg[1:]

    captured_run_in_terminal_args = []

    class Session(debug.Session):
        def run_in_terminal(self, args, cwd, env):
            captured_run_in_terminal_args.append(args[:])
            expand(args)
            return super().run_in_terminal(args, cwd, env)

    # Create a python interpreter wrapper in a directory whose name has a space.
    python_dir = tmpdir / "python with space"
    python_dir.mkdir()
    if sys.platform == "win32":
        wrapper = python_dir / "python.cmd"
        wrapper.write(f'@echo off\n"{sys.executable}" %*')
    else:
        wrapper = python_dir / "python.sh"
        wrapper.write(f'#!/bin/sh\nexec "{sys.executable}" "$@"')
        os.chmod(wrapper.strpath, 0o777)

    argslist = ["0", "$1", "2"]
    args = argslist if expansion == "preserve" else " ".join(argslist)

    with Session() as session:
        session.config["python"] = wrapper.strpath
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug, args=args)):
            pass
        argv = backchannel.receive()

    expand(argslist)
    assert argv == [some.str] + argslist

    # The interpreter path (first runInTerminal arg) must contain the space and,
    # when shell expansion is on, be quoted so the shell keeps it as one token.
    assert captured_run_in_terminal_args
    python_arg = captured_run_in_terminal_args[0][0]
    log.info("Captured python arg: {0}", python_arg)
    assert "python with space" in python_arg
    if expansion == "expand":
        assert python_arg.startswith('"') or python_arg.startswith("'")


@pytest.mark.parametrize("run", runners.all_launch_terminal)
@pytest.mark.parametrize("expansion", ["preserve", "expand"])
def test_debuggee_filename_with_space(tmpdir, run, expansion):
    """A debuggee filename containing a space must be quoted in runInTerminal so
    the shell does not split it (upstream debugpy #1982)."""

    script_dir = tmpdir / "test dir"
    script_dir.mkdir()
    script_file = script_dir / "script with space.py"
    script_file.write(
        "import sys\n"
        "import debuggee\n"
        "from debuggee import backchannel\n"
        "debuggee.setup()\n"
        "backchannel.send(sys.argv)\n"
    )

    captured_request_args = []

    class Session(debug.Session):
        def _process_request(self, request):
            if request.command == "runInTerminal":
                captured_request_args.append(
                    list(request.arguments.get("args", []))
                )
            return super()._process_request(request)

    argslist = ["arg1", "arg2"]
    args = argslist if expansion == "preserve" else " ".join(argslist)

    with Session() as session:
        backchannel = session.open_backchannel()
        with run(session, targets.Program(script_file, args=args)):
            pass
        argv = backchannel.receive()

    assert argv == [some.str] + argslist

    # The raw runInTerminal request must carry the script path as a single arg.
    assert captured_request_args
    terminal_args = captured_request_args[0]
    log.info("Captured runInTerminal args: {0}", terminal_args)
    matching = [a for a in terminal_args if "script with space.py" in a]
    assert matching, f"script path missing from runInTerminal args: {terminal_args}"
    if expansion == "expand":
        # With shell expansion, the script path arg must be quoted as one token.
        script_arg = matching[0]
        assert script_arg.startswith('"') or script_arg.startswith("'")


