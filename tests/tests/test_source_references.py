# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import linecache
import gc
import os
import sys
import zipfile
from types import ModuleType, SimpleNamespace
from weakref import ref

import pytest

from debugpy.common import messaging
from debugpy.server import source_code
from debugpy.server.eval import Scope, VariableContainer
from debugpy.server.path_mapping import PathMapper
from debugpy.server.source_paths import SourcePaths
from debugpy.server.sources import SourceRegistry
from debugpy.server.tracing import Breakpoint, Source
from debugpy.server.tracing import frame_classification
from debugpy.server.tracing.source_positions import resolve_column
from tests.tests.test_source_mapping import adapter as adapter, request


@pytest.fixture
def memory(monkeypatch):
    monkeypatch.setattr(linecache, "cache", {})

    def store(filename="<cell>", text="value = 1\n"):
        linecache.cache[filename] = (len(text), None, text.splitlines(True), filename)
        return Source(filename)

    return store


@pytest.fixture
def source_adapter(adapter):
    adapter._sources = SourceRegistry()
    return adapter


def test_registry_registration_only_executes_internal_frames(memory):
    source = memory()
    registry = SourceRegistry()
    calls = []

    def trace(frame, event, arg):
        if (
            event == "call"
            and frame.f_globals.get("__name__") == SourceRegistry.__module__
        ):
            calls.append(
                (
                    frame.f_code.co_name,
                    frame.f_code.co_filename,
                    frame_classification.is_internal_python_frame(frame),
                )
            )
        return trace

    previous_trace = sys.gettrace()
    try:
        sys.settrace(trace)
        registry.source(source)
    finally:
        sys.settrace(previous_trace)
    assert calls
    assert all(internal for _, _, internal in calls), calls


@pytest.mark.parametrize("text", ["", "value = '\u00e9'\n"])
def test_memory_content_identity_and_lifecycle(memory, text):
    source = memory(text=text)
    registry = SourceRegistry()
    state = registry.source(source)
    reference = state["sourceReference"]
    assert reference > 0
    assert state == {"name": "<cell>", "sourceReference": reference}
    assert registry.resolve(reference) == source
    assert source_code.read_source(source.path) == text
    assert registry.source(Source("<cell>")) == state
    assert registry.drain_events() == [{"reason": "new", "source": state}]

    memory(text="# replacement\n")
    registry.refresh()
    assert registry.drain_events() == [{"reason": "changed", "source": state}]
    registry.refresh()
    assert registry.drain_events() == []
    del linecache.cache[source.path]
    registry.refresh()
    assert registry.drain_events() == [{"reason": "removed", "source": state}]
    with pytest.raises(OSError):
        source_code.read_source(registry.resolve(reference).path)
    memory(text=text)
    registry.refresh()
    assert registry.drain_events() == [{"reason": "new", "source": state}]
    assert registry.source(source) == state


def test_retired_session_does_not_reuse_references(memory):
    source = memory()
    first = SourceRegistry()
    reference = first.source(source)["sourceReference"]
    first.close()
    second = SourceRegistry()
    assert second.source(source)["sourceReference"] != reference
    for registry in (first, second):
        with pytest.raises(ValueError, match="Unknown sourceReference"):
            registry.resolve(reference)
    assert first.loaded_sources() == []
    assert first.drain_events() == []


@pytest.mark.parametrize("logical_paths", [False, True])
def test_generated_scope_retains_pathless_reference(
    source_adapter, memory, monkeypatch, logical_paths
):
    source = memory()
    source_adapter._source_paths = SourcePaths() if logical_paths else None
    monkeypatch.setattr(VariableContainer, "_all", {})
    frame = SimpleNamespace(python_frame=None, source=lambda: source, line=1)
    scope = Scope(frame, "local", {})
    state = scope.__getstate__()["source"]
    if isinstance(state, Source):
        state = state.__getstate__()
    assert state == source.__getstate__()
    assert state["sourceReference"] > 0
    assert "path" not in state


def test_reference_survives_memory_to_file_transition(memory, tmp_path):
    filename = str(tmp_path / "source.py")
    source = memory(filename, "value = 1\n")
    registry = SourceRegistry()
    state = registry.source(source)
    with open(filename, "w", encoding="utf-8") as file:
        file.write("value = 2\n")
    del linecache.cache[filename]
    assert registry.source(source) == state
    assert source_code.read_source(registry.resolve(state["sourceReference"]).path) == (
        "value = 2\n"
    )


