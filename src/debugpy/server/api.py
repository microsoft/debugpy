# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import atexit
import codecs
import operator
import os
import socket
import sys
import threading
import types
from contextlib import contextmanager
from functools import partial

from debugpy import common
from debugpy.common import json, log, messaging, sockets, util
from debugpy.common import _pid_attach_gate
from debugpy.common._real_threading import RealThread
from debugpy.common.configuration import (
    GUI_OPTIONS,
    validate_gui_option,
    validate_variable_presentation,
)
from debugpy.common.inspection import (
    VariableFormatter,
    VariableInspector,
    VariableRegistration,
    VariableSelector,
)
from debugpy.server import _local_listener, parent_process
from debugpy.server.adapters import Adapter
from debugpy.server.adapters._core import _ensure_exit_shutdown_registered


def register_variable_formatter(
    selector: VariableSelector,
    formatter: VariableFormatter,
    *,
    include_subclasses: bool = False,
    replace: bool = False,
) -> VariableRegistration:
    from debugpy.server.inspect.registry import formatters

    return formatters.register(
        selector, formatter, include_subclasses=include_subclasses, replace=replace
    )


def register_variable_inspector(
    selector: VariableSelector,
    inspector: VariableInspector,
    *,
    include_subclasses: bool = False,
    replace: bool = False,
) -> VariableRegistration:
    from debugpy.server.inspect.registry import inspectors

    return inspectors.register(
        selector, inspector, include_subclasses=include_subclasses, replace=replace
    )


def _adapter_dir() -> str:
    """Filesystem path of the debugpy.adapter package.

    Computed from this module's location rather than importing the adapter
    package, so that starting the in-process server never pulls the adapter
    broker code into the debuggee."""
    return os.path.join(os.path.dirname(os.path.dirname(__file__)), "adapter")


def _ensure_settrace_on_this_thread():
    """Install settrace on the current thread if using the SettraceEngine.

    sys.settrace() is per-thread. SettraceEngine.install() runs on the
    DAP handler thread during configurationDone, but user code runs on the main
    thread (or whatever thread called listen()/connect()). This function
    must be called from each thread that needs tracing.
    """
    try:
        from debugpy.server.tracing.tracer import tracer
        if hasattr(tracer, '_engine') and type(tracer._engine).__name__ == "SettraceEngine":
            tracer._engine.install()
    except ImportError:
        pass


def _ensure_tracing_on_this_thread():
    """Arm existing callers after configuration, on their own thread."""
    _ensure_settrace_on_this_thread()
    from debugpy.server.tracing.tracer import tracer

    if tracer._started:
        # Another thread's captured f_back chain can end at a returned generator.
        tracer._engine.enable_breakpointed_code_tracing(sys._getframe(1))


def default_variable_presentation() -> dict[str, object]:
    return {
        "all": "inline",  # Default for unspecified categories
        "special": "inline",
        "protected": "inline",
        "class": "inline",
        "function": "inline",
        "showLength": True,
        "showObjectAddress": True,
        "numpyArraySummary": "off",
    }


_config = {
    "qt": "none",
    "guiEventLoop": "none",
    "subProcess": True,
    "python": sys.executable,
    "pythonEnv": {},
    "breakOnSystemExitZero": False,
    "django": False,
    "justMyCode": True,
    "showReturnValue": True,
    "stopOnEntry": False,
    "redirectOutput": False,
    "rules": [],
    "pathMappings": [],
    "remoteRoot": "",
    "maxExceptionStackFrames": 0,
    "variablePresentation": default_variable_presentation(),
}


def session_variable_presentation(overrides):
    """Combine startup configuration and per-session overrides without mutating either."""
    presentation = default_variable_presentation()
    categories = ("all", "special", "protected", "class", "function")
    for settings in (_config["variablePresentation"], overrides):
        if "all" in settings:
            for key in categories:
                presentation[key] = settings["all"]
        for key in presentation:
            if key in settings:
                presentation[key] = settings[key]
        if "special" in settings and "function" not in settings:
            presentation["function"] = settings["special"]
    return presentation


def variable_presentation():
    presentation = getattr(Adapter.instance, "_variable_presentation", None)
    if presentation is not None:
        return presentation
    return _config["variablePresentation"]


def _parse_config_rules(rules):
    result = []
    for index, rule in enumerate(rules):
        prefix = "'rules[{0}]'".format(index)
        if not isinstance(rule, dict):
            raise ValueError("{0} must be a dict".format(prefix))
        if type(rule.get("include")) is not bool:
            raise ValueError("{0} must have a boolean 'include'".format(prefix))
        if "path" not in rule and "module" not in rule:
            raise ValueError("{0} must have 'path' or 'module'".format(prefix))
        for selector in ("path", "module"):
            if selector in rule and (
                type(rule[selector]) is not str or not rule[selector]
            ):
                raise ValueError(
                    "{0}.{1} must be a non-empty str".format(prefix, selector)
                )
        unknown = set(rule) - {"include", "path", "module"}
        if unknown:
            raise ValueError(
                "{0} has unknown properties: {1!r}".format(prefix, list(unknown))
            )
        result.append(dict(rule))
    return result


