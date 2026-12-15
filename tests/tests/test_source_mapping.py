# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from collections import defaultdict
import sys
from types import SimpleNamespace

import pytest

from debugpy.common import messaging
from debugpy.server.adapters import Adapter
from debugpy.server.frameworks.templates import TemplateLocations
from debugpy.server.path_mapping import PathMapper
from debugpy.server.source_mapping import SourceMapEntry, SourceMaps, source_map_path
from debugpy.server.tracing import breakpoints, frame_classification
from debugpy.server.tracing.breakpoints import Breakpoint
from debugpy.server.tracing.frames import Source
from debugpy.server.tracing.settrace_engine import SettraceEngine
from debugpy.server.tracing.source_positions import resolve_column


def entry(line=2, end_line=4, runtime="<cell-1>", runtime_line=1):
    return SourceMapEntry(
        line, end_line, Source(source_map_path(runtime)), runtime_line
    )


@pytest.mark.parametrize("line", [1, 2, 3, 4, 5])
def test_inclusive_forward_and_reverse_ranges(line):
    maps = SourceMaps()
    editor = Source("original.py")
    runtime = Source("<cell-1>")
    maps.replace(editor, [entry()])
    if 2 <= line <= 4:
        assert maps.to_runtime(editor, line) == (runtime, line - 1, True)
        assert maps.to_editor(runtime, line - 1) == (editor, line, True)
    else:
        assert maps.to_runtime(editor, line) == (editor, line, False)
    for outside in (0, 4, 5):
        assert maps.to_editor(runtime, outside) == (runtime, outside, False)


def test_multiple_runtime_sources_and_disjoint_ranges():
    maps = SourceMaps()
    editor = Source("original.py")
    maps.replace(
        editor,
        [
            entry(20, 22, "<cell-2>", 5),
            entry(8, 9, "<cell-1>", 10),
            entry(),
        ],
    )
    for editor_line, runtime, runtime_line in (
        (2, "<cell-1>", 1),
        (4, "<cell-1>", 3),
        (8, "<cell-1>", 10),
        (9, "<cell-1>", 11),
        (20, "<cell-2>", 5),
        (22, "<cell-2>", 7),
    ):
        assert maps.to_runtime(editor, editor_line) == (
            Source(runtime),
            runtime_line,
            True,
        )
        assert maps.to_editor(Source(runtime), runtime_line) == (
            editor,
            editor_line,
            True,
        )
    assert maps.to_editor(Source("<cell-1>"), 4)[2] is False
    assert maps.to_runtime(editor, 10)[2] is False
    assert maps.to_runtime(Source("unmapped.py"), 2)[2] is False


@pytest.mark.parametrize(
    "values",
    [
        (0, 4, "<cell>", 1),
        (2, 1, "<cell>", 1),
        (2, 4, "<cell>", 0),
        (True, 4, "<cell>", 1),
        (2, False, "<cell>", 1),
        (2, 4, "<cell>", True),
        (2.0, 4, "<cell>", 1),
        (2, 4, "", 1),
    ],
)
def test_invalid_entry(values):
    with pytest.raises(ValueError):
        entry(*values)


@pytest.mark.parametrize(
    "replacement",
    [
        [entry(), entry(4, 6, "<cell-2>")],
        [entry(), entry(8, 10, "<cell-1>", 3)],
    ],
)
def test_overlaps_are_rejected_atomically(replacement):
    maps = SourceMaps()
    editor = Source("original.py")
    maps.replace(editor, [entry()])
    with pytest.raises(ValueError, match="overlap"):
        maps.replace(editor, replacement)
    assert maps.to_runtime(editor, 4) == (Source("<cell-1>"), 3, True)
    assert not maps.has_runtime_source("<cell-2>")


def test_replacement_clear_and_runtime_ownership():
    maps = SourceMaps()
    first, second = Source("first.py"), Source("second.py")
    maps.replace(first, [entry()])
    with pytest.raises(ValueError, match="already mapped"):
        maps.replace(second, [entry(10, 12)])
    assert maps.to_runtime(first, 3) == (Source("<cell-1>"), 2, True)
    assert maps.to_runtime(second, 11) == (second, 11, False)
    maps.replace(first, [entry(runtime="<cell-2>")])
    assert not maps.has_runtime_source("<cell-1>")
    assert maps.to_editor(Source("<cell-1>"), 2)[2] is False
    maps.replace(second, [entry()])
    maps.replace(first, [])
    assert maps.to_runtime(first, 3) == (first, 3, False)
    assert maps.to_editor(Source("<cell-2>"), 2)[2] is False
    maps.clear()
    assert not maps.has_runtime_source("<cell-1>")


