# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Source-level template stepping through the real adapter and tracing engine."""

from contextlib import contextmanager
import os

import debugpy
import pytest

from tests import debug, timeline
from tests.debug import runners, targets
from tests.patterns import some


@pytest.fixture(params=["jinja", "django"])
def framework(request):
    return request.param


def _expected_engine(monitoring_available, use_settrace):
    if not monitoring_available or use_settrace.strip() == "1":
        return "SettraceEngine"
    return "MonitoringEngine"


@pytest.mark.parametrize("monitoring_available", [False, True])
@pytest.mark.parametrize("use_settrace", ["", "0", "1", " 1 ", "true"])
def test_expected_engine(monitoring_available, use_settrace):
    expected = (
        "MonitoringEngine"
        if monitoring_available and use_settrace not in ("1", " 1 ")
        else "SettraceEngine"
    )
    assert _expected_engine(monitoring_available, use_settrace) == expected


@pytest.fixture
def render(pyfile, tmpdir, framework):
    @contextmanager
    def start(templates, *, entry="main.html", enabled=True):
        paths = {}
        for name, text in templates.items():
            path = tmpdir / name
            path.write(text)
            paths[name] = path

        @pyfile
        def code_to_debug():
            import os
            import sys
            import debugpy
            import debuggee
            from debuggee import backchannel

            debuggee.setup()
            framework, folder, entry = sys.argv[1:]

            def user():
                result = 42  # @user_body
                return result

            if framework == "jinja":
                import jinja2
                engine = jinja2.Environment(loader=jinja2.FileSystemLoader(folder))
                template = engine.get_template(entry)
            else:
                from django.template import Context, Engine
                engine = Engine(dirs=[folder])
                template = engine.get_template(entry)

            from debugpy.server.tracing.tracer import tracer
            tracing_engine = tracer._engine
            monitoring = getattr(sys, "monitoring", None)
            backchannel.send({
                "engine": type(tracing_engine).__name__,
                "monitoring_available": monitoring is not None,
                "use_settrace": os.environ.get("DEBUGPY_USE_SETTRACE", ""),
                "debugpy": os.path.realpath(debugpy.__file__),
                "settrace": sys.gettrace() == getattr(
                    tracing_engine, "_trace_callback", None
                ) and sys.gettrace() is not None,
                "monitoring_tool": (
                    monitoring.get_tool(monitoring.DEBUGGER_ID) if monitoring else None
                ),
            })
            assert backchannel.receive() == "render"
            values = {"value": 40, "items": [1, 2], "user": user}
            if framework == "jinja":
                output = template.render(**values)
            else:
                output = template.render(Context(
                    values, use_l10n=False, use_tz=False
                ))
            after_render = True  # @after_render
            backchannel.send((output, after_render))

        with debug.Session() as session:
            session.config.update({
                framework: enabled, "justMyCode": True, "subProcess": False,
            })
            backchannel = session.open_backchannel()
            with runners.launch(session, targets.Program(
                code_to_debug, args=[framework, str(tmpdir), entry]
            )):
                pass
            identity = backchannel.receive()
            expected_engine = _expected_engine(
                identity["monitoring_available"], identity["use_settrace"]
            )
            assert identity["engine"] == expected_engine
            settrace = expected_engine == "SettraceEngine"
            assert identity["debugpy"] == os.path.realpath(debugpy.__file__)
            assert identity["settrace"] if settrace else (
                identity["monitoring_tool"] == "debugpy"
            )
            session.set_breakpoints(code_to_debug, ["after_render"])
            if enabled:
                assert session.set_breakpoints(paths[entry], [1])[0]["verified"]
            backchannel.send("render")
            stop = session.wait_for_stop("breakpoint")
            # Prove the actual engine again at the real DAP pause.
            physical = next(
                f for f in stop.frames
                if f["name"] not in ("template", "Django Template")
            )
            result = session.request("evaluate", {
                "frameId": physical["id"],
                "expression": (
                    "type(__import__('debugpy.server.tracing.tracer', "
                    "fromlist=['tracer']).tracer._engine).__name__"
                ),
            })
            assert result["result"] == repr(identity["engine"])
            yield session, stop, paths, code_to_debug
            session.set_breakpoints(code_to_debug, [])
            session.request_continue()
            session.wait_for_exit()
            assert backchannel.receive()[1] is True
    return start


def template_stop(session, stop, path, line):
    top = stop.frames[0]
    assert top["name"] in ("template", "Django Template")
    assert os.path.normcase(top["source"]["path"]) == os.path.normcase(str(path))
    assert top["line"] == line
    assert 1 <= line <= len(path.read().splitlines())
    scopes = session.request("scopes", {"frameId": top["id"]})["scopes"]
    assert len(scopes) == 1
    reference = scopes[0]["variablesReference"]
    variables = session.request(
        "variables", {"variablesReference": reference}
    )["variables"]
    return {v["name"]: v for v in variables}, reference


