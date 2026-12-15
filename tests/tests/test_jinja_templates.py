# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from collections import defaultdict
import asyncio
from contextlib import nullcontext
import gc
import sys
from threading import Event
from types import SimpleNamespace
import weakref

from jinja2 import Environment, FileSystemLoader, Template, TemplateSyntaxError
import pytest

from debugpy.common import messaging
from debugpy.server import api, frameworks
from debugpy.server.adapters._core import Adapter
from debugpy.server.frameworks.jinja2 import Jinja2Framework, _TemplateBinding
from debugpy.server.frameworks.templates import TemplateLocations
from debugpy.server.tracing import Breakpoint, Source, breakpoints
from debugpy.server.tracing._state import _cvar


@pytest.fixture
def framework(monkeypatch):
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(Breakpoint, "_any_site_packages_bps", False)
    monkeypatch.setattr(breakpoints, "_on_breakpoints_changed", lambda: None)
    events = []
    channel = SimpleNamespace(
        send_event=lambda *args: events.append(args), events=events
    )
    adapter = SimpleNamespace(
        channel=channel, _template_locations=TemplateLocations(channel)
    )
    framework = Jinja2Framework(adapter)
    yield framework
    adapter._template_locations.close()
    framework.deactivate()


def compile_template(text, filename="template.html", engine=None):
    engine = engine or Environment()
    code = engine.compile(text, filename=filename)
    return engine.template_class.from_code(engine, code, {})


@pytest.mark.parametrize("enable_async", [False, True])
@pytest.mark.parametrize("optimized", [False, True])
@pytest.mark.parametrize(
    "text,expected",
    [
        ("<h1>static</h1>\n\n{# comment #}\n", set()),
        ("{{ 1 + 2 }}\n", set()),
        ("static\n\n{{ value }}\nstatic after\n{{ other }}", {3, 5}),
        (
            "{% for item in items %}\n{{ item }}\n"
            "{% if item %}\n{{ value }}\n{% endif %}\n{% endfor %}",
            {1, 2, 3, 4},
        ),
        (
            "{% macro greet(name) %}\n{{ name }}\n{% endmacro %}\n{{ greet(value) }}",
            {1, 2, 4},
        ),
        ("{% block body %}\n{{ value }}\n{% endblock %}", {1, 2}),
        (
            '{% extends "base.html" %}\n{% block body %}{{ value }}{% endblock %}',
            {1, 2},
        ),
        (
            '{% extends "base.html" %}\n{% block body %}\n{{ value }}\n{% endblock %}',
            {1, 2, 3},
        ),
        ('{% include "unloaded.html" %}\n', {1}),
    ],
    ids=[
        "static", "constant", "variables", "control", "macro", "block",
        "inline-inherited-block", "inherited-block", "include",
    ],
)
def test_loaded_code_locations(framework, text, expected, optimized, enable_async):
    framework._patch_environment()
    template = compile_template(
        text, engine=Environment(optimized=optimized, enable_async=enable_async)
    )
    assert framework._locations.get(Source("template.html")) == expected
    assert framework._locations.get(Source("unloaded.html")) is None
    binding = framework._templates[template]
    for code, locations in binding.lines_by_code.items():
        assert code.co_firstlineno not in locations
    assert binding.executable_lines == expected


def test_runtime_uses_exact_anchors_and_observes_preloaded_code(framework):
    template = compile_template(
        "static\n{% macro greet(name) %}\n{{ name }}\n{% endmacro %}\n"
        "{{ greet(value) }}\n{% block body %}\n{{ value }}\n{% endblock %}"
    )
    assert framework._locations.get(Source("template.html")) is None
    observed = []

    def trace(frame, event, arg):
        if event == "line" and frame.f_code.co_filename == "template.html":
            source, line = framework.breakpoint_location(frame, frame.f_lineno)
            assert source == Source("template.html")
            observed.append((frame.f_code.co_name, line))
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        template.render(value="hello")
    finally:
        sys.settrace(previous)
    assert [location for location in observed if location[1] is not None] == [
        ("root", 2), ("root", 5), ("macro", 3), ("root", 6), ("block_body", 7)
    ]
    assert any(line is None for _, line in observed)
    assert framework._locations.get(Source("template.html")) == {2, 3, 5, 6, 7}


