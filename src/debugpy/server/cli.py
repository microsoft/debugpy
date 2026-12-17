# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import atexit
import builtins
import inspect
import io
import os
import re
import runpy
import sys
from contextlib import AbstractContextManager, nullcontext
from importlib.machinery import BuiltinImporter
from importlib.util import find_spec
from pkgutil import get_importer, read_code
from types import ModuleType

import debugpy
from debugpy.common import log, messaging, sockets, util
from debugpy.server import api
from debugpy.server.adapters import Adapter
from debugpy.server.adapters._core import (
    _EXIT_DISCONNECT_TIMEOUT,
    _EXIT_GRACE_TIMEOUT,
    _adapter_belongs_to_current_process,
    _close_channel_on_exit,
    _default_exit_disconnect_timeout as _default_exit_disconnect_timeout,
    _drain_channel_on_exit,
    _ensure_exit_shutdown_registered,
)


TARGET = "<filename> | -m <module> | -c <code> | --pid <pid>"

HELP = """debugpy {0}
See https://aka.ms/debugpy for documentation.

Usage: debugpy --listen | --connect
               [<host>:]<port>
               [--wait-for-client]
               [--configure-<name> <value>]...
               [--log-to <path>] [--log-to-stderr]
               [--parent-session-pid <pid>]
               [--adapter-access-token <token>]
               [--linux-attach-prefer-lldb]
               {1}
               [<arg>]...
""".format(
    debugpy.__version__, TARGET
)


class Options(object):
    mode = None
    address = None
    log_to = None
    log_to_stderr = False
    target = None
    target_kind = None
    wait_for_client = False
    adapter_access_token = None
    parent_session_pid = None
    linux_attach_prefer_lldb = False


options = Options()
# Only user-supplied --configure-<name> overrides; the schema, defaults,
# types and valid values all live in api's canonical config store.
options.config = {}


def in_range(parser, start, stop):
    def parse(s):
        n = parser(s)
        if start is not None and n < start:
            raise ValueError("must be >= {0}".format(start))
        if stop is not None and n >= stop:
            raise ValueError("must be < {0}".format(stop))
        return n

    return parse


pid = in_range(int, 0, None)


def print_help_and_exit(switch, it):
    print(HELP, file=sys.stderr)
    sys.exit(0)


def print_version_and_exit(switch, it):
    print(debugpy.__version__)
    sys.exit(0)


def set_arg(varname, parser=(lambda x: x)):
    def do(arg, it):
        value = parser(next(it))
        setattr(options, varname, value)

    return do


def set_const(varname, value):
    def do(arg, it):
        setattr(options, varname, value)

    return do


def set_address(mode):
    def do(arg, it):
        if options.address is not None:
            raise ValueError("--listen and --connect are mutually exclusive")

        # It's either host:port, or just port. host may be an IPv6 literal,
        # optionally wrapped in brackets, e.g. "[::1]:5678" or "::1:5678".
        value = next(it)
        host, sep, port = value.rpartition(":")
        host = host.strip("[]")
        if not sep:
            host = sockets.get_default_localhost()
            port = value
        try:
            port = int(port)
        except Exception:
            port = -1
        if not (0 <= port < 2**16):
            raise ValueError("invalid port number")

        options.mode = mode
        options.address = (host, port)

    return do


def set_config(arg, it):
    prefix = "--configure-"
    assert arg.startswith(prefix)
    name = arg[len(prefix) :]
    value = next(it)
    options.config[name] = api.parse_config_value(name, value, coerce_from_str=True)


def set_target(kind, parser=(lambda x: x), positional=False):
    def do(arg, it):
        options.target_kind = kind
        target = parser(arg if positional else next(it))

        if isinstance(target, bytes):
            # target may be the code, so, try some additional encodings...
            try:
                target = target.decode(sys.getfilesystemencoding())
            except UnicodeDecodeError:
                try:
                    target = target.decode("utf-8")
                except UnicodeDecodeError:
                    import locale

                    target = target.decode(locale.getpreferredencoding(False))
        options.target = target

    return do


