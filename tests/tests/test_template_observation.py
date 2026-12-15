# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import gc
import importlib
import sys
from threading import Event
from types import SimpleNamespace
import weakref

import pytest

from debugpy.server import tracing
from debugpy.server.frameworks.django import DjangoFramework
from debugpy.server.frameworks.jinja2 import Jinja2Framework
from debugpy.server.frameworks.templates import TemplateLocations
from debugpy.server.tracing import Breakpoint, Source, breakpoints
from debugpy.server.tracing._state import _cvar, drain_tracing_callbacks
from debugpy.server.tracing.breakpoints import Condition, FunctionBreakpoint, LogMessage
from tests.tests._frames import fake_stack_frame


@pytest.fixture(params=["django", "jinja"])
def templates(request, monkeypatch, tmp_path):
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(Breakpoint, "_any_site_packages_bps", False)
    monkeypatch.setattr(FunctionBreakpoint, "_all", {})
    monkeypatch.setattr(FunctionBreakpoint, "_by_name", defaultdict(list))
    monkeypatch.setattr(breakpoints, "_on_breakpoints_changed", lambda: None)
    monkeypatch.setattr(tracing, "_on_breakpoints_changed", lambda: None)
    events = []
    owned_at_send = []

    def send_event(event, body):
        owned_at_send.append(_cvar._is_owned())
        events.append((event, body))

    channel = SimpleNamespace(send_event=send_event)
    locations = TemplateLocations(channel)
    adapter = SimpleNamespace(channel=channel, _template_locations=locations)
    path = str(tmp_path / "template.html")
    if request.param == "django":
        from django.template import Context, Engine, Origin, Template

        framework = DjangoFramework(adapter)
        engine = Engine()

        def compile_template(text, filename=path):
            return Template(text, origin=Origin(filename), engine=engine)

        def render(template):
            return template.render(Context({"value": "rendered"}))

    else:
        from jinja2 import Environment

        framework = Jinja2Framework(adapter)
        engine = Environment()

        def compile_template(text, filename=path):
            code = engine.compile(text, filename=filename)
            return engine.template_class.from_code(engine, code, {})

        def render(template):
            return engine.get_template(template).render(value="rendered")

    yield SimpleNamespace(
        framework=framework, locations=locations, channel=channel,
        source=Source(path), compile=compile_template, render=render,
        events=events, owned_at_send=owned_at_send,
    )
    locations.close()
    framework.deactivate()


def template_breakpoint(templates, line=1):
    return Breakpoint(
        line, templates.source, line, is_template=True,
        template_lines=templates.locations.get(templates.source),
        channel=templates.channel,
    )


def expression_breakpoint(kind, action):
    frame = fake_stack_frame(co_name="marker", f_locals={"action": action})
    frame.line = 1
    source = Source("<string>")
    frame.source = lambda: source
    if kind == "function-condition":
        bp = FunctionBreakpoint(100, "marker", condition=Condition(100, "action()"))
    elif kind == "logpoint":
        bp = Breakpoint(100, source, 1, log_message=LogMessage(100, "{action()}"))
    else:
        bp = Breakpoint(100, source, 1, condition=Condition(100, "action()"))
    return bp, frame


def test_template_observation_does_not_restart_global_tracing(templates, monkeypatch):
    from debugpy.server.tracing import tracer

    def restart():
        raise AssertionError("Template observation unit tests must not enable real tracing")

    monkeypatch.setattr(tracer._engine, "on_breakpoints_changed", restart)
    templates.framework.activate()
    template = templates.compile("{{ value }}")
    bp = template_breakpoint(templates)
    assert templates.render(template) == "rendered"
    assert bp.verified


