# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import dataclasses
import functools
import typing

from debugpy.common import _package_version
from debugpy.common.inspection import VariableFormat, VariableRegistration


# Expose debugpy.server API from subpackage, but do not actually import it unless
# and until a member is invoked - we don't want the server package loaded in the
# adapter, the tests, or setup.py.

# Docstrings for public API members must be formatted according to PEP 8 - no more
# than 72 characters per line! - and must be readable when retrieved via help().


Endpoint = typing.Tuple[str, int]


@dataclasses.dataclass(frozen=True)
class CliOptions:
    """Options that were passed to the debugpy CLI entry point."""

    mode: typing.Literal["connect", "listen"]
    target_kind: typing.Literal["file", "module", "code", "console_script", "pid"]
    address: Endpoint
    log_to: str | None = None
    log_to_stderr: bool = False
    target: str | None = None
    wait_for_client: bool = False
    adapter_access_token: str | None = None
    config: dict[str, object] = dataclasses.field(default_factory=dict)
    parent_session_pid: int | None = None


def _api(cancelable=False):
    def apply(f):
        @functools.wraps(f)
        def wrapper(*args, **kwargs):
            from debugpy.server import api

            wrapped = getattr(api, f.__name__)
            return wrapped(*args, **kwargs)

        if cancelable:

            def cancel(*args, **kwargs):
                from debugpy.server import api

                wrapped = getattr(api, f.__name__)
                return wrapped.cancel(*args, **kwargs)

            wrapper.cancel = cancel

        return wrapper

    return apply


@_api()
def log_to(__path: str) -> None:
    """Generate detailed debugpy logs in the specified directory.

    The directory must already exist. Several log files are generated,
    one for every process involved in the debug session.
    """


@_api()
def configure(__properties: dict[str, typing.Any] | None = None, **kwargs) -> None:
    """Sets startup configuration before listen() or connect().

    Some properties must be applied as early as possible in the process
    being debugged, rather than in the client's "attach" request.

    For example, a "launch" configuration with subprocess debugging
    disabled can be defined entirely in JSON::

        {
            "request": "launch",
            "subProcess": false,
            ...
        }

    But the same cannot be done with "attach", because "subProcess"
    must be known at the point debugpy starts tracing execution. Thus,
    it is not available in JSON, and must be omitted::

        {
            "request": "attach",
            ...
        }

    and set from within the debugged process instead::

        debugpy.configure(subProcess=False)
        debugpy.listen(...)

    Properties to set can be passed either as a single dict argument,
    or as separate keyword arguments::

        debugpy.configure({"subProcess": False})

    The "python" property specifies the Python interpreter that debugpy
    should use when it needs to spawn a child process - for example, the
    debug adapter started by `debugpy.listen()`. By default this is
    `sys.executable`. When Python is embedded in a host application (so
    that `sys.executable` points at that application rather than at a
    Python interpreter), set "python" to the path of the actual
    interpreter so that debugpy can spawn it correctly::

        debugpy.configure(python="/path/to/python")

    "redirectOutput" (bool, default False), "rules" (list, default []), and
    "maxExceptionStackFrames" (int, default 0) provide per-session defaults.
    Explicit client values, including False, [] and 0, override them. They
    activate at configurationDone and are cleared on disconnect, without
    changing the startup defaults used on the next attach.

    Each rule has a Boolean "include" and a non-empty string "path" or
    "module"; path takes precedence if both are present. Rules are copied
    so caller mutations do not change the defaults.

    "pathMappings" (list, default []) maps client "localRoot" paths to
    debuggee "remoteRoot" paths. An explicit client list, including [],
    overrides it; otherwise it applies to each session. Relative remote
    roots resolve against the debuggee's working directory at attach.
    The mappings are copied so caller mutations do not change them.

    "remoteRoot" (str, default "") declares the debuggee's source root.
    It replaces "." in client or startup mappings, without requiring the
    client to know the sandbox path. Without a known client root, sources
    are available through the debugger instead. The server environment
    variables DEBUGPY_REMOTE_ROOT and PYDEVD_REMOTE_ROOT are fallbacks.
    These path defaults are inherited by automatically attached children.

    The exception limit applies only to formatted exception tracebacks:
    0 is unlimited, positive N selects the first N frames (outermost
    first), and negative -N selects the last N (nearest the exception).
    Booleans are not accepted as exception limits.

    "qt" enables optional Qt 6 worker tracing: "none", "auto", "pyside6",
    or "pyqt6". "guiEventLoop" enables optional event processing on the
    suspended main thread: "none", "qt" (or "qt6"), "tk", or "matplotlib".
    Both default to "none". An explicit launch or attach setting takes
    precedence for that session. GUI dependencies are checked in the
    debuggee only when starting a session with the integration enabled.
    """


