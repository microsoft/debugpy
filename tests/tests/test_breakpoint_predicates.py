# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for the breakpoint predicates in
debugpy.server.tracing.breakpoints.

``Condition.test`` and ``LogMessage.format`` evaluate user expressions against a
frame's globals/locals -- pure logic that is exercised here with synthetic
StackFrames. ``Condition.test`` is always called with an explicit
``pending_errors`` list so the error path never reaches the live
``server.adapter()`` (see tests/debugpy/test_breakpoints.py for the end-to-end
wiring). ``HitCondition`` is covered separately in
tests/tests/test_sys_monitoring_hit_condition.py.
"""

from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace

import pytest

from debugpy.server.debugger_properties import DEFAULT_DEBUGGER_PROPERTIES
from debugpy.server.tracing import (
    Breakpoint,
    FunctionBreakpoint,
    Source,
    StackFrame,
    _cvar,
    tracer,
)
from debugpy.server.tracing.breakpoints import Condition, HitCondition, LogMessage
from debugpy.server.tracing.settrace_engine import SettraceEngine

from tests.tests._frames import fake_stack_frame


# ---------------------------------------------------------------------------
# Condition.test
# ---------------------------------------------------------------------------


def test_condition_true_when_expression_truthy():
    cond = Condition(1, "x > 5")
    frame = fake_stack_frame(f_locals={"x": 10})
    errors: list = []
    assert cond.test(frame, errors) is True
    assert errors == []


def test_condition_false_when_expression_falsy():
    cond = Condition(1, "x > 5")
    frame = fake_stack_frame(f_locals={"x": 1})
    errors: list = []
    assert cond.test(frame, errors) is False
    assert errors == []


def test_condition_reads_globals_and_locals():
    cond = Condition(1, "g + n == 7")
    frame = fake_stack_frame(f_globals={"g": 3}, f_locals={"n": 4})
    assert cond.test(frame, []) is True


def test_condition_undefined_name_is_false_and_silent():
    cond = Condition(1, "undefined_name")
    frame = fake_stack_frame(f_locals={})
    errors: list = []
    # NameError is swallowed without reporting an error event.
    assert cond.test(frame, errors) is False
    assert errors == []


def test_condition_runtime_error_is_false_and_reported():
    cond = Condition(1, "1 / 0")
    frame = fake_stack_frame(f_locals={})
    errors: list = []
    assert cond.test(frame, errors) is False
    # Rendering is deferred until the caller releases the tracing lock.
    assert len(errors) == 1
    event = errors[0].output()
    assert event["category"] == "important"
    assert "1 / 0" in event["output"]
    assert "ZeroDivisionError" in event["output"]


def test_condition_error_with_braces_in_expression_is_reported():
    # An expression containing braces must not break error formatting:
    # the message text is interpolated, not re-run through str.format().
    cond = Condition(1, "{}[1]")
    frame = fake_stack_frame(f_locals={})
    errors: list = []
    assert cond.test(frame, errors) is False
    assert len(errors) == 1
    assert "{}[1]" in errors[0].output()["output"]


@pytest.mark.parametrize("skip_print", [True, False])
@pytest.mark.parametrize("skip_suspend", [True, False])
def test_condition_error_print_and_suspend_are_independent(
    monkeypatch, skip_print, skip_suspend
):
    properties = DEFAULT_DEBUGGER_PROPERTIES.update(
        {
            "skipPrintBreakpointException": ["Exception"] if skip_print else [],
            "skipSuspendOnBreakpointException": ["Exception"] if skip_suspend else [],
        }
    )
    monkeypatch.setattr(tracer, "_debugger_properties", properties)
    formatted = []

    class Error(Exception):
        def __str__(self):
            assert not _cvar._is_owned()
            formatted.append(True)
            return "condition failure"

    def fail():
        raise Error()

    frame = fake_stack_frame(f_locals={"fail": fail})
    errors = []
    with _cvar:
        assert Condition(1, "fail()").test(frame, errors) is (not skip_suspend)
    assert formatted == []
    if skip_print and skip_suspend:
        assert errors == []
    else:
        assert len(errors) == 1
        assert errors[0].should_print is (not skip_print)
        assert errors[0].should_suspend is (not skip_suspend)
        assert "condition failure" in errors[0].description()
        assert formatted == [True]


def test_condition_error_in_logpoint_never_suspends(monkeypatch):
    properties = DEFAULT_DEBUGGER_PROPERTIES.update(
        {
            "skipSuspendOnBreakpointException": [],
        }
    )
    monkeypatch.setattr(tracer, "_debugger_properties", properties)
    errors = []
    assert not Condition(1, "1 / 0").test(
        fake_stack_frame(),
        errors,
        allow_suspend=False,
    )
    assert errors[0].should_print
    assert not errors[0].should_suspend


def test_name_error_subclasses_follow_default_policy():
    class Error(NameError):
        pass

    def fail():
        raise Error()

    errors = []
    assert not Condition(1, "fail()").test(
        fake_stack_frame(f_locals={"fail": fail}),
        errors,
    )
    assert errors == []


# ---------------------------------------------------------------------------
# LogMessage.format
# ---------------------------------------------------------------------------


def test_log_message_interpolates_expressions():
    msg = LogMessage(1, "value is {x + 1}")
    frame = fake_stack_frame(f_locals={"x": 41})
    assert msg.format(frame) == "value is 42"


def test_log_message_without_expressions_is_literal():
    msg = LogMessage(1, "just a message")
    frame = fake_stack_frame(f_locals={})
    assert msg.format(frame) == "just a message"


@pytest.mark.parametrize(
    "message, expected",
    [
        ("""He said "hi" to {d['name']}""", 'He said "hi" to Bob'),
        ("""it's {d["name"]}, "{d['name']}\"""", """it's Bob, "Bob\""""),
        ("""{d['name']}{d["name"]}""", "BobBob"),
        ("""{d['name'] + "'"}""", "Bob'"),
        ("""{d['name']=}""", "d['name']='Bob'"),
        ("{'}' + '{'}", "}{"),
        ("{ {'a': {'b': 1}}['a']['b'] }", "1"),
        ("{{{n}}} {n:{width}}|{n:'>3}", "{7}    7|''7"),
        ("C:\\new\\{n}\n\u00e9", "C:\\new\\7\n\u00e9"),
    ],
    ids=[
        "both_quotes",
        "both_quotes_in_fields",
        "adjacent_fields",
        "quote_in_expression",
        "self_documenting",
        "brace_in_string",
        "nested_dict",
        "escaped_braces_and_format_spec",
        "escaped_text",
    ],
)
def test_log_message_keeps_field_source(message, expected):
    msg = LogMessage(1, message)
    frame = fake_stack_frame(f_locals={"d": {"name": "Bob"}, "n": 7, "width": 4})
    assert msg.format(frame) == expected


