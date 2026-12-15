# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import sys
import sysconfig
import threading
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from weakref import WeakValueDictionary

import pytest

from debugpy.server.tracing import Breakpoint, StepOver, _state, pycompat, tracer as global_tracer


pytestmark = pytest.mark.skipif(
    not hasattr(sys, "monitoring"), reason="Requires sys.monitoring"
)


@pytest.mark.parametrize("event", ["_trace_py_start", "_trace_py_resume"])
def test_entry_reuses_local_events(monkeypatch, tmp_path, event):
    path = tmp_path / "entry.py"
    code = compile("value = 1", str(path), "exec")
    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: True)
    tracer = type(global_tracer)()
    tracer._started = True
    monkeypatch.setattr(Breakpoint, "_all", {1: object()})
    monkeypatch.setattr(Breakpoint, "has_breakpoints_in_code", lambda source, code: True)

    instructions = False
    monkeypatch.setattr(tracer, "_needs_instruction_events", lambda code: instructions)
    monitoring = sys.monitoring
    local_events = 0
    writes = []

    def set_local_events(tool, observed_code, events):
        nonlocal local_events
        assert observed_code is code
        local_events = events
        writes.append(events)

    monkeypatch.setattr(monitoring, "get_local_events", lambda *args: local_events)
    monkeypatch.setattr(monitoring, "set_local_events", set_local_events)

    resolved = []
    resolve = Path.resolve

    def resolve_path(self, *args, **kwargs):
        if self == path:
            resolved.append(self)
        return resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve_path)
    callback = getattr(tracer, event)
    assert callback(code, 0) is monitoring.DISABLE
    assert resolved
    assert local_events == monitoring.events.LINE

    resolved.clear()
    assert callback(code, 0) is monitoring.DISABLE
    instructions = True
    assert callback(code, 0) is monitoring.DISABLE
    instructions = False
    assert callback(code, 0) is monitoring.DISABLE
    assert not resolved
    lines = monitoring.events.LINE
    assert writes == [lines, lines | monitoring.events.INSTRUCTION, lines]

    local_events = 0
    assert callback(code, 0) is monitoring.DISABLE
    assert not resolved
    assert local_events == lines


@pytest.mark.parametrize("event", ["_trace_py_start", "_trace_py_resume"])
@pytest.mark.parametrize("transition", ["pause", "stop"])
def test_entry_does_not_disable_after_same_mask_rearm(monkeypatch, tmp_path, event, transition):
    from debugpy import server
    from debugpy.server import api

    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: True)
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setitem(api._config, "stopOnEntry", True)
    tracer = type(global_tracer)()
    tracer._started = True
    engine = tracer._engine
    monitoring = sys.monitoring
    restarts = []
    monkeypatch.setattr(monitoring, "get_events", lambda tool: monitoring.events.LINE)
    monkeypatch.setattr(
        monitoring, "set_events", lambda *args: pytest.fail("the mask is unchanged")
    )
    monkeypatch.setattr(monitoring, "restart_events", lambda: restarts.append(True))
    engine.on_execution_state_changed()
    if transition == "stop":
        tracer.pause()
        monkeypatch.setattr(server, "adapter", lambda: SimpleNamespace(channel=Mock()))
    restarts.clear()
    code = compile("value = 1", str(tmp_path / "entry.py"), "exec")
    info = tracer._code_tracing_info(code)
    callback = getattr(tracer, event)
    assert callback(code, 0) is monitoring.DISABLE

    def request_rearm(code, info):
        if transition == "pause":
            tracer.pause()
        else:
            # LINE consumes the request before publishing its stop.
            tracer._pause_requested = False
            assert tracer._begin_stop(Mock(id=1, current_frame=None), "pause") is not None

    monkeypatch.setattr(tracer, "_arm_code_on_entry", request_rearm)
    assert callback(code, 0) is None
    assert restarts == [True]
    assert tracer._code_tracing_info(code) is info


def test_step_refresh_retires_local_events_without_rearming_on_resume(monkeypatch):
    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(Breakpoint, "_all", {})
    tracer = type(global_tracer)()
    tracer._started = True
    thread = Mock()
    pending = tracer._stop_coordinator.pending_resumes
    pending[thread] = {object()}
    engine = tracer._engine

    monitoring = sys.monitoring
    events = monitoring.events
    mask = local_mask = 0
    local_reads = []
    restarts = []
    code = compile("value = 1", "<string>", "exec")

    def set_events(tool, value):
        nonlocal mask
        mask = value

    def get_local_events(tool, code):
        local_reads.append(code)
        return local_mask

    def set_local_events(tool, code, value):
        nonlocal local_mask
        local_mask = value

    monkeypatch.setattr(monitoring, "get_events", lambda tool: mask)
    monkeypatch.setattr(monitoring, "set_events", set_events)
    monkeypatch.setattr(monitoring, "get_local_events", get_local_events)
    monkeypatch.setattr(monitoring, "set_local_events", set_local_events)
    monkeypatch.setattr(monitoring, "restart_events", lambda: restarts.append(True))

    engine.on_execution_state_changed()
    tracer._steps[thread] = StepOver(granularity="instruction")
    engine.on_execution_state_changed()
    engine.enable_code_tracing(code)
    assert mask & events.LINE
    assert local_mask == (
        events.LINE | events.PY_RETURN | events.PY_YIELD | events.INSTRUCTION
    )

    local_reads.clear()
    restarts.clear()
    del pending[thread]
    engine.on_execution_state_changed()
    engine.on_execution_state_changed()
    assert not mask & events.LINE
    assert local_mask & events.INSTRUCTION
    assert not local_reads
    assert not restarts

    tracer._steps.clear()
    engine.on_execution_state_changed()
    assert not local_mask
    assert not restarts


def test_dropping_global_lines_arms_newly_bound_relative_code(monkeypatch, tmp_path):
    from debugpy.server.tracing import Source, breakpoints

    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: True)
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(breakpoints, "_on_breakpoints_changed", lambda: None)
    tracer = type(global_tracer)()
    tracer._started = True
    tracer._pause_requested = True
    engine = tracer._engine

    filename = "relative.py"
    code = compile("value = 1", filename, "exec")
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    path = source_dir / filename
    path.write_text("value = 1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    Breakpoint(1, Source(str(path)), 1)

    monitoring = sys.monitoring
    frames = {1: SimpleNamespace(f_code=code, f_back=None)}
    global_masks = [0]
    write_local = Mock()
    monkeypatch.setattr(sys, "_current_frames", lambda: frames)
    monkeypatch.setattr(monitoring, "get_events", lambda tool: global_masks[-1])
    monkeypatch.setattr(monitoring, "set_events", lambda tool, mask: global_masks.append(mask))
    monkeypatch.setattr(monitoring, "get_local_events", lambda *args: 0)
    monkeypatch.setattr(monitoring, "set_local_events", write_local)
    monkeypatch.setattr(monitoring, "restart_events", lambda: None)

    engine.on_execution_state_changed()
    write_local.assert_not_called()
    assert global_masks[-1] & monitoring.events.LINE

    monkeypatch.chdir(source_dir)
    tracer._pause_requested = False
    engine.on_execution_state_changed()
    assert not global_masks[-1] & monitoring.events.LINE
    write_local.assert_called_once_with(monitoring.DEBUGGER_ID, code, monitoring.events.LINE)


@pytest.mark.parametrize("event", ["_trace_py_start", "_trace_py_resume"])
@pytest.mark.parametrize(
    "filename,gil_enabled,disable",
    [("<generated>", True, False), ("<string>", False, False), ("<string>", True, True)],
)
def test_entry_disables_only_reusable_decisions(monkeypatch, event, filename, gil_enabled, disable):
    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: gil_enabled)
    tracer = type(global_tracer)()
    code = compile("pass", filename, "exec")

    result = getattr(tracer, event)(code, 0)

    assert result is (sys.monitoring.DISABLE if disable else None)


@pytest.mark.parametrize("instructions", [False, True])
def test_unchanged_local_events_recheck_instruction_requirement(monkeypatch, instructions):
    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    tracer = type(global_tracer)()
    tracer._started = True
    engine = tracer._engine
    code = compile("value = 1", "<string>", "exec")
    monitoring = sys.monitoring
    local_events = 0
    if instructions:
        local_events |= monitoring.events.INSTRUCTION
    original_events = local_events
    writes = []
    reads = 0
    monkeypatch.setattr(tracer, "_needs_instruction_events", lambda code: instructions)

    def get_local_events(tool, observed_code):
        nonlocal instructions, reads
        assert observed_code is code
        reads += 1
        if reads == 1:
            instructions = not instructions
        return local_events

    def set_local_events(tool, observed_code, events):
        nonlocal local_events
        assert observed_code is code
        local_events = events
        writes.append(events)

    monkeypatch.setattr(monitoring, "get_local_events", get_local_events)
    monkeypatch.setattr(monitoring, "set_local_events", set_local_events)

    engine.enable_code_tracing(code)

    assert reads == 2
    assert writes == [original_events ^ monitoring.events.INSTRUCTION]
    assert local_events == (monitoring.events.INSTRUCTION if instructions else 0)


