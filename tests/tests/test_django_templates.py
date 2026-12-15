# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from collections import defaultdict
from contextlib import nullcontext
import gc
from types import SimpleNamespace
import weakref

from django.template import Context, Engine, Library, Origin, Template, base
from django.template.base import Node, NodeList, TextNode, Token, TokenType
import pytest

from debugpy.common import messaging
from debugpy.common.typing import override
from debugpy.server import frameworks
from debugpy.server.adapters._core import Adapter
from debugpy.server.frameworks.django import DjangoFramework
from debugpy.server.frameworks.templates import TemplateLocations
from debugpy.server.tracing import Breakpoint, Source, breakpoints
from debugpy.server.tracing._state import _cvar, drain_tracing_callbacks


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
    framework = DjangoFramework(adapter)
    yield framework
    adapter._template_locations.close()
    framework.deactivate()


def compile_template(text, name="template.html", engine=None):
    return Template(text, origin=Origin(name), engine=engine or Engine())


@pytest.fixture
def partial_engine():
    if not hasattr(base, "PartialTemplate"):
        pytest.skip("Django template partials are unavailable")
    return Engine(
        loaders=[
            (
                "django.template.loaders.cached.Loader",
                [
                    (
                        "django.template.loaders.locmem.Loader",
                        {
                            "parts.html": (
                                '{% extends "base.html" %}\n'
                                "{% partialdef greeting %}\n"
                                "{{ value }}\n"
                                "{% endpartialdef %}\n"
                                "{% partialdef sibling %}\n"
                                "{{ other }}\n"
                                "{% endpartialdef %}\n"
                            ),
                            "base.html": "base",
                        },
                    ),
                ],
            )
        ]
    )


@pytest.fixture
def custom_engine(monkeypatch):
    from debugpy.server.tracing.tracer import tracer

    class DelegatingNode(Node):
        def __eq__(self, other):
            raise AssertionError("Node tracking must use identity")

        @override
        def render_annotated(self, context):
            return super().render_annotated(context)

        @override
        def render(self, context):
            return context["value"]

    class BypassingNode(DelegatingNode):
        @override
        def render_annotated(self, context):
            return self.render(context)

    library = Library()
    library.tag("delegating", lambda parser, token: DelegatingNode())
    library.tag("bypassing", lambda parser, token: BypassingNode())
    engine = Engine()
    engine.template_builtins.append(library)
    monkeypatch.setattr(tracer, "_this_thread", lambda: None)
    return engine


@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize(
    "text,expected",
    [
        ("<h1>static</h1>\n\n{# comment #}\n", set()),
        ("{% comment %}\n{{ ignored }}\n{% endcomment %}\n", set()),
        ("text\n{{ value }}\n{{ value }} {{ other }}\n", {2, 3}),
        (
            "{% if enabled %}\n"
            "{{ value }}\n"
            "{% elif other %}\n"
            "{{ other }}\n"
            "{% else %}\n"
            "{{ fallback }}\n"
            "{% endif %}\n",
            {1, 2, 4, 6},
        ),
        (
            "{% for value in values %}\n"
            "{% with item=value %}\n"
            "{{ item }}\n"
            "{% endwith %}\n"
            "{% empty %}\n"
            "{{ fallback }}\n"
            "{% endfor %}\n",
            {1, 2, 3, 6},
        ),
        ('{% include "unloaded.html" %}\n', {1}),
    ],
    ids=["static", "comments", "variables", "if", "for", "include"],
)
def test_compilation_records_only_executable_nodes(framework, text, expected, debug):
    framework._patch_template_rendering()
    compile_template(text, engine=Engine(debug=debug))
    assert framework._locations.get(Source("template.html")) == expected
    assert framework._locations.get(Source("unloaded.html")) is None


