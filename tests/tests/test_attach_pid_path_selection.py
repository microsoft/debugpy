# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from debugpy.adapter import servers
from debugpy.common import _pid_attach_gate as gate
from debugpy.common import pid_attach
from debugpy.common.pid_attach_session import Attempt
from debugpy.server import attach_to_pid


@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
@pytest.mark.parametrize("selection", ["preferred", "unavailable", "override"])
def test_initial_policy_is_shared(monkeypatch, platform, selection):
    monkeypatch.setattr(servers, "sys", SimpleNamespace(platform=platform))
    if selection != "unavailable":
        monkeypatch.setattr(servers.sys, "remote_exec", Mock(), raising=False)
    if selection == "override":
        monkeypatch.setenv("DEBUGPY_USE_INJECTION", "1")
    else:
        monkeypatch.delenv("DEBUGPY_USE_INJECTION", raising=False)
    assert servers._should_use_remote_exec() is (selection == "preferred")


@pytest.fixture
def orchestration(monkeypatch, tmp_path, request):
    monkeypatch.delenv("DEBUGPY_USE_INJECTION", raising=False)
    monkeypatch.delenv(pid_attach.INHERITED_ACTION_ENV, raising=False)
    monkeypatch.setattr(
        attach_to_pid,
        "has_native_attach_libraries",
        lambda: getattr(request, "param", True),
    )
    monkeypatch.setattr(attach_to_pid, "_resolve_pid", lambda pid: pid)
    monkeypatch.setattr(attach_to_pid.sys, "remote_exec", Mock(), raising=False)
    from functools import partial
    import tempfile

    monkeypatch.setattr(
        attach_to_pid,
        "tempfile",
        SimpleNamespace(mkstemp=partial(tempfile.mkstemp, dir=tmp_path)),
    )
    workers, initialized, descriptors = [], [], []
    # Keep IPC deadlines near the real clock, but make whole-second offsets exact.
    started = round(time.monotonic(), 0)
    clock = SimpleNamespace(now=started)
    state = SimpleNamespace(
        scenario="delayed",
        initialized=initialized,
        descriptors=descriptors,
        workers=workers,
        clock=clock,
        remote_source=None,
        failure=None,
        started=started,
    )

    class Worker:
        output = ""

        def __init__(self, descriptor):
            workers.append(self)
            descriptors.append(descriptor)
            self.closed = False
            attempt = state.attachment.attempt
            control = descriptor["control"]
            backend = descriptor["backend"]
            source = Path(descriptor["script"]).read_text(encoding="utf-8")
            assert gate.exchange(
                control,
                "worker_started",
                "worker",
                worker_pid=os.getpid(),
                worker_identity=gate.process_identity(os.getpid()),
            )["ok"]
            if backend == "remote_exec":
                state.remote_source = source
                if state.scenario in ("admitted", "lost-reply", "partial"):
                    assert attempt.handle(gate.request(control, "claim", "claim"))
                    if state.scenario == "admitted":
                        initialized.append(backend)
                        gate.exchange(control, "accepted", "receipt")
                    elif state.scenario == "partial":
                        initialized.append(backend)
                        gate.exchange(
                            control,
                            "failure",
                            "report",
                            details="partially initialized",
                        )
                elif state.scenario in ("delayed", "blocked"):
                    clock.now = started + 5
                if state.failure is not None:
                    failure = pid_attach.RemoteExecFailure(state.failure)
                    result = dict(
                        ok=False,
                        type=type(state.failure).__name__,
                        message=str(state.failure),
                        from_remote_exec=True,
                        facts=failure.facts._asdict(),
                    )
                else:
                    result = {"ok": True}
            else:
                assert descriptor["inherited_action"] == "native"
                if state.remote_source is not None:
                    with pytest.raises(RuntimeError, match="denied"):
                        exec(compile(state.remote_source, "<late-remote>", "exec"), {})
                gate.exchange(control, "claim", "claim")
                initialized.append(backend)
                if state.scenario == "native-failure":
                    result = {"ok": False, "message": "original native failure"}
                else:
                    gate.exchange(control, "accepted", "receipt")
                    result = {"ok": True}
            if state.scenario not in ("lost-result", "blocked"):
                gate.exchange(control, "worker_result", "worker", result=result)
            if state.scenario == "lost-reply":
                clock.now = started + 15

        def poll(self):
            return state.scenario != "blocked"

        def close(self, timeout):
            if state.attachment._cancelled.is_set():
                assert state.attachment.attempt._listener.fileno() == -1
            self.closed = True

    elevated = []

    def elevate(descriptor, attempt):
        # Controlled stand-in for ElevatedWorker: never launch real sudo.
        assert attempt is state.attachment.attempt
        elevated.append(descriptor["backend"])
        return Worker(descriptor)

    state.elevated = elevated
    output = []
    attachment = attach_to_pid.Attachment(
        os.getpid(),
        "connect",
        ("127.0.0.1", 5678),
        config={"redirectOutput": False, "rules": [], "qt": "none"},
        adapter_access_token="private-token",
        worker_factory=Worker,
        elevate=elevate,
        on_output=lambda category, text: output.append((category, text)),
    )
    state.attachment, state.output = attachment, output
    attachment.attempt.clock = lambda: clock.now
    attachment.attempt.started = started
    attachment.attempt.deadline = started + 15
    attachment.attempt.remote_boundary = started + 5
    yield state
    attachment.close()
    assert all(worker.closed for worker in workers)


