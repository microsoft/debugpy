# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

import builtins
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from debugpy.common import _pid_attach_gate as gate
from debugpy.common import pid_attach
from debugpy.common.pid_attach_session import Attempt
from debugpy.server import attach_to_pid


@pytest.fixture
def bootstrap(monkeypatch, tmp_path):
    attempt = Attempt(os.getpid(), pid_attach.resolve_pid_attach_action("", True), 15)
    calls = []
    module = SimpleNamespace(
        __file__=str(Path(attach_to_pid.__file__).parent / "attach_pid_injected.py"),
        attach=lambda setup, descriptor: calls.append((setup, descriptor)),
    )
    monkeypatch.setitem(sys.modules, "attach_pid_injected", module)
    monkeypatch.setattr(sys, "path", sys.path[:])
    setup = {
        "server_dir": str(Path(attach_to_pid.__file__).parent),
        "adapter_access_token": "private-adapter-token",
    }
    state = SimpleNamespace(
        attempt=attempt,
        descriptor=attempt.descriptor(),
        setup=setup,
        calls=calls,
        module=module,
        directory=tmp_path,
    )
    yield state
    attempt.close()
    assert not attempt.thread.is_alive()


@pytest.mark.parametrize("backend", ["remote_exec", "native"])
@pytest.mark.parametrize(
    "invalid", ["withdrawn", "cancelled", "expired", "closed", "token"]
)
def test_denied_preamble_imports_no_debugger(monkeypatch, bootstrap, backend, invalid):
    state = bootstrap
    if backend == "native":
        assert state.attempt.select_native(state.attempt.decision, "native test")
        state.descriptor = state.attempt.descriptor()
    if invalid == "withdrawn" and backend == "remote_exec":
        assert state.attempt.select_native(state.attempt.decision, "remote withdrawn")
    elif invalid in ("withdrawn", "cancelled"):
        state.attempt.cancel()
    elif invalid == "expired":
        state.descriptor["deadline"] = 0
    elif invalid == "closed":
        state.attempt.close()
    else:
        state.descriptor["claim_token"] = "wrong-token"
    imports = []
    original_import = builtins.__import__

    def import_module(name, *args, **kwargs):
        if name.startswith("debugpy") or name == "attach_pid_injected":
            imports.append(name)
            raise AssertionError("Denied bootstrap reached a debugger import")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_module)
    with pytest.raises((OSError, ValueError, RuntimeError)):
        gate.bootstrap(state.descriptor, state.setup)
    assert imports == []
    assert state.calls == []


@pytest.mark.parametrize("failure_delivery", [True, False])
def test_failure_after_grant_does_not_authorize_native(
    monkeypatch, bootstrap, failure_delivery
):
    state = bootstrap
    original = RuntimeError("configuration failed " + state.descriptor["claim_token"])
    calls = []

    def initialize(setup, descriptor):
        calls.append("initialization started")
        raise original

    state.module.attach = initialize
    if not failure_delivery:
        exchange = gate.exchange

        def drop_failure(descriptor, op, role, **kwargs):
            if op == "failure":
                raise OSError("controlled feedback loss")
            return exchange(descriptor, op, role, **kwargs)

        monkeypatch.setattr(gate, "exchange", drop_failure)
    with pytest.raises(RuntimeError) as raised:
        gate.bootstrap(state.descriptor, state.setup)
    assert raised.value is original
    assert calls == ["initialization started"]
    assert state.attempt.admitted == state.descriptor["candidate"]
    assert not state.attempt.select_native(state.attempt.decision, "failure")
    if failure_delivery:
        assert "configuration failed" in state.attempt.failure
        assert state.descriptor["claim_token"] not in state.attempt.failure
    else:
        assert state.attempt.failure is None


def test_completed_startup_is_not_a_completion_receipt(bootstrap):
    state = bootstrap
    gate.bootstrap(state.descriptor, state.setup)
    assert len(state.calls) == 1
    assert not state.attempt.confirmed
    assert not state.attempt.select_native(state.attempt.decision, "lost completion")
    with pytest.raises(RuntimeError, match="denied"):
        gate.bootstrap(state.descriptor, state.setup)
    assert len(state.calls) == 1