@pytest.mark.skipif(
    sys.version_info < (3, 12), reason="No backslashes in f-string expressions"
)
def test_log_message_keeps_backslashes_in_fields():
    msg = LogMessage(1, r"items\n{'\n'.join(items)}")
    frame = fake_stack_frame(f_locals={"items": ["a", "b"]})
    assert msg.format(frame) == "items\\na\nb"


@pytest.mark.parametrize(
    "message",
    ["{", "}", "{}", "{x", "a {x +} b", "{x} }"],
    ids=["open", "close", "empty", "unclosed", "incomplete", "extra_close"],
)
def test_log_message_with_invalid_field_is_a_syntax_error(message):
    with pytest.raises(SyntaxError):
        LogMessage(1, message)


def test_log_message_falls_back_to_raw_on_error():
    msg = LogMessage(1, "broken {nope}")
    frame = fake_stack_frame(f_locals={})
    # Evaluation error -> the original message text is returned unformatted.
    assert msg.format(frame) == "broken {nope}"


def test_literal_log_message_skips_frame_locals_and_preserves_semantics():
    class _UninspectableFrame:
        @property
        def python_frame(self):
            raise AssertionError("literal log message must not inspect frame")

        @property
        def f_locals(self):
            raise AssertionError("literal log message must not access f_locals")

        @property
        def f_globals(self):
            raise AssertionError("literal log message must not access f_globals")

    plain = LogMessage(1, "just a message")
    escaped = LogMessage(2, "literal {{x}} = 1")
    assert plain._literal == "just a message"
    assert escaped._literal == "literal {x} = 1"
    assert plain._code.co_filename == "<breakpoint-1-logMessage>"
    assert escaped._code.co_filename == "<breakpoint-2-logMessage>"
    assert plain.format(_UninspectableFrame()) == "just a message"
    assert escaped.format(_UninspectableFrame()) == "literal {x} = 1"

    # Constant expressions with FormattedValue still evaluate at hit time.
    div_zero = LogMessage(3, "{1 / 0}")
    assert div_zero._literal is None
    assert div_zero.format(fake_stack_frame(f_locals={})) == "{1 / 0}"

    # Raw Python FrameType is accepted directly without a StackFrame wrapper.
    local_val = 99
    assert LogMessage(4, "raw {local_val}").format(sys._getframe(0)) == "raw 99"
    assert local_val == 99