def _parse_config_path_mappings(mappings):
    result = []
    for index, mapping in enumerate(mappings):
        prefix = "'pathMappings[{0}]'".format(index)
        if not isinstance(mapping, dict):
            raise ValueError("{0} must be a dict".format(prefix))
        for key in ("localRoot", "remoteRoot"):
            if type(mapping.get(key)) is not str or not mapping[key]:
                raise ValueError("{0}.{1} must be a non-empty str".format(prefix, key))
        if set(mapping) - {"localRoot", "remoteRoot"}:
            raise ValueError(
                "{0} has unknown properties: {1!r}".format(
                    prefix,
                    sorted(set(mapping) - {"localRoot", "remoteRoot"}, key=repr),
                )
            )
        result.append(dict(mapping))
    return result


def parse_config_value(name, value, coerce_from_str=False):
    """Validate `name` and `value` against the canonical config schema.

    `_config` defines which properties exist and their types. Both the
    public `configure()` API and the command-line `--configure-<name>` parser
    route through this function, so the two can never drift apart.

    When `coerce_from_str` is True (the CLI case, where values arrive as raw
    strings), `value` is first coerced to the property's expected type.
    Returns the validated value to store in `_config`.
    """
    if name in GUI_OPTIONS:
        return validate_gui_option(name, value)
    if name not in _config:
        raise ValueError("Unknown property {0!r}".format(name))
    expected_type = type(_config[name])
    if coerce_from_str:
        try:
            if expected_type is bool:
                value = {"true": True, "false": False}[value.lower()]
            elif name in ("rules", "pathMappings"):
                value = json.loads(value)
            else:
                value = expected_type(value)
        except (ValueError, TypeError, KeyError):
            raise ValueError("{0!r} must be a {1}".format(name, expected_type.__name__))
    if type(value) is not expected_type:
        raise ValueError("{0!r} must be a {1}".format(name, expected_type.__name__))
    if name == "rules":
        return _parse_config_rules(value)
    if name == "pathMappings":
        return _parse_config_path_mappings(value)
    if name == "variablePresentation":
        return dict(validate_variable_presentation(value))
    return value


def session_remote_root():
    return (
        _config["remoteRoot"]
        or os.environ.get("DEBUGPY_REMOTE_ROOT")
        or os.environ.get("PYDEVD_REMOTE_ROOT")
    )


def _subprocess_path_defaults():
    encoded = os.environ.get(_SUBPROCESS_PATH_DEFAULTS_VAR)
    if encoded is None:
        return {}
    defaults = json.loads(encoded)
    if type(defaults) is not dict or set(defaults) - {"pathMappings", "remoteRoot"}:
        raise ValueError("Invalid subprocess path defaults")
    return {name: parse_config_value(name, value) for name, value in defaults.items()}


# This must be a global to prevent it from being garbage collected and triggering
# https://bugs.python.org/issue37380.
_adapter_process = None

_startup_lock = threading.Lock()
_startup_owner = None
_startup_starting = False
_startup_adapter = None
_startup_endpoint: tuple[str, int] | None = None
_in_process_listener: socket.socket | _local_listener.LocalListener | None = None
_reloader_listener: tuple[Adapter, tuple[str, int], tuple[str, int]] | None = None
_pid_attach_context = None
_pid_attach_receipt = None
_pid_attach_error = None
_pid_attach_reserving = False
PID_ATTACH_VERSION = _pid_attach_gate.VERSION


def _reset_startup_after_fork():
    global _startup_lock, _startup_owner, _startup_starting, _startup_adapter
    global _startup_endpoint
    global _pid_attach_context, _pid_attach_receipt, _pid_attach_error
    global _pid_attach_reserving, _in_process_listener, _reloader_listener
    if _in_process_listener is not None:
        # Do not shut down the socket shared with the parent.
        _in_process_listener.close()
        _in_process_listener = None
    _startup_lock = threading.Lock()
    _startup_owner = None
    _startup_starting = False
    _startup_adapter = None
    _startup_endpoint = None
    _reloader_listener = None
    _pid_attach_context = _pid_attach_receipt = _pid_attach_error = None
    _pid_attach_reserving = False


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_startup_after_fork)


