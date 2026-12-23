# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import subprocess
import sys
import threading
import time

from debugpy import adapter, common
from debugpy.common import log, messaging, sockets, util
from debugpy.adapter import components, servers, sessions

listener = None

_PROCESS_POLL_INTERVAL = 0.25
_EXIT_GRACE_PERIOD = 0.25
_DEFAULT_PROGRESS_DELAY = 15.0


def _is_valid_pid(pid):
    return isinstance(pid, int) and not isinstance(pid, bool) and pid > 0


class _ProcessMonitor:
    """Monitors whether an OS process (by PID) has exited, using stdlib only."""

    def __init__(self, pid):
        self.pid = pid
        self._handle = None
        self._kernel32 = None
        self._kqueue = None
        self._exited = False
        self._unknown = False

        if not _is_valid_pid(pid):
            self._unknown = True
            return

        if sys.platform == "win32":
            self._open_windows_handle()
        else:
            self._open_kqueue()

    def _open_windows_handle(self):
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        SYNCHRONIZE = 0x00100000
        ERROR_INVALID_PARAMETER = 87

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        self._kernel32 = kernel32

        handle = kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE,
            False,
            self.pid,
        )
        if not handle:
            if ctypes.get_last_error() == ERROR_INVALID_PARAMETER:
                self._exited = True
            else:
                self._unknown = True
            return
        self._handle = handle

    def _open_kqueue(self):
        import errno
        import select

        if not (
            hasattr(select, "kqueue")
            and hasattr(select, "kevent")
            and hasattr(select, "KQ_FILTER_PROC")
            and hasattr(select, "KQ_EV_ADD")
            and hasattr(select, "KQ_EV_ENABLE")
            and hasattr(select, "KQ_EV_ONESHOT")
            and hasattr(select, "KQ_NOTE_EXIT")
        ):
            return

        kq = None
        try:
            kq = select.kqueue()
            ev = select.kevent(
                self.pid,
                filter=select.KQ_FILTER_PROC,
                flags=select.KQ_EV_ADD | select.KQ_EV_ENABLE | select.KQ_EV_ONESHOT,
                fflags=select.KQ_NOTE_EXIT,
            )
            kq.control([ev], 0, 0)
        except OSError as exc:
            if kq is not None:
                try:
                    kq.close()
                except Exception:
                    pass
            if exc.errno == errno.ESRCH:
                # On Darwin/BSD, EVFILT_PROC registration raises ESRCH if the
                # process has already exited (including unreaped zombies) or
                # does not exist. Cross-check os.kill(pid, 0) for PermissionError
                # in case a live process owned by another user is hidden.
                try:
                    os.kill(self.pid, 0)
                except PermissionError:
                    return
                except ProcessLookupError:
                    self._exited = True
                    return
                except OSError:
                    return
                self._exited = True
            return
        self._kqueue = kq

    def _close_kqueue(self):
        if self._kqueue is not None:
            try:
                self._kqueue.close()
            except Exception:
                pass
            self._kqueue = None

    def has_exited(self):
        if self._exited:
            return True
        if self._unknown:
            return False

        if sys.platform == "win32":
            WAIT_OBJECT_0 = 0x00000000
            WAIT_TIMEOUT = 0x00000102
            result = self._kernel32.WaitForSingleObject(self._handle, 0)
            if result == WAIT_OBJECT_0:
                self._exited = True
                return True
            if result == WAIT_TIMEOUT:
                return False
            self._unknown = True
            return False

        if self._kqueue is not None:
            try:
                events = self._kqueue.control(None, 1, 0)
            except InterruptedError:
                return False
            except OSError:
                self._close_kqueue()
                self._unknown = True
                return False
            if events:
                self._exited = True
                self._close_kqueue()
                return True
            return False

        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            self._exited = True
            return True
        except PermissionError:
            return False
        except OSError:
            self._unknown = True
            return False

        # On Linux, os.kill(pid, 0) succeeds for zombie processes that have
        # exited but have not yet been reaped by their parent.
        if sys.platform.startswith("linux"):
            try:
                with open(f"/proc/{self.pid}/stat", "rb") as f:
                    stat = f.read()
                rparen = stat.rfind(b")")
                if rparen != -1:
                    rest = stat[rparen + 1 :].lstrip()
                    if rest[:1] in (b"Z", b"X"):
                        self._exited = True
                        return True
            except FileNotFoundError:
                self._exited = True
                return True
            except OSError:
                pass
        return False

    def close(self):
        if self._handle is not None:
            try:
                self._kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None
        self._close_kqueue()


