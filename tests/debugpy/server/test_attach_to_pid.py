# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

import _thread
import os
from pathlib import Path
import platform
import subprocess
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

import debugpy
from debugpy.common import _pid_attach_gate as gate
from debugpy.common import pid_attach
from debugpy.common.pid_attach_session import Attempt
from debugpy.server import api, attach_pid_injected, attach_to_pid
from debugpy.server.injection import inject
from tests.debug.attach_import import validate_shutdown_during_registration


@pytest.fixture
def startup(monkeypatch):
    for key, value in {
        "_startup_owner": None,
        "_startup_starting": False,
        "_startup_adapter": None,
        "_pid_attach_context": None,
        "_pid_attach_receipt": None,
        "_pid_attach_error": None,
        "_pid_attach_reserving": False,
    }.items():
        monkeypatch.setattr(api, key, value)
    monkeypatch.setattr(api, "_config", api._config.copy())
    monkeypatch.setattr(api._settrace, "called", False)
    monkeypatch.setattr(api.Adapter, "instance", None)
    monkeypatch.setattr(api, "ensure_logging", Mock())


def test_process_startup_reservation_precedes_configuration(startup):
    entered, release = threading.Event(), threading.Event()
    starts = []

    @api._starts_debugging
    def start(address, kwargs):
        starts.append(address)
        entered.set()
        assert release.wait(5)

    thread = threading.Thread(target=lambda: start(5678))
    thread.start()
    try:
        assert entered.wait(5)
        original = api._config.copy()
        with pytest.raises(RuntimeError, match="startup"):
            api.configure(qt="auto")
        with pytest.raises(RuntimeError, match="startup"):
            start(5679)
        with pytest.raises(RuntimeError, match="startup"):
            with api._reserve_pid_attach(
                {"candidate": {"version": 1, "pid": os.getpid()}}
            ):
                pytest.fail("another PID attempt entered startup")
        assert api._config == original
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert starts == [("127.0.0.1", 5678)]


def test_ordinary_validation_and_preconnection_failure_remain_retryable(startup):
    attempts = []

    @api._starts_debugging
    def start(address, kwargs):
        attempts.append(address)
        if len(attempts) == 1:
            raise ValueError("ordinary preconnection failure")
        return address

    with pytest.raises(ValueError, match="port"):
        start(-1)
    with pytest.raises(ValueError, match="Unknown"):
        api.configure(unknown=True)
    with pytest.raises(ValueError, match="ordinary"):
        start(5678)
    api.configure(qt="none")
    assert start(5679) == ("127.0.0.1", 5679)
    assert len(attempts) == 2


def test_admitted_startup_failure_is_not_an_ordinary_validation_retry(startup):
    with pytest.raises(ValueError, match="Unknown"):
        with api._reserve_pid_attach({"candidate": {"version": 1, "pid": os.getpid()}}):
            api.configure(unknown=True)
    with pytest.raises(RuntimeError, match="startup"):
        api.configure(qt="auto")
    with pytest.raises(RuntimeError, match="startup"):
        api._starts_debugging(lambda *_: None)(5678)


def test_existing_debugger_is_not_replaced_or_reconfigured(monkeypatch, startup):
    existing = object()
    monkeypatch.setattr(api.Adapter, "instance", existing)
    monkeypatch.setattr(api._settrace, "called", True)
    original = api._config.copy()
    with pytest.raises(RuntimeError, match="already"):
        api.configure(qt="auto")
    with pytest.raises(RuntimeError, match="already"):
        with api._reserve_pid_attach({"candidate": {"version": 1, "pid": os.getpid()}}):
            pytest.fail("replaced existing debugger")
    assert api.Adapter.instance is existing
    assert api._config == original


def test_disconnect_releases_ordinary_but_not_partial_pid_startup(startup):
    api._startup_owner = threading.current_thread()
    api._finish_startup_disconnect()
    api.configure(qt="none")
    with api._reserve_pid_attach({"candidate": {"version": 1, "pid": os.getpid()}}):
        pass  # An admitted bootstrap with no accepted receipt is still uncertain.
    api._finish_startup_disconnect()
    with pytest.raises(RuntimeError, match="startup"):
        api.configure(qt="auto")