def test_delayed_remote_is_fenced_before_one_native_dispatch(orchestration):
    state = orchestration
    result = state.attachment.run()
    assert result["backend"] == "native"
    assert state.initialized == ["native"]
    assert state.attachment.attempt.native_dispatches == 1
    assert [item["backend"] for item in state.descriptors] == ["remote_exec", "native"]
    assert (
        len({item["control"]["candidate"]["attempt"] for item in state.descriptors})
        == 1
    )
    assert [item["deadline"] for item in state.descriptors] == [state.started + 15] * 2
    assert state.descriptors[-1]["post_scheduling_recovery"] is True
    assert state.attachment.setup["config"] == {
        "redirectOutput": False,
        "rules": [],
        "qt": "none",
    }


@pytest.mark.parametrize("scenario", ["admitted", "lost-reply", "partial"])
def test_admission_beats_recovery_and_never_resets(orchestration, scenario):
    state = orchestration
    state.scenario = scenario
    if scenario == "admitted":
        assert state.attachment.run()["backend"] == "remote_exec"
    else:
        with pytest.raises(RuntimeError, match="admitted|admission|partially"):
            state.attachment.run()
    assert len(state.workers) == 1
    assert state.attachment.attempt.native_dispatches == 0
    assert len(state.initialized) == (0 if scenario == "lost-reply" else 1)


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("Remote debugging is not enabled"),
        RuntimeError("Remote debugging is not enabled in the remote process"),
        RuntimeError("Remote debugging support has not been compiled in"),
        RuntimeError(
            "Can't send commands from a Python 3.15 process to a Python 3.14 process"
        ),
        PermissionError("access denied"),
    ],
)
def test_backend_failure_preserves_161_policy_and_native_provenance(
    orchestration, error
):
    state = orchestration
    state.failure = error
    state.scenario = "scheduling-failure"
    assert state.attachment.run()["backend"] == "native"
    assert state.initialized == ["native"]
    decision = pid_attach.resolve_pid_attach_action(
        "", True, pid_attach.RemoteExecFailure(error)
    )
    # macOS retries a permission failure once with elevation before native.
    elevated_retry = attach_to_pid.sys.platform == "darwin" and isinstance(
        error, PermissionError
    )
    expected = ["remote_exec"] * (2 if elevated_retry else 1) + ["native"]
    assert [item["backend"] for item in state.descriptors] == expected
    assert state.elevated == (["remote_exec", "native"] if elevated_retry else [])
    assert state.attachment.attempt.native_dispatches == 1
    assert state.descriptors[-1]["decision"] == decision._asdict()
    assert state.descriptors[-1]["inherited_action"] == "native"
    assert state.descriptors[-1]["post_scheduling_recovery"] is False
    assert str(error) in "\n".join(text for _, text in state.output)