@pytest.mark.parametrize("operation", ["on_breakpoints_changed", "shutdown"])
def test_registry_snapshot_during_code_registration(monkeypatch, operation):
    from debugpy.server.tracing import monitoring_engine

    iterating = threading.Event()
    registered_or_blocked = threading.Event()
    errors = []
    suppressed = []
    codes = [compile(f"value = {i}", f"<registry-{i}>", "exec") for i in range(4)]
    lock = _state._cvar

    class RegistryLock:
        def __enter__(self):
            if not lock.acquire(False):
                registered_or_blocked.set()
                lock.acquire()

        def __exit__(self, *args):
            lock.release()

    class PausingCodes(WeakValueDictionary):
        def values(self):
            iterator = super().values()
            yield next(iterator)
            suppressed.append(engine.is_current_thread_tracing_suspended())
            iterating.set()
            # Registration must either finish or block before iteration resumes.
            assert registered_or_blocked.wait(5)
            yield from iterator

        def clear(self):
            assert lock._is_owned()
            assert engine.is_current_thread_tracing_suspended()
            super().clear()

    def local_events(code):
        assert not lock._is_owned()
        return sys.monitoring.events.LINE

    def set_local_events(*args):
        assert not lock._is_owned()

    tracer = type(global_tracer)()
    tracer._started = True
    engine = monitoring_engine.MonitoringEngine(tracer)
    engine._codes = PausingCodes({id(code): code for code in codes[:3]})
    monkeypatch.setattr(engine, "_requested_local_events", local_events)
    monkeypatch.setattr(monitoring_engine, "_cvar", RegistryLock(), raising=False)
    monkeypatch.setattr(sys.monitoring, "set_local_events", set_local_events)
    monkeypatch.setattr(sys.monitoring, "get_local_events", lambda *args: 0)
    monkeypatch.setattr(sys.monitoring, "get_events", lambda *args: 0)
    monkeypatch.setattr(sys.monitoring, "set_events", set_local_events)
    monkeypatch.setattr(sys.monitoring, "restart_events", set_local_events)

    def register():
        try:
            assert iterating.wait(5)
            engine.enable_code_tracing(codes[3])
        except BaseException as exc:
            errors.append(exc)
        finally:
            registered_or_blocked.set()

    worker = threading.Thread(target=register, daemon=True)
    worker.start()
    try:
        getattr(engine, operation)()
    finally:
        iterating.set()
        worker.join(5)

    assert not worker.is_alive()
    assert not errors
    assert suppressed == [True]
    assert not engine.is_current_thread_tracing_suspended()


@pytest.mark.parametrize("operation", ["on_breakpoints_changed", "shutdown"])
@pytest.mark.parametrize("already_suspended", [False, True])
def test_snapshot_error_restores_tracing(monkeypatch, operation, already_suspended):
    from debugpy.server.tracing.monitoring_engine import MonitoringEngine

    class FailingCodes(WeakValueDictionary):
        def values(self):
            raise RuntimeError("snapshot failed")

    tracer = type(global_tracer)()
    tracer._started = True
    engine = MonitoringEngine(tracer)
    engine._codes = FailingCodes()
    if already_suspended:
        engine.suspend_current_thread_tracing()
    monkeypatch.setattr(sys.monitoring, "set_events", lambda *args: None)

    with pytest.raises(RuntimeError, match="snapshot failed"):
        getattr(engine, operation)()

    assert engine.is_current_thread_tracing_suspended() is already_suspended
    assert not _state._cvar._is_owned()


def test_nested_registry_access_preserves_tracing():
    from debugpy.server.tracing.monitoring_engine import MonitoringEngine

    engine = MonitoringEngine(SimpleNamespace())
    with engine._locked_codes():
        assert _state._cvar._is_owned()
        assert engine.is_current_thread_tracing_suspended()
        with engine._locked_codes():
            assert _state._cvar._is_owned()
            assert engine.is_current_thread_tracing_suspended()
        assert _state._cvar._is_owned()
        assert engine.is_current_thread_tracing_suspended()
    assert not _state._cvar._is_owned()
    assert not engine.is_current_thread_tracing_suspended()


@pytest.mark.parametrize("already_suspended", [False, True])
def test_breakpoint_rearming_suppresses_tracing(monkeypatch, already_suspended):
    from debugpy.server.tracing import monitoring_engine

    observations = []

    def local_events(code):
        assert engine.is_current_thread_tracing_suspended()
        return sys.monitoring.events.LINE

    tracer = type(global_tracer)()
    tracer._started = True
    engine = monitoring_engine.MonitoringEngine(tracer)
    monkeypatch.setattr(engine, "_requested_local_events", local_events)
    code = compile("value = 1", "<rearm>", "exec")
    engine._codes[id(code)] = code

    def set_local_events(*args):
        assert engine.is_current_thread_tracing_suspended()
        observations.append("set_local_events")

    def restart_events():
        assert engine.is_current_thread_tracing_suspended()
        observations.append("restart_events")

    monkeypatch.setattr(monitoring_engine.sys, "_current_frames", lambda: {})
    monkeypatch.setattr(sys.monitoring, "get_events", lambda *args: 0)
    monkeypatch.setattr(sys.monitoring, "set_events", lambda *args: None)
    monkeypatch.setattr(sys.monitoring, "set_local_events", set_local_events)
    monkeypatch.setattr(sys.monitoring, "restart_events", restart_events)
    if already_suspended:
        engine.suspend_current_thread_tracing()

    engine.on_breakpoints_changed()

    assert observations == ["set_local_events", "restart_events"]
    assert engine.is_current_thread_tracing_suspended() is already_suspended


@pytest.mark.parametrize("already_suspended", [False, True])
def test_registry_acquire_error_restores_tracing(monkeypatch, already_suspended):
    from debugpy.server.tracing import monitoring_engine

    engine = monitoring_engine.MonitoringEngine(SimpleNamespace())
    if already_suspended:
        engine.suspend_current_thread_tracing()

    class InterruptedLock:
        def __enter__(self):
            assert engine.is_current_thread_tracing_suspended()
            raise KeyboardInterrupt("registry lock interrupted")

        def __exit__(self, *args):
            pytest.fail("A failed acquire must not release the lock")

    monkeypatch.setattr(monitoring_engine, "_cvar", InterruptedLock())
    with pytest.raises(KeyboardInterrupt, match="registry lock interrupted"):
        with engine._locked_codes():
            pytest.fail("A failed acquire must not enter the body")

    assert engine.is_current_thread_tracing_suspended() is already_suspended
    assert not _state._cvar._is_owned()


@pytest.fixture
def free_threaded_monitor(monkeypatch, tmp_path):
    from debugpy.server.tracing import Source, breakpoints, monitoring_engine

    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: False)
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(Breakpoint, "_binding_token", object())
    monkeypatch.setattr(Breakpoint, "_code_only_bindings", True)
    tracer = type(global_tracer)()
    tracer._started = True
    engine = tracer._engine
    engine._installed = engine._live_code_supported = True
    monkeypatch.setattr(global_tracer, "_engine", engine)
    monkeypatch.setattr(
        breakpoints, "_on_breakpoints_changed", engine.on_breakpoints_changed
    )
    monkeypatch.setattr(
        _state, "_invalidate_breakpoint_bindings", tracer._invalidate_code_info
    )
    monkeypatch.setattr(
        _state, "_on_breakpoints_changed", engine.on_breakpoints_changed
    )
    monkeypatch.setattr(
        breakpoints, "_invalidate_breakpoint_bindings", tracer._invalidate_code_info
    )

    monitoring = sys.monitoring
    masks = [0]
    local = {}

    def write_local(tool, code, mask):
        assert not _state._cvar._is_owned()
        local[id(code)] = mask

    monkeypatch.setattr(monitoring, "get_events", lambda _: masks[-1])
    monkeypatch.setattr(monitoring, "set_events", lambda _, value: masks.append(value))
    monkeypatch.setattr(
        monitoring, "get_local_events", lambda _, code: local.get(id(code), 0)
    )
    monkeypatch.setattr(monitoring, "set_local_events", write_local)
    monkeypatch.setattr(monitoring, "restart_events", lambda: None)
    monkeypatch.setattr(
        sys, "_current_frames", lambda: pytest.fail("walked live frames")
    )

    path = tmp_path / "covered.py"
    text = "\n\nvalue = 42\n"
    path.write_text(text, encoding="utf-8")
    code = compile(text, str(path.resolve()), "exec")
    return engine, Source(code.co_filename), code, masks, local, monitoring_engine


def test_stale_snapshot_cannot_arm_or_publish_for_a_new_binding(
    monkeypatch, free_threaded_monitor
):
    engine, source, code, masks, local, monitoring_engine = free_threaded_monitor
    captured, release = threading.Event(), threading.Event()
    old_scan, new_scan = threading.Event(), threading.Event()
    errors = []
    same_code = code.replace()
    assert same_code == code and same_code is not code
    line = sys.monitoring.events.LINE

    def snapshot():
        assert masks[-1] & line
        if not captured.is_set():
            captured.set()
            assert release.wait(10)
            old_scan.set()
        else:
            new_scan.set()
        return [code, same_code]

    monkeypatch.setattr(monitoring_engine, "_snapshot_live_code", snapshot)

    def install_old():
        try:
            Breakpoint.replace(source, [Breakpoint(1, source, 3, register=False)])
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=install_old, daemon=True)
    worker.start()
    try:
        assert captured.wait(10)
        Breakpoint.replace(source, [Breakpoint(2, source, 3, register=False)])
        assert new_scan.is_set()
        assert not masks[-1] & line
        assert local == {id(code): line, id(same_code): line}
        applied = len(masks)
    finally:
        release.set()
        worker.join(10)
    assert old_scan.is_set() and not worker.is_alive()
    assert not errors
    assert len(masks) == applied
    assert set(Breakpoint._all) == {2}
    engine.on_execution_state_changed()
    assert len(masks) == applied