def test_surviving_transport_cannot_be_replaced_between_dap_sessions(startup):
    transport = SimpleNamespace(channel=SimpleNamespace(_closed=False))
    api._startup_adapter = transport
    api._finish_startup_disconnect()
    assert api.Adapter.instance is None and not api._settrace.called
    with pytest.raises(RuntimeError, match="already"):
        with api._reserve_pid_attach({"candidate": {"version": 1, "pid": os.getpid()}}):
            pytest.fail("overwrote a surviving DAP connection")
    start = api._starts_debugging(lambda address, kwargs: address)
    with pytest.raises(RuntimeError, match="already"):
        start(5678)
    transport.channel._closed = True
    api._finish_startup_disconnect()
    assert start(5678) == ("127.0.0.1", 5678)


@pytest.mark.parametrize("old_adapter", [False, True])
def test_authenticated_receipt_relay_and_old_component_failure(
    startup, monkeypatch, old_adapter
):
    attempt = Attempt(os.getpid(), pid_attach.resolve_pid_attach_action("", True), 15)
    try:
        descriptor = attempt.descriptor()
        gate.exchange(descriptor, "claim", "claim")
        with api._reserve_pid_attach(descriptor):
            info = api._pid_attach_server_info(None if old_adapter else 1)
            assert info == descriptor["candidate"]
            if old_adapter:
                with pytest.raises(RuntimeError, match="does not support"):
                    api._wait_for_pid_attach()
                assert not attempt.confirmed
            else:
                exchange = gate.exchange

                def relay(*args, **kwargs):
                    assert api._startup_lock.acquire(blocking=False)
                    api._startup_lock.release()
                    return exchange(*args, **kwargs)

                monkeypatch.setattr(gate, "exchange", relay)
                wrong = dict(info, attempt="earlier request")
                with pytest.raises(RuntimeError, match="Stale"):
                    api._pid_attach_accepted(wrong)
                api._pid_attach_accepted(info)
                api._wait_for_pid_attach()
                with pytest.raises(RuntimeError, match="denied"):
                    gate.exchange(descriptor, "claim", "claim")
                assert attempt.confirmed
                assert api._pid_attach_server_info(None) is None
                assert api._pid_attach_error is None
        assert not attempt.select_native(attempt.decision, "receipt uncertainty")
    finally:
        attempt.close()


@pytest.mark.parametrize("mode", ["listen", "connect"])
def test_bootstrap_preserves_configuration_and_preparation_order(
    monkeypatch, startup, mode
):
    calls = Mock()
    monkeypatch.setattr(attach_pid_injected, "_prepare_threading", calls.prepare)
    monkeypatch.setattr(debugpy, "log_to", calls.log_to)
    monkeypatch.setattr(debugpy, "configure", calls.configure)
    monkeypatch.setattr(debugpy, "listen", calls.listen)
    monkeypatch.setattr(debugpy, "connect", calls.connect)
    monkeypatch.setattr(api, "_wait_for_pid_attach", calls.receipt)
    monkeypatch.setattr(sys, "path", sys.path[:])
    config = {
        "qt": "auto",
        "redirectOutput": False,
        "rules": [{"module": "package.'quoted'\u2603", "include": False}],
    }
    descriptor = {
        "candidate": {"version": 1, "pid": os.getpid()},
        "current_thread_is_main": True,
    }
    attach_pid_injected.attach(
        {
            "mode": mode,
            "address": ("127.0.0.1", 5678),
            "adapter_access_token": "private-token",
            "log_to": "logs",
            "config": config,
        },
        descriptor,
    )
    start = (
        call.listen(("127.0.0.1", 5678))
        if mode == "listen"
        else call.connect(("127.0.0.1", 5678), access_token="private-token")
    )
    assert calls.mock_calls == [
        call.prepare(current_thread_is_main=True),
        call.log_to("logs"),
        call.configure(config),
        start,
        call.receipt(),
    ]


