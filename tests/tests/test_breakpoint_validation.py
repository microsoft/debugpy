# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path, PurePosixPath
import sys
from threading import Barrier, Event
from types import SimpleNamespace

import pytest

from debugpy.common import log, messaging
from debugpy.server.adapters._breakpoints import _BreakpointsHandlers
from debugpy.server.frameworks.django import DjangoFramework
from debugpy.server.frameworks.jinja2 import Jinja2Framework
from debugpy.server.frameworks.templates import TemplateLocations
from debugpy.server.path_mapping import PathMapper
from debugpy.server.tracing import breakpoints
from debugpy.server.tracing import frame_classification
from debugpy.server.tracing._state import _cvar
from debugpy.server.tracing.breakpoints import Breakpoint
from debugpy.server.tracing.frames import Source
from debugpy.server.tracing.settrace_engine import SettraceEngine


PENDING = "Waiting for template to be loaded to verify breakpoint."
NO_TEMPLATE_CODE = "No executable code at this template line."
MISSING = "Breakpoint in file that does not exist."
INTERNAL_EXCLUSION = (
    "The sys.settrace backend excludes this internal source "
    "from line breakpoint tracing."
)
STDLIB_EXCLUSION = (
    "The sys.settrace backend skips standard-library line breakpoints "
    "during normal execution."
)


class RecordingChannel:
    def __init__(self):
        self.stream = object()
        self.events = []
        self.closed = False

    def send_event(self, event, body):
        self.events.append((event, body))

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def isolated_breakpoints(monkeypatch):
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(Breakpoint, "_any_column_bps", False)
    monkeypatch.setattr(Breakpoint, "_any_site_packages_bps", False)
    changes = []
    monkeypatch.setattr(
        breakpoints, "_on_breakpoints_changed", lambda: changes.append(True)
    )
    return changes


@pytest.fixture
def channel():
    return RecordingChannel()


@pytest.fixture
def initial_breakpoint_request():
    data = io.BytesIO()
    stream = messaging.JsonIOStream(data, data, "breakpoint-response")
    adapter = _BreakpointsHandlers()
    adapter.channel = messaging.JsonMessageChannel(stream, adapter)
    adapter._path_mapper = None
    adapter._template_locations = TemplateLocations(adapter.channel)
    arguments = messaging.MessageDict(
        None,
        {
            "source": messaging.MessageDict(None, {"path": "template.html"}),
            "breakpoints": [messaging.MessageDict(None, {"line": 8})],
        },
    )
    yield messaging.Request(adapter.channel, 1, "setBreakpoints", arguments)
    adapter.channel.close()


@pytest.fixture
def template_source(tmp_path):
    path = tmp_path / "template.html"
    path.write_text("Hello {{ name }}\n")
    return Source(str(path))


@pytest.fixture(params=["django", "jinja"])
def load_template(request):
    def load(channel, source):
        adapter = SimpleNamespace(
            channel=channel, _template_locations=TemplateLocations(channel)
        )
        if request.param == "django":
            from django.template import Engine, Origin, Template

            framework = DjangoFramework(adapter)
            template = Template(
                "\n" * 7 + "{{ value }}\n\n{{ value }}",
                origin=Origin(source.path),
                engine=Engine(),
            )
            return lambda: framework._on_template_compiled(template, template.nodelist)
        framework = Jinja2Framework(adapter)
        from jinja2 import Environment

        engine = Environment()
        code = engine.compile(
            "\n" * 7 + "{{ value }}\n\n{{ value }}", filename=source.path
        )
        template = engine.template_class.from_code(engine, code, {})
        return lambda: framework._on_template_loaded(template)

    return load


def changed(state):
    return "breakpoint", {"reason": "changed", "breakpoint": state}


@pytest.mark.parametrize("filename", ["base.html", "templates/base.html", "<string>"])
def test_source_normalizes_string_subclass_paths(monkeypatch, filename):
    from debugpy.server.tracing import frames

    class TemplatePath(str):
        def __str__(self):
            return self

    def posix_checked_path(path):
        PurePosixPath(path)
        return Path(path)

    monkeypatch.setattr(frames, "Path", posix_checked_path)
    path = TemplatePath(filename)
    assert str(path) is path
    source = Source(path)
    assert type(source.path) is str
    assert source == Source(filename)
    assert hash(source) == hash(Source(filename))
    assert source.__getstate__() == {"path": filename}


@pytest.mark.parametrize(
    "exists,is_template",
    [(True, False), (False, False), (True, True), (False, True)],
)
def test_initial_result_is_stored(tmp_path, exists, is_template):
    path = tmp_path / ("template.html" if is_template else "module.py")
    if exists:
        path.write_text("pass\n")
    bp = Breakpoint(1, Source(str(path)), 1, is_template=is_template)
    state = {
        "id": 1,
        "source": bp.source,
        "line": 1,
        "verified": exists and not is_template,
    }
    if is_template:
        state["message"] = PENDING
    elif not exists:
        state["message"] = MISSING
    assert bp.__getstate__() == state

    if exists:
        path.unlink()
    else:
        path.write_text("pass\n")
    assert bp.__getstate__() == state


def test_pseudo_source_remains_verified():
    bp = Breakpoint(1, Source("<string>"), 2)
    assert bp.__getstate__() == {
        "id": 1,
        "source": bp.source,
        "line": 2,
        "verified": True,
    }


@pytest.fixture(params=["settrace", "monitoring"])
def validation_engine(request):
    if request.param == "settrace":
        return SettraceEngine(None)
    if not hasattr(sys, "monitoring"):
        pytest.skip("sys.monitoring is unavailable")
    from debugpy.server.tracing.monitoring_engine import MonitoringEngine

    return MonitoringEngine(None)


@pytest.mark.parametrize(
    "filename",
    [frame_classification.__file__, "<frozen importlib._bootstrap>", "<generated>"],
)
def test_backend_internal_exclusion(validation_engine, filename):
    expected = (
        INTERNAL_EXCLUSION if isinstance(validation_engine, SettraceEngine) else None
    )
    assert validation_engine.breakpoint_exclusion_reason(filename) == expected


@pytest.mark.parametrize("filename", ["<string>", "<stdin>"])
def test_backend_allows_user_pseudo_sources(validation_engine, filename):
    assert validation_engine.breakpoint_exclusion_reason(filename) is None