class _LauncherWaitState:
    def __init__(self, start_request_seq, progress_id):
        self.lock = threading.Lock()
        self.start_request_seq = start_request_seq
        self.progress_id = progress_id
        self.run_in_terminal_request = None
        self.run_in_terminal_response = None
        self.client_disconnected = False
        self.cancelled = False
        self.abort_reason = None

    def set_run_in_terminal_request(self, request):
        with self.lock:
            self.run_in_terminal_request = request

    def observe_incoming(self, message, session):
        changed = False
        with self.lock:
            if isinstance(message, messaging.Disconnect):
                self.client_disconnected = True
                changed = True
            elif isinstance(message, messaging.Response):
                if (
                    self.run_in_terminal_request is not None
                    and message.request is self.run_in_terminal_request
                ):
                    self.run_in_terminal_response = message
                    changed = True
            elif isinstance(message, messaging.Request):
                if message.command in ("disconnect", "terminate"):
                    self.abort_reason = (
                        f'Client sent "{message.command}" while waiting for '
                        "launcher to connect"
                    )
                    changed = True
                elif message.command == "cancel":
                    args = (
                        message.arguments if isinstance(message.arguments, dict) else {}
                    )
                    req_id = args.get("requestId")
                    prog_id = args.get("progressId")
                    if (req_id is not None and req_id == self.start_request_seq) or (
                        prog_id is not None and prog_id == self.progress_id
                    ):
                        self.cancelled = True
                        changed = True
        if changed:
            session.notify_changed()

    def snapshot(self):
        with self.lock:
            return (
                self.run_in_terminal_response,
                self.client_disconnected,
                self.cancelled,
                self.abort_reason,
            )


def _resolve_launcher_connect_timeout(console, sudo, terminal_launch_timeout):
    if console == "internalConsole":
        return None if sudo else common.PROCESS_SPAWN_TIMEOUT
    if terminal_launch_timeout != ():
        return terminal_launch_timeout
    if sudo:
        return None
    return common.TERMINAL_SPAWN_TIMEOUT


def _fail_start_request(start_request, format_string, *args, **kwargs):
    try:
        raise start_request.cant_handle(format_string, *args, **kwargs)
    except messaging.NoMoreMessages:
        raise messaging.MessageHandlingError(
            format_string.format(*args, **kwargs), start_request
        )