@pytest.mark.parametrize(
    "is_linux,is_mac,machine,expected",
    [
        (True, False, "x86_64", "attach_linux_amd64.so"),
        (True, False, "AMD64", "attach_linux_amd64.so"),
        (True, False, "aarch64", "attach_linux_aarch64.so"),
        (True, False, "arm64", "attach_linux_aarch64.so"),
        (True, False, "armv7l", "attach_linux_arm.so"),
        (True, False, "i686", "attach_linux_x86.so"),
        (False, True, "arm64", "attach_arm64.dylib"),
        (False, True, "x86_64", "attach_x86_64.dylib"),
    ],
)
def test_native_library_preserves_architecture_selection(
    monkeypatch, tmp_path, is_linux, is_mac, machine, expected
):
    # Exercise selection independently of the platform archives in the install.
    binaries = tmp_path / "binaries"
    binaries.mkdir()
    (binaries / expected).touch()
    monkeypatch.setattr(inject, "__file__", str(tmp_path / "inject.py"))
    monkeypatch.setattr(inject, "IS_LINUX", is_linux)
    monkeypatch.setattr(inject, "IS_MAC", is_mac)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    assert os.path.basename(inject._get_native_library()) == expected


@pytest.mark.parametrize("matching", [False, True])
def test_gdb_checks_the_attached_inferior_before_inferior_code(monkeypatch, matching):
    identity = gate.process_identity(os.getpid())
    commands = []

    def execute(command):
        commands.append(command)
        if command.startswith("quit"):
            raise SystemExit(1)

    monkeypatch.setitem(
        sys.modules,
        "gdb",
        SimpleNamespace(
            selected_inferior=lambda: SimpleNamespace(
                pid=os.getpid() if matching else -1
            ),
            execute=execute,
        ),
    )
    command = inject._gdb_identity_guard(os.getpid(), identity)
    source = eval(command[len("python exec(") : -1])
    if matching:
        exec(compile(source, "<gdb-identity-guard>", "exec"), {})
        assert commands == []
    else:
        with pytest.raises(SystemExit):
            exec(compile(source, "<gdb-identity-guard>", "exec"), {})
        assert commands == ["detach", "quit 1"]


def test_main_thread_identity_uses_runtime_identity(monkeypatch):
    monkeypatch.setattr(_thread, "_get_main_thread_ident", lambda: 1234, raising=False)
    assert attach_pid_injected._get_main_thread_id() == 1234


def test_main_thread_identity_accepts_current_entry_frame(monkeypatch):
    monkeypatch.delattr(_thread, "_get_main_thread_ident", raising=False)
    monkeypatch.setattr(_thread, "get_native_id", lambda: os.getpid() + 1)
    current = _thread.get_ident()
    frame = SimpleNamespace(
        f_back=None,
        f_code=SimpleNamespace(co_name="<module>", co_filename="target.py"),
        f_globals={"__name__": "__main__"},
    )
    monkeypatch.setattr(sys, "_current_frames", lambda: {current: frame})
    assert attach_pid_injected._get_main_thread_id() == current


def test_main_thread_identity_ignores_injected_current_entry_frame(monkeypatch):
    monkeypatch.delattr(_thread, "_get_main_thread_ident", raising=False)
    monkeypatch.setattr(_thread, "get_native_id", lambda: os.getpid() + 1)
    current = _thread.get_ident()
    main = current + 1
    frame = SimpleNamespace(
        f_back=None,
        f_code=SimpleNamespace(co_name="<module>", co_filename="target.py"),
        f_globals={"__name__": "__main__"},
    )
    monkeypatch.setattr(sys, "_current_frames", lambda: {current: frame, main: frame})
    assert attach_pid_injected._get_main_thread_id() == main