def test_relative_memory_source_precedes_existing_file(
    source_adapter, memory, monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    filename = "generated.py"
    disk = tmp_path / filename
    disk.write_text("disk = True\n", encoding="utf-8")
    source = memory(filename, "# generated\nmemory = True\n")
    state = source_adapter._sources.source(source)
    reference = state["sourceReference"]

    assert source.path == str(disk.resolve())
    assert source.runtime_path == filename
    assert source_adapter.source_request(
        request(source_adapter, "source", {"sourceReference": reference})
    ) == {"content": "# generated\nmemory = True\n"}

    source_adapter.setBreakpoints_request(
        request(
            source_adapter,
            "setBreakpoints",
            {
                "source": {"path": str(disk)},
                "breakpoints": [{"line": 1}],
            },
        )
    )
    bp = next(iter(Breakpoint._all.values()))
    assert bp.verified
    assert bp.line == 2
    assert bp.requested_source.runtime_path == filename


def test_relative_memory_to_file_transition(memory, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    filename = "generated.py"
    source = memory(filename, "memory = True\n")
    registry = SourceRegistry()
    initial = registry.source(source)
    reference = initial["sourceReference"]
    registry.drain_events()

    del linecache.cache[filename]
    disk = tmp_path / filename
    disk.write_text("disk = True\n", encoding="utf-8")
    registry.refresh()

    current = registry.source(Source(filename))
    resolved = registry.resolve(reference)
    assert current["sourceReference"] == reference
    assert current["path"] == str(disk.resolve())
    assert resolved.path == str(disk.resolve())
    assert source_code.read_source(
        resolved.path, cache_key=resolved.runtime_path
    ) == "disk = True\n"
    assert registry.drain_events() == [{"reason": "changed", "source": current}]


def test_source_observer_preserves_interleaved_alias_content(memory, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "source.py"
    path.write_text("disk = True\n", encoding="utf-8")
    absolute = memory(str(path), "absolute = True\n")
    relative = memory(path.name, "relative = True\n")
    assert absolute == relative
    registry = SourceRegistry()
    observe = registry.source_observer()

    state = observe(absolute)
    reference = state["sourceReference"]
    assert observe(relative) == state
    assert registry.content(reference) == ("relative = True\n", None)
    assert observe(absolute) == state
    assert registry.content(reference) == ("absolute = True\n", None)
    assert [event["reason"] for event in registry.drain_events()] == ["new", "changed", "changed"]


def test_source_observer_respects_a_new_alias_binding(monkeypatch, tmp_path):
    sources = []
    filename = "source.py"
    for name in ("first", "second"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / filename).write_text("value = 1\n", encoding="utf-8")
        monkeypatch.chdir(directory)
        sources.append(Source(filename))
    first, second = sources
    registry = SourceRegistry()
    second_state = registry.source(second)
    observe = registry.source_observer()
    assert observe(first) == {"path": first.path}
    assert observe(second) == second_state
    assert observe(first) == second_state


def test_catalogue_does_not_retain_application_modules(tmp_path):
    filename = tmp_path / "temporary_module.py"
    filename.write_text("value = 1\n", encoding="utf-8")
    module = ModuleType("_debugpy_source_registry_test")
    module.__file__ = str(filename)
    reference = ref(module)
    registry = SourceRegistry()
    sys.modules[module.__name__] = module
    try:
        assert {"path": str(filename.resolve())} in registry.loaded_sources()
    finally:
        sys.modules.pop(module.__name__)
    del module
    gc.collect()
    assert reference() is None


def test_source_request_detects_initially_unavailable_text(source_adapter, memory):
    registry = source_adapter._sources
    state = registry.source(Source("<cell>"))
    reference = state["sourceReference"]
    req = request(source_adapter, "source", {"sourceReference": reference})
    for _ in range(2):
        with pytest.raises(messaging.InvalidMessageError, match="Cannot read source"):
            source_adapter.source_request(req)
    assert [body["reason"] for _, body in source_adapter.channel.events] == ["new"]
    memory(text="")
    assert source_adapter.source_request(req) == {"content": ""}
    assert source_adapter.source_request(req) == {"content": ""}
    assert [body for _, body in source_adapter.channel.events] == [
        {"reason": "new", "source": state},
        {"reason": "changed", "source": state},
    ]


@pytest.mark.parametrize("logical_paths", [False, True])
def test_unmapped_file_reference_is_stable_and_uses_python_encoding(
    tmp_path, source_adapter, logical_paths
):
    file = tmp_path / "source.py"
    file.write_bytes(b"# coding: latin-1\nvalue = '\xe9'\n")
    mapper = PathMapper(
        [{"localRoot": "/client", "remoteRoot": str(tmp_path / "other")}]
    )
    paths = SourcePaths(mapper) if logical_paths else None
    registry = source_adapter._sources = SourceRegistry(mapper, paths)
    source = Source(str(file))
    state = registry.source(source)
    reference = state["sourceReference"]
    assert registry.source(Source(str(file))) == state
    response = source_adapter.source_request(
        request(source_adapter, "source", {"sourceReference": reference})
    )
    assert response == {"content": "# coding: latin-1\nvalue = '\u00e9'\n"}
    assert [body["reason"] for _, body in source_adapter.channel.events] == ["new"]
    file.unlink()
    with pytest.raises(messaging.InvalidMessageError, match="Source unavailable"):
        source_adapter.source_request(
            request(source_adapter, "source", {"sourceReference": reference})
        )
    assert source_adapter.channel.events[-1][1]["reason"] == "removed"


@pytest.mark.parametrize("reference", [-1, True, 2**30])
def test_invalid_reference_does_not_replace_path_breakpoints(
    source_adapter, tmp_path, reference
):
    filename = tmp_path / "file.py"
    filename.write_text("value = 1\n", encoding="utf-8")
    source_adapter.setBreakpoints_request(
        request(
            source_adapter,
            "setBreakpoints",
            {"source": {"path": str(filename)}, "breakpoints": [{"line": 1}]},
        )
    )
    before = dict(Breakpoint._all)
    with pytest.raises(messaging.InvalidMessageError):
        source_adapter.setBreakpoints_request(
            request(
                source_adapter,
                "setBreakpoints",
                {
                    "source": {"path": str(filename), "sourceReference": reference},
                    "breakpoints": [],
                },
            )
        )
    assert Breakpoint._all == before


@pytest.mark.parametrize("reference_first", [False, True])
def test_reference_and_path_replace_one_breakpoint_set(
    source_adapter, memory, reference_first
):
    source = memory(text="first = 1\nsecond = 2\n")
    registry = source_adapter._sources
    reference = registry.source(source)["sourceReference"]
    referenced = {"sourceReference": reference, "path": "wrong-file.py"}
    named = {"path": source.path}
    first, second = (referenced, named) if reference_first else (named, referenced)
    for descriptor, line in ((first, 1), (second, 2)):
        req = request(
            source_adapter,
            "setBreakpoints",
            {
                "source": descriptor,
                "breakpoints": [{"line": line}],
            },
        )
        source_adapter.setBreakpoints_request(req)
        assert len(Breakpoint._all) == 1
        bp = next(iter(Breakpoint._all.values()))
        assert bp.source == source
        assert bp.line == line
        assert bp.verified
        assert req.response.body["breakpoints"][0]["source"].__getstate__() == (
            registry.source(source)
        )
    source_adapter.setBreakpoints_request(
        request(
            source_adapter,
            "setBreakpoints",
            {"source": referenced, "breakpoints": []},
        )
    )
    assert not Breakpoint._all


def test_reference_only_source_and_zero_reference_errors(source_adapter, memory):
    source = memory()
    reference = source_adapter._sources.source(source)["sourceReference"]
    req = request(
        source_adapter,
        "setBreakpoints",
        {
            "source": {"sourceReference": reference},
            "breakpoints": [{"line": 1}],
        },
    )
    source_adapter.setBreakpoints_request(req)
    assert next(iter(Breakpoint._all.values())).source == source
    for value in (0, -1, True, 2**30):
        with pytest.raises(messaging.InvalidMessageError):
            source_adapter.source_request(
                request(
                    source_adapter,
                    "source",
                    {"sourceReference": value, "source": {"path": source.path}},
                )
            )


def test_source_lookup_never_calls_lazy_loader(monkeypatch, tmp_path):
    filename = str(tmp_path / "missing.py")

    def loader():
        pytest.fail("A loader may hold a suspended application lock")

    monkeypatch.setitem(linecache.cache, filename, (loader,))
    with pytest.raises(OSError):
        source_code.read_source(filename)


def test_zip_archive_source_and_reference(tmp_path, monkeypatch):
    archive_path = tmp_path / "application.zip"
    member = "package/generated.py"
    raw_source = b"# coding: latin-1\r\nvalue = '\xe9'\r\n\r\n"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(member, raw_source)

    filename = os.path.join(str(archive_path), member)

    def unused_loader():
        pytest.fail("Archive lookup must not invoke a lazy linecache loader")

    class ApplicationImporter:
        def get_data(self, path):
            pytest.fail("Archive lookup must not use a cached application importer")

    monkeypatch.setitem(sys.path_importer_cache, str(archive_path), ApplicationImporter())
    monkeypatch.setitem(linecache.cache, filename, (unused_loader,))
    source = Source(filename)
    registry = SourceRegistry()
    state = registry.source(source)

    reference = state["sourceReference"]
    assert reference > 0
    assert registry.content(reference) == (
        "# coding: latin-1\nvalue = '\u00e9'\n\n", None
    )
    registry.drain_events()
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr(member, b"value = 'changed source'\n")
    registry.refresh()
    assert registry.content(reference) == ("value = 'changed source'\n", None)
    assert registry.drain_events() == [{"reason": "changed", "source": state}]


def test_cached_file_source_is_used_only_after_file_removal(tmp_path, monkeypatch):
    file = tmp_path / "cached.py"
    text = "# cached source\nvalue = 1\n"
    file.write_text("value = 0\n", encoding="utf-8")
    info = file.stat()
    filename = str(file)
    monkeypatch.setitem(linecache.cache, filename, (
        len(text),
        info.st_mtime,
        text.splitlines(True),
        filename,
    ))
    assert source_code.read_source(filename) == "value = 0\n"

    file.unlink()
    assert source_code.read_source(filename) == text
    registry = SourceRegistry()
    state = registry.source(Source(filename))
    assert state["sourceReference"] > 0


@pytest.mark.skipif(sys.version_info < (3, 13), reason="Requires the CPython REPL cache")
def test_repl_interactive_cache_lookup_and_registration(monkeypatch):
    filename = "<python-input-34>"
    content = "def answer():\n    return '\u00e9'\n"
    cache = {
        (filename, "<module>", 1): (
            len(content),
            None,
            content.splitlines(True),
            filename,
        ),
        (filename, "answer", 1): (
            len(content),
            None,
            content.splitlines(True),
            filename,
        ),
    }
    monkeypatch.setattr(linecache, "_interactive_cache", cache, raising=False)

    assert source_code.read_source(filename) == content
    state = SourceRegistry().source(Source(filename))
    assert state == {"name": filename, "sourceReference": state["sourceReference"]}
    assert state["sourceReference"] > 0


@pytest.mark.parametrize("cache_kind", ["ambiguous", "missing", "malformed"])
@pytest.mark.skipif(sys.version_info < (3, 13), reason="Requires the CPython REPL cache")
def test_repl_interactive_cache_unavailable(monkeypatch, cache_kind):
    filename = "<python-input-35>"
    cache: dict[tuple[str, str, int], tuple] = {
        (filename, "<module>", 1): (1, None, ["one\n"], filename),
        (filename, "nested", 1): (1, None, ["two\n"], filename),
    }
    if cache_kind == "missing":
        monkeypatch.delattr(linecache, "_interactive_cache", raising=False)
    else:
        if cache_kind == "malformed":
            cache[filename, "nested", 1] = (1, None, [object()], filename)
        monkeypatch.setattr(linecache, "_interactive_cache", cache, raising=False)
    assert source_code.interactive_source(filename) is None


def test_memory_python_is_not_an_internal_frame_or_template(source_adapter, memory):
    source = memory(text="# comment\nvalue = 1\n")
    assert not frame_classification.is_internal_python_filename(source.path)
    assert frame_classification.is_internal_python_filename("<frozen runpy>")
    source_adapter.setBreakpoints_request(
        request(
            source_adapter,
            "setBreakpoints",
            {"source": {"path": source.path}, "breakpoints": [{"line": 1}]},
        )
    )
    bp = next(iter(Breakpoint._all.values()))
    assert bp.verified and not bp.is_template
    assert bp.line == 2
    bp.source.__getstate__()
    del linecache.cache[source.path]
    assert not frame_classification.is_internal_python_filename(source.path)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_memory_column_breakpoints_use_available_text(source_adapter, memory):
    text = "first = 1; second = first + 2\n"
    source = memory(text=text)
    column = text.index("first +") + 1
    assert resolve_column(source.path, 1, column) == (1, column, column + len("first"))
    source_adapter.setBreakpoints_request(
        request(
            source_adapter,
            "setBreakpoints",
            {
                "source": source_adapter._sources.source(source),
                "breakpoints": [{"line": 1, "column": column}],
            },
        )
    )
    bp = next(iter(Breakpoint._all.values()))
    assert bp.verified
    assert bp.column == column


def test_file_changes_keep_identity_and_deduplicate_events(tmp_path):
    file = tmp_path / "changing.py"
    file.write_text("value = 1\n", encoding="utf-8")
    mapper = PathMapper(
        [{"localRoot": "/client", "remoteRoot": str(tmp_path / "else")}]
    )
    registry = SourceRegistry(mapper)
    state = registry.source(Source(str(file)))
    registry.drain_events()
    info = file.stat()
    file.write_text("value = 2\n", encoding="utf-8")
    os.utime(file, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))
    registry.refresh()
    assert registry.source(Source(str(file))) == state
    assert registry.drain_events() == [{"reason": "changed", "source": state}]


def test_unchanged_file_source_skips_resolve_and_detects_edits(tmp_path, monkeypatch):
    from pathlib import Path

    file = tmp_path / "steady.py"
    file.write_text("value = 1\n", encoding="utf-8")
    abs_path = str(file.resolve())
    registry = SourceRegistry()
    initial = Source(abs_path)
    state = registry.source(initial)
    registry.drain_events()

    resolve_calls = 0
    original_resolve = Path.resolve

    def counting_resolve(self, *args, **kwargs):
        nonlocal resolve_calls
        resolve_calls += 1
        return original_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", counting_resolve)

    # Cached absolute file skips Path.resolve on known_source, _observe, and refresh.
    known = registry.known_source(abs_path)
    assert known is not None and known.path == initial.path
    observed = set()
    observe = registry.source_observer(observed_entries=observed)
    assert observe(known) == state
    assert len(observed) == 1
    registry.refresh(exclude=observed)
    assert resolve_calls == 0
    assert registry.drain_events() == []

    # Editing the file invalidates the stat signature and triggers a change event.
    info = file.stat()
    file.write_text("value = 222\n", encoding="utf-8")
    os.utime(file, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))
    assert registry.known_source(abs_path) is None
    assert registry.source(Source(abs_path)) == state
    assert registry.drain_events() == [{"reason": "changed", "source": state}]


def test_unchanged_symlink_source_skips_resolve_and_detects_retarget(
    tmp_path, monkeypatch
):
    from pathlib import Path

    target_a = tmp_path / "target_a.py"
    target_b = tmp_path / "target_b.py"
    target_a.write_text("x = 1\n", encoding="utf-8")
    target_b.write_text("x = 2222\n", encoding="utf-8")
    link = tmp_path / "link.py"
    try:
        link.symlink_to(target_a)
    except OSError:
        pytest.skip("symlinks unavailable in this environment")

    registry = SourceRegistry()
    first = Source(str(link))
    state = registry.source(first)
    registry.drain_events()

    resolve_calls = 0
    original_resolve = Path.resolve

    def counting_resolve(self, *args, **kwargs):
        nonlocal resolve_calls
        resolve_calls += 1
        return original_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", counting_resolve)
    cached = registry.known_source(str(link))
    assert cached is not None
    assert registry.source(cached) == state
    assert resolve_calls == 0

    # Retargeting the symlink invalidates known_source and updates canonical path.
    link.unlink()
    link.symlink_to(target_b)
    assert registry.known_source(str(link)) is None
    updated = registry.source(Source(str(link)))
    assert updated["path"] == str(target_b.resolve())
    assert resolve_calls > 0


def test_observing_context_deduplicates_file_stats_per_request(tmp_path, monkeypatch):
    file = tmp_path / "dedup_stat.py"
    file.write_text("value = 1\n", encoding="utf-8")
    abs_path = str(file.resolve())
    registry = SourceRegistry()
    initial = Source(abs_path)
    state = registry.source(initial)
    registry.drain_events()

    stat_calls = 0
    real_stat = os.stat

    def counting_stat(path, *args, **kwargs):
        nonlocal stat_calls
        if str(path) == abs_path:
            stat_calls += 1
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", counting_stat)
    observe = registry.source_observer()
    with registry.observing():
        for _ in range(3):
            known = registry.known_source(abs_path)
            assert known is not None
            assert observe(known) == state
    assert stat_calls == 1

    # Outside observing(), subsequent edits are detected normally.
    info = real_stat(abs_path)
    file.write_text("value = 999\n", encoding="utf-8")
    os.utime(abs_path, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))
    assert registry.known_source(abs_path) is None