@pytest.mark.parametrize(
    "source_kind,request_kind",
    [
        ("user", "direct"),
        ("stdlib", "direct"),
        ("internal", "direct"),
        ("site-packages", "direct"),
        ("dist-packages", "direct"),
        ("missing", "direct"),
        ("template", "direct"),
        ("stdlib", "mapped"),
        ("stdlib", "legacy-lines"),
    ],
)
def test_response_reports_only_backend_exclusions(
    channel, monkeypatch, tmp_path, validation_engine, source_kind, request_kind
):
    expected_message = None
    if source_kind == "stdlib":
        path = Path(os.__file__)
        expected_message = STDLIB_EXCLUSION
    elif source_kind == "internal":
        path = Path(frame_classification.__file__)
        expected_message = INTERNAL_EXCLUSION
    elif source_kind == "missing":
        path = frame_classification.DEBUGPY_ROOT / "missing-breakpoint-source.py"
        expected_message = MISSING
    else:
        suffix = ".html" if source_kind == "template" else ".py"
        path = tmp_path / source_kind / ("io" + suffix)
        path.parent.mkdir()
        path.write_text("value = 1\n")
        if source_kind == "template":
            expected_message = PENDING
    if (
        source_kind in ("stdlib", "internal")
        and not isinstance(validation_engine, SettraceEngine)
    ):
        expected_message = None

    mapper = None
    requested_path = path
    if request_kind == "mapped":
        local_root = tmp_path / "client"
        requested_path = local_root / path.name
        mapper = PathMapper([
            {"localRoot": str(local_root), "remoteRoot": str(path.parent)}
        ])
    arguments = {
        "source": messaging.MessageDict(None, {"path": str(requested_path)})
    }
    if request_kind == "legacy-lines":
        arguments["lines"] = [1]
    else:
        arguments["breakpoints"] = [messaging.MessageDict(None, {"line": 1})]
    request = messaging.Request(
        channel, 1, "setBreakpoints", messaging.MessageDict(None, arguments)
    )
    responses = []
    monkeypatch.setattr(request, "respond", responses.append)
    adapter = SimpleNamespace(
        channel=channel,
        _template_locations=TemplateLocations(channel),
        _path_mapper=mapper,
        _execution=SimpleNamespace(
            breakpoint_exclusion_reason=lambda source: validation_engine.breakpoint_exclusion_reason(source.path)
        ),
    )
    assert _BreakpointsHandlers.setBreakpoints_request(adapter, request) is None
    (state,) = responses[0]["breakpoints"]
    assert state["verified"] is (expected_message is None)
    assert state.get("message") == expected_message
    source = Source(str(path))
    assert state["source"] == (
        source if mapper is None else {"path": str(requested_path)}
    )
    (bp,) = Breakpoint.at(source, state["line"])
    assert bp.__getstate__() == state
    assert bp.is_enabled
    assert channel.events == []
    # Verification diagnostics must not become a new runtime hit filter.
    assert bp.is_triggered(SimpleNamespace(line=bp.line, source=lambda: bp.source))


def test_template_response_does_not_query_python_exclusions(
    channel, monkeypatch, template_source
):
    def unexpected_query(filename):
        pytest.fail("Template verification must not use Python backend exclusions")

    request = messaging.Request(
        channel,
        1,
        "setBreakpoints",
        messaging.MessageDict(None, {
            "source": messaging.MessageDict(None, {"path": template_source.path}),
            "breakpoints": [messaging.MessageDict(None, {"line": 1})],
        }),
    )
    responses = []
    monkeypatch.setattr(request, "respond", responses.append)
    adapter = SimpleNamespace(
        channel=channel,
        _template_locations=TemplateLocations(channel),
        _path_mapper=None,
        _execution=SimpleNamespace(breakpoint_exclusion_reason=unexpected_query),
    )
    _BreakpointsHandlers.setBreakpoints_request(adapter, request)
    assert responses[0]["breakpoints"][0]["message"] == PENDING


@pytest.mark.parametrize(
    "loaded_lines,request_kind",
    [
        pytest.param(None, "direct", id="unloaded-direct"),
        pytest.param(frozenset(), "direct", id="known-empty-direct"),
        pytest.param(frozenset({2, 4}), "direct", id="loaded-direct"),
        pytest.param(frozenset({2, 4}), "mapped", id="loaded-mapped"),
        pytest.param(frozenset({2, 4}), "legacy-lines", id="loaded-legacy-lines"),
    ],
)
def test_template_response_uses_cached_locations(
    channel, monkeypatch, tmp_path, loaded_lines, request_kind
):
    source = Source(str(tmp_path / "server" / "template.html"))
    cache = TemplateLocations(channel)
    if loaded_lines is not None:
        cache.record(source, loaded_lines)
    requested_path = source.path
    mapper = None
    if request_kind == "mapped":
        requested_path = str(tmp_path / "client" / "template.html")
        mapper = PathMapper([{
            "localRoot": str(tmp_path / "client"),
            "remoteRoot": str(tmp_path / "server"),
        }])
    lines = [1, 2, 4, 99]
    arguments = {"source": messaging.MessageDict(None, {"path": requested_path})}
    if request_kind == "legacy-lines":
        arguments["lines"] = lines
    else:
        arguments["breakpoints"] = [
            messaging.MessageDict(None, {"line": line}) for line in lines
        ]
    adapter = SimpleNamespace(
        channel=channel, _path_mapper=mapper, _template_locations=cache
    )
    for _ in range(2):
        request = messaging.Request(
            channel, 1, "setBreakpoints", messaging.MessageDict(None, arguments)
        )
        responses = []
        monkeypatch.setattr(request, "respond", responses.append)
        _BreakpointsHandlers.setBreakpoints_request(adapter, request)
        states = responses[0]["breakpoints"]
        assert [state["line"] for state in states] == lines
        for state in states:
            verified = loaded_lines is not None and state["line"] in loaded_lines
            assert state["verified"] is verified
            assert state.get("message") == (
                None if verified else PENDING if loaded_lines is None else NO_TEMPLATE_CODE
            )
            assert state["source"] == (
                source if mapper is None else {"path": requested_path}
            )
        assert channel.events == []


@pytest.mark.parametrize("client_root", ["/home/editor/project", r"C:\Editor\Project"])
@pytest.mark.parametrize("suffix", [".py", ".html"])
def test_mapped_breakpoint_responses_and_events_use_client_paths(
    channel, monkeypatch, tmp_path, validation_engine, client_root, suffix
):
    path = tmp_path / ("app" + suffix)
    path.write_text("value = 1\n")
    separator = "/" if client_root.startswith("/") else "\\"
    client_path = client_root + separator + path.name
    mapper = PathMapper([{"localRoot": client_root, "remoteRoot": str(tmp_path)}])
    cache = TemplateLocations(channel)
    adapter = SimpleNamespace(
        channel=channel,
        _path_mapper=mapper,
        _template_locations=cache,
        _execution=SimpleNamespace(
            breakpoint_exclusion_reason=lambda source: validation_engine.breakpoint_exclusion_reason(source.path)
        ),
    )
    request = messaging.Request(
        channel,
        1,
        "setBreakpoints",
        messaging.MessageDict(
            None,
            {
                "source": messaging.MessageDict(None, {"path": client_path}),
                "breakpoints": [messaging.MessageDict(None, {"line": 1})],
            },
        ),
    )
    responses = []
    monkeypatch.setattr(request, "respond", responses.append)
    _BreakpointsHandlers.setBreakpoints_request(adapter, request)
    (state,) = responses[0]["breakpoints"]
    assert state["source"] == {"path": client_path}
    assert state["verified"] is (suffix == ".py")
    source = Source(str(path))
    (bp,) = Breakpoint.at(source, 1)
    assert bp.source == source
    assert channel.events == []

    if suffix == ".html":
        cache.record(source, {1})
    else:
        bp.update_validation(channel, verified=False, message="Changed source.")
    assert channel.events == [changed(bp.__getstate__())]
    assert channel.events[0][1]["breakpoint"]["source"] == {"path": client_path}
    assert bp.source == source
    assert Breakpoint.at(source, 1) == [bp]