@contextmanager
def _reserve_pid_attach(context):
    global _startup_owner, _pid_attach_context, _pid_attach_receipt
    global _pid_attach_error, _pid_attach_reserving
    candidate = context["candidate"]
    if candidate["version"] != PID_ATTACH_VERSION or candidate["pid"] != os.getpid():
        raise RuntimeError("Incompatible private PID attach startup protocol")
    with _startup_lock:
        if (
            _startup_owner is not None
            or _settrace.called
            or Adapter.instance is not None
            or _startup_adapter is not None
            or _in_process_listener is not None
        ):
            raise RuntimeError(
                "this process already has a debug adapter or startup in progress"
            )
        _startup_owner = threading.current_thread()
        _pid_attach_context = context
        _pid_attach_receipt = threading.Event()
        _pid_attach_error = None
        _pid_attach_reserving = True
    # Admission is already consumed. Even import/configuration failure must not
    # release this reservation as if the target were demonstrably untouched.
    try:
        yield
    finally:
        with _startup_lock:
            _pid_attach_reserving = False


def _pid_attach_server_info(version):
    global _pid_attach_error
    with _startup_lock:
        context = _pid_attach_context
        if context is None or context["candidate"]["pid"] != os.getpid():
            return None
        supported = type(version) is int and version == PID_ATTACH_VERSION
        if _pid_attach_receipt.is_set() and _pid_attach_error is None and not supported:
            return None  # Ordinary system-info queries are not another handshake.
        if not supported and not _pid_attach_receipt.is_set():
            _pid_attach_error = (
                "The adapter does not support private PID attach receipt version 1; "
                "initialization was admitted and will not be retried."
            )
            _pid_attach_receipt.set()
        return dict(context["candidate"])


def _pid_attach_accepted(candidate):
    global _pid_attach_error
    with _startup_lock:
        context = _pid_attach_context
        if (
            context is None
            or candidate != context["candidate"]
            or candidate["pid"] != os.getpid()
            or _pid_attach_error is not None
            or _pid_attach_receipt.is_set()
        ):
            raise RuntimeError("Stale or incompatible PID attach acceptance receipt")
    try:
        # Relayed from the existing authenticated broker connection. In particular,
        # a remote broker never needs access to the CLI's loopback listener.
        _pid_attach_gate.exchange(context, "accepted", "receipt")
    except Exception as exc:
        with _startup_lock:
            _pid_attach_error = (
                "PID attach acceptance could not reach its current owner: " + str(exc)
            )
        _pid_attach_receipt.set()
        raise
    _pid_attach_receipt.set()


def _wait_for_pid_attach():
    with _startup_lock:
        context, receipt = _pid_attach_context, _pid_attach_receipt
    if context is None or not receipt.wait(
        _pid_attach_gate.remaining(context["deadline"])
    ):
        raise RuntimeError(
            "The authenticated adapter did not confirm private PID attach receipt "
            "version 1 before the original deadline; no retry is safe."
        )
    if _pid_attach_error is not None:
        raise RuntimeError(_pid_attach_error)


def _get_startup_adapter():
    with _startup_lock:
        return _startup_adapter


def _finish_startup_disconnect():
    """Release ordinary/completed startup, never an unknown PID initialization."""
    global _startup_owner, _startup_adapter, _reloader_listener
    global _pid_attach_context, _pid_attach_receipt, _pid_attach_error
    with _startup_lock:
        if _startup_starting or _pid_attach_reserving:
            return
        if _pid_attach_context is not None and (
            _pid_attach_error is not None or not _pid_attach_receipt.is_set()
        ):
            return
        _startup_owner = None
        if _startup_adapter is not None and _startup_adapter.channel._closed:
            _startup_adapter = None
            _reloader_listener = None
        _pid_attach_context = _pid_attach_receipt = _pid_attach_error = None


def _settrace(
    host,
    port,
    access_token=None,
    client_access_token=None,
    parent_session_pid=None,
    subprocess_bootstrap=False,
    connect_timeout=None,
    **kwargs,
):
    global _startup_adapter
    log.debug("_settrace({0}:{1}, **{2!r})", host, port, kwargs)

    # The stdin in notification is not acted upon in debugpy, so, disable it.
    kwargs.setdefault("notify_stdin", False)

    adapter = Adapter.connect(
        host,
        port,
        server_access_token=access_token,
        adapter_access_token=client_access_token,
        parent_session_pid=parent_session_pid,
        subprocess_bootstrap=subprocess_bootstrap,
        timeout=connect_timeout,
    )
    with _startup_lock:
        _startup_adapter = adapter

    # Set up environment for subprocess debugging if enabled.
    # Pass client_access_token (the adapter's token) so subprocesses can
    # authenticate back to the adapter.  Only client_access_token is correct
    # here — access_token is the server's own token used by the adapter to
    # validate the server, not the token the adapter expects back.
    # In listen mode, client_access_token is None (adapter.access_token is
    # also None), so subprocesses correctly send no token.
    if _config.get("subProcess", True):
        _setup_subprocess_environment(host, port, client_access_token)
        from debugpy.server.subprocess import patch_exec_functions
        patch_exec_functions()
    
    _settrace.called = True

    # Install settrace on this thread (typically the main thread) for the
    # SettraceEngine. The callback's _started guard prevents any actual
    # tracing overhead until configurationDone completes. Without this,
    # the "no wait_for_client" path would never have settrace installed
    # on the main thread.
    _ensure_settrace_on_this_thread()
    return adapter


