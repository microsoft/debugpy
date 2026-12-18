# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Shared adapter/foreground-CLI PID attach orchestration."""

import os
import subprocess
import sys
import tempfile
import threading
import time

from debugpy import common
from debugpy.common import _pid_attach_gate as gate
from debugpy.common import json, log, pid_attach
from debugpy.common.pid_attach_session import Attempt
from debugpy.server.injection import has_native_attach_libraries


_NATIVE_ATTACH_UNAVAILABLE = (
    "Native PID attach is unavailable: this debugpy installation does not include "
    "native attach libraries. Install a platform-specific debugpy build, or use "
    "sys.remote_exec with compatible CPython 3.14+ interpreters without forcing "
    "native injection."
)


def _resolve_pid(pid):
    if sys.platform == "win32":
        from debugpy.server.injection.windows import (
            _has_python_dll,
            _resolve_python_pid,
        )

        if not _has_python_dll(pid):
            pid = _resolve_python_pid(pid)
    return pid


def _normalize_config(config):
    from debugpy.server.api import parse_config_value
    from debugpy.common.configuration import validate_integration_options

    normalized = {
        key: parse_config_value(key, value) for key, value in (config or {}).items()
    }
    validate_integration_options(normalized)
    return normalized


def parse_debugpy_args(args):
    """Keep PID startup options, without invoking the backend-selecting CLI."""
    from debugpy.server.api import parse_config_value

    config, log_to, linux_attach_prefer_lldb = {}, None, False
    args = iter(args)

    def value(option):
        try:
            return next(args)
        except StopIteration:
            raise ValueError(
                "Missing value for PID attach debugpyArgs option: " + option
            ) from None

    for arg in args:
        if arg.startswith("--configure-"):
            key = arg[len("--configure-") :]
            config[key] = parse_config_value(key, value(arg), coerce_from_str=True)
        elif arg == "--log-to":
            log_to = value(arg)
        elif arg == "--log-to-stderr":
            # The injector's stderr is captured separately. Target stderr must
            # not become a control transport.
            continue
        elif arg == "--linux-attach-prefer-lldb":
            linux_attach_prefer_lldb = True
        else:
            raise ValueError("Unsupported PID attach debugpyArgs option: " + arg)
    return _normalize_config(config), log_to, linux_attach_prefer_lldb


def _generate_attach_script(setup, descriptor, script_path):
    gate_path = os.path.abspath(gate.__file__)
    return f"""\
import os
_BOOTSTRAP_PATH = {script_path!r}
_DESCRIPTOR = {descriptor!r}
_SETUP = {setup!r}
try:
    _gate_path = {gate_path!r}
    _gate = {{"__file__": _gate_path, "__name__": "_debugpy_pid_attach_gate"}}
    with open(_gate_path, encoding="utf-8") as _source:
        exec(compile(_source.read(), _gate_path, "exec"), _gate)
    _gate["bootstrap"](_DESCRIPTOR, _SETUP)
finally:
    if "cleanup" in globals().get("_gate", {{}}):
        _gate["cleanup"](_BOOTSTRAP_PATH)
    else:
        try:
            os.unlink(_BOOTSTRAP_PATH)
        except OSError:
            pass
"""


def _native_payload(
    script_path, *, start_new_thread=False, wait_for_unlink=None, wait_timeout=2.0
):
    # Keep the DLL's 4095-byte limit independent of configuration/credentials.
    # POSIX debugger expression quoting also forbids quotes and newlines.
    # Path.read_text closes the file itself, so the target never sees an
    # unclosed-file ResourceWarning from this bootstrap read.
    execute = (
        "(lambda p:exec(compile(__import__(bytes([112,97,116,104,108,105,98]).decode())"
        ".Path(p).read_text(bytes([117,116,102,45,56]).decode()),"
        "p,bytes([101,120,101,99]).decode()),{{}}))"
        "(__import__(bytes([111,115]).decode()).fsdecode(bytes({})))"
    ).format(list(os.fsencode(script_path)))
    if not start_new_thread:
        return execute
    if wait_for_unlink is not None:
        # Defer bootstrap imports, dlopen, and claim IPC until LLDB has detached.
        wait = (
            "(lambda o,t:(lambda m,d:all(t.sleep(0.01) is None "
            "for _ in iter(lambda:o.path.exists(m) and t.monotonic()<d,False)))"
            "(o.fsdecode(bytes({})),t.monotonic()+{}))"
            "(__import__(bytes([111,115]).decode()),"
            "__import__(bytes([116,105,109,101]).decode()))"
        ).format(list(os.fsencode(wait_for_unlink)), float(wait_timeout))
        body = "({},{})".format(wait, execute)
    else:
        body = execute
    return (
        "(lambda f:__import__(bytes({}).decode()).start_new_thread(f,()))(lambda:{})"
    ).format(list(b"_thread"), body)


