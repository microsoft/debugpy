# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.


from __future__ import annotations

import atexit
import io
import os
import signal
import sys
import threading
from collections.abc import Callable

from debugpy import common
from debugpy.common import capabilities
from debugpy.common import json, log, messaging, sockets
from debugpy.common._real_threading import RealCondition
from debugpy.common.configuration import (
    DictKeyOrder,
    parse_on_terminate,
    validate_adjust_breakpoint_lines,
    validate_dict_key_order,
    validate_integration_options,
    validate_prioritize_tensor_metadata,
)
from debugpy.common.messaging import Request
from debugpy.common.util import IDMap, tokens_equal
from debugpy.server import new_dap_id, parent_process, process_name
from debugpy.server.autoreload import AutoReload, Settings, parse_settings
from debugpy.server.debugger_properties import DEFAULT_DEBUGGER_PROPERTIES, PROPERTY_NAMES
from debugpy.server.execution import DebugExecution
from debugpy.server.frameworks.template_sources import TemplateSources
from debugpy.server.frameworks.templates import TemplateLocations
from debugpy.server.gui import GuiSession, GuiSettings
from debugpy.server.inspect.repl import load_rich_formatter
from debugpy.server.modules import ModuleRegistry
from debugpy.server.memory import BytesRegistry
from debugpy.server.source_paths import SourcePaths
from debugpy.server.source_mapping import SourceMaps
from debugpy.server.sources import SourceRegistry
from debugpy.server.tracing import Breakpoint, FunctionBreakpoint, tracer, _cvar
from debugpy.server.tracing._state import changing_breakpoint_bindings
from debugpy.server.tracing.exception_handler import parse_break_on_system_exit

from debugpy.server.adapters._breakpoints import _BreakpointsHandlers
from debugpy.server.adapters._execution import _ExecutionControlHandlers
from debugpy.server.adapters._inspection import _InspectionHandlers