def _wait_for_launcher_connection(
    session,
    start_request,
    console,
    sudo,
    connect_timeout,
    wait_state,
    launcher_proc=None,
):
    is_terminal = console != "internalConsole"
    supports_progress = is_terminal and bool(
        session.client.capabilities["supportsProgressReporting"]
    )
    progress_delay = (
        common.PROCESS_SPAWN_TIMEOUT
        if common.PROCESS_SPAWN_TIMEOUT is not None
        else _DEFAULT_PROGRESS_DELAY
    )

    start_time = time.monotonic()
    deadline = None if connect_timeout is None else start_time + connect_timeout
    progress_at = start_time + progress_delay
    progress_started = False
    response_handled = False
    process_monitor = None
    shell_monitor = None
    exit_grace_deadline = None
    exit_error = None

    def send_progress_event(event, body):
        try:
            session.client.channel.send_event(event, body)
        except (messaging.NoMoreMessages, messaging.JsonIOError):
            pass

    def end_progress():
        nonlocal progress_started
        if progress_started:
            progress_started = False
            send_progress_event("progressEnd", {"progressId": wait_state.progress_id})

    def fail(format_string, *args, **kwargs):
        # Emit progressEnd before sending the failed launch response so the
        # client observes progress teardown prior to request completion.
        end_progress()
        _fail_start_request(start_request, format_string, *args, **kwargs)

    try:
        with session:
            while session.launcher is None:
                (
                    run_in_terminal_response,
                    client_disconnected,
                    cancelled,
                    abort_reason,
                ) = wait_state.snapshot()

                if run_in_terminal_response is not None and not response_handled:
                    response_handled = True
                    if not run_in_terminal_response.success:
                        err = run_in_terminal_response.body
                        if isinstance(err, messaging.NoMoreMessages):
                            fail(
                                "Client disconnected while waiting for launcher to connect"
                            )
                        if isinstance(err, messaging.MessageHandlingError):
                            end_progress()
                            try:
                                err.propagate(start_request)
                            except messaging.NoMoreMessages:
                                raise messaging.MessageHandlingError(
                                    str(err), start_request
                                )
                        fail("Failed to launch in terminal: {0}", err)

                    now = time.monotonic()
                    if (
                        deadline is not None
                        and common.PROCESS_SPAWN_TIMEOUT is not None
                    ):
                        floor = min(connect_timeout, common.PROCESS_SPAWN_TIMEOUT)
                        deadline = max(deadline, now + floor)

                    body = run_in_terminal_response.body
                    if isinstance(body, dict):
                        proc_pid = body.get("processId")
                        if _is_valid_pid(proc_pid):
                            process_monitor = _ProcessMonitor(proc_pid)
                        shell_pid = body.get("shellProcessId")
                        if (
                            console == "integratedTerminal"
                            and _is_valid_pid(shell_pid)
                            and shell_pid != proc_pid
                        ):
                            shell_monitor = _ProcessMonitor(shell_pid)

                if cancelled:
                    fail("Launch was cancelled")
                if client_disconnected or session.client.channel.is_closed:
                    fail("Client disconnected while waiting for launcher to connect")
                if abort_reason is not None:
                    fail("{0}", abort_reason)

                now = time.monotonic()
                if exit_error is None:
                    if launcher_proc is not None:
                        returncode = launcher_proc.poll()
                        if returncode is not None:
                            exit_error = (
                                f"Launcher process exited with code {returncode} "
                                "before connecting"
                            )
                            exit_grace_deadline = now + _EXIT_GRACE_PERIOD
                    elif process_monitor is not None and process_monitor.has_exited():
                        exit_error = (
                            f"Launcher process (PID {process_monitor.pid}) exited "
                            "before connecting"
                        )
                        exit_grace_deadline = now + _EXIT_GRACE_PERIOD
                    elif shell_monitor is not None and shell_monitor.has_exited():
                        exit_error = (
                            f"Terminal shell (PID {shell_monitor.pid}) exited "
                            "before launcher connected"
                        )
                        exit_grace_deadline = now + _EXIT_GRACE_PERIOD

                if exit_grace_deadline is not None and now >= exit_grace_deadline:
                    fail("{0}", exit_error)

                if deadline is not None and now >= deadline:
                    fail("Timed out waiting for launcher to connect")

                if supports_progress and not progress_started and now >= progress_at:
                    log.warning(
                        "{0} is still waiting for launcher to connect from terminal.",
                        session,
                    )
                    send_progress_event(
                        "progressStart",
                        {
                            "progressId": wait_state.progress_id,
                            "title": "Waiting for terminal to launch Python debugger",
                            "requestId": start_request.seq,
                            "cancellable": True,
                            "message": (
                                "Waiting for sudo authentication in terminal. "
                                "Cancel to abort."
                                if sudo
                                else "The terminal shell may still be initializing. "
                                "Check the terminal for errors or cancel to abort."
                            ),
                        },
                    )
                    progress_started = True

                wait_timeout = None
                if deadline is not None:
                    wait_timeout = max(0.0, deadline - now)
                if (
                    supports_progress
                    and not progress_started
                    and (deadline is None or progress_at < deadline)
                ):
                    to_progress = max(0.0, progress_at - now)
                    wait_timeout = (
                        to_progress
                        if wait_timeout is None
                        else min(wait_timeout, to_progress)
                    )
                if exit_grace_deadline is not None:
                    to_grace = max(0.0, exit_grace_deadline - now)
                    wait_timeout = (
                        to_grace
                        if wait_timeout is None
                        else min(wait_timeout, to_grace)
                    )
                elif (
                    launcher_proc is not None
                    or process_monitor is not None
                    or shell_monitor is not None
                ):
                    wait_timeout = (
                        _PROCESS_POLL_INTERVAL
                        if wait_timeout is None
                        else min(wait_timeout, _PROCESS_POLL_INTERVAL)
                    )

                session._changed_condition.wait(wait_timeout)
    finally:
        if process_monitor is not None:
            process_monitor.close()
        if shell_monitor is not None:
            shell_monitor.close()
        end_progress()


