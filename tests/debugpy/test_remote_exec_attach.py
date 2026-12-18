# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Tests for sys.remote_exec based attach-to-PID (CPython 3.14+).

sys.remote_exec provides a safe, cross-platform mechanism for attaching
to a running Python process. On older versions (3.12-3.13), native
injection (gdb/lldb/DLL) is used as a fallback.
"""

import os
from pathlib import Path
import subprocess
import sys
import venv

import debugpy
import pytest

from debugpy.common import log, messaging
from tests import debug, timeline
from tests.debug import targets
from tests.patterns import some


# Skip conditions
requires_remote_exec = pytest.mark.skipif(
    not hasattr(sys, "remote_exec"),
    reason="sys.remote_exec not available (requires Python 3.14+)",
)

requires_unattended_remote_exec = pytest.mark.skipif(
    sys.platform == "darwin",
    reason="macOS remote execution requires interactive elevation",
)


@requires_remote_exec
@requires_unattended_remote_exec
@pytest.mark.parametrize("target", targets.all_named)
def test_attach_pid_remote_exec_cleanup_with_raised_exceptions(pyfile, target):
    @pyfile
    def code_to_debug():
        import os
        import sys

        import debuggee
        import debugpy
        from debuggee import backchannel

        bootstrap_paths = []

        def audit(event, args):
            if event == "cpython.remote_debugger_script":
                bootstrap_paths.append(args[0])

        sys.addaudithook(audit)
        original_connect = debugpy.connect

        def connect_and_wait(*args, **kwargs):
            result = original_connect(*args, **kwargs)
            # Complete configuration before bootstrap cleanup, without a delay.
            debugpy.wait_for_client()
            return result

        debugpy.connect = connect_and_wait
        debuggee.setup()
        backchannel.send(
            {
                "paths": bootstrap_paths,
                "remaining": [os.path.exists(path) for path in bootstrap_paths],
            }
        )
        try:
            raise NameError("user-code NameError")  # @user_nameerror
        except NameError:
            pass

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with session.attach_pid(target(code_to_debug), wait=True):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        stop = session.wait_for_stop(
            "exception",
            expected_text=some.str.matching(r".*NameError"),
            expected_frames=[some.dap.frame(code_to_debug, "user_nameerror")],
        )
        cleanup = backchannel.receive()
        assert len(cleanup["paths"]) == 1
        assert cleanup["remaining"] == [False]
        info = session.request("exceptionInfo", {"threadId": stop.thread_id})
        assert info["exceptionId"].endswith("NameError")
        assert info["description"] == "user-code NameError"
        session.request_continue()


@requires_remote_exec
@requires_unattended_remote_exec
def test_attach_pid_uses_remote_exec(pyfile, target):
    """Verify that attach-by-PID uses sys.remote_exec on Python 3.14+.

    This test validates that the modern attach path is being used by checking
    for the "Using sys.remote_exec" output message from the adapter.
    """

    @pyfile
    def code_to_debug():
        import debuggee
        import time

        debuggee.setup()

        def do_something(i):
            time.sleep(0.1)
            proceed = True
            print(i)  # @bp
            return proceed

        for i in range(100):
            if not do_something(i):
                break

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        session.captured_output = set()  # Don't capture debuggee output
        session.expected_exit_code = None

        with session.attach_pid(target(code_to_debug), wait=False):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )

        # Check that the remote_exec path was used by looking for the output message.
        # The adapter emits this status line via on_output("console", ...), so it
        # arrives as a DAP output event with category "console" (not "stdout", which
        # is reserved for the debuggee's own process output).
        output_events = session.timeline.all_occurrences_of(
            timeline.Event(
                "output",
                some.dict.containing(
                    {
                        "category": "console",
                        "output": some.str.containing("Using sys.remote_exec"),
                    }
                ),
            ),
        )
        assert len(output_events) >= 1, (
            "Expected 'Using sys.remote_exec' output message from adapter. "
            "This indicates sys.remote_exec attach path was not used."
        )

        # Set proceed = False in the frame we're already stopped in so the loop
        # breaks, then clear breakpoints and continue to let the process finish.
        # (The process is already paused at the breakpoint above; calling
        # wait_for_stop() again here would hang forever, since no further stop
        # can occur without an intervening continue.)
        session.set_breakpoints(code_to_debug, [])
        session.request(
            "setExpression",
            {
                "frameId": stop.frame_id,
                "expression": "proceed",
                "value": "False",
            },
        )
        session.request_continue()


@requires_remote_exec
@requires_unattended_remote_exec
def test_attach_pid_remote_exec_breakpoint_hit(pyfile, target):
    """Verify that breakpoints work correctly with sys.remote_exec attach.

    This is a basic functional test to ensure the debug session works
    properly after attaching via sys.remote_exec.
    """

    @pyfile
    def code_to_debug():
        import debuggee
        import time

        debuggee.setup()

        x = 0
        for i in range(50):
            x += i  # @bp1
            time.sleep(0.05)

        y = x * 2  # @bp2
        print(f"Result: {y}")

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        session.captured_output = set()
        session.expected_exit_code = None

        with session.attach_pid(target(code_to_debug), wait=False):
            session.set_breakpoints(code_to_debug, ["bp1"])

        # First stop at bp1
        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "bp1")]
        )

        # Verify we can inspect variables
        scopes = session.request("scopes", {"frameId": stop.frame_id})
        assert len(scopes["scopes"]) > 0

        # Change breakpoint to bp2 and continue
        session.set_breakpoints(code_to_debug, ["bp2"])
        session.request_continue()

        # Should stop at bp2
        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "bp2")]
        )

        # Verify x has accumulated value
        (x,) = session.get_variables("x", frame_id=stop.frame_id)
        assert x["value"] == "1225"

        session.set_breakpoints(code_to_debug, [])
        session.request_continue()


@requires_remote_exec
@requires_unattended_remote_exec
@pytest.mark.parametrize("entry_point", ["adapter", "cli", "cli-listen"])
@pytest.mark.parametrize(
    "pid_kind",
    [
        "interpreter",
        pytest.param(
            "launcher",
            marks=pytest.mark.skipif(
                sys.platform != "win32", reason="Windows virtual-environment launcher"
            ),
        ),
    ],
)
def test_attach_pid_remote_exec_stepping(
    pyfile, target, tmp_path, entry_point, pid_kind
):
    """Exercise both attach entry points through stepping and a live disconnect."""
    _attach_pid_stepping(pyfile, target, tmp_path, entry_point, pid_kind)


@requires_remote_exec
@requires_unattended_remote_exec
@pytest.mark.parametrize("entry_point", ["adapter", "cli", "cli-listen"])
def test_attach_pid_withdraws_held_remote_before_native_recovery(
    pyfile, target, tmp_path, entry_point
):
    _attach_pid_stepping(
        pyfile,
        target,
        tmp_path,
        entry_point,
        "interpreter",
        delay_remote=True,
    )


@requires_remote_exec
@requires_unattended_remote_exec
@pytest.mark.parametrize("entry_point", ["adapter", "cli"])
@pytest.mark.parametrize(
    "disabled_side,control",
    [("caller", "env"), ("caller", "xoption"),
     ("target", "env"), ("target", "xoption"), ("both", "env")],
)
@pytest.mark.parametrize("force_native", [False, True])
def test_attach_pid_remote_debug_disabled(
    pyfile, target, tmp_path, entry_point, disabled_side, control, force_native
):
    _attach_pid_stepping(
        pyfile, target, tmp_path, entry_point, "interpreter",
        disabled_side, control, force_native,
    )


def _attach_pid_stepping(
    pyfile,
    target,
    tmp_path,
    entry_point,
    pid_kind,
    disabled_side=None,
    control=None,
    force_native=False,
    delay_remote=False,
    attach_owner=None,
    backchannel_timeout=None,
    session_observer=None,
):

    @pyfile
    def code_to_debug():
        import os
        import sys

        import debuggee
        from debuggee import backchannel

        bootstrap_paths = []
        counts = {"_reserve_pid_attach": 0, "_settrace": 0, "_pid_attach_accepted": 0}
        held = os.environ.get("TEST_PID_ATTACH_HOLD_REMOTE") == "1"
        if held:
            import _thread

            count_lock = _thread.allocate_lock()
            sys.monitoring.use_tool_id(3, "PID attach initialization proof")

            def count_start(code, offset):
                if code.co_name in counts and code.co_filename.replace(
                    "\\", "/"
                ).endswith("/debugpy/server/api.py"):
                    with count_lock:
                        counts[code.co_name] += 1

            sys.monitoring.register_callback(
                3, sys.monitoring.events.PY_START, count_start
            )
            sys.monitoring.set_events(3, sys.monitoring.events.PY_START)

        def audit(event, args):
            if event == "cpython.remote_debugger_script":
                bootstrap_paths.append(args[0])
                if held:
                    backchannel.send("remote bootstrap held before claim")
                    assert backchannel.receive() == "release remote bootstrap"

        # CPython suspends tracing inside audit hooks unless they opt in, which
        # would hide the PY_START counts the held variant asserts on.
        audit.__cantrace__ = held
        sys.addaudithook(audit)
        backchannel.send(
            {
                "pid": os.getpid(),
                "remote_enabled": sys.is_remote_debug_enabled(),
                "gil_enabled": getattr(sys, "_is_gil_enabled", lambda: True)(),
            }
        )
        debuggee.setup()

        import debugpy
        from debugpy.server import api
        from debugpy.server.tracing.tracer import tracer

        if held:
            sys.monitoring.set_events(3, 0)
            sys.monitoring.register_callback(3, sys.monitoring.events.PY_START, None)
            sys.monitoring.free_tool_id(3)
        backchannel.send(
            {
                "paths": bootstrap_paths,
                "remaining": [os.path.exists(path) for path in bootstrap_paths],
                "package": debugpy.__file__,
                "engine": type(tracer._engine).__name__,
                "gil_enabled": getattr(sys, "_is_gil_enabled", lambda: True)(),
                "attach": api._pid_attach_context["candidate"],
                "initializations": counts if held else None,
            }
        )

        def helper(n):
            return n * 2  # @helper

        x = 10
        y = helper(x)  # @call
        z = y + 1  # @after
        print(f"z = {z}")  # @print

        backchannel.send({"z": z, "connected": debugpy.is_client_connected()})
        backchannel.receive()

    executable = sys.executable
    if pid_kind == "launcher":
        launcher_venv = tmp_path / "target venv"
        venv.EnvBuilder(with_pip=False).create(launcher_venv)
        executable = str(launcher_venv / "Scripts" / "python.exe")
    script_dir = tmp_path / "bootstrap's directory \u2603"
    script_dir.mkdir()
    attach_env = os.environ.copy()
    attach_env.update(TMPDIR=str(script_dir), TEMP=str(script_dir), TMP=str(script_dir))
    attach_env.pop("DEBUGPY_USE_INJECTION", None)
    attach_env.pop("PYTHON_DISABLE_REMOTE_DEBUG", None)
    caller_disabled = disabled_side in ("caller", "both")
    target_disabled = disabled_side in ("target", "both")
    if caller_disabled and control == "env":
        attach_env["PYTHON_DISABLE_REMOTE_DEBUG"] = "1"
    if force_native:
        attach_env["DEBUGPY_USE_INJECTION"] = "1"
    caller_args = ["-X", "disable-remote-debug"] if (
        caller_disabled and control == "xoption"
    ) else []
    cli_output = []

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        session.captured_output = set()
        session.exit_code_unavailable = (
            "PID attach does not own the Python entry point."
        )
        if session_observer is not None:
            session_observer(session)
        if pid_kind == "launcher":
            session.spawn_debuggee.env.prepend_to(
                "PYTHONPATH", os.path.dirname(os.path.dirname(debugpy.__file__))
            )
        backchannel = session.open_backchannel(timeout=backchannel_timeout)
        if delay_remote:
            session.spawn_debuggee.env["TEST_PID_ATTACH_HOLD_REMOTE"] = "1"
        debug_target = target(code_to_debug)
        debug_target.configure(session)
        target_args = debug_target.cli(session.spawn_debuggee.env)
        if target_disabled:
            if control == "env":
                session.spawn_debuggee.env["PYTHON_DISABLE_REMOTE_DEBUG"] = "1"
            else:
                target_args = ["-X", "disable-remote-debug", *target_args]
        session.spawn_debuggee(
            target_args,
            cwd=str(tmp_path),
            exe=executable,
            setup="""