# fmt: off
switches = [
    # Switch                    Placeholder         Action
    # ======                    ===========         ======

    # Switches that are documented for use by end users.
    ("-(\\?|h|-help)",          None,               print_help_and_exit),
    ("-(V|-version)",           None,               print_version_and_exit),
    ("--log-to" ,               "<path>",           set_arg("log_to")),
    ("--log-to-stderr",         None,               set_const("log_to_stderr", True)),
    ("--listen",                "<address>",        set_address("listen")),
    ("--connect",               "<address>",        set_address("connect")),
    ("--wait-for-client",       None,               set_const("wait_for_client", True)),
    ("--configure-.+",          "<value>",          set_config),

    ("--adapter-access-token",   "<token>",         set_arg("adapter_access_token")),
    ("--parent-session-pid",     "<pid>",           set_arg("parent_session_pid", lambda x: int(x) if x else None)),
    ("--linux-attach-prefer-lldb", None,            set_const("linux_attach_prefer_lldb", True)),

    # Targets. The "" entry corresponds to positional command line arguments,
    # i.e. the ones not preceded by any switch name.
    ("",                        "<filename>",       set_target("file", positional=True)),
    ("-m",                      "<module>",         set_target("module")),
    ("-c",                      "<code>",           set_target("code")),
    ("--console-script",        "<name>",           set_target("console_script")),
    ("--pid",                   "<pid>",            set_target("pid", pid)),
]
# fmt: on


def consume_argv():
    while len(sys.argv) >= 2:
        value = sys.argv[1]
        del sys.argv[1]
        yield value


def _parse_args(it, seen, *, from_environment, overridden=()):
    for arg in it:
        switch = arg
        if not switch.startswith("-"):
            switch = ""
        for pattern, placeholder, action in switches:
            if re.match("^(" + pattern + ")$", switch):
                break
        else:
            raise ValueError("unrecognized switch " + switch)

        if switch in seen:
            origin = "from environment" if from_environment else "on command line"
            raise ValueError("duplicate switch {0}: {1}".format(origin, switch))
        if switch in overridden:
            # Overridden values are consumed, but neither validated nor recorded.
            if switch and placeholder is not None:
                next(it, None)
            continue
        seen.add(switch)

        try:
            action(arg, it)
        except StopIteration:
            assert placeholder is not None
            raise ValueError("{0}: missing {1}".format(switch, placeholder))
        except Exception as exc:
            raise ValueError("invalid {0} {1}: {2}".format(switch, placeholder, exc))

        if not from_environment and options.target is not None:
            break


def parse_argv():
    seen = set()
    _parse_args(consume_argv(), seen, from_environment=False)
    extra_argv = os.environ.get("DEBUGPY_EXTRA_ARGV", "").split()
    _parse_args(iter(extra_argv), set(), from_environment=True, overridden=seen)

    if options.target is None:
        raise ValueError("missing target: " + TARGET)
    if options.mode is None:
        raise ValueError("either --listen or --connect is required")
    if options.adapter_access_token is not None and options.mode != "connect":
        raise ValueError("--adapter-access-token requires --connect")
    if options.parent_session_pid is not None and options.mode != "connect":
        raise ValueError("--parent-session-pid requires --connect")
    if options.target_kind == "pid" and options.wait_for_client:
        raise ValueError("--pid does not support --wait-for-client")

    assert options.target is not None
    assert options.target_kind is not None
    assert options.address is not None


def start_debugging(argv_0):
    # We need to set up sys.argv[0] before invoking either listen() or connect(),
    # because they use it to report the "process" event. Thus, we can't rely on
    # run_path() and run_module() doing that, even though they will eventually.
    sys.argv[0] = argv_0

    from debugpy.server import process_name

    process_name.set_execution_target(options.target_kind, options.target)

    log.debug("sys.argv after patching: {0!r}", sys.argv)

    from debugpy.server import api as _api

    if _api._settrace.called:
        # Already connected to a debugger (e.g. sitecustomize.py bootstrap
        # connected us as a subprocess, as happens with Werkzeug's reloader).
        # Skip configure/listen/connect — just run the target.
        log.info(
            "Debugging already active (subprocess bootstrap); "
            "skipping configure/listen/connect."
        )
        return

    debugpy.configure(options.config)

    if options.mode == "listen":
        debugpy.listen(options.address)
    elif options.mode == "connect":
        debugpy.connect(
            options.address,
            access_token=options.adapter_access_token,
            parent_session_pid=options.parent_session_pid,
        )
    else:
        raise AssertionError(repr(options.mode))

    # When debugpy is launched by the debug adapter (via the launcher), it will
    # connect back to the adapter using an access token. In that scenario, the
    # adapter must be able to send breakpoint configuration before user code
    # starts running, otherwise fast-starting programs can exit before
    # configurationDone is processed. To handle that, we wait for the client
    # to be ready here.
    if options.wait_for_client or (options.mode == "connect" and options.adapter_access_token):
        debugpy.wait_for_client()