def test_main_thread_identity_prefers_known_synchronous_main_thread(monkeypatch):
    monkeypatch.delattr(_thread, "_get_main_thread_ident", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(_thread, "get_native_id", lambda: os.getpid() + 1)
    current = _thread.get_ident()
    worker = current + 1
    frame = SimpleNamespace(
        f_back=None,
        f_code=SimpleNamespace(co_name="<module>", co_filename="target.py"),
        f_globals={"__name__": "__main__"},
    )
    monkeypatch.setattr(sys, "_current_frames", lambda: {current: frame, worker: frame})
    assert (
        attach_pid_injected._get_main_thread_id(current_thread_is_main=True)
        == current
    )


def test_main_thread_identity_uses_linux_process_leader(monkeypatch):
    monkeypatch.delattr(_thread, "_get_main_thread_ident", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(_thread, "get_native_id", lambda: 1234)
    monkeypatch.setattr(os, "getpid", lambda: 1234)
    current = _thread.get_ident()
    worker = current + 1
    frame = SimpleNamespace(
        f_back=None,
        f_code=SimpleNamespace(co_name="<module>", co_filename="target.py"),
        f_globals={"__name__": "__main__"},
    )
    monkeypatch.setattr(sys, "_current_frames", lambda: {current: frame, worker: frame})
    assert attach_pid_injected._get_main_thread_id() == current


@pytest.mark.parametrize("candidates", [0, 1, 2])
def test_main_thread_identity_requires_one_entry_frame(monkeypatch, candidates):
    monkeypatch.delattr(_thread, "_get_main_thread_ident", raising=False)
    monkeypatch.setattr(_thread, "get_native_id", lambda: os.getpid() + 1)
    frame = SimpleNamespace(
        f_back=None,
        f_code=SimpleNamespace(co_name="<module>", co_filename="target.py"),
        f_globals={"__name__": "__main__"},
    )
    current = _thread.get_ident()
    monkeypatch.setattr(
        sys,
        "_current_frames",
        lambda: {current + number + 1: frame for number in range(candidates)},
    )
    if candidates == 1:
        assert attach_pid_injected._get_main_thread_id() == current + 1
    else:
        with pytest.raises(RuntimeError, match="identify.*main.*thread"):
            attach_pid_injected._get_main_thread_id()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX native thread identity")
def test_loaded_threading_discards_worker_native_id(monkeypatch):
    main = SimpleNamespace(ident=1234, _native_id=5678)
    loaded = SimpleNamespace(
        _active_limbo_lock=threading.Lock(),
        _SHUTTING_DOWN=False,
        main_thread=lambda: main,
    )
    monkeypatch.setitem(sys.modules, "threading", loaded)
    monkeypatch.setattr(_thread, "_get_main_thread_ident", lambda: 1234, raising=False)
    monkeypatch.setattr(_thread, "get_ident", lambda: 4321)
    attach_pid_injected._prepare_threading()
    assert main._native_id is None


@pytest.mark.skipif(
    sys.platform == "win32" or sys.version_info >= (3, 13),
    reason="Legacy POSIX main-thread sentinel shutdown",
)
@pytest.mark.parametrize("after_check", [False, True])
def test_posix_main_thread_registration_during_shutdown(after_check):
    validate_shutdown_during_registration(after_check)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX native attach library")
@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("main", "Synchronous payload preserved the main thread"),
        ("worker", "Worker payload preserved the main thread"),
    ],
)
def test_posix_library_executes_payload(mode, message):
    library = inject._get_native_library()
    script = (
        Path(__file__).resolve().parents[2] / "test_data" / "native_attach_smoke.py"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-u", str(script), library, mode],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DoAttach payload executed" in result.stdout.splitlines()
    assert message in result.stdout.splitlines()


def test_normalized_gui_options_are_shared_across_backends():
    config = {"qt": "auto", "subProcess": False, "rules": []}
    assert attach_to_pid._normalize_config(config) == config
    with pytest.raises(ValueError):
        attach_to_pid._normalize_config({"qt": "unsupported"})