@pytest.mark.parametrize("observed,complete,expected", [
    (None, False, [1, 2]),
    ({1}, False, [1, 2]),
    ({1}, True, [1]),
    ({1, 2}, True, [1, 2]),
], ids=["runtime-fallback", "partial", "authoritative-negative", "known-anchors"])
def test_step_candidates_respect_executable_observations(
    framework, monkeypatch, observed, complete, expected
):
    from debugpy.server.tracing.tracer import tracer

    template = compile_template("{{ value }}\n{{ value }}")
    source = Source("template.html")
    framework._patch_template_rendering()
    if observed is not None:
        framework._locations.record(source, observed, complete=complete)
    thread = SimpleNamespace(is_traced=True)
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    candidates = []
    monkeypatch.setattr(tracer._step_manager, "get_step", lambda thread: None)
    monkeypatch.setattr(
        tracer._step_manager, "check_step_completion",
        lambda thread, frame, location, **kwargs: candidates.append(location.line) or False,
    )
    # Exercise actual node hooks without Template._render supplying a new
    # authoritative observation over the selected missing/partial/complete set.
    template.nodelist.render(Context({"value": "rendered"}))
    assert candidates == expected


def test_custom_node_runtime_proof_is_a_step_candidate(
    framework, custom_engine, monkeypatch
):
    from debugpy.server.tracing.tracer import tracer

    framework._patch_template_rendering()
    template = compile_template("{% delegating %}", engine=custom_engine)
    source = Source("template.html")
    assert framework._locations.get(source) == set()
    thread = SimpleNamespace(is_traced=True)
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    candidates = []
    monkeypatch.setattr(tracer._step_manager, "get_step", lambda thread: None)
    monkeypatch.setattr(
        tracer._step_manager, "check_step_completion",
        lambda thread, frame, location, **kwargs: candidates.append(location.line) or False,
    )
    assert template.render(Context({"value": "rendered"})) == "rendered"
    assert candidates == [1]
    assert framework._locations.get(source) == {1}


def test_trace_patterns_exclude_and_reactivate_template(framework, monkeypatch, tmp_path):
    from debugpy.server.debugger_properties import DEFAULT_DEBUGGER_PROPERTIES
    from debugpy.server.tracing.tracer import tracer

    filename = str(tmp_path / "excluded.html")
    template = compile_template("{{ value }}", name=filename)
    source = Source(filename)
    framework._patch_template_rendering()
    bp = Breakpoint(
        1, source, 1, is_template=True, template_lines=framework._locations.get(source),
        channel=framework._adapter.channel,
    )
    thread = SimpleNamespace(is_traced=True, synthetic_frames=[])
    stops = []
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(tracer._step_manager, "get_step", lambda thread: None)
    monkeypatch.setattr(tracer._step_manager, "check_step_completion", lambda *args, **kwargs: False)
    monkeypatch.setattr(
        tracer, "_begin_stop",
        lambda thread, reason, bps, **kwargs: stops.append(kwargs["trace_path"]) or object(),
    )
    monkeypatch.setattr(tracer, "_suspend_this_thread", lambda *args: None)
    monkeypatch.setattr(tracer, "_debugger_properties", DEFAULT_DEBUGGER_PROPERTIES.update({
        "dontTraceStartPatterns": [], "dontTraceEndPatterns": ["excluded.html"],
    }))
    assert template.render(Context({"value": "rendered"})) == "rendered"
    assert stops == []
    assert bp.hit_count == 0
    assert thread.synthetic_frames == []
    monkeypatch.setattr(tracer, "_debugger_properties", DEFAULT_DEBUGGER_PROPERTIES)
    assert template.render(Context({"value": "rendered"})) == "rendered"
    assert stops == [source.path]
    assert bp.hit_count == 1


def test_inheritance_tracks_rendered_block_bodies(framework, monkeypatch):
    engine = Engine(
        loaders=[
            (
                "django.template.loaders.cached.Loader",
                [
                    (
                        "django.template.loaders.locmem.Loader",
                        {
                            "child.html": (
                                '{% extends "base.html" %}\n'
                                "{{ ignored }}\n"
                                "{% block content %}\n"
                                "{{ value }}\n"
                                "{% endblock %}\n"
                            ),
                            "base.html": (
                                "{% block content %}\n"
                                "{{ default }}\n"
                                "{% endblock %}\n"
                                "{% include included %}\n"
                            ),
                            "included.html": "\n{{ included_value }}\n",
                        },
                    ),
                ],
            )
        ]
    )
    # All three objects predate debugger activation.
    child, parent, included = (
        engine.get_template(name)
        for name in ("child.html", "base.html", "included.html")
    )
    framework._patch_template_rendering()
    rendered = []
    monkeypatch.setattr(
        framework,
        "_on_render_node",
        lambda node, context: rendered.append((node.origin.name, node.token.lineno)),
    )
    child.render(
        Context(
            {
                "value": "child",
                "included": included,
                "included_value": "include",
            }
        )
    )
    assert framework._locations.get(Source("child.html")) == {1, 4}
    assert framework._locations.get(Source("base.html")) == {1, 2, 4}
    assert framework._locations.get(Source("included.html")) == {2}
    assert ("child.html", 2) not in rendered
    assert ("child.html", 3) not in rendered
    assert ("child.html", 4) in rendered
    assert ("base.html", 1) in rendered
    assert ("included.html", 2) in rendered
    assert parent in framework._observed_templates


