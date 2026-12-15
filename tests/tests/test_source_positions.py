# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import dis
import linecache
import os
import sys
from types import SimpleNamespace

import pytest

from debugpy.server.tracing import pycompat
from debugpy.server.tracing import frames as frame_model
from debugpy.server.tracing.breakpoints import Condition, LogMessage
from debugpy.server.tracing.frames import (
    ExceptionBreakMode,
    ExceptionInfo,
    StackFrame,
    SyntheticStackFrame,
    Thread,
)
from debugpy.server.tracing.source_positions import frame_location, utf16_column


@pytest.mark.parametrize(
    "text, offset, expected",
    [
        ("abc", 0, 1),
        ("abc", 3, 4),
        ("\u00e9x", 2, 2),
        ("\U0001f600x", 4, 3),
        ("\t\u00e9\U0001f600x", 7, 5),
        ("\u00e9", 1, None),
        ("abc", -1, None),
        ("abc", 4, None),
        ("", 0, None),
    ],
)
def test_utf16_columns(text, offset, expected):
    assert utf16_column(text, offset) == expected


def test_code_position_uses_code_units_including_caches():
    positions = [(1, 1, 0, 3), (1, 1, 4, 8), (2, 3, 0, 4)]
    code = SimpleNamespace(co_positions=lambda: iter(positions))
    assert pycompat.code_position(code, 2) == positions[1]
    assert pycompat.code_position(code, 4) == positions[2]
    for offset in (-2, -1, 1, 6):
        assert pycompat.code_position(code, offset) is None
    assert pycompat.code_position(SimpleNamespace(), 0) is None


@pytest.fixture
def source_code(monkeypatch, tmp_path):
    def compile_source(text):
        filename = str(tmp_path / "locations.py")
        monkeypatch.setitem(
            linecache.cache,
            filename,
            (len(text), None, text.splitlines(True), filename),
        )
        return compile(text, filename, "exec")

    return compile_source


@pytest.mark.parametrize(
    "position, expected",
    [
        (None, {"line": 1, "column": 1}),
        ((None, None, None, None), {"line": 1, "column": 1}),
        ((1, 1, None, None), {"line": 1, "column": 1}),
        ((2, 2, 0, 3), {"line": 1, "column": 1}),
        ((1, 1, 4, None), {"line": 1, "column": 5}),
        ((1, 1, 4, 7), {"line": 1, "column": 5, "endColumn": 8}),
        ((1, 2, 4, 2), {"line": 1, "column": 5}),
        ((1, 1, 4, 2), {"line": 1, "column": 5}),
        ((1, 5, 4, 2), {"line": 1, "column": 5}),
        ((1, 1, 40, 42), {"line": 1, "column": 1}),
    ],
)
def test_source_range_fallbacks(source_code, monkeypatch, position, expected):
    code = source_code("x = (10\n  + 20)\n")
    monkeypatch.setattr(pycompat, "code_position", lambda *args: position)
    assert frame_location(code, 0, 1) == expected


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires PEP 657 positions")
def test_real_instruction_after_non_ascii_text(source_code):
    text = "label = '\u00e9\U0001f600'; value = 1 / 0\n"
    code = source_code(text)
    instruction = next(
        instr for instr in dis.get_instructions(code) if instr.opname == "BINARY_OP"
    )
    start = text.index("1 / 0")
    assert frame_location(code, instruction.offset, 1) == {
        "line": 1,
        "column": len(text[:start].encode("utf-16-le")) // 2 + 1,
        "endColumn": len(text[: start + 5].encode("utf-16-le")) // 2 + 1,
    }


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires PEP 657 positions")
def test_reloaded_source_refreshes_unicode_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(linecache, "cache", {})
    path = tmp_path / "reloadable.py"
    original = "label = 'aaaaaa'; value = 1 / 0\n"
    updated = "label = '\u00e9\U0001f600'; value = 1 / 0\n"
    assert len(original.encode("utf-8")) == len(updated.encode("utf-8"))
    path.write_text(original, encoding="utf-8")
    assert linecache.getline(str(path), 1) == original
    original_stat = path.stat()
    code = compile(original, str(path), "exec")
    instruction = next(
        instr for instr in dis.get_instructions(code) if instr.opname == "BINARY_OP"
    )
    assert frame_location(code, instruction.offset, 1)["column"] == (
        original.index("1 / 0") + 1
    )

    path.write_text(updated, encoding="utf-8")
    os.utime(path, (original_stat.st_atime, original_stat.st_mtime + 2))
    code = compile(updated, str(path), "exec")
    instruction = next(
        instr for instr in dis.get_instructions(code) if instr.opname == "BINARY_OP"
    )
    start = updated.index("1 / 0")
    column = len(updated[:start].encode("utf-16-le")) // 2 + 1
    assert frame_location(code, instruction.offset, 1) == {
        "line": 1,
        "column": column,
        "endColumn": column + len("1 / 0"),
    }


