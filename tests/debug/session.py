# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import collections
import ctypes
import itertools
from json import JSONDecodeError
import os
import psutil
import py
import signal
import site
import subprocess
import sys
import sysconfig
import time

import debugpy
import debugpy.adapter
from debugpy.common import json, log, messaging, sockets, util
import tests
from tests import code, timeline, watchdog
from tests.debug import comms, config, output
from tests.patterns import some
from tests.patterns._impl import Some

DEBUGGEE_PYTHONPATH = tests.root / "DEBUGGEE_PYTHONPATH"


def _debugpy_source_pythonpath():
    """Return debugpy's parent directory when loaded outside site-packages.

    Test debuggees import ``debuggee.backchannel`` (from ``DEBUGGEE_PYTHONPATH``),
    which imports ``debugpy.common``. In source-only runs without an installed
    package, ``noDebug`` launches and custom-``cwd`` child processes need an
    absolute path to the source tree on ``PYTHONPATH``. Never returns a
    ``site-packages``, ``dist-packages``, or stdlib directory.
    """
    package_file = getattr(debugpy, "__file__", None)
    if not package_file:
        return None

    root = os.path.abspath(os.path.dirname(os.path.dirname(package_file)))
    if os.path.basename(root).lower() in ("site-packages", "dist-packages"):
        return None

    excluded = set()
    try:
        excluded.update(site.getsitepackages())
    except Exception:
        pass
    try:
        user_site = site.getusersitepackages()
        if user_site:
            excluded.add(user_site)
    except Exception:
        pass
    for key in ("purelib", "platlib", "stdlib", "platstdlib"):
        path = sysconfig.get_path(key)
        if path:
            excluded.add(path)

    resolved_root = os.path.normcase(os.path.realpath(root))
    resolved_excluded = {
        os.path.normcase(os.path.realpath(path)) for path in excluded if path
    }
    if resolved_root in resolved_excluded:
        return None
    return root


def _append_pythonpath_entry(python_path, entry):
    """Append ``entry`` to a PATH-style string unless already present as an
    absolute path.
    """
    if not entry:
        return python_path
    if not python_path:
        return entry
    resolved_entry = os.path.normcase(os.path.realpath(entry))
    for part in python_path.split(os.path.pathsep):
        if (
            part
            and os.path.isabs(part)
            and os.path.normcase(os.path.realpath(part)) == resolved_entry
        ):
            return python_path
    sep = "" if python_path.endswith(os.path.pathsep) else os.path.pathsep
    return python_path + sep + entry


def _find_pythonpath_key(env):
    if sys.platform == "win32":
        matches = [key for key in env if key.upper() == "PYTHONPATH"]
        return matches[0] if len(matches) == 1 else None
    return "PYTHONPATH" if "PYTHONPATH" in env else None


StopInfo = collections.namedtuple(
    "StopInfo", ["body", "frames", "thread_id", "frame_id"]
)


# CPython 3.10 on Windows can intermittently fault with 0xC0000005 during late
# native process teardown (python/cpython#105400). Remove after Python 3.10
# support ends in debugpy 2.
_WIN_PY310_TEARDOWN_ACCESS_VIOLATION = -1073741819


def normalize_exit_code(returncode: int) -> int:
    """Normalize a native process status for comparison with DAP exit codes."""
    if sys.platform == "win32":
        # psutil can expose either sign; DAP uses a signed int32.
        return ctypes.c_int32(returncode).value
    return returncode & 0xFF if returncode < 0 else returncode