def test_custom_child_nodelists_and_origins(framework):
    class ParentNode(Node):
        child_nodelists = ("body",)

    class BypassedNode(Node):
        def render_annotated(self, context):
            return ""

    template = compile_template("")
    parent = ParentNode()
    parent.token = Token(TokenType.BLOCK, "custom", lineno=1)
    child = Node()
    child.origin = Origin("other.html")
    child.token = Token(TokenType.VAR, "value", lineno=7)
    bypassed = BypassedNode()
    bypassed.token = Token(TokenType.BLOCK, "bypassed", lineno=2)
    parent.body = NodeList([child, parent])  # Defensive cycle handling.
    nodes = NodeList([parent, bypassed, TextNode("static")])
    framework._on_template_compiled(template, nodes)
    assert framework._locations.get(Source("template.html")) == {1}
    assert framework._locations.get(Source("other.html")) == {7}


def test_render_observes_precompiled_template_only_once(framework, monkeypatch):
    template = compile_template("{{ value }}")
    source = Source(template.origin.name)
    assert framework._locations.get(source) is None
    framework._patch_template_rendering()
    template.render(Context())
    assert framework._locations.get(source) == {1}

    def unexpected_record(*args):
        pytest.fail("Rendering an observed template must not traverse it again")

    monkeypatch.setattr(framework, "_on_template_compiled", unexpected_record)
    template.render(Context())
    reference = weakref.ref(template)
    del template
    gc.collect()
    assert reference() is None


def test_preloaded_standalone_partials_verify_only_observed_bodies(
    framework, partial_engine, monkeypatch
):
    from debugpy.server import tracing
    from debugpy.server.tracing.tracer import tracer

    greeting, sibling = (
        partial_engine.get_template("parts.html#" + name)
        for name in ("greeting", "sibling")
    )
    framework._patch_template_rendering()
    source = Source(greeting.origin.name)
    bps = [
        Breakpoint(
            index, source, line, is_template=True, channel=framework._adapter.channel
        )
        for index, line in enumerate((3, 6, 4), 1)
    ]
    stops = []
    thread = SimpleNamespace(is_traced=True, synthetic_frames=[])
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(tracer._step_manager, "get_step", lambda thread: None)
    monkeypatch.setattr(
        tracer._step_manager, "check_step_completion", lambda *args, **kwargs: False
    )

    def begin_stop(thread, reason, hit_bps, **kwargs):
        assert all(bp.verified for bp in hit_bps)
        assert not _cvar._is_owned()
        assert len(framework._adapter.channel.events) == len(stops) + 1
        stops.append((reason, tuple(hit_bps)))
        return object()

    monkeypatch.setattr(tracer, "_begin_stop", begin_stop)
    monkeypatch.setattr(tracer, "_suspend_this_thread", lambda *args: None)
    monkeypatch.setattr(tracing, "_on_breakpoints_changed", lambda: None)
    assert greeting.render(Context({"value": "greeting"})) == "\ngreeting\n"
    assert framework._locations.get(source) == {3}
    assert bps[0].verified
    assert all(
        bp.message == "Waiting for template to be loaded to verify breakpoint."
        for bp in bps[1:]
    )
    cached = Breakpoint(
        4, source, 3, is_template=True,
        template_lines=framework._locations.get(source),
        channel=framework._adapter.channel,
    )
    assert cached.verified
    assert sibling.render(Context({"other": "sibling"})) == "\nsibling\n"
    assert framework._locations.get(source) == {3, 6}
    assert bps[1].verified
    assert not bps[2].verified
    assert stops == [("breakpoint", (bps[0],)), ("breakpoint", (bps[1],))]

    # Seeing the owner now supplies negative evidence as well as both bodies.
    framework._on_template_render(partial_engine.get_template("parts.html"))
    assert framework._locations.get(source) == {1, 3, 6}
    assert bps[2].message == "No executable code at this template line."


