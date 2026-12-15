# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Source policy decisions without requiring filesystem symlink privileges."""

import linecache
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import create_autospec

import pytest

from debugpy.common import json, log
from debugpy.server import frameworks, source_code
from debugpy.server.adapters import Adapter
from debugpy.server.eval import Scope, VariableContainer
from debugpy.server.frameworks.django import DjangoFramework
from debugpy.server.frameworks.jinja2 import Jinja2Framework
from debugpy.server.path_mapping import PathMapper
from debugpy.server.source_paths import SourcePaths
from debugpy.server.sources import SourceRegistry
from debugpy.server.tracing import tracer as the_tracer
from debugpy.server.tracing.exception_handler import ExceptionHandler
from debugpy.server.tracing.frames import (
    ExceptionBreakMode,
    ExceptionInfo,
    Source,
    StackFrame,
    Thread,
)


@pytest.fixture
def aliases(tmp_path, monkeypatch):
    physical_root = tmp_path / "physical"
    physical_root.mkdir()
    physical = physical_root / "app.py"
    physical.write_text("value = 1\n", encoding="utf-8")
    roots = [tmp_path / "first", tmp_path / "second"]
    resolve = Path.resolve

    def resolve_alias(path, *args, **kwargs):
        path = path.absolute()
        for root in roots:
            try:
                relative = path.relative_to(root)
            except ValueError:
                continue
            return resolve(physical_root / relative, *args, **kwargs)
        return resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve_alias)
    return physical, roots[0] / "app.py", roots[1] / "app.py"


def test_logical_spelling_does_not_change_source_equivalence(aliases):
    physical, first, second = map(lambda path: Source(str(path)), aliases)
    assert first.logical_path != physical.path
    assert second.logical_path != first.logical_path
    assert physical == first == second
    assert {physical: "breakpoints"}[second] == "breakpoints"


def test_runtime_spelling_is_preserved_without_discovering_aliases(aliases):
    physical, first, _ = aliases
    paths = SourcePaths()
    assert paths.source(Source(str(first))) == {"path": str(first)}
    assert paths.source(Source(str(physical))) == {"path": str(physical)}


def test_first_client_alias_wins_over_runtime_and_later_client_aliases(aliases):
    physical, first, second = aliases
    paths = SourcePaths()
    runtime = Source(str(first))
    assert paths.source(runtime)["path"] == str(first)
    paths.register_client(Source(str(second)), str(second))
    paths.register_client(Source(str(first)), str(first))
    assert paths.source(runtime) == {"path": str(second)}
    assert paths.source(Source(str(physical))) == {"path": str(second)}
    assert paths.server_path(runtime) == str(second)


@pytest.mark.parametrize("runtime_alias", [False, True])
def test_mapping_preserves_server_alias_and_opaque_client_path(
    aliases, runtime_alias, monkeypatch
):
    physical, first, _ = aliases
    client = r"Z:\Editor\Workspace\app.py"
    mapper = PathMapper(
        [{"localRoot": r"Z:\Editor\Workspace", "remoteRoot": str(first.parent)}]
    )
    paths = SourcePaths(mapper)
    source = paths.from_client(client)
    assert source.path == str(physical)
    assert source.logical_path == str(first)
    runtime = Source(str(first if runtime_alias else physical))
    assert paths.source(runtime) == {"path": client, "sourceReference": 0}

    def no_filesystem_resolution(*args, **kwargs):
        pytest.fail("Presentation must use the already canonical source identity")

    monkeypatch.setattr(Path, "resolve", no_filesystem_resolution)
    paths.register_client(source, client)
    assert paths.source(runtime) == {"path": client, "sourceReference": 0}
    assert paths.server_path(runtime) == str(first)