@typing.overload
def listen(
    __endpoint: Endpoint | int, *, in_process_debug_adapter: bool = False
) -> Endpoint: ...


@typing.overload
def listen(
    __endpoint: str, *, in_process_debug_adapter: typing.Literal[True]
) -> str: ...


@_api()
def listen(
    __endpoint: Endpoint | int | str, *, in_process_debug_adapter: bool = False
) -> Endpoint | str:
    """Starts a debug adapter debugging this process, that listens for
    incoming socket connections from clients on the specified address.

    `__endpoint` must be either a (host, port) tuple as defined by the
    standard `socket` module for the `AF_INET` address family, or a port
    number. If only the port is specified, host is "127.0.0.1".
    With `in_process_debug_adapter=True`, an endpoint can instead be an
    absolute Unix socket path in a private directory on Linux or macOS, or a
    local named pipe path on Windows. The client must support that
    transport. Local paths do not use TCP.

    `in_process_debug_adapter`: by default a separate python process is
    spawned and used to communicate with the client as the debug adapter.
    With `in_process_debug_adapter=True`, no adapter process is spawned and
    subprocesses are not debugged automatically.

    Returns the active (host, port) tuple for TCP, or the local path.
    For port 0, the adapter picks an unused ephemeral port.

    When Werkzeug's reloader reruns the application in an automatically
    attached child, that child's first matching call returns the original
    listener's address without creating another listener. Other duplicate
    calls still raise RuntimeError.

    This function does't wait for a client to connect to the debug
    adapter that it starts. Use `wait_for_client` to block execution
    until the client connects.
    """


@_api()
def connect(
    __endpoint: Endpoint | int,
    *,
    access_token: str | None = None,
    parent_session_pid: int | None = None,
    timeout: float | None = None,
) -> Endpoint:
    """Tells an existing debug adapter instance that is listening on the
    specified address to debug this process.

    `__endpoint` must be either a (host, port) tuple as defined by the
    standard `socket` module for the `AF_INET` address family, or a port
    number. If only the port is specified, host is "127.0.0.1".

    `access_token` must be the same value that was passed to the adapter
    via the `--server-access-token` command-line switch.

    `parent_session_pid` is the PID of the parent session to associate
    with. This is useful if running in a process that is not an immediate
    child of the parent process being debugged.

    `timeout` is a positive, finite number of seconds to wait for the TCP
    connection. `None` preserves the default socket behavior. The timeout
    does not cover hostname resolution, local debugger setup, or
    subsequent adapter authentication and client attachment.

    If the TCP attempt times out, this function raises `TimeoutError`,
    closes the attempt's socket, and leaves no debug session active. You
    can call `connect` again.

    This function doesn't wait for a client to connect to the debug
    adapter that it connects to. Use `wait_for_client` to block
    execution until the client connects.
    """


@_api()
def get_debugger_endpoint() -> Endpoint | None:
    """Return the active TCP debug adapter address as a (host, port) tuple.

    After listen(), return the actual client-facing address, including
    the assigned port if port 0 was requested. After connect(), return
    the destination address. No access token is included.

    Return None if there is no active TCP endpoint.
    An attached IDE is not required: the address is available while
    the listener or adapter connection remains active.
    """


@_api(cancelable=True)
def wait_for_client() -> None:
    """Returns immediately if a client is already debugging this process.
    Otherwise, waits for a client to finish configuring the debug session.
    A pending wait returns even if that client then disconnects.

    While this function is waiting, it can be canceled by calling
    `wait_for_client.cancel()` from another thread.
    """


@_api()
def is_client_connected() -> bool:
    """True if a client is connected to the debug adapter that is
    debugging this process.
    """


@_api()
def breakpoint() -> None:
    """If a client is connected to the debug adapter that is debugging
    this process, pauses execution of all threads, and simulates a
    breakpoint being hit at the line following the call.

    It is also registered as the default handler for builtins.breakpoint().
    """