@pytest.mark.parametrize("reason", ["unavailable", "volatile", "invalid"])
def test_unproven_discovery_keeps_global_lines(
    monkeypatch, free_threaded_monitor, reason
):
    engine, source, code, masks, local, monitoring_engine = free_threaded_monitor
    calls = []
    other = compile("pass", "relative.py", "exec")
    if reason == "invalid":
        real_source = monitoring_engine.Source

        def resolve(filename):
            if filename == other.co_filename:
                raise ValueError("cannot resolve this filename")
            return real_source(filename)

        monkeypatch.setattr(monitoring_engine, "Source", resolve)

    def snapshot():
        calls.append(True)
        if reason == "unavailable":
            raise ImportError("missing helper")
        return [other, code]

    monkeypatch.setattr(monitoring_engine, "_snapshot_live_code", snapshot)
    Breakpoint.replace(source, [Breakpoint(1, source, 3, register=False)])
    lines = sys.monitoring.events.LINE
    assert masks[-1] & lines
    assert local.get(id(code), 0) == (0 if reason == "unavailable" else lines)
    engine.on_execution_state_changed()
    engine.on_execution_state_changed()
    assert calls == [True]
    assert masks[-1] & lines


def test_enabling_an_already_enabled_breakpoint_keeps_local_coverage(
    monkeypatch, free_threaded_monitor
):
    engine, source, code, masks, local, monitoring_engine = free_threaded_monitor
    monkeypatch.setattr(monitoring_engine, "_snapshot_live_code", lambda: [code])
    bp = Breakpoint(1, source, 3)
    line_event = sys.monitoring.events.LINE
    assert local[id(code)] & line_event
    assert not masks[-1] & line_event

    bp.enable(True)

    assert not masks[-1] & line_event


@pytest.mark.parametrize(
    "callback", ["_trace_py_start", "_trace_py_resume", "_trace_py_throw"]
)
def test_volatile_entry_keeps_global_line_coverage(
    monkeypatch, free_threaded_monitor, callback
):
    engine, source, code, masks, local, monitoring_engine = free_threaded_monitor
    monkeypatch.setattr(monitoring_engine, "_snapshot_live_code", lambda: [code])
    Breakpoint.replace(source, [Breakpoint(1, source, 3, register=False)])
    lines = sys.monitoring.events.LINE
    assert not masks[-1] & lines

    tracer = engine._tracer
    stable_entry = getattr(tracer, callback)
    extra = (ValueError(),) if callback == "_trace_py_throw" else ()
    assert stable_entry(code, 0, *extra, arm_code=engine._arm_code_on_entry) is None
    assert not masks[-1] & lines

    # A relative path entered after the snapshot could change meaning while
    # the frame is active. It must not be treated as a covered ordinary path.
    relative = compile("pass", "relative.py", "exec")
    assert stable_entry(relative, 0, *extra, arm_code=engine._arm_code_on_entry) is None
    assert masks[-1] & lines
    assert local[id(code)] == lines
    engine.on_execution_state_changed()
    assert masks[-1] & lines


@pytest.mark.skipif(
    not sysconfig.get_config_var("Py_GIL_DISABLED")
    or sys.version_info[:2] not in {(3, 14), (3, 15)}
    or sys.platform not in {"win32", "linux", "darwin"},
    reason="Requires supported free-threaded CPython",
)
def test_native_snapshot_retains_frozen_suspended_code():
    import subprocess

    result = subprocess.run(
        [
            sys.executable,
            "-Xgil=0",
            "-c",
            """
import gc
import sys
assert not sys._is_gil_enabled()
from debugpy.server.tracing import _live_code, tracer
assert not sys._is_gil_enabled()
if sys.version_info[:3] < (3, 14, 8):
    assert not tracer._engine._live_code_supported
    try:
        _live_code.snapshot_codes()
    except RuntimeError:
        sys.exit(0)
    raise AssertionError("the visitor may miss frozen code on this runtime")
exec(compile('def generator():\\n    yield id(sys._getframe().f_code)\\n', '<frozen-generator>', 'exec'))
suspended = globals().pop('generator')()
code_id = next(suspended)
gc.freeze()
assert not any(id(obj) == code_id for obj in gc.get_objects())
code, = (code for code in _live_code.snapshot_codes() if id(code) == code_id)
suspended.close()
del suspended
gc.unfreeze()
gc.collect()
assert code.co_filename == '<frozen-generator>'
""",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_free_threaded_global_data_watch_snapshots_and_drops_global_instruction(
    monkeypatch, free_threaded_monitor, tmp_path
):
    engine, _, _, masks, local, monitoring_engine = free_threaded_monitor
    events = sys.monitoring.events

    def make_code(name, source):
        path = tmp_path / f"{name}.py"
        path.write_text(source, encoding="utf-8")
        return compile(source, str(path.resolve()), "exec")

    writer_mod = make_code("writer", "def w():\n    global target\n    target = 1\n")
    writer_code = next(
        c for c in writer_mod.co_consts if getattr(c, "co_name", "") == "w"
    )
    other_mod = make_code(
        "other", "def o():\n    global unrelated\n    unrelated = 1\n"
    )
    other_code = next(
        c for c in other_mod.co_consts if getattr(c, "co_name", "") == "o"
    )
    internal_code = compile("target = 1\n", "<frozen importlib._bootstrap>", "exec")

    snapshot_calls = []

    def snapshot():
        # Fallback global INSTRUCTION must be active while snapshotting.
        assert masks[-1] & events.INSTRUCTION
        snapshot_calls.append(True)
        return [writer_code, other_code, internal_code]

    monkeypatch.setattr(monitoring_engine, "_snapshot_live_code", snapshot)

    from debugpy.server.tracing.data_breakpoints import DataBreakpoint

    ns = {"target": 0, "_capture": lambda: sys._getframe(1)}
    exec("_frame = _capture()\n", ns)
    frame = ns["_frame"]
    tracer = engine._tracer
    watches = tracer._data_breakpoints
    data_id = watches.discover(frame, 1, 1, object(), "target", scope="global")

    watches.replace([DataBreakpoint.prepare(data_id, "", "")], lambda _: frame)
    engine.on_data_breakpoints_changed((), globals_changed=True)

    assert len(snapshot_calls) == 1
    assert local.get(id(writer_code), 0) & events.INSTRUCTION
    assert not (local.get(id(other_code), 0) & events.INSTRUCTION)
    assert not (local.get(id(internal_code), 0) & events.INSTRUCTION)
    assert masks[-1] & (events.PY_START | events.PY_RESUME | events.PY_THROW)
    assert not (masks[-1] & events.INSTRUCTION)

    # Unrelated refreshes must not re-snapshot while coverage is valid.
    engine.on_execution_state_changed()
    assert len(snapshot_calls) == 1
    assert not (masks[-1] & events.INSTRUCTION)

    # Clearing disarms writer_code and drops entry/resume/throw events.
    watches.replace([], lambda _: frame)
    engine.on_data_breakpoints_changed((), globals_changed=True)
    assert not (local.get(id(writer_code), 0) & events.INSTRUCTION)
    assert not (
        masks[-1]
        & (events.PY_START | events.PY_RESUME | events.PY_THROW | events.INSTRUCTION)
    )

    # Re-enabling the same global name after clearing must re-snapshot and re-arm.
    watches.replace([DataBreakpoint.prepare(data_id, "", "")], lambda _: frame)
    engine.on_data_breakpoints_changed((), globals_changed=True)
    assert len(snapshot_calls) == 2
    assert local.get(id(writer_code), 0) & events.INSTRUCTION
    assert not (masks[-1] & events.INSTRUCTION)


def test_free_threaded_global_data_snapshot_failure_keeps_fallback_without_retry(
    monkeypatch, free_threaded_monitor
):
    from debugpy.server.tracing.data_breakpoints import DataBreakpoint

    engine, _, _, masks, _, monitoring_engine = free_threaded_monitor
    events = sys.monitoring.events
    calls = []

    def fail_snapshot():
        calls.append(True)
        raise MemoryError("snapshot OOM")

    monkeypatch.setattr(monitoring_engine, "_snapshot_live_code", fail_snapshot)

    ns = {"target": 0, "_capture": lambda: sys._getframe(1)}
    exec("_frame = _capture()\n", ns)
    frame = ns["_frame"]
    watches = engine._tracer._data_breakpoints
    data_id = watches.discover(frame, 1, 1, object(), "target", scope="global")
    watches.replace([DataBreakpoint.prepare(data_id, "", "")], lambda _: frame)
    engine.on_data_breakpoints_changed((), globals_changed=True)

    assert calls == [True]
    assert masks[-1] & events.INSTRUCTION
    engine.on_execution_state_changed()
    engine.on_execution_state_changed()
    assert calls == [True]
    assert masks[-1] & events.INSTRUCTION


def test_free_threaded_stale_global_data_snapshot_cannot_clobber_newer_watch(
    monkeypatch, free_threaded_monitor, tmp_path
):
    from debugpy.server.tracing.data_breakpoints import DataBreakpoint

    engine, _, _, masks, local, monitoring_engine = free_threaded_monitor
    events = sys.monitoring.events
    captured, release = threading.Event(), threading.Event()
    old_done, new_done = threading.Event(), threading.Event()
    errors = []

    def make_fn_code(name, var):
        path = tmp_path / f"{name}.py"
        src = f"def {name}():\n    global {var}\n    {var} = 1\n"
        path.write_text(src, encoding="utf-8")
        mod = compile(src, str(path.resolve()), "exec")
        return next(c for c in mod.co_consts if getattr(c, "co_name", "") == name)

    code_a = make_fn_code("write_a", "alpha")
    code_b = make_fn_code("write_b", "beta")

    def snapshot():
        assert masks[-1] & events.INSTRUCTION
        if not captured.is_set():
            captured.set()
            assert release.wait(10)
            old_done.set()
            return [code_a, code_b]
        new_done.set()
        return [code_a, code_b]

    monkeypatch.setattr(monitoring_engine, "_snapshot_live_code", snapshot)

    ns = {"alpha": 0, "beta": 0, "_capture": lambda: sys._getframe(1)}
    exec("_frame = _capture()\n", ns)
    frame = ns["_frame"]
    watches = engine._tracer._data_breakpoints
    id_a = watches.discover(frame, 1, 1, object(), "alpha", scope="global")
    id_b = watches.discover(frame, 1, 1, object(), "beta", scope="global")

    def install_alpha():
        try:
            with _state._cvar:
                watches.replace([DataBreakpoint.prepare(id_a, "", "")], lambda _: frame)
            engine.on_data_breakpoints_changed((), globals_changed=True)
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=install_alpha, daemon=True)
    worker.start()
    try:
        assert captured.wait(10)
        with _state._cvar:
            watches.replace([DataBreakpoint.prepare(id_b, "", "")], lambda _: frame)
        engine.on_data_breakpoints_changed((), globals_changed=True)
        assert new_done.is_set()
        assert not (masks[-1] & events.INSTRUCTION)
        assert local.get(id(code_b), 0) & events.INSTRUCTION
        assert not (local.get(id(code_a), 0) & events.INSTRUCTION)
        applied = len(masks)
    finally:
        release.set()
        worker.join(10)

    assert old_done.is_set() and not worker.is_alive()
    assert not errors
    assert len(masks) == applied
    assert not (local.get(id(code_a), 0) & events.INSTRUCTION)
    assert local.get(id(code_b), 0) & events.INSTRUCTION


def test_gil_global_data_watch_arms_active_frames_and_restarts_without_global_instruction(
    monkeypatch, tmp_path
):
    from debugpy.server.tracing.data_breakpoints import DataBreakpoint

    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: True)
    tracer = type(global_tracer)()
    tracer._started = True
    engine = tracer._engine
    engine._live_code_supported = False
    engine._installed = True

    events = sys.monitoring.events
    masks = [0]
    local = {}
    restarts = []
    monkeypatch.setattr(sys.monitoring, "get_events", lambda _: masks[-1])
    monkeypatch.setattr(sys.monitoring, "set_events", lambda _, v: masks.append(v))
    monkeypatch.setattr(
        sys.monitoring, "get_local_events", lambda _, c: local.get(id(c), 0)
    )
    monkeypatch.setattr(
        sys.monitoring, "set_local_events", lambda _, c, m: local.__setitem__(id(c), m)
    )
    monkeypatch.setattr(sys.monitoring, "restart_events", lambda: restarts.append(True))

    path = tmp_path / "active_writer.py"
    src = "target = 0\ndef active():\n    global target\n    f = _capture()\n    target = 1\n    return f\n"
    path.write_text(src, encoding="utf-8")
    ns = {"_capture": lambda: sys._getframe(1)}
    exec(compile(src, str(path.resolve()), "exec"), ns)
    active_frame = ns["active"]()
    monkeypatch.setattr(sys, "_current_frames", lambda: {1: active_frame})

    watches = tracer._data_breakpoints
    data_id = watches.discover(active_frame, 1, 1, object(), "target", scope="global")
    refresh_before = tracer._event_refresh_token
    watches.replace([DataBreakpoint.prepare(data_id, "", "")], lambda _: active_frame)
    engine.on_data_breakpoints_changed((), globals_changed=True)

    assert masks[-1] & (events.PY_START | events.PY_RESUME | events.PY_THROW)
    assert not (masks[-1] & events.INSTRUCTION)
    assert local.get(id(active_frame.f_code), 0) & events.INSTRUCTION
    assert restarts == [True]
    assert tracer._event_refresh_token is not refresh_before