def test_native_failure_keeps_original_remote_context(orchestration):
    state = orchestration
    state.failure = RuntimeError("original remote failure")
    state.scenario = "native-failure"
    with pytest.raises(RuntimeError) as raised:
        state.attachment.run()
    assert "original remote failure" in str(raised.value)
    assert "original native failure" in str(raised.value)
    assert state.attachment.attempt.native_dispatches == 1


@pytest.mark.parametrize("force_native", [False, True])
def test_native_only_attach_requires_packaged_helpers(monkeypatch, force_native):
    monkeypatch.delenv(pid_attach.INHERITED_ACTION_ENV, raising=False)
    monkeypatch.setenv("DEBUGPY_USE_INJECTION", "1" if force_native else "0")
    if force_native:
        monkeypatch.setattr(attach_to_pid.sys, "remote_exec", Mock(), raising=False)
    else:
        monkeypatch.delattr(attach_to_pid.sys, "remote_exec", raising=False)
    monkeypatch.setattr(attach_to_pid, "has_native_attach_libraries", lambda: False)
    resolve_pid = Mock()
    monkeypatch.setattr(attach_to_pid, "_resolve_pid", resolve_pid)

    with pytest.raises(RuntimeError, match="does not include native attach libraries"):
        attach_to_pid.Attachment(os.getpid(), "connect", ("127.0.0.1", 5678))

    resolve_pid.assert_not_called()


@pytest.mark.parametrize("orchestration", [False], indirect=True)
def test_remote_failure_reports_unavailable_native_fallback(orchestration):
    state = orchestration
    state.failure = RuntimeError("original remote failure")
    state.scenario = "scheduling-failure"
    with pytest.raises(
        RuntimeError, match="does not include native attach libraries"
    ) as raised:
        state.attachment.run()
    assert "original remote failure" in str(raised.value)
    assert [item["backend"] for item in state.descriptors] == ["remote_exec"]
    assert state.attachment.attempt.native_dispatches == 0


@pytest.mark.parametrize("orchestration", [False], indirect=True)
def test_remote_attach_keeps_waiting_without_native_fallback(
    orchestration, monkeypatch
):
    state = orchestration
    attempt = state.attachment.attempt
    wait = attempt.changed.wait
    deadline = time.monotonic() + 5

    def admit_and_wait(timeout):
        assert attempt.clock() == attempt.remote_boundary < attempt.deadline
        assert time.monotonic() < deadline, "Owner did not confirm remote attach"
        if attempt.snapshot()["admitted"] is None:
            control = state.descriptors[0]["control"]
            gate.exchange(control, "claim", "claim")
            gate.exchange(control, "accepted", "receipt")
        return wait(timeout)

    monkeypatch.setattr(attempt.changed, "wait", admit_and_wait)
    assert state.attachment.run()["backend"] == "remote_exec"
    assert [item["backend"] for item in state.descriptors] == ["remote_exec"]
    assert attempt.native_dispatches == 0


@pytest.mark.parametrize("scenario", ["lost-result", "blocked"])
def test_unknown_helper_outcome_closes_admission_without_recovery(
    orchestration, scenario
):
    state = orchestration
    state.scenario = scenario
    with pytest.raises(
        RuntimeError, match="structured result|outcome/helper exit is unknown"
    ):
        state.attachment.run()
    assert state.attachment.attempt.native_dispatches == 0
    assert state.initialized == []
    with pytest.raises((OSError, ValueError, RuntimeError)):
        exec(compile(state.remote_source, "<late-terminal-remote>", "exec"), {})


@pytest.mark.skipif(sys.platform != "win32", reason="Windows delete-pending semantics")
def test_owned_cleanup_retries_delete_pending_within_remaining_budget(
    orchestration, monkeypatch, tmp_path
):
    attachment = orchestration.attachment
    script = tmp_path / "owned-script.py"
    script.write_text("owned", encoding="utf-8")
    attachment._paths.append(str(script))
    unlink = os.unlink
    calls = []

    def remove(path):
        calls.append(path)
        if len(calls) == 1:
            raise PermissionError("controlled Windows delete pending")
        unlink(path)

    monkeypatch.setattr(attach_to_pid.os, "unlink", remove)
    attachment.close()
    assert calls == [str(script), str(script)]
    assert not script.exists()