_settrace.called = False

# Environment variable names for subprocess debugging
_SUBPROCESS_NOTIFY_VAR = "DEBUGPY_SUBPROCESS_NOTIFY"
_SUBPROCESS_TOKEN_VAR = "DEBUGPY_SUBPROCESS_TOKEN"
_SUBPROCESS_LISTENER_VAR = "DEBUGPY_SUBPROCESS_LISTENER"
_SUBPROCESS_PATH_DEFAULTS_VAR = "DEBUGPY_SUBPROCESS_PATH_DEFAULTS"


def _python_invocation_digest():
    import hashlib

    # Werkzeug replaces the original argv[0] with sys.executable on re-exec.
    invocation = json.dumps([sys.executable, *sys.orig_argv[1:]])
    return hashlib.sha256(invocation.encode("ascii")).hexdigest()


def _remember_reloader_listener(record, host, port):
    global _reloader_listener
    if record is None or os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    try:
        parent_pid, server, invocation, requested, published = json.loads(record)
        requested_host, requested_port = requested
        client_host, client_port = published
        if not (
            type(parent_pid) is int
            and isinstance(requested_host, str)
            and type(requested_port) is int
            and 0 <= requested_port < 65536
            and isinstance(client_host, str)
            and type(client_port) is int
            and 0 < client_port < 65536
        ):
            raise ValueError("invalid listener record")
    except (TypeError, ValueError):
        log.warning("Ignoring invalid subprocess listener metadata")
        return
    # Use the same logical parent as DAP; a Windows venv launcher can
    # sit between the reloader child and the interpreter that owns the listener.
    if (
        server != [host, port]
        or invocation != _python_invocation_digest()
        or parent_pid != parent_process.get_parent_pid()
    ):
        return
    with _startup_lock:
        adapter = _startup_adapter
        if _settrace.called and adapter is not None and not adapter.channel._closed:
            _reloader_listener = (
                adapter,
                (requested_host, requested_port),
                (client_host, client_port),
            )


def _setup_subprocess_environment(host, port, access_token=None):
    """Set up environment variables to enable automatic subprocess debugging.
    
    When subProcess is enabled, we set environment variables that will be
    inherited by child processes. A sitecustomize.py module on PYTHONPATH
    reads these variables and automatically connects subprocesses to the
    debugger.
    
    Replace inherited connection details with those of the current adapter.
    The bootstrap guards against re-entry using process-local state.
    """
    # A new connection must not propagate a previous startup's listener.
    os.environ.pop(_SUBPROCESS_LISTENER_VAR, None)

    # Keep server defaults separate from explicit DAP mappings in child offers.
    os.environ[_SUBPROCESS_PATH_DEFAULTS_VAR] = json.dumps(
        {name: _config[name] for name in ("pathMappings", "remoteRoot")}
    )

    # Set the notify address for subprocesses
    notify_addr = f"{host}:{port}"
    os.environ[_SUBPROCESS_NOTIFY_VAR] = notify_addr
    log.debug("Set {0}={1}", _SUBPROCESS_NOTIFY_VAR, notify_addr)
    
    # Set access token if provided
    if access_token:
        os.environ[_SUBPROCESS_TOKEN_VAR] = access_token
        log.debug("Set {0}=<token>", _SUBPROCESS_TOKEN_VAR)
    else:
        # A tokenless adapter must not inherit another adapter's credential.
        os.environ.pop(_SUBPROCESS_TOKEN_VAR, None)
    
    # Prepend our bootstrap directory to PYTHONPATH
    # This contains sitecustomize.py that reads these env vars
    bootstrap_dir = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "_subprocess_bootstrap"
    )
    
    pythonpath = os.environ.get("PYTHONPATH", "")
    if pythonpath:
        # Only add if not already there
        if bootstrap_dir not in pythonpath.split(os.pathsep):
            os.environ["PYTHONPATH"] = bootstrap_dir + os.pathsep + pythonpath
            log.debug("Prepended {0} to PYTHONPATH", bootstrap_dir)
    else:
        os.environ["PYTHONPATH"] = bootstrap_dir
        log.debug("Set PYTHONPATH={0}", bootstrap_dir)


def ensure_logging():
    """Starts logging to log.log_dir, if it hasn't already been done."""
    if ensure_logging.ensured:
        return
    ensure_logging.ensured = True
    log.to_file(prefix="debugpy.server")
    log.describe_environment("Initial environment:", package_description="")