@pytest.mark.parametrize("locked", [False, True])
@pytest.mark.parametrize(
    "constructor_kind", ["current", "cached", "previous-session", "replaced-code"]
)
def test_generated_module_setup_is_not_a_template_location(
    framework, monkeypatch, locked, constructor_kind
):
    engine = Environment()
    code = engine.compile("{{ value }}", filename="template.html")
    original = vars(Template)["from_code"]
    cached_constructor = engine.template_class.from_code
    requested_code = code
    if constructor_kind == "replaced-code":
        requested_code = code.replace()

        def from_code(cls, environment, unused_code, *args, **kwargs):
            return original.__get__(None, cls)(environment, code, *args, **kwargs)

        monkeypatch.setattr(Template, "from_code", classmethod(from_code))
    elif constructor_kind == "previous-session":
        framework._patch_environment()
        framework.deactivate()
        framework = Jinja2Framework(framework._adapter)
    framework._patch_environment()
    constructor = (
        cached_constructor if constructor_kind in ("cached", "previous-session")
        else engine.template_class.from_code
    )
    observed = []

    def trace(frame, event, arg):
        if event == "line" and frame.f_code is code:
            observed.append(framework.breakpoint_location(frame, frame.f_lineno))
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        with _cvar if locked else nullcontext():
            template = constructor(engine, requested_code, {})
    finally:
        sys.settrace(previous)
        framework.deactivate()
    assert observed
    assert all(location == (Source("template.html"), None) for location in observed)
    assert template.render(value="hello") == "hello"


@pytest.mark.parametrize(
    "namespace_kind,constructor_helper,locked",
    [
        ("anonymous", False, False),
        ("anonymous", True, False),
        ("named", False, False),
        ("named", True, False),
        ("template-placeholder", False, False),
        ("template-placeholder", True, False),
        ("template-placeholder", True, True),
    ],
)
def test_python_exec_with_environment_global_is_not_a_template_location(
    framework, namespace_kind, locked, constructor_helper
):
    framework._patch_environment()
    code = compile("value = 41\nanswer = value + 1", "application.py", "exec")
    namespace = {"environment": Environment(), "__file__": "application.py"}
    if namespace_kind == "named":
        namespace["__name__"] = "application"
    elif namespace_kind == "template-placeholder":
        namespace["__jinja_template__"] = object()
    observed = []

    def trace(frame, event, arg):
        if event == "line" and frame.f_code is code:
            observed.append(framework.breakpoint_location(frame, frame.f_lineno))
        return trace

    def from_code(code, namespace):
        exec(code, namespace)

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        with _cvar if locked else nullcontext():
            if constructor_helper:
                from_code(code, namespace)
            else:
                exec(code, namespace)
    finally:
        sys.settrace(previous)
    assert namespace["answer"] == 42
    assert observed == [None, None]


def test_failed_activation_leaves_python_execution_unchanged(framework, monkeypatch):
    monkeypatch.setitem(sys.modules, "jinja2", None)
    framework.activate()
    assert not framework._active
    frame = SimpleNamespace(
        f_code=compile("environment = 'development'", "app.py", "exec"),
        f_globals={"__name__": "__main__", "environment": "development"},
    )
    assert framework.breakpoint_location(frame, 1) is None


@pytest.mark.parametrize("enable_async", [False, True])
def test_delegation_binds_once_per_block_invocation(framework, enable_async):
    engine = Environment(enable_async=enable_async)
    template = compile_template(
        "{% for item in items %}\n{% block body %}\n{{ value }}\n{% endblock %}\n"
        "{% endfor %}",
        engine=engine,
    )
    observed = []

    def trace(frame, event, arg):
        if event == "line" and frame.f_code.co_filename == "template.html":
            _, line = framework.breakpoint_location(frame, frame.f_lineno)
            if line is not None:
                observed.append(line)
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        if enable_async:
            asyncio.run(template.render_async(items=[1, 2], value="hello"))
        else:
            template.render(items=[1, 2], value="hello")
    finally:
        sys.settrace(previous)
    assert observed == [1, 2, 3, 1, 2, 3, 1]