def _ensure_settrace_on_main_thread():
    """Install settrace on the main thread if using the SettraceEngine."""
    from debugpy.server.api import _ensure_settrace_on_this_thread
    _ensure_settrace_on_this_thread()


def _describe_environment_without_tracing(header):
    """Call log.describe_environment() with tracing suspended.

    describe_environment() iterates over installed packages via importlib.metadata,
    which triggers a large number of LINE events under sys.monitoring or sys.settrace
    — each requiring path resolution and breakpoint lookups. This causes severe
    performance degradation (10+ second hangs) before user code starts running.

    Suppress callbacks on this thread without disabling stops on running peers.
    """
    from debugpy.server.tracing import tracer

    engine = tracer._engine
    previous_tracing = engine.suspend_current_thread_tracing()
    try:
        log.describe_environment(header)
    finally:
        engine.resume_current_thread_tracing(previous_tracing)


_MISSING = object()


def _run_code_as_main(code, path, *, mod_spec=None, script_name=None):
    """Run code in a temporary main module with multiprocessing aliases aligned."""
    previous_mp_main = sys.modules.get("__mp_main__", _MISSING)
    had_mp_main = previous_mp_main is not _MISSING

    with runpy._TempModule("__main__") as temp_module, runpy._ModifiedArgv0(path):
        if had_mp_main:
            sys.modules["__mp_main__"] = temp_module.module
        try:
            runpy._run_code(
                code,
                temp_module.module.__dict__,
                mod_name="__main__",
                mod_spec=mod_spec,
                pkg_name="",
                script_name=script_name,
            )
        finally:
            if had_mp_main:
                sys.modules["__mp_main__"] = previous_mp_main


def _compile_supports_module():
    try:
        return "module" in inspect.signature(compile).parameters
    except (TypeError, ValueError):
        return False


_COMPILE_SUPPORTS_MODULE = _compile_supports_module()


def _get_code_from_file(path, mod_name="__main__"):
    """Load compiled bytecode or compile source code from a script file."""
    decoded_path = os.fsdecode(path)
    code_path = os.path.abspath(decoded_path)
    with io.open_code(code_path) as stream:
        code = read_code(stream)
    if code is None:
        with io.open_code(code_path) as stream:
            source = stream.read()
        if _COMPILE_SUPPORTS_MODULE:
            code = compile(
                source, decoded_path, "exec", dont_inherit=True, module=mod_name
            )
        else:
            code = compile(source, decoded_path, "exec", dont_inherit=True)
    return code


def _run_file_as_main(path):
    path = os.fsdecode(path)
    code = _get_code_from_file(path, "__main__")
    _run_code_as_main(code, path, script_name=path)


def _run_importer_path_as_main(path):
    """Run __main__ from a directory, archive, or custom path importer."""
    path = os.fsdecode(path)
    sys.path.insert(0, path)
    try:
        _, mod_spec, code = runpy._get_main_module_details()
        _run_code_as_main(code, path, mod_spec=mod_spec)
    finally:
        try:
            sys.path.remove(path)
        except ValueError:
            pass


def _is_legacy_null_importer(importer):
    # Python 3.10-3.11's runpy treats imp.NullImporter like no importer.
    importer_type = type(importer)
    return (
        importer_type.__module__ == "imp"
        and importer_type.__name__ == "NullImporter"
    )


def _skip_sys_path_prepend():
    return sys.flags.isolated or getattr(sys.flags, "safe_path", False)


