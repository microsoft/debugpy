# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

from io import BytesIO, TextIOWrapper
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import importlib.util
import re
import shlex
import sys
import time

import pytest

from debugpy.adapter import servers
from debugpy.common import messaging
from debugpy.server import injection
from debugpy.server.injection import inject as injection_mod


def test_pid_injector_failure_retains_final_output(monkeypatch):
    from debugpy.server import attach_to_pid

    events = []

    class Attachment:
        def __init__(self, pid, *args, **kwargs):
            self.pid = pid
            self.attempt = SimpleNamespace(
                id="private-attempt",
                history=["original bootstrap failure"],
            )
            self.worker = SimpleNamespace(output="final diagnostic")
            self.error = RuntimeError("native helper exited with status 23")

        def start(self, on_error):
            on_error("original bootstrap failure\nfinal diagnostic\nstatus 23")

        def cancel(self):
            events.append("revoked")

        def close(self):
            events.append("joined")

        def _redact(self, text):
            return text

    monkeypatch.setattr(attach_to_pid, "Attachment", Attachment)
    monkeypatch.setattr(
        attach_to_pid, "parse_debugpy_args", lambda args: ({}, None, False)
    )
    monkeypatch.setattr(
        servers.sockets, "get_address", lambda listener: ("127.0.0.1", 5678)
    )
    errors = []
    diagnostics = servers.InjectionDiagnostics()
    try:
        assert (
            servers.inject(
                1234,
                [],
                lambda *args: None,
                on_error=errors.append,
                diagnostics=diagnostics,
            )
            == 1234
        )
        assert len(errors) == 1
        assert "original bootstrap failure\nfinal diagnostic" in errors[0]
        assert "23" in errors[0]
        details = diagnostics.format()
        assert "original bootstrap failure" in details
        assert "final diagnostic" in details
        assert "status 23" in details
    finally:
        diagnostics.close()
    assert events == ["revoked", "joined"]


def test_stale_same_session_request_cannot_publish_or_change_handlers(monkeypatch):
    from debugpy.adapter import sessions
    from debugpy.common import _pid_attach_gate as gate
    from debugpy.common import pid_attach
    from debugpy.common.pid_attach_session import Attempt
    import os

    session = sessions.Session()
    session.select_profile(sessions.SessionProfile.DEBUG_ATTACH)
    attempt = Attempt(
        os.getpid(),
        pid_attach.resolve_pid_attach_action("", True),
        15,
        owner="adapter",
    )
    descriptor = attempt.descriptor()
    candidate = descriptor["candidate"]
    attachment = SimpleNamespace(attempt=attempt)
    request = object()
    try:
        assert attempt.handle(gate.request(descriptor, "claim", "claim"))
        session.pid_attach_attempt = attachment
        session.pid_attach_request = request
        monkeypatch.setitem(
            servers._pid_attach_requests, attempt.id, (session, attachment, request)
        )
        servers._validate_pid_attach(candidate)
        session.pid_attach_request = object()  # A later request on the SAME Session.
        with pytest.raises(RuntimeError, match="no longer owns"):
            servers._validate_pid_attach(candidate)
        connection = object.__new__(servers.Connection)
        connection._pending_execs = 0
        connection._orphan_recovery = None
        handlers = object()
        connection.channel = SimpleNamespace(handlers=handlers, close=Mock())
        connection.pid = os.getpid()
        connection.server = None
        connection.pid_attach = candidate
        connection.receipt_complete = True
        with pytest.raises(ValueError, match="Stale"):
            connection.attach_to_session(
                session, pid_attach=attachment, request=request
            )
        assert connection.channel.handlers is handlers
        # Surviving Connections reattach without reusing injection admission.
        server = object()
        monkeypatch.setattr(servers, "Server", lambda *args: server)
        fresh = sessions.Session()
        fresh.select_profile(sessions.SessionProfile.DEBUG_ATTACH)
        connection.attach_to_session(fresh)
        assert connection.server is server
        connection.server = None  # A clean DAP detach, not an unbound stale component.
        monkeypatch.setattr(servers, "_connections", [connection])
        diagnostics = servers.InjectionDiagnostics()
        diagnostics.attachment = SimpleNamespace(
            attempt=attempt,
            cancel=attempt.cancel,
            close=attempt.close,
        )
        diagnostics.close()
        connection.channel.close.assert_not_called()
    finally:
        attempt.close()


def test_pid_injector_error_unblocks_connection_wait(monkeypatch):
    status_type = getattr(servers, "InjectionStatus", None)
    assert status_type is not None, "injector failures have no connection-wait status"
    status = status_type()
    monkeypatch.setattr(servers, "_connections", [])
    servers._connections_changed.clear()
    status.fail("original bootstrap failure")

    assert servers._connections_changed.is_set()
    with pytest.raises(
        messaging.MessageHandlingError, match="original bootstrap failure"
    ):
        servers.wait_for_connection("test session", lambda conn: True, 0, status)


def test_connected_server_takes_precedence_over_late_injector_error(monkeypatch):
    status_type = getattr(servers, "InjectionStatus", None)
    assert status_type is not None, "injector failures have no connection-wait status"
    status = status_type()
    status.fail("failure after connection")
    connection = SimpleNamespace(can_attach=True)
    monkeypatch.setattr(servers, "_connections", [connection])

    assert (
        servers.wait_for_connection("test session", lambda conn: True, 0, status)
        is connection
    )