def test_deleted_source_does_not_reuse_cached_ranges(tmp_path, monkeypatch):
    monkeypatch.setattr(linecache, "cache", {})
    path = tmp_path / "deleted.py"
    text = "value = 42\n"
    path.write_text(text, encoding="utf-8")
    assert linecache.getline(str(path), 1) == text
    code = compile(text, str(path), "exec")
    monkeypatch.setattr(pycompat, "code_position", lambda *args: (1, 1, 8, 10))
    assert frame_location(code, 0, 1)["column"] == 9
    path.unlink()
    assert frame_location(code, 0, 1) == {"line": 1, "column": 1}


def test_missing_source_has_no_guessed_columns(monkeypatch):
    code = compile("value = 42", "<missing-source>", "exec")
    monkeypatch.setattr(pycompat, "code_position", lambda *args: (1, 1, 8, 10))
    assert frame_location(code, 0, 1) == {"line": 1, "column": 1}


@pytest.mark.parametrize("file_exists", [False, True])
def test_exception_columns_do_not_invoke_cached_loader(
    tmp_path, monkeypatch, file_exists
):
    path = tmp_path / "loader.py"
    text = "value = 42\n"
    if file_exists:
        path.write_text(text, encoding="utf-8")

    def load_source():
        pytest.fail("A source loader may raise or wait for a suspended thread")

    monkeypatch.setitem(linecache.cache, str(path), (load_source,))
    monkeypatch.setattr(pycompat, "code_position", lambda *args: (1, 1, 8, 10))
    code = compile(text, str(path), "exec")
    location = frame_location(code, 0, 1)
    assert location == (
        {"line": 1, "column": 9, "endColumn": 11}
        if file_exists else {"line": 1, "column": 1}
    )


def test_exception_columns_respect_source_encoding(tmp_path, monkeypatch):
    path = tmp_path / "encoded.py"
    text = "# coding: latin-1\nlabel = '\u00e9'; value = 42\n"
    path.write_bytes(text.encode("latin-1"))
    line = text.splitlines()[1]
    column = line.index("42")
    offset = len(line[:column].encode("utf-8"))
    monkeypatch.setattr(
        pycompat, "code_position", lambda *args: (2, 2, offset, offset + 2)
    )
    code = compile(text, str(path), "exec")
    assert frame_location(code, 0, 2) == {
        "line": 2, "column": column + 1, "endColumn": column + 3,
    }


@pytest.mark.parametrize("source", [b"\xff\n", b"# coding: unknown-encoding\n"])
def test_invalid_source_encoding_falls_back_to_line_only(tmp_path, monkeypatch, source):
    path = tmp_path / "invalid_encoding.py"
    path.write_bytes(source)
    monkeypatch.setattr(pycompat, "code_position", lambda *args: (1, 1, 8, 10))
    code = compile("value = 42\n", str(path), "exec")
    assert frame_location(code, 0, 1) == {"line": 1, "column": 1}


@pytest.fixture
def frame_thread(monkeypatch):
    monkeypatch.setattr(Thread, "_all", {})
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(StackFrame, "_format_options", {})
    return Thread(SimpleNamespace(ident=None, name="source-position-thread"))