def run_file():
    target = options.target
    start_debugging(target)

    # run_path has one difference with invoking Python from command-line:
    # if the target is a file (rather than a directory), it does not add its
    # parent directory to sys.path. Thus, importing other modules from the
    # same directory is broken unless sys.path is patched here.
    #
    # The "program" target may be a directory (or a zipfile) that contains a
    # __main__.py, exactly like running `python path/to/dir/`. Importer-backed
    # targets retain runpy.run_path() semantics while keeping multiprocessing's
    # main-module aliases aligned. See microsoft/debugpy#268.

    if os.path.isfile(target):
        if not _skip_sys_path_prepend():
            dir = os.path.dirname(target)
            sys.path.insert(0, dir)
    else:
        log.debug("Not a file: {0!r}", target)

    _describe_environment_without_tracing("Pre-launch environment:")

    _ensure_settrace_on_main_thread()
    log.info("Running file {0!r}", target)
    # CPython's command line makes the main script's __file__ an absolute path
    # (bpo-20443, Python 3.9+). runpy.run_path() uses the path exactly as given,
    # so when the program is launched with a relative "program" + "cwd", __file__
    # would otherwise stay relative - unlike running the script directly with
    # Python. Absolutize the path so __file__ (and the code object's co_filename)
    # match the interpreter's own behavior. sys.argv[0] is left as-given by
    # start_debugging(), which also matches CPython. See gh-1499.
    run_target = os.path.abspath(target) if os.path.isfile(target) else target

    importer = get_importer(run_target)
    if importer is None or _is_legacy_null_importer(importer):
        _run_file_as_main(run_target)
    else:
        _run_importer_path_as_main(run_target)


def run_module():
    # Add current directory to path, like Python itself does for -m. This must
    # be in place before trying to use find_spec below to resolve submodules.
    if not _skip_sys_path_prepend():
        sys.path.insert(0, str(""))

    # We want to do the same thing that run_module() would do here, without
    # actually invoking it.
    argv_0 = sys.argv[0]
    try:
        spec = find_spec(options.target)
        if spec is not None:
            argv_0 = spec.origin
    except Exception:
        log.swallow_exception("Error determining module path for sys.argv")

    start_debugging(argv_0)
    _describe_environment_without_tracing("Pre-launch environment:")
    _ensure_settrace_on_main_thread()
    log.info("Running module {0!r}", options.target)

    pytest_plugin: AbstractContextManager[None] = nullcontext()
    if options.target == "pytest" and Adapter.connected_event.is_set():
        from debugpy.server.tracing import tracer

        adapter = Adapter.instance
        if adapter is not None and tracer._engine.owns_current_thread_trace():
            from debugpy.server import _pytest_coverage

            pytest_plugin = _pytest_coverage.install(adapter)

    # Docs say that runpy.run_module is equivalent to -m, but it's not actually
    # the case for packages - -m sets __name__ to "__main__", but run_module sets
    # it to "pkg.__main__". This breaks everything that uses the standard pattern
    # __name__ == "__main__" to detect being run as a CLI app. On the other hand,
    # runpy._run_module_as_main is a private function that actually implements -m.
    with pytest_plugin:
        try:
            run_module_as_main = runpy._run_module_as_main
        except AttributeError:
            log.warning(
                "runpy._run_module_as_main is missing, falling back to run_module."
            )
            runpy.run_module(options.target, alter_sys=True)
        else:
            run_module_as_main(options.target, alter_argv=True)


def run_console_script():
    from debugpy.common.console_script import invoke, resolve
    from debugpy.server.tracing import tracer

    start_debugging(options.target)
    _ensure_settrace_on_main_thread()
    entry_point = resolve(options.target)
    with tracer.console_script_entry(entry_point.module):
        invoke(entry_point.load())