def test_breakpoint_lookup_does_not_register_empty_locations():
    source = Source("<app>")
    other_source = Source("<another-module>")
    Breakpoint(1, source, 1)

    assert Breakpoint.at(source, 2) == []
    assert Breakpoint.at(other_source, 1) == []
    assert not Breakpoint.has_breakpoints_in(other_source)

    Breakpoint.clear([source])
    assert not Breakpoint.has_breakpoints_in(source)


def test_template_cache_reload_replaces_locations(channel):
    source = Source("<template>")
    cache = TemplateLocations(channel)
    bps = [
        Breakpoint(line, source, line, is_template=True, channel=channel)
        for line in (1, 2)
    ]
    cache.record(source, {2})
    first_states = [bp.__getstate__() for bp in bps]
    assert [bp.verified for bp in bps] == [False, True]
    assert bps[0].message == NO_TEMPLATE_CODE
    assert channel.events == [changed(state) for state in first_states]
    cache.record(source, {2})
    assert len(channel.events) == 2
    cache.record(source, {1})
    assert [bp.verified for bp in bps] == [True, False]
    assert bps[1].message == NO_TEMPLATE_CODE
    assert channel.events[2:] == [changed(bp.__getstate__()) for bp in bps]
    assert cache.get(source) == frozenset({1})
    cache.record(source, set())
    assert cache.get(source) == frozenset()
    assert not any(bp.verified for bp in bps)
    for bp in bps:
        assert bp.line == bp.id
        assert Breakpoint.at(source, bp.line) == [bp]


def test_template_column_breakpoint_remains_unsupported_after_load(channel):
    source = Source("<template>")
    bp = Breakpoint(
        1, source, 1, column=1, is_template=True, channel=channel
    )
    locations = TemplateLocations(channel)

    locations.record(source, {1})

    assert not bp.verified
    assert bp.message == "Column breakpoints are not supported in templates."
    assert channel.events == []


def test_retired_cache_cannot_validate_reused_channel(channel):
    source = Source("<template>")
    old = TemplateLocations(channel)
    old.record(source, {8})
    old.close()
    current = TemplateLocations(channel)
    bp = Breakpoint(1, source, 8, is_template=True, channel=channel)
    old.record(source, {8})
    assert not old.active
    assert old.get(source) is current.get(source) is None
    assert not bp.verified
    assert channel.events == []
    current.record(source, {8})
    assert bp.verified
    assert channel.events == [changed(bp.__getstate__())]


def test_runtime_confirmation_preserves_lines_and_rejects_obsolete_generations(channel):
    source = Source("<template>")
    cache = TemplateLocations(channel)
    bps = [
        Breakpoint(line, source, line, is_template=True, channel=channel)
        for line in (1, 2)
    ]
    generation = cache.next_generation()
    cache.record(source, {2}, generation=generation)
    channel.events.clear()
    cache.confirm(Source("<unknown>"), 1, generation=generation)
    cache.confirm(source, 1, generation=generation + 1)
    assert cache.get(source) == {2}
    assert channel.events == []
    cache.confirm(source, 1, generation=generation)
    cache.confirm(source, 1, generation=generation)
    assert cache.get(source) == {1, 2}
    assert all(bp.verified for bp in bps)
    assert channel.events == [changed(bps[0].__getstate__())]
    cache.record(source, set())
    channel.events.clear()
    cache.confirm(source, 1, generation=generation)
    assert cache.get(source) == set()
    assert not any(bp.verified for bp in bps)
    assert channel.events == []
    generation = cache.next_generation()
    cache.record(source, set(), generation=generation)
    cache.close()
    cache.confirm(source, 1, generation=generation)
    assert cache.get(source) is None
    assert channel.events == []


def test_validation_changes_share_snapshot_and_preserve_id(
    channel, isolated_breakpoints
):
    bp = Breakpoint(1, Source("<template>"), 8, is_template=True)
    original = bp.__getstate__()
    bp.update_validation(channel, verified=False, message=PENDING)
    assert channel.events == []

    bp.update_validation(channel, verified=False, message="Invalid location.")
    invalid = bp.__getstate__()
    bp.update_validation(channel, verified=True, message="Obsolete diagnostic.")
    verified = bp.__getstate__()
    bp.update_validation(channel, verified=True)

    assert original["message"] == PENDING
    assert invalid == {**original, "message": "Invalid location."}
    assert verified == {
        "id": 1,
        "source": bp.source,
        "line": 8,
        "verified": True,
    }
    assert channel.events == [changed(invalid), changed(verified)]
    assert isolated_breakpoints == [True, True]  # Registration and template activation.


@pytest.mark.parametrize("is_template", [False, True])
@pytest.mark.parametrize("moved", [False, True])
def test_validation_restarts_only_for_template_activation_or_line_changes(
    channel, monkeypatch, is_template, moved,
):
    bp = Breakpoint(
        1, Source("<template>"), 8, is_template=is_template,
        exclusion_reason="Backend exclusion.",
    )
    assert not bp.verified
    notifications = []
    send = channel.send_event

    def restart():
        assert not _cvar._is_owned()
        assert bp.verified
        notifications.append("restart")

    def send_event(event, body):
        assert not _cvar._is_owned()
        notifications.append("event")
        send(event, body)

    monkeypatch.setattr(breakpoints, "_on_breakpoints_changed", restart)
    monkeypatch.setattr(channel, "send_event", send_event)
    bp.update_validation(channel, verified=False, message="Invalid location.")
    assert notifications == ["event"]
    notifications.clear()

    bp.update_validation(channel, verified=True, line=9 if moved else 8)
    assert notifications == (
        ["restart", "event"] if is_template or moved else ["event"]
    )
    notifications.clear()
    bp.update_validation(channel, verified=True)
    assert notifications == []

    bp.update_validation(channel, verified=False, message=PENDING)
    assert notifications == ["event"]
    notifications.clear()
    bp.update_validation(channel, verified=True)
    assert notifications == (["restart", "event"] if is_template else ["event"])