def test_compilation_observes_partials_outside_inherited_blocks(
    framework, partial_engine, monkeypatch
):
    framework._patch_template_rendering()
    greeting = partial_engine.get_template("parts.html#greeting")
    sibling = partial_engine.get_template("parts.html#sibling")
    source = Source(greeting.origin.name)
    assert framework._locations.get(source) == {1, 3, 6}
    assert framework._locations.get(Source("base.html")) is None
    assert greeting in framework._observed_templates
    assert sibling in framework._observed_templates

    def unexpected_record(*args, **kwargs):
        pytest.fail("An associated partial must not replace its owner's locations")

    monkeypatch.setattr(framework, "_on_template_compiled", unexpected_record)
    assert greeting.render(Context({"value": "greeting"})) == "\ngreeting\n"
    assert sibling.render(Context({"other": "sibling"})) == "\nsibling\n"
    assert framework._locations.get(source) == {1, 3, 6}


@pytest.mark.parametrize("preloaded", [False, True])
def test_standalone_partial_custom_node_confirms_runtime_location(
    framework, partial_engine, custom_engine, preloaded
):
    if not preloaded:
        framework._patch_template_rendering()
    partial = compile_template(
        '{% extends "base.html" %}\n'
        "{% partialdef greeting %}\n"
        "{% delegating %}\n"
        "{% endpartialdef %}",
        engine=custom_engine,
    ).extra_data["partials"]["greeting"]
    partial.engine = custom_engine
    framework._patch_template_rendering()
    source = Source("template.html")
    bp = Breakpoint(
        1, source, 3, is_template=True, template_lines=framework._locations.get(source),
        channel=framework._adapter.channel,
    )
    assert not bp.verified
    assert partial.render(Context({"value": "greeting"})) == "\ngreeting\n"
    assert bp.verified
    assert framework._locations.get(source) == ({3} if preloaded else {1, 3})
    assert framework._adapter.channel.events == [
        ("breakpoint", {"reason": "changed", "breakpoint": bp.__getstate__()})
    ]


def test_preloaded_partial_custom_node_proofs_union(
    framework, partial_engine, custom_engine
):
    owner = compile_template(
        "{% partialdef first %}\n{% delegating %}\n{% endpartialdef %}\n"
        "{% partialdef second %}\n{% delegating %}\n{% endpartialdef %}",
        engine=custom_engine,
    )
    partials = list(owner.extra_data["partials"].values())
    for partial in partials:
        partial.engine = custom_engine
    framework._patch_template_rendering()
    source = Source("template.html")
    bps = [
        Breakpoint(index, source, line, is_template=True, channel=framework._adapter.channel)
        for index, line in enumerate((2, 5), 1)
    ]
    for partial, bp in zip(partials, bps):
        assert partial.render(Context({"value": "rendered"})) == "\nrendered\n"
        assert bp.verified
    lines = framework._locations.get(source)
    assert lines == {2, 5}
    assert not lines.complete
    assert framework._adapter.channel.events == [
        ("breakpoint", {"reason": "changed", "breakpoint": bp.__getstate__()})
        for bp in bps
    ]


@pytest.mark.parametrize("preloaded", [False, True])
def test_stale_partial_cannot_revive_obsolete_generation(
    framework, partial_engine, custom_engine, preloaded
):
    if not preloaded:
        framework._patch_template_rendering()
    old = compile_template(
        "{% partialdef greeting %}\n{% delegating %}\n{% endpartialdef %}",
        engine=custom_engine,
    ).extra_data["partials"]["greeting"]
    old.engine = custom_engine
    source = Source("template.html")
    framework._patch_template_rendering()
    current = compile_template("{{ value }}")
    bp = Breakpoint(
        1, source, 2, is_template=True, template_lines=framework._locations.get(source),
        channel=framework._adapter.channel,
    )
    assert old.render(Context({"value": "old"})) == "\nold\n"
    assert current.render(Context({"value": "current"})) == "current"
    assert framework._locations.get(source) == {1}
    assert not bp.verified
    assert framework._adapter.channel.events == []