def test_logpoint_output_location_caches_stat_and_invalidates_on_changes(
    source_adapter, tmp_path, monkeypatch
):
    from debugpy.common import json
    from debugpy.server.source_mapping import SourceMapEntry
    from debugpy.server.tracing.breakpoints import LogMessage

    file = tmp_path / "logged.py"
    file.write_text("x = 1\ny = 2\n", encoding="utf-8")
    abs_path = str(file.resolve())
    bp = Breakpoint(1, Source(abs_path), 2, log_message=LogMessage(1, "hit"))
    bp.verified = True

    stat_calls = 0
    real_stat = os.stat

    def counting_stat(path, *args, **kwargs):
        nonlocal stat_calls
        if str(path) == abs_path:
            stat_calls += 1
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", counting_stat)
    encoder = json.JsonEncoder()

    # Cold hit #1 registers the source once; subsequent hits do zero os.stat calls.
    source_dict, line = bp.resolve_output_location(source_adapter, bp.source, bp.line)
    assert source_dict == {"path": abs_path}
    assert line == 2
    assert stat_calls >= 1
    stat_calls = 0

    for _ in range(5):
        source_dict, line = bp.resolve_output_location(
            source_adapter, bp.source, bp.line
        )
        assert isinstance(source_dict, dict)
        assert source_dict == {"path": abs_path}
        assert line == 2
        assert '"line": 2' in encoder.encode({"source": source_dict, "line": line})
    assert stat_calls == 0

    # Path-mapping reconfiguration invalidates cached source dict immediately.
    mapper = PathMapper([{"localRoot": "/client", "remoteRoot": str(tmp_path)}])
    source_adapter._sources.reconfigure(mapper, None)
    source_dict, line = bp.resolve_output_location(source_adapter, bp.source, bp.line)
    assert source_dict == {"path": "/client/logged.py", "sourceReference": 0}
    assert line == 2

    # Installing a runtime->editor source map invalidates cached location immediately.
    editor_file = tmp_path / "editor.ipynb"
    editor_file.write_text("cell = 1\n", encoding="utf-8")
    editor_abs = str(editor_file.resolve())
    editor_source = Source(editor_abs)
    source_adapter._source_maps.replace(
        editor_source,
        [SourceMapEntry(10, 12, bp.source, 1)],
    )
    source_dict, line = bp.resolve_output_location(source_adapter, bp.source, bp.line)
    assert source_dict == {"path": "/client/editor.ipynb", "sourceReference": 0}
    assert line == 11

    # Clearing source maps and refreshing after file deletion switches to sourceReference.
    source_adapter._source_maps.clear()
    linecache.cache[abs_path] = (12, None, ["x = 1\n", "y = 2\n"], abs_path)
    try:
        file.unlink()
        source_adapter._sources.refresh()
        source_dict, line = bp.resolve_output_location(
            source_adapter, bp.source, bp.line
        )
        assert source_dict["sourceReference"] > 0
        assert line == 2
    finally:
        linecache.cache.pop(abs_path, None)