def render_template_locations(template, **variables):
    binding = _TemplateBinding(template)
    observed = []

    def trace(frame, event, arg):
        if event == "line":
            line = binding.lines_by_code.get(frame.f_code, {}).get(frame.f_lineno)
            if line is not None:
                observed.append(line)
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        if template.environment.is_async:
            asyncio.run(template.render_async(**variables))
        else:
            template.render(**variables)
    finally:
        sys.settrace(previous)
    return binding, observed


@pytest.mark.parametrize("enable_async", [False, True])
@pytest.mark.parametrize(
    "call_block,body_line,optimized",
    [
        ("{% call wrap() %}\n{{ item }}\n{% endcall %}", 6, True),
        ("{% call wrap() %}{{ item }}{% endcall %}", None, True),
        ("{% call\nwrap() %}\n{{ item }}\n{% endcall %}", 7, True),
        ("{% call\nwrap() %}{{ item }}{% endcall %}", 6, True),
        ("{% call wrap() %}{% endcall %}", None, True),
        ("{% call wrap() %}\nstatic\n{% endcall %}", None, True),
        ("{% call wrap() %}\n{{ item }}\n{% endcall %}", 6, False),
    ],
    ids=["multiline", "inline", "split-tag", "split-inline", "empty", "static", "unoptimized"],
)
def test_call_blocks_bind_once_per_invocation(
    monkeypatch, enable_async, optimized, call_block, body_line
):
    engine = Environment(enable_async=enable_async, optimized=optimized)
    template = compile_template(
        "{% macro wrap() %}\n{{ caller() }}\n{% endmacro %}\n"
        "{% for item in items %}\n" + call_block + "\n{% endfor %}",
        engine=engine,
    )

    def unexpected_compile(*args, **kwargs):
        pytest.fail("Loaded template bindings must not recompile source")

    monkeypatch.setattr(engine, "compile", unexpected_compile)
    iteration = [4, 5, 2] + ([] if body_line is None else [body_line])
    expected = [1] + iteration * 2 + [4]
    binding, observed = render_template_locations(template, items=[1, 2])
    assert observed == expected
    assert binding.executable_lines == set(expected)
    root_locations = binding.lines_by_code[template.root_render_func.__code__]
    assert list(root_locations.values()).count(5) == 1


@pytest.mark.parametrize("enable_async", [False, True])
@pytest.mark.parametrize(
    "body,expected",
    [
        (
            "{% call wrap() %}\n{% call wrap() %}\n{{ value }}\n"
            "{% endcall %}\n{% endcall %}",
            [1, 4, 2, 5, 2, 6],
        ),
        (
            "{% call wrap() %}\n{% macro greet(name) %}\n{{ name }}\n"
            "{% endmacro %}\n{{ greet(value) }}\n{% endcall %}",
            [1, 4, 2, 5, 8, 6],
        ),
        (
            "{% call wrap() %}\n{% for item in items %}{{ item }}\n"
            "{% endfor %}\n{% endcall %}",
            [1, 4, 2, 5, 5, 5],
        ),
        (
            "{% if value %}{% call wrap() %}\n{{ value }}\n"
            "{% endcall %}{% endif %}",
            [1, 4, 4, 2, 5],
        ),
    ],
    ids=["nested-call", "nested-macro", "body-loop", "same-line-branch"],
)
def test_call_blocks_preserve_other_anchors(enable_async, body, expected):
    template = compile_template(
        "{% macro wrap() %}\n{{ caller() }}\n{% endmacro %}\n" + body,
        engine=Environment(enable_async=enable_async),
    )
    binding, observed = render_template_locations(
        template, items=[1, 2], value="hello"
    )
    assert observed == expected
    assert binding.executable_lines == set(expected)