@pytest.mark.parametrize("partial_first", [False, True])
def test_preloaded_partial_does_not_extend_complete_generation_zero(
    framework, partial_engine, custom_engine, partial_first
):
    old = compile_template(
        "{% partialdef greeting %}\n{% delegating %}\n{% endpartialdef %}",
        engine=custom_engine,
    ).extra_data["partials"]["greeting"]
    old.engine = custom_engine
    current = compile_template("{{ value }}")
    framework._patch_template_rendering()
    if partial_first:
        assert old.render(Context({"value": "old"})) == "\nold\n"
    else:
        assert current.render(Context({"value": "current"})) == "current"
    source = Source("template.html")
    bp = Breakpoint(
        1, source, 2, is_template=True, template_lines=framework._locations.get(source),
        channel=framework._adapter.channel,
    )
    assert bp.verified is partial_first
    if partial_first:
        assert current.render(Context({"value": "current"})) == "current"
    assert old.render(Context({"value": "old"})) == "\nold\n"
    assert framework._locations.get(source) == {1}
    assert not bp.verified
    assert framework._adapter.channel.events == (
        [("breakpoint", {"reason": "changed", "breakpoint": bp.__getstate__()})]
        if partial_first else []
    )


def test_partial_observations_use_weak_identity_keys(framework, partial_engine):
    class CustomPartial(base.PartialTemplate):
        def __eq__(self, other):
            raise AssertionError("Partial tracking must use identity")

        def __hash__(self):
            raise AssertionError("Partial tracking must not hash the referent")

    def wrap(name):
        original = partial_engine.get_template("parts.html#" + name)
        partial = CustomPartial(original.nodelist, original.origin, name)
        partial.engine = partial_engine
        return partial

    greeting, sibling = wrap("greeting"), wrap("sibling")
    framework._patch_template_rendering()
    assert greeting.render(Context({"value": "greeting"})) == "\ngreeting\n"
    assert sibling.render(Context({"other": "sibling"})) == "\nsibling\n"
    assert framework._locations.get(Source(greeting.origin.name)) == {3, 6}
    assert len(framework._observed_templates) == 2
    reference = weakref.ref(greeting)
    del greeting
    gc.collect()
    assert reference() is None
    assert len(framework._observed_templates) == 1


def test_partial_observation_is_deferred_and_retired_callbacks_are_inert(
    framework, partial_engine
):
    greeting = partial_engine.get_template("parts.html#greeting")
    framework._patch_template_rendering()
    source = Source(greeting.origin.name)
    bp = Breakpoint(1, source, 3, is_template=True, channel=framework._adapter.channel)
    original_send = framework._adapter.channel.send_event

    def send_event(*args):
        assert not _cvar._is_owned()
        original_send(*args)

    framework._adapter.channel.send_event = send_event
    with drain_tracing_callbacks():
        with _cvar:
            assert greeting.render(Context({"value": "first"})) == "\nfirst\n"
        assert not bp.verified
    assert bp.verified
    assert bp.hit_count == 0

    sibling = partial_engine.get_template("parts.html#sibling")
    with drain_tracing_callbacks():
        with _cvar:
            assert sibling.render(Context({"other": "sibling"})) == "\nsibling\n"
        framework._locations.close()
        framework.deactivate()
    assert len(framework._adapter.channel.events) == 1
    assert len(framework._observed_templates) == 0


def test_partial_hooks_restore_only_the_owned_wrapper(
    framework, partial_engine, monkeypatch
):
    original = base.PartialTemplate._render
    framework._patch_template_rendering()
    framework.deactivate()
    assert base.PartialTemplate._render is original
    framework._active = True
    framework._patch_template_rendering()

    def external_render(self, context):
        return original(self, context)

    monkeypatch.setattr(base.PartialTemplate, "_render", external_render)
    framework.deactivate()
    assert base.PartialTemplate._render is external_render


def test_older_django_still_installs_template_hooks(framework, monkeypatch):
    monkeypatch.delattr(base, "PartialTemplate", raising=False)
    framework._patch_template_rendering()
    compile_template("{{ value }}")
    assert framework._locations.get(Source("template.html")) == {1}


@pytest.mark.parametrize("operation", ["record", "confirm"])
def test_incomplete_observations_require_generation_zero(framework, operation):
    source = Source("parts.html")
    locations = framework._locations
    locations.record(source, {3}, complete=False)
    update = getattr(locations, operation)
    value = {6} if operation == "record" else 6
    with pytest.raises(
        ValueError, match="Incomplete template observations require generation zero"
    ):
        update(source, value, generation=1, complete=False)
    lines = locations.get(source)
    assert lines is not None
    assert lines == {3}
    assert not lines.complete
    assert framework._adapter.channel.events == []
    locations.close()
    update(source, value, generation=1, complete=False)
    assert locations.get(source) is None