@pytest.fixture
def range_resolutions(monkeypatch):
    calls = []

    def resolve(code, offset, line):
        calls.append((code, offset, line))
        return frame_location(code, offset, line)

    monkeypatch.setattr(frame_model, "frame_location", resolve)
    return calls


@pytest.mark.parametrize("create_frame", [StackFrame, StackFrame.from_python_frame])
def test_breakpoint_frames_never_resolve_ranges(
    source_code, frame_thread, range_resolutions, create_frame
):
    code = source_code("value = 1\n")
    namespace = {"value": 1}
    python_frame = SimpleNamespace(
        f_code=code, f_lineno=1, f_lasti=0, f_globals=namespace, f_locals=namespace
    )
    frame = create_frame(frame_thread, python_frame)
    assert frame.line == 1
    assert not Condition(1, "value > 10").test(frame)
    assert LogMessage(2, "value={value}").format(frame) == "value=1"
    assert range_resolutions == []

    state = frame.__getstate__()
    assert state["column"] == 1
    assert "endColumn" not in state
    assert "endLine" not in state
    assert frame.__getstate__() == state
    assert range_resolutions == []


def test_only_traceback_frames_resolve_ranges(
    source_code, frame_thread, range_resolutions
):
    code = source_code("first = 1\nsecond = 2\nthird = 3\n")
    stack = [
        StackFrame.from_python_frame(
            frame_thread,
            SimpleNamespace(f_code=code, f_lineno=line, f_lasti=0, f_globals={}),
            line=line, lasti=0 if line == 2 else None,
        )
        for line in (1, 2, 3)
    ]
    assert range_resolutions == []
    for frame in stack[1:2]:
        assert frame.__getstate__()["line"] == 2
    assert range_resolutions == [(code, 0, 2)]
    stack[0].__getstate__()
    stack[1].__getstate__()
    assert range_resolutions == [(code, 0, 2)] * 2


def test_exception_ranges_are_not_cached(source_code, frame_thread, range_resolutions):
    code = source_code("value = 1\n")
    python_frame = SimpleNamespace(f_code=code, f_lineno=1, f_lasti=0, f_globals={})
    frame = StackFrame.from_python_frame(
        frame_thread, python_frame, line=1, lasti=0
    )
    python_frame.f_lineno = 2
    python_frame.f_lasti = 4
    assert range_resolutions == []
    assert frame.__getstate__()["line"] == 1
    assert range_resolutions == [(code, 0, 1)]
    assert frame.__getstate__()["line"] == 1
    assert range_resolutions == [(code, 0, 1)] * 2
    assert "_location" not in vars(frame)


def test_saved_traceback_uses_historical_instruction(
    source_code, frame_thread, range_resolutions
):
    code = source_code(
        "def capture():\n"
        "    try:\n"
        "        value = 10 + (1 / 0)\n"
        "    except ZeroDivisionError as exc:\n"
        "        return exc, exc.__traceback__\n"
    )
    namespace = {}
    exec(code, namespace)
    exc, tb = namespace["capture"]()
    assert tb.tb_frame.f_lineno != tb.tb_lineno
    frame_thread.current_frame = tb.tb_frame
    frame_thread.current_exception_line = tb.tb_lineno
    frame_thread.current_exception = ExceptionInfo(
        exc,
        ExceptionBreakMode.UNHANDLED,
        traceback=tb,
        is_post_mortem=True,
        force_post_mortem=True,
    )
    frames = frame_thread.get_stack_trace()
    assert len(frames) == 1
    assert range_resolutions == []
    state = frames[0].__getstate__()
    assert range_resolutions == [(tb.tb_frame.f_code, tb.tb_lasti, tb.tb_lineno)]
    assert state["line"] == 3
    if sys.version_info >= (3, 11):
        assert (state["column"], state["endColumn"]) == (23, 28)
    else:
        assert state["column"] == 1
        assert "endLine" not in state
        assert "endColumn" not in state

    # The raised-exception path also honors the captured exception location.
    frame_thread.current_exception.break_mode = ExceptionBreakMode.ALWAYS
    frame_thread.current_frame = tb.tb_frame
    live_frame = frame_thread.get_stack_trace()[0]
    assert len(range_resolutions) == 1
    frame_thread.current_exception = None
    frame_thread.current_exception_line = None
    assert live_frame.__getstate__() == state
    assert range_resolutions == [(tb.tb_frame.f_code, tb.tb_lasti, tb.tb_lineno)] * 2