@pytest.mark.parametrize("enable_async", [False, True])
@pytest.mark.parametrize(
    "prefix,suffix,leading,call_line",
    [
        ("", "", [], 1),
        ("{% block body %}\n", "\n{% endblock %}", [1], 2),
        (
            "{% macro render() %}\n",
            "\n{% endmacro %}\n{{ render() }}",
            [1, 5],
            2,
        ),
    ],
    ids=["root", "block", "macro"],
)
def test_call_blocks_sharing_a_line_keep_their_own_anchors(
    enable_async, prefix, suffix, leading, call_line,
):
    template = compile_template(
        prefix
        + "{% call wrap() %}first{% endcall %}{% if flag %}{% call wrap() %}\n"
        "{{ value }}{% endcall %}{% endif %}"
        + suffix,
        engine=Environment(enable_async=enable_async),
    )
    for flag in (False, True, False):
        binding, observed = render_template_locations(
            template, flag=flag, value="second", wrap=lambda caller: caller(),
        )
        expected = leading + [call_line]
        if flag:
            expected += [call_line, call_line + 1]
        assert observed == expected
        assert binding.executable_lines == set(leading + [call_line, call_line + 1])


@pytest.mark.parametrize("enable_async", [False, True])
def test_call_block_body_can_execute_more_than_once(enable_async):
    template = compile_template(
        "{% macro wrap() %}\n{% for item in items %}\n{{ caller(item) }}\n"
        "{% endfor %}\n{% endmacro %}\n"
        "{% call(value) wrap() %}\n{{ value }}\n{% endcall %}",
        engine=Environment(enable_async=enable_async),
    )
    binding, observed = render_template_locations(template, items=[1, 2])
    assert observed == [1, 6, 2, 3, 7, 2, 3, 7, 2]
    assert binding.executable_lines == {1, 2, 3, 6, 7}


@pytest.mark.parametrize("enable_async", [False, True])
@pytest.mark.parametrize("inline_block", [False, True])
def test_call_blocks_preserve_inherited_block_headers(enable_async, inline_block):
    engine = Environment(enable_async=enable_async)
    base = compile_template(
        "{% block body %}base{% endblock %}", filename="base.html", engine=engine
    )
    template = compile_template(
        "{% extends base %}\n{% macro wrap() %}\n{{ caller() }}\n"
        "{% endmacro %}\n{% block body %}"
        + ("" if inline_block else "\n")
        + "{% call wrap() %}\n{{ value }}\n{% endcall %}\n{% endblock %}",
        engine=engine,
    )
    binding, observed = render_template_locations(
        template, base=base, value="hello"
    )
    expected = (
        [1, 2, 5] + ([] if inline_block else [6])
        + [3, 6 if inline_block else 7]
    )
    assert observed == expected
    assert binding.executable_lines == set(expected)


def test_load_hooks_record_once_and_do_not_retain_templates(framework, tmp_path, monkeypatch):
    path = tmp_path / "template.html"
    path.write_text("{{ value }}")
    engine = Environment(loader=FileSystemLoader(str(tmp_path)), cache_size=0)
    framework._patch_environment()
    records = []
    record = framework._locations.record

    def record_once(source, lines, *, generation):
        records.append(lines)
        record(source, lines, generation=generation)

    monkeypatch.setattr(framework._locations, "record", record_once)
    template = engine.get_template("template.html")
    assert records == [frozenset({1})]
    reference = weakref.ref(template)
    del template
    gc.collect()
    assert reference() is None
    assert len(framework._templates) == 0
    assert framework._locations.get(Source(str(path))) == {1}


def test_reload_replaces_locations_without_reverting_on_old_observations(framework):
    framework._patch_environment()
    source = Source("template.html")
    bp = Breakpoint(1, source, 1, is_template=True, channel=framework._adapter.channel)
    old = compile_template("{{ value }}")
    assert bp.verified
    new = compile_template("\n{{ value }}")
    assert framework._locations.get(source) == {2}
    assert not bp.verified
    assert bp.message == "No executable code at this template line."
    framework._on_template_loaded(old, generation=0)
    framework._on_template_loaded(new, generation=0)
    assert framework._locations.get(source) == {2}
    assert len(framework._adapter.channel.events) == 2