class Channel:
    def __init__(self):
        self.events = []

    def send_event(self, event, body):
        self.events.append((event, body))


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(Breakpoint, "_any_site_packages_bps", False)
    monkeypatch.setattr(Breakpoint, "_any_column_bps", False)
    monkeypatch.setattr(breakpoints, "_on_breakpoints_changed", lambda: None)
    adapter = Adapter.__new__(Adapter)
    adapter.channel = Channel()
    adapter._source_maps = SourceMaps()
    adapter._source_paths = None
    adapter._path_mapper = None
    adapter._start_request = object()
    adapter._template_locations = TemplateLocations(adapter.channel)
    engine = SettraceEngine(None)
    monkeypatch.setattr(engine, "on_breakpoints_changed", lambda: None)
    adapter._tracer = SimpleNamespace(
        _engine=engine,
        _trace_paths={},
        configure_debugger_properties=lambda properties: None,
        cancel_main_thread_interrupt=engine.cancel_main_thread_interrupt,
        close_gui_session=lambda channel: None,
        reset_session_events=lambda: None,
    )
    adapter._execution = SimpleNamespace(
        breakpoint_exclusion_reason=lambda source: engine.breakpoint_exclusion_reason(source.path),
        source_mappings_changed=engine.on_breakpoints_changed,
    )
    monkeypatch.setattr(Adapter, "instance", adapter)
    return adapter


def request(adapter, command, arguments):
    result = messaging.Request(adapter.channel, 1, command, None)

    def convert(value):
        if isinstance(value, dict):
            return messaging.MessageDict(
                result, {key: convert(item) for key, item in value.items()}
            )
        if isinstance(value, list):
            return [convert(item) for item in value]
        return value

    result.arguments = convert(arguments)
    result.respond = lambda body: setattr(
        result, "response", SimpleNamespace(body=body)
    )
    return result


def install(adapter, source, mappings):
    return adapter.setSourceMap_request(
        request(
            adapter,
            "setSourceMap",
            {
                "source": {"path": source},
                "sourceMaps": mappings,
            },
        )
    )


def payload(**updates):
    result = {
        "line": 2,
        "endLine": 4,
        "runtimeSource": {"path": "<cell-1>"},
        "runtimeLine": 1,
    }
    result.update(updates)
    return result


@pytest.mark.parametrize(
    "invalid",
    [
        {"source": {}, "sourceMaps": []},
        {"source": {"path": ""}, "sourceMaps": []},
        {"source": {"path": "original.py"}},
        {"source": {"path": "original.py"}, "sourceMaps": None},
        {"source": {"path": "original.py"}, "sourceMaps": [payload(line=0)]},
        {"source": {"path": "original.py"}, "sourceMaps": [payload(runtimeLine=True)]},
        {"source": {"path": "original.py"}, "sourceMaps": [payload(runtimeSource={})]},
        {
            "source": {"path": "original.py"},
            "sourceMaps": [payload(runtimeSource={"path": "\0"})],
        },
        {
            "source": {"path": "original.py"},
            "sourceMaps": [payload(), payload(line=4, endLine=6)],
        },
    ],
)
def test_invalid_request_retains_mapping_and_emits_no_change(adapter, invalid):
    install(adapter, "original.py", [payload()])
    with pytest.raises(messaging.InvalidMessageError):
        adapter.setSourceMap_request(request(adapter, "setSourceMap", invalid))
    assert adapter._source_maps.to_runtime(Source("original.py"), 3) == (
        Source("<cell-1>"),
        2,
        True,
    )
    assert adapter.channel.events == []