ensure_logging.ensured = False


def log_to(path):
    if ensure_logging.ensured:
        raise RuntimeError("logging has already begun")

    log.debug("log_to{0!r}", (path,))
    if path is sys.stderr:
        log.stderr.levels |= set(log.LEVELS)
    else:
        log.log_dir = path


def configure(properties=None, **kwargs):
    with _startup_lock:
        if _settrace.called or _in_process_listener is not None:
            raise RuntimeError("debug adapter is already running")
        if _startup_owner is not None and not (
            _startup_owner is threading.current_thread() and _pid_attach_reserving
        ):
            raise RuntimeError("debug adapter startup is already in progress")
    if properties is None:
        properties = kwargs
    else:
        properties = dict(properties)
        properties.update(kwargs)

    parsed = {k: parse_config_value(k, v) for k, v in properties.items()}
    with _startup_lock:
        if _settrace.called or _in_process_listener is not None:
            raise RuntimeError("debug adapter is already running")
        if _startup_owner is not None and not (
            _startup_owner is threading.current_thread() and _pid_attach_reserving
        ):
            raise RuntimeError("debug adapter startup is already in progress")
        _config.update(parsed)
    ensure_logging()
    log.debug("configure{0!r}", (properties, kwargs))


def _normalize_debug_address(address):
    try:
        _, port = address
    except Exception:
        port = address
        address = (sockets.get_default_localhost(), port)
    try:
        port.__index__()  # ensure it's int-like
    except Exception:
        raise ValueError("expected port or (host, port)")
    if not (0 <= port < 2**16):
        raise ValueError("invalid port number")
    return address


def _starts_debugging(func, *, reloader_replay=False, allow_local_path=False):
    def debug(address, **kwargs):
        global _startup_owner, _startup_starting, _reloader_listener
        global _startup_endpoint
        replay = _reloader_listener if reloader_replay else None
        if (
            replay is not None
            and kwargs.keys() <= {"in_process_debug_adapter"}
            and not kwargs.get("in_process_debug_adapter", False)
        ):
            try:
                host, port = _normalize_debug_address(address)
                matches = (host, port) == replay[1]
            except ValueError:
                matches = False  # Preserve the duplicate-startup error below.
            if matches:
                with _startup_lock:
                    adapter, _, published = replay
                    if (
                        replay is _reloader_listener
                        and adapter is _startup_adapter
                        and not adapter.channel._closed
                    ):
                        _reloader_listener = None
                        _startup_endpoint = published
                        return published
        with _startup_lock:
            coordinated = (
                _startup_owner is threading.current_thread() and _pid_attach_reserving
            )
            if (
                _settrace.called
                or _startup_starting
                or _startup_adapter is not None
                or _in_process_listener is not None
                or (_startup_owner is not None and not coordinated)
            ):
                raise RuntimeError(
                    "this process already has a debug adapter or startup in progress"
                )
        if isinstance(address, str) and allow_local_path:
            if not kwargs.get("in_process_debug_adapter", False):
                raise ValueError("a local path requires in_process_debug_adapter=True")
        else:
            address = _normalize_debug_address(address)

        with _startup_lock:
            if (
                _settrace.called
                or _startup_starting
                or _startup_adapter is not None
                or _in_process_listener is not None
                or (_startup_owner is not None and not coordinated)
            ):
                raise RuntimeError(
                    "this process already has a debug adapter or startup in progress"
                )
            _startup_owner = threading.current_thread()
            _startup_starting = True
            _startup_endpoint = None

        endpoint = None
        try:
            ensure_logging()
            log_kwargs = kwargs.copy()
            if "access_token" in log_kwargs:
                log_kwargs["access_token"] = "<redacted>"
            log.debug("{0}({1!r}, **{2!r})", func.__name__, address, log_kwargs)
            log.info("Initial debug configuration: {0}", json.repr(_config))

            settrace_kwargs = {
                "suspend": False,
                "patch_multiprocessing": _config.get("subProcess", True),
            }
            endpoint = func(address, settrace_kwargs, **kwargs)
            return endpoint
        except Exception:
            log.reraise_exception("{0}() failed:", func.__name__, level="info")
        finally:
            with _startup_lock:
                if not isinstance(endpoint, str) and not kwargs.get(
                    "_subprocess_bootstrap", False
                ):
                    _startup_endpoint = endpoint
                _startup_starting = False
                if (
                    not coordinated
                    and not _settrace.called
                    and Adapter.instance is None
                ):
                    _startup_owner = None

    return debug