def _load_lldb_prepare(monkeypatch, fake_lldb):
    monkeypatch.setitem(sys.modules, "lldb", fake_lldb)
    helper = Path(injection.__file__).resolve().parent / "helpers" / "lldb_prepare.py"
    spec = importlib.util.spec_from_file_location("_test_lldb_prepare", helper)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _make_fake_lldb(
    *,
    orig_regs=None,
    entry_pc=0x104000800,
    entry_insn_size=4,
    entry_insn_branches=False,
    on_evaluate=None,
    allow_reg_writes=True,
    detach_error="",
    detach_hook=None,
):
    events = []
    options_log = []
    expressions = []
    written_regs = []
    active_breakpoints = {}
    created_breakpoints = []
    allocated_memory = {}
    next_bp_id = [1]
    next_alloc_addr = [0x300000000]

    regs = dict(
        orig_regs
        or {
            "x0": 0x42,
            "x1": 0x99,
            "fp": 0x16F000840,
            "lr": 0x104002000,
            "sp": 0x16F000800,
            "pc": 0x180001234,
            "w0": 0x42,
            "wsp": 0x6F000800,
            "wzr": 0x0,
            "xzr": 0x0,
        }
    )

    class FakeError:
        def __init__(self, msg=""):
            self._msg = msg

        def Fail(self):
            return bool(self._msg)

        def __str__(self):
            return self._msg

    class FakeExprValue:
        def __init__(self, signed=0, error=""):
            self._signed = signed
            self._error = FakeError(error)

        def GetError(self):
            return self._error

        def GetValueAsSigned(self, default=-1):
            return default if self._signed is None else self._signed

    class FakeOptions:
        def __init__(self):
            self.calls = {}
            options_log.append(self.calls)

        def SetFetchDynamicValue(self, value=None):
            self.calls["fetch_dynamic"] = value

        def SetLanguage(self, value):
            self.calls["language"] = value

        def SetPrefix(self, value):
            self.calls["prefix"] = value

        def SetTryAllThreads(self, value):
            self.calls["try_all_threads"] = value

        def SetStopOthers(self, value):
            self.calls["stop_others"] = value

        def SetUnwindOnError(self, value):
            self.calls["unwind_on_error"] = value

        def SetIgnoreBreakpoints(self, value):
            self.calls["ignore_breakpoints"] = value

        def SetTrapExceptions(self, value):
            self.calls["trap_exceptions"] = value

        def SetSuppressPersistentResult(self, value):
            self.calls["suppress_persistent_result"] = value

        def SetTimeoutInMicroSeconds(self, value):
            self.calls["timeout_us"] = value

    class FakeReg:
        def __init__(self, name):
            self._name = name

        def IsValid(self):
            return True

        def GetName(self):
            return self._name

        def GetValue(self):
            return hex(regs[self._name])

        def SetValueFromCString(self, value):
            written_regs.append((self._name, value))
            if allow_reg_writes:
                regs[self._name] = int(value, 0)
            return allow_reg_writes

    class FakeRegSet:
        def GetName(self):
            return "General Purpose Registers"

        def __iter__(self):
            return iter(FakeReg(name) for name in regs)

    class FakeFrame:
        def IsValid(self):
            return True

        def GetPC(self):
            return regs["pc"]

        def SetPC(self, value):
            written_regs.append(("SetPC", hex(value)))
            if allow_reg_writes:
                regs["pc"] = value
            return allow_reg_writes

        def GetSP(self):
            return regs["sp"]

        def GetRegisters(self):
            return [FakeRegSet()]

    class FakeThread:
        def __init__(self):
            self.stop_reason = 2
            self.unwound = 0

        def IsValid(self):
            return True

        def GetIndexID(self):
            return 1

        def GetThreadID(self):
            return 0x1001

        def GetStopReason(self):
            return self.stop_reason

        def GetFrameAtIndex(self, idx):
            return FakeFrame() if idx == 0 else None

        def UnwindInnermostExpression(self):
            self.unwound += 1
            events.append("unwind")
            return FakeError("")

    thread = FakeThread()

    class FakeBreakpoint:
        def __init__(self, kind, target_spec):
            self.id = next_bp_id[0]
            next_bp_id[0] += 1
            self.kind = kind
            self.target_spec = target_spec
            self.thread_id = None
            self.hits = 0

        def IsValid(self):
            return True

        def GetID(self):
            return self.id

        def SetThreadID(self, tid):
            self.thread_id = tid

        def GetHitCount(self):
            return self.hits

    class FakeProcess:
        def __init__(self):
            self.state = "stopped"
            self.detached = False

        def IsValid(self):
            return True

        def GetProcessID(self):
            return 4242

        def GetState(self):
            return self.state

        def Stop(self):
            self.state = "stopped"

        def GetNumThreads(self):
            return 1

        def GetThreadAtIndex(self, idx):
            return thread if idx == 0 else SimpleNamespace(IsValid=lambda: False)

        def GetThreadByID(self, tid):
            return thread if tid == 0x1001 else SimpleNamespace(IsValid=lambda: False)

        def SetSelectedThreadByIndexID(self, idx):
            return idx == 1

        def AllocateMemory(self, size, _perms, _err):
            addr = next_alloc_addr[0]
            next_alloc_addr[0] += 0x1000
            allocated_memory[addr] = bytearray(size)
            return addr

        def WriteMemory(self, addr, data, err):
            buf = allocated_memory.get(addr)
            if buf is None or len(data) > len(buf):
                err._msg = "invalid write"
                return 0
            buf[: len(data)] = data
            return len(data)

        def ReadMemory(self, addr, size, err):
            buf = allocated_memory.get(addr)
            if buf is None or size > len(buf):
                err._msg = "invalid read"
                return b""
            return bytes(buf[:size])

        def DeallocateMemory(self, addr):
            allocated_memory.pop(addr, None)
            return FakeError("")

        def Detach(self):
            events.append("detach")
            if detach_hook is not None:
                detach_hook(process, regs)
            self.detached = True
            self.state = "detached"
            return FakeError(detach_error)

    process = FakeProcess()

    class FakeAddr:
        def IsValid(self):
            return entry_pc is not None

        def GetLoadAddress(self, _target):
            return entry_pc

    class FakeModule:
        def IsValid(self):
            return True

        def GetObjectFileEntryPointAddress(self):
            return FakeAddr()

    class FakeInsnList:
        def GetSize(self):
            return 0 if entry_insn_size is None else 1

        def GetInstructionAtIndex(self, idx):
            if idx != 0 or entry_insn_size is None:
                return None
            return SimpleNamespace(
                IsValid=lambda: True,
                GetByteSize=lambda: entry_insn_size,
                DoesBranch=lambda: entry_insn_branches,
            )

    class FakeTarget:
        def GetProcess(self):
            return process

        def GetTriple(self):
            return "arm64-apple-macosx15.0.0"

        def GetExecutable(self):
            return SimpleNamespace(IsValid=lambda: True)

        def FindModule(self, _spec):
            return FakeModule()

        def ReadInstructions(self, _addr, _count):
            return FakeInsnList()

        def BreakpointCreateByAddress(self, addr):
            bp = FakeBreakpoint("address", addr)
            active_breakpoints[bp.id] = bp
            created_breakpoints.append(bp)
            return bp

        def BreakpointCreateByName(self, name):
            bp = FakeBreakpoint("name", name)
            active_breakpoints[bp.id] = bp
            created_breakpoints.append(bp)
            return bp

        def BreakpointDelete(self, bp_id):
            return active_breakpoints.pop(bp_id, None) is not None

        def EvaluateExpression(self, expr, options):
            expressions.append(expr)
            events.append("evaluate")
            if on_evaluate is not None:
                return on_evaluate(expr, options, process, regs, FakeExprValue)
            return FakeExprValue(0)

    class FakeResult:
        def __init__(self):
            self.errors = []

        def SetError(self, msg):
            self.errors.append(msg)

    fake_lldb = SimpleNamespace(
        LLDB_INVALID_ADDRESS=0xFFFFFFFFFFFFFFFF,
        eNoDynamicValues="no-dynamic",
        eLanguageTypeC_plus_plus="cpp",
        ePermissionsReadable=4,
        ePermissionsWritable=2,
        eStateStopped="stopped",
        eStateRunning="running",
        eStateExited="exited",
        eStateDetached="detached",
        eStateUnloaded="unloaded",
        SBError=FakeError,
        SBExpressionOptions=FakeOptions,
    )
    debugger = SimpleNamespace(GetSelectedTarget=lambda: FakeTarget())
    result = FakeResult()
    return SimpleNamespace(
        lldb=fake_lldb,
        debugger=debugger,
        process=process,
        thread=thread,
        result=result,
        regs=regs,
        events=events,
        options_log=options_log,
        expressions=expressions,
        written_regs=written_regs,
        active_breakpoints=active_breakpoints,
        created_breakpoints=created_breakpoints,
        allocated_memory=allocated_memory,
    )