@pytest.mark.parametrize("kind", ["condition", "logpoint", "function-condition"])
@pytest.mark.parametrize("cached", [False, True])
def test_expression_observation_does_not_invert_change_lock(templates, kind, cached):
    template = templates.compile("{{ value }}") if cached else None
    templates.framework.activate()
    bp = template_breakpoint(templates)
    start = Event()
    change_owned = Event()

    def change_breakpoints():
        assert start.wait(5)
        with Breakpoint.changing():
            change_owned.set()
            acquired = _cvar.acquire(timeout=5)
            if acquired:
                _cvar.release()
            return acquired

    def action():
        assert change_owned.wait(5)
        loaded = template if cached else templates.compile("{{ value }}")
        assert templates.render(loaded) == "rendered"
        return False

    trigger, frame = expression_breakpoint(kind, action)
    errors = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        changed = pool.submit(change_breakpoints)
        with drain_tracing_callbacks():
            with _cvar:
                start.set()
                result = trigger.is_triggered(frame, errors)
                assert templates.events == []
                assert not bp.verified
        assert changed.result(timeout=5), "Template hook waited for change lock under _cvar"

    assert result == ("False" if kind == "logpoint" else False)
    assert errors == []
    assert trigger.hit_count == 1
    assert bp.hit_count == 0
    assert bp.verified
    assert templates.owned_at_send == [False]
    assert templates.events == [
        ("breakpoint", {"reason": "changed", "breakpoint": bp.__getstate__()}),
    ]


@pytest.mark.parametrize("text,expected", [("\n{{ value }}", {2}), ("static", set())])
def test_unseen_pre_activation_template_cannot_replace_new_locations(templates, text, expected):
    old = templates.compile("{{ value }}")
    templates.framework.activate()
    new = templates.compile(text)
    bp = template_breakpoint(templates, line=2)
    templates.render(old)
    templates.render(new)
    assert templates.locations.get(templates.source) == expected
    assert bp.verified is (2 in expected)
    assert templates.events == []
    later = template_breakpoint(templates, line=1)
    assert not later.verified
    assert later.message == "No executable code at this template line."


def test_deferred_compilation_does_not_replace_newer_compilation(templates):
    templates.framework.activate()
    bp = template_breakpoint(templates, line=2)
    with drain_tracing_callbacks():
        with _cvar:
            old = templates.compile("{{ value }}")
        new = templates.compile("\n{{ value }}")
        assert bp.verified
    templates.render(old)
    templates.render(new)
    assert templates.locations.get(templates.source) == {2}
    assert bp.verified
    assert templates.owned_at_send == [False]


def test_lazy_binding_before_deferred_compilation_keeps_authoritative_generation(templates):
    templates.framework.activate()
    old = templates.compile("{{ value }}")
    bp = template_breakpoint(templates, line=2)
    with drain_tracing_callbacks():
        with _cvar:
            new = templates.compile("\n{{ value }}")
        # A cached lookup/render can observe the object after unlock but before
        # its compilation callback gets the change lock.
        templates.render(new)
        assert templates.locations.get(templates.source) == {1}
        assert not bp.verified
    templates.render(old)
    assert templates.locations.get(templates.source) == {2}
    assert bp.verified
    assert templates.owned_at_send == [False]