def _injected_current_thread_is_main(backend, post_scheduling_recovery):
    return (
        backend == "native"
        and sys.platform == "darwin"
        and not post_scheduling_recovery
    )


def _check_injection_target(pid):
    getuid = getattr(os, "getuid", None)
    if getuid is None or not os.path.isdir("/proc/{}".format(pid)):
        return
    uid = os.stat("/proc/{}".format(pid)).st_uid
    if uid != getuid():
        raise RuntimeError(
            "Refusing to inject into PID {}: it is owned by uid {}, but this "
            "process runs as uid {}. Use a client with the target's privileges.".format(
                pid, uid, getuid()
            )
        )


class _Worker:
    """An owned fixed-backend process; never an ordinary PID CLI invocation."""

    def __init__(self, descriptor, *, command=None, send_descriptor=True):
        self.descriptor = descriptor
        self.output = ""
        self.done = threading.Event()
        self._send_descriptor = send_descriptor
        command = _worker_command() if command is None else command
        environment = os.environ.copy()
        for key in ("DEBUGPY_SUBPROCESS_NOTIFY", "DEBUGPY_SUBPROCESS_TOKEN"):
            environment.pop(key, None)
        self.process = subprocess.Popen(
            command,
            env=environment,
            stdin=subprocess.PIPE if send_descriptor else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        self.thread = threading.Thread(
            target=self._capture, name="PID attach fixed worker output", daemon=True
        )
        try:
            self.thread.start()
        except BaseException:
            self.process.kill()
            self.process.wait()
            if self.process.stdin is not None:
                self.process.stdin.close()
            self.process.stdout.close()
            raise

    def _capture(self):
        try:
            if self._send_descriptor:
                data = json.dumps(self.descriptor).encode("utf-8")
                self.process.stdin.write(data)
                self.process.stdin.close()
            while True:
                data = self.process.stdout.read(4096)
                if not data:
                    break
                self.output = (self.output + data.decode("utf-8", "replace"))[-65536:]
            self.process.wait()
        except (OSError, ValueError) as exc:
            self.output = (self.output + "\nPID attach worker I/O failed: " + str(exc))[
                -65536:
            ]
        finally:
            self.process.stdout.close()
            self.done.set()

    def poll(self):
        return self.done.is_set() and self.process.poll() is not None

    def close(self, timeout):
        if not self.done.wait(timeout):
            # This kills only our injector, never the target or a user's terminal.
            # An admitted target bootstrap may still be running.
            self.process.kill()
        self.process.wait(timeout=1)
        self.thread.join(1)
        if self.thread.is_alive():
            raise RuntimeError("PID attach worker output did not finish")


def _worker_command():
    command = [sys.executable]
    for key in ("gil", "disable-remote-debug"):
        if key in sys._xoptions:
            value = sys._xoptions[key]
            command += ["-X", key if value is True else "{}={}".format(key, value)]
    return command + [os.path.join(os.path.dirname(__file__), "_attach_pid_worker.py")]


class ElevatedWorker:
    """Track the actual privileged helper, never the terminal's reported PID."""

    def __init__(self, descriptor, attempt, launch=None):
        self.attempt = attempt
        self.backend = descriptor["backend"]
        self.launcher = None
        fd, self.path = tempfile.mkstemp(prefix="debugpy_pid_worker_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(descriptor))
            command = _worker_command() + ["--descriptor", self.path]
            if launch is not None:
                launch(command)
            else:
                import shlex

                shell_command = shlex.join(command)
                quoted = shell_command.replace("\\", "\\\\").replace('"', '\\"')
                script = (
                    'do shell script "{}" with prompt '
                    '"debugpy needs administrator privileges for PID attach" '
                    "with administrator privileges"
                ).format(quoted)
                self.launcher = _Worker(
                    descriptor,
                    command=["osascript", "-e", script],
                    send_descriptor=False,
                )
        except BaseException:
            os.unlink(self.path)
            raise

    @property
    def output(self):
        return self.launcher.output if self.launcher is not None else ""

    def _exited(self):
        record = self.attempt.snapshot()["workers"].get(self.backend, {})
        pid = record.get("worker_started")
        if pid is None:
            return self.launcher is not None and self.launcher.poll()
        try:
            return gate.process_identity(pid) != record["identity"]
        except (OSError, ValueError):
            # A privileged helper can be hidden from process metadata queries.
            # Permission failure (including a hidden /proc entry) is not exit.
            if os.name != "posix":
                return False
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            except OSError:
                return False
            return False

    def poll(self):
        return self._exited() and (self.launcher is None or self.launcher.poll())

    def close(self, timeout):
        end = time.monotonic() + timeout
        try:
            while not self.poll() and time.monotonic() < end:
                self.attempt.changed.wait(min(0.05, max(0, end - time.monotonic())))
                self.attempt.changed.clear()
            if self.launcher is not None:
                self.launcher.close(max(0, end - time.monotonic()))
            if not self._exited():
                raise RuntimeError(
                    "The elevated helper's exit is unconfirmed; unadmitted work was "
                    "revoked, but a terminal or admitted target work was not killed."
                )
        finally:
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass


class Attachment:
    def __init__(
        self,
        pid,
        mode,
        address,
        wait_for_client=False,
        log_to=None,
        adapter_access_token=None,
        config=None,
        *,
        linux_attach_prefer_lldb=False,
        owner="cli",
        on_output=None,
        timeout=common.PROCESS_SPAWN_TIMEOUT,
        worker_factory=_Worker,
        elevate=None,
        force_elevation=False,
    ):
        started = time.monotonic()
        if mode not in ("listen", "connect"):
            raise ValueError("PID attach mode must be listen or connect")
        if wait_for_client:
            raise ValueError("--pid does not support --wait-for-client")
        self.config = _normalize_config(config)
        self.linux_attach_prefer_lldb = bool(linux_attach_prefer_lldb)
        self.preference = os.environ.get("DEBUGPY_USE_INJECTION", "")
        self.remote_available = hasattr(sys, "remote_exec")
        inherited = os.environ.get(pid_attach.INHERITED_ACTION_ENV) or None
        decision = pid_attach.resolve_pid_attach_action(
            self.preference, self.remote_available, inherited_action=inherited
        )
        self._native_available = has_native_attach_libraries()
        if decision.action == "native" and not self._native_available:
            raise RuntimeError(_NATIVE_ATTACH_UNAVAILABLE)
        self.requested_pid = pid
        self.pid = _resolve_pid(pid)
        self.attempt = Attempt(
            self.pid, decision, timeout, owner=owner, started=started
        )
        self.setup = {
            "mode": mode,
            "address": address,
            "log_to": log_to,
            "adapter_access_token": adapter_access_token,
            "config": self.config,
            "server_dir": os.path.dirname(os.path.abspath(__file__)),
        }
        self.worker_factory = worker_factory
        self.elevate = (
            ElevatedWorker if elevate is None and sys.platform == "darwin" else elevate
        )
        self._elevated = force_elevation
        self.worker = None
        self._paths = []
        self._cancelled = threading.Event()
        self._on_output = on_output or (
            lambda category, text: log.info("{0}", text.rstrip())
        )
        self.remote_failure = None
        self._observed = None
        self._worker_output_recorded = False
        self.result = None
        self.error = None
        self.thread = None
        self._on_error = None
        try:
            self._report(decision.reason)
            if self._native_available and self.attempt.deadline is None:
                self._report(
                    "Automatic native recovery requires a finite PID attach timeout; "
                    "the mandatory gate remains active and handshake waiting is unbounded."
                )
        except BaseException:
            self.attempt.close()
            raise

    def _redact(self, text):
        text = self.attempt.redact(text)
        token = self.setup["adapter_access_token"]
        return text.replace(token, "<redacted>") if token else text

    def _report(self, text, category="console"):
        text = (
            self._redact(text) if hasattr(self, "setup") else self.attempt.redact(text)
        )
        self.attempt.history.append(text)
        self._on_output(category, text + "\n")

    def _dispatch(self):
        backend = self.attempt.backend
        if backend == "native":
            self.attempt.dispatch_native()
        state = self.attempt.snapshot()
        post_scheduling_recovery = (
            backend == "native"
            and state["workers"]
            .get("remote_exec", {})
            .get("worker_result", {})
            .get("ok")
            is True
        )
        target_descriptor = self.attempt.descriptor()
        target_descriptor["current_thread_is_main"] = (
            _injected_current_thread_is_main(backend, post_scheduling_recovery)
        )
        fd, path = tempfile.mkstemp(
            prefix="debugpy_attach_{}_".format(self.pid), suffix=".py"
        )
        self._paths.append(path)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(
                _generate_attach_script(self.setup, target_descriptor, path)
            )
        descriptor = {
            "control": self.attempt.descriptor(worker=True),
            "script": path,
            "backend": backend,
            "pid": self.pid,
            "identity": self.attempt.target.identity,
            "deadline": self.attempt.deadline,
            "decision": self.attempt.decision._asdict(),
            "inherited_action": "native" if backend == "native" else None,
            "post_scheduling_recovery": post_scheduling_recovery,
            "linux_attach_prefer_lldb": self.linux_attach_prefer_lldb,
        }
        self._report(
            "Using sys.remote_exec for attach-to-PID."
            if backend == "remote_exec"
            else "Starting fixed-backend native PID injection."
        )
        self.worker = (
            self.elevate(descriptor, self.attempt)
            if self._elevated
            else self.worker_factory(descriptor)
        )
        self._observed = None
        self._worker_output_recorded = False

    @staticmethod
    def _remote_error(result):
        types = {"PermissionError": PermissionError, "RuntimeError": RuntimeError}
        exception = types.get(result["type"], RuntimeError)(result["message"])
        failure = pid_attach.RemoteExecFailure(
            exception, from_remote_exec=result.get("from_remote_exec", False)
        )
        if "facts" in result:
            failure._facts = pid_attach.RemoteExecFacts(**result["facts"])
        return failure

    def _recover(self, reason):
        decision = pid_attach.resolve_pid_attach_action(
            self.preference, self.remote_available, self.remote_failure
        )
        if not self.attempt.select_native(decision, reason):
            return False
        self._report(reason + "\n" + decision.reason)
        self.worker.close(0)
        self._dispatch()
        return True

    def _record_worker_output(self):
        if (
            self.worker is None
            or self._worker_output_recorded
            or not self.worker.output
        ):
            return
        self._worker_output_recorded = True
        details = self._redact(self.worker.output)
        self.attempt.history.append("PID attach helper output:\n" + details)
        log.info("PID attach helper output:\n{0}", details)
        if "--linux-attach-prefer-lldb" in details:
            self._on_output("console", details.rstrip("\n") + "\n")

    def _drain_worker_output(self, timeout=1.0):
        if self.worker is None:
            return
        if not self.worker.poll():
            left = self.attempt.remaining()
            budget = timeout if left is None else max(0.0, min(timeout, left))
            end = time.monotonic() + budget
            while not self.worker.poll() and time.monotonic() < end:
                self.attempt.changed.wait(min(0.05, max(0.0, end - time.monotonic())))
                self.attempt.changed.clear()
        if self._observed is None:
            self._record_worker_output()

    def run(self):
        trace_lldb = (
            self.attempt.owner == "adapter"
            and sys.platform.startswith("linux")
            and self.linux_attach_prefer_lldb
        )
        last_phase = None
        try:
            self._dispatch()
            while True:
                state = self.attempt.snapshot()
                if self._cancelled.is_set() or state["closed"]:
                    raise RuntimeError(self.attempt.cancel())
                worker_state = state["workers"].get(self.attempt.backend, {})
                result = worker_state.get("worker_result")
                if trace_lldb and self.attempt.backend == "native":
                    reason = self.attempt.target.liveness_failure()
                    alive = reason is None
                    phase = (
                        result.get("ok") if result is not None else None,
                        state["admitted"] is not None,
                        state["confirmed"],
                    )
                    if phase != last_phase or not alive:
                        log.info(
                            "Native LLDB attach PID {0}: worker result ok={1}, "
                            "admitted={2}, receipt confirmed={3}, "
                            "remaining budget (s)={4}, liveness failure={5}",
                            self.pid,
                            *phase,
                            self.attempt.remaining(),
                            reason,
                        )
                        last_phase = phase
                else:
                    alive = self.attempt.target.alive()
                if not alive:
                    self._drain_worker_output()
                    raise ProcessLookupError(
                        "PID attach target exited or changed identity"
                    )
                if state["failure"]:
                    raise RuntimeError(
                        "Debugger initialization failed after admission:\n"
                        + state["failure"]
                    )
                if state["confirmed"] and self.worker.poll():
                    self._record_worker_output()
                    self.result = self.attempt.correlation()
                    self._report(
                        "PID attach completed through the accepted authenticated "
                        "{} connection.".format(self.attempt.backend)
                    )
                    return self.result
                if self.worker.poll() and self._observed is None:
                    self._record_worker_output()
                    self._observed = result or {
                        "ok": False,
                        "message": (
                            "PID attach worker exited without a structured result.\n"
                            + self.worker.output
                        ),
                    }
                    if not result:
                        raise RuntimeError(self._observed["message"])
                    if not result.get("ok"):
                        if self.attempt.backend == "remote_exec":
                            self.remote_failure = self._remote_error(result)
                            self._report(self.remote_failure.format())
                            if state["admitted"] is None:
                                if (
                                    sys.platform == "darwin"
                                    and self.elevate is not None
                                    and not self._elevated
                                    and self.remote_failure.facts.category
                                    == "permission"
                                ):
                                    self.worker.close(0)
                                    self.attempt.renew_worker()
                                    self._elevated = True
                                    self._report(
                                        "Requesting elevated fixed-backend remote scheduling within the original budget."
                                    )
                                    self._dispatch()
                                    continue
                                if not self._native_available:
                                    raise RuntimeError(
                                        self.remote_failure.format(
                                            _NATIVE_ATTACH_UNAVAILABLE
                                        )
                                    ) from self.remote_failure
                                if self._recover(
                                    "Remote scheduling failed before admission."
                                ):
                                    continue
                                raise self.remote_failure
                        elif not state["confirmed"]:
                            raise RuntimeError(
                                "Native injection failed:\n" + result["message"]
                            )
                    elif self.attempt.backend == "remote_exec":
                        self._report("sys.remote_exec scheduled the gated bootstrap.")
                left = self.attempt.remaining()
                if left is not None and left <= 0:
                    raise TimeoutError(
                        "Timed out waiting for the accepted authenticated PID attach "
                        "connection (private receipt version 1 required).\n"
                        + self.attempt.cancel()
                    )
                boundary = self.attempt.remote_boundary
                if (
                    self.attempt.backend == "remote_exec"
                    and self._native_available
                    and boundary is not None
                    and self.attempt.clock() >= boundary
                    and state["admitted"] is None
                ):
                    if not self.worker.poll() or not result:
                        raise RuntimeError(
                            "Remote scheduling outcome/helper exit is unknown; "
                            "automatic native recovery is withheld."
                        )
                    if self._recover(
                        "Remote admission window elapsed; generation 0 was permanently "
                        "withdrawn before selecting native generation 1."
                    ):
                        continue
                self.attempt.changed.wait(0.05 if left is None else min(0.05, left))
                self.attempt.changed.clear()
        except Exception as exc:
            terminal = self.attempt.cancel(close_control=True)
            self._cancelled.set()
            if self.remote_failure is not None and self.attempt.backend == "native":
                exc = pid_attach.AttachError(self.remote_failure, exc)
            helper_entry = (
                "PID attach helper output:\n" + self._redact(self.worker.output)
                if self.worker is not None and self.worker.output
                else ""
            )
            self.error = RuntimeError(
                self._redact(str(exc))
                + "\n"
                + terminal
                + "\n"
                + "\n".join(self.attempt.history)
                + (
                    "\n" + helper_entry
                    if helper_entry and helper_entry not in self.attempt.history
                    else ""
                )
            )
            raise self.error from exc

    def start(self, on_error):
        self._on_error = on_error

        def run():
            try:
                self.run()
            except Exception as exc:
                on_error(str(exc))

        self.thread = threading.Thread(
            target=run, name="PID attach supervisor", daemon=True
        )
        try:
            self.thread.start()
        except Exception:
            if self.thread.ident is None:
                self.thread = None
            self.cancel()
            self.attempt.cancel(close_control=True)
            raise

    def cancel(self):
        message = self.attempt.cancel()
        was_cancelled = self._cancelled.is_set()
        self._cancelled.set()
        if not was_cancelled and self._on_error is not None:
            self._on_error(message)
        return message

    def wait(self):
        if self.thread is not None:
            self.thread.join(self.attempt.remaining())
            if self.thread.is_alive() and self.error is None:
                raise TimeoutError(
                    "PID attach supervisor did not finish in the original budget"
                )
        if self.error is not None:
            raise self.error

    def close(self):
        self.cancel()
        self.attempt.cancel(close_control=True)
        errors = []
        if self.thread is not None:
            self.thread.join(0.2)
        if self.worker is not None:
            try:
                left = self.attempt.remaining()
                self.worker.close(1 if left is None else min(1, left))
            except Exception as exc:
                errors.append(str(exc))
        if self.thread is not None:
            self.thread.join(1)
            if self.thread.is_alive():
                errors.append("PID attach supervisor did not exit")
        try:
            self.attempt.close()
        except Exception as exc:
            errors.append(str(exc))
        left = self.attempt.remaining()
        cleanup_end = time.monotonic() + (1 if left is None else min(1, left))
        for path in self._paths:
            while True:
                try:
                    os.unlink(path)
                    break
                except FileNotFoundError:
                    break
                except OSError as exc:
                    # Windows can report delete-pending as access denied while
                    # the target's own cleanup is concurrently removing the file.
                    remaining = cleanup_end - time.monotonic()
                    if (
                        sys.platform == "win32"
                        and isinstance(exc, PermissionError)
                        and remaining > 0
                    ):
                        time.sleep(min(0.01, remaining))
                        continue
                    errors.append("Cannot remove owned PID attach script: " + str(exc))
                    break
        if errors:
            original = (
                "\nOriginal PID attach failure:\n" + str(self.error)
                if self.error is not None
                else "\nPID attach history:\n" + "\n".join(self.attempt.history)
            )
            raise RuntimeError(
                "PID attach cleanup failed:\n" + "\n".join(errors) + original
            )


def attach(
    pid,
    mode,
    address,
    wait_for_client=False,
    log_to=None,
    adapter_access_token=None,
    config=None,
    *,
    linux_attach_prefer_lldb=False,
):
    attachment = Attachment(
        pid,
        mode,
        address,
        wait_for_client,
        log_to,
        adapter_access_token,
        config,
        linux_attach_prefer_lldb=linux_attach_prefer_lldb,
    )
    try:
        attachment.run()
    finally:
        attachment.close()