def test_stop_entry_lines_omits_global_line_when_all_user_threads_suspended(
    monkeypatch,
):
    from debugpy.server.tracing.frames import Thread

    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: True)
    tracer = type(global_tracer)()
    tracer._started = True
    engine = tracer._engine
    engine._installed = True

    events = sys.monitoring.events
    masks = [0]
    local = {}
    monkeypatch.setattr(sys.monitoring, "get_events", lambda _: masks[-1])
    monkeypatch.setattr(sys.monitoring, "set_events", lambda _, v: masks.append(v))
    monkeypatch.setattr(
        sys.monitoring, "get_local_events", lambda _, c: local.get(id(c), 0)
    )
    monkeypatch.setattr(
        sys.monitoring, "set_local_events", lambda _, c, m: local.__setitem__(id(c), m)
    )
    monkeypatch.setattr(sys.monitoring, "restart_events", lambda: None)

    class _FakeThread:
        def __init__(self, python_thread):
            self.python_thread = python_thread
            self.is_suspended = True
            self.step = None

    suspended_py = SimpleNamespace(ident=101, is_debugpy_thread=False)
    debugpy_py = SimpleNamespace(ident=202, is_debugpy_thread=True)
    peer_py = SimpleNamespace(ident=303, is_debugpy_thread=False)
    suspended_thread = _FakeThread(suspended_py)
    monkeypatch.setattr(Thread, "_all", {1: suspended_thread})
    monkeypatch.setattr(tracer, "_has_active_stop", lambda: True)
    tracer._suspended_thread_tokens[suspended_thread] = object()

    # Only the suspended user thread and a debugpy thread are active: omit global LINE.
    monkeypatch.setattr(sys, "_current_frames", lambda: {101: object(), 202: object()})
    monkeypatch.setattr(
        threading, "_active", {101: suspended_py, 202: debugpy_py}
    )
    engine.on_execution_state_changed()
    assert engine.uses_stop_entry_lines() is True
    assert not (masks[-1] & events.LINE)
    assert masks[-1] & (events.PY_START | events.PY_RESUME | events.PY_THROW)

    # Bulk/regular refresh does not arm local LINE on idle code while stopped,
    # while a code object entered during the stop gets local LINE on demand.
    idle_code = compile("y = 1\n", "stop_idle_test.py", "exec")
    engine.enable_code_tracing(idle_code)
    assert not (local.get(id(idle_code), 0) & events.LINE)

    entered_code = compile("x = 1\n", "stop_entry_test.py", "exec")
    engine.enable_stop_entry_code_tracing(entered_code)
    assert local.get(id(entered_code), 0) & events.LINE

    # An unsuspended non-debugpy peer requires global LINE instead of stop_entry_lines,
    # and clears local stop-entry LINE from previously entered code.
    monkeypatch.setattr(
        sys, "_current_frames", lambda: {101: object(), 202: object(), 303: object()}
    )
    monkeypatch.setattr(
        threading, "_active", {101: suspended_py, 202: debugpy_py, 303: peer_py}
    )
    engine.on_execution_state_changed()
    assert engine.uses_stop_entry_lines() is False
    assert masks[-1] & events.LINE
    assert not (local.get(id(entered_code), 0) & events.LINE)


def test_enable_frames_tracing_deduplicates_recursive_code(monkeypatch):
    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    tracer = type(global_tracer)()
    tracer._started = True
    tracer._steps[1] = SimpleNamespace(granularity="line")
    engine = tracer._engine
    engine._installed = True

    events = sys.monitoring.events
    local = {}
    set_calls = []
    monkeypatch.setattr(sys.monitoring, "get_events", lambda _: 0)
    monkeypatch.setattr(
        sys.monitoring, "get_local_events", lambda _, c: local.get(id(c), 0)
    )

    def set_local(_, code, mask):
        set_calls.append(code)
        local[id(code)] = mask

    monkeypatch.setattr(sys.monitoring, "set_local_events", set_local)

    code_a = compile("a = 1\n", "rec_a.py", "exec")
    code_b = compile("b = 2\n", "rec_b.py", "exec")
    frames = [SimpleNamespace(f_code=code_a) for _ in range(25)] + [
        SimpleNamespace(f_code=code_b)
    ]

    engine.enable_frames_tracing(frames)

    assert set_calls == [code_a, code_b]
    assert local[id(code_a)] & (events.LINE | events.PY_RETURN | events.PY_YIELD)
    assert local[id(code_b)] & (events.LINE | events.PY_RETURN | events.PY_YIELD)