def test_logpoint_and_false_condition_hits_skip_stack_frame_and_path_resolve(
    tmp_path, monkeypatch
):
    from collections import defaultdict
    import os
    from pathlib import Path

    from debugpy.server.adapters import Adapter
    from debugpy.server.source_mapping import SourceMaps
    from debugpy.server.sources import SourceRegistry
    from debugpy.server.tracing import breakpoints as breakpoints_mod

    app_file = tmp_path / "loop_app.py"
    app_source_text = "def run(hit):\n    for step in range(5):\n        hit()\n"
    app_file.write_text(app_source_text, encoding="utf-8")
    filename = str(app_file.resolve())

    events: list[tuple[str, dict]] = []
    fake_adapter = Adapter.__new__(Adapter)
    fake_adapter.channel = SimpleNamespace(
        send_event=lambda name, body: events.append((name, body))
    )
    fake_adapter._sources = SourceRegistry()
    fake_adapter._source_maps = SourceMaps()
    fake_adapter._source_paths = None
    fake_adapter._path_mapper = None
    monkeypatch.setattr(Adapter, "instance", fake_adapter)

    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(Breakpoint, "_any_site_packages_bps", False)
    monkeypatch.setattr(Breakpoint, "_any_column_bps", False)
    monkeypatch.setattr(breakpoints_mod, "_on_breakpoints_changed", lambda: None)

    bp_source = Source(filename)
    cond_bp = Breakpoint(1, bp_source, 3, condition=Condition(1, "step < 0"))
    log_bp = Breakpoint(2, bp_source, 3, log_message=LogMessage(2, "step={step}"))
    cond_bp.verified = True
    log_bp.verified = True

    local_tracer = type(tracer)()
    local_tracer._started = True

    class _FakeThread:
        is_traced = True
        id = 1

    fake_thread = _FakeThread()
    monkeypatch.setattr(local_tracer, "_this_thread", lambda: fake_thread)
    monkeypatch.setattr(local_tracer, "is_trace_excluded", lambda path: False)
    engine = SettraceEngine(local_tracer)

    compiled = compile(app_source_text, filename, "exec")
    namespace: dict = {}
    exec(compiled, namespace)
    run = namespace["run"]

    baseline_frames = set(StackFrame._all)
    resolve_calls = 0
    stat_calls = 0
    real_resolve = Path.resolve
    real_stat = os.stat

    def counting_resolve(self, *args, **kwargs):
        nonlocal resolve_calls
        resolve_calls += 1
        return real_resolve(self, *args, **kwargs)

    def counting_stat(path, *args, **kwargs):
        nonlocal stat_calls
        if str(path) == filename:
            stat_calls += 1
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", counting_resolve)
    monkeypatch.setattr(os, "stat", counting_stat)

    # Exercise Tracer._trace_line (sys.monitoring path) via real caller frames.
    # Hit #1 warms code/source caches once; steady-state hits do zero resolve/stat.
    first_hit = True

    def hit_monitoring():
        nonlocal first_hit, resolve_calls, stat_calls
        caller = sys._getframe(1)
        local_tracer._trace_line(caller.f_code, 3, python_frame=caller)
        if first_hit:
            resolve_calls = 0
            stat_calls = 0
            first_hit = False

    run(hit_monitoring)
    # Exercise SettraceEngine._handle_line (sys.settrace path) on the same breakpoints.
    run(lambda: engine._handle_line(sys._getframe(1)))

    assert set(StackFrame._all) - baseline_frames == set()
    assert resolve_calls == 0
    assert stat_calls == 0
    assert [body["output"] for name, body in events if name == "output"] == [
        *(f"step={i}\n" for i in range(5)),
        *(f"step={i}\n" for i in range(5)),
    ]
    for _, body in events:
        assert isinstance(body["source"], dict)
        assert body["source"]["path"] == filename
        assert body["line"] == 3


# ---------------------------------------------------------------------------
# Hot-path non-stopping breakpoint evaluation (#481)
# ---------------------------------------------------------------------------


class _TracedThread:
    id = 1
    is_traced = True

    def __init__(self):
        self.synthetic_frames = []