@pytest.mark.parametrize("hashable", [False, True])
def test_custom_templates_are_tracked_by_identity(framework, hashable):
    class CustomTemplate(Template):
        def __eq__(self, other):
            return isinstance(other, CustomTemplate)

    if hashable:
        CustomTemplate.__hash__ = lambda self: 0

    engine = Environment()
    engine.template_class = CustomTemplate
    framework._patch_environment()
    old = compile_template("{{ value }}", engine=engine)
    new = compile_template("\n{{ value }}", engine=engine)
    assert framework._templates[old] is not framework._templates[new]
    assert framework._templates[old].executable_lines == {1}
    assert framework._templates[new].executable_lines == {2}
    assert framework._locations.get(Source("template.html")) == {2}
    binding, observed = render_template_locations(new, value="hello")
    assert binding.executable_lines == {2}
    assert observed == [2]
    assert len(framework._templates) == 2
    reference = weakref.ref(old)
    del old
    gc.collect()
    assert reference() is None
    assert len(framework._templates) == 1


def test_anonymous_template_locations_are_not_bound_by_display_name(framework):
    framework._patch_environment()
    template = Environment().from_string("{{ value }}")
    binding = framework._templates[template]
    assert binding.executable_lines == {1}
    assert Breakpoint.at(binding.source, 1) == []
    assert binding.source not in Breakpoint._at
    assert framework._locations.get(binding.source) is None
    assert framework._locations.get(Source("<template>")) is None
    with pytest.raises(TemplateSyntaxError):
        compile_template("{% invalid_tag %}")
    assert framework._locations.get(Source("template.html")) is None


def test_reset_retires_hooks_and_cache_on_reused_adapter(framework, monkeypatch):
    adapter = Adapter.__new__(Adapter)
    adapter.channel = framework._adapter.channel
    adapter._template_locations = framework._locations
    adapter._template_sources = framework._template_sources
    adapter._execution = SimpleNamespace(supports_data_breakpoints=False)
    adapter._tracer = SimpleNamespace(
        break_on_system_exit=None, cancel_main_thread_interrupt=lambda: None,
        _trace_paths={}, configure_debugger_properties=lambda properties: None,
        reset_session_events=lambda: None,
    )
    framework._adapter = adapter
    monkeypatch.setattr(frameworks, "_active_framework", framework)
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(Adapter, "connected_event", Event())
    monkeypatch.setattr(api._settrace, "called", True)
    originals = (
        Environment.get_template, Environment._load_template,
        vars(Template)["_from_namespace"],
    )
    framework._patch_environment()
    old_from_namespace = Template._from_namespace
    source = Source("template.html")
    old = compile_template("{{ value }}")
    assert framework._locations.get(source) == {1}
    adapter._reset_session_state()
    assert (
        Environment.get_template, Environment._load_template,
        vars(Template)["_from_namespace"],
    ) == originals
    assert frameworks.get_active_framework() is None
    assert not framework._locations.active
    assert framework._template_sources.content(source) is None
    request = messaging.Request(
        adapter.channel, 1, "initialize", messaging.MessageDict(None, {})
    )
    adapter.initialize_request(request)
    assert adapter._template_locations is not framework._locations
    assert adapter._template_sources is not framework._template_sources
    bp = Breakpoint(1, source, 1, is_template=True, channel=adapter.channel)
    old_from_namespace(old.environment, dict(old.root_render_func.__globals__), {})
    assert not bp.verified
    assert adapter._template_locations.get(source) is None
    assert adapter.channel.events == []


def test_reactivation_restores_descriptors_without_stacking_hooks(framework, monkeypatch):
    monkeypatch.setattr(frameworks, "_active_framework", framework)
    adapter = framework._adapter
    original = vars(Template)["_from_namespace"]
    framework._patch_environment()
    try:
        frameworks.activate({"jinja": True}, adapter)
        assert frameworks.get_active_framework() is not framework
        assert not framework._active
        compile_template("{{ value }}")
        assert len(framework._templates) == 0
        frameworks.activate({}, adapter)
        assert vars(Template)["_from_namespace"] is original
    finally:
        frameworks.deactivate(adapter)


def test_deactivation_preserves_later_hook_owners(framework):
    original = Environment.get_template
    framework._patch_environment()

    def other_hook(*args, **kwargs):
        pytest.fail("This hook should not be called")

    try:
        Environment.get_template = other_hook
        framework.deactivate()
        assert Environment.get_template is other_hook
    finally:
        Environment.get_template = original