def test_stop_entry_lines_bypasses_entry_skip_and_disable(monkeypatch, tmp_path):
    from debugpy.server.tracing.frames import Thread

    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: True)
    tracer = type(global_tracer)()
    tracer._started = True
    engine = tracer._engine
    engine._installed = True

    events = sys.monitoring.events
    masks = [0]
    local = {}
    monkeypatch.setattr(sys.monitoring, "get_events", lambda _: masks[-1])
    monkeypatch.setattr(sys.monitoring, "set_events", lambda _, v: masks.append(v))
    monkeypatch.setattr(
        sys.monitoring, "get_local_events", lambda _, c: local.get(id(c), 0)
    )
    monkeypatch.setattr(
        sys.monitoring, "set_local_events", lambda _, c, m: local.__setitem__(id(c), m)
    )
    monkeypatch.setattr(sys.monitoring, "restart_events", lambda: None)

    class _FakeThread:
        def __init__(self, python_thread):
            self.python_thread = python_thread
            self.is_suspended = True
            self.step = None

    suspended_py = SimpleNamespace(ident=101, is_debugpy_thread=False)
    suspended_thread = _FakeThread(suspended_py)
    monkeypatch.setattr(Thread, "_all", {1: suspended_thread})
    monkeypatch.setattr(sys, "_current_frames", lambda: {101: object()})
    monkeypatch.setattr(threading, "_active", {101: suspended_py})

    def make_code(name: str, body: str):
        path = tmp_path / name
        path.write_text(body, encoding="utf-8")
        return compile(body, str(path.resolve()), "exec")

    cached_code = make_code("stop_skip_cached.py", "a = 1\n")
    selective_code = make_code("stop_skip_selective.py", "b = 1\n")
    start_code = make_code("stop_skip_start.py", "c = 1\n")
    resume_code = make_code("stop_skip_resume.py", "d = 1\n")

    # Populate _entry_skip before a stop activates (via PY_THROW and selective entry).
    tracer._trace_py_throw(cached_code, 0, ValueError())
    assert id(cached_code) in tracer._entry_skip[2]
    assert tracer._can_fast_skip_entry(cached_code)

    trace_start, trace_resume, trace_throw = tracer._make_selective_entry_callbacks(
        engine._arm_code_on_entry
    )
    trace_start(selective_code, 0)
    assert id(selective_code) in tracer._entry_skip[2]

    # Activate stop_entry_lines without changing _code_info_cache or data breakpoints.
    monkeypatch.setattr(tracer, "_has_active_stop", lambda: True)
    tracer._suspended_thread_tokens[suspended_thread] = object()
    engine.on_execution_state_changed()
    assert engine.uses_stop_entry_lines() is True

    # Cached code must not fast-skip on PY_THROW or selective entry callbacks.
    assert not tracer._can_fast_skip_entry(cached_code)
    tracer._trace_py_throw(cached_code, 0, ValueError())
    assert local.get(id(cached_code), 0) & events.LINE

    for cb, args in (
        (trace_start, (selective_code, 0)),
        (trace_resume, (selective_code, 0)),
        (trace_throw, (selective_code, 0, ValueError())),
    ):
        local.pop(id(selective_code), None)
        cb(*args)
        assert local.get(id(selective_code), 0) & events.LINE

    # PY_START and PY_RESUME must not return DISABLE and must arm local LINE.
    assert tracer._trace_py_start(start_code, 0) is not sys.monitoring.DISABLE
    assert local.get(id(start_code), 0) & events.LINE
    assert id(start_code) not in tracer._entry_skip[2]

    assert tracer._trace_py_resume(resume_code, 0) is not sys.monitoring.DISABLE
    assert local.get(id(resume_code), 0) & events.LINE
    assert id(resume_code) not in tracer._entry_skip[2]


@pytest.mark.parametrize("kind", ["start", "resume", "throw"])
def test_selective_entry_fast_skips_unrelated_code_and_invalidates(
    monkeypatch, free_threaded_monitor, tmp_path, kind
):
    from debugpy.server.tracing import Source, StepOver, Thread
    from debugpy.server.tracing.data_breakpoints import DataBreakpoint

    engine, source, covered_code, _, local, monitoring_engine = free_threaded_monitor
    tracer = engine._tracer
    events = sys.monitoring.events
    monkeypatch.setattr(monitoring_engine, "_snapshot_live_code", lambda: [])

    Breakpoint(1, source, 3)

    writer_path = tmp_path / "writer.py"
    writer_src = "def writer():\n    global target\n    target = 1\n"
    writer_path.write_text(writer_src, encoding="utf-8")
    writer_mod = compile(writer_src, str(writer_path.resolve()), "exec")
    writer_code = next(
        c for c in writer_mod.co_consts if getattr(c, "co_name", "") == "writer"
    )
    other_path = tmp_path / "other.py"
    other_src = "def other():\n    return 1\n"
    other_path.write_text(other_src, encoding="utf-8")
    other_mod = compile(other_src, str(other_path.resolve()), "exec")
    other_code = next(
        c for c in other_mod.co_consts if getattr(c, "co_name", "") == "other"
    )
    volatile_code = compile("x = 1\n", "relative_entry.py", "exec")

    trace_start, trace_resume, trace_throw = tracer._make_selective_entry_callbacks(
        engine._arm_code_on_entry
    )
    callback, extra = {
        "start": (trace_start, ()),
        "resume": (trace_resume, ()),
        "throw": (trace_throw, (ValueError(),)),
    }[kind]

    # First call populates the generation-validated skip entry without arming.
    assert callback(writer_code, 0, *extra) is None
    assert callback(other_code, 0, *extra) is None
    assert not (local.get(id(writer_code), 0) & (events.LINE | events.INSTRUCTION))

    # Subsequent calls exit before thread/hidden checks or code classification.
    with monkeypatch.context() as mp:
        mp.setattr(
            tracer,
            "_skip_monitoring_event",
            lambda code: pytest.fail("Fast exit should skip thread checks"),
        )
        mp.setattr(
            tracer,
            "_code_tracing_info",
            lambda code: pytest.fail("Fast exit should skip code classification"),
        )
        assert callback(writer_code, 0, *extra) is None
        assert callback(other_code, 0, *extra) is None

    # Volatile filenames are never placed in the fast-skip table.
    assert callback(volatile_code, 0, *extra) is None
    assert id(volatile_code) not in tracer._entry_skip[2]
    assert engine._volatile_code

    # Active stepping bypasses the fast exit and arms on entry.
    thread = Thread(threading.current_thread())
    tracer._steps[thread] = StepOver()
    try:
        assert callback(writer_code, 0, *extra) is None
        assert local.get(id(writer_code), 0) & events.LINE
    finally:
        tracer._steps.clear()
        local.pop(id(writer_code), None)

    # Once stepping ends, fast skip resumes without re-classification.
    with monkeypatch.context() as mp:
        mp.setattr(
            tracer,
            "_skip_monitoring_event",
            lambda code: pytest.fail("Fast exit should resume after stepping"),
        )
        assert callback(writer_code, 0, *extra) is None

    # Global data watch invalidates via DataBreakpoints._index; unrelated code
    # still fast-skips under the new generation while matching code arms.
    ns = {"target": 0, "_capture": lambda: sys._getframe(1)}
    exec("_frame = _capture()\n", ns)
    frame = ns["_frame"]
    watches = tracer._data_breakpoints
    data_id = watches.discover(frame, 1, 1, object(), "target", scope="global")
    watches.replace([DataBreakpoint.prepare(data_id, "", "")], lambda _: frame)

    assert callback(writer_code, 0, *extra) is None
    assert local.get(id(writer_code), 0) & events.INSTRUCTION
    assert not tracer._can_fast_skip_entry(writer_code)

    assert callback(other_code, 0, *extra) is None
    assert not (local.get(id(other_code), 0) & events.INSTRUCTION)
    assert id(writer_code) not in tracer._entry_skip[2]
    with monkeypatch.context() as mp:
        mp.setattr(
            tracer,
            "_skip_monitoring_event",
            lambda code: pytest.fail(
                "Unrelated code should fast-skip under data watch"
            ),
        )
        assert callback(other_code, 0, *extra) is None

    # Clearing data watches and adding a line breakpoint invalidates skip cache.
    watches.replace([], lambda _: frame)
    local.clear()
    Breakpoint(2, Source(str(writer_path.resolve())), 3)
    assert callback(writer_code, 0, *extra) is None
    assert local.get(id(writer_code), 0) & events.LINE
    assert not tracer._can_fast_skip_entry(writer_code)


def test_selective_entry_function_breakpoint_receives_user_frame(monkeypatch, tmp_path):
    from debugpy.server.tracing import FunctionBreakpoint, breakpoints

    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: False)
    monkeypatch.setattr(FunctionBreakpoint, "_all", {})
    monkeypatch.setattr(FunctionBreakpoint, "_by_name", defaultdict(list))
    tracer = type(global_tracer)()
    monkeypatch.setattr(
        breakpoints, "_invalidate_breakpoint_bindings", tracer._invalidate_code_info
    )
    monkeypatch.setattr(
        breakpoints, "_on_breakpoints_changed", tracer._invalidate_code_info
    )

    target_path = tmp_path / "fn_target.py"
    target_src = "def target_fn():\n    return 123\n"
    target_path.write_text(target_src, encoding="utf-8")
    ns = {}
    exec(compile(target_src, str(target_path.resolve()), "exec"), ns)
    target_fn = ns["target_fn"]
    target_code = target_fn.__code__

    trace_start, _, _ = tracer._make_selective_entry_callbacks(lambda code, info: None)
    observed = []
    monkeypatch.setattr(
        tracer,
        "_check_function_breakpoints",
        lambda frame, bps: observed.append((frame.f_code, tuple(bps))),
    )

    # Warm _entry_skip before installing the function breakpoint.
    assert trace_start(target_code, 0) is None
    assert id(target_code) in tracer._entry_skip[2]

    bp = FunctionBreakpoint(1, "target_fn")
    assert id(target_code) not in tracer._entry_skip[2]

    tool = sys.monitoring.PROFILER_ID
    sys.monitoring.use_tool_id(tool, "debugpy-fn-bp-frame-test")
    try:
        for callback in (trace_start, tracer._trace_py_start):
            observed.clear()
            sys.monitoring.register_callback(
                tool, sys.monitoring.events.PY_START, callback
            )
            sys.monitoring.set_local_events(
                tool, target_code, sys.monitoring.events.PY_START
            )
            assert target_fn() == 123
            assert observed == [(target_code, (bp,))]

        observed.clear()
        sys.monitoring.register_callback(
            tool, sys.monitoring.events.PY_START, trace_start
        )
        FunctionBreakpoint.clear()
        assert target_fn() == 123
        assert observed == []
        assert id(target_code) in tracer._entry_skip[2]
    finally:
        sys.monitoring.set_local_events(tool, target_code, 0)
        sys.monitoring.register_callback(tool, sys.monitoring.events.PY_START, None)
        sys.monitoring.free_tool_id(tool)