from debuggee import scratchpad
import time

while "_attach_pid" not in scratchpad:
    time.sleep(0.01)
""",
        )
        identity = backchannel.receive()
        interpreter_pid = identity["pid"]
        assert identity["remote_enabled"] is (not target_disabled)
        pid = interpreter_pid if pid_kind == "interpreter" else session.debuggee.pid
        if pid_kind == "launcher":
            assert pid != interpreter_pid, (
                "Expected a launcher with an interpreter child"
            )

        def attach_cli(mode, address):
            if attach_owner is not None:
                return attach_owner(pid, mode, address)
            result = subprocess.run(
                [
                    sys.executable,
                    *caller_args,
                    "-Xfrozen_modules=off",
                    "-m",
                    "debugpy",
                    "--log-to-stderr",
                    "--" + mode,
                    address,
                    "--pid",
                    str(pid),
                ],
                cwd=str(tmp_path),
                env=attach_env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            log.info("PID attach CLI result: {0!r}", result)
            cli_output.append(result.stdout + result.stderr)
            assert result.returncode == 0, result.stdout + result.stderr

        if entry_point == "adapter":
            session.config["processId"] = pid
            session.spawn_adapter.env.update(attach_env)
            if caller_args:
                original_command = session._make_python_cmdline
                session._make_python_cmdline = lambda exe, *args: original_command(
                    exe, *caller_args, *args
                )
        elif entry_point == "cli":
            session.config["listen"] = {"host": "127.0.0.1", "port": 0}

            def on_waiting(occ):
                address = f"{occ.body['host']}:{occ.body['port']}"
                attach_cli("connect", address)

            session.timeline.when(timeline.Event("debugpyWaitingForServer"), on_waiting)
        else:
            # The foreground CLI must finish before this test connects an editor.
            attach_cli("listen", "127.0.0.1:0")
            host, port = session.wait_for_adapter_socket()
            session.config["connect"] = {"host": host, "port": port}
            session.expect_server_socket()
            session.connect_to_adapter((host, port))

        if entry_point != "cli-listen":
            session.spawn_adapter()
        if entry_point == "adapter":
            session.expect_server_socket()
        with session.request_attach():
            session.set_breakpoints(code_to_debug, ["call"])
        if delay_remote:
            assert backchannel.receive() == "remote bootstrap held before claim"
            backchannel.send("release remote bootstrap")
        session.scratchpad["_attach_pid"] = True

        bootstrap = backchannel.receive()
        if disabled_side is None:
            assert len(bootstrap["paths"]) == 1
            assert Path(bootstrap["paths"][0]).parent == script_dir
            assert bootstrap["remaining"] == [False]
        else:
            assert bootstrap["paths"] == []
            events = session.timeline.all_occurrences_of(
                timeline.Event("output", some.dict.containing({"category": "console"}))
            )
            diagnostics = (
                "\n".join(occ.body["output"] for occ in events)
                if entry_point == "adapter" else "\n".join(cli_output)
            )
            if force_native:
                assert "Native injection selected by DEBUGPY_USE_INJECTION=1" in diagnostics
            else:
                side = "calling" if caller_disabled else "target"
                assert f"disabled in the {side} interpreter" in diagnostics
                assert "Native fallback remains permitted" in diagnostics
                if not caller_disabled:
                    assert "does not distinguish runtime configuration" in diagnostics
        assert os.path.samefile(bootstrap["package"], debugpy.__file__)
        assert bootstrap["gil_enabled"] == identity["gil_enabled"]
        if delay_remote:
            assert bootstrap["attach"]["backend"] == "native"
            assert bootstrap["attach"]["generation"] == 1
            assert bootstrap["initializations"] == {
                "_reserve_pid_attach": 1,
                "_settrace": 1,
                "_pid_attach_accepted": 1,
            }
        expected_engine = (
            "SettraceEngine"
            if os.environ.get("DEBUGPY_USE_SETTRACE", "").strip() == "1"
            else "MonitoringEngine"
        )
        assert bootstrap["engine"] == expected_engine

        # Stop at the call to helper
        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "call")]
        )
        (x,) = session.get_variables("x", frame_id=stop.frame_id)
        assert x["value"] == "10"

        # Step into helper
        session.request("stepIn", {"threadId": stop.thread_id}, freeze=False)
        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "helper")]
        )
        (n,) = session.get_variables("n", frame_id=stop.frame_id)
        assert n["value"] == "10"

        # Step out of helper. Execution returns to the caller and stops at the
        # next line *after* the call (@after) -- CPython does not re-emit a line
        # event for the call line itself once the callee has returned.
        session.request("stepOut", {"threadId": stop.thread_id}, freeze=False)
        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "after")]
        )
        (y,) = session.get_variables("y", frame_id=stop.frame_id)
        assert y["value"] == "20"

        # Step over to the next line
        session.request("next", {"threadId": stop.thread_id}, freeze=False)
        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "print")]
        )
        (z,) = session.get_variables("z", frame_id=stop.frame_id)
        assert z["value"] == "21"

        session.request("disconnect", {"terminateDebuggee": False})
        session.wait_for_terminated()
        # Retire the completed session without sending another disconnect.
        session.disconnect(force=True)
        assert session.channel is None, "Live disconnect must complete Session cleanup"
        assert backchannel.receive() == {"z": 21, "connected": False}
        backchannel.send("exit")


@pytest.mark.skipif(
    hasattr(sys, "remote_exec"),
    reason="This test is for platforms where remote_exec is NOT used",
)
@pytest.mark.skipif(
    not sys.platform.startswith("linux") and sys.platform != "win32",
    reason="Legacy injection requires Linux (gdb) or Windows (DLL)",
)
def test_attach_pid_legacy_fallback(pyfile, target):
    """Verify that attach-by-PID falls back to native injection when remote_exec unavailable.

    This test runs on Linux or Windows with Python < 3.14 (before sys.remote_exec
    was available).
    """
    @pyfile
    def code_to_debug():
        import debuggee
        import time

        debuggee.setup()

        for i in range(100):
            time.sleep(0.1)
            print(i)  # @bp

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        session.captured_output = set()
        session.expected_exit_code = None

        with session.attach_pid(target(code_to_debug), wait=False):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop(expected_frames=[some.dap.frame(code_to_debug, "bp")])

        # Check that remote_exec was NOT used (legacy path)
        output_events = session.timeline.all_occurrences_of(
            timeline.Event(
                "output",
                some.dict.containing({
                    "category": "stdout",
                    "output": some.str.containing("Using sys.remote_exec"),
                }),
            ),
        )
        assert len(output_events) == 0, (
            "Did not expect 'Using sys.remote_exec' message on Python < 3.14. "
            "Legacy injection path should be used."
        )

        session.set_breakpoints(code_to_debug, [])
        session.request_continue()


def _make_poison_tool(directory, name):
    script = directory / name
    script.write_text(
        f"#!/bin/sh\necho 'unexpected {name} invocation' >&2\nexit 99\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="Linux-specific external LLDB PID attach test",
)
@pytest.mark.parametrize(
    "entry_point",
    # Leave room for setup and cleanup beyond the adapter's 150-second attach budget.
    [pytest.param("adapter", marks=pytest.mark.timeout(300)), "cli"],
)
def test_attach_pid_linux_lldb_breakpoint(pyfile, target, tmp_path, entry_point):
    """Verify Linux native PID attach and source breakpoint via LLDB without GDB."""
    import shutil

    lldb_real = shutil.which("lldb")
    if lldb_real is None:
        pytest.skip("lldb is not installed on PATH")

    lldb_only_bin = tmp_path / f"lldb_only_{entry_point}"
    lldb_only_bin.mkdir()
    os.symlink(os.path.realpath(lldb_real), lldb_only_bin / "lldb")
    assert shutil.which("gdb", path=str(lldb_only_bin)) is None
    assert shutil.which("lldb", path=str(lldb_only_bin)) is not None

    @pyfile
    def code_to_debug():
        import debuggee
        import time

        debuggee.setup()

        proceed = True
        i = 0
        while proceed and i < 200:
            time.sleep(0.05)
            i += 1  # @bp

    if entry_point == "adapter":
        with debug.Session() as session:
            session.config["redirectOutput"] = True
            session.config["linuxAttachPreferLldb"] = True
            session.captured_output = set()
            session.expected_exit_code = None
            session.spawn_adapter.env["DEBUGPY_USE_INJECTION"] = "1"
            # Collect LLDB phase timings for the adapter attach flake (#563).
            session.spawn_adapter.env["DEBUGPY_ATTACH_BY_PID_DEBUG_INFO"] = "1"
            # Allow for slow LLDB startup on CI without changing the product default.
            session.spawn_adapter.env["DEBUGPY_PROCESS_SPAWN_TIMEOUT"] = "150"
            session.spawn_adapter.env["PATH"] = str(lldb_only_bin)

            try:
                # Start the bounded loop only after attach and breakpoint setup.
                with session.attach_pid(target(code_to_debug), wait=True):
                    session.set_breakpoints(code_to_debug, ["bp"])
            except messaging.MessageHandlingError:
                # Observe the owned child without reaping it before Session cleanup.
                pid = session.debuggee.pid
                try:
                    status = os.waitid(
                        os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT
                    )
                except OSError as exc:
                    log.info(
                        "LLDB target PID {0} exit status unavailable: {1}", pid, exc
                    )
                else:
                    if status is None:
                        log.info("LLDB target PID {0} has no pending exit status.", pid)
                    elif status.si_code == os.CLD_EXITED:
                        log.info(
                            "LLDB target PID {0} exited with code {1}.",
                            pid,
                            status.si_status,
                        )
                    else:
                        log.info(
                            "LLDB target PID {0} exited by signal {1}.",
                            pid,
                            status.si_status,
                        )
                raise

            stop = session.wait_for_stop(
                expected_frames=[some.dap.frame(code_to_debug, "bp")]
            )
            session.set_breakpoints(code_to_debug, [])
            session.request(
                "setExpression",
                {"frameId": stop.frame_id, "expression": "proceed", "value": "False"},
            )
            session.request_continue()
    else:
        with debug.Session() as session:
            session.config["redirectOutput"] = True
            session.captured_output = set()
            session.exit_code_unavailable = (
                "PID injection does not own the Python entry point."
            )
            session.config["listen"] = {"host": "127.0.0.1", "port": 0}
            debug_target = target(code_to_debug)
            debug_target.configure(session)
            target_args = debug_target.cli(session.spawn_debuggee.env)
            session.spawn_debuggee(target_args, cwd=str(tmp_path))

            def run_cli_attach(occ):
                cli_env = os.environ.copy()
                cli_env["DEBUGPY_USE_INJECTION"] = "1"
                cli_env["PATH"] = str(lldb_only_bin)
                result = subprocess.run(
                    [
                        sys.executable,
                        "-Xfrozen_modules=off",
                        "-m",
                        "debugpy",
                        "--connect",
                        f"{occ.body['host']}:{occ.body['port']}",
                        "--linux-attach-prefer-lldb",
                        "--pid",
                        str(session.debuggee.pid),
                    ],
                    env=cli_env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                assert result.returncode == 0, result.stdout + result.stderr

            session.timeline.when(
                timeline.Event("debugpyWaitingForServer"), run_cli_attach
            )
            session.spawn_adapter()
            with session.request_attach():
                session.set_breakpoints(code_to_debug, ["bp"])

            stop = session.wait_for_stop(
                expected_frames=[some.dap.frame(code_to_debug, "bp")]
            )
            session.set_breakpoints(code_to_debug, [])
            session.request(
                "setExpression",
                {"frameId": stop.frame_id, "expression": "proceed", "value": "False"},
            )
            session.request_continue()


@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="Linux-specific GDB default and missing-LLDB diagnostic test",
)
@pytest.mark.parametrize("prefer_lldb", [False, True])
def test_attach_pid_linux_default_gdb_and_missing_lldb_diagnostic(
    pyfile, target, tmp_path, prefer_lldb
):
    """Verify ordinary GDB selection and the missing-LLDB diagnostic fallback."""
    import shutil

    gdb_real = shutil.which("gdb")
    if gdb_real is None:
        pytest.skip("gdb is not installed on PATH")

    tool_bin = tmp_path / f"gdb_bin_{prefer_lldb}"
    tool_bin.mkdir()
    os.symlink(os.path.realpath(gdb_real), tool_bin / "gdb")
    if not prefer_lldb:
        # Prove ordinary selection never invokes lldb even if present on PATH.
        _make_poison_tool(tool_bin, "lldb")
    else:
        assert shutil.which("lldb", path=str(tool_bin)) is None

    @pyfile
    def code_to_debug():
        import debuggee
        import time

        debuggee.setup()

        proceed = True
        i = 0
        while proceed and i < 200:
            time.sleep(0.05)
            i += 1  # @bp

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        if prefer_lldb:
            session.config["linuxAttachPreferLldb"] = True
        session.captured_output = set()
        session.expected_exit_code = None
        session.spawn_adapter.env["DEBUGPY_USE_INJECTION"] = "1"
        session.spawn_adapter.env["PATH"] = str(tool_bin)

        with session.attach_pid(target(code_to_debug), wait=False):
            session.set_breakpoints(code_to_debug, ["bp"])

        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )
        fallback_events = session.timeline.all_occurrences_of(
            timeline.Event(
                "output",
                some.dict.containing(
                    {
                        "category": "console",
                        "output": some.str.containing(
                            "--linux-attach-prefer-lldb was requested, but 'lldb' was not found"
                        ),
                    }
                ),
            )
        )
        assert bool(fallback_events) is prefer_lldb

        session.set_breakpoints(code_to_debug, [])
        session.request(
            "setExpression",
            {"frameId": stop.frame_id, "expression": "proceed", "value": "False"},
        )
        session.request_continue()


@requires_remote_exec
@requires_unattended_remote_exec
def test_attach_pid_remote_exec_preserved_with_linux_prefer_lldb(
    pyfile, target, tmp_path
):
    """Verify linuxAttachPreferLldb does not bypass PEP 768 sys.remote_exec."""
    poison_bin = tmp_path / "poison_debuggers"
    poison_bin.mkdir()
    if sys.platform != "win32":
        _make_poison_tool(poison_bin, "lldb")
        _make_poison_tool(poison_bin, "gdb")

    @pyfile
    def code_to_debug():
        import debuggee
        import time

        debuggee.setup()

        proceed = True
        i = 0
        while proceed and i < 200:
            time.sleep(0.05)
            i += 1  # @bp

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        session.config["linuxAttachPreferLldb"] = True
        session.captured_output = set()
        session.expected_exit_code = None
        if sys.platform != "win32":
            session.spawn_adapter.env["PATH"] = (
                str(poison_bin) + os.pathsep + os.environ.get("PATH", "")
            )

        with session.attach_pid(target(code_to_debug), wait=False):
            session.set_breakpoints(code_to_debug, ["bp"])

        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )
        output_events = session.timeline.all_occurrences_of(
            timeline.Event(
                "output",
                some.dict.containing(
                    {
                        "category": "console",
                        "output": some.str.containing("Using sys.remote_exec"),
                    }
                ),
            )
        )
        assert len(output_events) >= 1

        session.set_breakpoints(code_to_debug, [])
        session.request(
            "setExpression",
            {"frameId": stop.frame_id, "expression": "proceed", "value": "False"},
        )
        session.request_continue()


# macOS-specific tests for osascript privilege elevation
requires_macos = pytest.mark.skipif(
    sys.platform != "darwin",
    reason="macOS-specific test",
)


@requires_remote_exec
@requires_macos
@pytest.mark.manual
def test_attach_pid_macos_osascript_elevation(pyfile, target):
    """Verify that attach-by-PID works on macOS with osascript privilege elevation.

    This test requires user interaction (entering a password in the macOS
    administrator privileges dialog). It is excluded from CI runs via the
    'manual' marker. Run it explicitly with:
        pytest -m manual -k test_attach_pid_macos_osascript_elevation
    """
    @pyfile
    def code_to_debug():
        import debuggee
        import time

        debuggee.setup()

        x = 0
        for i in range(100):
            x += i  # @bp
            time.sleep(0.1)
        print(f"Result: {x}")

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        session.captured_output = set()
        session.expected_exit_code = None

        with session.attach_pid(target(code_to_debug), wait=False):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop(expected_frames=[some.dap.frame(code_to_debug, "bp")])

        # Check that the remote_exec path was used (via osascript)
        output_events = session.timeline.all_occurrences_of(
            timeline.Event(
                "output",
                some.dict.containing({
                    "category": "stdout",
                    "output": some.str.containing("Using sys.remote_exec"),
                }),
            ),
        )
        assert len(output_events) >= 1, (
            "Expected 'Using sys.remote_exec' output message. "
            "sys.remote_exec path should be used on macOS with osascript elevation."
        )

        # Verify attach worked by checking variables
        session.request(
            "evaluate",
            {"expression": "x", "frameId": session.wait_for_stop().frame_id},
        )

        session.set_breakpoints(code_to_debug, [])
        session.request_continue()


_MACOS_WRONG_IDENTITY_HOOK = r"""
import builtins
import sys