def test_reload_revalidates_and_does_not_union_old_locations(framework):
    framework._patch_template_rendering()
    source = Source("template.html")
    bp = Breakpoint(1, source, 1, is_template=True, channel=framework._adapter.channel)
    old = compile_template("{{ value }}")
    assert bp.verified
    new = compile_template("\n{{ value }}")
    assert framework._locations.get(source) == {2}
    assert not bp.verified
    assert bp.message == "No executable code at this template line."
    old.render(Context())
    new.render(Context())
    assert framework._locations.get(source) == {2}
    assert len(framework._adapter.channel.events) == 2


@pytest.mark.parametrize("hashable", [False, True])
@pytest.mark.parametrize("preloaded", [False, True])
def test_custom_templates_are_tracked_by_identity(framework, hashable, preloaded):
    class CustomTemplate(Template):
        def __eq__(self, other):
            return isinstance(other, CustomTemplate)

    if hashable:
        CustomTemplate.__hash__ = lambda self: 0

    if not preloaded:
        framework._patch_template_rendering()
    engine = Engine()
    old = CustomTemplate("{{ value }}", origin=Origin("old.html"), engine=engine)
    new = CustomTemplate("\n{{ value }}", origin=Origin("new.html"), engine=engine)
    framework._patch_template_rendering()
    assert old.render(Context({"value": "old"})) == "old"
    assert new.render(Context({"value": "new"})) == "\nnew"
    assert framework._locations.get(Source("old.html")) == {1}
    assert framework._locations.get(Source("new.html")) == {2}
    assert old in framework._observed_templates
    assert new in framework._observed_templates
    assert len(framework._observed_templates) == 2
    reference = weakref.ref(old)
    del old
    gc.collect()
    assert reference() is None
    assert len(framework._observed_templates) == 1


@pytest.mark.parametrize("delegates", [False, True])
def test_custom_node_hook_confirms_first_breakpoint(
    framework, custom_engine, monkeypatch, delegates
):
    from debugpy.server import tracing
    from debugpy.server.tracing.tracer import tracer

    framework._patch_template_rendering()
    tag = "delegating" if delegates else "bypassing"
    template = compile_template("{% " + tag + " %}", engine=custom_engine)
    source = Source("template.html")
    assert framework._locations.get(source) == set()
    bp = Breakpoint(
        1, source, 1, is_template=True, template_lines=framework._locations.get(source),
        channel=framework._adapter.channel,
    )
    thread = SimpleNamespace(is_traced=True, synthetic_frames=[])
    stops = []
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(tracer._step_manager, "get_step", lambda thread: None)
    monkeypatch.setattr(
        tracer._step_manager, "check_step_completion", lambda *args, **kwargs: False
    )
    monkeypatch.setattr(
        tracer, "_begin_stop",
        lambda thread, reason, bps, **kwargs: stops.append((reason, tuple(bps))) or object(),
    )
    monkeypatch.setattr(tracer, "_suspend_this_thread", lambda *args: None)
    monkeypatch.setattr(tracing, "_on_breakpoints_changed", lambda: None)
    for _ in range(2):
        assert template.render(Context({"value": "rendered"})) == "rendered"
    assert bp.verified is delegates
    assert bp.hit_count == (2 if delegates else 0)
    assert stops == ([("breakpoint", (bp,))] * 2 if delegates else [])
    assert framework._locations.get(source) == ({1} if delegates else set())
    assert framework._adapter.channel.events == (
        [("breakpoint", {"reason": "changed", "breakpoint": bp.__getstate__()})]
        if delegates else []
    )


def test_custom_node_with_different_origin_is_confirmed(framework, custom_engine):
    template = compile_template("{% delegating %}", engine=custom_engine)
    template.nodelist[0].origin = Origin("other.html")
    framework._patch_template_rendering()
    framework._on_template_compiled(template, template.nodelist)
    source = Source("other.html")
    assert framework._locations.get(source) == set()
    bp = Breakpoint(
        1, source, 1, is_template=True, template_lines=framework._locations.get(source),
        channel=framework._adapter.channel,
    )
    assert template.render(Context({"value": "rendered"})) == "rendered"
    assert bp.verified
    assert framework._locations.get(source) == {1}
    assert framework._locations.get(Source("template.html")) == set()