def test_line_change_updates_runtime_index(channel, isolated_breakpoints):
    source = Source("<string>")
    bp = Breakpoint(1, source, 3)
    neighbor = Breakpoint(2, source, 3)
    bp.update_validation(channel, verified=True, line=5)

    assert Breakpoint.at(source, 3) == [neighbor]
    assert Breakpoint.at(source, 5) == [bp]
    assert channel.events == [changed(bp.__getstate__())]
    assert bp.line == 5
    assert isolated_breakpoints == [True, True, True]
    bp.update_validation(channel, verified=True, line=5)
    assert len(channel.events) == 1
    Breakpoint.clear([source])
    assert not Breakpoint.has_breakpoints_in(source)


@pytest.mark.parametrize("clear_all", [False, True])
def test_removed_and_replaced_breakpoints_ignore_stale_updates(channel, clear_all):
    source = Source("<template>")
    old = Breakpoint(1, source, 8, is_template=True)
    other = Breakpoint(2, Source("<other-template>"), 2, is_template=True)
    Breakpoint.clear(None if clear_all else [source])
    replacement = Breakpoint(1, source, 8, is_template=True)
    old.update_validation(channel, verified=True)
    assert channel.events == []
    assert not old.verified
    assert not replacement.verified

    Breakpoint.verify_templates(source, channel)
    other.update_validation(channel, verified=True)
    expected = [changed(replacement.__getstate__())]
    if not clear_all:
        expected.append(changed(other.__getstate__()))
    assert channel.events == expected


def test_template_hooks_verify_each_registration_once(
    channel, load_template, template_source
):
    source = template_source
    pending = Breakpoint(1, source, 8, is_template=True, channel=channel)
    ordinary = Breakpoint(2, source, 9)
    load = load_template(channel, source)
    load()
    load()
    assert pending.verified
    assert ordinary.verified
    assert channel.events == [changed(pending.__getstate__())]

    Breakpoint.clear([source])
    replacement = Breakpoint(3, source, 10, is_template=True, channel=channel)
    assert not replacement.verified  # Direct registration without a cache snapshot.
    load = load_template(channel, source)
    load()
    load()
    assert channel.events == [
        changed(pending.__getstate__()),
        changed(replacement.__getstate__()),
    ]


def test_old_session_hook_cannot_verify_new_session_breakpoint(
    channel, load_template, template_source
):
    source = template_source
    old_channel = RecordingChannel()
    bp = Breakpoint(1, source, 8, is_template=True, channel=channel)
    load_template(old_channel, source)()
    assert not bp.verified
    assert old_channel.events == channel.events == []
    load_template(channel, source)()
    assert channel.events == [changed(bp.__getstate__())]


def test_unknown_template_does_not_create_registry_entries(channel, load_template):
    load_template(channel, Source("<unknown-template>"))()
    assert Breakpoint._at == {}
    assert Breakpoint._all == {}
    assert channel.events == []


def test_concurrent_template_callbacks_send_one_event(
    channel, load_template, template_source
):
    source = template_source
    bp = Breakpoint(1, source, 8, is_template=True, channel=channel)
    load = load_template(channel, source)
    ready = Barrier(2)

    def verify():
        ready.wait(timeout=5)
        load()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(verify) for _ in range(2)]
        for future in futures:
            future.result(timeout=5)
    assert channel.events == [changed(bp.__getstate__())]


def test_removal_wins_over_waiting_validation(channel):
    source = Source("<template>")
    bp = Breakpoint(1, source, 8, is_template=True)
    attempted = Event()

    def verify():
        attempted.set()
        bp.update_validation(channel, verified=True)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with Breakpoint.changing():
            future = executor.submit(verify)
            assert attempted.wait(timeout=5)
            Breakpoint.clear([source])
        future.result(timeout=5)
    assert channel.events == []
    assert not bp.verified


def test_send_holds_change_lock_but_not_tracing_lock(channel, monkeypatch):
    bp = Breakpoint(1, Source("<template>"), 8, is_template=True)
    send = channel.send_event

    def probe_locks():
        with _cvar:
            assert bp.verified
        acquired = Breakpoint._change_lock.acquire(blocking=False)
        if acquired:
            Breakpoint._change_lock.release()
        return acquired

    with ThreadPoolExecutor(max_workers=1) as executor:

        def send_event(event, body):
            assert not executor.submit(probe_locks).result(timeout=5)
            send(event, body)

        monkeypatch.setattr(channel, "send_event", send_event)
        bp.update_validation(channel, verified=True)
    assert channel.events == [changed(bp.__getstate__())]


def test_initial_response_precedes_validation_event(channel, monkeypatch):
    source = Source("template.html")
    arguments = messaging.MessageDict(
        None,
        {
            "source": messaging.MessageDict(None, {"path": source.path}),
            "breakpoints": [messaging.MessageDict(None, {"line": 8})],
        },
    )
    request = messaging.Request(channel, 1, "setBreakpoints", arguments)
    adapter = SimpleNamespace(
        channel=channel,
        _path_mapper=None,
        _template_locations=TemplateLocations(channel),
    )
    attempted = Event()
    messages = []
    futures = []

    def verify():
        attempted.set()
        adapter._template_locations.record(source, {8})

    with ThreadPoolExecutor(max_workers=1) as executor:

        def respond(body):
            futures.append(executor.submit(verify))
            assert attempted.wait(timeout=5)
            assert channel.events == []
            messages.append(body)

        monkeypatch.setattr(request, "respond", respond)
        result = _BreakpointsHandlers.setBreakpoints_request(adapter, request)
        for future in futures:
            future.result(timeout=5)
    assert result is None
    (initial,) = messages[0]["breakpoints"]
    assert initial["verified"] is False
    assert initial["message"] == PENDING
    assert channel.events == [
        changed(
            {
                "id": initial["id"],
                "source": source,
                "line": 8,
                "verified": True,
            }
        )
    ]


@pytest.mark.parametrize("disconnect", [False, True])
def test_initial_response_request_contract(
    initial_breakpoint_request, monkeypatch, disconnect
):
    request = initial_breakpoint_request
    warnings = []
    monkeypatch.setattr(
        log, "warning", lambda message, *args: warnings.append(message.format(*args))
    )
    original_snapshot = Breakpoint.__getstate__

    def snapshot(bp):
        state = original_snapshot(bp)
        if disconnect:
            assert not _cvar._is_owned()
            request.channel.close()
        return state

    monkeypatch.setattr(Breakpoint, "__getstate__", snapshot)
    request._handle()

    (bp,) = Breakpoint._all.values()
    if disconnect:
        assert request.response is None
        assert request.channel.stream._closed
        assert len(warnings) == 1
        assert "Channel was closed" in warnings[0]
        assert request.describe() in warnings[0]
    else:
        assert request.response.body == {"breakpoints": [original_snapshot(bp)]}
        assert warnings == []