def test_rebind_retains_identity_predicates_and_original_requested_line(
    adapter, tmp_path
):
    editor = tmp_path / "original.py"
    editor.write_text('cell = """value = 40\nvalue += 2\nprint(value)\n"""\n')
    bp_request = request(
        adapter,
        "setBreakpoints",
        {
            "source": {"path": str(editor)},
            "breakpoints": [
                {
                    "line": 2,
                    "condition": "value == 40",
                    "hitCondition": ">=2",
                    "logMessage": "{value}",
                }
            ],
        },
    )
    adapter.setBreakpoints_request(bp_request)
    bp = next(iter(Breakpoint._all.values()))
    assert bp.line == 1
    identity = bp.id, bp.condition, bp.hit_condition, bp.log_message
    bp.hit_count = 7
    mapping = payload(line=1, endLine=3)
    install(adapter, str(editor), [mapping])
    assert (bp.source, bp.line) == (Source("<cell-1>"), 2)
    assert not bp.is_template
    assert bp.verified
    assert bp.__getstate__()["line"] == 2
    assert adapter.channel.events[-1][1]["reason"] == "changed"
    install(
        adapter,
        str(editor),
        [payload(line=1, endLine=3, runtimeSource={"path": "<cell-2>"})],
    )
    assert not Breakpoint.has_breakpoints_in(Source("<cell-1>"))
    assert Breakpoint.at(Source("<cell-2>"), 2) == [bp]
    install(adapter, str(editor), [])
    assert (bp.source, bp.line) == (Source(str(editor)), 1)
    assert not Breakpoint.has_breakpoints_in(Source("<cell-2>"))
    assert (bp.id, bp.condition, bp.hit_condition, bp.log_message) == identity
    assert bp.hit_count == 7


def set_column_breakpoint(adapter, source, line, column):
    adapter.setBreakpoints_request(
        request(
            adapter,
            "setBreakpoints",
            {
                "source": {"path": str(source)},
                "breakpoints": [{"line": line, "column": column}],
            },
        )
    )
    return next(iter(Breakpoint._all.values()))


def column_hits(bp, text, filename):
    """Execute real bytecode without starting a DAP session."""
    code = compile(text, filename, "exec")
    hits = []

    def trace(frame, event, arg):
        if frame.f_code is code:
            frame.f_trace_opcodes = True
            if (
                event == "opcode"
                and frame.f_lineno == bp.line
                and bp.matches_event(frame, True)
            ):
                hits.append(frame.f_lasti)
        return trace

    previous = sys.gettrace()
    anchor = sys._getframe()
    previous_opcodes = anchor.f_trace_opcodes
    try:
        # CPython 3.12 requires an opcode-enabled frame before settrace().
        anchor.f_trace_opcodes = True
        sys.settrace(trace)
        exec(code, {})
    finally:
        anchor.f_trace_opcodes = previous_opcodes
        sys.settrace(previous)
    return hits


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
@pytest.mark.parametrize("initially_mapped", [False, True])
def test_column_rebind_preserves_requested_column(adapter, tmp_path, initially_mapped):
    editor = tmp_path / "original.py"
    editor.write_text("x = 12345\n")
    runtime = tmp_path / "runtime.py"
    runtime_text = "\n\nx = 1; y = 2\n"
    runtime.write_text(runtime_text)
    mapping = payload(
        line=1, endLine=1, runtimeSource={"path": str(runtime)}, runtimeLine=3
    )
    if initially_mapped:
        install(adapter, str(editor), [mapping])
    bp = set_column_breakpoint(adapter, editor, 1, 8)
    identity = bp.id
    bp.hit_count = 7
    if not initially_mapped:
        assert bp.column == 5  # The containing literal starts before the request.
        install(adapter, str(editor), [mapping])
    assert bp.verified
    assert bp.column == 8  # Reusing the normalized 5 would select the wrong literal.
    assert bp._column_location == resolve_column(str(runtime), 3, 8)
    assert Breakpoint.at(Source(str(runtime)), 3) == [bp]
    assert len(column_hits(bp, runtime_text, str(runtime))) == 1
    state = bp.__getstate__()
    assert (state["line"], state["column"], state["endColumn"]) == (1, 8, 9)

    install(adapter, str(editor), [])
    assert bp.verified
    assert (bp.source, bp.line, bp.column) == (Source(str(editor)), 1, 5)
    assert len(column_hits(bp, editor.read_text(), str(editor))) == 1
    assert (bp.id, bp.hit_count) == (identity, 7)
    assert adapter.channel.events[-1][1]["breakpoint"] == bp.__getstate__()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