def test_selective_entry_concurrent_invalidation_stress(
    monkeypatch, free_threaded_monitor, tmp_path
):
    from debugpy.server.tracing import FunctionBreakpoint, Source
    from debugpy.server.tracing.data_breakpoints import DataBreakpoint

    engine, _, _, _, local, monitoring_engine = free_threaded_monitor
    tracer = engine._tracer
    events = sys.monitoring.events
    monkeypatch.setattr(monitoring_engine, "_snapshot_live_code", lambda: [])
    monkeypatch.setattr(FunctionBreakpoint, "_all", {})
    monkeypatch.setattr(FunctionBreakpoint, "_by_name", defaultdict(list))

    target_path = tmp_path / "concurrent_target.py"
    target_src = (
        "def hot_target():\n"
        "    global watched_val\n"
        "    watched_val = 1\n"
        "    return watched_val\n"
    )
    target_path.write_text(target_src, encoding="utf-8")
    target_source = Source(str(target_path.resolve()))
    mod = compile(target_src, target_source.path, "exec")
    target_code = next(
        c for c in mod.co_consts if getattr(c, "co_name", "") == "hot_target"
    )

    trace_start, trace_resume, trace_throw = tracer._make_selective_entry_callbacks(
        engine._arm_code_on_entry
    )
    fn_hits = []
    monkeypatch.setattr(
        tracer,
        "_check_function_breakpoints",
        lambda frame, bps: fn_hits.append(len(bps)),
    )

    stop = threading.Event()
    errors = []

    def reader():
        try:
            while not stop.is_set():
                trace_start(target_code, 0)
                trace_resume(target_code, 0)
                trace_throw(target_code, 0, ValueError())
        except BaseException as exc:
            errors.append(exc)

    ns = {"watched_val": 0, "_capture": lambda: sys._getframe(1)}
    exec("_frame = _capture()\n", ns)
    frame = ns["_frame"]
    watches = tracer._data_breakpoints
    data_id = watches.discover(frame, 1, 1, object(), "watched_val", scope="global")

    workers = [threading.Thread(target=reader, daemon=True) for _ in range(2)]
    for worker in workers:
        worker.start()
    try:
        for i in range(40):
            # Toggle line breakpoint and confirm entry re-arms after invalidation.
            Breakpoint.replace(
                target_source, [Breakpoint(100 + i, target_source, 3, register=False)]
            )
            local.pop(id(target_code), None)
            trace_start(target_code, 0)
            assert local.get(id(target_code), 0) & events.LINE
            Breakpoint.replace(target_source, [])

            # Toggle function breakpoint and confirm entry stops skipping.
            fn_hits.clear()
            FunctionBreakpoint(200 + i, "hot_target")
            trace_start(target_code, 0)
            assert fn_hits
            FunctionBreakpoint.clear()

            # Toggle global data watch and confirm entry arms INSTRUCTION.
            watches.replace([DataBreakpoint.prepare(data_id, "", "")], lambda _: frame)
            local.pop(id(target_code), None)
            trace_start(target_code, 0)
            assert local.get(id(target_code), 0) & events.INSTRUCTION
            watches.replace([], lambda _: frame)
    finally:
        stop.set()
        for worker in workers:
            worker.join(10)

    assert not errors


def test_conditional_and_logpoint_breakpoints_preserve_selective_line_tracing(
    monkeypatch, free_threaded_monitor
):
    from debugpy.server.tracing import Condition, LogMessage

    engine, source, code, masks, local, monitoring_engine = free_threaded_monitor
    cond = Condition(1, "False")
    log_msg = LogMessage(2, "hit {1}")
    assert cond._code.co_filename == "<breakpoint-1-condition>"
    assert log_msg._code.co_filename == "<breakpoint-2-logMessage>"

    monkeypatch.setattr(
        monitoring_engine,
        "_snapshot_live_code",
        lambda: [code, cond._code, log_msg._code],
    )
    Breakpoint.replace(
        source,
        [
            Breakpoint(1, source, 3, condition=cond, register=False),
            Breakpoint(2, source, 3, log_message=log_msg, register=False),
        ],
    )
    lines = sys.monitoring.events.LINE
    assert not (masks[-1] & lines)
    assert local[id(code)] & lines


def test_windows_live_discovery_fast_path_preserves_fallbacks(monkeypatch, tmp_path):
    import os

    from debugpy.server.tracing import monitoring_engine

    if os.name != "nt":
        pytest.skip("Windows-specific canonical-parent + lstat fast path")

    real_dir = tmp_path / "pkg"
    real_dir.mkdir()
    file_a = real_dir / "a.py"
    file_b = real_dir / "b.py"
    bp_file = real_dir / "bp.py"
    short_like = real_dir / "foo~1.py"
    for f in (file_a, file_b, bp_file, short_like):
        f.write_text("x = 1\n", encoding="utf-8")

    resolved_dir = real_dir.resolve()
    resolved_a = str(file_a.resolve())
    resolved_b = str(file_b.resolve())
    resolved_bp = str(bp_file.resolve())
    resolved_short = str(short_like.resolve())

    bp_normcases = frozenset({os.path.normcase(resolved_bp)})
    resolved_dirs = {}
    dir_resolves = []
    real_resolve = Path.resolve

    def tracked_resolve(self, *args, **kwargs):
        dir_resolves.append(str(self))
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", tracked_resolve)

    # Canonical sibling files outside active breakpoints pass and resolve their
    # parent directory only once.
    assert monitoring_engine._is_fixed_non_breakpoint_windows_path(
        resolved_a, bp_normcases, resolved_dirs
    )
    assert monitoring_engine._is_fixed_non_breakpoint_windows_path(
        resolved_b, bp_normcases, resolved_dirs
    )
    assert len(dir_resolves) == 1

    # Active breakpoint file (including differing case) must fall back to Source().
    assert not monitoring_engine._is_fixed_non_breakpoint_windows_path(
        resolved_bp.upper(), bp_normcases, resolved_dirs
    )
    # 8.3-like name, relative path, non-normalized path, missing file, UNC path,
    # and trailing-dot spelling must all fall back to Source().
    for candidate in (
        resolved_short,
        "relative.py",
        str(resolved_dir) + "\\..\\pkg\\a.py",
        str(resolved_dir / "missing.py"),
        "\\\\server\\share\\mod.py",
        str(resolved_dir) + "\\a.py.",
    ):
        assert not monitoring_engine._is_fixed_non_breakpoint_windows_path(
            candidate, bp_normcases, resolved_dirs
        )

    # A reparse-point leaf (symlink/junction/cloud placeholder) must fall back.
    real_lstat = os.lstat

    def reparse_lstat(path):
        info = real_lstat(path)
        return SimpleNamespace(st_mode=info.st_mode, st_reparse_tag=0xA000000C)

    monkeypatch.setattr(os, "lstat", reparse_lstat)
    assert not monitoring_engine._is_fixed_non_breakpoint_windows_path(
        resolved_a, bp_normcases, resolved_dirs
    )

    # Non-canonical parent (e.g. symlink/junction/subst dir) must fall back.
    alias_dir = tmp_path / "alias_dir"
    alias_dir.mkdir()
    alias_file = alias_dir / "mod.py"
    alias_file.write_text("x = 1\n", encoding="utf-8")
    resolved_alias_dir_normcase = os.path.normcase(str(real_resolve(alias_dir)))
    resolved_alias_file = str(real_resolve(alias_file))
    monkeypatch.setattr(os, "lstat", real_lstat)
    monkeypatch.setattr(
        Path,
        "resolve",
        lambda self, *args, **kwargs: (
            resolved_dir
            if os.path.normcase(str(self)) == resolved_alias_dir_normcase
            else real_resolve(self, *args, **kwargs)
        ),
    )
    assert not monitoring_engine._is_fixed_non_breakpoint_windows_path(
        resolved_alias_file, bp_normcases, {}
    )


def test_native_snapshot_codes_by_filename_groups_live_codes():
    from debugpy.server.tracing import monitoring_engine

    if not monitoring_engine._LIVE_CODE_SUPPORTED:
        pytest.skip("Requires free-threaded native _live_code extension")

    from debugpy.server.tracing import _live_code

    code = compile("value = 1\n", "<snapshot-grouping-test>", "exec")
    grouped = _live_code.snapshot_codes_by_filename()
    assert isinstance(grouped, dict)
    assert "<snapshot-grouping-test>" in grouped
    assert code in grouped["<snapshot-grouping-test>"]
    for filename, codes in grouped.items():
        assert codes
        assert all(c.co_filename == filename for c in codes)