def test_raised_exception_keeps_live_caller_location(
    source_code, frame_thread, range_resolutions
):
    code = source_code(
        "def original():\n"
        "    1 / 0\n"
        "def reraiser(exc):\n"
        "    raise exc\n"
        "def caller():\n"
        "    try:\n"
        "        original()\n"
        "    except ZeroDivisionError as exc:\n"
        "        reraiser(exc)\n"
    )
    namespace = {}
    exec(code, namespace)
    captured = {}

    def trace(frame, event, arg):
        if frame.f_code is namespace["reraiser"].__code__ and event == "exception":
            _, exc, tb = arg
            frame_thread.current_frame = frame
            frame_thread.current_exception_line = frame.f_lineno
            frame_thread.current_exception = ExceptionInfo(
                exc, ExceptionBreakMode.ALWAYS, traceback=tb
            )
            captured["tb"] = tb
            captured["frames"] = frame_thread.get_stack_trace()
        return trace

    previous_trace = sys.gettrace()
    try:
        sys.settrace(trace)
        with pytest.raises(ZeroDivisionError):
            namespace["caller"]()
    finally:
        sys.settrace(previous_trace)

    assert range_resolutions == []
    states = [frame.__getstate__() for frame in captured["frames"]]
    assert [state["line"] for state in states[:2]] == [4, 9]
    assert states[1]["column"] == 1
    assert "endColumn" not in states[1]
    assert "endLine" not in states[1]
    assert range_resolutions == [
        (namespace["reraiser"].__code__, captured["tb"].tb_lasti, 4)
    ]
    if sys.version_info >= (3, 11):
        assert (states[0]["column"], states[0]["endColumn"]) == (5, 14)


@pytest.mark.parametrize("same_line", [False, True])
def test_repeated_traceback_frames_keep_independent_locations(
    source_code, frame_thread, range_resolutions, same_line
):
    if same_line:
        text = (
            "def rethrow(exc):\n"
            "    raise exc\n"
            "def capture():\n"
            "    saved = None\n"
            "    for _ in range(3):\n"
            "        try:\n"
            "            1 / 0 if saved is None else rethrow(saved)\n"
            "        except ZeroDivisionError as exc:\n"
            "            saved = exc\n"
            "    return saved\n"
        )
    else:
        text = (
            "def capture():\n"
            "    try:\n"
            "        1 / 0\n"
            "    except ZeroDivisionError as exc:\n"
            "        try:\n"
            "            raise exc\n"
            "        except ZeroDivisionError as saved:\n"
            "            return saved\n"
        )
    namespace = {}
    exec(source_code(text), namespace)
    exc = namespace["capture"]()
    entries = []
    tb = exc.__traceback__
    while tb is not None:
        entries.append(tb)
        tb = tb.tb_next
    entries.reverse()
    frame_thread.current_frame = entries[0].tb_frame
    frame_thread.current_exception_line = entries[0].tb_lineno
    frame_thread.current_exception = ExceptionInfo(
        exc,
        ExceptionBreakMode.UNHANDLED,
        is_post_mortem=True,
        force_post_mortem=True,
    )

    stack = frame_thread.get_stack_trace()
    assert range_resolutions == []
    assert len({frame.id for frame in stack}) == len(entries)
    states = [frame.__getstate__() for frame in stack]
    for frame, state, entry in zip(stack, states, entries):
        assert StackFrame.get(frame.id) is frame
        assert frame.python_frame is entry.tb_frame
        expected = frame_location(
            entry.tb_frame.f_code,
            entry.tb_lasti,
            entry.tb_lineno,
        )
        assert {key: state[key] for key in expected} == expected
    assert states[0]["line"] == (7 if same_line else 3)
    if same_line and sys.version_info >= (3, 11):
        assert states[0]["column"] != states[-1]["column"]

    # Rebuilding the same traceback keeps each occurrence's ID and location.
    frame_thread.current_frame = entries[0].tb_frame
    rebuilt = frame_thread.get_stack_trace()
    assert [frame.__getstate__() for frame in rebuilt] == states
    assert len(StackFrame._all) == len(entries)

    # A raised stop must choose the newest occurrence, including on the same line.
    latest = entries[-1]
    frame_thread.current_frame = latest.tb_frame
    frame_thread.current_exception_line = latest.tb_lineno
    frame_thread.current_exception.break_mode = ExceptionBreakMode.ALWAYS
    raised = frame_thread.get_stack_trace()[0].__getstate__()
    expected = frame_location(latest.tb_frame.f_code, latest.tb_lasti, latest.tb_lineno)
    assert {key: raised[key] for key in expected} == expected
    assert range_resolutions[-1] == (
        latest.tb_frame.f_code, latest.tb_lasti, latest.tb_lineno
    )
    StackFrame.invalidate(frame_thread)
    assert all(StackFrame.get(frame.id) is None for frame in stack)