class Adapter(_BreakpointsHandlers, _ExecutionControlHandlers, _InspectionHandlers):
    """Represents the debug adapter connected to this debug server."""

    class _RedirectToOutputEvent:
        def __init__(
            self,
            adapter: "Adapter",
            category: str,
            encoding: str | None,
            original_stream,
        ):
            self._adapter = adapter
            self._category = category
            self._original_stream = original_stream
            self.encoding = encoding or os.environ.get("PYTHONIOENCODING") or "utf-8"
            self._lock = threading.RLock()
            self._writing = False
            self.buffer = self._Buffer(self)

        class _Buffer:
            def __init__(self, parent: "Adapter._RedirectToOutputEvent"):
                self._parent = parent

            def write(self, data):
                return self._parent.write(data)

            def flush(self):
                return self._parent.flush()

        def write(self, s):
            if not s:
                return 0

            if isinstance(s, bytes):
                s = s.decode(self.encoding, errors="replace")
            else:
                s = str(s)

            with self._lock:
                if self._writing:
                    return 0
                self._writing = True
                try:
                    adapter = self._adapter
                    channel = adapter.channel
                    if channel is not None:
                        with channel:
                            if adapter._output_redirection_active:
                                if (
                                    Adapter.connected_event.is_set()
                                    and Adapter.instance is adapter
                                ):
                                    channel.send_event(
                                        "output",
                                        {"category": self._category, "output": s},
                                    )
                                return len(s)
                    elif adapter._output_redirection_active:
                        log.info(
                            "Cannot redirect {0}: adapter channel is unavailable.",
                            self._category,
                        )
                    if self._original_stream is not None:
                        return self._original_stream.write(s)
                    log.info(
                        "Original {0} stream is unavailable after redirection.",
                        self._category,
                    )
                finally:
                    self._writing = False
            return len(s)

        def flush(self):
            return None

        def isatty(self):
            return False

        # The following make the redirector behave like a standard text stream
        # (io.IOBase), so user code that uses sys.stdout/sys.stderr as a context
        # manager or queries its capabilities keeps working while debugging.
        # See microsoft/debugpy#1406 - e.g. `with sys.stdout: ...` (as bandit does)
        # raised AttributeError because __enter__/__exit__ were missing.
        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            # Unlike a real file, exiting the block must not close the debug
            # output stream, since it is shared for the lifetime of the session.
            return False

        def writable(self):
            return True

        def readable(self):
            return False

        def seekable(self):
            return False

        def fileno(self):
            raise io.UnsupportedOperation("fileno")

        @property
        def closed(self):
            return False

    class Capabilities(capabilities.Capabilities):
        PROPERTIES = {"supportsMemoryReferences": False}

    class Expectations(capabilities.Capabilities):
        PROPERTIES = {
            "locale": "en-US",
            "linesStartAt1": True,
            "columnsStartAt1": True,
            "pathFormat": json.enum("path", optional=True),  # we don't support "uri"
        }

    instance = None
    """If debug adapter is connected, the Adapter instance for it; otherwise, None."""

    connected_event = threading.Event()
    """Set after configuration and startup publication complete for this session."""

    _readiness_condition = RealCondition()
    # Pending waits observe a completed configuration even after disconnect.
    _readiness_generation = 0
    _cancel_client_wait: Callable[[], None] | None = None

    channel = None
    """DAP message channel to the adapter."""

    adapter_access_token = None
    """Access token that this server must use to authenticate with the adapter."""

    server_access_token = None
    """Access token that the adapter must use to authenticate with this server."""

    parent_session_pid = None
    """Override for the parent process id reported to the adapter, so that this
    process can be associated with a specific debug session even when it is not a
    direct child of the parent process being debugged."""

    _is_initialized: bool = False
    _has_started: bool = False
    _client_id: str = None
    _capabilities: Capabilities = None
    _expectations: Expectations = None
    _start_request: messaging.Request = None
    _goto_targets_map: IDMap = IDMap(new_dap_id)
    _source_paths: SourcePaths | None = None
    _source_maps: SourceMaps | None = None
    _sources: SourceRegistry | None = None
    _template_sources: TemplateSources | None = None
    _auto_reload: AutoReload | None = None
    _auto_reload_settings: Settings | None = None
    _gui_settings = GuiSettings()
    _on_terminate: str = "kill"
    _dict_key_order: DictKeyOrder = "insertion"
    _prioritize_tensor_metadata: bool = False
    _debug_console_breakpoints: bool = False
    _adjust_breakpoint_lines: bool = True
    _interrupt_requested: bool = False
    _debugger_properties = DEFAULT_DEBUGGER_PROPERTIES

    _subprocess_startup_done: threading.Event | None = None
    _subprocess_configured = False
    _in_process = False

    def __init__(
        self,
        stream: messaging.JsonIOStream,
        *,
        subprocess_bootstrap=False,
        in_process=False,
    ):
        self._pid = os.getpid()
        self._in_process = in_process
        if in_process:
            self.adapter_access_token = self.server_access_token = None
            self.parent_session_pid = None
        # Windows parent inspection imports modules; do it before the daemon
        # message handler starts so interpreter shutdown cannot interrupt them.
        self._windows_parent_pid = (
            parent_process.get_parent_pid()
            if sys.platform == "win32" and self.parent_session_pid is None
            else None
        )
        if subprocess_bootstrap:
            self._subprocess_startup_done = threading.Event()
        self._is_initialized = False
        self._has_started = False
        self._client_id = None
        self._capabilities = None
        self._expectations = None
        self._memory = BytesRegistry()
        self._start_request = None
        self._tracer = tracer
        self._execution: DebugExecution = tracer
        self._debugger_properties = DEFAULT_DEBUGGER_PROPERTIES
        self._reported_modules: set[int] = set()
        self._modules = ModuleRegistry()
        self._path_mapper = None
        self._source_paths = None
        self._source_maps = SourceMaps()
        self._auto_reload = None
        self._auto_reload_settings = None
        self._on_terminate = "kill"
        self._dict_key_order: DictKeyOrder = "insertion"
        self._prioritize_tensor_metadata: bool = False
        self._debug_console_breakpoints = False
        self._adjust_breakpoint_lines: bool = True
        self._interrupt_requested = False
        self._send_telemetry = False
        self._goto_targets_map = IDMap(new_dap_id)
        self._template_sources = TemplateSources()
        self._sources = SourceRegistry(templates=self._template_sources)

        self._redirect_output = False
        self._output_redirection_active = False
        self._original_stdout = None
        self._original_stderr = None

        self.channel = messaging.JsonMessageChannel(stream, self)
        self._template_locations = TemplateLocations(self.channel)
        self.channel._on_request_handled = self._on_request_handled
        if in_process:
            # Publish before starting the reader: even an immediate EOF must
            # tear down the current session, not race with its publication.
            assert Adapter.instance is None
            Adapter.instance = self
        try:
            self.channel.start()
        except BaseException:
            if in_process:
                Adapter.instance = None
            raise

    def _on_request_handled(self, command: str, elapsed_ms: float):
        """Log and optionally report request processing time as DAP telemetry."""
        log.info("Request {0} handled in {1:.2f} ms", command, elapsed_ms)
        # Only send DAP telemetry events when explicitly enabled by the client.
        if not self._send_telemetry:
            return
        # Only report requests taking at least 50 ms.
        if elapsed_ms < 50:
            return
        try:
            if self.channel is not None and not self.channel._closed:
                self.channel.send_event(
                    "output",
                    {
                        "category": "telemetry",
                        "output": "request_handled",
                        "data": {
                            "command": command,
                            "elapsedMs": round(elapsed_ms, 2),
                        },
                    },
                )
        except Exception:
            # Telemetry is best-effort and must never break request handling.
            pass

    @classmethod
    def connect(
        cls,
        host,
        port,
        *,
        server_access_token=None,
        adapter_access_token=None,
        parent_session_pid=None,
        subprocess_bootstrap=False,
        timeout=None,
    ) -> "Adapter":
        assert cls.instance is None
        log.info("Connecting to adapter at {0}:{1}", host, port)
        sock = sockets.create_client_for_host(host)
        try:
            if timeout is not None:
                sock.settimeout(timeout)
            sock.connect((host, port))
            stream = messaging.JsonIOStream.from_socket(sock, "Adapter")
        except BaseException:
            sock.close()
            raise

        cls.server_access_token = server_access_token
        cls.adapter_access_token = adapter_access_token
        cls.parent_session_pid = parent_session_pid
        adapter = Adapter(stream, subprocess_bootstrap=subprocess_bootstrap)
        cls.instance = adapter
        return adapter

    @classmethod
    def _tracing_engine(cls, adapter: "Adapter | None" = None):
        current = adapter if adapter is not None else cls.instance
        current_tracer = getattr(current, "_tracer", None)
        engine = getattr(current_tracer, "_engine", None)
        return engine if engine is not None else tracer._engine

    def wait_for_subprocess_startup(self) -> bool:
        startup_done = self._subprocess_startup_done
        assert startup_done is not None
        engine = self._tracing_engine(self)
        previous = engine.suspend_current_thread_tracing()
        try:
            startup_done.wait()
            return self._subprocess_configured
        finally:
            engine.resume_current_thread_tracing(previous)

    @classmethod
    def wait_for_client(cls) -> bool:
        """Wait for a configured client, returning False if canceled."""
        cancelled = False

        def cancel():
            nonlocal cancelled
            cancelled = True

        engine = cls._tracing_engine()
        previous = engine.suspend_current_thread_tracing()
        try:
            with cls._readiness_condition:
                generation = cls._readiness_generation
                cls._cancel_client_wait = cancel
                cls._readiness_condition.wait_for(
                    lambda: (
                        cancelled
                        or cls.connected_event.is_set()
                        or cls._readiness_generation != generation
                    )
                )
                return not cancelled
        finally:
            engine.resume_current_thread_tracing(previous)

    @classmethod
    def cancel_wait_for_client(cls):
        engine = cls._tracing_engine()
        previous = engine.suspend_current_thread_tracing()
        try:
            with cls._readiness_condition:
                cancel = cls._cancel_client_wait
                if cancel is None:
                    raise RuntimeError("wait_for_client() must be called first")
                cancel()
                cls._readiness_condition.notify_all()
        finally:
            engine.resume_current_thread_tracing(previous)

    @classmethod
    def is_client_connected(cls) -> bool:
        adapter = cls.instance
        if adapter is None:
            return False
        engine = cls._tracing_engine(adapter)
        previous = engine.suspend_current_thread_tracing()
        try:
            with adapter.channel:
                return cls.connected_event.is_set()
        finally:
            engine.resume_current_thread_tracing(previous)

    @classmethod
    def reset_readiness_after_fork(cls):
        cls._readiness_condition = RealCondition()
        cls._readiness_generation = 0
        cls._cancel_client_wait = None
        cls.connected_event._cond = RealCondition()
        cls.connected_event.clear()

    def debugpyAuthorize_request(self, request: Request):
        if self.server_access_token is not None:
            server_token = request("debugServerAccessToken", str, optional=True)
            if not tokens_equal(self.server_access_token, server_token):
                raise request.cant_handle("Invalid access token")
        return {
            "clientAccessToken": self.adapter_access_token,
        }

    # Back-compat alias for older adapters.
    pydevdAuthorize_request = debugpyAuthorize_request

    def request(self, request: Request):
        raise request.cant_handle("Unsupported request: {0}", request.command)

    def setDebuggerProperty_request(self, request: Request):
        arguments = request.arguments
        try:
            properties = self._debugger_properties.update(arguments)
        except ValueError as exc:
            raise request.isnt_valid("{0}", str(exc))

        ignored = sorted(arguments.keys() - PROPERTY_NAMES)
        if ignored:
            log.debug("Ignoring unsupported debugger property names: {0}", ignored)
        if (arguments.get("dontTraceStartPatterns") is None) != (
            arguments.get("dontTraceEndPatterns") is None
        ):
            log.debug("Keeping tracing patterns: both non-null lists are required.")

        mapper = self._path_mapper
        if mapper is not None and properties.client_os is not None:
            mapper = mapper.with_client_os(properties.client_os)
        with changing_breakpoint_bindings(
            needs_lines=properties.trace_patterns
            != self._debugger_properties.trace_patterns
            and bool(Breakpoint._all),
        ):
            if mapper is not self._path_mapper:
                self._path_mapper = mapper
                if self._source_paths is not None:
                    self._source_paths.reconfigure(mapper)
                if self._sources is not None:
                    self._sources.reconfigure(mapper, self._source_paths)
            self._debugger_properties = properties
            changed_patterns = self._tracer._set_debugger_properties_locked(properties)
        if changed_patterns:
            self._tracer._engine.on_trace_patterns_changed()
        self._send_source_events()
        return {}

    def debugpyServerInfo_request(self, request: Request):
        from debugpy.server import api

        pid_attach = api._pid_attach_server_info(
            None if request is None else request("pidAttachVersion", int, optional=True)
        )

        def version_str(v):
            return f"{v.major}.{v.minor}.{v.micro}{v.releaselevel}{v.serial}"

        display_name, multiprocessing_name = process_name.get_process_names()
        process = {
            "bitness": 64 if sys.maxsize > 2**32 else 32,
            "executable": sys.executable,
            "name": display_name,
            "pid": os.getpid(),
            "ppid": (
                self.parent_session_pid
                if self.parent_session_pid is not None
                else (
                    self._windows_parent_pid
                    if self._windows_parent_pid is not None
                    else parent_process.get_parent_pid()
                )
            ),
        }
        if multiprocessing_name is not None:
            process["processName"] = multiprocessing_name

        impl = sys.implementation
        info = {
            "process": process,
            "platform": {
                "name": sys.platform,
            },
            "python": {
                "version": version_str(sys.version_info),
                "implementation": {
                    "name": impl.name,
                    "version": version_str(impl.version),
                    "description": f"{impl.name} {version_str(impl.version)}",
                },
            },
        }
        if pid_attach is not None:
            info["pidAttach"] = pid_attach
        if self._subprocess_startup_done is not None:
            info["subprocessBootstrap"] = True
        return info

    def debugpyAttachAccepted_request(self, request: Request):
        from debugpy.server import api

        candidate = request("pidAttach", dict)
        api._pid_attach_accepted(dict(candidate))
        return {"pidAttach": dict(candidate)}

    # Back-compat alias for older adapters.
    pydevdSystemInfo_request = debugpyServerInfo_request

    def initialize_request(self, request: Request):
        if self._is_initialized:
            raise request.isnt_valid("Session is already initialized")

        self._template_locations.close()
        self._template_locations = TemplateLocations(self.channel)
        if self._template_sources is not None:
            self._template_sources.close()
        self._template_sources = TemplateSources()

        # Restore Adapter.instance — it was cleared by _reset_session_state()
        # during a previous disconnect, but the channel/connection survived.
        # This is the reattach path: same Adapter object, new DAP session.
        if Adapter.instance is None:
            Adapter.instance = self

        self._client_id = request("clientID", "")
        self._capabilities = self.Capabilities(None, request)
        self._expectations = self.Expectations(None, request)
        locale = request.arguments.get("locale")
        self._client_language = (
            locale.partition("-")[0].lower() if isinstance(locale, str) else ""
        )
        with _cvar:
            memory = getattr(self, "_memory", None)
            if memory is not None:
                memory.close()
            self._memory = BytesRegistry()
        self._is_initialized = True
        return {
            **capabilities.CAPABILITIES,
            "supportsDataBreakpoints": self._execution.supports_data_breakpoints,
        }

    def _handle_start_request(self, request: Request):
        if not self._is_initialized:
            raise request.isnt_valid("Session is not initialized")
        if self._start_request is not None:
            raise request.isnt_valid("Session is already started")

        try:
            validate_integration_options(request.arguments)
            auto_reload_settings = parse_settings(request.arguments)
        except ValueError as exc:
            raise request.isnt_valid("{0}", str(exc))

        on_terminate = parse_on_terminate(request)
        if on_terminate != "kill":
            try:
                self._tracer.check_main_thread_interrupt_support(on_terminate)
            except RuntimeError as exc:
                raise request.cant_handle("{0}", str(exc))

        from debugpy.server import api

        gui_settings = GuiSettings(
            request.arguments.get("qt", api._config["qt"]),
            request.arguments.get("guiEventLoop", api._config["guiEventLoop"]),
        )
        try:
            gui_settings.check_dependencies()
        except ValueError as exc:
            raise request.cant_handle("{0}", str(exc))

        resolve_symlinks = request("resolveSymlinks", True)
        debug_options = request("debugOptions", json.array(str), optional=True)
        if debug_options == ():
            debug_options = []
        assert isinstance(debug_options, list)
        redirect_output = request("redirectOutput", bool, optional=True)
        if redirect_output == ():
            redirect_output = api._config["redirectOutput"]
        output_redirected = request("isOutputRedirected", False)
        self._redirect_output = not output_redirected and (
            redirect_output or "RedirectOutput" in debug_options
        )

        # Set up path mapping early — before setBreakpoints is called
        path_mappings = request("pathMappings", json.array(), optional=True)
        client_mappings_supplied = "pathMappings" in request.arguments
        if not client_mappings_supplied:
            path_mappings = api._config["pathMappings"]
        remote_root = api.session_remote_root()
        client_os = request("clientOS", str, optional=True)
        if client_os == ():
            client_os = self._debugger_properties.client_os
            for option in debug_options:
                if option == "WindowsClient":
                    client_os = "WINDOWS"
                elif option == "UnixClient":
                    client_os = "UNIX"
        try:
            properties = self._debugger_properties.update({"ideOS": client_os})
        except ValueError as exc:
            raise request.isnt_valid("{0}", str(exc))
        client_os = properties.client_os
        path_mapper = None
        if path_mappings:
            from debugpy.server.path_mapping import PathMapper

            try:
                path_mapper = PathMapper(
                    path_mappings, client_os=client_os, remote_root=remote_root
                )
            except ValueError as exc:
                raise request.isnt_valid("{0}", str(exc))

        self._path_mapper = path_mapper
        self._debugger_properties = properties
        self._tracer.configure_debugger_properties(properties)
        if not resolve_symlinks:
            self._source_paths = SourcePaths(path_mapper)
        # A server root alone does not identify a path the client can open.
        self._sources = SourceRegistry(
            path_mapper,
            self._source_paths,
            self._template_sources,
            remote_sources=bool(remote_root),
        )
        self._rich_repl_formatter = (
            load_rich_formatter()
            if request.arguments.get("debugConsoleFormatter") == "rich"
            else None
        )
        self._debug_console_breakpoints = bool(
            request.arguments.get("debugConsoleBreakpoints", False)
        )
        self._dict_key_order = validate_dict_key_order(
            request.arguments.get("dictKeyOrder", "insertion")
        )
        self._prioritize_tensor_metadata = validate_prioritize_tensor_metadata(
            request.arguments.get("prioritizeTensorMetadata", False)
        )
        self._variable_presentation = api.session_variable_presentation(
            request.arguments.get("variablePresentation", {})
        )
        self._adjust_breakpoint_lines = validate_adjust_breakpoint_lines(
            request.arguments.get("adjustBreakpointLines", True)
        )
        self._start_request = request
        self._auto_reload_settings = auto_reload_settings
        self._gui_settings = gui_settings
        self._on_terminate = on_terminate
        self._interrupt_requested = False

        self.channel.send_event("initialized")

        # Acknowledge the adapter's internal launch/attach request immediately.
        # The adapter defers its client-facing response until configurationDone.
        return {}

    def launch_request(self, request: Request):
        return self._handle_start_request(request)

    def attach_request(self, request: Request):
        return self._handle_start_request(request)

    def configurationDone_request(self, request: Request):
        if self._start_request is None or self._has_started:
            raise request.cant_handle(
                '"configurationDone" is only allowed during handling of a "launch" '
                'or an "attach" request'
            )

        gui = None
        try:
            settings = self._gui_settings
            if settings.qt != "none" or settings.event_loop != "none":
                gui = GuiSession(settings, self._tracer._engine, self.channel)
                self._tracer.set_gui_session(gui)
                gui.start()
            return self._finish_configuration(request)
        except BaseException:
            if gui is not None:
                self._tracer.close_gui_session(self.channel)
            raise

    def _finish_configuration(self, request: Request):
        if self._redirect_output:
            self._enable_output_redirection()

        # Extract configuration options from launch/attach request and update api._config
        # so the tracer can read them when needed
        from debugpy.server import api

        self._tracer.break_on_system_exit = parse_break_on_system_exit(
            self._start_request.arguments.get("breakOnSystemExit")
        )

        # Extract breakOnSystemExitZero if present
        break_on_system_exit_zero = self._start_request(
            "breakOnSystemExitZero", bool, optional=True
        )
        if break_on_system_exit_zero != ():
            api._config["breakOnSystemExitZero"] = break_on_system_exit_zero

        # Extract django if present
        django = self._start_request("django", bool, optional=True)
        if django != ():
            api._config["django"] = django

        # Extract jinja if present
        jinja = self._start_request("jinja", bool, optional=True)
        if jinja != ():
            api._config["jinja"] = jinja

        # Extract showReturnValue if present
        show_return_value = self._start_request("showReturnValue", bool, optional=True)
        if show_return_value != ():
            api._config["showReturnValue"] = show_return_value

        # Extract stopOnEntry if present
        stop_on_entry = self._start_request("stopOnEntry", bool, optional=True)
        if stop_on_entry != ():
            api._config["stopOnEntry"] = stop_on_entry

        # Extract justMyCode if present (defaults to True)
        just_my_code = self._start_request("justMyCode", bool, optional=True)
        if just_my_code != ():
            api._config["justMyCode"] = just_my_code
        else:
            api._config["justMyCode"] = True  # Default to True

        max_exc_frames = self._start_request(
            "maxExceptionStackFrames", int, optional=True
        )
        if max_exc_frames == ():
            max_exc_frames = api._config["maxExceptionStackFrames"]
        self._tracer.max_exception_stack_frames = max_exc_frames

        # Activate framework-specific debugging (Django, Jinja2, etc.)
        # This must happen after config extraction so api._config["django"]
        # is set correctly from the launch/attach request.
        from debugpy.server.frameworks import activate

        activate(api._config, self)

        rules = api._config["rules"]
        if "rules" in self._start_request.arguments:
            rules = self._start_request("rules", json.array(json.object()))
        log.info("Processing exclude rules: {0}", rules)
        from debugpy.server.filtering import get_files_filtering

        filtering = get_files_filtering()
        errors = filtering.set_exclude_filters(rules)
        for error in errors:
            log.warning("Invalid exclude rule: {0}", error)
        log.info("Exclude filters set: {0} filters", len(filtering._exclude_filters))

        stepping_resumes_all = self._start_request(
            "steppingResumesAllThreads", bool, optional=True
        )
        self._tracer.stepping_resumes_all_threads = (
            True if stepping_resumes_all == () else stepping_resumes_all
        )
        stop_all = self._start_request(
            "stopAllThreadsOnSuspend", bool, optional=True
        )
        if stop_all == ():
            stop_all = None
        else:
            assert isinstance(stop_all, bool)
        self._tracer.stop_all_threads_on_suspend = stop_all

        send_telemetry = self._start_request("sendTelemetry", bool, optional=True)
        self._send_telemetry = send_telemetry if send_telemetry != () else False

        self._tracer.start()
        settings = self._auto_reload_settings
        if settings is not None and settings.enabled:
            watcher = AutoReload(
                settings,
                self._tracer,
                self._on_source_changed,
                self._report_auto_reload,
            )
            self._auto_reload = watcher
            try:
                watcher.start()
            except BaseException:
                watcher.close()
                self._auto_reload = None
                raise
        self._has_started = True

        process = {
            "name": process_name.get_process_name(),
            "startMethod": self._start_request.command,
            "isLocalProcess": True,
            "systemProcessId": os.getpid(),
            "pointerSize": sys.maxsize.bit_length(),
        }
        # Readiness checks use this lock too, so a client reacting to startup
        # cannot observe readiness still unset. Waiters are released only after
        # startup is published, since they may immediately exit the process.
        with self.channel:
            request.respond({})
            self.channel.send_event("process", process)
            with Adapter._readiness_condition:
                self.connected_event.set()
                Adapter._readiness_generation += 1
                Adapter._readiness_condition.notify_all()
            # Subprocess startup must remember a completed configuration even
            # if the broker immediately disconnects an unobserved subprocess.
            if self._subprocess_startup_done is not None:
                self._subprocess_configured = True
                self._subprocess_startup_done.set()

    def disconnect_request(self, request: Request):
        terminate_debuggee = request("terminateDebuggee", bool, optional=True)
        if terminate_debuggee is True:
            self._terminate_process(request)

        self._tracer.cancel_main_thread_interrupt()
        self._stop_auto_reload()
        self._tracer.close_gui_session(self.channel)
        self._disable_output_redirection()
        Breakpoint.clear()
        self._tracer.abandon_step()
        self._reset_session_state()
        if not self._in_process:
            self._tracer.resume()
            return {}

        channel = request.channel
        try:
            with channel:
                request.respond({})
                channel.close_write()
        except messaging.JsonIOError as exc:
            if exc.stream is not channel.stream:
                raise
            log.swallow_exception(
                "Client disconnected before the in-process disconnect reply.",
                level="info",
            )
        finally:
            try:
                # Leave channel closure to the parser observing transport EOF.
                channel.stream.close()
            finally:
                self._tracer.resume()
        return messaging.NO_RESPONSE

    def _reset_session_state(self):
        """Reset session state to allow reattach to the same process."""
        from debugpy.server import api
        from debugpy.server.filtering import get_files_filtering
        from debugpy.server.frameworks import deactivate

        with _cvar:
            memory = getattr(self, "_memory", None)
            if memory is not None:
                memory.close()
        self._tracer.cancel_main_thread_interrupt()
        self._stop_auto_reload()
        with Adapter._readiness_condition:
            self.connected_event.clear()
        tracer.stop_thread_reaper()
        self._tracer.break_on_system_exit = None
        self._tracer.max_exception_stack_frames = None
        self._debugger_properties = DEFAULT_DEBUGGER_PROPERTIES
        self._tracer.configure_debugger_properties(DEFAULT_DEBUGGER_PROPERTIES)
        self._tracer.stop_all_threads_on_suspend = None
        self._tracer._trace_paths.clear()
        get_files_filtering().set_exclude_filters([])
        self._template_locations.close()
        deactivate(self)
        if self._template_sources is not None:
            self._template_sources.close()
        self._is_initialized = False
        self._has_started = False
        self._start_request = None
        self._on_terminate = "kill"
        self._gui_settings = GuiSettings()
        self._interrupt_requested = False
        self._send_telemetry = False
        self._client_id = None
        self._client_language = ""
        self._capabilities = None
        self._expectations = None
        self._redirect_output = False
        self._rich_repl_formatter = None
        self._debug_console_breakpoints = False
        self._dict_key_order = "insertion"
        self._prioritize_tensor_metadata = False
        self._variable_presentation = None
        self._adjust_breakpoint_lines = True
        self._path_mapper = None
        self._source_paths = None
        if self._source_maps is not None:
            self._source_maps.clear()
        self._goto_targets_map = IDMap(new_dap_id)
        if self._sources is not None:
            self._sources.close()
        self._sources = None
        self._reported_modules = set()
        api._config["stopOnEntry"] = False
        api._settrace.called = False
        Adapter.instance = None
        FunctionBreakpoint.clear()
        self._tracer.reset_session_events()
        api._finish_startup_disconnect()
        log.info("Session state reset - ready for reattach")

    def _stop_auto_reload(self):
        watcher = self._auto_reload
        self._auto_reload = None
        self._auto_reload_settings = None
        if watcher is not None:
            watcher.close()

    def _report_auto_reload(self, message: str, important: bool):
        channel = self.channel
        assert channel is not None
        try:
            channel.send_event(
                "output",
                {
                    "category": "important" if important else "console",
                    "output": message,
                },
            )
        except messaging.JsonIOError as exc:
            if exc.stream is not channel.stream or (
                not isinstance(exc, messaging.NoMoreMessages)
                and not isinstance(exc.cause, OSError)
            ):
                raise
            log.warning("autoReload output channel closed: {0}", exc)
            channel.close()

    def terminate_request(self, request: Request):
        if self._on_terminate != "kill":
            if self._interrupt_requested:
                self._terminate_process(request)
                return

            def acknowledge():
                request.respond({})
                self._interrupt_requested = True

            try:
                signum = (
                    signal.SIGTERM if self._on_terminate == "SIGTERM" else signal.SIGINT
                )
                self._tracer.interrupt_main_thread(acknowledge, signum)
            except RuntimeError as exc:
                if request.response is not None:
                    raise
                raise request.cant_handle("{0}", str(exc))
            return

        self._stop_auto_reload()
        self._tracer.close_gui_session(self.channel)
        self._disable_output_redirection()
        Breakpoint.clear()
        self._tracer.abandon_step()
        self._reset_session_state()
        self._tracer.resume()
        return {}

    def _terminate_process(self, request: Request):
        self._tracer.cancel_main_thread_interrupt()
        self._stop_auto_reload()
        self._tracer.close_gui_session(self.channel)
        self._disable_output_redirection()
        try:
            request.respond({})
        except messaging.JsonIOError:
            log.swallow_exception("Could not acknowledge forceful termination")
        os._exit(0)

    def disconnect(self):
        if self._in_process and Adapter.instance is not self:
            return  # An explicit disconnect already reset this session.
        self._tracer.cancel_main_thread_interrupt()
        self._stop_auto_reload()
        self._tracer.close_gui_session(self.channel)
        self._disable_output_redirection()
        Breakpoint.clear()
        self._tracer.abandon_step()
        self._reset_session_state()
        self._tracer.resume()
        if self._subprocess_startup_done is not None:
            self._subprocess_startup_done.set()
        return {}

    def _enable_output_redirection(self):
        channel = self.channel
        assert channel is not None
        with channel:
            if self._output_redirection_active:
                return

            self._original_stdout = sys.stdout
            self._original_stderr = sys.stderr

            stdout_encoding = getattr(self._original_stdout, "encoding", None)
            stderr_encoding = getattr(self._original_stderr, "encoding", None)
            sys.stdout = self._RedirectToOutputEvent(
                self, "stdout", stdout_encoding, self._original_stdout
            )
            sys.stderr = self._RedirectToOutputEvent(
                self, "stderr", stderr_encoding, self._original_stderr
            )
            self._output_redirection_active = True

    def _disable_output_redirection(self):
        channel = self.channel
        assert channel is not None
        with channel:
            if not self._output_redirection_active:
                return
            sys.stdout = self._original_stdout
            sys.stderr = self._original_stderr
            self._original_stdout = None
            self._original_stderr = None
            self._output_redirection_active = False