@pytest.mark.parametrize("templates", ["jinja"], indirect=True)
@pytest.mark.parametrize(
    "line,template_lines,disable",
    [
        pytest.param(2, None, False, id="pending"),
        pytest.param(2, frozenset({1}), False, id="invalid"),
        pytest.param(1, None, True, id="unregistered-line"),
        pytest.param(None, None, True, id="unmapped-line"),
    ],
)
def test_only_unregistered_template_locations_disable_events(
    templates, monkeypatch, line, template_lines, disable,
):
    from debugpy.server import frameworks
    from debugpy.server.tracing import pycompat, tracer as global_tracer

    class TracedThread:
        id = 123
        is_traced = True

    tracer = type(global_tracer)()
    tracer.DISABLE = object()
    thread = TracedThread()
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(
        frameworks, "breakpoint_location",
        lambda frame, generated_line: (templates.source, line),
    )
    bp = Breakpoint(
        2, templates.source, 2, is_template=True, template_lines=template_lines,
        channel=templates.channel,
    )
    result = tracer._trace_line(
        test_only_unregistered_template_locations_disable_events.__code__, 1,
    )
    assert result is (tracer.DISABLE if disable and pycompat.is_gil_enabled() else None)
    assert not bp.verified
    assert bp.hit_count == 0
    assert templates.events == []


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="Requires sys.monitoring")
@pytest.mark.parametrize("templates", ["jinja"], indirect=True)
@pytest.mark.parametrize("logpoint", [False, True])
@pytest.mark.parametrize("validation_timing", ["after-render", "before-callback-return"])
def test_template_validation_survives_concurrent_render(
    templates, monkeypatch, logpoint, validation_timing,
):
    from debugpy import server
    from debugpy.server import frameworks
    from debugpy.server.tracing import tracer as global_tracer
    from debugpy.server.tracing.frames import StackFrame
    from debugpy.server.tracing.monitoring_engine import MonitoringEngine

    monitoring = sys.monitoring
    tool_id = next((i for i in range(6) if monitoring.get_tool(i) is None), None)
    if tool_id is None:
        pytest.skip("No unused monitoring tool ID")

    class TracedThread:
        id = 123
        is_traced = True

        def __init__(self):
            self.synthetic_frames = []

    tracer = type(global_tracer)()
    tracer._engine = MonitoringEngine(tracer)
    tracer.DISABLE = tracer._engine.disable_value
    thread = TracedThread()
    stops = []
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(
        tracer, "_begin_stop",
        lambda thread, reason, bps, **kwargs: stops.append((reason, bps)),
    )
    monkeypatch.setattr(tracer, "_suspend_this_thread", lambda *args: None)
    monkeypatch.setattr(server, "adapter", lambda: SimpleNamespace(channel=templates.channel))
    monkeypatch.setattr(frameworks, "_active_framework", templates.framework)
    templates.framework.activate()
    templates.compile("{{ value }}")
    bp = Breakpoint(
        2, templates.source, 2, is_template=True,
        template_lines=templates.locations.get(templates.source),
        channel=templates.channel,
        log_message=LogMessage(2, "rendered") if logpoint else None,
    )
    replacements = []

    def action():
        replacements.append(templates.compile("\n{{ value }}"))
        return False

    trigger, frame = expression_breakpoint("condition", action)
    restart_locks = []

    def breakpoints_changed():
        restart_locks.append(_cvar._is_owned())
        tracer._engine.on_breakpoints_changed()

    monkeypatch.setattr(breakpoints, "_on_breakpoints_changed", breakpoints_changed)
    callback_unlocked = Event()
    callback_return = Event()
    if validation_timing == "before-callback-return":
        tracer_module = importlib.import_module("debugpy.server.tracing.tracer")

        @contextmanager
        def pause_after_unlock():
            # contextlib enters this from _trace_line; keep no frame reference.
            line = sys._getframe(2).f_locals["breakpoint_line"]
            with drain_tracing_callbacks():
                yield
            if line == bp.line and not callback_unlocked.is_set():
                assert not _cvar._is_owned()
                callback_unlocked.set()
                assert callback_return.wait(5)

        monkeypatch.setattr(tracer_module, "drain_tracing_callbacks", pause_after_unlock)

    monitoring.use_tool_id(tool_id, "template-validation-test")
    code = None
    try:
        # Register the real callback directly so it sees the generated frame.
        monitoring.register_callback(tool_id, monitoring.events.LINE, tracer._trace_line)
        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                with drain_tracing_callbacks():
                    with _cvar:
                        assert not trigger.is_triggered(frame, [])
                    code = replacements[0].root_render_func.__code__
                    monitoring.set_local_events(tool_id, code, monitoring.events.LINE)
                    rendered = pool.submit(templates.render, replacements[0])
                    if validation_timing == "before-callback-return":
                        # Validate after the callback releases _cvar, but before
                        # it can return a stale DISABLE result to monitoring.
                        assert callback_unlocked.wait(5)
                        assert not rendered.done()
                    else:
                        assert rendered.result(timeout=5) == "\nrendered"
                    assert not bp.verified
                    assert bp.hit_count == 0
                    assert templates.events == []

                assert bp.verified
                assert restart_locks == [False]
            finally:
                callback_return.set()
            assert rendered.result(timeout=5) == "\nrendered"
            assert bp.hit_count == 0
            # Do not manually restart monitoring or change any breakpoints.
            rendered = pool.submit(templates.render, replacements[0])
            assert rendered.result(timeout=5) == "\nrendered"
            assert bp.hit_count == 1
            assert restart_locks == [False]
            assert not any(templates.owned_at_send)
            if logpoint:
                assert stops == []
                assert templates.events[-1] == (
                    "output",
                    {
                        "category": "stdout", "output": "rendered\n",
                        "line": 2, "source": templates.source,
                    },
                )
            else:
                assert stops == [("breakpoint", (bp,))]
    finally:
        if code is not None:
            monitoring.set_local_events(tool_id, code, 0)
        monitoring.register_callback(tool_id, monitoring.events.LINE, None)
        monitoring.free_tool_id(tool_id)