_original_import = builtins.__import__

def _import(name, globals=None, locals=None, fromlist=(), level=0):
    module = _original_import(name, globals, locals, fromlist, level)
    if name == "debugpy.server.injection" and "inject_code" in (fromlist or ()):
        caller = sys._getframe(1)
        if caller.f_code.co_name != "_execute" or not caller.f_code.co_filename.endswith("_attach_pid_worker.py"):
            raise RuntimeError("identity fault must activate after real worker preflight")
        builtins.__import__ = _original_import
        native = sys.modules["debugpy.server.injection.inject"]
        original_mac = native._inject_mac

        def wrong_identity(
            pid, code, verbose, expected_identity=None, deadline=None, cancel_event=None, **kwargs
        ):
            wrong = [expected_identity[0], expected_identity[1] + ":acceptance-mismatch"]
            return original_mac(
                pid, code, verbose, wrong, deadline, cancel_event, **kwargs
            )

        native._inject_mac = wrong_identity
    return module

builtins.__import__ = _import
"""


def _macos_sudo_acceptance_prerequisites():
    from debugpy.server.injection import inject

    def unavailable(reason):
        message = (
            "macOS PID native acceptance requires unprivileged pytest, passwordless "
            "sudo, Apple LLDB, and matching built dylibs: " + reason
        )
        if (
            os.getenv("CI", "").lower() in ("true", "1")
            or os.getenv("GITHUB_ACTIONS") == "true"
        ):
            pytest.fail(message, pytrace=False)
        pytest.skip(message)

    if os.geteuid() == 0:
        unavailable("run pytest as the normal runner; only owned helpers elevate")
    if (
        not hasattr(sys, "remote_exec")
        or not getattr(sys, "is_remote_debug_enabled", lambda: False)()
    ):
        unavailable("enable CPython remote execution for this scheduling regression")
    try:
        inject._get_native_library()
        for command in (
            ["/usr/bin/sudo", "-n", "--", "/usr/bin/id", "-u"],
            ["/usr/bin/sudo", "-n", "--", "/usr/bin/xcrun", "--find", "lldb"],
        ):
            result = subprocess.run(
                command, stdin=subprocess.DEVNULL, capture_output=True, timeout=10
            )
            if result.returncode or (
                command[-1] == "-u" and result.stdout.strip() != b"0"
            ):
                unavailable(
                    "sudo -n id -u / sudo -n xcrun --find lldb failed; exit="
                    + str(result.returncode)
                )
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        unavailable("verify sudo -n, xcode-select, and injection/posix/build_mac.sh")


class _MacSudoHelpers:
    """Retain the production worker owners and real sudo launchers for one test."""

    def __init__(self, directory, outcome):
        import threading

        self.directory = directory
        self.outcome = outcome
        self.owners, self.launchers, self.deadlines = [], [], []
        self.scheduled, self.finished = threading.Event(), threading.Event()
        self.progress, self.cancelled_claim = threading.Event(), threading.Event()
        hook_dir = directory / "helper-site"
        hook_dir.mkdir()
        (hook_dir / "sitecustomize.py").write_text(
            _MACOS_WRONG_IDENTITY_HOOK, encoding="utf-8"
        )
        self.pythonpath = os.pathsep.join(
            filter(None, (str(hook_dir), os.getenv("PYTHONPATH", "")))
        )
        self.session = None
        self.failure = None

    def observe_session(self, session):
        import psutil

        self.session = session
        self.pre_teardown_status = "not observed"
        original_kill = psutil.Popen.kill
        helpers = self

        # Session teardown kills the debuggee on failure; record its own
        # status first so a later SIGKILL cannot masquerade as the cause.
        def kill(popen):
            if popen is getattr(session, "debuggee", None):
                helpers.pre_teardown_status = popen.poll()
            return original_kill(popen)

        self.restore_kill = lambda: setattr(psutil.Popen, "kill", original_kill)
        psutil.Popen.kill = kill

    def debuggee_status(self):
        """Owned debuggee exit status: None while running, <0 for a signal."""
        debuggee = getattr(self.session, "debuggee", None)
        if debuggee is None:
            return "not spawned"
        return {
            "before_teardown_kill": self.pre_teardown_status,
            "final": debuggee.poll(),
        }

    def diagnostics(self):
        return (
            self.summary()
            + "; debuggee exit status="
            + repr(self.debuggee_status())
            + "; original failure="
            + repr(self.failure)
        )

    def _elevate(self, descriptor, attempt):
        from debugpy.server import attach_to_pid

        slot = []
        self.deadlines.append(descriptor["deadline"])

        def launch(command):
            environment = ["PYTHONDONTWRITEBYTECODE=1"]
            if (
                self.outcome == "identity-mismatch"
                and descriptor["backend"] == "native"
            ):
                environment.append("PYTHONPATH=" + self.pythonpath)
            worker = attach_to_pid._Worker(
                descriptor,
                command=[
                    "/usr/bin/sudo",
                    "-n",
                    "--",
                    "/usr/bin/env",
                    *environment,
                    *command,
                ],
                send_descriptor=False,
            )
            slot.append(worker)
            self.launchers.append(worker)

        worker = attach_to_pid.ElevatedWorker(descriptor, attempt, launch=launch)
        # ElevatedWorker ignores callback returns; retain its actual sudo handle.
        worker.launcher = slot[0]
        return worker

    def make(self, pid, address, mode="connect"):
        from debugpy.server.attach_to_pid import Attachment

        owner = Attachment(
            pid, mode, address, timeout=60, elevate=self._elevate, force_elevation=True
        )
        self.owners.append(owner)
        handle = owner.attempt.handle

        def observe(message):
            if (
                message.get("op") == "claim"
                and message.get("backend") == "native"
                and self.outcome == "cancel"
            ):
                self.cancelled_claim.set()
                owner.cancel()  # A real native claim arrived; cancel before admission.
            accepted = handle(message)
            if (
                accepted
                and message.get("op") == "worker_result"
                and message.get("backend") == "remote_exec"
                and message["result"].get("ok")
            ):
                self.scheduled.set()
                self.progress.set()
            return accepted

        owner.attempt.handle = observe
        return owner

    def attach(self, pid, mode, address):
        import tempfile
        from unittest.mock import patch

        host, port = address.rsplit(":", 1)
        # Match the existing CLI journey's quoted/unicode bootstrap directory.
        with patch.object(
            tempfile, "tempdir", str(self.directory / "bootstrap's directory \u2603")
        ):
            owner = self.make(pid, (host, int(port)), mode)
            try:
                owner.run()
            except Exception as exc:
                self.failure = exc
                raise RuntimeError(
                    "macOS sudo/LLDB acceptance failed; verify task_for_pid/signing permissions; "
                    "no osascript prompt is used; " + self.summary()
                ) from exc
            finally:
                self.close()

    def summary(self):
        # Never echo raw helper output, CompletedProcess objects, or environment records.
        return "sudo exit codes=" + repr([w.process.poll() for w in self.launchers])

    def close(self):
        failed = False
        for owner in self.owners:
            try:
                owner.close()
            except Exception:
                failed = True
        for worker in self.launchers:
            try:
                worker.close(0 if worker.poll() else 1)
            except Exception:
                failed = True
        if failed:
            pytest.fail(
                "macOS owned helper cleanup was not confirmed; " + self.summary(),
                pytrace=False,
            )

    def assert_native_evidence(self):
        import psutil

        (owner,) = self.owners
        state = owner.attempt.snapshot()
        assert self.scheduled.is_set(), "no successful real remote scheduling result"
        assert state["workers"]["remote_exec"]["worker_result"]["ok"] is True
        assert owner.attempt.native_dispatches == 1
        assert self.deadlines == [owner.attempt.deadline, owner.attempt.deadline]
        assert owner.attempt.correlation()["generation"] == 1
        assert state["confirmed"] is (self.outcome == "success")
        if self.outcome != "success":
            assert state["admitted"] is None
        guard_rejected = any(
            line.strip()
            == "error: PID attach target identity changed after native attach"
            for worker in self.launchers
            for line in worker.output.splitlines()
        )
        assert guard_rejected is (self.outcome == "identity-mismatch")
        if self.outcome == "cancel":
            assert self.cancelled_claim.is_set()
        allowed = (0,) if self.outcome == "success" else (0, 1)
        assert all(w.process.returncode in allowed for w in self.launchers), (
            self.summary()
        )
        for record in state["workers"].values():
            assert not psutil.pid_exists(record["worker_started"]), (
                "owned fixed helper survived cleanup"
            )

    def verify_detached(self, pid):
        from debugpy.common import _pid_attach_gate as gate
        from debugpy.server.attach_to_pid import _Worker

        pre_flags, pre_status, pre_identity = gate.darwin_bsd_status(pid)
        pre_stopped = (
            pre_flags & gate.DARWIN_PROC_FLAG_TRACED
        ) == 0 and pre_status == gate.DARWIN_SSTOP
        # A second debugger cannot attach if the first still owns the Mach task.
        # This probe executes no inferior expression and performs no reinjection.
        probe = _Worker(
            {},
            command=[
                "/usr/bin/sudo",
                "-n",
                "--",
                "/usr/bin/xcrun",
                "lldb",
                "--no-lldbinit",
                "--batch",
                "-o",
                "process attach --pid " + str(pid),
                "-o",
                "process detach",
            ],
            send_descriptor=False,
        )
        self.launchers.append(probe)
        try:
            assert probe.done.wait(30), "owned detach probe did not finish"
            assert probe.process.returncode == 0, (
                "Mach task was not released after native rejection/cancel"
            )
        finally:
            # Raw `lldb -o "process detach"` can leave the XNU target in SSTOP.
            gate.resume_darwin_stopped_process(
                pid, pre_identity, pre_stopped=pre_stopped
            )


@requires_macos
@pytest.mark.skipif(
    sys.version_info < (3, 14), reason="Post-scheduling recovery requires PEP 768"
)
@pytest.mark.parametrize("outcome", ["success", "identity-mismatch", "cancel"])
def test_attach_pid_macos_sudo_native_recovery(
    pyfile, target, tmp_path, monkeypatch, outcome
):
    """Real noninteractive privilege/native mechanics, not osascript consent UI."""
    from debugpy.common import pid_attach

    _macos_sudo_acceptance_prerequisites()
    for name in (
        "DEBUGPY_USE_INJECTION",
        pid_attach.INHERITED_ACTION_ENV,
        "PYTHON_DISABLE_REMOTE_DEBUG",
    ):
        monkeypatch.delenv(name, raising=False)
    helpers = _MacSudoHelpers(tmp_path, outcome)
    try:
        if outcome == "success":
            try:
                _attach_pid_stepping(
                    pyfile,
                    target,
                    tmp_path,
                    "cli-listen",
                    "interpreter",
                    delay_remote=True,
                    attach_owner=helpers.attach,
                    backchannel_timeout=70,
                    session_observer=helpers.observe_session,
                )
            except BaseException as exc:
                if helpers.failure is None:
                    helpers.failure = exc
                pytest.fail(
                    "macOS accepted native recovery failed; " + helpers.diagnostics(),
                    pytrace=True,
                )
            finally:
                getattr(helpers, "restore_kill", lambda: None)()
            helpers.assert_native_evidence()
        else:
            try:
                _macos_rejected_native_recovery(pyfile, helpers)
            except BaseException as exc:
                if helpers.failure is None:
                    helpers.failure = exc
                pytest.fail(
                    "macOS rejected native recovery failed; " + helpers.diagnostics(),
                    pytrace=True,
                )
    finally:
        helpers.close()


def _macos_rejected_native_recovery(pyfile, helpers):
    @pyfile
    def rejected_target():
        import json
        import os
        import sys
        from debuggee import backchannel

        counts = {"_reserve_pid_attach": 0, "_settrace": 0, "_pid_attach_accepted": 0}

        def count_start(code, offset):
            if code.co_name in counts and code.co_filename.replace("\\", "/").endswith(
                "/debugpy/server/api.py"
            ):
                counts[code.co_name] += 1

        sys.monitoring.use_tool_id(3, "macOS rejected native initialization proof")
        sys.monitoring.register_callback(3, sys.monitoring.events.PY_START, count_start)
        sys.monitoring.set_events(3, sys.monitoring.events.PY_START)

        def audit(event, args):
            if event == "cpython.remote_debugger_script":
                backchannel.send("remote-held")
                assert backchannel.receive() == "release"

        sys.addaudithook(audit)
        before_gil = getattr(sys, "_is_gil_enabled", lambda: True)()
        # A raw readiness frame avoids re-entering harness logging in the audit hook.
        ready = json.dumps({"pid": os.getpid()}).encode()
        backchannel._socket.sendall(
            b"Content-Length: " + str(len(ready)).encode() + b"\r\n\r\n" + ready
        )
        assert os.read(0, 1) == b"r"
        sys.monitoring.set_events(3, 0)
        sys.monitoring.free_tool_id(3)
        backchannel.send(
            {
                "counts": counts,
                "gil_unchanged": before_gil
                == getattr(sys, "_is_gil_enabled", lambda: True)(),
            }
        )
        assert backchannel.receive() == "exit"

    with debug.Session() as session:
        session.exit_code_unavailable = (
            "Rejected PID attach never configured a DAP session."
        )
        backchannel = session.open_backchannel(timeout=70)
        session.spawn_debuggee([rejected_target])
        pid = backchannel.receive()["pid"]
        backchannel._socket.settimeout(30)
        owner = helpers.make(pid, ("127.0.0.1", 0))

        def failed(message):
            helpers.finished.set()
            helpers.progress.set()

        owner.start(failed)
        assert helpers.progress.wait(60), "no scheduling result or terminal outcome"
        assert helpers.scheduled.is_set(), (
            "real elevated remote scheduling did not succeed"
        )
        session.debuggee.stdin.write(b"r")
        session.debuggee.stdin.flush()
        assert backchannel.receive() == "remote-held"
        assert helpers.finished.wait(60), "negative native outcome did not finish"
        with pytest.raises(RuntimeError):
            owner.wait()
        helpers.close()
        helpers.assert_native_evidence()
        helpers.verify_detached(pid)
        backchannel.send("release")
        state = backchannel.receive()
        assert state == {
            "counts": {
                "_reserve_pid_attach": 0,
                "_settrace": 0,
                "_pid_attach_accepted": 0,
            },
            "gil_unchanged": True,
        }
        backchannel.send("exit")
        # No adapter or DAP channel exists for a rejected attach, so no
        # "terminated" event can arrive. Prove a clean debuggee exit directly
        # and skip only the DAP teardown wait; process cleanup still runs.
        assert session.debuggee.wait(timeout=30) == 0
        assert session.adapter is None and session.channel is None
        session.expected_exit_code = None