def test_step_transitions_refresh_only_stepped_codes_not_cold_breakpoints(
    monkeypatch, tmp_path
):
    from debugpy.server.tracing import Source

    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: True)
    Breakpoint.clear()
    try:
        tracer = type(global_tracer)()
        tracer._started = True
        engine = tracer._engine
        engine._installed = True

        events = sys.monitoring.events
        masks = [0]
        local = {}
        set_calls = []
        monkeypatch.setattr(sys.monitoring, "get_events", lambda _: masks[-1])
        monkeypatch.setattr(sys.monitoring, "set_events", lambda _, v: masks.append(v))
        monkeypatch.setattr(
            sys.monitoring, "get_local_events", lambda _, c: local.get(id(c), 0)
        )

        def set_local(_, code, mask):
            set_calls.append((code, mask))
            local[id(code)] = mask

        monkeypatch.setattr(sys.monitoring, "set_local_events", set_local)
        monkeypatch.setattr(sys.monitoring, "restart_events", lambda: None)

        def make_code(name: str):
            path = tmp_path / name
            src = "x = 1\ny = 2\n"
            path.write_text(src, encoding="utf-8")
            return Source(str(path.resolve())), compile(
                src, str(path.resolve()), "exec"
            )

        cold_src, cold_code = make_code("cold_bp.py")
        hot_src, hot_bp_code = make_code("hot_bp.py")
        _, hot_plain_code = make_code("hot_plain.py")
        Breakpoint(1, cold_src, 1)
        Breakpoint(2, hot_src, 1)
        tracer._invalidate_code_info()
        engine.on_breakpoints_changed()

        engine.enable_code_tracing(cold_code)
        assert local[id(cold_code)] == events.LINE
        set_calls.clear()

        # Starting a step must not sweep cold breakpointed code objects.
        tracer._steps[1] = SimpleNamespace(granularity="line")
        engine.on_execution_state_changed()
        assert all(code is not cold_code for code, _ in set_calls)

        # Codes touched while stepping record _step_code_ids and arm return/yield.
        engine.enable_code_tracing(hot_bp_code)
        engine.enable_code_tracing(hot_plain_code)
        step_mask = events.LINE | events.PY_RETURN | events.PY_YIELD
        assert local[id(hot_bp_code)] == step_mask
        assert local[id(hot_plain_code)] == step_mask
        assert engine._step_code_ids == {id(hot_bp_code), id(hot_plain_code)}
        set_calls.clear()

        # Ending the step refreshes only _step_code_ids, leaving cold_code untouched.
        tracer._steps.clear()
        engine.on_execution_state_changed()
        assert all(code is not cold_code for code, _ in set_calls)
        assert local[id(cold_code)] == events.LINE
        assert local[id(hot_bp_code)] == events.LINE
        assert local[id(hot_plain_code)] == 0
        assert id(hot_plain_code) not in engine._codes
        assert not engine._step_code_ids

        # A step that arms code and clears before _applied_demand observes it still disarms.
        set_calls.clear()
        tracer._steps[1] = SimpleNamespace(granularity="line")
        engine.enable_code_tracing(hot_plain_code)
        assert local[id(hot_plain_code)] == step_mask
        tracer._steps.clear()
        set_calls.clear()
        engine.on_execution_state_changed()
        assert all(code is not cold_code for code, _ in set_calls)
        assert local[id(hot_plain_code)] == 0
        assert id(hot_plain_code) not in engine._codes
        assert not engine._step_code_ids
    finally:
        Breakpoint.clear()


def test_native_set_code_watcher_tracks_code_creation_and_clear():
    import marshal
    import types

    from debugpy.server.tracing import monitoring_engine

    if not monitoring_engine._LIVE_CODE_SUPPORTED:
        pytest.skip("Requires free-threaded native _live_code extension")

    from debugpy.server.tracing import _live_code

    seen = []

    def on_created(code):
        seen.append(code)
        if code.co_filename == "<watcher-reentrant-trigger>":
            compile("nested = 1\n", "<watcher-reentrant-inner>", "exec")

    assert _live_code.set_code_watcher(on_created) is True
    try:
        compiled = compile("def fn():\n    return 1\n", "<watcher-compile>", "exec")
        fn_code = next(c for c in compiled.co_consts if isinstance(c, types.CodeType))
        unmarshalled = marshal.loads(marshal.dumps(compiled))
        replaced = fn_code.replace(co_name="fn_replaced")
        constructed = types.CodeType(
            fn_code.co_argcount,
            fn_code.co_posonlyargcount,
            fn_code.co_kwonlyargcount,
            fn_code.co_nlocals,
            fn_code.co_stacksize,
            fn_code.co_flags,
            fn_code.co_code,
            fn_code.co_consts,
            fn_code.co_names,
            fn_code.co_varnames,
            fn_code.co_filename,
            "fn_constructed",
            fn_code.co_qualname,
            fn_code.co_firstlineno,
            fn_code.co_linetable,
            fn_code.co_exceptiontable,
            fn_code.co_freevars,
            fn_code.co_cellvars,
        )
        trigger = compile("x = 1\n", "<watcher-reentrant-trigger>", "exec")
    finally:
        assert _live_code.set_code_watcher(None) is False

    after_clear = compile("y = 2\n", "<watcher-after-clear>", "exec")
    for expected in (compiled, fn_code, unmarshalled, replaced, constructed, trigger):
        assert expected in seen
    assert not any(c.co_filename == "<watcher-reentrant-inner>" for c in seen)
    assert after_clear not in seen


def test_code_watcher_omits_global_entry_events_and_arms_created_code(
    monkeypatch, free_threaded_monitor, tmp_path
):
    from debugpy.server.tracing.data_breakpoints import DataBreakpoint

    engine, source, code, masks, local, monitoring_engine = free_threaded_monitor
    tracer = engine._tracer
    events = sys.monitoring.events
    engine._code_watcher_active = True
    monkeypatch.setattr(
        monitoring_engine,
        "_snapshot_live_code_by_filename",
        lambda: {code.co_filename: [code]},
    )

    Breakpoint.replace(source, [Breakpoint(1, source, 3, register=False)])
    assert masks[-1] == 0
    assert local[id(code)] == events.LINE

    # Newly compiled code in the breakpointed file is armed synchronously on creation.
    dynamic_match = compile("\n\nvalue = 99\n", source.path, "exec")
    engine._on_code_created(dynamic_match)
    assert local[id(dynamic_match)] == events.LINE
    assert masks[-1] == 0

    # Canonical sibling code outside active breakpoints stays disarmed with 0 global mask.
    other_path = tmp_path / "unwatched_sibling.py"
    other_path.write_text("value = 0\n", encoding="utf-8")
    other_code = compile("value = 0\n", str(other_path.resolve()), "exec")
    engine._on_code_created(other_code)
    assert id(other_code) not in local
    assert masks[-1] == 0

    # Global data watch alone also keeps global mask at 0 and arms newly created writers.
    Breakpoint.replace(source, [])
    assert masks[-1] == 0
    ns = {"watched_global": 0, "_capture": lambda: sys._getframe(1)}
    exec("_frame = _capture()\n", ns)
    frame = ns["_frame"]
    watches = tracer._data_breakpoints
    data_id = watches.discover(frame, 1, 1, object(), "watched_global", scope="global")
    monkeypatch.setattr(
        monitoring_engine,
        "_snapshot_live_code_by_filename",
        lambda: {},
    )
    watches.replace([DataBreakpoint.prepare(data_id, "", "")], lambda _: frame)
    engine.on_breakpoints_changed()
    assert masks[-1] == 0

    writer_code = compile(
        "global watched_global\nwatched_global = 2\n",
        str(other_path.resolve()),
        "exec",
    )
    engine._on_code_created(writer_code)
    assert local[id(writer_code)] == events.INSTRUCTION
    watches.replace([], lambda _: frame)
    engine.on_breakpoints_changed()

    # Relative/ambiguous dynamically created code enables global fallback before running.
    Breakpoint.replace(source, [Breakpoint(2, source, 3, register=False)])
    assert masks[-1] == 0
    volatile_code = compile("x = 1\n", "relative_dynamic.py", "exec")
    engine._on_code_created(volatile_code)
    assert engine._volatile_code is True
    assert masks[-1] & (
        events.LINE | events.PY_START | events.PY_RESUME | events.PY_THROW
    )

    # Shutdown and inherited-tracing teardown clear the native code watcher.
    watcher_calls = []
    monkeypatch.setattr(
        monitoring_engine,
        "_set_code_watcher",
        lambda cb: watcher_calls.append(cb) or (cb is not None),
    )
    monkeypatch.setattr(sys.monitoring, "register_callback", lambda *args: None)
    monkeypatch.setattr(sys.monitoring, "free_tool_id", lambda _: None)
    engine.shutdown()
    assert engine._code_watcher_active is False
    assert watcher_calls == [None]


def test_selective_entry_skip_two_generation_rotation_promotes_hot_code(
    monkeypatch, free_threaded_monitor, tmp_path
):
    engine, _, _, _, _, _ = free_threaded_monitor
    tracer = engine._tracer
    trace_start, _, _ = tracer._make_selective_entry_callbacks(lambda code, info: None)

    hot_path = tmp_path / "hot_skip.py"
    hot_path.write_text("x = 1\n", encoding="utf-8")
    hot_code = compile("x = 1\n", str(hot_path.resolve()), "exec")
    assert trace_start(hot_code, 0) is None
    assert id(hot_code) in tracer._active_skip_codes

    # Fill generation to 8,192 entries and trigger rotation on entry #8,193.
    skip_info = tracer._code_tracing_info(hot_code)
    fill_codes = [
        compile(f"v = {i}\n", f"<skip-fill-{i}>", "exec") for i in range(8191)
    ]
    for filler in fill_codes:
        tracer._record_entry_skip(
            filler,
            skip_info,
            tracer._code_info_cache,
            tracer._data_breakpoints._index,
        )
    assert len(tracer._entry_skip[2]) == 8192

    overflow = compile("v = 9999\n", "<skip-overflow>", "exec")
    tracer._record_entry_skip(
        overflow,
        skip_info,
        tracer._code_info_cache,
        tracer._data_breakpoints._index,
    )
    assert len(tracer._entry_skip[2]) == 1
    assert id(hot_code) not in tracer._active_skip_codes
    assert id(hot_code) in tracer._prev_entry_skip_codes

    # Re-entering hot_code promotes it from _prev_entry_skip_codes without recomputing info.
    real_info = tracer._code_tracing_info
    monkeypatch.setattr(
        tracer,
        "_code_tracing_info",
        lambda c: (
            pytest.fail("recomputed hot code info") if c is hot_code else real_info(c)
        ),
    )
    assert trace_start(hot_code, 0) is None
    assert id(hot_code) in tracer._active_skip_codes

    # Clearing data breakpoints synchronizes _active_skip_codes immediately.
    tracer._data_breakpoints.clear()
    assert id(hot_code) not in tracer._active_skip_codes