def test_lldb_prepare_options_combined_expr_and_marker_order(monkeypatch, tmp_path):
    marker = tmp_path / "detach.lock"
    marker.write_bytes(b"")
    marker_present_at_detach = []
    env = _make_fake_lldb(
        detach_hook=lambda _proc, _regs: marker_present_at_detach.append(
            marker.exists()
        )
    )
    mod = _load_lldb_prepare(monkeypatch, env.lldb)
    cmd = " ".join(
        shlex.quote(arg)
        for arg in [
            "/tmp/attach_arm64.dylib",
            "0",
            "print(1)",
            "0",
            "--detach-marker",
            str(marker),
        ]
    )

    mod.load_lib_and_attach(env.debugger, cmd, env.result, {})

    assert mod.attach_failed is False
    assert env.result.errors == []
    assert len(env.expressions) == 1
    assert 'dlopen("/tmp/attach_arm64.dylib", 2)' in env.expressions[0]
    assert 'dlsym(__h, "DoAttach")' in env.expressions[0]
    assert "usleep(15000)" in env.expressions[0]
    assert "if (__st) *__st = __rc;" in env.expressions[0]
    assert "int usleep(unsigned int);" in mod._LIBDL_PREFIX
    assert env.options_log == [
        {
            "fetch_dynamic": "no-dynamic",
            "language": "cpp",
            "prefix": mod._LIBDL_PREFIX,
            "try_all_threads": False,
            "stop_others": True,
            "unwind_on_error": True,
            "ignore_breakpoints": False,
            "trap_exceptions": False,
            "suppress_persistent_result": True,
            "timeout_us": 10_000_000,
        }
    ]
    assert [
        (bp.kind, bp.target_spec, bp.thread_id) for bp in env.created_breakpoints
    ] == [
        ("address", 0x104000804, 0x1001),
        ("name", "Py_BytesMain", 0x1001),
    ]
    assert env.active_breakpoints == {}
    assert env.allocated_memory == {}
    # Marker must remain on disk until after process.Detach() completes.
    assert marker_present_at_detach == [True]
    assert not marker.exists()


