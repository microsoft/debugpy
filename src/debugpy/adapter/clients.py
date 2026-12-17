# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import atexit
import contextlib
import math
import os
import sys

import debugpy
from debugpy import adapter, common
from debugpy.common import json, log, messaging, sockets
from debugpy.common.configuration import parse_on_terminate, validate_integration_options
from debugpy.common.typing import override
from debugpy.adapter import clients, components, launchers, servers, sessions


def _validate_terminal_launch_timeout(value):
    if value == ():
        return ()
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError("must be a non-negative finite number")
    return float(value) or None


def _launcher_dir() -> str:
    """Filesystem path of the debugpy.launcher package.

    Computed from this module's location rather than importing the launcher
    package, so that loading the adapter never statically pulls the launcher
    process entry point into the adapter's import graph. The launcher is a
    separately-spawned process; the relationship is a runtime one, not an
    import-time one."""
    return os.path.join(os.path.dirname(os.path.dirname(__file__)), "launcher")


class Client(components.Component):
    """Handles the client side of a debug session."""

    message_handler = components.Component.message_handler

    known_subprocesses: set[servers.Connection]
    """Server connections to subprocesses that this client has been made aware of.
    """

    class Capabilities(components.Capabilities):
        PROPERTIES = {
            # defaults for optional properties in DAP "initialize request"
            "supportsVariableType": False,
            "supportsVariablePaging": False,
            "supportsRunInTerminalRequest": False,
            "supportsMemoryReferences": False,
            "supportsProgressReporting": False,
            "supportsInvalidatedEvent": False,
            "supportsMemoryEvent": False,
            "supportsArgsCanBeInterpretedByShell": False,
            "supportsStartDebuggingRequest": False,
        }

    class Expectations(components.Capabilities):
        PROPERTIES = {
            "locale": "en-US",
            "linesStartAt1": True,
            "columnsStartAt1": True,
            "pathFormat": json.enum("path", optional=True),  # we don't support "uri"
        }

    def __init__(self, sock):
        if sock == "stdio":
            log.info("Connecting to client over stdio...", self)
            self.using_stdio = True
            stream = messaging.JsonIOStream.from_stdio()
            # Make sure that nothing else tries to interfere with the stdio streams
            # that are going to be used for DAP communication from now on.
            sys.stdin = stdin = open(os.devnull, "r")
            atexit.register(stdin.close)
            sys.stdout = stdout = open(os.devnull, "w")
            atexit.register(stdout.close)
        else:
            self.using_stdio = False
            stream = messaging.JsonIOStream.from_socket(sock)

        channel_started = False
        try:
            with sessions.Session() as session:
                session.check_component("client")
                super().__init__(session, stream)
                channel_started = True

                self.client_id = None
                """ID of the connecting client. This can be 'test' while running tests."""

                self.has_started = False
                """Whether the "launch" or "attach" request was received from the client, and
                fully handled.
                """

                self.start_request = None
                """The "launch" or "attach" request as received from the client.
                """

                self.restart_requested = False
                """Whether the client requested the debug adapter to be automatically
                restarted via "restart":true in the start request.
                """

                self._initialize_request = None
                """The "initialize" request as received from the client, to propagate to the
                server later."""

                self._deferred_events = []
                """Deferred events from the launcher and the server that must be propagated
                only if and when the "launch" or "attach" response is sent.
                """

                self._forward_terminate_request = False

                self.known_subprocesses = set()

                session.bind_client(self)
                session.register()

            # For the transition period, send the telemetry events with both old and new
            # name. The old one should be removed once the new one lights up.
            try:
                for name in ("ptvsd", "debugpy"):
                    self.channel.send_event(
                        "output",
                        {
                            "category": "telemetry",
                            "output": name,
                            "data": {"packageVersion": debugpy.__version__},
                        },
                    )
            except messaging.JsonIOError:
                log.swallow_exception(
                    "Failed to send startup telemetry to {0}.",
                    self,
                    level="warning",
                )
                self.channel.close()
                return

            # Startup belongs to this client, even while an older session is registered.
            self.report_sockets()
        except Exception:
            if channel_started:
                self.channel.close()
            raise

    def propagate_after_start(self, event):
        # The debug server starts sending events as soon as we connect, but the
        # client doesn't expect to see any until it receives the response to
        # "launch" or "attach" request. If client is not ready yet, save the
        # event instead of propagating it immediately.
        if self._deferred_events is not None:
            self._deferred_events.append(event)
            log.debug("Propagation deferred.")
        else:
            self.client.channel.propagate(event)

    def _propagate_deferred_events(self):
        log.debug("Propagating deferred events to {0}...", self.client)
        for event in self._deferred_events:
            log.debug("Propagating deferred {0}", event.describe())
            self.client.channel.propagate(event)
        log.info("All deferred events propagated to {0}.", self.client)
        self._deferred_events = None

    # Generic event handler. There are no specific handlers for client events, because
    # there are no events from the client in DAP - but we propagate them if we can, in
    # case some events appear in future protocol versions.
    @message_handler
    def event(self, event):
        if self.server:
            self.server.channel.propagate(event)

    # Generic request handler, used if there's no specific handler below.
    @message_handler(lock_session=False)
    def request(self, request):
        with self.session:
            outgoing = self.session.require_server().channel.propagate(request)
        return outgoing.wait_for_response()

    @message_handler
    def initialize_request(self, request):
        if self._initialize_request is not None:
            raise request.isnt_valid("Session is already initialized")

        self.client_id = request("clientID", "")
        self.capabilities = self.Capabilities(self, request)
        self.expectations = self.Expectations(self, request)
        self._initialize_request = request
        capabilities = dict(adapter.CAPABILITIES)
        capabilities["supportsCancelRequest"] = True
        if self.client_id in ("visualstudio", "vsformac"):
            capabilities["supportsSingleThreadExecutionRequests"] = False
        return capabilities

    # Common code for "launch" and "attach" request handlers.
    #
    # See https://github.com/microsoft/vscode/issues/4902#issuecomment-368583522
    # for the sequence of request and events necessary to orchestrate the start.
    def _start_message_handler(f):
        @components.Component.message_handler
        def handle(self, request):
            assert request.is_request("launch", "attach")
            if self._initialize_request is None:
                raise request.isnt_valid("Session is not initialized yet")
            if (
                self.session.is_finalizing
                or self.launcher is not None
                or self.server is not None
            ):
                raise request.isnt_valid("Session is already started")

            try:
                validate_integration_options(request.arguments)
            except ValueError as exc:
                raise request.isnt_valid("{0}", str(exc))

            on_terminate = parse_on_terminate(request)
            no_debug = request("noDebug", json.default(False))
            if request.command == "attach" and no_debug:
                raise request.isnt_valid('"noDebug" is not supported for "attach"')
            profile = (
                sessions.SessionProfile.DEBUG_ATTACH
                if request.command == "attach"
                else (
                    sessions.SessionProfile.NO_DEBUG_LAUNCH
                    if no_debug
                    else sessions.SessionProfile.DEBUG_LAUNCH
                )
            )
            if self.session.profile is not None and self.session.profile is not profile:
                raise request.isnt_valid("Session is already started")
            self._forward_terminate_request = (
                on_terminate != "kill" and not no_debug
            )

            self.session.debug_options = debug_options = set(
                request("debugOptions", json.array(str))
            )

            f(self, request, profile)
            if request.response is not None:
                return

            self.session.validate_components()
            if profile.requires_server:
                server = self.session.require_server()
                server.initialize(self._initialize_request)
                self._initialize_request = None

                arguments = request.arguments
                if profile.requires_launcher:
                    redirecting = arguments.get("console") == "internalConsole"
                    if "RedirectOutput" in debug_options:
                        # The launcher is doing output redirection, so we don't need the
                        # server to do it, as well.
                        arguments = dict(arguments)
                        arguments["debugOptions"] = list(
                            debug_options - {"RedirectOutput"}
                        )
                        redirecting = True

                    if arguments.get("redirectOutput"):
                        arguments = dict(arguments)
                        del arguments["redirectOutput"]
                        redirecting = True

                    arguments["isOutputRedirected"] = redirecting

                # The debug server responds to the start request immediately without
                # waiting for "configurationDone".
                try:
                    server.channel.request(request.command, arguments)
                except messaging.NoMoreMessages:
                    # Server closed connection before we could receive the response to
                    # "attach" or "launch" - this can happen when debuggee exits shortly
                    # after starting. It's not an error, but we can't do anything useful
                    # here at this point, either, so just bail out.
                    request.respond({})
                    self.session.finalize(
                        "{0} disconnected before responding to {1}".format(
                            self.server,
                            json.repr(request.command),
                        )
                    )
                    return
                except messaging.MessageHandlingError as exc:
                    exc.propagate(request)

                if server.capabilities["supportsDataBreakpoints"]:
                    self.channel.send_event(
                        "capabilities",
                        {"capabilities": {"supportsDataBreakpoints": True}},
                    )

            if not profile.requires_server:
                self.start_request = request
                self.has_started = True
                request.respond({})
                self._propagate_deferred_events()
                return

            # Let the client know that it can begin configuring the adapter.
            self.channel.send_event("initialized")

            self.start_request = request
            return messaging.NO_RESPONSE  # will respond on "configurationDone"

        return handle

    @_start_message_handler
    def launch_request(self, request, profile):
        from debugpy.adapter import launchers

        if self.session.id != 1 or len(servers.connections()):
            raise request.cant_handle('"attach" expected')

        debug_options = set(request("debugOptions", json.array(str)))

        # Handling of properties that can also be specified as legacy "debugOptions" flags.
        # If property is explicitly set to false, but the flag is in "debugOptions", treat
        # it as an error. Returns None if the property wasn't explicitly set either way.
        def property_or_debug_option(prop_name, flag_name):
            assert prop_name[0].islower() and flag_name[0].isupper()

            value = request(prop_name, bool, optional=True)
            if value == ():
                value = None

            if flag_name in debug_options:
                if value is False:
                    raise request.isnt_valid(
                        '{0}:false and "debugOptions":[{1}] are mutually exclusive',
                        json.repr(prop_name),
                        json.repr(flag_name),
                    )
                value = True

            return value

        # "pythonPath" is a deprecated legacy spelling. If "python" is missing, then try
        # the alternative. But if both are missing, the error message should say "python".
        python_key = "python"
        if python_key in request:
            if "pythonPath" in request:
                raise request.isnt_valid(
                    '"pythonPath" is not valid if "python" is specified'
                )
        elif "pythonPath" in request:
            python_key = "pythonPath"
        python = request(python_key, json.array(str, vectorize=True, size=(0,)))
        if not len(python):
            python = [sys.executable]

        python += request("pythonArgs", json.array(str, size=(0,)))
        request.arguments["pythonArgs"] = python[1:]
        request.arguments["python"] = python

        launcher_python = request("debugLauncherPython", str, optional=True)
        if launcher_python == ():
            launcher_python = python[0]

        program = module = code = console_script = ()
        if "program" in request:
            program = request("program", str)
            args = [program]
            request.arguments["processName"] = program
        if "module" in request:
            module = request("module", str)
            args = ["-m", module]
            request.arguments["processName"] = module
        if "code" in request:
            code = request("code", json.array(str, vectorize=True, size=(1,)))
            args = ["-c", "\n".join(code)]
            request.arguments["processName"] = "-c"
        if "consoleScript" in request:
            console_script = request("consoleScript", str)
            if not console_script.strip():
                raise request.isnt_valid('"consoleScript" must be a non-empty name')
            # Keep the name in the request, not in runInTerminal's shell arguments.
            args = ["--console-script"]
            request.arguments["processName"] = console_script

        num_targets = len(
            [x for x in (program, module, code, console_script) if x != ()]
        )
        if num_targets == 0:
            raise request.isnt_valid(
                'one of "program", "module", "code", or "consoleScript" must be specified'
            )
        elif num_targets != 1:
            raise request.isnt_valid(
                '"program", "module", "code", and "consoleScript" are mutually exclusive'
            )

        console = request(
            "console",
            json.enum(
                "internalConsole",
                "integratedTerminal",
                "externalTerminal",
                optional=True,
            ),
        )
        request.arguments["console"] = console
        console_title = request("consoleTitle", json.default("Python Debug Console"))

        # Propagate "args" via CLI so that shell expansion can be applied if requested.
        target_args = request("args", json.array(str, vectorize=True))
        args += target_args

        # If "args" was a single string rather than an array, shell expansion must be applied.
        shell_expand_args = len(target_args) > 0 and isinstance(
            request.arguments["args"], str
        )
        if shell_expand_args:
            if not self.capabilities["supportsArgsCanBeInterpretedByShell"]:
                raise request.isnt_valid(
                    'Shell expansion in "args" is not supported by the client'
                )
            if console == "internalConsole":
                raise request.isnt_valid(
                    'Shell expansion in "args" is not available for "console":"internalConsole"'
                )

        cwd = request("cwd", str, optional=True)
        if cwd == ():
            # If it's not specified, but we're launching a file rather than a module,
            # and the specified path has a directory in it, use that.
            cwd = None if program == () else (os.path.dirname(program) or None)

        sudo = bool(property_or_debug_option("sudo", "Sudo"))
        if sudo and sys.platform == "win32":
            raise request.cant_handle('"sudo":true is not supported on Windows.')

        terminal_launch_timeout = request(
            "terminalLaunchTimeout", _validate_terminal_launch_timeout
        )

        launcher_path = request("debugLauncherPath", _launcher_dir())
        adapter_host = request("debugAdapterHost", "127.0.0.1")

        try:
            servers.serve(adapter_host)
        except Exception as exc:
            raise request.cant_handle(
                "{0} couldn't create listener socket for servers: {1}",
                self.session,
                exc,
            )

        self.session.select_profile(profile)
        if not profile.requires_server:
            servers.dont_wait_for_first_connection()

        launchers.spawn_debuggee(
            self.session,
            request,
            [launcher_python],
            launcher_path,
            adapter_host,
            args,
            shell_expand_args,
            cwd,
            console,
            console_title,
            sudo,
            terminal_launch_timeout,
        )

    @_start_message_handler
    def attach_request(self, request, profile):
        host = request("host", str, optional=True)
        port = request("port", int, optional=True)
        listen = request("listen", dict, optional=True)
        connect = request("connect", dict, optional=True)
        pid = request("processId", (int, str), optional=True)
        sub_pid = request("subProcessId", int, optional=True)
        sudo = request("sudo", bool, optional=True)
        linux_attach_prefer_lldb = request("linuxAttachPreferLldb", False)

        # sudo is only valid for attach-by-PID and not on Windows
        if sudo and pid == ():
            raise request.isnt_valid('"sudo" is only valid with "processId"')
        if sudo and sys.platform == "win32":
            raise request.cant_handle('"sudo":true is not supported on Windows.')

        if host != () or port != ():
            if listen != ():
                raise request.isnt_valid(
                    '"listen" and "host"/"port" are mutually exclusive'
                )
            if connect != ():
                raise request.isnt_valid(
                    '"connect" and "host"/"port" are mutually exclusive'
                )
        if listen != ():
            if connect != ():
                raise request.isnt_valid(
                    '"listen" and "connect" are mutually exclusive'
                )
            if pid != ():
                raise request.isnt_valid(
                    '"listen" and "processId" are mutually exclusive'
                )
            if sub_pid != ():
                raise request.isnt_valid(
                    '"listen" and "subProcessId" are mutually exclusive'
                )
        if pid != () and sub_pid != ():
            raise request.isnt_valid(
                '"processId" and "subProcessId" are mutually exclusive'
            )

        if pid != ():
            if not isinstance(pid, int):
                try:
                    pid = int(pid)
                except ValueError:
                    raise request.isnt_valid('"processId" must be parseable as int')
            debugpy_args = request("debugpyArgs", json.array(str))
            if (
                linux_attach_prefer_lldb
                and "--linux-attach-prefer-lldb" not in debugpy_args
            ):
                debugpy_args = debugpy_args + ["--linux-attach-prefer-lldb"]

        if listen != ():
            if servers.is_serving():
                raise request.isnt_valid(
                    'Multiple concurrent "listen" sessions are not supported'
                )
            host = listen("host", sockets.get_default_localhost())
            port = listen("port", int)
            restart_requested = request("restart", False)
            access_token = adapter.access_token
            adapter.access_token = None
            try:
                host, port = servers.serve(host, port)
            except (OSError, RuntimeError) as exc:
                adapter.access_token = access_token
                raise request.cant_handle("{0}", exc)
            self.restart_requested = restart_requested
        else:
            if not servers.is_serving():
                servers.serve()
            host, port = sockets.get_address(servers.listener)

        self.session.select_profile(profile)

        # There are four distinct possibilities here.
        #
        # If "processId" is specified, this is attach-by-PID. We need to inject the
        # debug server into the designated process, and then wait until it connects
        # back to us. Since the injected server can crash, there must be a timeout.
        #
        # If "subProcessId" is specified, this is attach to a known subprocess, likely
        # in response to a "debugpyAttach" event. If so, the debug server should be
        # connected already, and thus the wait timeout is zero.
        #
        # If "listen" is specified, this is attach-by-socket with the server expected
        # to connect to the adapter via debugpy.connect(). There is no PID known in
        # advance, so just wait until the first server connection indefinitely, with
        # no timeout.
        #
        # If "connect" is specified, this is attach-by-socket in which the server has
        # spawned the adapter via debugpy.listen(). There is no PID known to the client
        # in advance, but the server connection should be either be there already, or
        # the server should be connecting shortly, so there must be a timeout.
        #
        # In the last two cases, if there's more than one server connection already,
        # this is a multiprocess re-attach. The client doesn't know the PID, so we just
        # connect it to the oldest server connection that we have - in most cases, it
        # will be the one for the root debuggee process, but if it has exited already,
        # it will be some subprocess.
        injection_status = None
        with contextlib.ExitStack() as cleanup:
            if pid != ():

                def on_output(category, output):
                    self.channel.send_event(
                        "output",
                        {
                            "category": category,
                            "output": output,
                        },
                    )

                injection_diagnostics = servers.InjectionDiagnostics()

                def close_injection():
                    # The gate closes before joining helpers; no joins or control
                    # I/O may hold the Session needed by incoming connections.
                    with self.session.unlocked():
                        injection_diagnostics.close()

                cleanup.callback(close_injection)
                if self.session.pid_attach_attempt is not None:
                    self.session.pid_attach_attempt.cancel()
                self.session.pid_attach_request = request
                try:
                    injection_status = servers.InjectionStatus()
                    with self.session.unlocked():
                        actual_pid = servers.inject(
                            pid,
                            debugpy_args,
                            on_output,
                            self.session,
                            sudo,
                            diagnostics=injection_diagnostics,
                            on_error=injection_status.fail,
                            request=request,
                        )
                except Exception as exc:
                    log.swallow_exception()
                    message = "Error when trying to attach to PID:\n{}".format(exc)
                    error = request.cant_handle("{0}", message)
                    self.session.finalize(message)
                    raise error from exc

                attachment = injection_diagnostics.attachment
                timeout = attachment.attempt.remaining()
                # Use the actual (resolved) PID for the connection predicate.
                # On Windows, the stub launcher's PID may differ from the real interpreter.
                effective_pid = actual_pid if actual_pid is not None else pid
                pred = lambda conn: (
                    conn.pid == effective_pid
                    and conn.pid_attach == attachment.attempt.correlation()
                )
            else:
                if sub_pid == ():
                    pred = lambda conn: True
                    timeout = common.PROCESS_SPAWN_TIMEOUT if listen == () else None
                else:
                    pred = lambda conn: conn.pid == sub_pid
                    timeout = 0

            with self.session.unlocked():
                self.channel.send_event(
                    "debugpyWaitingForServer", {"host": host, "port": port}
                )
                conn = servers.wait_for_connection(
                    self.session, pred, timeout, injection_status
                )
            if conn is not None and pid != ():
                with self.session.unlocked():
                    attachment.wait()
                try:
                    conn.attach_to_session(
                        self.session, pid_attach=attachment, request=request
                    )
                except ValueError as exc:
                    raise request.cant_handle("{0}", str(exc))
                self.session.pid_attach_attempt = None
                self.session.pid_attach_request = None
        if conn is None:
            if sub_pid != ():
                # If we can't find a matching subprocess, it's not always an error -
                # it might have already exited, or didn't even get a chance to connect.
                # To prevent the client from complaining, pretend that the "attach"
                # request was successful, but that the session terminated immediately.
                request.respond({})
                self.session.finalize(
                    'No known subprocess with "subProcessId":{0}'.format(sub_pid)
                )
                return

            message = (
                "Timed out waiting for debug server to connect."
                if timeout
                else "There is no debug server connected to this adapter."
            )
            if pid != ():
                details = injection_diagnostics.format(wait_for_output=True)
                if details:
                    message += "\n" + details
            raise request.cant_handle("{0}", message)

        if pid == ():
            try:
                conn.attach_to_session(self.session)
            except ValueError:
                raise request.cant_handle("{0} is already being debugged.", conn)

    @message_handler
    def configurationDone_request(self, request):
        if self.start_request is None or self.has_started:
            request.cant_handle(
                '"configurationDone" is only allowed during handling of a "launch" '
                'or an "attach" request'
            )

        configured = False
        try:
            self.has_started = True
            try:
                result = self.session.require_server().channel.delegate(request)
            except messaging.NoMoreMessages:
                # Server closed connection before we could receive the response to
                # "configurationDone" - this can happen when debuggee exits shortly
                # after starting. It's not an error, but we can't do anything useful
                # here at this point, either, so just bail out.
                request.respond({})
                self.start_request.respond({})
                self.session.finalize(
                    "{0} disconnected before responding to {1}".format(
                        self.server,
                        json.repr(request.command),
                    )
                )
                return
            else:
                request.respond(result)
                configured = True
        except messaging.MessageHandlingError as exc:
            self.start_request.cant_handle(str(exc))
        finally:
            if self.start_request.response is None:
                self.start_request.respond({})
                if configured:
                    self.session.finish_replacement_attach()
                self._propagate_deferred_events()

        # Notify the client of any child processes of the debuggee that aren't already
        # being debugged. Use ancestry walk to handle intermediate launcher stubs
        # (e.g. Windows venv python.exe) between the debuggee and its children.
        session_pid = self.session.pid
        for conn in servers.connections():
            if conn.server is not None or not conn.can_attach:
                continue
            if conn.ppid == session_pid:
                self.notify_of_subprocess(conn)
            elif conn.ppid is not None:
                # Check if the conn's ppid is a descendant of session_pid via
                # intermediate stubs (not is_first_server=True since these are
                # already-connected extra servers).
                if (
                    servers._find_parent_session(conn.ppid, is_first_server=False)
                    is self.session
                ):
                    self.notify_of_subprocess(conn)

    @message_handler
    def evaluate_request(self, request):
        propagated_request = self.session.require_server().channel.propagate(request)

        def handle_response(response):
            try:
                request.respond(response.body)
            except messaging.JsonIOError:
                log.swallow_exception(
                    "{0} disconnected before its evaluate response could be sent.",
                    self,
                    level="warning",
                )

        propagated_request.on_response(handle_response)

        return messaging.NO_RESPONSE

    @message_handler
    def pause_request(self, request):
        request.arguments["threadId"] = "*"
        return self.session.require_server().channel.delegate(request)

    @message_handler
    def continue_request(self, request):
        if self.client_id in ("visualstudio", "vsformac"):
            request.arguments["threadId"] = "*"
            request.arguments["singleThread"] = False

        try:
            return self.session.require_server().channel.delegate(request)
        except messaging.NoMoreMessages:
            # The debuggee can sometimes exit before the queued "continue"
            # response gets sent. A failed "continue" response indicating that
            # the server disconnected should be treated as success.
            return {
                "allThreadsContinued": not request.arguments.get("singleThread", False)
            }

    @message_handler
    def debugpySystemInfo_request(self, request):
        result = {"debugpy": {"version": debugpy.__version__}}
        if self.server:
            try:
                server_info = self.server.channel.request("debugpyServerInfo")
            except Exception:
                # If the server has already disconnected, or couldn't handle it,
                # report what we've got.
                pass
            else:
                result.update(server_info)
        return result

    @message_handler
    def cancel_request(self, request):
        # Active cancellable waits (such as terminal launcher startup) observe
        # incoming "cancel" requests from the parser thread and unblock before
        # this handler runs. Per DAP, respond successfully even if the target
        # request or progress already completed.
        return {}

    @message_handler
    def terminate_request(self, request):
        # If user specifically requests to terminate, it means that they don't want
        # debug session auto-restart kicking in.
        self.restart_requested = False

        if self._forward_terminate_request:
            # The server interrupts once, then forcefully exits on a second request.
            return self.session.require_server().channel.delegate(request)

        self.session.finalize('client requested "terminate"', terminate_debuggee=True)
        return {}

    @message_handler
    def disconnect_request(self, request):
        # If user specifically requests to disconnect, it means that they don't want
        # debug session auto-restart kicking in.
        self.restart_requested = False

        terminate_debuggee = request("terminateDebuggee", bool, optional=True)
        if terminate_debuggee == ():
            terminate_debuggee = None
        self.session.finalize('client requested "disconnect"', terminate_debuggee)
        try:
            request.respond({})
        except messaging.JsonIOError:
            log.swallow_exception(
                "{0} disconnected before its disconnect response could be sent.",
                self,
                level="warning",
            )
            return messaging.NO_RESPONSE
        finally:
            try:
                if self.using_stdio:
                    # A stdio client cannot reconnect, so retire every server connection.
                    try:
                        servers.stop_serving()
                    finally:
                        log.info(
                            "{0} disconnected from stdio; closing remaining server connections.",
                            self,
                        )
                        for conn in servers.connections():
                            try:
                                conn.channel.close()
                            except Exception:
                                log.swallow_exception()
            finally:
                try:
                    self.channel.close()
                except Exception:
                    log.swallow_exception(level="warning")

    @override
    def disconnect(self):
        super().disconnect()

    def report_sockets(self):
        if self.session.is_finalizing or not self.is_connected:
            return False

        socks = [
            {
                "host": host,
                "port": port,
                "internal": listener is not clients.listener,
            }
            for listener in [clients.listener, launchers.listener, servers.listener]
            if listener is not None
            for (host, port) in [sockets.get_address(listener)]
        ]
        try:
            self.channel.send_event("debugpySockets", {"sockets": socks})
        except messaging.JsonIOError:
            log.swallow_exception(
                "{0} disconnected while reporting sockets.", self, level="warning"
            )
            return False
        return True

    def notify_of_subprocess(self, conn, *, accepting=False):
        """Return whether the offer was sent or deferred until configurationDone."""
        log.info("{1} is a subprocess of {0}.", self, conn)
        with self.session:
            if self.session.is_finalizing or not self.is_connected:
                return False
            if (
                self.start_request is not None
                and "processId" in self.start_request.arguments
            ):
                log.warning(
                    "Not reporting subprocess for {0}, because the parent process "
                    'was attached to using "processId" rather than "port".',
                    self.session,
                )
                return False
            if accepting:
                conn.allow_attach()
            if not conn.can_attach or conn.server is not None:
                return False
            if self.start_request is None or conn in self.known_subprocesses:
                return True

            log.info("Notifying {0} about {1}.", self, conn)
            body = dict(self.start_request.arguments)
            for key in (
                "processId",
                "listen",
                "preLaunchTask",
                "postDebugTask",
                "request",
                "restart",
                "args",
                "processName",
                "pythonArgs",
            ):
                body.pop(key, None)
            if body.get("onTerminate") == "SIGTERM":
                del body["onTerminate"]

            # Label the subprocess with its multiprocessing process name when
            # meaningful, e.g. "Process-1 [1234]". See microsoft/debugpy#1377.
            process_name = getattr(conn, "process_name", None)
            if process_name and process_name != "MainProcess":
                body["name"] = "{0} [{1}]".format(process_name, conn.pid)
            else:
                body["name"] = "Subprocess {0}".format(conn.pid)
            body["subProcessId"] = conn.pid

            host = body.pop("host", None)
            port = body.pop("port", None)
            if "connect" not in body:
                body["connect"] = {}
            if "host" not in body["connect"]:
                body["connect"]["host"] = host or sockets.get_default_localhost()
            if "port" not in body["connect"]:
                if port is None:
                    _, port = sockets.get_address(listener)
                body["connect"]["port"] = port

            # Keep the offer ordered before session termination without waiting
            # for the IDE's response on the accept worker.
            if self.capabilities["supportsStartDebuggingRequest"]:
                offer = self.channel.send_request(
                    "startDebugging", {"request": "attach", "configuration": body}
                )
                if conn.replaces is not None:

                    def finish_rejected_offer(response):
                        if not response.success:
                            conn.cancel_unclaimed_replacement()

                    offer.on_response(finish_rejected_offer)
            else:
                body["request"] = "attach"
                self.channel.send_event("debugpyAttach", body)
            self.known_subprocesses.add(conn)
            self.session.notify_changed()
            return True


def serve(host, port):
    global listener
    sockets.enforce_listen_policy(
        "the debug adapter client listener",
        host,
        has_access_token=adapter.access_token is not None,
    )
    listener = sockets.serve("Client", Client, host, port)
    sessions.report_sockets()
    return sockets.get_address(listener)


def stop_serving():
    global listener
    if listener is not None:
        try:
            listener.close()
        except Exception:
            log.swallow_exception(level="warning")
        listener = None
    sessions.report_sockets()
