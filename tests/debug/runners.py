# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Runners are recipes for executing Targets in a debug.Session.

Every function in this module that is decorated with @_runner must have at least two
positional arguments: (session, target) - and can have additional arguments. For every
such function, two artifacts are produced.

The function is exposed directly as a method on Session, with the session argument
becoming self.

The function is also exposed as a Runner object from this module. Runner objects are
callable, and invoke the wrapped function when called, but in addition, they can also
be bound to specific arguments, by using either [] or with_options(), which can be
chained arbitrarily::

    # Direct invocation:
    session.attach_connect("cli", log_dir="...")

    # Indirect invocation:
    run = runners.attach_connect
    run = run["cli"]
    run = run.with_options(log_dir="...")
    run(session, target)

runner[x][y][z] is just a convenient shorthand for binding positional arguments, same
as runner.with_options(x, y, z).

Runners are immutable, so every use of [] or with_options() creates a new runner with
the specified arguments bound. The runner must have all its required arguments bound
before it can be invoked.

Regardless of whether the runner is invoked directly on the Session, or via a Runner
object, if the start DAP sequence involves a configuration phase (the "initialized"
event and the "configurationDone" request), the runner must be used in a with-statement.
The statements inside the with-statement are executed after receiving the "initialized"
event, and before sending the "configurationDone" request::

    with run(session, target):
        # DAP requests can be made to session, but target is not running yet.
        session.set_breakpoints(...)
    # target is running now!

If there is no configuration phase, the runner returns directly::

    session.config["noDebug"] = True
    run(session, target)
    # target is running now!
"""

import contextlib
import os
import sys
import time

import debugpy
from debugpy.common import json, log
from tests import timeline
from tests.debug import session
from tests.patterns import some


def _runner(f):
    # assert f.__name__.startswith("launch") or f.__name__.startswith("attach")
    setattr(session.Session, f.__name__, f)

    class Runner(object):
        request = "launch" if f.__name__.startswith("launch") else "attach"

        def __init__(self, *args, **kwargs):
            self._args = tuple(args)
            self._kwargs = dict(kwargs)

        def __getattr__(self, name):
            return self._kwargs[name]

        def __call__(self, session, target, *args, **kwargs):
            if len(args) or len(kwargs):
                return self.with_options(*args, **kwargs)(session, target)
            return f(session, target, *self._args, **self._kwargs)

        def __iter__(self):
            # Since we implement __getitem__, iter() will assume that runners are
            # iterable, and will iterate over them by calling __getitem__ until it
            # raises IndexError - i.e. indefinitely. To prevent that, explicitly
            # implement __iter__ as unsupported.
            raise NotImplementedError

        def __getitem__(self, arg):
            return self.with_options(arg)

        def with_options(self, *args, **kwargs):
            new_args = self._args + args
            new_kwargs = dict(self._kwargs)
            new_kwargs.update(kwargs)
            return Runner(*new_args, **new_kwargs)

        def __repr__(self):
            result = type(self).__name__
            args = [str(x) for x in self._args] + [
                f"{k}={v}" for k, v in self._kwargs.items()
            ]
            if len(args):
                result += "(" + ", ".join(args) + ")"
            return result

        @property
        def pytest_id(self):
            return repr(self)

    Runner.__name__ = f.__name__
    return Runner()


@_runner
def launch(session, target, console=None, cwd=None):
    assert console in (
        None,
        "internalConsole",
        "integratedTerminal",
        "externalTerminal",
    )

    log.info("Launching {0} in {1} using {2}.", target, session, json.repr(console))

    target.configure(session)
    config = session.config
    config.setdefaults(
        {"console": "externalTerminal", "internalConsoleOptions": "neverOpen"}
    )
    if console is not None:
        config["console"] = console
    if cwd is not None:
        config["cwd"] = cwd
    if "python" not in config and "pythonPath" not in config:
        config["python"] = sys.executable

    env = (
        session.spawn_adapter.env
        if config["console"] == "internalConsole"
        else session.spawn_debuggee.env
    )
    target.cli(env)

    session.spawn_adapter()
    return session.request_launch()


def _attach_common_config(session, target, cwd):
    assert (
        target.code is None or "debuggee.setup()" in target.code
    ), f"{target.filename} must invoke debuggee.setup()."

    target.configure(session)
    config = session.config
    if cwd is not None:
        config.setdefault("pathMappings", [{"localRoot": cwd, "remoteRoot": "."}])
    return config


def _configure_args(config):
    args = []
    for name, value in (config or {}).items():
        if isinstance(value, (dict, list)):
            value = json.dumps(value)
        args += ["--configure-" + name, str(value)]
    return args


def attach_pid_available():
    """Whether attach-by-PID can run reliably on this platform."""
    if sys.platform.startswith("linux"):
        return True
    if sys.platform == "darwin":
        # Native LLDB injection requires privileges/entitlements unavailable on
        # hosted runners. sys.remote_exec is reliable on Python 3.14+.
        return hasattr(sys, "remote_exec")
    if sys.platform == "win32":
        if (
            hasattr(sys, "remote_exec")
            and os.environ.get("DEBUGPY_USE_INJECTION", "").strip() != "1"
        ):
            return True

        from debugpy.server.injection.windows import _get_attach_dll, is_python_64bit

        try:
            _get_attach_dll(is_python_64bit())
        except RuntimeError:
            return False
        return True
    return False


@_runner
@contextlib.contextmanager
def attach_pid(session, target, cwd=None, wait=True):
    # Note: Previously skipped on non-Linux due to pydevd injection flakiness
    # (https://github.com/microsoft/ptvsd/issues/1926). Now using sys.remote_exec
    # on Python 3.14+ which should be more reliable.

    if not attach_pid_available():
        import pytest

        pytest.skip(
            "attach-to-pid requires Linux (gdb), macOS with Python 3.14+ "
            "(sys.remote_exec), or Windows with sys.remote_exec or compiled DLLs"
        )

    log.info("Attaching {0} to {1} by PID.", session, target)
    session.exit_code_unavailable = "PID injection does not own the Python entry point."

    release = None
    config = session.config
    try:
        config["processId"] = int(target)
    except TypeError:
        pass

    if "processId" not in config:
        _attach_common_config(session, target, cwd)
        args = target.cli(session.spawn_debuggee.env)

        ready = session.tmpdir / "attach_pid_ready"
        if wait:
            release = session.tmpdir / "attach_pid_release"
            debuggee_setup = f"""