@pytest.mark.parametrize(
    "observed, error, expected",
    [
        (["linux", "123:456"], None, None),
        (["linux", "321:456"], None, "process identity changed"),
        (None, ProcessLookupError("PID attach target has exited"), "has exited"),
        (None, FileNotFoundError("stat unavailable"), "stat unavailable"),
    ],
)
def test_linux_target_liveness_diagnostic(monkeypatch, observed, error, expected):
    target = object.__new__(gate.Target)
    target.handle = None
    target.directory = 1
    target.identity = ["linux", "123:456"]
    monkeypatch.setattr(
        gate, "_linux_identity", Mock(return_value=observed, side_effect=error)
    )

    reason = target.liveness_failure()

    assert target.alive() == (expected is None)
    if expected is None:
        assert reason is None
    else:
        assert expected in reason


@pytest.mark.parametrize("linux_lldb", [False, True])
def test_target_death_drains_and_redacts_worker_output(
    orchestration, monkeypatch, linux_lldb
):
    attachment = orchestration.attachment
    secret = "adapter-secret-token-for-redaction"
    attachment.setup["adapter_access_token"] = secret
    control_secret = next(iter(attachment.attempt._redactions))
    polls = []

    class LateOutputWorker:
        def __init__(self):
            self.output = ""
            self.closed = False

        def poll(self):
            polls.append(len(polls))
            if len(polls) < 2:
                return False
            self.output = (
                f"lldb_prepare: phase=post-expr token={secret} ctrl={control_secret}"
            )
            return True

        def close(self, timeout=0):
            self.closed = True

    worker = LateOutputWorker()
    monkeypatch.setattr(
        attachment, "_dispatch", lambda: setattr(attachment, "worker", worker)
    )
    if linux_lldb:
        attachment.attempt.owner = "adapter"
        attachment.attempt.backend = "native"
        attachment.linux_attach_prefer_lldb = True
        monkeypatch.setattr(attach_to_pid, "sys", SimpleNamespace(platform="linux"))
        monkeypatch.setattr(
            attachment.attempt.target,
            "liveness_failure",
            lambda: "identity read failed",
        )
        info = Mock(wraps=attach_to_pid.log.info)
        monkeypatch.setattr(attach_to_pid.log, "info", info)
    else:
        monkeypatch.setattr(attachment.attempt.target, "alive", lambda: False)

    with pytest.raises(RuntimeError) as raised:
        attachment.run()

    message = str(raised.value)
    assert "PID attach target exited or changed identity" in message
    assert "lldb_prepare: phase=post-expr" in message
    assert secret not in message
    assert control_secret not in message
    assert message.count("PID attach helper output:") == 1
    assert len(polls) == 2
    if linux_lldb:
        diagnostic = next(
            template.format(*args)
            for (template, *args), _ in info.call_args_list
            if template.startswith("Native LLDB attach PID")
        )
        assert "admitted=False, receipt confirmed=False" in diagnostic
        assert "remaining budget (s)=15.0, liveness failure=identity read failed" in (
            diagnostic
        )


def test_fixed_worker_preserves_explicit_caller_xoptions(monkeypatch):
    monkeypatch.setitem(sys._xoptions, "disable-remote-debug", True)
    monkeypatch.setitem(sys._xoptions, "gil", "0")
    command = attach_to_pid._worker_command()
    assert command[1:5] == ["-X", "gil=0", "-X", "disable-remote-debug"]
    assert "--pid" not in command and "--connect" not in command


def test_wait_preserves_terminal_error_after_budget_expires():
    attachment = object.__new__(attach_to_pid.Attachment)
    attachment.attempt = SimpleNamespace(remaining=lambda: 0)
    attachment.error = RuntimeError("original terminal failure")
    attachment.thread = SimpleNamespace(
        join=lambda timeout: None, is_alive=lambda: True
    )

    with pytest.raises(RuntimeError, match="original terminal failure"):
        attachment.wait()