def test_retired_observation_cannot_validate_reused_channel(templates):
    templates.framework.activate()
    with drain_tracing_callbacks():
        with _cvar:
            template = templates.compile("{{ value }}")
            reference = weakref.ref(template)
            del template
        templates.locations.close()
        templates.framework.deactivate()
        replacement = TemplateLocations(templates.channel)
        bp = Breakpoint(
            1, templates.source, 1, is_template=True, channel=templates.channel
        )
    gc.collect()
    assert reference() is None
    assert not bp.verified
    assert replacement.get(templates.source) is None
    assert templates.events == []
    replacement.close()


@pytest.mark.parametrize("exit_kind", ["condition-error", "outer-error"])
def test_observations_drain_after_evaluation_errors(templates, exit_kind):
    templates.framework.activate()
    bp = template_breakpoint(templates)

    def action():
        templates.compile("{{ value }}")
        raise ValueError("expression failed")

    trigger, frame = expression_breakpoint("condition", action)
    errors = []
    if exit_kind == "condition-error":
        assert not trigger.is_triggered(frame, errors)
        assert len(errors) == 1
    else:
        with pytest.raises(RuntimeError, match="outer failure"):
            with drain_tracing_callbacks(), _cvar:
                assert not trigger.is_triggered(frame, errors)
                raise RuntimeError("outer failure")
    assert bp.verified
    assert templates.owned_at_send == [False]


def test_failed_observer_releases_remaining_work_and_allows_next_drain(templates, monkeypatch):
    templates.framework.activate()
    template_breakpoint(templates)
    references = []
    original_send = templates.channel.send_event

    def fail_send(*args):
        original_send(*args)
        raise RuntimeError("observer failed")

    def action():
        first = templates.compile("{{ value }}")
        later = templates.compile("{{ value }}", filename="later.html")
        references.extend((weakref.ref(first), weakref.ref(later)))
        return True

    monkeypatch.setattr(templates.channel, "send_event", fail_send)
    trigger, frame = expression_breakpoint("condition", action)
    with pytest.raises(RuntimeError, match="observer failed") as raised:
        trigger.is_triggered(frame, [])
    gc.collect()
    assert references[1]() is None
    del raised
    gc.collect()
    assert references[0]() is None
    assert templates.locations.get(Source("later.html")) is None

    monkeypatch.setattr(templates.channel, "send_event", original_send)
    next_bp = template_breakpoint(templates, line=2)
    trigger, frame = expression_breakpoint(
        "condition", lambda: templates.compile("\n{{ value }}")
    )
    assert trigger.is_triggered(frame, [])
    assert next_bp.verified
    assert not any(templates.owned_at_send)