class Launcher(components.Component):
    """Handles the launcher side of a debug session."""

    message_handler = components.Component.message_handler

    def __init__(self, session, stream):
        with session:
            session.check_component("launcher")
            super().__init__(session, stream)

            self.pid = None
            """Process ID of the debuggee process, as reported by the launcher."""

            self.exit_code = None
            """Exit code of the debuggee process."""

            session.bind_launcher(self)

    @message_handler
    def process_event(self, event):
        self.pid = event("systemProcessId", int)
        self.client.propagate_after_start(event)

    @message_handler
    def output_event(self, event):
        self.client.propagate_after_start(event)

    @message_handler
    def exited_event(self, event):
        self.exit_code = event("exitCode", int)
        # We don't want to tell the client about this just yet, because it will then
        # want to disconnect, and the launcher might still be waiting for keypress
        # (if wait-on-exit was enabled). Instead, we'll report the event when we
        # receive "terminated" from the launcher, right before it exits.

    @message_handler
    def terminated_event(self, event):
        if self.server:
            self.server.wait_for_pending_messages()
        try:
            self.client.channel.send_event("exited", {"exitCode": self.exit_code})
        except Exception:
            pass
        self.channel.close()

    def terminate_debuggee(self):
        with self.session:
            if self.exit_code is None:
                try:
                    self.channel.request("terminate")
                except Exception:
                    pass