@pytest.mark.parametrize("error_kind", ["other-stream", "io", "unrelated"])
def test_initial_response_propagates_unexpected_transport_errors(
    initial_breakpoint_request, monkeypatch, error_kind
):
    request = initial_breakpoint_request
    if error_kind == "other-stream":
        error = messaging.NoMoreMessages(stream=object())
    elif error_kind == "io":
        error = messaging.JsonIOError(stream=request.channel.stream, cause=OSError("closed"))
    else:
        error = RuntimeError("unexpected response failure")

    def write_json(message):
        raise error

    monkeypatch.setattr(request.channel.stream, "write_json", write_json)
    with pytest.raises(type(error)) as raised:
        request._handle()
    assert raised.value is error
    assert request.response is None


@pytest.mark.parametrize("error_kind", ["closed", "io", "other-stream", "unrelated"])
def test_notification_transport_error_policy(channel, monkeypatch, error_kind):
    bp = Breakpoint(1, Source("<template>"), 8, is_template=True)
    if error_kind == "closed":
        error = messaging.NoMoreMessages(stream=channel.stream)
    else:
        error = messaging.JsonIOError(
            stream=object() if error_kind == "other-stream" else channel.stream,
            cause=ValueError("bug") if error_kind == "unrelated" else OSError("closed"),
        )

    def send_event(event, body):
        raise error

    monkeypatch.setattr(channel, "send_event", send_event)
    if error_kind in ("closed", "io"):
        bp.update_validation(channel, verified=True)
        assert channel.closed
    else:
        with pytest.raises(messaging.JsonIOError) as raised:
            bp.update_validation(channel, verified=True)
        assert raised.value is error
        assert not channel.closed
    assert bp.verified


def _make_set_breakpoints_adapter(monkeypatch):
    from debugpy import server
    from debugpy.server.sources import SourceRegistry

    data = io.BytesIO()
    stream = messaging.JsonIOStream(data, data, "bp-reuse")
    adapter = _BreakpointsHandlers()
    adapter.channel = messaging.JsonMessageChannel(stream, adapter)
    adapter._path_mapper = None
    adapter._sources = SourceRegistry()
    adapter._send_source_events = lambda: None
    adapter._template_locations = TemplateLocations(adapter.channel)
    adapter._execution = SimpleNamespace(
        breakpoint_exclusion_reason=lambda source: None
    )
    monkeypatch.setattr(server, "adapter", lambda: adapter)
    return adapter


def _send_set_breakpoints(adapter, path, breakpoints_spec, seq=1):
    arguments = messaging.MessageDict(
        None,
        {
            "source": messaging.MessageDict(None, {"path": str(path)}),
            "breakpoints": [messaging.MessageDict(None, bp) for bp in breakpoints_spec],
        },
    )
    request = messaging.Request(adapter.channel, seq, "setBreakpoints", arguments)
    request._handle()
    return request


def test_set_breakpoints_reuses_file_source_analysis_and_observations(
    monkeypatch, tmp_path
):
    from debugpy.server import source_code

    path = tmp_path / "sample.py"
    path.write_text(
        "first = 1\n"
        "# comment\n"
        "second = 2\n"
        "third = 3; fourth = 4\n"
        "\n"
        "fifth = 5\n",
        encoding="utf-8",
    )
    adapter = _make_set_breakpoints_adapter(monkeypatch)
    reads = []
    compiles = []
    observations = []
    real_read = source_code.read_source
    real_compile = source_code.compile_analysis
    real_observe = adapter._sources._observe

    def counted_read(*args, **kwargs):
        reads.append(args[0])
        return real_read(*args, **kwargs)

    def counted_compile(*args, **kwargs):
        compiles.append(args[1])
        return real_compile(*args, **kwargs)

    def counted_observe(*args, **kwargs):
        observations.append(args[0])
        return real_observe(*args, **kwargs)

    monkeypatch.setattr(source_code, "read_source", counted_read)
    monkeypatch.setattr(source_code, "compile_analysis", counted_compile)
    monkeypatch.setattr(adapter._sources, "_observe", counted_observe)

    try:
        req1 = _send_set_breakpoints(
            adapter,
            path,
            [
                {"line": 1},
                {"line": 2},  # comment -> adjusts to line 1
                {"line": 4, "column": 1},
                {"line": 4, "column": 12},
                {"line": 5},  # blank -> adjusts to line 4
                {"line": 6},
            ],
            seq=1,
        )
        assert len(reads) == 1
        assert len(compiles) == 1
        assert len(observations) == 1
        bps = req1.response.body["breakpoints"]
        if sys.version_info >= (3, 11):
            assert [(bp["line"], bp["verified"]) for bp in bps] == [
                (1, True),
                (1, True),
                (4, True),
                (4, True),
                (4, True),
                (6, True),
            ]
            assert bps[2]["column"] == 1
            assert bps[3]["column"] == 12
        else:
            assert [(bp["line"], bp["verified"]) for bp in bps] == [
                (1, True),
                (1, True),
                (4, False),
                (4, False),
                (4, True),
                (6, True),
            ]
            for col_bp in (bps[2], bps[3]):
                assert "Cannot resolve column breakpoint:" in col_bp["message"]

        # Editing the file must be picked up on the next setBreakpoints request
        # (no cross-request analysis caching).
        path.write_text(
            "# shifted header\n"
            "# still comment\n"
            "first = 1\n"
            "second = 2\n",
            encoding="utf-8",
        )
        req2 = _send_set_breakpoints(adapter, path, [{"line": 2}, {"line": 4}], seq=2)
        assert len(reads) == 2
        assert len(compiles) == 2
        assert len(observations) == 2
        assert [
            (bp["line"], bp["verified"]) for bp in req2.response.body["breakpoints"]
        ] == [
            (3, True),
            (4, True),
        ]
    finally:
        adapter.channel.close()