def test_inherited_custom_nodes_use_their_own_source_generation(framework, custom_engine):
    custom_engine.loaders = [
        (
            "django.template.loaders.locmem.Loader",
            {
                "child.html": (
                    '{% extends "base.html" %}\n{% block body %}\n'
                    '{% delegating %}\n{% include "included.html" %}\n{% endblock %}'
                ),
                "base.html": "{% block body %}{% endblock %}",
                "included.html": "{% delegating %}",
            },
        )
    ]
    framework._patch_template_rendering()
    child = custom_engine.get_template("child.html")
    custom_engine.get_template("base.html")
    custom_engine.get_template("included.html")
    sources = [Source("child.html"), Source("included.html")]
    bps = [
        Breakpoint(
            index, source, line, is_template=True,
            template_lines=framework._locations.get(source),
            channel=framework._adapter.channel,
        )
        for index, (source, line) in enumerate(zip(sources, (3, 1)), 1)
    ]
    assert not any(bp.verified for bp in bps)
    assert child.render(Context({"value": "rendered"})).count("rendered") == 2
    assert all(bp.verified for bp in bps)
    assert framework._locations.get(sources[0]) == {1, 3, 4}
    assert framework._locations.get(sources[1]) == {1}


@pytest.mark.parametrize("preloaded", [False, True])
def test_custom_node_confirmation_cannot_revive_old_generation(
    framework, custom_engine, preloaded
):
    if not preloaded:
        framework._patch_template_rendering()
    old = compile_template("{% delegating %}", engine=custom_engine)
    framework._patch_template_rendering()
    new = compile_template("\n{% bypassing %}", engine=custom_engine)
    source = Source("template.html")
    bp = Breakpoint(
        1, source, 1, is_template=True, template_lines=framework._locations.get(source),
        channel=framework._adapter.channel,
    )
    assert old.render(Context({"value": "old"})) == "old"
    assert new.render(Context({"value": "new"})) == "\nnew"
    assert framework._locations.get(source) == set()
    assert not bp.verified
    assert framework._adapter.channel.events == []


@pytest.mark.parametrize("separate_origin", [False, True])
def test_preloaded_custom_node_proofs_require_accepted_source(
    framework, custom_engine, separate_origin
):
    stale = compile_template("\n\n{% delegating %}", engine=custom_engine)
    current = compile_template("{{ value }}\n{% delegating %}", engine=custom_engine)
    stale_source = Source("other.html" if separate_origin else "template.html")
    stale.nodelist[-1].origin = Origin(stale_source.path)
    framework._patch_template_rendering()
    framework._on_template_render(current)
    source = Source("template.html")
    assert framework._locations.get(source) == {1}
    stale_bp = Breakpoint(
        1, stale_source, 3, is_template=True,
        template_lines=framework._locations.get(stale_source),
        channel=framework._adapter.channel,
    )
    current_bp = Breakpoint(
        2, source, 2, is_template=True, template_lines=framework._locations.get(source),
        channel=framework._adapter.channel,
    )
    assert not stale_bp.verified
    assert not current_bp.verified

    assert stale.render(Context({"value": "stale"})) == "\n\nstale"
    assert framework._locations.get(source) == {1}
    assert stale_bp.verified is separate_origin
    assert not current_bp.verified
    assert stale in framework._observed_templates

    # A rejected object must not discard the accepted owner's unexecuted proof.
    assert current.render(Context({"value": "current"})) == "current\ncurrent"
    assert framework._locations.get(source) == {1, 2}
    assert current_bp.verified
    if separate_origin:
        assert framework._locations.get(stale_source) == {3}
    states = [current_bp.__getstate__()]
    if separate_origin:
        states[:0] = [
            dict(
                stale_bp.__getstate__(), verified=False,
                message="No executable code at this template line.",
            ),
            stale_bp.__getstate__(),
        ]
    assert framework._adapter.channel.events == [
        ("breakpoint", {"reason": "changed", "breakpoint": state})
        for state in states
    ]