@pytest.mark.parametrize("logical_paths", [False, True])
@pytest.mark.parametrize("python_frame", [False, True])
def test_mapped_scope_preserves_symlink_policy(
    aliases, monkeypatch, logical_paths, python_frame
):
    physical, first, _ = aliases
    mapper = PathMapper(
        [{"localRoot": r"Z:\Editor\Workspace", "remoteRoot": str(first.parent)}]
    )
    adapter = Adapter.__new__(Adapter)
    adapter._source_paths = SourcePaths(mapper) if logical_paths else None
    adapter._sources = SourceRegistry(mapper, adapter._source_paths)
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(VariableContainer, "_all", {})
    source = Source(str(physical))
    frame = SimpleNamespace(
        python_frame=(
            SimpleNamespace(f_code=compile("value = 1\n", str(physical), "exec"))
            if python_frame
            else None
        ),
        source=lambda: source,
        line=1,
    )
    mapped = {"path": r"Z:\Editor\Workspace\app.py", "sourceReference": 0}
    assert source.__getstate__() == mapped
    scope = Scope(frame, "local", {})
    expected = mapped if logical_paths else {"path": str(physical)}
    assert json.JsonEncoder().encode(scope.__getstate__()["source"]) == (
        json.JsonEncoder().encode(expected)
    )
    assert source.__getstate__() == mapped


def test_explicit_alias_overrides_mapping_fallback_but_not_later_requests(aliases):
    physical, first, second = aliases
    mapper = PathMapper(
        [
            {"localRoot": "/first", "remoteRoot": str(first.parent)},
            {"localRoot": "/second", "remoteRoot": str(second.parent)},
        ],
        client_os="UNIX",
    )
    paths = SourcePaths(mapper)
    runtime = Source(str(physical))
    assert paths.source(runtime)["path"] == "/first/app.py"
    paths.register_client(paths.from_client("/second/app.py"), "/second/app.py")
    paths.register_client(paths.from_client("/first/app.py"), "/first/app.py")
    assert paths.source(runtime)["path"] == "/second/app.py"
    assert mapper.remote_to_local(runtime.path) == "/first/app.py"


@pytest.mark.parametrize("register_first", [False, True])
def test_unmapped_reference_reads_canonical_file_and_is_reused(
    aliases, tmp_path, register_first
):
    physical, first, _ = aliases
    mapper = PathMapper(
        [{"localRoot": "/client", "remoteRoot": str(tmp_path / "other")}]
    )
    paths = SourcePaths(mapper)
    sources = SourceRegistry(mapper, paths)
    source = Source(str(first))
    if register_first:
        paths.register_client(source, str(first))
    state = sources.source(source)
    assert state["path"] == str(first)
    reference = state["sourceReference"]
    assert reference > 0
    assert sources.resolve(reference).path == str(physical)
    assert (
        Path(sources.resolve(reference).path).read_text(encoding="utf-8")
        == "value = 1\n"
    )
    assert sources.drain_events() == [{"reason": "new", "source": state}]
    assert sources.source(Source(str(physical))) == state
    sources.refresh()
    assert sources.drain_events() == []

    paths.register_client(source, str(first))
    paths.register_client(Source(str(physical)), str(physical))
    assert sources.source(source) == state
    assert sources.source(Source(str(physical))) == state
    assert sources.resolve(reference).path == str(physical)


@pytest.mark.parametrize("cache_alias", ["runtime", "canonical"])
def test_cache_key_does_not_replace_runtime_or_client_presentation(
    aliases, monkeypatch, cache_alias
):
    physical, first, second = aliases
    cache_key = str(first if cache_alias == "runtime" else physical)
    text = "# cached\nvalue = 2\n"
    monkeypatch.setattr(
        linecache,
        "cache",
        {cache_key: (len(text), None, text.splitlines(True), cache_key)},
    )
    paths = SourcePaths()
    sources = SourceRegistry(paths=paths)
    state = sources.source(Source(str(first)))
    reference = state["sourceReference"]
    assert state == {"path": str(first), "sourceReference": reference}
    sources.drain_events()

    assert sources.source(Source(str(physical))) == state
    assert sources.source(Source(str(second))) == state
    sources.refresh()
    assert sources.drain_events() == []
    resolved = sources.resolve(reference)
    assert resolved.path == str(physical)
    assert resolved.runtime_path == cache_key
    assert (
        source_code.read_source(resolved.path, cache_key=resolved.runtime_path) == text
    )

    paths.register_client(Source(str(second)), str(second))
    paths.register_client(Source(str(first)), str(first))
    client_state = {"path": str(second), "sourceReference": reference}
    assert sources.source(Source(str(physical))) == client_state
    sources.refresh()
    assert sources.drain_events() == [{"reason": "changed", "source": client_state}]

    del linecache.cache[cache_key]
    sources.refresh()
    assert sources.source(Source(str(first))) == client_state
    resolved = sources.resolve(reference)
    assert (
        source_code.read_source(resolved.path, cache_key=resolved.runtime_path)
        == "value = 1\n"
    )
    assert sources.drain_events() == [{"reason": "changed", "source": client_state}]


