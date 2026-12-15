# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from collections import defaultdict
from types import SimpleNamespace
import sys

import pytest

from debugpy.server.tracing import breakpoints, pycompat
from debugpy.server.tracing.breakpoints import Breakpoint, Condition, HitCondition, LogMessage
from debugpy.server.tracing.frames import Source
from debugpy.server.tracing.source_positions import column_offsets, resolve_column
from debugpy.server.tracing.stepping import StepIn, StepOut, StepOver
from tests.tests._frames import fake_frame


@pytest.fixture
def isolated_breakpoints(monkeypatch):
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(Breakpoint, "_any_column_bps", False)
    monkeypatch.setattr(breakpoints, "_on_breakpoints_changed", lambda: None)


@pytest.mark.parametrize("step_type", [StepIn, StepOver, StepOut])
def test_instruction_step_depth_and_offsets(step_type):
    origin = fake_frame(lineno=10)
    origin.f_lasti = 2
    step = step_type(origin=origin, origin_line=10, granularity="instruction")
    assert not step.is_complete(origin)
    origin.f_lasti = 4
    assert step.is_complete(origin) == (step_type is not StepOut)
    callee = fake_frame(f_back=origin)
    callee.f_lasti = 2
    assert step.is_complete(callee) == (step_type is StepIn)
    caller = fake_frame()
    caller.f_lasti = 10
    assert step.is_complete(caller)


@pytest.mark.parametrize("granularity", ["line", "statement"])
@pytest.mark.parametrize("step_type", [StepIn, StepOver])
def test_line_and_statement_ignore_same_line_instruction(step_type, granularity):
    origin = fake_frame(lineno=10)
    origin.f_lasti = 2
    step = step_type(origin=origin, origin_line=10, granularity=granularity)
    origin.f_lasti = 4
    assert not step.is_complete(origin)
    origin.f_lineno = 11
    assert step.is_complete(origin)


@pytest.mark.parametrize("step_type", [StepIn, StepOver])
def test_instruction_self_loop_completes_after_origin_callback(step_type):
    origin = fake_frame(lineno=10)
    origin.f_lasti = 2
    step = step_type(origin=origin, origin_line=10, granularity="instruction")
    assert not step.is_complete(origin)
    assert step.is_complete(origin)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_unicode_columns(tmp_path):
    from debugpy.server.tracing.source_positions import instruction_locations

    for index, prefix in enumerate(("\u00e9", "aa", "\U0001f600")):
        path = tmp_path / f"unicode{index}.py"
        text = f"label = '{prefix}'; value = 2\n"
        path.write_text(text, encoding="utf-8")
        column = len(text[:text.index("2")].encode("utf-16-le")) // 2 + 1
        location = resolve_column(str(path), 1, column)
        assert location == (1, column, column + 1)
        code = compile(text, str(path), "exec")
        assert location in instruction_locations(code).values()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_column_resolution_and_event_matching(tmp_path, isolated_breakpoints):
    path = tmp_path / "columns.py"
    text = "first = 1; second = first + 2\n"
    path.write_text(text)
    column = text.index("first +") + 1
    location = resolve_column(str(path), 1, column)
    assert location == (1, column, column + len("first"))
    code = compile(text, str(path), "exec")
    offsets = column_offsets(code, location)
    assert len(offsets) == 1
    bp = Breakpoint(1, Source(str(path)), 1, column=column)
    assert bp.__getstate__()["column"] == column
    assert bp.__getstate__()["endColumn"] == column + len("first")
    frame = SimpleNamespace(f_code=code, f_lasti=next(iter(offsets)))
    assert bp.matches_event(frame, True)
    assert not bp.matches_event(frame, False)
    frame.f_lasti = -1
    assert not bp.matches_event(frame, True)
    line_bp = Breakpoint(2, bp.source, 1)
    assert line_bp.matches_event(frame, False)
    assert not line_bp.matches_event(frame, True)
    assert Breakpoint.has_column_breakpoints_in(bp.source)
    Breakpoint.clear([bp.source])
    assert not Breakpoint.has_column_breakpoints_in(bp.source)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_column_offsets_select_each_finally_copy(tmp_path):
    path = tmp_path / "finally_copies.py"
    text = (
        "def finish(raise_error):\n"
        "    try:\n"
        "        if raise_error:\n"
        "            raise RuntimeError\n"
        "    finally:\n"
        "        marker = 2\n"
    )
    path.write_text(text)
    namespace = {}
    exec(compile(text, str(path), "exec"), namespace)
    code = namespace["finish"].__code__
    line = 6
    column = text.splitlines()[line - 1].index("2") + 1
    offsets = column_offsets(code, resolve_column(str(path), line, column))
    observed = []

    def trace(frame, event, arg):
        if frame.f_code is code:
            frame.f_trace_opcodes = True
            if event == "opcode" and frame.f_lasti in offsets:
                observed.append(frame.f_lasti)
        return trace

    previous = sys.gettrace()
    anchor = sys._getframe()
    previous_opcodes = anchor.f_trace_opcodes
    try:
        # CPython 3.12 requires an opcode-enabled frame before settrace().
        anchor.f_trace_opcodes = True
        sys.settrace(trace)
        namespace["finish"](False)
        with pytest.raises(RuntimeError):
            namespace["finish"](True)
    finally:
        anchor.f_trace_opcodes = previous_opcodes
        sys.settrace(previous)

    assert len(offsets) == 2
    assert len(observed) == 2
    assert set(observed) == offsets