def run_code():
    # Add current directory to path, like Python itself does for -c.
    if not _skip_sys_path_prepend():
        sys.path.insert(0, str(""))
    code = compile(options.target, str("<string>"), str("exec"))

    start_debugging(str("-c"))

    _describe_environment_without_tracing("Pre-launch environment:")
    _ensure_settrace_on_main_thread()
    log.info("Running code:\n\n{0}", options.target)

    # Keep the target's main module available through interpreter shutdown,
    # when threads and atexit callbacks can still use it for pickling.
    main_module = ModuleType("__main__")
    main_module.__dict__.update(__builtins__=builtins, __loader__=BuiltinImporter)
    previous_main = sys.modules.get("__main__")
    sys.modules["__main__"] = main_module
    if previous_main is not None and sys.modules.get("__mp_main__") is previous_main:
        sys.modules["__mp_main__"] = main_module
    exec(code, main_module.__dict__)


def attach_to_pid():
    """Attach debugpy to a running Python process.
    
    Uses sys.remote_exec (Python 3.14+) as the primary mechanism,
    falling back to native injection for older Python versions
    or if sys.remote_exec fails.
    """
    from debugpy.server import attach_to_pid as attach_module
    
    attach_module.attach(
        pid=options.target,
        mode=options.mode,
        address=options.address,
        wait_for_client=options.wait_for_client,
        log_to=options.log_to,
        adapter_access_token=options.adapter_access_token,
        config=options.config,
        linux_attach_prefer_lldb=options.linux_attach_prefer_lldb,
    )


def _system_exit_code(code):
    if code is None:
        return 0
    if not isinstance(code, int):
        return 1
    code = int.__index__(code)
    # Larger integers have different overflow behavior across CPython versions.
    if not -(1 << 31) <= code < (1 << 31):
        log.info("Exit status unavailable for an out-of-range SystemExit code.")
        return None
    return code if sys.platform == "win32" else code & 0xFF


def main():
    original_argv = list(sys.argv)
    try:
        parse_argv()
    except Exception as exc:
        print(str(HELP) + str("\nError: ") + str(exc), file=sys.stderr)
        sys.exit(2)

    if options.log_to is not None:
        debugpy.log_to(options.log_to)
    if options.log_to_stderr:
        debugpy.log_to(sys.stderr)

    api.ensure_logging()

    log.info(
        str("sys.argv before parsing: {0!r}\n" "         after parsing:  {1!r}"),
        util.redact_argv_tokens(original_argv),
        util.redact_argv_tokens(sys.argv),
    )

    exit_code = None

    def report_exit():
        adapter = Adapter.instance
        if (
            exit_code is None
            or adapter is None
            or not adapter._has_started
            or not _adapter_belongs_to_current_process(adapter)
        ):
            return
        channel = adapter.channel
        if channel is None:
            log.info("Could not report debuggee exit status: channel is unavailable.")
            return
        drained = False
        try:
            adapter._disable_output_redirection()
            channel.send_event("exited", {"exitCode": exit_code}, close_write=True)
            drained = True
            _drain_channel_on_exit(
                channel,
                grace_timeout=_EXIT_GRACE_TIMEOUT,
                disconnect_timeout=_EXIT_DISCONNECT_TIMEOUT,
            )
        except messaging.JsonIOError:
            log.swallow_exception("Could not report debuggee exit status", level="info")
        finally:
            if not drained:
                _close_channel_on_exit(channel)

    if options.target_kind != "pid":
        # Register _shutdown_adapter_on_exit before report_exit even under PEP
        # 810 lazy imports so LIFO runs report_exit first.
        _ensure_exit_shutdown_registered()
        # Run after non-daemon threads and target-registered atexit handlers.
        # Earlier startup handlers can still run after this one under LIFO.
        atexit.register(report_exit)

    try:
        run = {
            "file": run_file,
            "module": run_module,
            "code": run_code,
            "console_script": run_console_script,
            "pid": attach_to_pid,
        }[options.target_kind]
        run()
    except SystemExit as exc:
        exit_code = _system_exit_code(exc.code)
        log.reraise_exception(
            "Debuggee exited via SystemExit: {0!r}", exc.code, level="debug"
        )
    except KeyboardInterrupt:
        # CPython may re-raise SIGINT; the resulting status is platform-dependent.
        log.info("Exit status unavailable for an interrupted debuggee.")
        raise
    except BaseException:
        exit_code = 1
        raise
    else:
        exit_code = 0