def _create_endpoints_listener(client_port):
    localhost = sockets.get_default_localhost()
    candidates = []
    try:
        # Keep a conflicting candidate bound until its replacement is allocated,
        # so the OS cannot select the requested client port again.
        for _ in range(2):
            listener = sockets.create_server(
                localhost, 0, timeout=common.PROCESS_SPAWN_TIMEOUT
            )
            candidates.append(listener)
            if sockets.get_address(listener)[1] != client_port:
                candidates.pop()
                return listener
        raise RuntimeError(
            f"could not allocate adapter endpoints listener distinct from "
            f"client port {client_port} after 2 attempts"
        )
    finally:
        for listener in candidates:
            listener.close()


def _in_process_listener_closed(listener):
    if isinstance(listener, socket.socket):
        return listener.fileno() == -1
    return listener.closed


def _accept_in_process(listener):
    if not isinstance(listener, socket.socket):
        return listener.accept()
    sock, _ = listener.accept()
    try:
        return messaging.JsonIOStream.from_socket(sock, "Client")
    except BaseException:
        sock.close()
        raise


def _serve_in_process(listener):
    global _in_process_listener
    try:
        while True:
            try:
                stream = _accept_in_process(listener)
            except ConnectionAbortedError:
                log.info("Client disconnected before in-process accept completed.")
                continue
            except OSError:
                if _in_process_listener_closed(listener):
                    return
                raise
            try:
                adapter = Adapter(stream, in_process=True)
                # Do not share the tracer with a new client until EOF cleanup.
                channel = adapter.channel
                assert channel is not None
                channel.wait()
            finally:
                stream.close()
    except Exception:
        log.reraise_exception("In-process debug adapter listener failed:")
    finally:
        try:
            listener.close()
        finally:
            with _startup_lock:
                if _in_process_listener is listener:
                    _in_process_listener = None


def _listen_in_process(host, port):
    if host == "":
        host = "0.0.0.0"  # socket.bind treats an empty IPv4 host as a wildcard.
    sockets.enforce_listen_policy("debugpy.listen()", host, has_access_token=False)
    listener = sockets.create_server(host, port)
    try:
        address = sockets.get_address(listener)
    except BaseException:
        listener.close()
        raise
    _start_in_process_listener(listener)
    log.info("In-process debug adapter listening at {0}:{1}", *address)
    return address


def _start_in_process_listener(listener):
    global _in_process_listener
    try:
        _ensure_settrace_on_this_thread()
        # Register _shutdown_adapter_on_exit before listener.close and any user
        # atexit handlers even under PEP 810 lazy imports.
        _ensure_exit_shutdown_registered()
        thread = RealThread(
            target=_serve_in_process,
            args=(listener,),
            name="debugpy in-process listener",
            daemon=True,
        )
        util.hide_thread_from_debugger(thread)
        with _startup_lock:
            _in_process_listener = listener
        thread.start()
    except BaseException:
        listener.close()
        with _startup_lock:
            _in_process_listener = None
        raise
    atexit.register(listener.close)