@pytest.mark.parametrize("backend", ["monitoring", "settrace"])
def test_non_stopping_line_hits_avoid_stack_frame_and_path_resolve(
    monkeypatch, tmp_path, backend
):
    target = tmp_path / "loop.py"
    target.write_text("def step(i):\n    return i + 1\n", encoding="utf-8")
    filename = str(target.resolve())
    source = Source(filename)

    namespace: dict = {}
    exec(compile(target.read_text(encoding="utf-8"), filename, "exec"), namespace)

    local_tracer = type(tracer)()
    local_tracer._started = True
    engine = SettraceEngine(local_tracer)
    if backend == "settrace":
        local_tracer._engine = engine
    thread = _TracedThread()
    monkeypatch.setattr(local_tracer, "_this_thread", lambda: thread)

    sent_events: list[tuple[str, dict]] = []
    fake_adapter = SimpleNamespace(
        channel=SimpleNamespace(
            send_event=lambda name, body: sent_events.append((name, body))
        )
    )
    monkeypatch.setattr("debugpy.server.adapter", lambda: fake_adapter)

    bp_cond = Breakpoint(1, source, 2, condition=Condition(1, "i == 999"))
    bp_hit = Breakpoint(2, source, 2, hit_condition=HitCondition(2, "999"))
    bp_log = Breakpoint(3, source, 2, log_message=LogMessage(3, "iter={i}"))
    try:
        initial_frames = set(StackFrame._all)
        orig_resolve = pathlib.Path.resolve
        resolve_calls = 0

        def counting_resolve(self, *args, **kwargs):
            nonlocal resolve_calls
            nonlocal orig_resolve
            resolve_calls += 1
            return orig_resolve(self, *args, **kwargs)

        monkeypatch.setattr(pathlib.Path, "resolve", counting_resolve)

        captured_frames = []
        previous_trace = sys.gettrace()

        def trace_fn(frame, event, arg):
            if frame.f_code.co_filename != filename:
                return None
            if event == "call":
                return trace_fn
            if event == "line" and frame.f_lineno == 2:
                captured_frames.append(frame.f_lineno)
                if backend == "monitoring":
                    local_tracer._trace_line(frame.f_code, 2, python_frame=frame)
                else:
                    engine._handle_line(frame)
            return trace_fn

        sys.settrace(trace_fn)
        try:
            namespace["step"](0)
            resolve_calls = 0
            for idx in range(1, 21):
                namespace["step"](idx)
        finally:
            sys.settrace(previous_trace)

        assert len(captured_frames) == 21
        assert bp_cond.hit_count == 21
        assert bp_hit.hit_count == 21
        assert bp_log.hit_count == 21
        assert len(sent_events) == 21
        assert sent_events[0][1]["output"] == "iter=0\n"
        assert set(StackFrame._all) == initial_frames
        assert resolve_calls == 0
    finally:
        Breakpoint.clear([source])


def test_non_stopping_function_hits_avoid_stack_frame(monkeypatch):
    local_tracer = type(tracer)()
    local_tracer._started = True
    thread = _TracedThread()
    monkeypatch.setattr(local_tracer, "_this_thread", lambda: thread)

    fbp_cond = FunctionBreakpoint(1, "worker", condition=Condition(1, "x < 0"))
    fbp_hit = FunctionBreakpoint(2, "worker", hit_condition=HitCondition(2, "99"))
    try:
        initial_frames = set(StackFrame._all)

        def worker(x: int):
            local_tracer._check_function_breakpoints(
                sys._getframe(0), (fbp_cond, fbp_hit)
            )

        for idx in range(15):
            worker(idx)

        assert fbp_cond.hit_count == 15
        assert fbp_hit.hit_count == 15
        assert set(StackFrame._all) == initial_frames
    finally:
        FunctionBreakpoint.clear()


def test_settrace_multiple_triggered_breakpoints_report_all(monkeypatch, tmp_path):
    target = tmp_path / "multi.py"
    target.write_text("def hit(x):\n    return x\n", encoding="utf-8")
    filename = str(target.resolve())
    source = Source(filename)
    namespace: dict = {}
    exec(compile(target.read_text(encoding="utf-8"), filename, "exec"), namespace)

    local_tracer = type(tracer)()
    local_tracer._started = True
    engine = SettraceEngine(local_tracer)
    local_tracer._engine = engine
    thread = _TracedThread()
    monkeypatch.setattr(local_tracer, "_this_thread", lambda: thread)

    recorded_stops: list[tuple] = []
    monkeypatch.setattr(
        local_tracer,
        "_begin_stop",
        lambda t, reason, bps, **kw: recorded_stops.append((reason, bps)) or None,
    )
    monkeypatch.setattr(local_tracer, "_suspend_this_thread", lambda *a, **kw: False)

    bp1 = Breakpoint(10, source, 2, condition=Condition(10, "x == 3"))
    bp2 = Breakpoint(11, source, 2, hit_condition=HitCondition(11, "1"))
    try:
        previous_trace = sys.gettrace()

        def trace_fn(frame, event, arg):
            if frame.f_code.co_filename != filename:
                return None
            if event == "call":
                return trace_fn
            if event == "line" and frame.f_lineno == 2:
                engine._handle_line(frame)
            return trace_fn

        sys.settrace(trace_fn)
        try:
            namespace["hit"](3)
        finally:
            sys.settrace(previous_trace)

        assert recorded_stops == [("breakpoint", (bp1, bp2))]
    finally:
        Breakpoint.clear([source])