def spawn_debuggee(
    session,
    start_request,
    python,
    launcher_path,
    adapter_host,
    args,
    shell_expand_args,
    cwd,
    console,
    console_title,
    sudo,
    terminal_launch_timeout=(),
):
    global listener

    # -E tells sudo to propagate environment variables to the target process - this
    # is necessary for launcher to get DEBUGPY_LAUNCHER_PORT and DEBUGPY_LOG_DIR.
    cmdline = ["sudo", "-E"] if sudo else []
    cmdline += python
    cmdline += [launcher_path]
    env = {}

    arguments = dict(start_request.arguments)
    if not session.no_debug:
        _, arguments["port"] = sockets.get_address(servers.listener)
        arguments["adapterAccessToken"] = adapter.access_token

    launcher_listener = None

    def on_launcher_connected(sock):
        # On Linux, other local users can connect to this listener as well. Before
        # closing the listener or sending anything, check that the launcher runs as
        # the same user as the adapter, or as root, e.g. with "sudo":true.
        if sys.platform == "linux":
            _, peer_uid = sockets.get_peer_socket_info(sock)
            if peer_uid is not None and peer_uid not in (0, os.geteuid()):
                user = "an unknown user" if peer_uid < 0 else f"UID {peer_uid}"
                log.warning("Rejected launcher connection from {0}.", user)
                sockets.close_socket(sock)
                return

        if launcher_listener is not None:
            launcher_listener.close()
        stream = messaging.JsonIOStream.from_socket(sock)
        try:
            Launcher(session, stream)
        except ValueError:
            stream.close()
            log.swallow_exception("Rejected launcher connection for {0}.", session)

    try:
        launcher_listener = sockets.serve(
            "Launcher", on_launcher_connected, adapter_host, backlog=1
        )
        listener = launcher_listener
    except Exception as exc:
        raise start_request.cant_handle(
            "{0} couldn't create listener socket for launcher: {1}", session, exc
        )
    sessions.report_sockets()

    try:
        launcher_host, launcher_port = sockets.get_address(launcher_listener)
        localhost = sockets.get_default_localhost()
        launcher_addr = (
            launcher_port
            if launcher_host == localhost
            else f"{launcher_host}:{launcher_port}"
        )
        cmdline += [str(launcher_addr)]
        if sys.platform == "linux":
            # Lets the launcher verify that it connects to this adapter even if it runs
            # as another user, e.g. as root via "sudo".
            cmdline += ["--adapter-uid", str(os.geteuid())]
        cmdline += ["--"]
        cmdline += args

        if log.log_dir is not None:
            env[str("DEBUGPY_LOG_DIR")] = log.log_dir
        if log.stderr.levels != {"warning", "error"}:
            env[str("DEBUGPY_LOG_STDERR")] = str(" ".join(log.stderr.levels))

        progress_id = f"debugpy.launcher.{session.id}.{start_request.seq}"
        wait_state = _LauncherWaitState(start_request.seq, progress_id)
        connect_timeout = _resolve_launcher_connect_timeout(
            console, sudo, terminal_launch_timeout
        )
        launcher_proc = None

        with session.client.channel.watch_incoming(
            lambda msg: wait_state.observe_incoming(msg, session)
        ) as already_queued:
            for msg in already_queued:
                wait_state.observe_incoming(msg, session)

            _, client_disconnected, cancelled, abort_reason = wait_state.snapshot()
            if cancelled:
                _fail_start_request(start_request, "Launch was cancelled")
            if client_disconnected or session.client.channel.is_closed:
                _fail_start_request(
                    start_request,
                    "Client disconnected while waiting for launcher to connect",
                )
            if abort_reason is not None:
                _fail_start_request(start_request, "{0}", abort_reason)

            if console == "internalConsole":
                log.info(
                    "{0} spawning launcher: {1!r}",
                    session,
                    util.redact_argv_tokens(cmdline),
                )
                try:
                    # If we are talking to the client over stdio, sys.stdin and sys.stdout
                    # are redirected to avoid mangling the DAP message stream. Make sure
                    # the launcher also respects that.
                    launcher_proc = subprocess.Popen(
                        cmdline,
                        cwd=cwd,
                        env=dict(list(os.environ.items()) + list(env.items())),
                        stdin=sys.stdin,
                        stdout=sys.stdout,
                        stderr=sys.stderr,
                    )
                except Exception as exc:
                    raise start_request.cant_handle(
                        "Failed to spawn launcher: {0}", exc
                    )
            else:
                log.info('{0} spawning launcher via "runInTerminal" request.', session)
                session.client.capabilities.require("supportsRunInTerminalRequest")
                kinds = {
                    "integratedTerminal": "integrated",
                    "externalTerminal": "external",
                }
                request_args = {
                    "kind": kinds[console],
                    "title": console_title,
                    "cwd": cwd if cwd is not None else "",
                    "args": cmdline,
                    "env": env,
                }
                if shell_expand_args:
                    request_args["argsCanBeInterpretedByShell"] = True

                    # VS Code debugger extension may pass us an argument indicating the
                    # quoting character to use in the terminal. Otherwise default based
                    # on platform.
                    default_quote = '"' if os.name != "nt" else "'"
                    quote_char = arguments.get("terminalQuoteCharacter", default_quote)

                    # VS Code doesn't quote arguments when "argsCanBeInterpretedByShell"
                    # is true, so we must do it ourselves for the arguments up to and
                    # including the first argument passed to debugpy (the python file or
                    # module to run). Everything after the "--" separator is the user's
                    # program and its arguments, which they are responsible for quoting.
                    quoted_args = request_args["args"]
                    for i in range(len(quoted_args)):
                        s = quoted_args[i]
                        if " " in s and not (
                            (s.startswith('"') and s.endswith('"'))
                            or (s.startswith("'") and s.endswith("'"))
                        ):
                            s = f"{quote_char}{s}{quote_char}"
                        quoted_args[i] = s
                        if i > 0 and quoted_args[i - 1] == "--":
                            break
                try:
                    # It is unspecified whether this request receives a response immediately, or only
                    # after the spawned command has completed running, so do not block waiting for it.
                    session.client.channel.send_request(
                        "runInTerminal",
                        request_args,
                        on_before_send=wait_state.set_run_in_terminal_request,
                    )
                except messaging.MessageHandlingError as exc:
                    exc.propagate(start_request)
                except messaging.NoMoreMessages:
                    _fail_start_request(
                        start_request,
                        "Client disconnected while waiting for launcher to connect",
                    )

            _wait_for_launcher_connection(
                session,
                start_request,
                console,
                sudo,
                connect_timeout,
                wait_state,
                launcher_proc=launcher_proc,
            )

        launcher = session.require_launcher()
        try:
            launcher.channel.request(start_request.command, arguments)
        except messaging.MessageHandlingError as exc:
            exc.propagate(start_request)

        if not session.wait_for(
            lambda: launcher.pid is not None,
            timeout=common.PROCESS_SPAWN_TIMEOUT,
        ):
            raise start_request.cant_handle(
                'Timed out waiting for "process" event from launcher'
            )

        if session.no_debug:
            return

        # Wait for the first incoming connection regardless of the PID - it won't
        # necessarily match due to the use of stubs like py.exe or "conda run".
        conn = servers.wait_for_connection(
            session, lambda conn: True, timeout=common.PROCESS_SPAWN_TIMEOUT
        )
        if conn is None:
            raise start_request.cant_handle("Timed out waiting for debuggee to spawn")
        conn.attach_to_session(session)

    finally:
        launcher_listener.close()
        listener = None
        sessions.report_sockets()