@pytest.mark.parametrize("verbose", [0, 1])
def test_lldb_prepare_phase_diagnostics(monkeypatch, verbose):
    output = []
    buffer = BytesIO()

    def capture():
        output.append(buffer.getvalue().decode("utf-8"))
        buffer.seek(0)
        buffer.truncate()

    def on_evaluate(_expr, _options, _proc, _regs, make_value):
        capture()
        return make_value(0)

    env = _make_fake_lldb(
        on_evaluate=on_evaluate, detach_hook=lambda _proc, _regs: capture()
    )
    mod = _load_lldb_prepare(monkeypatch, env.lldb)

    start = time.monotonic()
    with TextIOWrapper(buffer, encoding="utf-8") as stderr, monkeypatch.context() as m:
        m.setattr(sys, "stderr", stderr)
        mod.load_lib_and_attach(
            env.debugger,
            f'/tmp/attach_arm64.dylib 0 "print(1)" {verbose}',
            env.result,
            {},
        )
        capture()
    end = time.monotonic()

    assert env.result.errors == []
    if not verbose:
        assert output == ["", "", ""]
        return

    phases = [re.findall(r"phase=(\S+).* monotonic=(\d+\.\d+)", s) for s in output]
    assert [[phase for phase, _ in group] for group in phases] == [
        ["helper-entry", "pre-expr", "evaluate-start"],
        ["evaluate-end", "detach-start"],
        ["detach-end"],
    ]
    timestamps = [float(stamp) for group in phases for _, stamp in group]
    assert timestamps == sorted(timestamps)
    assert round(start, 6) <= timestamps[0] <= timestamps[-1] <= round(end, 6)


def test_lldb_prepare_restores_corrupted_thread_registers_before_detach(
    monkeypatch, capsys
):
    entry_pc = 0x104000800
    secret_code = "SECRET_BOOTSTRAP_TOKEN_XYZ"
    regs_at_detach = {}

    def corrupt_to_entry(_expr, _options, _proc, regs, make_value):
        # Simulate silent LLDB ThreadPlanCallFunction::DoTakedown failure leaving
        # Thread 0 at LC_MAIN (_main) with x0=0.
        regs["pc"] = entry_pc
        regs["lr"] = entry_pc
        regs["sp"] = 0x16F0007E0
        regs["x0"] = 0
        return make_value(0)

    env = _make_fake_lldb(
        entry_pc=entry_pc,
        on_evaluate=corrupt_to_entry,
        detach_hook=lambda _proc, regs: regs_at_detach.update(regs),
    )
    mod = _load_lldb_prepare(monkeypatch, env.lldb)
    cmd = " ".join(
        shlex.quote(arg) for arg in ["/tmp/attach_arm64.dylib", "0", secret_code, "0"]
    )

    mod.load_lib_and_attach(env.debugger, cmd, env.result, {})

    assert mod.attach_failed is False
    assert env.result.errors == []
    assert regs_at_detach["pc"] == 0x180001234
    assert regs_at_detach["sp"] == 0x16F000800
    assert regs_at_detach["lr"] == 0x104002000
    assert regs_at_detach["x0"] == 0x42
    written_names = {name for name, _ in env.written_regs}
    assert {"pc", "sp", "lr", "x0"} <= written_names
    assert not (written_names & {"w0", "wsp", "wzr", "xzr"})
    stderr = capsys.readouterr().err
    assert "at_entry=True" in stderr
    assert "restored thread registers" in stderr
    assert secret_code not in stderr


def test_lldb_prepare_unrecoverable_restore_marks_attach_failed(
    monkeypatch, tmp_path, capsys
):
    entry_pc = 0x104000800
    secret_code = "SECRET_BOOTSTRAP_TOKEN_ABC"
    marker = tmp_path / "detach.lock"
    marker.write_bytes(b"")

    def corrupt_to_entry(_expr, _options, _proc, regs, make_value):
        regs["pc"] = entry_pc
        regs["x0"] = 0
        return make_value(0)

    env = _make_fake_lldb(
        entry_pc=entry_pc,
        on_evaluate=corrupt_to_entry,
        allow_reg_writes=False,
    )
    mod = _load_lldb_prepare(monkeypatch, env.lldb)
    cmd = " ".join(
        shlex.quote(arg)
        for arg in [
            "/tmp/attach_arm64.dylib",
            "0",
            secret_code,
            "0",
            "--detach-marker",
            str(marker),
        ]
    )

    mod.load_lib_and_attach(env.debugger, cmd, env.result, {})

    assert mod.attach_failed is True
    assert len(env.result.errors) == 1
    assert "failed to restore thread registers before detach" in env.result.errors[0]
    assert env.process.detached is True
    assert not marker.exists()
    stderr = capsys.readouterr().err
    assert secret_code not in stderr
    assert secret_code not in env.result.errors[0]


@pytest.mark.parametrize(
    ("status", "expected_error"),
    [
        (-2, "dlopen failed"),
        (-3, "dlsym failed"),
        (1, "DoAttach failed with status 1"),
        ("exited", "process no longer attached"),
    ],
)
def test_lldb_prepare_reports_failures_and_skips_detach_when_exited(
    monkeypatch, status, expected_error
):
    def evaluate(_expr, _options, proc, _regs, make_value):
        if status == "exited":
            proc.state = "exited"
            return make_value(None, error="process exited during expression")
        return make_value(status)

    env = _make_fake_lldb(on_evaluate=evaluate, detach_error="cannot detach exited")
    mod = _load_lldb_prepare(monkeypatch, env.lldb)
    cmd = " ".join(
        shlex.quote(arg) for arg in ["/tmp/attach_arm64.dylib", "0", "print(1)", "0"]
    )

    mod.load_lib_and_attach(env.debugger, cmd, env.result, {})

    assert mod.attach_failed is True
    assert len(env.result.errors) == 1
    if status == "exited":
        assert "process exited during expression" in env.result.errors[0]
        assert env.process.detached is False
    else:
        assert expected_error in env.result.errors[0]
        assert env.process.detached is True