def test_missing_column_metadata_is_unverified(tmp_path, monkeypatch, isolated_breakpoints):
    path = tmp_path / "columns.py"
    path.write_text("x = 1\n")
    monkeypatch.setattr(pycompat, "executable_positions", lambda code: iter(()))
    bp = Breakpoint(1, Source(str(path)), 1, column=1)
    assert not bp.verified
    assert "Cannot resolve column breakpoint" in bp.message


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_columns_preserve_predicates_and_counts(tmp_path, isolated_breakpoints):
    path = tmp_path / "columns.py"
    text = "first = 1; second = 2\n"
    path.write_text(text)
    source = Source(str(path))
    first = Breakpoint(1, source, 1, column=1, hit_condition=HitCondition(1, "2"))
    second = Breakpoint(
        2, source, 1, column=text.index("2") + 1,
        condition=Condition(2, "enabled"), log_message=LogMessage(2, "value={value}"),
    )
    frame = SimpleNamespace(
        line=1, source=lambda: source,
        python_frame=SimpleNamespace(f_globals={}, f_locals={"enabled": True, "value": 7})
    )
    assert not first.is_triggered(frame)
    assert first.is_triggered(frame)
    assert second.is_triggered(frame) == "value=7"
    assert first.hit_count == 2 and second.hit_count == 1
    Breakpoint.clear([source])
    replacement = Breakpoint(3, source, 1, column=1)
    assert Breakpoint.at(source, 1) == [replacement]


@pytest.mark.skipif(not pycompat.MONITORING_AVAILABLE, reason="Requires sys.monitoring")
def test_instruction_events_are_local_and_removed(monkeypatch):
    from debugpy.server.tracing import tracer as global_tracer

    calls = []
    monitoring = sys.monitoring
    global_events = []
    enabled = False
    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "0")
    tracer = type(global_tracer)()
    tracer._started = True
    monkeypatch.setattr(tracer, "_needs_instruction_events", lambda code: enabled)
    engine = tracer._engine
    code = compile("x = 1", "<string>", "exec")
    monkeypatch.setattr(monitoring, "get_local_events", lambda *_: calls[-1][2] if calls else 0)
    monkeypatch.setattr(monitoring, "set_local_events", lambda *args: calls.append(args))
    monkeypatch.setattr(monitoring, "get_events", lambda tool: 0)
    monkeypatch.setattr(monitoring, "set_events", lambda tool, mask: global_events.append(mask))
    monkeypatch.setattr(monitoring, "restart_events", lambda: None)
    engine.enable_code_tracing(code)
    assert not calls
    enabled = True
    engine.enable_code_tracing(code)
    assert calls[-1][2] & monitoring.events.INSTRUCTION
    engine.on_execution_state_changed()
    assert not any(mask & monitoring.events.INSTRUCTION for mask in global_events)
    enabled = False
    engine.enable_code_tracing(code)
    assert not calls[-1][2] & monitoring.events.INSTRUCTION


def test_settrace_delivers_and_disables_opcode_events(tmp_path, monkeypatch):
    from debugpy.server.tracing.settrace_engine import SettraceEngine

    filename = str(tmp_path / "opcode_probe.py")
    offsets = []
    enabled = True
    tracer = SimpleNamespace(
        _started=True,
        is_trace_excluded=lambda filename: False,
        _needs_instruction_events=lambda code: enabled and code.co_filename == filename,
        _trace_line=lambda code, line, *, python_frame, instruction: offsets.append(python_frame.f_lasti),
    )
    engine = SettraceEngine(tracer)
    monkeypatch.setattr(engine, "_needs_frame_tracing", lambda frame: True)
    monkeypatch.setattr(engine, "_handle_line", lambda frame: engine._trace_callback)
    monkeypatch.setattr(engine, "_handle_return", lambda *args, **kwargs: None)
    code = compile("x = 1; y = x + 1\n", filename, "exec")
    previous = sys.gettrace()
    try:
        sys.settrace(engine._trace_callback)
        exec(code, {})
        assert offsets
        count = len(offsets)
        enabled = False
        exec(code, {})
        assert len(offsets) == count
    finally:
        sys.settrace(previous)