@pytest.mark.parametrize("initially_mapped", [False, True])
def test_virtual_column_rebind_uses_editor_positions(adapter, tmp_path, initially_mapped):
    editor = tmp_path / "original.py"
    statement = "label = '\U0001f600'; value = 2\n"
    editor.write_text("\n\n" + statement, encoding="utf-8")
    column = len(statement[:statement.index("2")].encode("utf-16-le")) // 2 + 1
    first = payload(line=3, endLine=3, runtimeLine=1)
    if initially_mapped:
        install(adapter, str(editor), [first])
    bp = set_column_breakpoint(adapter, editor, 3, column)
    if not initially_mapped:
        install(adapter, str(editor), [first])
    assert bp.verified
    assert bp._column_location == (1, column, column + 1)
    # No runtime file or linecache entry exists for this generated source.
    assert len(column_hits(bp, statement, "<cell-1>")) == 1

    install(
        adapter, str(editor),
        [payload(line=3, endLine=3, runtimeSource={"path": "<cell-2>"}, runtimeLine=4)],
    )
    assert bp.verified
    assert bp._column_location == (4, column, column + 1)
    assert not Breakpoint.has_breakpoints_in(Source("<cell-1>"))
    assert Breakpoint.at(Source("<cell-2>"), 4) == [bp]
    assert len(column_hits(bp, "\n\n\n" + statement, "<cell-2>")) == 1
    assert bp.__getstate__()["line"] == 3

    install(adapter, str(editor), [])
    assert bp.verified and bp.line == 3
    assert len(column_hits(bp, "\n\n" + statement, str(editor))) == 1


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_column_rebind_validation_and_instruction_activation(adapter, tmp_path):
    editor = tmp_path / "original.py"
    editor.write_text("# no code\nx = 1\n")
    bp = set_column_breakpoint(adapter, editor, 1, 1)
    assert not bp.verified
    assert not Breakpoint._any_column_bps

    runtime = tmp_path / "runtime.py"
    runtime.write_text("x = 1\n")
    install(
        adapter, str(editor),
        [payload(line=1, endLine=1, runtimeSource={"path": str(runtime)})],
    )
    assert bp.verified and Breakpoint._any_column_bps
    assert len(column_hits(bp, "x = 1\n", str(runtime))) == 1

    install(adapter, str(editor), [])
    # A column request must not be adjusted from a comment to the next Python line.
    assert bp.line == 1 and not bp.verified
    assert bp._column_location is None
    assert "Cannot resolve column breakpoint" in bp.message
    assert "endColumn" not in bp.__getstate__()
    assert not Breakpoint._any_column_bps
    assert column_hits(bp, editor.read_text(), str(editor)) == []


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_column_rebind_to_loaded_template_stays_unverified(adapter, tmp_path):
    editor = tmp_path / "template.html"
    editor.write_text("value = 1\n")
    adapter._template_locations.record(Source(str(editor)), {1})
    bp = set_column_breakpoint(adapter, editor, 1, 1)
    assert not bp.verified
    assert "Column breakpoints are not supported in templates" in bp.message
    install(adapter, str(editor), [payload(line=1, endLine=1)])
    assert bp.verified and Breakpoint._any_column_bps
    assert len(column_hits(bp, "value = 1\n", "<cell-1>")) == 1

    install(adapter, str(editor), [])
    assert not bp.verified
    assert "Column breakpoints are not supported in templates" in bp.message
    assert bp._column_location is None
    assert not Breakpoint._any_column_bps
    Breakpoint.verify_templates(Source(str(editor)), adapter.channel, frozenset({1}))
    assert not bp.verified


def test_replacing_breakpoints_does_not_remove_another_editors_runtime_binding(adapter):
    install(adapter, "first.py", [payload()])
    install(adapter, "second.py", [payload(runtimeSource={"path": "<cell-2>"})])
    for source in ("first.py", "second.py"):
        adapter.setBreakpoints_request(
            request(
                adapter,
                "setBreakpoints",
                {
                    "source": {"path": source},
                    "breakpoints": [{"line": 3}],
                },
            )
        )
    second = Breakpoint.at(Source("<cell-2>"), 2)[0]
    adapter.setBreakpoints_request(
        request(
            adapter,
            "setBreakpoints",
            {
                "source": {"path": "first.py"},
                "breakpoints": [],
            },
        )
    )
    assert not Breakpoint.has_breakpoints_in(Source("<cell-1>"))
    assert Breakpoint.at(Source("<cell-2>"), 2) == [second]