@pytest.mark.parametrize("returncode", [0, 1])
def test_inject_mac_passes_and_cleans_up_detach_marker(
    monkeypatch, tmp_path, returncode
):
    import subprocess

    marker = tmp_path / "detach marker.lock"
    marker.write_bytes(b"")
    seen_commands = []

    def fake_run_debugger(cmd, env, deadline, cancel_event):
        seen_commands.append(cmd)
        if returncode != 0:
            raise subprocess.CalledProcessError(returncode, cmd)

    monkeypatch.setattr(
        injection_mod, "_get_native_library", lambda: "/tmp/attach_arm64.dylib"
    )
    monkeypatch.setattr(injection_mod, "_resolve_tool", lambda name: "lldb")
    monkeypatch.setattr(injection_mod, "_run_debugger", fake_run_debugger)

    if returncode != 0:
        with pytest.raises(RuntimeError, match="exit code 1"):
            injection_mod._inject_mac(
                1234,
                "print(1)",
                0,
                None,
                None,
                None,
                detach_marker=str(marker),
            )
    else:
        injection_mod._inject_mac(
            1234,
            "print(1)",
            0,
            None,
            None,
            None,
            detach_marker=str(marker),
        )

    assert len(seen_commands) == 1
    load_cmd = [
        arg for arg in seen_commands[0] if arg.startswith("load_lib_and_attach ")
    ][0]
    parsed = shlex.split(load_cmd)
    assert parsed[-2:] == ["--detach-marker", str(marker)]
    assert not marker.exists()


@pytest.mark.parametrize("slot_status", [0, 1])
def test_lldb_prepare_recovers_when_guard_breakpoint_catches_entry_stepover(
    monkeypatch, capsys, slot_status
):
    import struct

    entry_pc = 0x104000800
    detach_snapshot = {}
    env_holder = []

    def step_past_entry(_expr, _options, _proc, regs, make_value):
        env = env_holder[0]
        # Simulate DoAttach completing and writing its status slot before Apple
        # LLDB erroneously steps Thread 0 past _main into the guard breakpoint.
        slot_addr = next(iter(env.allocated_memory))
        env.allocated_memory[slot_addr][:4] = struct.pack("<i", slot_status)
        env.created_breakpoints[0].hits = 1
        regs["pc"] = entry_pc + 4
        regs["lr"] = entry_pc
        regs["sp"] = 0x16F0007E0
        regs["x0"] = 0
        return make_value(
            None, error="Execution was interrupted, reason: breakpoint 1.1."
        )

    def on_detach(_proc, regs):
        env = env_holder[0]
        detach_snapshot["regs"] = dict(regs)
        detach_snapshot["active_bps"] = dict(env.active_breakpoints)
        detach_snapshot["allocs"] = dict(env.allocated_memory)

    env = _make_fake_lldb(
        entry_pc=entry_pc,
        on_evaluate=step_past_entry,
        detach_hook=on_detach,
    )
    env_holder.append(env)
    mod = _load_lldb_prepare(monkeypatch, env.lldb)
    cmd = " ".join(
        shlex.quote(arg) for arg in ["/tmp/attach_arm64.dylib", "0", "print(1)", "0"]
    )

    mod.load_lib_and_attach(env.debugger, cmd, env.result, {})

    assert env.thread.unwound == 1
    assert env.events == ["evaluate", "unwind", "detach"]
    assert detach_snapshot["active_bps"] == {}
    assert detach_snapshot["allocs"] == {}
    assert detach_snapshot["regs"]["pc"] == 0x180001234
    assert detach_snapshot["regs"]["sp"] == 0x16F000800
    assert detach_snapshot["regs"]["lr"] == 0x104002000
    assert detach_snapshot["regs"]["x0"] == 0x42
    stderr = capsys.readouterr().err
    assert "recovered from entry-point step-over via guard breakpoint" in stderr
    if slot_status == 0:
        assert mod.attach_failed is False
        assert env.result.errors == []
    else:
        assert mod.attach_failed is True
        assert env.result.errors == ["DoAttach failed with status 1"]


def test_lldb_prepare_guard_hit_with_unwritten_sentinel_fails_safely(monkeypatch):
    entry_pc = 0x104000800
    env_holder = []

    def premature_guard_hit(_expr, _options, _proc, regs, make_value):
        env = env_holder[0]
        env.created_breakpoints[0].hits = 1
        regs["pc"] = entry_pc + 4
        return make_value(
            None, error="Execution was interrupted, reason: breakpoint 1.1."
        )

    env = _make_fake_lldb(entry_pc=entry_pc, on_evaluate=premature_guard_hit)
    env_holder.append(env)
    mod = _load_lldb_prepare(monkeypatch, env.lldb)
    cmd = " ".join(
        shlex.quote(arg) for arg in ["/tmp/attach_arm64.dylib", "0", "print(1)", "0"]
    )

    mod.load_lib_and_attach(env.debugger, cmd, env.result, {})

    assert mod.attach_failed is True
    assert env.thread.unwound == 1
    assert env.regs["pc"] == 0x180001234
    assert env.active_breakpoints == {}
    assert env.allocated_memory == {}
    assert "breakpoint 1.1" in env.result.errors[0]