class Session(object):
    """A test debug session. Manages the lifetime of the adapter and the debuggee
    processes, captures debuggee stdio output, establishes a DAP message channel to
    the debuggee, and records all DAP messages in that channel on a Timeline object.

    Must be used in a with-statement for proper cleanup. On successful exit - if no
    exception escapes from the with-statement - the session will:

    1. Invoke wait_for_exit(), unless expected_exit_code is None.
    2. Invoke disconnect().
    3. Wait for the adapter process to exit.
    4. Finalize and closes the timeline

    If the exit is due to an exception, the session will:

    1. Invoke disconnect(force=True).
    2. Kill the debuggee and the adapter processes.

    Example::

        with debug.Session() as session:
            # Neither debuggee nor adapter are spawned yet. Initial configuration.
            session.log_dir = ...
            session.config.update({...})

            with session.launch(...):
                # Debuggee and adapter are spawned, but there is no code executing
                # in the debuggee yet.
                session.set_breakpoints(...)

            # Code is executing in the debuggee.
            session.wait_for_stop(expected_frames=[...])
            assert session.get_variable(...) == ...
            session.request_continue()

        # Session is disconnected from the debuggee, and both the debuggee and the
        # adapter processes have exited.
        assert session.exit_code == ...
    """

    tmpdir = None
    """Temporary directory in which Sessions can create the temp files they need.

    Automatically set to tmpdir for the current test by pytest_fixtures.test_wrapper().
    """

    CHANNEL_SHUTDOWN_TIMEOUT = 30
    CHANNEL_CLOSE_TIMEOUT = 5

    @classmethod
    def reset_counter(cls):
        cls._counter = itertools.count(1)

    def __init__(self, debug_config=None):
        assert Session.tmpdir is not None
        watchdog.start()

        self.id = next(Session._counter)
        log.info("Starting {0}", self)

        self.client_id = "vscode"

        self.capabilities = {
            "pathFormat": "path",
            "clientID": self.client_id,
            "adapterID": "test",
            "linesStartAt1": True,
            "columnsStartAt1": True,
            "supportsVariableType": True,
            "supportsRunInTerminalRequest": True,
            "supportsArgsCanBeInterpretedByShell": True,
            "supportsStartDebuggingRequest": False,
        }

        self.debuggee = None
        """The harness-owned process: debuggee for attach, launcher for terminal launch."""

        self.debuggee_is_launcher = False
        """Whether debuggee is the runInTerminal launcher supervisor."""

        self.adapter = None
        """psutil.Popen instance for the adapter process."""

        self._adapter_tracker = None

        self.expected_adapter_sockets = {
            "client": {"host": some.str, "port": some.int, "internal": False},
        }
        """The sockets which the adapter is expected to report."""

        self.adapter_endpoints = None
        """Name of the file that contains the adapter endpoints information.

        This file is generated by the adapter when it opens the listener sockets,
        and deleted by it when it exits.
        """

        self.channel = None
        """JsonMessageChannel to the adapter."""

        self.captured_output = {"stdout", "stderr"}
        """Before the debuggee is spawned, this is the set of stdio streams that
        should be captured once it is spawned.

        After it is spawned, this is a CapturedOutput object capturing those streams.
        """

        self.backchannel = None
        """The BackChannel object to talk to the debuggee.

        Must be explicitly created with open_backchannel().
        """

        self.scratchpad = comms.ScratchPad(self)
        """The ScratchPad object to talk to the debuggee."""

        self.start_command = None
        """Set to either "launch" or "attach" just before the corresponding request is sent.
        """

        self.start_request = None
        """The "launch" or "attach" request that started executing code in this session.
        """

        self.expected_exit_code: int | Some | None = 0
        """The expected exit code for the debuggee process.

        If None, the debuggee is not expected to exit when the Session is closed.

        If not None, this is validated against both exit_code and debuggee.returncode.
        """

        self.exit_code = None
        """The actual exit code for the debuggee process, as received from DAP.
        """

        self.config = config.DebugConfig(
            debug_config
            if debug_config is not None
            else {
                "justMyCode": True,
                "name": "Test",
                "type": "python",
            }
        )
        """The debug configuration for this session."""

        self.exit_code_unavailable = (
            "Subprocess bootstrap does not own the Python entry point."
            if self.is_subprocess
            else None
        )
        """An explicit reason why this session cannot report an exit code.

        None requires exactly one "exited" event before "terminated".
        """

        self.before_connect = lambda address: None
        """Invoked right before a socket connection to the adapter is established.
        """

        self.before_request = lambda command, arguments: None
        """Invoked for every outgoing request in this session, allowing any final
        tweaks to the request before it is sent.
        """

        self.log_dir = (
            None if log.log_dir is None else py.path.local(log.log_dir) / str(self)
        )
        """The log directory for this session. Passed via DEBUGPY_LOG_DIR to all spawned
        child processes.

        If set to None, DEBUGPY_LOG_DIR is not automatically added, but tests can still
        provide it manually.
        """

        self.tmpdir = Session.tmpdir / str(self)
        self.tmpdir.ensure(dir=True)

        self.timeline = timeline.Timeline(str(self))
        self.ignore_unobserved.extend(
            [
                timeline.Event("module"),
                timeline.Event("capabilities"),
                timeline.Event("loadedSource"),
                timeline.Event("continued"),
                timeline.Event("debugpyWaitingForServer"),
                timeline.Event("debugpySockets"),
                timeline.Event("thread", some.dict.containing({"reason": "started"})),
                timeline.Event("thread", some.dict.containing({"reason": "exited"})),
                timeline.Event("output", some.dict.containing({"category": "stdout"})),
                timeline.Event("output", some.dict.containing({"category": "stderr"})),
                timeline.Event("output", some.dict.containing({"category": "console"})),
                timeline.Event(
                    "output", some.dict.containing({"category": "important"})
                ),
            ]
        )

        # Expose some common members of timeline directly - these should be the ones
        # that are the most straightforward to use, and are difficult to use incorrectly.
        # Conversely, most tests should restrict themselves to this subset of the API,
        # and avoid calling members of timeline directly unless there is a good reason.
        self.new = self.timeline.new
        self.observe = self.timeline.observe
        self.wait_for_next = self.timeline.wait_for_next
        self.proceed = self.timeline.proceed
        self.expect_new = self.timeline.expect_new
        self.expect_realized = self.timeline.expect_realized
        self.all_occurrences_of = self.timeline.all_occurrences_of
        self.observe_all = self.timeline.observe_all

        spawn_adapter = self.spawn_adapter
        self.spawn_adapter = lambda *args, **kwargs: spawn_adapter(*args, **kwargs)
        self.spawn_adapter.env = util.Env()

        spawn_debuggee = self.spawn_debuggee
        self.spawn_debuggee = lambda *args, **kwargs: spawn_debuggee(*args, **kwargs)
        self.spawn_debuggee.env = util.Env()

    def __str__(self):
        return f"Session[{self.id}]"

    @property
    def adapter_id(self):
        return f"Adapter[{self.id}]"

    @property
    def debuggee_id(self):
        return f"Debuggee[{self.id}]"

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        log.info("Ending {0}.", self)

        if self.timeline.is_frozen:
            self.timeline.unfreeze()

        # Only wait for exit if there was no exception in the test - if there was one,
        # the debuggee might still be waiting for further requests.
        if exc_type is None:
            # If expected_exit_code is set to None, the debuggee is not expected to
            # exit after this Session is closed (e.g. because another Session will
            # attach to it later on).
            if self.expected_exit_code is not None:
                self.wait_for_exit()
        else:
            # Log the error, in case another one happens during shutdown.
            log.swallow_exception(exc_info=(exc_type, exc_val, exc_tb))

        teardown_error = None
        if exc_type is None:
            try:
                self.disconnect()
                self.timeline.close()
            except Exception as error:
                # A failed drain must not prevent owned-process cleanup below.
                teardown_error = error
                log.swallow_exception(
                    "{0} did not disconnect gracefully; forcing cleanup:",
                    self.adapter_id,
                )
        else:
            # If there was an exception, don't try to send any more messages to avoid
            # spamming log with irrelevant entries - just close the channel and kill
            # all the processes immediately. Don't close or finalize the timeline,
            # either, since it'll likely have unobserved events in it.
            if self.adapter is not None:
                log.info("Killing {0}.", self.adapter_id)
                try:
                    self.adapter.kill()
                except Exception:
                    pass
            if self.debuggee is not None:
                log.info("Killing {0}.", self.debuggee_id)
                try:
                    self.debuggee.kill()
                    self.debuggee.wait(timeout=5)
                except psutil.NoSuchProcess:
                    pass
                except (psutil.AccessDenied, psutil.TimeoutExpired):
                    log.swallow_exception("Error cleaning up {0}:", self.debuggee_id)
                finally:
                    if self.debuggee.poll() is not None:
                        watchdog.unregister_spawn(self.debuggee.pid, self.debuggee_id)
            try:
                self.disconnect(force=True)
            except Exception:
                # Preserve the original test error, but continue process cleanup.
                log.swallow_exception("Error closing {0} channel:", self.adapter_id)

        if self._adapter_tracker is not None:
            self._adapter_tracker.close(
                kill=exc_type is not None or teardown_error is not None
            )

        if (
            self._adapter_tracker is not None
            and exc_type is None
            and self.expected_exit_code is not None
            and teardown_error is None
        ):
            try:
                self._adapter_tracker.wait(timeout=30)
            except (RuntimeError, psutil.Error) as error:
                teardown_error = error
                log.swallow_exception(
                    "{0} did not exit gracefully; forcing cleanup:", self.adapter_id
                )
            finally:
                self._adapter_tracker.close(kill=teardown_error is not None)

        if self.adapter is not None:
            log.info(
                "Waiting for {0} with PID={1} to exit.",
                self.adapter_id,
                self.adapter.pid,
            )
            try:
                if teardown_error is not None:
                    self.adapter.kill()
                try:
                    self.adapter.wait(
                        timeout=(
                            5
                            if teardown_error is not None or exc_type is not None
                            else 30
                        )
                    )
                except (subprocess.TimeoutExpired, psutil.TimeoutExpired):
                    if teardown_error is None:
                        teardown_error = RuntimeError(
                            f"Timed out waiting for {self.adapter_id} to exit."
                        )
                    log.swallow_exception(
                        "{0} did not exit gracefully; killing:", self.adapter_id
                    )
                    self.adapter.kill()
                    self.adapter.wait(timeout=5)
            except Exception as error:
                if teardown_error is None:
                    teardown_error = error
                log.swallow_exception("Error cleaning up {0}:", self.adapter_id)
            finally:
                # Keep an unreaped process registered for watchdog recovery.
                if self.adapter.poll() is not None:
                    watchdog.unregister_spawn(self.adapter.pid, self.adapter_id)
                    self.adapter = None

        if (
            exc_type is None
            and self.expected_exit_code is not None
            and self.adapter_endpoints is not None
            and self.adapter_endpoints.check()
            and teardown_error is None
        ):
            teardown_error = RuntimeError(
                "Endpoints file remains after adapter process exit."
            )

        if self.backchannel is not None:
            self.backchannel.close()
            self.backchannel = None

        # Work around https://bugs.python.org/issue37380
        # A detached debuggee may deliberately remain alive. An unreaped owned
        # adapter, however, must retain its real status for watchdog recovery.
        for popen in (self.debuggee,):
            if popen is not None and popen.returncode is None:
                popen.returncode = -1

        if teardown_error is not None and exc_type is None:
            endpoints_exist = (
                self.adapter_endpoints is not None and self.adapter_endpoints.check()
            )
            raise RuntimeError(
                f"{self.adapter_id} teardown failed: {teardown_error}\n"
                f"Endpoints file: {self.adapter_endpoints}\n"
                f"Endpoints file exists: {endpoints_exist}\n"
                f"Logs: {self.log_dir}"
            ) from teardown_error

    @property
    def ignore_unobserved(self):
        return self.timeline.ignore_unobserved
    
    @property
    def is_subprocess(self):
        return "subProcessId" in self.config

    def open_backchannel(self, timeout=None):
        assert self.backchannel is None
        self.backchannel = comms.BackChannel(self, timeout=timeout)
        self.backchannel.listen()
        return self.backchannel

    def _init_log_dir(self):
        if self.log_dir is None:
            return False

        log.info("Logs for {0} will be in {1}", self, json.repr(self.log_dir))
        try:
            self.log_dir.remove()
        except Exception:
            pass
        self.log_dir.ensure(dir=True)

        # Make subsequent calls of this method no-op for the remainder of the session.
        self._init_log_dir = lambda: True
        return True

    def _make_env(self, base_env, codecov=True):
        env = util.Env.snapshot()

        if base_env is not None:
            base_env = dict(base_env)
            python_path = base_env.pop("PYTHONPATH", None)
            if python_path is not None:
                env.prepend_to("PYTHONPATH", python_path)
            env.update(base_env)

        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONWARNINGS"] = "error"
        env["DEBUGPY_TEST_SESSION_ID"] = str(self.id)
        env.prepend_to("PYTHONPATH", DEBUGGEE_PYTHONPATH.strpath)
        env["PYTHONPATH"] = _append_pythonpath_entry(
            env["PYTHONPATH"], _debugpy_source_pythonpath()
        )

        if self._init_log_dir():
            env.update(
                {
                    "DEBUGPY_LOG_DIR": self.log_dir.strpath,
                    "PYDEVD_DEBUG": "True",
                    "PYDEVD_DEBUG_FILE": (self.log_dir / "debugpy.server.log").strpath,
                }
            )

        if self.backchannel is not None:
            env["DEBUGPY_TEST_BACKCHANNEL_PORT"] = str(self.backchannel.port)

        if not codecov:
            # Disable codecov subprocess hook for that process.
            env.pop("COV_CORE_SOURCE", None)

        return env

    def _make_python_cmdline(self, exe, *args):
        return [
            str(s.strpath if isinstance(s, py.path.local) else s) for s in [exe, *args]
        ]

    def spawn_debuggee(
        self, args, cwd=None, exe=sys.executable, setup=None, *, new_console=False
    ):
        assert self.debuggee is None
        assert not len(self.captured_output - {"stdout", "stderr"})
        assert not new_console or not self.captured_output

        args = self._make_python_cmdline(exe, *args)
        cwd = cwd.strpath if isinstance(cwd, py.path.local) else cwd

        self._adapter_tracker = comms.AdapterTracker(self)
        env = self._make_env(self.spawn_debuggee.env, codecov=False)
        env["DEBUGPY_TEST_ADAPTER_OWNER"] = self._adapter_tracker.endpoint
        self.adapter_endpoints = self.tmpdir / "adapter_endpoints"
        env["DEBUGPY_ADAPTER_ENDPOINTS"] = self.adapter_endpoints.strpath
        if setup is not None:
            env["DEBUGPY_TEST_DEBUGGEE_SETUP"] = setup

        log.info(
            "Spawning {0}:\n\n"
            "Current directory: {1}\n\n"
            "Command line: {2}\n\n"
            "Environment variables: {3}\n\n",
            self.debuggee_id,
            json.repr(cwd),
            json.repr(args),
            json.repr(env),
        )

        popen_fds = {}
        capture_fds = {}
        for stream_name in self.captured_output:
            rfd, wfd = os.pipe()
            popen_fds[stream_name] = wfd
            capture_fds[stream_name] = rfd
        console_kwargs = (
            {"creationflags": subprocess.CREATE_NEW_CONSOLE}
            if new_console
            else {"stdin": subprocess.PIPE}
        )
        self.debuggee = psutil.Popen(
            args, cwd=cwd, env=env, bufsize=0, **console_kwargs, **popen_fds
        )
        log.info("Spawned {0} with PID={1}", self.debuggee_id, self.debuggee.pid)
        watchdog.register_spawn(self.debuggee.pid, self.debuggee_id)

        if len(capture_fds):
            self.captured_output = output.CapturedOutput(self, **capture_fds)
        for fd in popen_fds.values():
            os.close(fd)

    def wait_for_adapter_socket(self, timeout=20):
        """Return the published client address, or fail with startup diagnostics."""
        log.info(
            "Waiting for {0} to open the client listener socket...", self.adapter_id
        )
        deadline = time.monotonic() + timeout
        publication_error = None
        while True:
            if self._adapter_tracker is not None:
                try:
                    self._adapter_tracker.check()
                except RuntimeError as exc:
                    raise self._adapter_startup_error(str(exc)) from exc
            exit_code = self.debuggee.poll()
            if exit_code is not None:
                raise self._adapter_startup_error(
                    f"debuggee exited with code {exit_code} before publishing endpoints"
                ) from publication_error

            try:
                with open(self.adapter_endpoints.strpath, encoding="utf-8") as f:
                    endpoints = json.loads(f.read())
            except FileNotFoundError:
                pass
            except (JSONDecodeError, UnicodeDecodeError) as exc:
                publication_error = exc
            except OSError as exc:
                raise self._adapter_startup_error(
                    f"cannot read adapter endpoints: {exc}"
                ) from exc
            else:
                if isinstance(endpoints, dict) and "error" in endpoints:
                    raise self._adapter_startup_error(str(endpoints["error"]))
                client = (
                    endpoints.get("client") if isinstance(endpoints, dict) else None
                )
                if isinstance(client, dict):
                    host, port = client.get("host"), client.get("port")
                    if (
                        isinstance(host, str)
                        and host
                        and type(port) is int
                        and 0 < port < 65536
                    ):
                        return host, port
                raise self._adapter_startup_error(
                    f"invalid client endpoint: {client!r}"
                )

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                reason = f"timed out after {timeout}s waiting for adapter endpoints"
                if publication_error is not None:
                    reason += f"; last publication error: {publication_error}"
                raise self._adapter_startup_error(reason) from publication_error
            time.sleep(min(0.1, remaining))

    def _adapter_startup_error(self, reason):
        captured = self.captured_output
        if (
            isinstance(captured, output.CapturedOutput)
            and self.debuggee.poll() is not None
        ):
            captured.wait(timeout=1)
        diagnostics = [
            f"{self.adapter_id} startup failed: {reason}",
            f"Requested address: {self.config.get('connect')!r}",
            f"Debuggee PID: {self.debuggee.pid}",
            f"Endpoints file: {self.adapter_endpoints}",
            f"Logs: {self.log_dir}",
        ]
        for name in ("stdout", "stderr"):
            text = "<not captured>"
            if isinstance(captured, output.CapturedOutput) and name in captured:
                text = getattr(captured, name)().decode("utf-8", errors="replace")
            diagnostics.append(f"Captured {name}:\n{text}")
        return RuntimeError("\n".join(diagnostics))

    def spawn_adapter(self, args=()):
        assert self.adapter is None
        assert self.channel is None

        args = self._make_python_cmdline(
            sys.executable, os.path.dirname(debugpy.adapter.__file__), *args
        )
        env = self._make_env(self.spawn_adapter.env)

        log.info(
            "Spawning {0}:\n\n"
            "Command line: {1}\n\n"
            "Environment variables: {2}\n\n",
            self.adapter_id,
            json.repr(args),
            json.repr(env),
        )
        self.adapter = psutil.Popen(
            args,
            bufsize=0,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
        )
        log.info("Spawned {0} with PID={1}", self.adapter_id, self.adapter.pid)
        watchdog.register_spawn(self.adapter.pid, self.adapter_id)

        stream = messaging.JsonIOStream.from_process(self.adapter, name=self.adapter_id)
        self._start_channel(stream)

    def expect_server_socket(self, port=some.int):
        self.expected_adapter_sockets["server"] = {
            "host": some.str,
            "port": port,
            "internal": True,
        }

    def connect_to_adapter(self, address):
        assert self.channel is None

        self.before_connect(address)
        host, port = address
        log.info("Connecting to {0} at {1}:{2}", self.adapter_id, host, port)

        self.expected_adapter_sockets["client"]["port"] = port
        if self.is_subprocess:
            # The parent adapter is already accepting debug server connections.
            self.expect_server_socket()

        sock = sockets.create_client_for_host(host)
        sock.connect(address)

        stream = messaging.JsonIOStream.from_socket(sock, name=self.adapter_id)
        self._start_channel(stream)

    def start(self):
        config = self.config
        request = config.get("request", None)
        if request == "attach":
            host = config["connect"]["host"]
            port = config["connect"]["port"]
            self.connect_to_adapter((host, port))
            return self.request_attach()
        else:
            raise ValueError(
                f'Unsupported "request":{json.repr(request)} in session.config'
            )

    def request(self, *args, **kwargs):
        freeze = kwargs.pop("freeze", True)
        raise_if_failed = kwargs.pop("raise_if_failed", True)
        return (
            self.send_request(*args, **kwargs)
            .wait_for_response(freeze=freeze, raise_if_failed=raise_if_failed)
            .body
        )

    def send_request(self, command, arguments=None, proceed=True):
        self.before_request(command, arguments)

        if (
            command in ("disconnect", "terminate")
            and self.start_command == "attach"
            and self.exit_code is None
            and self.exit_code_unavailable is None
        ):
            self.exit_code_unavailable = (
                "Attach session ended before the process reported its exit."
            )

        if self.timeline.is_frozen and proceed:
            self.proceed()

        if command in ("launch", "attach"):
            self.start_command = command

        message = self.channel.send_request(command, arguments)
        request = self.timeline.record_request(message)

        if command in ("launch", "attach"):
            self.start_request = request

        # Register callback after recording the request, so that there's no race
        # between it being recorded, and the response to it being received.
        message.on_response(lambda response: self._process_response(request, response))

        return request

    def _process_event(self, event):
        occ = self.timeline.record_event(event, block=False)

        if event.event == "exited":
            self.observe(occ)
            self.exit_code = event("exitCode", int)
            self.exit_reason = event("reason", str, optional=True)
            assert self.exit_code == self.expected_exit_code

        elif event.event == "terminated":
            # Server socket should be closed next.
            self.expected_adapter_sockets.pop("server", None)

        elif event.event == "debugpyAttach":
            self.observe(occ)
            pid = event("subProcessId", int)
            watchdog.register_spawn(pid, f"{self.debuggee_id}-subprocess-{pid}")

        elif event.event == "debugpySockets":
            sockets = list(event("sockets", json.array(json.object())))
            for purpose, expected_socket in self.expected_adapter_sockets.items():
                if expected_socket is None:
                    continue
                matched_socket = next(
                    (
                        socket
                        for socket in sockets
                        if socket == expected_socket
                    ),
                    None,
                )
                assert matched_socket is not None, (
                    f"Expected {purpose} socket {expected_socket} "
                    "not reported by adapter"
                )
                sockets.remove(matched_socket)
            assert not sockets, f"Unexpected sockets reported by adapter: {sockets}"

            if self.start_command == "launch":
                if "launcher" in self.expected_adapter_sockets:
                    # If adapter has just reported the launcher socket, it shouldn't be
                    # reported thereafter.
                    self.expected_adapter_sockets["launcher"] = None
                elif "server" in self.expected_adapter_sockets:
                    # If adapter just reported the server socket, the next event should
                    # report the launcher socket.
                    self.expected_adapter_sockets["launcher"] = {
                        "host": some.str,
                        "port": some.int,
                        "internal": True,
                    }

    def run_in_terminal(self, args, cwd, env):
        exe = args.pop(0)
        if getattr(self, "_run_in_terminal_args_can_be_interpreted_by_shell", False):
            exe = self._shell_unquote(exe)
            args = [self._shell_unquote(a) for a in args]
        self.spawn_debuggee.env.update(env)
        # An empty DAP cwd means to inherit the terminal's current directory.
        self.spawn_debuggee(args, cwd or None, exe=exe)
        self.debuggee_is_launcher = True
        return {}

    @staticmethod
    def _shell_unquote(s):
        s = str(s)
        if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
            return s[1:-1]
        return s

    @classmethod
    def _split_shell_arg_string(cls, s):
        """Split a shell argument string into args, honoring simple quotes.

        This is intentionally minimal: it matches how terminals remove
        surrounding quotes before passing args to the spawned process, which
        the tests need to emulate when "argsCanBeInterpretedByShell" is set.
        """
        s = str(s)
        args = []
        current = []
        quote = None

        def flush():
            if current:
                args.append("".join(current))
                current.clear()

        for ch in s:
            if quote is None:
                if ch.isspace():
                    flush()
                    continue
                if ch in ('"', "'"):
                    quote = ch
                    continue
                current.append(ch)
            else:
                if ch == quote:
                    quote = None
                    continue
                current.append(ch)
        flush()

        return [cls._shell_unquote(a) for a in args]

    def _process_request(self, request):
        self.timeline.record_request(request, block=False)
        if request.command == "runInTerminal":
            args = request("args", json.array(str, vectorize=True))
            args_can_be_interpreted_by_shell = request(
                "argsCanBeInterpretedByShell", False
            )
            if len(args) > 0 and args_can_be_interpreted_by_shell:
                # The final arg is a string that contains multiple actual
                # arguments. Split it like a shell would, honoring quoting, so
                # paths containing spaces survive intact.
                last_arg = args.pop()
                args += self._split_shell_arg_string(last_arg)
            cwd = request("cwd", ".")
            env = request("env", json.object(str))
            try:
                self._run_in_terminal_args_can_be_interpreted_by_shell = (
                    args_can_be_interpreted_by_shell
                )
                return self.run_in_terminal(args, cwd, env)
            except Exception as exc:
                log.swallow_exception('"runInTerminal" failed:')
                raise request.cant_handle(str(exc))
            finally:
                self._run_in_terminal_args_can_be_interpreted_by_shell = False

        elif request.command == "startDebugging":
            pid = request("configuration", dict)("subProcessId", int)
            watchdog.register_spawn(pid, f"{self.debuggee_id}-subprocess-{pid}")
            return {}

        else:
            raise request.isnt_valid("not supported")

    def _process_response(self, request, response):
        self.timeline.record_response(request, response, block=False)
        # A disconnect response can precede trailing events and transport EOF.
        # The main thread drains the channel; a handler must not close its reader
        # underneath the parser or prevent owned-process cleanup.

    def _process_disconnect(self):
        self.timeline.mark("disconnect", block=False)

    def _start_channel(self, stream):
        handlers = messaging.MessageHandlers(
            request=self._process_request,
            event=self._process_event,
            disconnect=self._process_disconnect,
        )
        self.channel = messaging.JsonMessageChannel(stream, handlers)
        self.channel.start()

        def wait_for_startup(expectation):
            occurrence = self.wait_for_next(expectation | timeline.Mark("disconnect"))
            if occurrence == timeline.Mark("disconnect"):
                reason = self.channel.disconnect_reason
                raise RuntimeError(
                    f"{self.adapter_id} disconnected during startup: {reason}"
                ) from reason

        wait_for_startup(
            timeline.Event(
                "output",
                {
                    "category": "telemetry",
                    "output": "ptvsd",
                    "data": {"packageVersion": some.str},
                },
            )
            & timeline.Event(
                "output",
                {
                    "category": "telemetry",
                    "output": "debugpy",
                    "data": {"packageVersion": some.str},
                },
            )
        )

        wait_for_startup(timeline.Event("debugpySockets"))

        self.initialize_response = self.request("initialize", self.capabilities)

    def all_events(self, event, body=some.object):
        return [
            occ.body
            for occ in self.timeline.all_occurrences_of(timeline.Event(event, body))
        ]

    def output(self, category):
        """Returns all output of a given category as a single string, assembled from
        all the "output" events received for that category so far.
        """
        events = self.all_events("output", some.dict.containing({"category": category}))
        return "".join(event("output", str) for event in events)

    def _request_start(self, method):
        self.config.normalize()
        start_request = self.send_request(method, self.config)

        # Depending on whether it's "noDebug" or not, we either get the "initialized"
        # event, or an immediate response to our request.
        self.timeline.wait_until_realized(
            timeline.Event("initialized") | timeline.Response(start_request),
            freeze=True,
        )

        if start_request.response is not None:
            # It was an immediate response - either the request failed, or there is
            # no configuration stage for this debug session.
            start_request.response.result  # raise exception if failed
            return self.wait_for_process()

        # We got "initialized" - now we need to yield to the caller, so that it can
        # configure the session before it starts running.
        return self._ConfigurationContextManager(self)

    class _ConfigurationContextManager(object):
        """Handles the start configuration sequence from "initialized" event until
        start_request receives a response.
        """

        def __init__(self, session):
            self.session = session
            self._entered = False

        def __enter__(self):
            self._entered = True
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            self.session.request("configurationDone")
            self.session.start_request.wait_for_response()
            self.session.wait_for_process()

        def __del__(self):
            assert self._entered, (
                "The return value of request_launch() or request_attach() must be "
                "used in a with-statement."
            )

    def request_launch(self):
        pythonpath_key = _find_pythonpath_key(self.config.env)
        if pythonpath_key is not None:
            value = self.config.env[pythonpath_key]
            if isinstance(value, str):
                # If specified, launcher will use it in lieu of PYTHONPATH it inherited
                # from the adapter when spawning debuggee, so we need to adjust again.
                if value:
                    value = DEBUGGEE_PYTHONPATH.strpath + os.path.pathsep + value
                else:
                    value = DEBUGGEE_PYTHONPATH.strpath
                value = _append_pythonpath_entry(value, _debugpy_source_pythonpath())
                self.config.env[pythonpath_key] = value

        # Adapter is going to start listening for server and spawn the launcher at
        # this point. Server socket gets reported first.
        self.expect_server_socket()

        return self._request_start("launch")

    def request_attach(self):
        # In attach(listen) scenario, adapter only starts listening for server
        # after receiving the "attach" request.
        listen = self.config.get("listen", None)
        if listen is not None:
            assert "server" not in self.expected_adapter_sockets
            port = listen["port"]
            expected_port = some.int if port == 0 else port
            self.expect_server_socket(expected_port)
        return self._request_start("attach")

    def request_continue(self):
        self.request("continue", freeze=False)

    def set_breakpoints(self, path, lines):
        """Sets breakpoints in the specified file, and returns the list of all the
        corresponding DAP Breakpoint objects in the same order.

        If lines are specified, it should be an iterable in which every element is
        either a line number or a string. If it is a string, then it is translated
        to the corresponding line number via get_marked_line_numbers(path).

        If lines=all, breakpoints will be set on all the marked lines in the file.
        """

        # Don't fetch line markers unless needed - in some cases, the breakpoints
        # might be set in a file that does not exist on disk (e.g. remote attach).
        get_marked_line_numbers = lambda: code.get_marked_line_numbers(path)

        if lines is all:
            lines = get_marked_line_numbers().keys()

        def make_breakpoint(line):
            if isinstance(line, int):
                descr = str(line)
            else:
                marker = line
                line = get_marked_line_numbers()[marker]
                descr = f"{line} (@{marker})"
            bp_log.append((line, descr))
            return {"line": line}

        bp_log = []
        breakpoints = self.request(
            "setBreakpoints",
            {
                "source": {"path": path},
                "breakpoints": [make_breakpoint(line) for line in lines],
            },
        )("breakpoints", json.array())

        bp_log = sorted(bp_log, key=lambda pair: pair[0])
        bp_log = ", ".join((descr for _, descr in bp_log))
        log.info("Breakpoints set in {0}: {1}", path, bp_log)

        return breakpoints

    def get_variables(self, *varnames, **kwargs):
        """Fetches the specified variables from the frame specified by frame_id, or
        from the topmost frame in the last "stackTrace" response if frame_id is not
        specified.

        If varnames is empty, then all variables in the frame are returned. The result
        is an OrderedDict, in which every entry has variable name as the key, and a
        DAP Variable object as the value. The original order of variables as reported
        by the debugger is preserved.

        If varnames is not empty, then only the specified variables are returned.
        The result is a tuple, in which every entry is a DAP Variable object; those
        entries are in the same order as varnames.
        """

        assert self.timeline.is_frozen

        frame_id = kwargs.pop("frame_id", None)
        if frame_id is None:
            stackTrace_responses = self.all_occurrences_of(
                timeline.Response(timeline.Request("stackTrace"))
            )
            assert stackTrace_responses, (
                "get_variables() without frame_id requires at least one response "
                'to a "stackTrace" request in the timeline.'
            )
            stack_trace = stackTrace_responses[-1]
            frame_id = stack_trace.body.get("stackFrames", json.array())[0]("id", int)

        scopes = self.request("scopes", {"frameId": frame_id})("scopes", json.array())
        assert len(scopes) > 0

        variables = self.request(
            "variables", {"variablesReference": scopes[0]("variablesReference", int)}
        )("variables", json.array())

        variables = collections.OrderedDict(((v("name", str), v) for v in variables))
        if varnames:
            assert set(varnames) <= set(variables.keys())
            return tuple((variables[name] for name in varnames))
        else:
            return variables

    def get_variable(self, varname, frame_id=None):
        """Same as get_variables(...)[0]."""
        return self.get_variables(varname, frame_id=frame_id)[0]

    def wait_for_next_event(self, event, body=some.object, freeze=True):
        return self.timeline.wait_for_next(
            timeline.Event(event, body), freeze=freeze
        ).body

    def wait_for_process(self):
        occurrence = self.timeline.wait_for_next(
            timeline.Event("process")
            | timeline.Event("terminated")
            | timeline.Mark("disconnect"),
            freeze=False,
        )
        assert occurrence == timeline.Event("process"), (
            f"Expected 'process' event before session ended, got {occurrence!r}"
        )
        assert occurrence.body == some.dict.containing(
            {
                "startMethod": self.start_request.command,
                "name": some.str,
                "isLocalProcess": True,
                "systemProcessId": some.int,
            }
        )

    def wait_for_stop(
        self,
        reason=some.str,
        expected_frames=None,
        expected_text=None,
        expected_description=None,
        all_threads_stopped=True,
    ):
        stopped = self.wait_for_next_event("stopped")

        expected_stopped = {
            "reason": reason,
            "threadId": some.int,
            "allThreadsStopped": all_threads_stopped,
        }
        if expected_text is not None:
            expected_stopped["text"] = expected_text
        if expected_description is not None:
            expected_stopped["description"] = expected_description
        if stopped("reason", str) not in [
            "step",
            "exception",
            "breakpoint",
            "data breakpoint",
            "entry",
            "goto",
        ]:
            expected_stopped["preserveFocusHint"] = True
        assert stopped == some.dict.containing(expected_stopped)

        tid = stopped("threadId", int)
        stack_trace = self.request("stackTrace", {"threadId": tid})
        frames = stack_trace("stackFrames", json.array()) or []
        assert len(frames) == stack_trace("totalFrames", int)

        if expected_frames:
            assert len(expected_frames) <= len(frames)
            assert expected_frames == frames[0 : len(expected_frames)]

        fid = frames[0]("id", int)
        return StopInfo(stopped, frames, tid, fid)

    def wait_for_next_subprocess(self):
        message = self.timeline.wait_for_next(
            timeline.Event("debugpyAttach") | timeline.Request("startDebugging")
        )
        if isinstance(message, timeline.EventOccurrence):
            config = message.body
            assert "request" in config
        elif isinstance(message, timeline.RequestOccurrence):
            config = dict(message.body("configuration", dict))
            assert "request" not in config
            config["request"] = "attach"
        child = Session(config)
        # Subprocess debuggees (e.g. Flask reloader, Django dev-server subprocess)
        # may be killed during teardown and exit with a non-zero code.  Allow any
        # integer exit code so the "exited" event handler does not crash the worker.
        child.expected_exit_code = some.int
        return child

    def wait_for_disconnect(self):
        self.timeline.wait_until_realized(timeline.Mark("disconnect"), freeze=True)

    def _is_win_py310_launcher_teardown_av(
        self, returncode: int, exited, killed_on_timeout: bool
    ) -> bool:
        return (
            sys.platform == "win32"
            and sys.version_info[:2] == (3, 10)
            and self.debuggee_is_launcher
            and not killed_on_timeout
            and self.exit_code_unavailable is None
            and len(exited) == 1
            and self.exit_code is not None
            and (
                self.expected_exit_code is None
                or self.exit_code == self.expected_exit_code
            )
            and returncode == _WIN_PY310_TEARDOWN_ACCESS_VIOLATION
        )

    def wait_for_exit(self):
        killed_on_timeout = False
        launcher_killed = False
        if self.debuggee is not None:
            log.info("Waiting for {0} to exit ...", self.debuggee_id)
            try:
                self.debuggee.wait(timeout=10)
            except psutil.TimeoutExpired:
                # Debuggee didn't exit on its own (e.g. Flask dev server).
                killed_on_timeout = True
                log.info("{0} did not exit in time, killing.", self.debuggee_id)
                self.debuggee.kill()
                if self.exit_code is None and self.exit_code_unavailable is None:
                    if self.start_command == "attach":
                        self.exit_code_unavailable = (
                            "The attached debuggee was forcibly killed after an exit timeout."
                        )
                    elif self.start_command == "launch" and self.debuggee_is_launcher:
                        self.exit_code_unavailable = (
                            "The launcher supervisor was forcibly killed after an exit timeout."
                        )
                self.debuggee.wait(timeout=5)
                kill_status = (
                    signal.SIGTERM if sys.platform == "win32" else -signal.SIGKILL
                )
                launcher_killed = (
                    self.debuggee_is_launcher and self.debuggee.returncode == kill_status
                )
            except Exception:
                pass
            finally:
                if self.debuggee.returncode is not None:
                    watchdog.unregister_spawn(self.debuggee.pid, self.debuggee_id)

        self.wait_for_terminated()
        self.timeline.freeze()

        exited = self.all_events("exited")
        if self.exit_code_unavailable is None:
            assert len(exited) == 1, 'Expected exactly one "exited" event.'
        else:
            assert len(exited) <= 1
        if exited:
            self.expect_realized(
                timeline.Event("exited") >> timeline.Event("terminated")
            )

        if self.debuggee is not None:
            returncode = normalize_exit_code(self.debuggee.returncode)
            if self._is_win_py310_launcher_teardown_av(
                returncode, exited, killed_on_timeout
            ):
                log.warning(
                    "Ignoring Windows Python 3.10 launcher teardown 0xC0000005 "
                    "after clean DAP exit (exit_code={0}).",
                    self.exit_code,
                )
            else:
                if self.expected_exit_code is not None:
                    assert returncode == self.expected_exit_code
                # The launcher's kill status is not the debuggee's DAP exit code.
                if self.exit_code is not None and not launcher_killed:
                    assert returncode == self.exit_code
        return self.exit_code

    def wait_for_terminated(self):
        self.timeline.wait_until_realized(timeline.Event("terminated"))

    def captured_stdout(self, encoding=None):
        assert self.debuggee is not None
        return self.captured_output.stdout(encoding)

    def captured_stderr(self, encoding=None):
        assert self.debuggee is not None
        return self.captured_output.stderr(encoding)

    def disconnect(self, force=False):
        if self.channel is None:
            return

        channel = self.channel
        try:
            if not force:
                self.request("disconnect")
                self.wait_for_terminated()
        except messaging.JsonIOError:
            pass
        finally:
            try:
                if not force:
                    # Let a stdio peer observe EOF without closing the active reader.
                    # Socket streams share reader/writer and await the peer's EOF.
                    if not channel.stream._shared_reader_writer:
                        channel.stream.close_write()
                    channel.wait(timeout=self.CHANNEL_SHUTDOWN_TIMEOUT)
            finally:
                # If close fails, a join would wait on the same read. Let the
                # caller recover the owned process before the parser can exit.
                channel.close()
                channel.wait(timeout=self.CHANNEL_CLOSE_TIMEOUT)
                self.channel = None


Session.reset_counter()