import os
import sys
import threading
import time

with open({ready.strpath!r}, "w"):
    pass

while "debugpy" not in sys.modules:
    time.sleep(0.1)

while not os.path.isfile({release.strpath!r}):
    time.sleep(0.1)
    """
        else:
            debuggee_setup = None

        session.spawn_debuggee(args, cwd=cwd, setup=debuggee_setup)
        config["processId"] = session.debuggee.pid
        if wait:
            # Main-thread remote execution must not interrupt the debuggee's imports.
            deadline = time.monotonic() + 20
            while not ready.check(file=True):
                exit_code = session.debuggee.poll()
                if exit_code is not None:
                    raise RuntimeError(
                        f"Debuggee PID {session.debuggee.pid} exited with code "
                        f"{exit_code} before reaching debuggee.setup()"
                    )
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError(
                        f"Timed out waiting for debuggee PID {session.debuggee.pid} "
                        f"to reach debuggee.setup(): {ready}"
                    )
                time.sleep(min(0.1, remaining))

    session.spawn_adapter()
    session.expect_server_socket()
    with session.request_attach():
        yield

    if release is not None:
        # Final release cannot require a DAP response from an exiting debuggee.
        release.ensure(file=True)
    elif wait:
        session.scratchpad["_attach_pid"] = True


@_runner
def attach_connect(
    session,
    target,
    method,
    cwd=None,
    wait=True,
    log_dir=None,
    startup_config=None,
    *,
    adapter_startup_timeout=None,
):
    log.info(
        "Attaching {0} to {1} by socket using {2}.", session, target, method.upper()
    )

    assert method in ("api", "cli")
    if method == "api":
        session.exit_code_unavailable = (
            "API attach does not own the Python entry point."
        )

    config = _attach_common_config(session, target, cwd)
    config["connect"] = {}
    config["connect"]["host"] = host = attach_connect.host
    config["connect"]["port"] = port = attach_connect.port

    if method == "cli":
        args = [
            os.path.dirname(debugpy.__file__),
            "--listen",
            f"{host}:{port}",
        ]
        if wait:
            args += ["--wait-for-client"]
        if log_dir is not None:
            args += ["--log-to", log_dir]
        if "subProcess" in config:
            args += ["--configure-subProcess", str(config["subProcess"])]
        args += _configure_args(startup_config)
        debuggee_setup = None
    elif method == "api":
        args = []
        api_config = {k: v for k, v in config.items() if k in {"subProcess", "breakOnSystemExitZero", "django"}}
        api_config.update(startup_config or {})
        debuggee_setup = """
