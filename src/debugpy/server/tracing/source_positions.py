# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Translate traceback instruction positions into DAP source locations."""

from __future__ import annotations

import linecache
from collections.abc import Iterator
from functools import lru_cache
from itertools import islice
import tokenize
from types import CodeType

from debugpy.common import log
from debugpy.server import source_code
from debugpy.server.tracing import pycompat


def utf16_column(text: str, byte_offset: int) -> int | None:
    """Convert a UTF-8 byte offset to a one-based UTF-16 column.

    Missing source or offsets that cannot be matched to it have no column.
    """
    if not text or byte_offset < 0:
        return None
    try:
        encoded = text.encode("utf-8")
        if byte_offset > len(encoded):
            return None
        prefix = encoded[:byte_offset].decode("utf-8")
        return len(prefix.encode("utf-16-le")) // 2 + 1
    except UnicodeError:
        return None


def _source_line(filename: str, line: int) -> str:
    # A cached loader callback may need a lock owned by a suspended thread.
    # Use only materialized text or a direct file read, never get_source().
    try:
        linecache.checkcache(filename)
        entry = linecache.cache.get(filename)
        if entry is not None and len(entry) != 1:
            lines = entry[2]
            return lines[line - 1] if line <= len(lines) else ""
        with tokenize.open(filename) as source:
            return next(islice(source, line - 1, line), "")
    except (OSError, UnicodeError, SyntaxError, ValueError):
        log.debug("Source unavailable for exception columns in {0!r}", filename)
        return ""


def frame_location(code: CodeType, offset: int, line: int) -> dict[str, int]:
    """Describe a traceback instruction, with line-only metadata as a fallback."""
    location = {"line": line, "column": 1}
    position = pycompat.code_position(code, offset)
    if position is None:
        return location
    start_line, end_line, start_column, end_column = position
    # A saved exception line must not be combined with a later live instruction.
    if start_line != line or start_column is None or line < 1:
        return location

    text = _source_line(code.co_filename, line)
    column = utf16_column(text, start_column)
    if column is None:
        return location
    location["column"] = column

    if end_line != line or end_column is None:
        return location
    column_end = utf16_column(text, end_column)
    if column_end is None or column_end < column:
        return location
    location["endColumn"] = column_end
    return location


def instruction_locations(
    code: CodeType,
    *,
    source_path: str | None = None,
    line_offset: int = 0,
    source_lines: list[str] | None = None,
) -> dict[int, tuple[int, int, int]]:
    """Map real instructions to single-line, one-based UTF-16 ranges.

    A mapped source supplies text for column conversion, not the result's runtime
    line numbers. Discovery can instead supply its exact compiled source text.
    """
    locations = {}
    lines = {}
    for offset, (line, end_line, start, end) in pycompat.executable_positions(code):
        if line is None or line < 1 or end_line != line or start is None or end is None:
            continue
        source_line = line + line_offset
        if source_line < 1:
            continue
        if line not in lines:
            if source_lines is None:
                lines[line] = _source_line(
                    code.co_filename if source_path is None else source_path,
                    source_line,
                )
            else:
                lines[line] = (
                    source_lines[source_line - 1]
                    if source_line <= len(source_lines)
                    else ""
                )
        column = utf16_column(lines[line], start)
        end_column = utf16_column(lines[line], end)
        if column is not None and end_column is not None and end_column > column:
            locations[offset] = (line, column, end_column)
    return locations


def _column_locations(
    code: CodeType, *, source_lines: list[str] | None = None
) -> Iterator[tuple[int, int, int]]:
    yield from instruction_locations(code, source_lines=source_lines).values()
    for const in code.co_consts:
        if isinstance(const, CodeType):
            yield from _column_locations(const, source_lines=source_lines)


def breakpoint_starts(
    code: CodeType, text: str, start_line: int, end_line: int
) -> Iterator[tuple[int, int | None]]:
    """Yield unique executable starts, with a line-only fallback."""
    source_lines = text.split("\n")
    columns_by_line: dict[int, set[int]] = {}
    if hasattr(code, "co_positions"):
        for line, column, _ in _column_locations(code, source_lines=source_lines):
            if start_line <= line <= end_line:
                columns_by_line.setdefault(line, set()).add(column)

    lines = source_code.executable_lines(code)
    lines.update(columns_by_line)
    for line in sorted(lines):
        if not start_line <= line <= end_line:
            continue
        columns = columns_by_line.get(line)
        if columns:
            for column in sorted(columns):
                yield line, column
        elif line <= len(source_lines):
            # A synthetic module return can be attributed to a comment on 3.10.
            content = source_lines[line - 1].lstrip()
            if content and not content.startswith("#"):
                yield line, None


def _select_column(
    locations: set[tuple[int, int, int]], column: int
) -> tuple[int, int, int]:
    containing = [p for p in locations if p[1] <= column < p[2]]
    if containing:
        return min(containing, key=lambda p: (p[2] - p[1], p[1]))
    following = [p for p in locations if p[1] >= column]
    if following:
        return min(following, key=lambda p: (p[1], p[2]))
    raise ValueError("No executable column at or after the requested location.")


def resolve_column(
    filename: str,
    line: int,
    column: int,
    *,
    cache_key: str | None = None,
    allow_archive: bool = True,
    analysis: source_code.FileSourceAnalysis | None = None,
) -> tuple[int, int, int]:
    """Resolve to the narrowest containing range, or the next range on the line."""
    if analysis is not None and analysis.filename == filename:
        columns_by_line = analysis._columns_by_line
        if columns_by_line is None:
            code, source_lines = analysis.compiled()
            columns_by_line = {}
            for position in _column_locations(code, source_lines=source_lines):
                columns_by_line.setdefault(position[0], set()).add(position)
            analysis._columns_by_line = columns_by_line
        return _select_column(columns_by_line.get(line, set()), column)

    text = source_code.read_source(
        filename, cache_key=cache_key, allow_archive=allow_archive
    )
    code = source_code.compile_analysis(text, filename)
    locations = {
        position
        for position in _column_locations(code, source_lines=text.split("\n"))
        if position[0] == line
    }
    return _select_column(locations, column)


@lru_cache(maxsize=512)
def column_offsets(
    code: CodeType,
    location: tuple[int, int, int],
    source_path: str | None = None,
    line_offset: int = 0,
) -> frozenset[int]:
    """Return one breakpoint site for each executable copy of a source range."""
    locations = instruction_locations(code, source_path=source_path, line_offset=line_offset)
    offsets = set()
    previous = None
    for offset, _ in pycompat.executable_positions(code):
        position = locations.get(offset)
        if position == location and previous != location:
            offsets.add(offset)
        previous = position
    return frozenset(offsets)