@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("has_file_global", [False, True])
def test_generated_scripts_preserve_paths_cleanup_and_missing_owner(
    bootstrap, late, has_file_global
):
    state = bootstrap
    directory = state.directory / "bootstrap's directory \N{SNOWMAN}"
    directory.mkdir()
    script = directory / "bootstrap.py"
    unrelated = directory / "unrelated.py"
    unrelated.write_text("unrelated", encoding="utf-8")
    setup = dict(
        state.setup,
        config={"rules": [{"module": "package.'quoted'\u2603", "include": False}]},
    )
    source = attach_to_pid._generate_attach_script(setup, state.descriptor, str(script))
    script.write_text(source, encoding="utf-8")
    namespace = {"__file__": str(unrelated)} if has_file_global else {}
    if late:
        state.attempt.close()
        script.unlink()
        with pytest.raises((RuntimeError, OSError, ValueError)):
            exec(compile(source, str(script), "exec"), namespace)
        assert state.calls == []
    else:
        exec(compile(source, str(script), "exec"), namespace)
        assert len(state.calls) == 1
        assert state.calls[0][0] == setup
    assert not script.exists()
    assert unrelated.read_text(encoding="utf-8") == "unrelated"


@pytest.mark.parametrize("start_new_thread", [False, True])
def test_encoded_payload_runs_the_same_gate_without_clobbering_globals(
    bootstrap, start_new_thread
):
    state = bootstrap
    assert state.attempt.select_native(state.attempt.decision, "native bootstrap")
    descriptor = state.attempt.descriptor()
    path = state.directory / "native's \N{SNOWMAN}.py"
    setup = dict(state.setup, config={"large": "value" * 10000})
    path.write_text(
        attach_to_pid._generate_attach_script(setup, descriptor, str(path)),
        encoding="utf-8",
    )
    payload = attach_to_pid._native_payload(
        str(path), start_new_thread=start_new_thread
    )
    assert len(payload.encode("utf-8")) < 4096
    assert not set("'\"\r\n") & set(payload)
    namespace = {"p": "application value", "os": "application module alias"}
    exec(compile(payload, "<native-payload>", "exec"), namespace)
    if start_new_thread:
        deadline = time.monotonic() + 5
        while (not state.calls or path.exists()) and time.monotonic() < deadline:
            time.sleep(0.01)
    assert namespace["p"] == "application value"
    assert namespace["os"] == "application module alias"
    assert len(state.calls) == 1
    assert state.calls[0][0] == setup
    assert not path.exists()


@pytest.mark.parametrize("post_scheduling_recovery", [False, True])
def test_native_worker_only_threads_post_scheduling_recovery(
    monkeypatch, post_scheduling_recovery
):
    from debugpy.server import _attach_pid_worker, injection

    threaded = []
    monkeypatch.setattr(attach_to_pid, "_check_injection_target", lambda pid: None)
    monkeypatch.setattr(
        attach_to_pid,
        "_native_payload",
        lambda path, *, start_new_thread, **_kwargs: (
            threaded.append(start_new_thread) or "encoded payload"
        ),
    )
    monkeypatch.setattr(injection, "inject_code", lambda *args, **kwargs: None)
    descriptor = {
        "backend": "native",
        "pid": os.getpid(),
        "identity": ["test", "identity"],
        "deadline": None,
        "decision": {"native_permitted": True},
        "inherited_action": "native",
        "script": "bootstrap.py",
        "post_scheduling_recovery": post_scheduling_recovery,
    }
    gate = SimpleNamespace(
        process_identity=lambda pid: descriptor["identity"],
        remaining=lambda deadline: None,
    )

    assert _attach_pid_worker._execute(
        descriptor, gate, SimpleNamespace(), threading.Event()
    ) == {"ok": True}
    assert threaded == [post_scheduling_recovery and sys.platform != "win32"]