# CPython 3.10 on Windows can intermittently fault during late process teardown
# (python/cpython#105400). Remove after Python 3.10 support ends in debugpy 2.
_WIN_PY310_TEARDOWN_ACCESS_VIOLATION = (3221225477, -1073741819)


def _assert_rejected_worker_completed(
    worker, attempt, *, platform=None, version_info=None
):
    output = attempt.redact(worker.output)
    state = attempt.snapshot()
    report = state["workers"].get("native")
    assert report is not None, output
    assert report.get("worker_started", 0) > 0, output
    result = report.get("worker_result")
    assert isinstance(result, dict), output
    assert result.get("ok") is False, output
    assert result.get("type") == "ValueError", output
    assert (
        result.get("message") == "Native worker requires inherited native permission"
    ), output
    assert state["admitted"] is None, output

    platform = sys.platform if platform is None else platform
    version_info = sys.version_info if version_info is None else version_info
    allowed_returncodes = (0,)
    if platform == "win32" and version_info[:2] == (3, 10):
        allowed_returncodes = (0, *_WIN_PY310_TEARDOWN_ACCESS_VIOLATION)
    assert worker.process.returncode in allowed_returncodes, output


@pytest.mark.parametrize("transport", ["stdin", "file"])
def test_fixed_worker_bootstrap_reports_a_rejected_descriptor(tmp_path, transport):
    """A fresh filename-launched worker must reach the real control protocol."""
    from debugpy.common import json

    decision = pid_attach.resolve_pid_attach_action("1", hasattr(sys, "remote_exec"))
    attempt = Attempt(os.getpid(), decision, 15)
    worker = None
    descriptor_path = tmp_path / "worker-descriptor.json"
    try:
        descriptor = {
            "control": attempt.descriptor(worker=True),
            "backend": "native",
            "pid": attempt.pid,
            "identity": attempt.target.identity,
            "deadline": attempt.deadline,
            "decision": decision._asdict(),
            "inherited_action": None,
            "script": str(tmp_path / "unused-bootstrap.py"),
        }
        if transport == "stdin":
            worker = attach_to_pid._Worker(descriptor)
        else:
            descriptor_path.write_text(json.dumps(descriptor), encoding="utf-8")
            worker = attach_to_pid._Worker(
                descriptor,
                command=attach_to_pid._worker_command()
                + ["--descriptor", str(descriptor_path)],
                send_descriptor=False,
            )
        assert worker.done.wait(10), "fixed worker did not finish"
        _assert_rejected_worker_completed(worker, attempt)
    finally:
        attempt.cancel(close_control=True)
        if worker is not None:
            worker.close(1)
        attempt.close()
        descriptor_path.unlink(missing_ok=True)


# Remove after Python 3.10 support ends in debugpy 2 (python/cpython#105400).
@pytest.mark.parametrize(
    ("platform", "version_info", "returncode", "worker_result", "admitted", "passes"),
    [
        (
            "win32",
            (3, 10, 11),
            0,
            {
                "ok": False,
                "type": "ValueError",
                "message": "Native worker requires inherited native permission",
            },
            None,
            True,
        ),
        (
            "win32",
            (3, 10, 11),
            3221225477,
            {
                "ok": False,
                "type": "ValueError",
                "message": "Native worker requires inherited native permission",
            },
            None,
            True,
        ),
        (
            "win32",
            (3, 10, 11),
            -1073741819,
            {
                "ok": False,
                "type": "ValueError",
                "message": "Native worker requires inherited native permission",
            },
            None,
            True,
        ),
        (
            "win32",
            (3, 10, 11),
            1,
            {
                "ok": False,
                "type": "ValueError",
                "message": "Native worker requires inherited native permission",
            },
            None,
            False,
        ),
        (
            "win32",
            (3, 10, 11),
            3221225477,
            None,
            None,
            False,
        ),
        (
            "win32",
            (3, 10, 11),
            3221225477,
            {
                "ok": False,
                "type": "ValueError",
                "message": "Native worker requires inherited native permission",
            },
            {"backend": "native"},
            False,
        ),
        (
            "win32",
            (3, 11, 0),
            3221225477,
            {
                "ok": False,
                "type": "ValueError",
                "message": "Native worker requires inherited native permission",
            },
            None,
            False,
        ),
        (
            "linux",
            (3, 10, 20),
            3221225477,
            {
                "ok": False,
                "type": "ValueError",
                "message": "Native worker requires inherited native permission",
            },
            None,
            False,
        ),
    ],
)
def test_rejected_worker_teardown_access_violation_is_scoped_to_win32_py310(
    platform, version_info, returncode, worker_result, admitted, passes
):
    worker = SimpleNamespace(
        output="ValueError: Native worker requires inherited native permission",
        process=SimpleNamespace(returncode=returncode),
    )
    attempt = SimpleNamespace(
        redact=lambda text: text,
        snapshot=lambda: {
            "admitted": admitted,
            "workers": {
                "native": {
                    "worker_started": 1234,
                    "worker_result": worker_result,
                }
            },
        },
    )
    if passes:
        _assert_rejected_worker_completed(
            worker, attempt, platform=platform, version_info=version_info
        )
    else:
        with pytest.raises(AssertionError):
            _assert_rejected_worker_completed(
                worker, attempt, platform=platform, version_info=version_info
            )