def test_step_scoping_prunes_disarmed_codes_and_skips_unrelated_breakpoints(
    monkeypatch, free_threaded_monitor, tmp_path
):
    engine, source, bp_code, masks, local, monitoring_engine = free_threaded_monitor
    tracer = engine._tracer
    events = sys.monitoring.events
    engine._code_watcher_active = True

    monkeypatch.setattr(
        sys.monitoring,
        "restart_events",
        lambda: pytest.fail("restart_events called on free-threaded engine"),
    )
    writes_by_code = defaultdict(list)

    def tracked_write_local(tool, code, mask):
        assert not _state._cvar._is_owned()
        local[id(code)] = mask
        writes_by_code[id(code)].append(mask)

    monkeypatch.setattr(sys.monitoring, "set_local_events", tracked_write_local)
    monkeypatch.setattr(
        monitoring_engine,
        "_snapshot_live_code_by_filename",
        lambda: {bp_code.co_filename: [bp_code]},
    )

    Breakpoint.replace(source, [Breakpoint(1, source, 3, register=False)])
    assert local[id(bp_code)] == events.LINE
    assert id(bp_code) in engine._codes
    writes_by_code.clear()

    # Starting an instruction step arms step_code without touching unrelated bp_code.
    step_path = tmp_path / "step_target.py"
    step_path.write_text("y = 2\n", encoding="utf-8")
    step_code = compile("y = 2\n", str(step_path.resolve()), "exec")
    thread = Mock()
    tracer._steps[thread] = StepOver(granularity="instruction")
    engine.on_execution_state_changed()
    engine.enable_code_tracing(step_code)

    assert id(step_code) in engine._step_code_ids
    assert local[id(step_code)] == (
        events.LINE | events.INSTRUCTION | events.PY_RETURN | events.PY_YIELD
    )
    assert writes_by_code[id(bp_code)] == []
    assert local[id(bp_code)] == events.LINE

    # Finishing the step disarms and prunes step_code without rewriting bp_code.
    writes_by_code.clear()
    tracer._steps.clear()
    engine.on_execution_state_changed()

    assert not engine._step_code_ids
    assert local[id(step_code)] == 0
    assert id(step_code) not in engine._codes
    assert writes_by_code[id(bp_code)] == []
    assert id(bp_code) in engine._codes

    # Removing breakpoints prunes bp_code from _codes as well.
    Breakpoint.replace(source, [])
    assert local[id(bp_code)] == 0
    assert len(engine._codes) == 0


def test_free_threaded_stop_entry_lines_tracks_peers_without_walking_frames(
    monkeypatch, free_threaded_monitor
):
    from debugpy.server.tracing.frames import Thread

    engine, _, _, masks, _, monitoring_engine = free_threaded_monitor
    tracer = engine._tracer
    events = sys.monitoring.events

    class _FakeThread:
        def __init__(self, python_thread):
            self.python_thread = python_thread
            self.is_suspended = True
            self.step = None

    main_ident = threading.main_thread().ident
    assert main_ident is not None
    suspended_main = SimpleNamespace(ident=main_ident, is_debugpy_thread=False)
    debugpy_py = SimpleNamespace(ident=main_ident + 100, is_debugpy_thread=True)
    peer_py = SimpleNamespace(ident=main_ident + 200, is_debugpy_thread=False)
    limbo_py = SimpleNamespace(ident=None, is_debugpy_thread=False)

    suspended_thread = _FakeThread(suspended_main)
    monkeypatch.setattr(Thread, "_all", {1: suspended_thread})
    monkeypatch.setattr(tracer, "_has_active_stop", lambda: True)
    tracer._suspended_thread_tokens[suspended_thread] = object()

    # Main user thread suspended + 1 debugpy helper thread: omit global LINE without
    # calling sys._current_frames() (free_threaded_monitor fails if called).
    monkeypatch.setattr(
        threading, "_active", {main_ident: suspended_main, debugpy_py.ident: debugpy_py}
    )
    monkeypatch.setattr(threading, "_limbo", {})
    monkeypatch.setattr(monitoring_engine, "_raw_thread_count", lambda: 1)
    engine.on_execution_state_changed()
    assert engine.uses_stop_entry_lines() is True
    assert not (masks[-1] & events.LINE)
    assert masks[-1] & (events.PY_START | events.PY_RESUME | events.PY_THROW)

    # Unsuspended managed user thread in threading._active requires global LINE.
    monkeypatch.setattr(
        threading,
        "_active",
        {
            main_ident: suspended_main,
            debugpy_py.ident: debugpy_py,
            peer_py.ident: peer_py,
        },
    )
    monkeypatch.setattr(monitoring_engine, "_raw_thread_count", lambda: 2)
    engine.on_execution_state_changed()
    assert engine.uses_stop_entry_lines() is False
    assert masks[-1] & events.LINE

    # Starting user thread in threading._limbo requires global LINE.
    monkeypatch.setattr(
        threading, "_active", {main_ident: suspended_main, debugpy_py.ident: debugpy_py}
    )
    monkeypatch.setattr(threading, "_limbo", {object(): limbo_py})
    engine.on_execution_state_changed()
    assert engine.uses_stop_entry_lines() is False
    assert masks[-1] & events.LINE

    # Unaccounted raw _thread.start_new_thread worker (_count() > non-main active)
    # requires global LINE even when threading._active and _limbo look quiescent.
    monkeypatch.setattr(threading, "_limbo", {})
    monkeypatch.setattr(monitoring_engine, "_raw_thread_count", lambda: 2)
    engine.on_execution_state_changed()
    assert engine.uses_stop_entry_lines() is False
    assert masks[-1] & events.LINE

    # Once the raw worker exits (_count() matches debugpy helper only), omit global LINE again.
    monkeypatch.setattr(monitoring_engine, "_raw_thread_count", lambda: 1)
    engine.on_execution_state_changed()
    assert engine.uses_stop_entry_lines() is True
    assert not (masks[-1] & events.LINE)


def test_free_threaded_sample_active_threads_survives_concurrent_churn(
    monkeypatch, free_threaded_monitor
):
    from debugpy.server.tracing.frames import Thread

    engine, _, _, masks, _, _ = free_threaded_monitor
    tracer = engine._tracer
    events = sys.monitoring.events

    class _FakeThread:
        def __init__(self, python_thread):
            self.python_thread = python_thread
            self.is_suspended = True
            self.step = None

    class _ChurningDict(dict):
        def __iter__(self):
            raise RuntimeError("dictionary changed size during iteration")

    main_ident = threading.main_thread().ident
    assert main_ident is not None
    suspended_main = SimpleNamespace(
        ident=main_ident, is_debugpy_thread=False, daemon=False
    )
    suspended_thread = _FakeThread(suspended_main)
    monkeypatch.setattr(Thread, "_all", {1: suspended_thread})
    monkeypatch.setattr(tracer, "_has_active_stop", lambda: True)
    tracer._suspended_thread_tokens[suspended_thread] = object()

    # Custom mapping raising RuntimeError falls back to conservative global LINE.
    monkeypatch.setattr(
        threading, "_active", _ChurningDict({main_ident: suspended_main})
    )
    engine.on_execution_state_changed()
    assert engine.uses_stop_entry_lines() is False
    assert masks[-1] & events.LINE

    # Real dict mutated concurrently while sampling must never raise RuntimeError.
    shared_active = {
        main_ident: suspended_main,
        **{
            main_ident + offset: SimpleNamespace(
                ident=main_ident + offset, is_debugpy_thread=True
            )
            for offset in range(1, 33)
        },
    }
    monkeypatch.setattr(threading, "_active", shared_active)
    stop = threading.Event()

    def _mutator(base: int) -> None:
        ident = base
        entry = SimpleNamespace(ident=ident, is_debugpy_thread=False)
        while not stop.is_set():
            shared_active[ident] = entry
            shared_active.pop(ident, None)
            ident = base if ident >= base + 64 else ident + 1

    workers = [
        threading.Thread(
            target=_mutator, args=(main_ident + 10_000 + i * 100,), daemon=True
        )
        for i in range(4)
    ]
    for worker in workers:
        worker.start()
    try:
        for _ in range(500):
            engine.on_execution_state_changed()
    finally:
        stop.set()
        for worker in workers:
            worker.join(5)


def test_stale_entry_skip_publication_cannot_clobber_invalidation(
    monkeypatch, free_threaded_monitor, tmp_path
):
    from debugpy.server.tracing import Source

    tracer_mod = sys.modules["debugpy.server.tracing.tracer"]
    engine, _, _, _, local, monitoring_engine = free_threaded_monitor
    tracer = engine._tracer
    events = sys.monitoring.events
    monkeypatch.setattr(monitoring_engine, "_snapshot_live_code", lambda: [])

    target_path = tmp_path / "stale_skip_target.py"
    target_src = "def target():\n    x = 1\n    return x\n"
    target_path.write_text(target_src, encoding="utf-8")
    target_source = Source(str(target_path.resolve()))
    mod = compile(target_src, target_source.path, "exec")
    target_code = next(
        c for c in mod.co_consts if getattr(c, "co_name", "") == "target"
    )

    trace_start, _, _ = tracer._make_selective_entry_callbacks(
        engine._arm_code_on_entry
    )

    in_record = threading.Event()
    proceed = threading.Event()
    orig_ref = tracer_mod.ref
    paused = False

    def pause_at_skip_ref(obj, *args):
        nonlocal paused
        result = orig_ref(obj, *args)
        # First ref(target_code) is in _code_tracing_info; second is in _record_entry_skip.
        if threading.current_thread() is worker and obj is target_code:
            if not paused:
                paused = True
            else:
                in_record.set()
                assert proceed.wait(5)
        return result

    monkeypatch.setattr(tracer_mod, "ref", pause_at_skip_ref)

    worker = threading.Thread(target=trace_start, args=(target_code, 0))
    worker.start()
    assert in_record.wait(5)

    Breakpoint.replace(target_source, [Breakpoint(1, target_source, 3, register=False)])
    proceed.set()
    worker.join(5)

    local.pop(id(target_code), None)
    trace_start(target_code, 0)
    assert local.get(id(target_code), 0) & events.LINE
