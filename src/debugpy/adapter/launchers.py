# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import codecs
import hmac
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time

from debugpy import adapter, common
from debugpy.common import log, messaging, sockets
from debugpy.common.util import hide_thread_from_debugger
from debugpy.adapter import components, servers, sessions

listener = None
_LAUNCHER_AUTH_TIMEOUT = 5.0
_MAX_LAUNCHER_TOKEN_LINE = 256
_MAX_CONCURRENT_LAUNCHER_AUTH = 16


def _read_line_limited(
    sock: socket.socket,
    max_len: int = _MAX_LAUNCHER_TOKEN_LINE,
    timeout: float = _LAUNCHER_AUTH_TIMEOUT,
) -> bytes:
    deadline = time.monotonic() + timeout
    buf = bytearray()
    while len(buf) < max_len:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise socket.timeout("Timed out waiting for launcher authentication.")
        sock.settimeout(remaining)
        chunk = sock.recv(1)
        if not chunk:
            raise EOFError("Connection closed before authentication completed.")
        if chunk == b"\n":
            return bytes(buf)
        buf.extend(chunk)
    raise ValueError("Authentication line exceeded maximum length.")


class Launcher(components.Component):
    """Handles the launcher side of a debug session."""

    message_handler = components.Component.message_handler

    def __init__(self, session: sessions.Session, stream):
        with session:
            assert not session.launcher
            super().__init__(session, stream)

            self.pid = None
            """Process ID of the debuggee process, as reported by the launcher."""

            self.exit_code = None
            """Exit code of the debuggee process."""

            session.launcher = self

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
        # For a debug launch the server listener must already be up; fail fast
        # rather than silently spawning a debuggee that can't connect back.
        assert servers.listener is not None
        _, arguments["port"] = sockets.get_address(servers.listener)
        arguments["adapterAccessToken"] = adapter.access_token

    launcher_access_token = codecs.encode(os.urandom(32), "hex").decode("ascii")
    auth_slots = threading.BoundedSemaphore(_MAX_CONCURRENT_LAUNCHER_AUTH)
    cancelled = False
    token_file_path = None

    def remove_token_file():
        nonlocal token_file_path
        if token_file_path is not None:
            path = token_file_path
            token_file_path = None
            try:
                os.remove(path)
            except OSError:
                pass

    def authenticate_launcher(sock: socket.socket):
        global listener
        try:
            received = _read_line_limited(sock).decode("ascii", errors="strict")
            if not hmac.compare_digest(
                received.encode("ascii"), launcher_access_token.encode("ascii")
            ):
                log.warning("Rejected unauthorized launcher connection.")
                sockets.close_socket(sock)
                return

            # Synchronize on `session` (the same RLock held by spawn_debuggee's caller)
            # to avoid lock-ordering deadlocks with `Launcher(session, stream)`.
            with session:
                if cancelled or session.launcher:
                    sockets.close_socket(sock)
                    return
                sock.settimeout(_LAUNCHER_AUTH_TIMEOUT)
                sock.sendall(b"OK\n")
                sock.settimeout(None)
                if listener is not None:
                    cur_listener = listener
                    listener = None
                    cur_listener.close()
                stream = messaging.JsonIOStream.from_socket(sock)
                Launcher(session, stream)
        except Exception:
            log.swallow_exception(
                "Failed to authenticate launcher connection:", level="warning"
            )
            sockets.close_socket(sock)
        finally:
            auth_slots.release()

    def on_launcher_connected(sock: socket.socket):
        if not auth_slots.acquire(blocking=False):
            log.warning("Too many concurrent launcher authentication attempts.")
            sockets.close_socket(sock)
            return
        try:
            thread = threading.Thread(
                target=authenticate_launcher,
                args=(sock,),
                name="Launcher auth",
                daemon=True,
            )
            hide_thread_from_debugger(thread)
            thread.start()
        except Exception:
            auth_slots.release()
            log.swallow_exception(
                "Failed to start launcher auth thread:", level="warning"
            )
            sockets.close_socket(sock)

    try:
        listener = sockets.serve("Launcher", on_launcher_connected, adapter_host)
    except Exception as exc:
        raise start_request.cant_handle(
            "{0} couldn't create listener socket for launcher: {1}", session, exc
        )
    sessions.report_sockets()

    try:
        launcher_host, launcher_port = sockets.get_address(listener)
        localhost = sockets.get_default_localhost()
        launcher_addr = (
            launcher_port
            if launcher_host == localhost
            else f"{launcher_host}:{launcher_port}"
        )
        cmdline += [str(launcher_addr)]

        if log.log_dir is not None:
            env[str("DEBUGPY_LOG_DIR")] = log.log_dir
        if log.stderr.levels != {"warning", "error"}:
            env[str("DEBUGPY_LOG_STDERR")] = str(" ".join(log.stderr.levels))

        if console == "internalConsole":
            cmdline += ["--"]
            cmdline += args
            env[str("DEBUGPY_LAUNCHER_ACCESS_TOKEN")] = launcher_access_token
            log.info("{0} spawning launcher: {1!r}", session, cmdline)
            try:
                # If we are talking to the client over stdio, sys.stdin and sys.stdout
                # are redirected to avoid mangling the DAP message stream. Make sure
                # the launcher also respects that.
                subprocess.Popen(
                    cmdline,
                    cwd=cwd,
                    env=dict(list(os.environ.items()) + list(env.items())),
                    stdin=sys.stdin,
                    stdout=sys.stdout,
                    stderr=sys.stderr,
                )
            except Exception as exc:
                raise start_request.cant_handle("Failed to spawn launcher: {0}", exc)
        else:
            if adapter_host in ("127.0.0.1", "::1", "localhost"):
                # Deliver the launcher token through a private temp file rather than
                # runInTerminal's env dict, because terminal clients (such as VS Code)
                # render runInTerminal env entries directly onto the shell command line.
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    prefix="debugpy-launcher-",
                    delete=False,
                ) as token_file:
                    token_file_path = token_file.name
                    token_file.write(launcher_access_token)
                cmdline += ["--token-file", token_file_path, "--"]
            else:
                env[str("DEBUGPY_LAUNCHER_ACCESS_TOKEN")] = launcher_access_token
                cmdline += ["--"]
            cmdline += args

            log.info('{0} spawning launcher via "runInTerminal" request.', session)
            session.client.capabilities.require("supportsRunInTerminalRequest")
            kinds = {"integratedTerminal": "integrated", "externalTerminal": "external"}
            request_args = {
                "kind": kinds[console],
                "title": console_title,
                "args": cmdline,
                "env": env,
            }
            if cwd is not None:
                request_args["cwd"] = cwd
            if shell_expand_args:
                request_args["argsCanBeInterpretedByShell"] = True

                # VS Code debugger extension may pass us an argument indicating the 
                # quoting character to use in the terminal. Otherwise default based on platform.
                default_quote = '"' if os.name != "nt" else "'"
                quote_char = arguments["terminalQuoteCharacter"] if "terminalQuoteCharacter" in arguments else default_quote

                # VS code doesn't quote arguments if `argsCanBeInterpretedByShell` is true,
                # so we need to do it ourselves for the arguments up to the first argument passed to
                # debugpy (this should be the python file to run).
                args = request_args["args"]
                for i in range(len(args)):
                    s = args[i]
                    if " " in s and not ((s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'"))):
                        s = f"{quote_char}{s}{quote_char}"
                    args[i] = s
                    if i > 0 and args[i-1] == "--":
                        break

            try:
                # It is unspecified whether this request receives a response immediately, or only
                # after the spawned command has completed running, so do not block waiting for it.
                session.client.channel.send_request("runInTerminal", request_args)
            except messaging.MessageHandlingError as exc:
                exc.propagate(start_request)

        # If using sudo, it might prompt for password, and launcher won't start running
        # until the user enters it, so don't apply timeout in that case.
        if not session.wait_for(
            lambda: session.launcher,
            timeout=(None if sudo else common.PROCESS_SPAWN_TIMEOUT),
        ):
            raise start_request.cant_handle("Timed out waiting for launcher to connect")

        remove_token_file()

        try:
            session.launcher.channel.request(start_request.command, arguments)
        except messaging.MessageHandlingError as exc:
            exc.propagate(start_request)

        if not session.wait_for(
            lambda: session.launcher.pid is not None,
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
        remove_token_file()
        with session:
            cancelled = True
            if listener is not None:
                listener.close()
                listener = None
        sessions.report_sockets()