def test_resume_darwin_stopped_process_waits_for_untraced_and_sends_sigcont(
    monkeypatch,
):
    from debugpy.common import _pid_attach_gate as gate

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(gate.time, "sleep", lambda _s: None)
    states = iter(
        [
            # Still P_LTRACED: XNU ignores SIGCONT while traced, so wait.
            (gate.DARWIN_PROC_FLAG_TRACED, gate.DARWIN_SSTOP, ["darwin", "100:200"]),
            # Untraced SRUN right after PT_DETACH.
            (0, 2, ["darwin", "100:200"]),
            # Delayed XNU SSTOP transition caught during settle window.
            (0, gate.DARWIN_SSTOP, ["darwin", "100:200"]),
            # Resumed SRUN.
            (0, 2, ["darwin", "100:200"]),
            (0, 2, ["darwin", "100:200"]),
        ]
    )
    sent = []
    monkeypatch.setattr(gate, "darwin_bsd_status", lambda pid: next(states))
    monkeypatch.setattr(gate.os, "kill", lambda pid, sig: sent.append((pid, sig)))

    assert gate.resume_darwin_stopped_process(4242, ["darwin", "100:200"]) is True
    assert len(sent) == 1
    assert sent[0][0] == 4242


def test_resume_darwin_stopped_process_skips_pre_stopped_or_recycled_pid(monkeypatch):
    from debugpy.common import _pid_attach_gate as gate

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(gate.time, "sleep", lambda _s: None)
    sent = []
    monkeypatch.setattr(gate.os, "kill", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(
        gate,
        "darwin_bsd_status",
        lambda _pid: (0, gate.DARWIN_SSTOP, ["darwin", "999:0"]),
    )

    assert (
        gate.resume_darwin_stopped_process(
            4242, ["darwin", "100:200"], pre_stopped=True
        )
        is False
    )
    assert gate.resume_darwin_stopped_process(4242, ["darwin", "100:200"]) is False
    assert sent == []


def test_lldb_prepare_resumes_sstop_before_unlinking_detach_marker(
    monkeypatch, tmp_path
):
    import os
    import time

    marker = tmp_path / "detach.lock"
    marker.write_bytes(b"")
    fake_gate = tmp_path / "fake_gate.py"
    fake_gate.write_text(
        'def process_identity(pid):\n    return ["darwin", "100:200"]\n',
        encoding="utf-8",
    )
    env = _make_fake_lldb()
    mod = _load_lldb_prepare(monkeypatch, env.lldb)
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    states = iter(
        [
            # Captured while attached before identity check.
            (2, 4, (100, 200)),
            # After Detach(): untraced SSTOP.
            (0, 4, (100, 200)),
            (0, 2, (100, 200)),
            (0, 2, (100, 200)),
            (0, 2, (100, 200)),
        ]
    )
    marker_exists_at_kill = []
    monkeypatch.setattr(mod, "_darwin_bsd_status", lambda _pid: next(states))
    monkeypatch.setattr(
        os,
        "kill",
        lambda pid, sig: marker_exists_at_kill.append((pid, sig, marker.exists())),
    )

    # Deliberately pass a mismatched expected_identity (like _MACOS_WRONG_IDENTITY_HOOK):
    # lldb_prepare must still resume the attached process it detached from, and do so
    # before unlinking detach_marker.
    cmd = " ".join(
        shlex.quote(arg)
        for arg in [
            "/tmp/attach_arm64.dylib",
            "0",
            "print(1)",
            "0",
            str(fake_gate),
            "4242",
            '["darwin", "100:200:mismatch"]',
            "0",
            "--detach-marker",
            str(marker),
        ]
    )

    mod.load_lib_and_attach(env.debugger, cmd, env.result, {})

    assert mod.attach_failed is True
    assert "identity changed" in env.result.errors[0]
    assert env.process.detached is True
    assert len(marker_exists_at_kill) == 1
    assert marker_exists_at_kill[0][0] == 4242
    assert marker_exists_at_kill[0][2] is True
    assert not marker.exists()


@pytest.mark.parametrize("pre_stopped", [False, True])
def test_inject_mac_preserves_pre_stopped_and_resumes_post_detach_sstop(
    monkeypatch, tmp_path, pre_stopped
):
    from debugpy.common import _pid_attach_gate as gate

    marker = tmp_path / "detach.lock"
    marker.write_bytes(b"")
    seen_commands = []
    resume_calls = []

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(
        injection_mod, "_get_native_library", lambda: "/tmp/attach_arm64.dylib"
    )
    monkeypatch.setattr(injection_mod, "_resolve_tool", lambda name: "lldb")
    monkeypatch.setattr(
        injection_mod,
        "_run_debugger",
        lambda cmd, env, deadline, cancel_event: seen_commands.append(cmd),
    )
    monkeypatch.setattr(
        gate,
        "darwin_bsd_status",
        lambda _pid: (
            0,
            gate.DARWIN_SSTOP if pre_stopped else 2,
            ["darwin", "100:200"],
        ),
    )
    monkeypatch.setattr(
        gate,
        "resume_darwin_stopped_process",
        lambda pid, ident, *, pre_stopped=False, timeout=0.15: (
            resume_calls.append((pid, ident, pre_stopped, marker.exists())) or True
        ),
    )

    injection_mod._inject_mac(
        4242,
        "print(1)",
        0,
        ["darwin", "100:200"],
        None,
        None,
        detach_marker=str(marker),
    )

    load_cmd = [
        arg for arg in seen_commands[0] if arg.startswith("load_lib_and_attach ")
    ][0]
    parsed = shlex.split(load_cmd)
    if pre_stopped:
        assert "--pre-stopped" in parsed
        assert resume_calls == []
    else:
        assert "--pre-stopped" not in parsed
        assert resume_calls == [(4242, ["darwin", "100:200"], False, True)]
    assert not marker.exists()


@pytest.mark.parametrize(
    "prefer_lldb,lldb_path,gdb_path,expect_lldb",
    [
        (False, "/usr/bin/lldb", "/usr/bin/gdb", False),
        (True, "/usr/bin/lldb", "/usr/bin/gdb", True),
        (True, "/usr/bin/lldb", None, True),
        (True, None, "/usr/bin/gdb", False),
    ],
)
def test_inject_linux_dispatches_gdb_or_lldb(
    monkeypatch, tmp_path, capsys, prefer_lldb, lldb_path, gdb_path, expect_lldb
):
    gdb_calls = []
    lldb_calls = []
    tools = {"lldb": lldb_path, "gdb": gdb_path}
    marker = tmp_path / "detach.lock"
    if prefer_lldb:
        marker.write_bytes(b"")
    detach_marker = str(marker) if prefer_lldb else None

    monkeypatch.setattr(injection_mod, "IS_WINDOWS", False)
    monkeypatch.setattr(injection_mod, "IS_LINUX", True)
    monkeypatch.setattr(injection_mod, "IS_MAC", False)
    monkeypatch.setattr(injection_mod, "_resolve_tool", lambda name: tools.get(name))
    monkeypatch.setattr(
        injection_mod,
        "_inject_linux_gdb",
        lambda *args: gdb_calls.append((args, marker.exists())),
    )
    monkeypatch.setattr(
        injection_mod,
        "_inject_linux_lldb",
        lambda *args, **kwargs: lldb_calls.append((args, kwargs, marker.exists())),
    )

    assert (
        injection_mod.inject_code(
            4242,
            "print(1)",
            7,
            expected_identity=["linux", "100:200"],
            prefer_lldb=prefer_lldb,
            detach_marker=detach_marker,
        )
        == 4242
    )

    captured = capsys.readouterr()
    assert not marker.exists()
    if expect_lldb:
        assert gdb_calls == []
        assert lldb_calls == [
            (
                (4242, "print(1)", 7, ["linux", "100:200"], None, None),
                {"detach_marker": detach_marker},
                True,
            )
        ]
        assert captured.err == ""
    else:
        assert lldb_calls == []
        assert gdb_calls == [
            (
                (4242, "print(1)", 7, ["linux", "100:200"], None, None),
                prefer_lldb,
            )
        ]
        if prefer_lldb and lldb_path is None:
            assert (
                "--linux-attach-prefer-lldb was requested, but 'lldb' was not found"
                in captured.err
            )
            assert "falling back to gdb" in captured.err
        else:
            assert captured.err == ""


def test_inject_linux_prefer_lldb_reports_both_missing(monkeypatch):
    monkeypatch.setattr(injection_mod, "_resolve_tool", lambda _name: None)

    with pytest.raises(
        RuntimeError,
        match="lldb not found on PATH, and fallback gdb was also not found",
    ):
        injection_mod._inject_linux(4242, "print(1)", 0, prefer_lldb=True)


def test_inject_linux_lldb_builds_command_without_darwin_probes(monkeypatch, tmp_path):
    from debugpy.common import _pid_attach_gate as gate

    marker = tmp_path / "detach.lock"
    marker.write_bytes(b"")
    seen = []

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(
        injection_mod, "_get_native_library", lambda: "/tmp/attach_linux_amd64.so"
    )
    monkeypatch.setattr(
        injection_mod,
        "_resolve_tool",
        lambda name: "/usr/bin/lldb" if name == "lldb" else None,
    )
    monkeypatch.setenv("PYTHONPATH", "/custom/pythonpath")
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")
    monkeypatch.setenv("PYTHONWARNINGS", "error")
    monkeypatch.setenv("PYTHONHOME", "/custom/pythonhome")
    monkeypatch.setenv("PYTHONDEVMODE", "1")
    monkeypatch.setattr(
        injection_mod,
        "_run_debugger",
        lambda cmd, env, deadline, cancel_event: seen.append((cmd, dict(env))),
    )
    monkeypatch.setattr(
        gate,
        "darwin_bsd_status",
        lambda _pid: (_ for _ in ()).throw(AssertionError("darwin probe on Linux")),
    )

    injection_mod._inject_linux_lldb(
        4242,
        "print(1)",
        3,
        ["linux", "100:200"],
        None,
        None,
        detach_marker=str(marker),
    )

    assert len(seen) == 1
    cmd, env = seen[0]
    assert cmd[:5] == [
        "/usr/bin/lldb",
        "--no-lldbinit",
        "--batch",
        "--script-language",
        "Python",
    ]
    assert "process attach --pid 4242" in cmd
    load_cmd = [arg for arg in cmd if arg.startswith("load_lib_and_attach ")][0]
    parsed = shlex.split(load_cmd)
    assert parsed[:4] == [
        "load_lib_and_attach",
        "/tmp/attach_linux_amd64.so",
        "0",
        "print(1)",
    ]
    assert "--pre-stopped" not in parsed
    assert "--detach-marker" in parsed
    assert "PYTHONPATH" not in env
    assert "PYTHONIOENCODING" not in env
    assert "PYTHONWARNINGS" not in env
    assert "PYTHONHOME" not in env
    assert "PYTHONDEVMODE" not in env
    assert not marker.exists()


def test_lldb_prepare_filters_x86_64_subregisters_and_preserves_arm64_sp(monkeypatch):
    env_x64 = _make_fake_lldb(
        orig_regs=[
            ("rax", 0x1122334455667788),
            ("eax", 0x55667788),
            ("ax", 0x7788),
            ("ah", 0x77),
            ("al", 0x88),
            ("orig_rax", 0xFFFFFFFFFFFFFFFF),
            ("rsp", 0x7FFFFFFFE000),
            ("esp", 0xFFFFE000),
            ("sp", 0xE000),
            ("spl", 0x00),
            ("rip", 0x401000),
            ("eip", 0x00401000),
            ("rflags", 0x246),
            ("eflags", 0x246),
            ("r8", 0x123456789ABCDEF0),
            ("r8d", 0x9ABCDEF0),
            ("r8w", 0xDEF0),
            ("r8b", 0xF0),
        ]
    )
    mod = _load_lldb_prepare(monkeypatch, env_x64.lldb)
    x64_names = [name for name, _ in mod._read_gprs(env_x64.thread.GetFrameAtIndex(0))]
    assert x64_names == ["rax", "rsp", "rip", "rflags", "r8"]

    env_arm64 = _make_fake_lldb(
        orig_regs=[
            ("x0", 0x1),
            ("w0", 0x1),
            ("sp", 0x7FFF0000),
            ("wsp", 0x7FFF0000),
            ("xzr", 0x0),
            ("wzr", 0x0),
        ]
    )
    arm64_names = [
        name for name, _ in mod._read_gprs(env_arm64.thread.GetFrameAtIndex(0))
    ]
    assert arm64_names == ["x0", "sp"]


@pytest.mark.parametrize("scan_libs", ["", "libc.so.6"])
@pytest.mark.parametrize("with_identity", [False, True])
def test_inject_linux_calls_dlerror_after_dlopen(monkeypatch, scan_libs, with_identity):
    seen_commands = []
    target_lib = "/tmp/binaries/attach_linux_amd64.so"
    monkeypatch.setattr(injection_mod, "_get_native_library", lambda: target_lib)
    monkeypatch.setattr(injection_mod, "_resolve_tool", lambda name: "/usr/bin/gdb")
    monkeypatch.setattr(
        injection_mod,
        "_run_debugger",
        lambda cmd, env, deadline, cancel_event: seen_commands.append(cmd),
    )
    if scan_libs:
        monkeypatch.setenv("DEBUGPY_GDB_SCAN_SHARED_LIBRARIES", scan_libs)
    else:
        monkeypatch.delenv("DEBUGPY_GDB_SCAN_SHARED_LIBRARIES", raising=False)

    expected_identity = ["linux", "100:200"] if with_identity else None
    injection_mod._inject_linux(4242, "print(1)", 0, expected_identity, None, None)

    assert len(seen_commands) == 1
    cmd = seen_commands[0]
    assert cmd[-10:] == [
        "--eval-command",
        f'call (void*)dlopen("{target_lib}", 2)',
        "--eval-command",
        "call (char*)dlerror()",
        "--eval-command",
        "sharedlibrary attach_linux_amd64",
        "--eval-command",
        'call (int)DoAttach(0, "print(1)", 0)',
        "--eval-command",
        "detach",
    ]
    assert not any(arg.startswith("--eval-command=") for arg in cmd)


def test_run_debugger_writes_combined_output_to_stderr_on_zero_exit(capsys):
    import os
    import threading

    script = (
        "import sys; "
        "print('$1 = (void *) 0x0'); "
        "print('$2 = 0x7f00 \"attach_linux_amd64.so: failed to map segment from shared object\"'); "
        "sys.stderr.write('No symbol \"DoAttach\" in current context.\\n')"
    )
    injection_mod._run_debugger(
        [sys.executable, "-c", script],
        os.environ.copy(),
        deadline=None,
        cancel_event=threading.Event(),
    )

    captured = capsys.readouterr().err
    assert "$1 = (void *) 0x0" in captured
    assert "failed to map segment from shared object" in captured
    assert 'No symbol "DoAttach" in current context.' in captured


@pytest.mark.parametrize(
    "cancelled, remaining, reason",
    [
        (True, 4.0, "owner cancellation"),
        (False, 0.5, "budget reserved for native cleanup"),
    ],
)
def test_run_debugger_reports_interrupt_reason(
    monkeypatch, capsys, cancelled, remaining, reason
):
    capture_limit = 65536
    process = Mock()
    process.communicate.return_value = (
        b"last debugger output".rjust(capture_limit, b"x"),
        None,
    )
    process.poll.return_value = 0
    cancel_event = Mock()
    cancel_event.is_set.return_value = cancelled
    monkeypatch.setattr(injection_mod.subprocess, "Popen", Mock(return_value=process))
    monkeypatch.setattr(
        injection_mod.gate, "remaining", Mock(side_effect=[5.0, remaining, remaining])
    )

    with pytest.raises(TimeoutError, match="cancelled or exceeded"):
        injection_mod._run_debugger(["lldb"], {}, 5.0, cancel_event)

    process.send_signal.assert_called_once_with(injection_mod.signal.SIGINT)
    captured = capsys.readouterr().err[-capture_limit:]
    assert captured.endswith(
        f"last debugger output\nNative debugger interrupted by {reason}; "
        f"remaining budget (s)={remaining}\n"
    )