def test_set_breakpoints_reuses_syntax_error_within_request(monkeypatch, tmp_path):
    from debugpy.server import source_code

    path = tmp_path / "broken.py"
    path.write_text("def broken(:\n    pass\n", encoding="utf-8")
    adapter = _make_set_breakpoints_adapter(monkeypatch)
    reads = []
    compiles = []
    real_read = source_code.read_source
    real_compile = source_code.compile_analysis

    def counted_read(*args, **kwargs):
        reads.append(args[0])
        return real_read(*args, **kwargs)

    def counted_compile(*args, **kwargs):
        compiles.append(args[1])
        return real_compile(*args, **kwargs)

    monkeypatch.setattr(source_code, "read_source", counted_read)
    monkeypatch.setattr(source_code, "compile_analysis", counted_compile)

    try:
        req = _send_set_breakpoints(
            adapter,
            path,
            [
                {"line": 1},
                {"line": 2},
                {"line": 1, "column": 1},
                {"line": 2, "column": 5},
            ],
        )
        assert len(reads) == 1
        assert len(compiles) == 1
        bps = req.response.body["breakpoints"]
        assert [(bp["line"], bp["verified"]) for bp in bps[:2]] == [
            (1, True),
            (2, True),
        ]
        for col_bp in bps[2:]:
            assert not col_bp["verified"]
            assert "Cannot resolve column breakpoint:" in col_bp["message"]
            assert path.name in col_bp["message"]
            assert "<debugpy-breakpoint-analysis>" not in col_bp["message"]
    finally:
        adapter.channel.close()


def test_set_breakpoints_does_not_reuse_file_analysis_for_memory_or_mapped_sources(
    monkeypatch, tmp_path
):
    import linecache

    from debugpy.server import source_code
    from debugpy.server.source_mapping import SourceMapEntry, SourceMaps

    # 1. In-memory linecache entry takes precedence over on-disk file reuse.
    mem_path = tmp_path / "mem_mod.py"
    mem_path.write_text("# disk comment\nx = 1\n", encoding="utf-8")
    resolved_mem = str(mem_path.resolve())
    monkeypatch.setitem(
        linecache.cache, resolved_mem, (0, None, ["a = 1\n", "b = 2\n"], resolved_mem)
    )
    assert source_code.FileSourceAnalysis.for_file(resolved_mem) is None

    # 2. Mapped breakpoints resolve against their mapped runtime sources.
    editor = tmp_path / "editor.py"
    runtime_a = tmp_path / "runtime_a.py"
    runtime_b = tmp_path / "runtime_b.py"
    editor.write_text("x = 1\ny = 2\n", encoding="utf-8")
    runtime_a.write_text("\n\n\nra = 1\n", encoding="utf-8")
    runtime_b.write_text("\n\n\n\n\nrb = 1 + 2\n", encoding="utf-8")

    adapter = _make_set_breakpoints_adapter(monkeypatch)
    reads = []
    real_read = source_code.read_source

    def counted_read(*args, **kwargs):
        reads.append(args[0])
        return real_read(*args, **kwargs)

    monkeypatch.setattr(source_code, "read_source", counted_read)
    maps = SourceMaps()
    maps.replace(
        Source(str(editor)),
        [
            SourceMapEntry(
                line=1,
                end_line=1,
                runtime_source=Source(str(runtime_a)),
                runtime_line=4,
            ),
            SourceMapEntry(
                line=2,
                end_line=2,
                runtime_source=Source(str(runtime_b)),
                runtime_line=6,
            ),
        ],
    )
    adapter._source_maps = maps

    try:
        req = _send_set_breakpoints(
            adapter, editor, [{"line": 1}, {"line": 2, "column": 10}]
        )
        assert reads == [Source(str(runtime_b)).path]
        bps = sorted(Breakpoint._all.values(), key=lambda bp: bp.requested_line)
        response_bps = req.response.body["breakpoints"]
        assert [bp["line"] for bp in response_bps] == [1, 2]
        if sys.version_info >= (3, 11):
            assert [(bp.source, bp.line, bp.verified) for bp in bps] == [
                (Source(str(runtime_a)), 4, True),
                (Source(str(runtime_b)), 6, True),
            ]
            # Column span comes from runtime_b line 6 ("rb = 1 + 2"),
            # not editor line 2 ("y = 2").
            assert response_bps[1]["column"] == 6
            assert response_bps[1]["endColumn"] == 11
        else:
            assert [(bp.source, bp.line, bp.verified) for bp in bps] == [
                (Source(str(runtime_a)), 4, True),
                (Source(str(runtime_b)), 6, False),
            ]
            assert "Cannot resolve column breakpoint:" in response_bps[1]["message"]
    finally:
        adapter.channel.close()


@pytest.mark.parametrize("bad_value", [None, "false", "true", 0, 1, []])
def test_validate_adjust_breakpoint_lines_rejects_non_booleans(bad_value):
    from debugpy.common.configuration import (
        validate_adjust_breakpoint_lines,
        validate_integration_options,
    )

    with pytest.raises(ValueError, match="adjustBreakpointLines"):
        validate_adjust_breakpoint_lines(bad_value)
    with pytest.raises(ValueError, match="adjustBreakpointLines"):
        validate_integration_options({"adjustBreakpointLines": bad_value})


def test_set_breakpoints_exact_line_validation_and_precedence(monkeypatch, tmp_path):
    from debugpy.server import source_code

    path = tmp_path / "exact.py"
    path.write_text(
        "first = 1\n"
        "# comment\n"
        "\n"
        "second = 2\n",
        encoding="utf-8",
    )
    adapter = _make_set_breakpoints_adapter(monkeypatch)
    reads = []
    compiles = []
    real_read = source_code.read_source
    real_compile = source_code.compile_analysis

    def counted_read(*args, **kwargs):
        reads.append(args[0])
        return real_read(*args, **kwargs)

    def counted_compile(*args, **kwargs):
        compiles.append(args[1])
        return real_compile(*args, **kwargs)

    monkeypatch.setattr(source_code, "read_source", counted_read)
    monkeypatch.setattr(source_code, "compile_analysis", counted_compile)

    try:
        # Default session (relocate) with mixed per-breakpoint adjustLine overrides.
        req1 = _send_set_breakpoints(
            adapter,
            path,
            [
                {"line": 1, "adjustLine": False},  # exact executable
                {"line": 2, "adjustLine": False},  # comment -> unverified at 2
                {"line": 3, "adjustLine": False},  # blank -> unverified at 3
                {"line": 2},  # default -> relocates to 1
                {"line": 99, "adjustLine": False},  # past EOF -> unverified at 99
                {"line": 2, "column": 1, "adjustLine": True},  # column never relocates
            ],
            seq=1,
        )
        assert len(reads) == 1
        assert len(compiles) == 1
        bps1 = req1.response.body["breakpoints"]
        assert [(bp["line"], bp["verified"]) for bp in bps1] == [
            (1, True),
            (2, False),
            (3, False),
            (1, True),
            (99, False),
            (2, False),
        ]
        for idx in (1, 2, 4):
            assert bps1[idx]["message"] == "No executable code at this line."
        assert "Cannot resolve column breakpoint:" in bps1[5]["message"]

        by_id = {bp.id: bp for bp in Breakpoint._all.values()}
        assert by_id[bps1[0]["id"]].matches_event(None, False)
        assert not by_id[bps1[1]["id"]].matches_event(None, False)
        assert not by_id[bps1[2]["id"]].matches_event(None, False)
        assert by_id[bps1[3]["id"]].matches_event(None, False)
        assert not by_id[bps1[4]["id"]].matches_event(None, False)
        assert not by_id[bps1[5]["id"]].matches_event(None, True)

        # Invalid adjustLine fails atomically without replacing existing breakpoints.
        before_ids = set(Breakpoint._all)
        for bad in ("false", 0, 1, None):
            bad_req = _send_set_breakpoints(
                adapter, path, [{"line": 1, "adjustLine": bad}], seq=2
            )
            assert isinstance(bad_req.response.body, messaging.MessageHandlingError)
            assert "adjustLine" in str(bad_req.response.body)
            assert set(Breakpoint._all) == before_ids

        # Session-level opt-out with per-breakpoint adjustLine=True override and
        # 0-based lines.
        adapter._adjust_breakpoint_lines = False
        adapter._expectations = {"linesStartAt1": False, "columnsStartAt1": True}
        req3 = _send_set_breakpoints(
            adapter,
            path,
            [
                {"line": 0},  # 1-based line 1 (executable)
                {"line": 1},  # 1-based line 2 (comment -> unverified at 0-based 1)
                {"line": 1, "adjustLine": True},  # relocates to 0-based 0
            ],
            seq=3,
        )
        assert len(reads) == 2
        assert len(compiles) == 2
        bps3 = req3.response.body["breakpoints"]
        assert [(bp["line"], bp["verified"]) for bp in bps3] == [
            (0, True),
            (1, False),
            (0, True),
        ]
    finally:
        adapter.channel.close()