@partial(_starts_debugging, reloader_replay=True, allow_local_path=True)
def listen(address, settrace_kwargs, in_process_debug_adapter=False):
    # Errors below are logged with level="info", because the caller might be catching
    # and handling exceptions, and we don't want to spam their stderr unnecessarily.

    if in_process_debug_adapter:
        if isinstance(address, str):
            _start_in_process_listener(_local_listener.create(address))
            log.info("In-process debug adapter listening at {0!r}", address)
            return address
        return _listen_in_process(*address)

    import subprocess

    server_access_token = codecs.encode(os.urandom(32), "hex").decode("ascii")

    host, port = address
    try:
        endpoints_listener = _create_endpoints_listener(port)
    except Exception as exc:
        log.swallow_exception("Can't listen for adapter endpoints:")
        raise RuntimeError("can't listen for adapter endpoints: " + str(exc))

    try:
        endpoints_host, endpoints_port = sockets.get_address(endpoints_listener)
        log.info(
            "Waiting for adapter endpoints on {0}:{1}...",
            endpoints_host,
            endpoints_port,
        )

        # Refuse to silently expose a remote code-execution endpoint: binding the
        # adapter's client listener to a non-loopback interface requires an
        # explicit opt-in (see sockets.enforce_listen_policy). debugpy.listen()
        # has no client access token, so this is reported up front rather than
        # only as an adapter-startup failure.
        sockets.enforce_listen_policy(
            "debugpy.listen()", host, has_access_token=False
        )
        adapter_args = [
            _config.get("python", sys.executable),
            _adapter_dir(),
            "--for-server",
            str(endpoints_port),
            "--host",
            host,
            "--port",
            str(port),
            "--server-access-token",
            server_access_token,
        ]
        if log.log_dir is not None:
            adapter_args += ["--log-dir", log.log_dir]
        log.info(
            "debugpy.listen() spawning adapter: {0}",
            json.repr(util.redact_argv_tokens(adapter_args)),
        )

        # On Windows, detach the adapter from our console, if any, so that it doesn't
        # receive Ctrl+C from it, and doesn't keep it open once we exit.
        creationflags = 0
        if sys.platform == "win32":
            creationflags |= 0x08000000  # CREATE_NO_WINDOW
            creationflags |= 0x00000200  # CREATE_NEW_PROCESS_GROUP

        # On embedded applications, environment variables might not contain
        # Python environment settings.
        python_env = _config.get("pythonEnv")
        if not bool(python_env):
            python_env = None

        # Adapter will outlive this process, so we shouldn't wait for it. However, we
        # need to ensure that the Popen instance for it doesn't get garbage-collected
        # by holding a reference to it in a non-local variable, to avoid triggering
        # https://bugs.python.org/issue37380.
        try:
            global _adapter_process
            _adapter_process = subprocess.Popen(
                adapter_args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=creationflags,
                env=python_env,
            )
            if os.name == "posix":
                # It's going to fork again to daemonize, so we need to wait on it to
                # clean it up properly.
                _adapter_process.wait()
            else:
                # Suppress misleading warning about child process still being alive when
                # this process exits (https://bugs.python.org/issue38890).
                _adapter_process.returncode = 0
        except Exception as exc:
            log.swallow_exception("Error spawning debug adapter:", level="info")
            raise RuntimeError("error spawning debug adapter: " + str(exc))

        try:
            try:
                sock, _ = endpoints_listener.accept()
            finally:
                # This is a one-shot listener. Close it before reading or logging.
                endpoints_listener.close()
            try:
                sock.settimeout(common.PROCESS_SPAWN_TIMEOUT)
                with sock.makefile("rb") as sock_io:
                    endpoints = json.loads(sock_io.read().decode("utf-8"))
                sock.sendall(b"\x06")  # Acknowledge receipt of the endpoints JSON.
            finally:
                sockets.close_socket(sock)
        except socket.timeout:
            log.swallow_exception(
                "Timed out waiting for adapter to connect:", level="info"
            )
            raise RuntimeError("timed out waiting for adapter to connect")
        except Exception as exc:
            log.swallow_exception("Error retrieving adapter endpoints:", level="info")
            raise RuntimeError("error retrieving adapter endpoints: " + str(exc))

    finally:
        endpoints_listener.close()

    log.info("Endpoints received from adapter: {0}", json.repr(endpoints))

    if "error" in endpoints:
        raise RuntimeError(str(endpoints["error"]))

    try:
        server_host = str(endpoints["server"]["host"])
        server_port = int(endpoints["server"]["port"])
        client_host = str(endpoints["client"]["host"])
        client_port = int(endpoints["client"]["port"])
    except Exception as exc:
        log.swallow_exception(
            "Error parsing adapter endpoints:\n{0}\n",
            json.repr(endpoints),
            level="info",
        )
        raise RuntimeError("error parsing adapter endpoints: " + str(exc))
    log.info(
        "Adapter is accepting incoming client connections on {0}:{1}",
        client_host,
        client_port,
    )

    _settrace(
        host=server_host,
        port=server_port,
        wait_for_ready_to_run=False,
        block_until_connected=True,
        access_token=server_access_token,
        **settrace_kwargs
    )
    if _config.get("subProcess", True):
        # Hand the direct exec child the request and the actual client address.
        os.environ[_SUBPROCESS_LISTENER_VAR] = json.dumps(
            [
                os.getpid(),
                (server_host, server_port),
                _python_invocation_digest(),
                (host, operator.index(port)),
                (client_host, client_port),
            ]
        )
    log.info("Debug server is connected to adapter at {0}:{1}", server_host, server_port)
    return client_host, client_port


@_starts_debugging
def connect(
    address,
    settrace_kwargs,
    access_token=None,
    parent_session_pid=None,
    _subprocess_bootstrap=False,
    timeout=None,
):
    global _startup_adapter
    if timeout is not None and (
        type(timeout) not in (int, float) or not 0 < timeout < float("inf")
    ):
        raise ValueError("timeout must be a positive finite number of seconds or None")

    host, port = address
    adapter = _settrace(
        host=host,
        port=port,
        client_access_token=access_token,
        parent_session_pid=parent_session_pid,
        subprocess_bootstrap=_subprocess_bootstrap,
        connect_timeout=timeout,
        **settrace_kwargs,
    )
    if _subprocess_bootstrap:
        if not adapter.wait_for_subprocess_startup():
            # EOF can precede publication by the thread that started the connection.
            with _startup_lock:
                if Adapter.instance is adapter:
                    Adapter.instance = None
                if _startup_adapter is adapter:
                    _startup_adapter = None
                _settrace.called = False
            raise RuntimeError("Adapter disconnected before configuring the subprocess")
        _ensure_tracing_on_this_thread()
    # Honor the documented contract that connect() returns the (host, port) of
    # the adapter it connected to (public_api.connect is annotated -> Endpoint).
    # This used to return None, so callers unpacking the result got a TypeError
    # (microsoft/debugpy#1529). connect() always uses the address passed in, so
    # echo it back.
    return host, port


