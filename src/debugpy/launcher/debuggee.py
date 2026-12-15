# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import atexit
import ctypes
import errno
import os
import signal
import struct
import subprocess
import sys
import threading
from typing import Any, Callable

from debugpy import launcher
from debugpy.common import log, messaging, util
from debugpy.launcher import output

if sys.platform == "win32":
    from debugpy.launcher import winapi


_TERMINAL_HANDOFF = struct.Struct("ii")

process: subprocess.Popen[Any] | None = None
"""subprocess.Popen instance for the debuggee process."""

job_handle = None
"""On Windows, the handle for the job object to which the debuggee is assigned."""

wait_on_exit_predicates: list[Callable[[int], bool]] = []
"""List of functions that determine whether to pause after debuggee process exits.

Every function is invoked with exit code as the argument. If any of the functions
returns True, the launcher pauses and waits for user input before exiting.
"""


def describe():
    assert process is not None, "Debuggee process not spawned yet"
    return f"Debuggee[PID={process.pid}]"


def spawn(process_name, cmdline, env, redirect_output, *, clear_external_console=False):
    log_env = env.copy()
    for name in ("DEBUGPY_SUBPROCESS_TOKEN", "DEBUGPY_EXTRA_ARGV"):
        if name in log_env:
            log_env[name] = "<redacted>"
    log.info(
        "Spawning debuggee process:\n\n"
        "Command line: {0!r}\n\n"
        "Environment variables: {1!r}\n\n",
        util.redact_argv_tokens(cmdline),
        log_env,
    )

    close_fds: set[int] = set()
    stdout_r: int | None = None
    stderr_r: int | None = None
    handoff_pipe: tuple[int, int] | None = None
    handoff: tuple[int, int] | None = None
    try:
        if redirect_output:
            # subprocess.PIPE behavior can vary substantially depending on Python version
            # and platform; using our own pipes keeps it simple, predictable, and fast.
            stdout_r, stdout_w = os.pipe()
            stderr_r, stderr_w = os.pipe()
            close_fds |= {stdout_r, stdout_w, stderr_r, stderr_w}
            kwargs: dict[str, Any] = dict(stdout=stdout_w, stderr=stderr_w)
        else:
            kwargs = {}

        if sys.platform != "win32":
            try:
                handoff_pipe = os.pipe()
            except OSError:
                log.swallow_exception("Couldn't create terminal handoff pipe")
            else:
                close_fds.update(handoff_pipe)
                kwargs["pass_fds"] = (handoff_pipe[1],)

            def preexec_fn():
                # Start the debuggee in a new process group, so that the launcher can
                # kill the entire process tree later.
                try:
                    os.setpgrp()
                except OSError:
                    log.swallow_exception(
                        "Failed to create process group", level="info"
                    )
                else:
                    if handoff_pipe is not None:
                        _give_terminal_to_debuggee(handoff_pipe[1])
                finally:
                    if handoff_pipe is not None:
                        os.close(handoff_pipe[1])

            kwargs.update(preexec_fn=preexec_fn)

        spawn_error = None
        try:
            global process
            process = subprocess.Popen(cmdline, env=env, bufsize=0, **kwargs)
        except Exception as exc:
            spawn_error = exc

        if handoff_pipe is not None:
            read_fd, write_fd = handoff_pipe
            close_fds.remove(write_fd)
            try:
                os.close(write_fd)
                record = os.read(read_fd, _TERMINAL_HANDOFF.size)
                if record:
                    debuggee_pgrp, previous_pgrp = _TERMINAL_HANDOFF.unpack(record)
                    handoff = (debuggee_pgrp, previous_pgrp)
            except (OSError, struct.error):
                log.swallow_exception("Couldn't read terminal handoff")

        if spawn_error is not None:
            if handoff is not None:
                _restore_terminal_foreground(*handoff)
            raise messaging.MessageHandlingError(
                "Couldn't spawn debuggee: {0}\n\nCommand line:{1!r}".format(
                    spawn_error, cmdline
                )
            ) from spawn_error

        log.info("Spawned {0}.", describe())

        if sys.platform == "win32":
            # Assign the debuggee to a new job object, so that the launcher can kill
            # the entire process tree later.
            try:
                global job_handle
                job_handle = winapi.kernel32.CreateJobObjectA(None, None)

                job_info = winapi.JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
                job_info_size = winapi.DWORD(ctypes.sizeof(job_info))
                winapi.kernel32.QueryInformationJobObject(
                    job_handle,
                    winapi.JobObjectExtendedLimitInformation,
                    ctypes.pointer(job_info),
                    job_info_size,
                    ctypes.pointer(job_info_size),
                )

                job_info.BasicLimitInformation.LimitFlags |= (
                    # Ensure that the job will be terminated by the OS once the
                    # launcher exits, even if it doesn't terminate the job explicitly.
                    winapi.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                    |
                    # Allow the debuggee to create its own jobs unrelated to ours.
                    winapi.JOB_OBJECT_LIMIT_BREAKAWAY_OK
                )
                winapi.kernel32.SetInformationJobObject(
                    job_handle,
                    winapi.JobObjectExtendedLimitInformation,
                    ctypes.pointer(job_info),
                    job_info_size,
                )

                process_handle = winapi.kernel32.OpenProcess(
                    winapi.PROCESS_TERMINATE | winapi.PROCESS_SET_QUOTA,
                    False,
                    process.pid,
                )

                winapi.kernel32.AssignProcessToJobObject(job_handle, process_handle)

            except Exception:
                log.swallow_exception("Failed to set up job object", level="warning")

        atexit.register(kill)

        assert process is not None  # Guaranteed by successful Popen above
        launcher.channel.send_event(
            "process",
            {
                "startMethod": "launch",
                "isLocalProcess": True,
                "systemProcessId": process.pid,
                "name": process_name,
                "pointerSize": struct.calcsize("P") * 8,
            },
        )

        if redirect_output:
            assert stdout_r is not None and stderr_r is not None
            for category, fd, tee in [
                ("stdout", stdout_r, sys.stdout),
                ("stderr", stderr_r, sys.stderr),
            ]:
                output.CaptureOutput(
                    describe(),
                    category,
                    fd,
                    tee,
                    clear_on_form_feed=clear_external_console and category == "stdout",
                )
                close_fds.remove(fd)

        wait_thread = threading.Thread(
            target=wait_for_exit, args=(handoff,), name="wait_for_exit()"
        )
        wait_thread.daemon = True
        wait_thread.start()

    finally:
        for fd in close_fds:
            try:
                os.close(fd)
            except Exception:
                log.swallow_exception(level="warning")