def test_elevated_helper_metadata_denial_is_not_proof_of_exit(monkeypatch):
    worker = object.__new__(attach_to_pid.ElevatedWorker)
    worker.backend = "native"
    worker.launcher = None
    worker.attempt = SimpleNamespace(
        snapshot=lambda: {
            "workers": {
                "native": {
                    "worker_started": os.getpid(),
                    "identity": ["original", "helper"],
                    "worker_result": {"ok": True},
                }
            }
        }
    )

    def denied(pid):
        raise PermissionError("privileged process metadata is unavailable")

    monkeypatch.setattr(attach_to_pid.gate, "process_identity", denied)
    assert not worker.poll()


def test_pid_startup_arguments_are_validated_without_reentering_cli():
    config, log_to, prefer_lldb = attach_to_pid.parse_debugpy_args(
        [
            "--configure-subProcess",
            "false",
            "--configure-qt",
            "none",
            "--configure-rules",
            '[{"path":"library/**","include":false}]',
            "--log-to",
            "logs",
        ]
    )
    assert config == {
        "subProcess": False,
        "qt": "none",
        "rules": [{"path": "library/**", "include": False}],
    }
    assert log_to == "logs"
    assert prefer_lldb is False

    _, _, prefer_lldb_enabled = attach_to_pid.parse_debugpy_args(
        ["--linux-attach-prefer-lldb"]
    )
    assert prefer_lldb_enabled is True

    with pytest.raises(ValueError, match="Unsupported"):
        attach_to_pid.parse_debugpy_args(["--pid", "1234"])
    with pytest.raises(ValueError, match="Missing value"):
        attach_to_pid.parse_debugpy_args(["--configure-qt"])


@pytest.mark.parametrize("prefer_lldb", [False, True])
def test_attachment_propagates_lldb_preference_and_reports_fallback(
    monkeypatch, prefer_lldb
):
    monkeypatch.setenv("DEBUGPY_USE_INJECTION", "1")
    monkeypatch.setattr(attach_to_pid, "has_native_attach_libraries", lambda: True)
    seen_descriptors = []
    console_messages = []

    class FakeWorker:
        def __init__(self, descriptor):
            seen_descriptors.append(dict(descriptor))
            self.output = (
                "--linux-attach-prefer-lldb was requested, but 'lldb' was not "
                "found on PATH; falling back to gdb.\n"
                if prefer_lldb
                else ""
            )

        def poll(self):
            return True

        def close(self, timeout=1.0):
            pass

    attachment = attach_to_pid.Attachment(
        os.getpid(),
        "listen",
        ("127.0.0.1", 5678),
        linux_attach_prefer_lldb=prefer_lldb,
        on_output=lambda category, text: console_messages.append((category, text)),
        worker_factory=FakeWorker,
    )
    try:
        attachment._dispatch()
        attachment._record_worker_output()
    finally:
        attachment.close()

    assert len(seen_descriptors) == 1
    assert seen_descriptors[0]["linux_attach_prefer_lldb"] is prefer_lldb
    fallback_events = [
        text
        for category, text in console_messages
        if category == "console" and "--linux-attach-prefer-lldb" in text
    ]
    assert bool(fallback_events) is prefer_lldb