@pytest.mark.parametrize("post_scheduling_recovery", [False, True])
@pytest.mark.parametrize("prefer_lldb", [False, True])
def test_native_worker_forwards_linux_lldb_preference_and_detach_marker(
    monkeypatch, tmp_path, post_scheduling_recovery, prefer_lldb
):
    from debugpy.server import _attach_pid_worker, injection

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(attach_to_pid, "_check_injection_target", lambda pid: None)
    seen_payload = []
    seen_inject = []

    def fake_payload(path, **kwargs):
        seen_payload.append(dict(kwargs))
        return "encoded payload"

    def fake_inject(pid, code, **kwargs):
        marker = kwargs.get("detach_marker")
        seen_inject.append(
            (dict(kwargs), os.path.exists(marker) if marker is not None else None)
        )

    monkeypatch.setattr(attach_to_pid, "_native_payload", fake_payload)
    monkeypatch.setattr(injection, "inject_code", fake_inject)
    script = tmp_path / "bootstrap.py"
    script.write_text("pass\n", encoding="utf-8")
    descriptor = {
        "backend": "native",
        "pid": os.getpid(),
        "identity": ["linux", "100:200"],
        "deadline": None,
        "decision": {"native_permitted": True},
        "inherited_action": "native",
        "script": str(script),
        "post_scheduling_recovery": post_scheduling_recovery,
        "linux_attach_prefer_lldb": prefer_lldb,
    }
    gate_stub = SimpleNamespace(
        process_identity=lambda pid: descriptor["identity"],
        remaining=lambda deadline: None,
    )

    assert _attach_pid_worker._execute(
        descriptor, gate_stub, SimpleNamespace(), threading.Event()
    ) == {"ok": True}

    inject_kwargs, marker_existed_during_call = seen_inject[0]
    assert inject_kwargs.get("prefer_lldb", False) is prefer_lldb
    if prefer_lldb:
        marker = inject_kwargs["detach_marker"]
        assert seen_payload[0]["start_new_thread"] is True
        assert seen_payload[0]["wait_for_unlink"] == marker
        assert marker_existed_during_call is True
        assert not os.path.exists(marker)
    else:
        assert seen_payload[0]["start_new_thread"] is post_scheduling_recovery
        assert "detach_marker" not in inject_kwargs
        assert "wait_for_unlink" not in seen_payload[0]


@pytest.mark.parametrize("mode", ["unlinked", "timeout"])
def test_encoded_payload_wait_for_unlink_defers_execution(monkeypatch, bootstrap, mode):
    state = bootstrap
    assert state.attempt.select_native(state.attempt.decision, "native bootstrap")
    descriptor = state.attempt.descriptor()
    path = state.directory / "deferred's \N{SNOWMAN}.py"
    marker = state.directory / "lldb detach.lock"
    marker.write_bytes(b"")
    path.write_text(
        attach_to_pid._generate_attach_script(state.setup, descriptor, str(path)),
        encoding="utf-8",
    )
    wait_timeout = 30.0 if mode == "unlinked" else 0.12
    payload = attach_to_pid._native_payload(
        str(path),
        start_new_thread=True,
        wait_for_unlink=str(marker),
        wait_timeout=wait_timeout,
    )
    assert len(payload.encode("utf-8")) < 4096
    assert not set("'\"\r\n") & set(payload)

    called_at = []
    original_attach = state.module.attach

    def record_attach(setup, call_descriptor):
        called_at.append(time.monotonic())
        return original_attach(setup, call_descriptor)

    state.module.attach = record_attach

    real_exists = os.path.exists
    marker_str = str(marker)
    marker_polls = 0
    polled_while_present = threading.Event()
    poll_lock = threading.Lock()

    def observe_exists(target):
        nonlocal marker_polls
        exists = real_exists(target)
        if target == marker_str and exists:
            with poll_lock:
                marker_polls += 1
                if marker_polls >= 2:
                    polled_while_present.set()
        return exists

    monkeypatch.setattr(os.path, "exists", observe_exists)

    namespace = {"o": "app-o", "t": "app-t", "m": "app-m", "p": "app-p"}
    started = time.monotonic()
    unlinked_at = None
    try:
        exec(compile(payload, "<native-payload>", "exec"), namespace)
        if mode == "unlinked":
            # Wait until the spawned thread has observed the marker across at least
            # one sleep cycle instead of racing a fixed main-thread sleep.
            assert polled_while_present.wait(timeout=5)
            assert state.calls == []
            unlinked_at = time.monotonic()
            marker.unlink()
        deadline = time.monotonic() + 5
        while (not state.calls or path.exists()) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(state.calls) == 1
        assert state.calls[0][0] == state.setup
        assert len(called_at) == 1
        if mode == "unlinked":
            assert unlinked_at is not None
            assert called_at[0] >= unlinked_at
        else:
            assert marker_polls >= 1
            assert marker.exists()
            assert called_at[0] >= started + wait_timeout
        assert not path.exists()
        assert {k: v for k, v in namespace.items() if k != "__builtins__"} == {
            "o": "app-o",
            "t": "app-t",
            "m": "app-m",
            "p": "app-p",
        }
    finally:
        marker.unlink(missing_ok=True)