def _give_terminal_to_debuggee(handoff_fd: int) -> None:
    try:
        old_handler = signal.signal(signal.SIGTTOU, signal.SIG_IGN)
        try:
            tty = os.open("/dev/tty", os.O_RDWR)
            try:
                debuggee_pgrp = os.getpgrp()
                previous_pgrp = os.tcgetpgrp(tty)
                # Record the handoff before taking the terminal, in case exec fails.
                os.write(
                    handoff_fd, _TERMINAL_HANDOFF.pack(debuggee_pgrp, previous_pgrp)
                )
                os.tcsetpgrp(tty, debuggee_pgrp)
            finally:
                os.close(tty)
        finally:
            signal.signal(signal.SIGTTOU, old_handler)
    except OSError:
        # A launch does not require a controlling terminal.
        pass


def _restore_terminal_foreground(debuggee_pgrp: int, previous_pgrp: int) -> None:
    try:
        tty = os.open("/dev/tty", os.O_RDWR)
        try:
            # The exit watcher is not the main thread and cannot use signal.signal().
            old_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTTOU})
            try:
                if os.tcgetpgrp(tty) == debuggee_pgrp:
                    os.tcsetpgrp(tty, previous_pgrp)
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)
        finally:
            os.close(tty)
    except OSError:
        log.swallow_exception(
            "Couldn't restore terminal foreground group", level="info"
        )


def kill():
    if process is None:
        return

    try:
        if process.poll() is None:
            log.info("Killing {0}", describe())
            # Clean up the process tree
            if sys.platform == "win32":
                # On Windows, kill the job object.
                winapi.kernel32.TerminateJobObject(job_handle, 0)
            else:
                # On POSIX, kill the debuggee's process group.
                os.killpg(process.pid, signal.SIGKILL)
    except Exception:
        log.swallow_exception("Failed to kill {0}", describe())


def wait_for_exit(handoff: tuple[int, int] | None):
    assert process is not None, "Debuggee process not spawned yet"
    try:
        code = process.wait()
        if sys.platform != "win32" and code < 0:
            # On POSIX, if the process was terminated by a signal, Popen will use
            # a negative returncode to indicate that - but the actual exit code of
            # the process is always an unsigned number, and can be determined by
            # taking the lowest 8 bits of that negative returncode.
            code &= 0xFF
    except Exception:
        log.swallow_exception("Couldn't determine process exit code")
        code = -1

    log.info("{0} exited with code {1}", describe(), code)
    output.wait_for_remaining_output()
    if handoff is not None and process.returncode is not None:
        _restore_terminal_foreground(*handoff)

    # Determine whether we should wait or not before sending "exited", so that any
    # follow-up "terminate" requests don't affect the predicates.
    should_wait = any(pred(code) for pred in wait_on_exit_predicates)

    # Windows reports an unsigned DWORD, but DAP requires a signed int32.
    exit_code = ctypes.c_int32(code).value if sys.platform == "win32" else code
    try:
        launcher.channel.send_event("exited", {"exitCode": exit_code})
    except Exception:
        # The channel to the adapter may already be closed during shutdown.
        pass

    if should_wait:
        _wait_for_user_input()

    try:
        launcher.channel.send_event("terminated")
    except Exception:
        # The channel to the adapter may already be closed during shutdown.
        pass


def _wait_for_user_input():
    if sys.stdout and sys.stdin and sys.stdin.isatty():
        if sys.platform != "win32":
            try:
                if os.tcgetpgrp(sys.stdin.fileno()) != os.getpgrp():
                    log.info("Skipping exit prompt: launcher is not in the foreground")
                    return
            except OSError as exc:
                if exc.errno != errno.ENOTTY:
                    log.swallow_exception(
                        "Couldn't check foreground for exit prompt", level="info"
                    )
                    return
                # A terminal that is not ours has no job-control restrictions here.

        try:
            import msvcrt
        except ImportError:
            can_getch = False
        else:
            can_getch = True

        if can_getch:
            log.debug("msvcrt available - waiting for user input via getch()")
            sys.stdout.write("Press any key to continue . . . ")
            sys.stdout.flush()
            msvcrt.getch()  # type: ignore[attr-defined]
        else:
            log.debug("msvcrt not available - waiting for user input via read()")
            sys.stdout.write("Press Enter to continue . . . ")
            sys.stdout.flush()
            sys.stdin.read(1)