def test_native_dlopen_failure_output_preserved_on_admission_timeout(
    monkeypatch, tmp_path
):
    from functools import partial
    import tempfile

    secret = "adapter-secret-for-dlerror-test"
    dlerror_text = (
        "/tmp/attach_linux_amd64.so: failed to map segment from shared object"
    )
    gdb_output = (
        "$1 = (void *) 0x0\n"
        f'$2 = 0x7f123400 "{dlerror_text}"\n'
        'No symbol "DoAttach" in current context.\n'
        f"token={secret}\n"
    )
    monkeypatch.setenv("DEBUGPY_USE_INJECTION", "1")
    monkeypatch.delenv(pid_attach.INHERITED_ACTION_ENV, raising=False)
    monkeypatch.setattr(attach_to_pid, "has_native_attach_libraries", lambda: True)
    monkeypatch.setattr(attach_to_pid, "_resolve_pid", lambda pid: pid)
    monkeypatch.setattr(
        attach_to_pid,
        "tempfile",
        SimpleNamespace(mkstemp=partial(tempfile.mkstemp, dir=tmp_path)),
    )

    logged = []
    original_log_info = attach_to_pid.log.info

    def capture_log_info(fmt, *args, **kwargs):
        logged.append(fmt.format(*args))
        return original_log_info(fmt, *args, **kwargs)

    monkeypatch.setattr(attach_to_pid.log, "info", capture_log_info)

    started = time.monotonic()
    clock = SimpleNamespace(now=started)
    workers = []

    class DlopenFailureWorker:
        def __init__(self, descriptor):
            workers.append(self)
            self.closed = False
            self.output = gdb_output
            control = descriptor["control"]
            assert gate.exchange(
                control,
                "worker_started",
                "worker",
                worker_pid=os.getpid(),
                worker_identity=gate.process_identity(os.getpid()),
            )["ok"]
            assert gate.exchange(
                control,
                "worker_result",
                "worker",
                result={"ok": True},
            )["ok"]

        def poll(self):
            return True

        def close(self, timeout):
            self.closed = True

    attachment = attach_to_pid.Attachment(
        os.getpid(),
        "connect",
        ("127.0.0.1", 5678),
        adapter_access_token=secret,
        worker_factory=DlopenFailureWorker,
    )
    attachment.attempt.clock = lambda: clock.now
    attachment.attempt.started = started
    attachment.attempt.deadline = started + 15
    attachment.attempt.remote_boundary = started + 5

    # Advance the clock past the deadline only after the worker's output has been
    # observed in Attachment.run(), matching real gdb --batch exit-0 behavior.
    original_wait = attachment.attempt.changed.wait

    def advance_on_wait(timeout):
        if attachment._observed is not None:
            clock.now = started + 15
        return original_wait(0)

    monkeypatch.setattr(attachment.attempt.changed, "wait", advance_on_wait)

    try:
        with pytest.raises(RuntimeError) as raised:
            attachment.run()

        message = str(raised.value)
        assert "Timed out waiting for the accepted authenticated PID attach" in message
        assert "PID attach helper output:" in message
        assert "$1 = (void *) 0x0" in message
        assert dlerror_text in message
        assert 'No symbol "DoAttach" in current context.' in message
        assert secret not in message

        assert any(
            entry.startswith("PID attach helper output:\n") and dlerror_text in entry
            for entry in attachment.attempt.history
        )
        assert any(
            "PID attach helper output:" in entry and dlerror_text in entry
            for entry in logged
        )

        diagnostics = servers.InjectionDiagnostics()
        diagnostics.attachment = attachment
        formatted = diagnostics.format()
        assert dlerror_text in formatted
        assert secret not in formatted
    finally:
        attachment.close()
        assert all(worker.closed for worker in workers)