def _default_exit_disconnect_timeout(process_exit_timeout):
    if process_exit_timeout is None:
        return 2.0
    return min(2.0, max(0.0, process_exit_timeout / 2))


_EXIT_GRACE_TIMEOUT = 0.2
# Keep well below common.PROCESS_EXIT_TIMEOUT (default 5s) so a blocked handler
# thread does not delay exit until the adapter terminates the debuggee.
_EXIT_DISCONNECT_TIMEOUT = _default_exit_disconnect_timeout(common.PROCESS_EXIT_TIMEOUT)


def _close_channel_on_exit(channel):
    try:
        channel.close()
    except OSError:
        log.swallow_exception("Could not close debuggee exit channel", level="info")
        return False
    return True


def _drain_channel_on_exit(
    channel,
    *,
    grace_timeout=_EXIT_GRACE_TIMEOUT,
    disconnect_timeout=_EXIT_DISCONNECT_TIMEOUT,
):
    channel_close_attempted = False

    def close_channel():
        nonlocal channel_close_attempted
        if channel_close_attempted:
            return False
        channel_close_attempted = True
        return _close_channel_on_exit(channel)

    try:
        drain_handlers = True
        try:
            channel.wait(timeout=grace_timeout, wait_for_handlers=False)
        except TimeoutError:
            log.info("Timed out draining debuggee exit channel; closing.")
            drain_handlers = close_channel()
        if drain_handlers:
            try:
                channel.wait(timeout=disconnect_timeout)
            except TimeoutError:
                log.info("Timed out waiting for debuggee disconnect cleanup.")
    finally:
        close_channel()