def test_exception_location_is_captured_and_cleared_for_ordinary_frames(
    source_code, frame_thread, monkeypatch, range_resolutions
):
    code = source_code("first = 1\nsecond = 20\n")
    python_frame = SimpleNamespace(f_code=code, f_lineno=1, f_lasti=0, f_globals={})
    positions = {0: (1, 1, 8, 9), 2: (2, 2, 9, 11), 4: (2, 2, 0, 6)}
    monkeypatch.setattr(
        pycompat, "code_position", lambda code, offset: positions[offset]
    )
    frame = StackFrame.from_python_frame(
        frame_thread, python_frame, line=1, lasti=0
    )
    python_frame.f_lineno = 2
    python_frame.f_lasti = 2
    assert range_resolutions == []
    state = frame.__getstate__()
    assert (state["line"], state["column"], state["endColumn"]) == (
        1,
        9,
        10,
    )
    assert frame.__getstate__() == state
    assert range_resolutions == [(code, 0, 1)] * 2

    refreshed = StackFrame.from_python_frame(
        frame_thread, python_frame, line=2, lasti=2
    )
    assert refreshed.id == frame.id
    assert len(range_resolutions) == 2
    state = refreshed.__getstate__()
    assert (state["line"], state["column"], state["endColumn"]) == (
        2,
        10,
        12,
    )

    # Reusing the wrapper for a non-exception frame removes exception metadata.
    refreshed = StackFrame.from_python_frame(frame_thread, python_frame)
    state = refreshed.__getstate__()
    assert state["line"] == 2
    assert state["column"] == 1
    assert "endColumn" not in state
    assert range_resolutions == [(code, 0, 1)] * 2 + [(code, 2, 2)]
    StackFrame.invalidate(frame_thread)
    assert StackFrame.get(frame.id) is None
    replacement = StackFrame.from_python_frame(frame_thread, python_frame)
    assert replacement.id != frame.id
    assert len(range_resolutions) == 3
    assert replacement.__getstate__()["column"] == 1
    assert len(range_resolutions) == 3


@pytest.mark.parametrize("library", [False, True])
def test_library_frame_hint(frame_thread, tmp_path, library):
    directory = tmp_path / ("site-packages" if library else "app")
    code = compile("value = 1", str(directory / "module.py"), "exec")
    python_frame = SimpleNamespace(f_code=code, f_lineno=1, f_lasti=0, f_globals={})
    state = StackFrame.from_python_frame(frame_thread, python_frame).__getstate__()
    assert state.get("presentationHint") == ("subtle" if library else None)


def test_synthetic_frame_keeps_template_location(frame_thread):
    frame = SyntheticStackFrame(frame_thread, "template.html", 12, "render")
    state = frame.__getstate__()
    assert state["line"] == 12
    assert state["column"] == 1
    assert not {"endLine", "endColumn", "moduleId", "presentationHint"} & state.keys()