def step(session, stop, command="next", reason="step", *, single_thread=None):
    arguments = {"threadId": stop.thread_id}
    if single_thread is not None:
        arguments["singleThread"] = single_thread
    session.request(command, arguments)
    return session.wait_for_stop(reason, all_threads_stopped=not single_thread)


@pytest.mark.parametrize("single_thread", [None, True])
def test_next_and_lifetimes(render, framework, single_thread):
    # Keep the issue's exact four-line Jinja template, including its newline.
    text = (
        "{% set value = 40 %}\n{{ value }}\n"
        "{% set value = value + 2 %}\n{{ value }}\n"
        if framework == "jinja" else
        "{{ value }}\n{{ value|add:'2' }}\n{{ value }}\n{{ value|add:'2' }}\n"
    )
    with render({"main.html": text}) as (session, stop, paths, code):
        _, old_reference = template_stop(session, stop, paths["main.html"], 1)
        old_frame = stop.frame_id
        # Do not let the original breakpoint hide repeated step events.
        session.set_breakpoints(paths["main.html"], [])
        for line in (2, 3, 4):
            stop = step(session, stop, single_thread=single_thread)
            variables, reference = template_stop(
                session, stop, paths["main.html"], line
            )
            assert stop.frame_id != old_frame
            assert reference != old_reference
            assert variables["value"]["value"] == (
                "42" if framework == "jinja" and line == 4 else "40"
            )
            with pytest.raises(Exception):
                session.request("scopes", {"frameId": old_frame})
            with pytest.raises(Exception):
                session.request("variables", {"variablesReference": old_reference})
            old_frame, old_reference = stop.frame_id, reference
        # A breakpoint where the step lands would be reported instead of the step.
        session.set_breakpoints(code, [])
        stop = step(session, stop, "stepOut", single_thread=single_thread)
        assert stop.frames[0] == some.dap.frame(code, "after_render")


@pytest.mark.parametrize("framework", ["django"])
@pytest.mark.parametrize("text,line", [
    (
        "{{ value }}\n{% comment %}\nignored {{ value }}\n"
        "{% endcomment %}\nplain text\n{{ value }}\n",
        6,
    ),
    (
        "{{ value }}{% comment %}ignored{% endcomment %}\n"
        "plain text\n{{ value }}\n",
        3,
    ),
], ids=["comment-block", "same-line-comment"])
def test_next_skips_comment_block(render, text, line):
    with render({"main.html": text}) as (session, stop, paths, code):
        template_stop(session, stop, paths["main.html"], 1)
        session.set_breakpoints(paths["main.html"], [])
        stop = step(session, stop)
        template_stop(session, stop, paths["main.html"], line)
        # A breakpoint where the step lands would be reported instead of the step.
        session.set_breakpoints(code, [])
        stop = step(session, stop)
        assert stop.frames[0] == some.dap.frame(code, "after_render")


@pytest.mark.parametrize("command", ["next", "stepIn"])
def test_include_boundaries(render, framework, command):
    child_value = "{{ value + 2 }}" if framework == "jinja" else "{{ value|add:'2' }}"
    with render({
        "main.html": '{{ value }}\n{% include "child.html" %}\n{{ value }}\n',
        "child.html": "{{ value }}\n" + child_value + "\n",
    }) as (session, stop, paths, code):
        session.set_breakpoints(paths["main.html"], [])
        stop = step(session, stop)
        template_stop(session, stop, paths["main.html"], 2)
        stop = step(session, stop, command)
        if command == "stepIn":
            template_stop(session, stop, paths["child.html"], 1)
            stop = step(session, stop, "stepOut")
        template_stop(session, stop, paths["main.html"], 3)


@pytest.mark.parametrize("command", ["next", "stepIn"])
def test_user_python_boundaries(render, framework, command):
    call = "{{ user() }}" if framework == "jinja" else "{{ user }}"
    with render({
        "main.html": "{{ value }}\n" + call + "\n{{ value }}\n",
    }) as (session, stop, paths, code):
        session.set_breakpoints(paths["main.html"], [])
        stop = step(session, stop)
        template_stop(session, stop, paths["main.html"], 2)
        stop = step(session, stop, command)
        if command == "stepIn":
            assert stop.frames[0] == some.dap.frame(code, "user_body")
            stop = step(session, stop, "stepOut")
        template_stop(session, stop, paths["main.html"], 3)


def test_loop_occurrences(render, framework):
    expression = "{{ item + 10 }}" if framework == "jinja" else "{{ item|add:'10' }}"
    with render({
        "main.html": "{% for item in items %}\n{{ item }}\n" + expression
        + "\n{% endfor %}\n{{ value }}\n",
    }) as (session, stop, paths, code):
        session.set_breakpoints(paths["main.html"], [])
        lines = (2, 3, 1, 2, 3, 1, 5) if framework == "jinja" else (2, 3, 2, 3, 5)
        stop = step(session, stop, "stepIn")
        for index, line in enumerate(lines):
            if index:
                stop = step(session, stop)
            variables, _ = template_stop(session, stop, paths["main.html"], line)
            if line in (2, 3):
                assert variables["item"]["value"] == (
                    "1" if index < 2 else "2"
                )