@_api()
def debug_this_thread() -> None:
    """Makes the debugger aware of the current thread.

    Must be called on any background thread that is started by means
    other than the usual Python APIs (i.e. the "threading" module),
    in order for breakpoints to work on that thread.
    """


@_api()
def trace_this_thread(__should_trace: bool):
    """Tells the debug adapter to enable or disable tracing on the
    current thread.

    When the thread is traced, the debug adapter can detect breakpoints
    being hit, but execution is slower, especially in functions that
    have any breakpoints set in them. Disabling tracing when breakpoints
    are not anticipated to be hit can improve performance. It can also
    be used to skip breakpoints on a particular thread.

    Tracing is automatically disabled for all threads when there is no
    client connected to the debug adapter.
    """


@_api()
def register_variable_formatter(
    selector: type | typing.Callable[[object], bool],
    formatter: typing.Callable[[object, VariableFormat], str],
    *,
    include_subclasses: bool = False,
    replace: bool = False,
) -> VariableRegistration:
    """Register a process-local custom variable string presentation.

    selector is a type, matched exactly unless include_subclasses=True,
    or a predicate that accepts a value and returns bool. Precedence is
    exact type, concrete bases in MRO order, virtual bases in registration
    order, then predicates in registration order, before built-in rules.

    formatter(value, format) returns str. The immutable format supplies
    the remaining length budget, hex and evaluate context. Output is
    truncated to that budget; callbacks must themselves return promptly.
    Preserve the concrete type when producing an editable representation.

    Registering the same selector again raises ValueError unless replace
    is True. Replacement keeps its priority. The returned handle supports
    unregister() and with statements. In-flight calls may finish after
    removal. Callback failures are logged and use built-in formatting.
    """
    raise NotImplementedError


@_api()
def register_variable_inspector(
    selector: type | typing.Callable[[object], bool],
    inspector: typing.Callable[[object], typing.Mapping[str, object]],
    *,
    include_subclasses: bool = False,
    replace: bool = False,
) -> VariableRegistration:
    """Register a process-local custom variable child inspector.

    Selectors, precedence, replacement and lifetime follow
    register_variable_formatter(). inspector(value) returns a finite
    mapping of display names to child values, sorted by name for display.
    Its synthetic children have no evaluateName and cannot be assigned
    through setVariable; ordinary scope variables remain editable.

    The registry holds strong references until removal or replacement.
    Callbacks run outside registry locks and must return promptly.
    Invalid results and callback failures are logged and use built-in
    inspection for the affected value, without disabling other providers.
    """
    raise NotImplementedError


@_api()
def trigger_exception_handler(
    __excinfo: (
        typing.Tuple[type, BaseException, typing.Any] | BaseException | None
    ) = None,
    as_uncaught: bool = True,
) -> None:
    """Stops on an already-caught exception for post-mortem debugging.

    `__excinfo` may be an exception instance or a `(type, value,
    traceback)` tuple. If omitted, the current exception is obtained
    from `sys.exc_info()`.

    If `as_uncaught` is true, the stop respects the client's uncaught
    exception breakpoint configuration. If false, the debugger stops
    regardless of that configuration.

    This function does nothing when no client is connected, there is no
    exception with a traceback, or the traceback has no suitable frame.
    Since the traceback has already unwound, its frames can be inspected
    but cannot be stepped through.
    """


def get_cli_options() -> CliOptions | None:
    """Returns the CLI options that were processed by debugpy.

    These options are all the options after the CLI args and
    environment variables that were processed on startup.

    If the debugpy CLI entry point was not called in this process, the
    returned value is None.
    """
    from debugpy.server import cli

    options = cli.options
    if options.mode is None or options.target_kind is None or options.address is None:
        # The CLI entrypoint was not called so there are no options present.
        return None

    # We don't return the actual options object because we don't want callers
    # to be able to mutate it. Instead we use a frozen dataclass as a snapshot
    # with richer type annotations.
    return CliOptions(
        mode=options.mode,
        target_kind=options.target_kind,
        address=options.address,
        log_to=options.log_to,
        log_to_stderr=options.log_to_stderr,
        target=options.target,
        wait_for_client=options.wait_for_client,
        adapter_access_token=options.adapter_access_token,
        config=dict(options.config),
        parent_session_pid=getattr(options, "parent_session_pid", None),
    )


__version__: str = _package_version.VERSION