def test_exact_line_syntax_error_and_comment_only_module(monkeypatch, tmp_path):
    from debugpy.server import source_code

    broken = tmp_path / "broken_exact.py"
    broken.write_text("def broken(:\n    pass\n", encoding="utf-8")
    comment_only = tmp_path / "comment_only.py"
    comment_only.write_text("# only a comment\n\n", encoding="utf-8")

    adapter = _make_set_breakpoints_adapter(monkeypatch)
    reads = []
    compiles = []
    real_read = source_code.read_source
    real_compile = source_code.compile_analysis

    def counted_read(*args, **kwargs):
        reads.append(args[0])
        return real_read(*args, **kwargs)

    def counted_compile(*args, **kwargs):
        compiles.append(args[1])
        return real_compile(*args, **kwargs)

    monkeypatch.setattr(source_code, "read_source", counted_read)
    monkeypatch.setattr(source_code, "compile_analysis", counted_compile)

    try:
        req_broken = _send_set_breakpoints(
            adapter,
            broken,
            [
                {"line": 1},
                {"line": 1, "adjustLine": False},
                {"line": 2, "adjustLine": False},
            ],
            seq=1,
        )
        assert len(reads) == 1
        assert len(compiles) == 1
        bps = req_broken.response.body["breakpoints"]
        assert (bps[0]["line"], bps[0]["verified"]) == (1, True)
        for bp in bps[1:]:
            assert not bp["verified"]
            assert "Cannot validate breakpoint line:" in bp["message"]
            assert broken.name in bp["message"]
            assert "<debugpy-breakpoint-analysis>" not in bp["message"]

        # Comment-only module must be unverified even on Python 3.10 where
        # compile() emits a synthetic module return on line 1.
        req_comment = _send_set_breakpoints(
            adapter,
            comment_only,
            [{"line": 1, "adjustLine": False}, {"line": 2, "adjustLine": False}],
            seq=2,
        )
        comment_bps = req_comment.response.body["breakpoints"]
        assert [(bp["line"], bp["verified"]) for bp in comment_bps] == [
            (1, False),
            (2, False),
        ]
        for bp in comment_bps:
            assert bp["message"] == "No executable code at this line."
            assert not Breakpoint._all[bp["id"]].matches_event(None, False)
    finally:
        adapter.channel.close()