@pytest.mark.parametrize("post_scheduling_recovery", [False, True])
@pytest.mark.parametrize("inject_fails", [False, True])
def test_native_worker_macos_detach_marker_lifecycle(
    monkeypatch, tmp_path, post_scheduling_recovery, inject_fails
):
    from debugpy.server import _attach_pid_worker, injection

    monkeypatch.setattr(_attach_pid_worker.sys, "platform", "darwin")
    monkeypatch.setattr(attach_to_pid, "_check_injection_target", lambda pid: None)
    payload_calls = []
    inject_calls = []

    def fake_payload(path, *, start_new_thread=False, **kwargs):
        payload_calls.append((start_new_thread, kwargs))
        return "encoded payload"

    def fake_inject(*args, **kwargs):
        marker = kwargs.get("detach_marker")
        inject_calls.append(
            (marker, os.path.exists(marker) if marker is not None else None)
        )
        if inject_fails:
            raise RuntimeError("injected failure")

    monkeypatch.setattr(attach_to_pid, "_native_payload", fake_payload)
    monkeypatch.setattr(injection, "inject_code", fake_inject)
    script = tmp_path / "bootstrap.py"
    script.write_text("", encoding="utf-8")
    descriptor = {
        "backend": "native",
        "pid": os.getpid(),
        "identity": ["test", "identity"],
        "deadline": None,
        "decision": {"native_permitted": True},
        "inherited_action": "native",
        "script": str(script),
        "post_scheduling_recovery": post_scheduling_recovery,
    }
    gate = SimpleNamespace(
        process_identity=lambda pid: descriptor["identity"],
        remaining=lambda deadline: 1.5,
    )

    result = _attach_pid_worker._execute(
        descriptor, gate, SimpleNamespace(), threading.Event()
    )
    if inject_fails:
        assert result["ok"] is False
        assert "injected failure" in result["message"]
    else:
        assert result == {"ok": True}

    assert len(payload_calls) == 1
    assert len(inject_calls) == 1
    if post_scheduling_recovery:
        start_new_thread, payload_kwargs = payload_calls[0]
        marker, existed_during_inject = inject_calls[0]
        assert start_new_thread is True
        assert marker is not None
        assert payload_kwargs["wait_for_unlink"] == marker
        assert payload_kwargs["wait_timeout"] == 1.5
        assert existed_during_inject is True
        assert not os.path.exists(marker)
    else:
        assert payload_calls[0] == (False, {})
        assert inject_calls[0] == (None, None)


@pytest.mark.parametrize(
    ("platform", "backend", "post_scheduling_recovery", "expected"),
    [
        ("linux", "native", False, False),
        ("darwin", "native", False, True),
        ("linux", "native", True, False),
        ("win32", "native", False, False),
        ("linux", "remote_exec", False, False),
    ],
)
def test_injected_current_thread_context(
    monkeypatch, platform, backend, post_scheduling_recovery, expected
):
    monkeypatch.setattr(attach_to_pid.sys, "platform", platform)
    assert (
        attach_to_pid._injected_current_thread_is_main(
            backend, post_scheduling_recovery
        )
        is expected
    )