@pytest.mark.parametrize("inside_expression", [False, True])
def test_custom_node_execution_before_deferred_compilation_is_remembered(
    framework, custom_engine, inside_expression
):
    framework._patch_template_rendering()
    compile_template("{{ value }}")
    source = Source("template.html")
    bp = Breakpoint(
        1, source, 2, is_template=True, template_lines=framework._locations.get(source),
        channel=framework._adapter.channel,
    )
    owned_at_send = []
    send_event = framework._adapter.channel.send_event

    def record_locks(*args):
        owned_at_send.append(_cvar._is_owned())
        send_event(*args)

    framework._adapter.channel.send_event = record_locks
    with drain_tracing_callbacks():
        with _cvar:
            template = compile_template("\n{% delegating %}", engine=custom_engine)
        with _cvar if inside_expression else nullcontext():
            assert template.render(Context({"value": "rendered"})) == "\nrendered"
        assert framework._locations.get(source) == {1}
        assert not bp.verified
    assert framework._locations.get(source) == {2}
    assert bp.verified
    assert bp.hit_count == 0
    assert owned_at_send == [False]
    assert template.render(Context({"value": "again"})) == "\nagain"
    assert owned_at_send == [False]
    references = [weakref.ref(template), weakref.ref(template.nodelist[1])]
    del template
    gc.collect()
    assert all(reference() is None for reference in references)
    assert len(framework._runtime_locations) == len(framework._executed_nodes) == 0


def test_retired_custom_node_confirmation_is_inert(framework, custom_engine):
    framework._patch_template_rendering()
    source = Source("template.html")
    with drain_tracing_callbacks():
        with _cvar:
            template = compile_template("{% delegating %}", engine=custom_engine)
            assert template.render(Context({"value": "rendered"})) == "rendered"
        framework._locations.close()
        framework.deactivate()
        replacement = TemplateLocations(framework._adapter.channel)
        bp = Breakpoint(1, source, 1, is_template=True, channel=framework._adapter.channel)
    assert not bp.verified
    assert replacement.get(source) is None
    assert framework._adapter.channel.events == []
    assert len(framework._runtime_locations) == len(framework._executed_nodes) == 0
    replacement.close()


def test_failed_compile_does_not_cache_locations(framework):
    from django.template import TemplateSyntaxError

    framework._patch_template_rendering()
    with pytest.raises(TemplateSyntaxError):
        compile_template("{% invalid_tag %}")
    assert framework._locations.get(Source("template.html")) is None


def test_reset_retires_hooks_and_cache_on_reused_adapter(framework, monkeypatch):
    from threading import Event
    from debugpy.server import api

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
    original_methods = (
        Node.render_annotated,
        Template.compile_nodelist,
        Template._render,
    )
    framework._patch_template_rendering()
    old_compile = Template.compile_nodelist
    source = Source("template.html")
    compile_template("{{ value }}")
    assert framework._locations.get(source) == {1}

    adapter._reset_session_state()
    assert (
        Node.render_annotated,
        Template.compile_nodelist,
        Template._render,
    ) == original_methods
    assert frameworks.get_active_framework() is None
    assert not framework._locations.active
    assert framework._template_sources.content(source) is None
    request = messaging.Request(
        adapter.channel, 1, "initialize", messaging.MessageDict(None, {})
    )
    adapter.initialize_request(request)
    assert adapter._template_locations is not framework._locations
    assert adapter._template_sources is not framework._template_sources
    assert adapter._template_locations.get(source) is None
    bp = Breakpoint(1, source, 1, is_template=True, channel=adapter.channel)
    old_compile(compile_template("{{ value }}"))
    assert not bp.verified
    assert adapter.channel.events == []


def test_reactivation_does_not_stack_django_wrappers(framework, monkeypatch):
    monkeypatch.setattr(frameworks, "_active_framework", framework)
    adapter = framework._adapter
    originals = (Node.render_annotated, Template.compile_nodelist, Template._render)
    framework._patch_template_rendering()
    try:
        frameworks.activate({"django": True}, adapter)
        replacement = frameworks.get_active_framework()
        assert replacement is not framework
        assert not framework._active
        compile_template("{{ value }}")
        assert len(framework._observed_templates) == 0
        frameworks.activate({}, adapter)
        assert frameworks.get_active_framework() is None
        assert (
            Node.render_annotated,
            Template.compile_nodelist,
            Template._render,
        ) == originals
    finally:
        frameworks.deactivate(adapter)