def test_exact_line_memory_source_map_and_autoreload_rebind(monkeypatch, tmp_path):
    import linecache

    from debugpy.server import source_code
    from debugpy.server.autoreload import Change
    from debugpy.server.source_mapping import SourceMaps

    adapter = _make_set_breakpoints_adapter(monkeypatch)
    adapter._source_maps = SourceMaps()
    adapter._start_request = object()
    adapter._execution = SimpleNamespace(
        breakpoint_exclusion_reason=lambda source: None,
        source_changed=lambda updates: None,
        source_mappings_changed=lambda: None,
    )
    changed_events = []
    monkeypatch.setattr(
        adapter.channel,
        "send_event",
        lambda event, body=None: changed_events.append((event, body)),
    )

    try:
        # 1. In-memory source validated against cached lines.
        mem_name = "<exact-mem-cell>"
        monkeypatch.setitem(
            linecache.cache,
            mem_name,
            (0, None, ["# header\n", "value = 1\n"], mem_name),
        )
        req_mem = _send_set_breakpoints(
            adapter,
            mem_name,
            [{"line": 1, "adjustLine": False}, {"line": 2, "adjustLine": False}],
            seq=1,
        )
        assert [
            (bp["line"], bp["verified"]) for bp in req_mem.response.body["breakpoints"]
        ] == [(1, False), (2, True)]

        # 2. autoReload transitions exact-line breakpoint unverified <-> verified
        # without relocating it.
        reloaded = tmp_path / "reloaded.py"
        reloaded.write_text("first = 1\n# comment\nthird = 3\n", encoding="utf-8")
        req_reload = _send_set_breakpoints(
            adapter, reloaded, [{"line": 2, "adjustLine": False}], seq=2
        )
        bp_resp = req_reload.response.body["breakpoints"][0]
        assert (bp_resp["line"], bp_resp["verified"]) == (2, False)

        changed_events.clear()
        new_text = "first = 1\nsecond = 2\nthird = 3\n"
        reloaded.write_text(new_text, encoding="utf-8")
        new_code = source_code.compile_source(new_text.encode("utf-8"), str(reloaded))
        adapter._on_source_changed(
            Change(
                filename=str(reloaded),
                code=new_code,
                updates=(),
                filenames=frozenset({str(reloaded), Source(str(reloaded)).path}),
            )
        )
        assert len(changed_events) == 1
        assert changed_events[0][0] == "breakpoint"
        assert changed_events[0][1]["breakpoint"]["line"] == 2
        assert changed_events[0][1]["breakpoint"]["verified"] is True
        assert Breakpoint._all[bp_resp["id"]].matches_event(None, False)

        changed_events.clear()
        back_text = "first = 1\n# comment again\nthird = 3\n"
        reloaded.write_text(back_text, encoding="utf-8")
        back_code = source_code.compile_source(back_text.encode("utf-8"), str(reloaded))
        adapter._on_source_changed(
            Change(
                filename=str(reloaded),
                code=back_code,
                updates=(),
                filenames=frozenset({str(reloaded), Source(str(reloaded)).path}),
            )
        )
        assert len(changed_events) == 1
        assert changed_events[0][1]["breakpoint"]["line"] == 2
        assert changed_events[0][1]["breakpoint"]["verified"] is False
        assert not Breakpoint._all[bp_resp["id"]].matches_event(None, False)

        # 3. setSourceMap preserves adjust_line policy across install and removal.
        editor = tmp_path / "mapped_editor.py"
        runtime = tmp_path / "mapped_runtime.py"
        editor.write_text("a = 1\n# editor comment\nb = 2\n", encoding="utf-8")
        runtime.write_text("r = 1\n# runtime comment\n", encoding="utf-8")
        req_map_bp = _send_set_breakpoints(
            adapter, editor, [{"line": 2, "adjustLine": False}], seq=3
        )
        mapped_bp_id = req_map_bp.response.body["breakpoints"][0]["id"]
        assert req_map_bp.response.body["breakpoints"][0]["verified"] is False

        # Map editor line 2 -> runtime line 1 (executable).
        map_req = messaging.Request(
            adapter.channel,
            4,
            "setSourceMap",
            messaging.MessageDict(
                None,
                {
                    "source": messaging.MessageDict(None, {"path": str(editor)}),
                    "sourceMaps": [
                        messaging.MessageDict(
                            None,
                            {
                                "line": 2,
                                "endLine": 2,
                                "runtimeSource": messaging.MessageDict(
                                    None, {"path": str(runtime)}
                                ),
                                "runtimeLine": 1,
                            },
                        )
                    ],
                },
            ),
        )
        changed_events.clear()
        map_req._handle()
        assert Breakpoint._all[mapped_bp_id].verified is True
        assert any(
            ev == "breakpoint"
            and body["breakpoint"]["id"] == mapped_bp_id
            and body["breakpoint"]["verified"] is True
            for ev, body in changed_events
        )

        # Removing the map rebinds back to editor line 2 WITHOUT relocating to line 1.
        clear_req = messaging.Request(
            adapter.channel,
            5,
            "setSourceMap",
            messaging.MessageDict(
                None,
                {
                    "source": messaging.MessageDict(None, {"path": str(editor)}),
                    "sourceMaps": [],
                },
            ),
        )
        changed_events.clear()
        clear_req._handle()
        bp_after = Breakpoint._all[mapped_bp_id]
        assert (bp_after.source, bp_after.line, bp_after.verified) == (
            Source(str(editor)),
            2,
            False,
        )

        # 4. Mapped generated <...> source without linecache validates against
        # the editor source, while unmapped <...> without linecache is unverified.
        gen_map_req = messaging.Request(
            adapter.channel,
            6,
            "setSourceMap",
            messaging.MessageDict(
                None,
                {
                    "source": messaging.MessageDict(None, {"path": str(editor)}),
                    "sourceMaps": [
                        messaging.MessageDict(
                            None,
                            {
                                "line": 1,
                                "endLine": 3,
                                "runtimeSource": messaging.MessageDict(
                                    None, {"path": "<unmaterialized-cell>"}
                                ),
                                "runtimeLine": 1,
                            },
                        )
                    ],
                },
            ),
        )
        gen_map_req._handle()
        req_gen = _send_set_breakpoints(
            adapter,
            editor,
            [{"line": 1, "adjustLine": False}, {"line": 2, "adjustLine": False}],
            seq=7,
        )
        assert [
            (bp["line"], bp["verified"]) for bp in req_gen.response.body["breakpoints"]
        ] == [(1, True), (2, False)]

        req_unmapped_gen = _send_set_breakpoints(
            adapter, "<no-such-mem-source>", [{"line": 1, "adjustLine": False}], seq=8
        )
        unmapped_bp = req_unmapped_gen.response.body["breakpoints"][0]
        assert not unmapped_bp["verified"]
        assert "Cannot validate breakpoint line:" in unmapped_bp["message"]
        assert not Breakpoint._all[unmapped_bp["id"]].matches_event(None, False)

        # 5. Missing-file and backend-exclusion diagnostics take precedence.
        missing = tmp_path / "does_not_exist.py"
        req_missing = _send_set_breakpoints(
            adapter, missing, [{"line": 1, "adjustLine": False}], seq=9
        )
        missing_bp = req_missing.response.body["breakpoints"][0]
        assert not missing_bp["verified"]
        assert missing_bp["message"] == "Breakpoint in file that does not exist."
        assert not Breakpoint._all[missing_bp["id"]].matches_event(None, False)

        adapter._execution = SimpleNamespace(
            breakpoint_exclusion_reason=lambda src: "excluded by backend",
            source_changed=lambda updates: None,
            source_mappings_changed=lambda: None,
        )
        req_excluded = _send_set_breakpoints(
            adapter, runtime, [{"line": 1, "adjustLine": False}], seq=10
        )
        excluded_bp = req_excluded.response.body["breakpoints"][0]
        assert not excluded_bp["verified"]
        assert excluded_bp["message"] == "excluded by backend"
    finally:
        adapter.channel.close()


def test_adapter_adjust_breakpoint_lines_reset_on_disconnect(monkeypatch):
    from threading import Event

    from debugpy.server import api
    from debugpy.server.adapters import Adapter

    events = []
    adapter = Adapter.__new__(Adapter)
    adapter.channel = SimpleNamespace(
        name="adjust-reset",
        stream=object(),
        send_event=lambda event, body=None: events.append((event, body)),
    )
    adapter._template_locations = TemplateLocations(adapter.channel)
    adapter._execution = SimpleNamespace(supports_data_breakpoints=False)
    adapter._tracer = SimpleNamespace(
        break_on_system_exit=None,
        cancel_main_thread_interrupt=lambda: None,
        configure_debugger_properties=lambda properties: None,
        reset_session_events=lambda: None,
        stop_thread_reaper=lambda: None,
        _trace_paths={},
    )
    adapter._is_initialized = True
    adapter._start_request = None
    adapter._path_mapper = None
    monkeypatch.setattr(Adapter, "connected_event", Event())
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(api._settrace, "called", True)
    try:
        assert adapter._adjust_breakpoint_lines is True
        request = messaging.Request(
            adapter.channel,
            1,
            "attach",
            messaging.MessageDict(None, {"adjustBreakpointLines": False}),
        )
        request.arguments.message = request
        adapter.attach_request(request)
        assert adapter._adjust_breakpoint_lines is False
        assert events == [("initialized", None)]
        adapter._reset_session_state()
        assert adapter._adjust_breakpoint_lines is True
    finally:
        adapter._template_locations.close()