def test_inheritance(render, framework):
    with render({
        "main.html": '{% extends "base.html" %}\n{% block body %}\n'
        '{{ value }}\n{% endblock %}\n',
        "base.html": "{{ value }}\n{% block body %}\n{{ value }}\n"
        "{% endblock %}\n{{ value }}\n",
    }) as (session, stop, paths, code):
        session.set_breakpoints(paths["main.html"], [])
        stop = step(session, stop, "stepIn")
        template_stop(session, stop, paths["base.html"], 1)
        stop = step(session, stop)
        template_stop(session, stop, paths["base.html"], 2)
        stop = step(session, stop, "stepIn")
        # Jinja binds the block's callable entry; Django enters its body.
        if framework == "jinja":
            template_stop(session, stop, paths["main.html"], 2)
            stop = step(session, stop)
        template_stop(session, stop, paths["main.html"], 3)
        stop = step(session, stop, "stepOut")
        template_stop(session, stop, paths["base.html"], 5)


def test_single_line_loop(render):
    with render({
        "main.html": "{% for item in items %}{{ item }}{% endfor %}\n{{ value }}\n",
    }) as (session, stop, paths, code):
        session.set_breakpoints(paths["main.html"], [])
        stop = step(session, stop, "stepIn")
        template_stop(session, stop, paths["main.html"], 1)
        stop = step(session, stop)
        template_stop(session, stop, paths["main.html"], 1)
        stop = step(session, stop)
        template_stop(session, stop, paths["main.html"], 2)


def test_repeated_include_invocations(render, framework):
    with render({
        "main.html": '{% for item in items %}\n{% include "child.html" %}\n'
        "{% endfor %}\n{{ value }}\n",
        "child.html": "{{ item }}\n{{ value }}\n",
    }) as (session, stop, paths, code):
        session.set_breakpoints(paths["main.html"], [])
        stop = step(session, stop, "stepIn")
        template_stop(session, stop, paths["main.html"], 2)
        old_frame = None
        for item in (1, 2):
            stop = step(session, stop, "stepIn")
            variables, _ = template_stop(session, stop, paths["child.html"], 1)
            assert variables["item"]["value"] == str(item)
            assert stop.frame_id != old_frame
            old_frame = stop.frame_id
            stop = step(session, stop, "stepOut")
            if framework == "jinja":
                template_stop(session, stop, paths["main.html"], 1)
                stop = step(session, stop)
            template_stop(session, stop, paths["main.html"], 2 if item == 1 else 4)


@pytest.mark.parametrize("framework", ["jinja"])
def test_macro_invocation(render):
    with render({
        "main.html": "{{ value }}\n{% macro twice(number) %}\n{{ number }}\n"
        "{% endmacro %}\n{{ twice(value) }}\n{{ value }}\n",
    }) as (session, stop, paths, code):
        session.set_breakpoints(paths["main.html"], [])
        stop = step(session, stop)
        template_stop(session, stop, paths["main.html"], 2)
        stop = step(session, stop)
        template_stop(session, stop, paths["main.html"], 5)
        stop = step(session, stop, "stepIn")
        variables, _ = template_stop(session, stop, paths["main.html"], 3)
        assert variables["number"]["value"] == "40"
        stop = step(session, stop, "stepOut")
        template_stop(session, stop, paths["main.html"], 6)


def test_breakpoint_in_skipped_include(render):
    with render({
        "main.html": '{{ value }}\n{% include "child.html" %}\n{{ value }}\n',
        "child.html": "{{ value }}\n{{ value }}\n",
    }) as (session, stop, paths, code):
        session.set_breakpoints(paths["main.html"], [])
        # The child is observed lazily; its breakpoint must still interrupt next.
        session.ignore_unobserved.append(timeline.Event("breakpoint"))
        session.set_breakpoints(paths["child.html"], [2])
        stop = step(session, stop)
        template_stop(session, stop, paths["main.html"], 2)
        stop = step(session, stop, reason="breakpoint")
        template_stop(session, stop, paths["child.html"], 2)


def test_disabled_integration(render):
    with render({"main.html": "{{ value }}\n"}, enabled=False) as (
        session, stop, paths, code
    ):
        assert stop.frames[0] == some.dap.frame(code, "after_render")
        stop = step(session, stop)
        assert stop.frames[0]["name"] not in ("template", "Django Template")


def test_return_capture_does_not_call_repr(pyfile):
    @pyfile
    def code_to_debug():
        import debuggee
        debuggee.setup()

        class Incomplete:
            def __repr__(self):
                raise AssertionError("return capture must not execute repr")

        def make():
            return Incomplete()

        value = make()  # @call
        done = True  # @done
        assert done and isinstance(value, Incomplete)

    with debug.Session() as session:
        with runners.launch(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["call"])
        stop = session.wait_for_stop("breakpoint")
        stop = step(session, stop)
        assert stop.frames[0] == some.dap.frame(code_to_debug, "done")
        session.request_continue()