def test_only_registered_synthetic_sources_are_user_code(adapter):
    assert frame_classification.is_internal_python_filename("<cell-1>")
    install(adapter, "original.py", [payload()])
    assert not frame_classification.is_internal_python_filename("<cell-1>")
    assert not frame_classification.is_stdlib_filename("<cell-1>")
    assert frame_classification.is_internal_python_filename("<unmapped>")
    assert frame_classification.is_internal_python_filename(
        "<frozen importlib._bootstrap>"
    )
    install(adapter, "original.py", [])
    assert frame_classification.is_internal_python_filename("<cell-1>")


def test_runtime_breakpoint_presentation_composes_with_path_mappings(adapter, tmp_path):
    client, remote = tmp_path / "client", tmp_path / "remote"
    remote.mkdir()
    runtime = remote / "runtime.py"
    runtime.write_text("value = 40\n")
    adapter._path_mapper = PathMapper(
        [{"localRoot": str(client), "remoteRoot": str(remote)}]
    )
    adapter.setBreakpoints_request(
        request(
            adapter,
            "setBreakpoints",
            {
                "source": {"path": str(client / "runtime.py")},
                "breakpoints": [{"line": 1}],
            },
        )
    )
    bp = next(iter(Breakpoint._all.values()))
    assert bp.__getstate__()["source"] == {"path": str(client / "runtime.py")}
    install(
        adapter,
        str(client / "original.py"),
        [payload(line=10, endLine=10, runtimeSource={"path": str(runtime)})],
    )
    assert bp.__getstate__()["source"] == {"path": str(client / "original.py")}
    assert bp.__getstate__()["line"] == 10
    assert adapter.channel.events[-1][1]["breakpoint"] == bp.__getstate__()
    install(adapter, str(client / "original.py"), [])
    assert bp.__getstate__()["source"] == {"path": str(client / "runtime.py")}
    assert bp.__getstate__()["line"] == 1


@pytest.mark.parametrize(
    "cleanup",
    ["_reset_session_state", "disconnect", "disconnect_request", "terminate_request"],
)
def test_session_cleanup_retires_mappings(adapter, monkeypatch, cleanup):
    from debugpy.server import frameworks
    from debugpy.server.tracing import tracer

    install(adapter, "original.py", [payload()])
    original_maps = adapter._source_maps
    if cleanup != "_reset_session_state":
        adapter.setBreakpoints_request(
            request(
                adapter,
                "setBreakpoints",
                {"source": {"path": "original.py"}, "breakpoints": [{"line": 3}]},
            )
        )
        assert Breakpoint.has_breakpoints_in(Source("<cell-1>"))
    monkeypatch.setattr(adapter, "_disable_output_redirection", lambda: None)
    adapter._tracer.abandon_step = lambda: None
    adapter._tracer.resume = lambda: None
    adapter._tracer.break_on_system_exit = None
    adapter._tracer.max_exception_stack_frames = None
    monkeypatch.setattr(tracer, "stop_thread_reaper", lambda: None)
    monkeypatch.setattr(frameworks, "deactivate", lambda adapter: None)
    if cleanup in ("disconnect_request", "terminate_request"):
        getattr(adapter, cleanup)(
            request(adapter, cleanup.removesuffix("_request"), {})
        )
    else:
        getattr(adapter, cleanup)()
    if cleanup != "_reset_session_state":
        assert not Breakpoint._all
        assert not Breakpoint.has_breakpoints_in(Source("<cell-1>"))
    assert not original_maps.has_runtime_source("<cell-1>")
    assert original_maps.to_runtime(Source("original.py"), 3)[2] is False
    assert Adapter.instance is None
    fresh = SourceMaps()
    fresh.replace(Source("another.py"), [entry()])
    assert fresh.to_editor(Source("<cell-1>"), 2) == (Source("another.py"), 3, True)