def test_cached_source_serializes_with_current_session_policy(aliases, monkeypatch):
    physical, first, second = aliases
    adapter = Adapter.__new__(Adapter)
    monkeypatch.setattr(Adapter, "instance", adapter)
    source = Source(str(first))
    assert source.__getstate__() == {"path": str(physical)}

    adapter._source_paths = SourcePaths()
    adapter._source_paths.register_client(Source(str(second)), str(second))
    exception = ExceptionInfo(
        ValueError("example"), ExceptionBreakMode.ALWAYS, str(first)
    )
    assert json.JsonEncoder().encode({"source": source}) == (
        json.JsonEncoder().encode({"source": {"path": str(second)}})
    )
    assert exception.__getstate__()["details"]["source"] == str(second)
    assert adapter._module_state({"path": str(physical)}) == {"path": str(second)}

    adapter._source_paths = None
    assert source.__getstate__() == {"path": str(physical)}
    assert exception.__getstate__()["details"]["source"] == str(first)
    assert adapter._module_state({"path": str(first)}) == {"path": str(first)}


@pytest.mark.parametrize("logical_mode", [False, True])
@pytest.mark.parametrize(
    "framework_type", [DjangoFramework, Jinja2Framework], ids=["django", "jinja"]
)
def test_template_exception_source_matches_synthetic_frame(
    aliases, monkeypatch, logical_mode, framework_type
):
    physical, first, second = aliases
    adapter = Adapter.__new__(Adapter)
    adapter._source_paths = SourcePaths() if logical_mode else None
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(
        frameworks,
        "_active_framework",
        framework_type(SimpleNamespace(_template_locations=None)),
    )

    class TemplateSyntaxError(Exception):
        __module__ = (
            "django.template"
            if framework_type is DjangoFramework
            else "jinja2.exceptions"
        )
        template_debug = {"name": str(first), "line": 1}
        filename = str(first)
        lineno = 1

    thread = create_autospec(Thread, instance=True)
    thread.synthetic_frames = []
    thread.current_exception = None
    thread.current_exception_line = None
    thread.current_exception_frame = None
    tracer = create_autospec(type(the_tracer), instance=True)
    tracer.is_dispatching_gui_events.return_value = False
    tracer.is_trace_excluded.return_value = False
    tracer._engine = SimpleNamespace(on_breakpoints_changed=lambda: None)
    handler = ExceptionHandler(tracer, log)
    handler.break_on_raised_exceptions = True
    handler.process_exception(TemplateSyntaxError("invalid template"), thread, "raise")

    (frame,) = thread.synthetic_frames
    exception = thread.current_exception
    expected = str(first if logical_mode else physical)
    assert frame.source().__getstate__()["path"] == expected
    assert exception.__getstate__()["details"]["source"] == expected

    if adapter._source_paths is not None:
        adapter._source_paths.register_client(Source(str(second)), str(second))
        assert frame.source().__getstate__()["path"] == str(second)
        assert exception.__getstate__()["details"]["source"] == str(second)

    adapter._source_paths = None
    assert exception.__getstate__()["details"]["source"] == str(physical)


@pytest.mark.parametrize("filename", ["<string>", "<stdin>", "missing.py"])
def test_logical_policy_does_not_fabricate_unavailable_paths(filename):
    assert SourcePaths().source(Source(filename)) == {"path": filename}


def test_relative_existing_source_keeps_an_absolute_logical_path(aliases, monkeypatch):
    physical, first, _ = aliases
    monkeypatch.chdir(first.parent.parent)
    source = Source(str(first.relative_to(first.parent.parent)))
    assert source.path == str(physical)
    assert source.logical_path == str(first)