import debugpy
if {log_dir!r}:
    debugpy.log_to({log_dir!r})
debugpy.configure({api_config!r})
debugpy.listen(({host!r}, {port!r}))
if {wait!r}:
    debugpy.wait_for_client()
"""
        debuggee_setup = debuggee_setup.format(
            host=host,
            port=port,
            wait=wait,
            log_dir=log_dir,
            api_config=api_config,
        )
    else:
        raise ValueError
    args += target.cli(session.spawn_debuggee.env)

    try:
        del config["subProcess"]
    except KeyError:
        pass

    # If adapter is connecting to the client, the server is already started,
    # so it should be reported in the initial event.
    session.expect_server_socket()

    if adapter_startup_timeout is not None:
        session.spawn_debuggee.env["DEBUGPY_PROCESS_SPAWN_TIMEOUT"] = str(
            adapter_startup_timeout
        )
    session.spawn_debuggee(args, cwd=cwd, setup=debuggee_setup)
    if adapter_startup_timeout is None:
        host, port = session.wait_for_adapter_socket()
    else:
        host, port = session.wait_for_adapter_socket(timeout=adapter_startup_timeout)
    config["connect"] = {"host": host, "port": port}
    session.connect_to_adapter((host, port))
    return session.request_attach()


attach_connect.host = "127.0.0.1"
attach_connect.port = 0


@_runner
def attach_listen(
    session, target, method, cwd=None, log_dir=None, startup_config=None
):
    log.info(
        "Attaching {0} to {1} by socket using {2}.", session, target, method.upper()
    )

    assert method in ("api", "cli")
    if method == "api":
        session.exit_code_unavailable = (
            "API attach does not own the Python entry point."
        )

    config = _attach_common_config(session, target, cwd)
    config["listen"] = {}
    config["listen"]["host"] = host = attach_listen.host
    config["listen"]["port"] = 0
    target_args = target.cli(session.spawn_debuggee.env)

    if method == "cli":
        configure_subprocess = (
            str(config["subProcess"]) if "subProcess" in config else None
        )

        def make_debuggee_command(actual_host, actual_port):
            args = [
                os.path.dirname(debugpy.__file__),
                "--connect",
                f"{actual_host}:{actual_port}",
                "--wait-for-client",
            ]
            if log_dir is not None:
                args += ["--log-to", log_dir]
            if configure_subprocess is not None:
                args += ["--configure-subProcess", configure_subprocess]
            args += _configure_args(startup_config)
            return args + target_args, None

    elif method == "api":
        api_config = {
            k: v
            for k, v in config.items()
            if k in {"subProcess", "breakOnSystemExitZero", "django"}
        }
        api_config.update(startup_config or {})

        def make_debuggee_command(actual_host, actual_port):
            debuggee_setup = f"""
import debugpy
if {log_dir!r}:
    debugpy.log_to({log_dir!r})
debugpy.configure({api_config!r})
debugpy.connect({(actual_host, actual_port)!r})
debugpy.wait_for_client()
"""
            return target_args, debuggee_setup

    else:
        raise ValueError

    try:
        del config["subProcess"]
    except KeyError:
        pass

    def spawn_debuggee(occ):
        assert occ.body == some.dict.containing({"host": host, "port": some.int})
        actual_host = occ.body["host"]
        actual_port = occ.body["port"]
        assert actual_port > 0
        args, debuggee_setup = make_debuggee_command(actual_host, actual_port)
        session.spawn_debuggee(args, cwd=cwd, setup=debuggee_setup)

    session.timeline.when(timeline.Event("debugpyWaitingForServer"), spawn_debuggee)
    session.spawn_adapter(args=[] if log_dir is None else ["--log-dir", log_dir])
    return session.request_attach()


attach_listen.host = "127.0.0.1"

all_launch_terminal = [
    launch.with_options(console="integratedTerminal"),
    launch.with_options(console="externalTerminal"),
]

all_launch = [launch.with_options(console="internalConsole")] + all_launch_terminal

all_attach_listen = [attach_listen["api"], attach_listen["cli"]]

all_attach_connect = [attach_connect["api"], attach_connect["cli"]]

all_attach_socket = all_attach_listen + all_attach_connect

all_attach = all_attach_socket + [attach_pid]

all = all_launch + all_attach


def with_tracing_backends(runs):
    """Cover startup modes on the default backend and launch on the alternate."""
    if hasattr(sys, "monitoring"):
        return [(run, "monitoring") for run in runs] + [(launch, "settrace")]
    return [(run, "settrace") for run in runs]