def _adapter_belongs_to_current_process(adapter) -> bool:
    adapter_pid = getattr(adapter, "_pid", None)
    return adapter_pid is None or adapter_pid == os.getpid()


def _get_active_adapter_for_exit():
    adapter = Adapter.instance
    if adapter is not None:
        return adapter
    api = sys.modules.get("debugpy.server.api")
    return None if api is None else api._get_startup_adapter()


# Materialize common.log before registering so under LIFO _shutdown_adapter_on_exit
# runs before logger teardown even when PEP 810 lazy imports are enabled.
_ = log._close_files


# Registered at import time so under LIFO it runs after user handlers and
# cli.main()'s report_exit (making it a no-op when CLI already closed the
# channel), while still before logger teardown.
@atexit.register
def _shutdown_adapter_on_exit():
    adapter = _get_active_adapter_for_exit()
    if adapter is None or not _adapter_belongs_to_current_process(adapter):
        return
    channel = adapter.channel
    if channel is None:
        return
    started_shutdown = False
    drained = False
    try:
        with channel:
            if getattr(channel, "_closed", False) or getattr(
                channel, "_closing", False
            ):
                return
            started_shutdown = True
            adapter._disable_output_redirection()
            channel.close_write()
        drained = True
        _drain_channel_on_exit(
            channel,
            grace_timeout=_EXIT_GRACE_TIMEOUT,
            disconnect_timeout=_EXIT_DISCONNECT_TIMEOUT,
        )
    except messaging.JsonIOError:
        log.swallow_exception("Could not shut down debuggee exit channel", level="info")
    finally:
        if started_shutdown and not drained:
            _close_channel_on_exit(channel)


def _ensure_exit_shutdown_registered():
    """Force module evaluation so _shutdown_adapter_on_exit is registered first."""
    return _shutdown_adapter_on_exit