def get_debugger_endpoint() -> tuple[str, int] | None:
    with _startup_lock:
        if _in_process_listener is not None:
            if not _in_process_listener_closed(_in_process_listener):
                return _startup_endpoint
        elif _startup_adapter is not None and not _startup_adapter.channel._closed:
            # A DAP disconnect can clear Adapter.instance but leave this
            # transport open for reattach.
            return _startup_endpoint
        return None


class wait_for_client:
    def __call__(self):
        ensure_logging()
        log.debug("wait_for_client()")

        if not Adapter.wait_for_client():
            log.info("wait_for_client() cancelled")
            return

        _ensure_tracing_on_this_thread()

    @staticmethod
    def cancel():
        Adapter.cancel_wait_for_client()


wait_for_client = wait_for_client()


def is_client_connected():
    return Adapter.is_client_connected()


def breakpoint():
    ensure_logging()
    if not is_client_connected():
        log.info("breakpoint() ignored - debugger not attached")
        return
    log.debug("breakpoint()")

    from debugpy.server.tracing.tracer import tracer
    
    # Request a breakpoint stop at the next line event
    # This will cause the debugger to stop at the next user code line
    # (the line after the breakpoint() call returns)
    tracer.breakpoint()


def debug_this_thread():
    ensure_logging()
    log.debug("debug_this_thread()")
    # With sys.monitoring (3.12+), tracing is global, so registering the thread
    # is enough. With the SettraceEngine (3.10-3.11), sys.settrace() is per-thread
    # and is only installed on threads that call into debugpy. A thread created
    # outside Python's threading machinery (e.g. a native pthread that invokes a
    # ctypes callback) has no trace hook, so its breakpoints would never be hit.
    # Install settrace on the current thread before registering it. This is a
    # no-op on engines where tracing is already global.
    _ensure_settrace_on_this_thread()
    from debugpy.server.tracing import Thread
    Thread.from_python_thread(None)  # None = current thread


def trace_this_thread(should_trace):
    ensure_logging()
    log.debug("trace_this_thread({0!r})", should_trace)
    from debugpy.server.tracing import Thread
    thread = Thread.from_python_thread(None)  # None = current thread
    if thread is not None:
        thread.is_traced = should_trace


def trigger_exception_handler(excinfo=None, as_uncaught=True):
    ensure_logging()
    if not is_client_connected():
        log.info("trigger_exception_handler() ignored - debugger not attached")
        return

    if excinfo is None:
        excinfo = sys.exc_info()
    elif isinstance(excinfo, BaseException):
        excinfo = (type(excinfo), excinfo, excinfo.__traceback__)

    if not (
        isinstance(excinfo, tuple)
        and len(excinfo) == 3
    ):
        raise ValueError(
            "excinfo must be an exception instance or a "
            "(type, value, traceback) tuple as returned by "
            f"sys.exc_info(), not {excinfo!r}"
        )

    exc_type, value, traceback_obj = excinfo
    if exc_type is None or value is None or traceback_obj is None:
        log.debug("trigger_exception_handler() ignored - no exception info")
        return

    if not (
        isinstance(exc_type, type)
        and isinstance(value, BaseException)
        and isinstance(traceback_obj, types.TracebackType)
    ):
        raise ValueError(
            "excinfo must be an exception instance or a "
            "(type, value, traceback) tuple as returned by "
            f"sys.exc_info(), not {excinfo!r}"
        )

    log.debug("trigger_exception_handler({0!r})", excinfo)
    _ensure_settrace_on_this_thread()

    from debugpy.server.tracing.tracer import tracer

    tracer._exception_handler.trigger_exception_handler(
        value,
        traceback_obj,
        as_uncaught=as_uncaught,
    )


def _configure_and_connect_subprocess(host, port, access_token=None):
    """Internal function called by the subprocess bootstrap to connect to the adapter.
    
    This is not part of the public API - it's used by the sitecustomize.py bootstrap
    that enables subprocess debugging.
    
    After connecting, wait for startup publication before running user code.
    The broker can configure and immediately disconnect an unobserved subprocess,
    so startup completion must remain observable after current readiness is cleared.
    """
    ensure_logging()
    log.info("Subprocess connecting to adapter at {0}:{1}", host, port)
    
    # Configure subprocess debugging for this process's children too
    configure(subProcess=True, **_subprocess_path_defaults())
    
    # Use connect() to attach to the adapter
    # The adapter will match us to our parent process via ppid
    log.info("Waiting for client to attach...")
    connect((host, port), access_token=access_token, _subprocess_bootstrap=True)
    log.info("Subprocess startup configuration complete")
