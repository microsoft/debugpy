# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Source text and executable locations, without invoking application loaders."""

from __future__ import annotations

import dis
import importlib.util
import linecache
import os
import stat
import sys
import tokenize
import zipimport
from collections.abc import Collection, Iterable
from types import CodeType


_ANALYSIS_FILENAME = "<debugpy-breakpoint-analysis>"


_ARCHIVE_READ_ERRORS = (OSError, EOFError, zipimport.ZipImportError)
try:
    from zlib import error as _ZlibError
except ImportError:
    pass  # Stored ZIP members do not require zlib.
else:
    _ARCHIVE_READ_ERRORS += (_ZlibError,)


def memory_lines(
    filename: str, *, cache_key: str | None = None
) -> list[str] | tuple[str, ...] | None:
    for key in (cache_key, filename):
        if key is None:
            continue
        entry = linecache.cache.get(key)
        if (
            type(entry) is tuple
            and len(entry) == 4
            and entry[1] is None
            and type(entry[2]) in (list, tuple)
        ):
            return entry[2]
    return None


def memory_source(filename: str, *, cache_key: str | None = None) -> str | None:
    lines = memory_lines(filename, cache_key=cache_key)
    if lines is not None:
        content = _join_lines(lines)
        if content is not None:
            return content
    for key in dict.fromkeys((cache_key, filename)):
        if key is not None:
            content = interactive_source(key)
            if content is not None:
                return content
    return None


def _join_lines(lines: list[str] | tuple[str, ...]) -> str | None:
    lines = tuple(lines)
    if all(type(line) is str for line in lines):
        return "".join(lines)
    return None


def is_repl_filename(filename: str) -> bool:
    prefix = "<python-input-"
    return (
        sys.version_info >= (3, 13)
        and filename.startswith(prefix)
        and filename.endswith(">")
        and filename[len(prefix) : -1].isdigit()
        and type(getattr(linecache, "_interactive_cache", None)) is dict
    )


def interactive_source(filename: str) -> str | None:
    """Return CPython's cached interactive input without executing application code."""
    if not is_repl_filename(filename):
        return None
    cache = getattr(linecache, "_interactive_cache", None)
    if type(cache) is not dict:
        return None

    text = None
    last_entry = None
    # Other threads can register input while the debugger reads the cache.
    for key, entry in cache.copy().items():
        if not (
            type(key) is tuple
            and len(key) == 3
            and type(key[0]) is str
            and key[0] == filename
        ):
            continue
        if not (
            type(key[1]) is str
            and type(key[2]) is int
            and type(entry) is tuple
            and len(entry) == 4
            and entry[1] is None
            and type(entry[2]) in (list, tuple)
        ):
            return None
        if entry is last_entry:
            continue
        content = _join_lines(entry[2])
        if content is None or (text is not None and text != content):
            return None
        text, last_entry = content, entry
    return text


def cached_file_source(filename: str) -> str | None:
    """Return materialized file-backed linecache text, without refreshing it."""
    entry = linecache.cache.get(filename)
    if (
        type(entry) is tuple
        and len(entry) == 4
        and type(entry[1]) in (int, float)
        and type(entry[2]) in (list, tuple)
    ):
        return _join_lines(entry[2])
    return None


def _archive_location(filename: str) -> tuple[str, str, os.stat_result] | None:
    """Find the regular-file prefix of a possible zipimport filename."""
    if not filename.lower().endswith((".py", ".pyw")):
        return None
    path = os.path.abspath(filename)
    candidate = os.path.dirname(path)
    while candidate:
        try:
            info = os.stat(candidate)
        except (FileNotFoundError, NotADirectoryError):
            info = None
        except (OSError, ValueError):
            return None
        if info is not None:
            if stat.S_ISREG(info.st_mode):
                return candidate, os.path.relpath(path, candidate), info
            return None
        parent = os.path.dirname(candidate)
        if parent == candidate:
            return None
        candidate = parent
    return None


def archive_signature(filename: str) -> tuple | None:
    location = _archive_location(filename)
    if location is None:
        return None
    archive, member, info = location
    return ("archive", archive, member, info.st_mtime_ns, info.st_size, info.st_ino)


def archive_source(filename: str) -> str | None:
    location = _archive_location(filename)
    if location is None:
        return None
    archive, member, _ = location
    try:
        importer = zipimport.zipimporter(archive)
        # A running application can replace an archive after importing from it.
        importer.invalidate_caches()
        data = importer.get_data(member)
    except _ARCHIVE_READ_ERRORS:
        return None
    return importlib.util.decode_source(data)


def archive_source_exists(filename: str, *, cache_key: str) -> bool:
    for key in dict.fromkeys((cache_key, filename)):
        try:
            if archive_source(key) is not None:
                return True
        except (UnicodeError, SyntaxError):
            return False
    return False


def read_source(
    filename: str, *, cache_key: str | None = None, allow_archive: bool = True
) -> str:
    content = memory_source(filename, cache_key=cache_key)
    if content is not None:
        return content
    # Do not call linecache.getlines(): a lazy loader may need a lock held by a
    # suspended application thread. tokenize.open also respects encoding cookies.
    try:
        with tokenize.open(filename) as source:
            return source.read()
    except (FileNotFoundError, NotADirectoryError):
        keys = dict.fromkeys(key for key in (cache_key, filename) if key is not None)
        readers = (
            (archive_source, cached_file_source)
            if allow_archive
            else (cached_file_source,)
        )
        for read in readers:
            for key in keys:
                content = read(key)
                if content is not None:
                    return content
        for key in keys:
            entry = linecache.cache.get(key)
            if type(entry) is tuple and len(entry) == 1:
                raise SourceUnavailable(
                    "application source loaders are not invoked by the debugger"
                ) from None
        raise


class SourceUnavailable(OSError):
    """A known source reference has no safe, materialized content provider."""


def compile_source(source: bytes, filename: str) -> CodeType:
    # Bytes preserve Python's encoding-cookie handling. Do not inherit this
    # debugger module's future flags into application code.
    return compile(source, filename, "exec", dont_inherit=True)


def compile_analysis(source: str, filename: str) -> CodeType:
    # Use a synthetic angle-bracketed filename so temporary analysis code
    # objects never match real-path breakpoints or flip live-code discovery on
    # free-threaded builds where code objects use deferred reference counting.
    try:
        return compile(source, _ANALYSIS_FILENAME, "exec", dont_inherit=True)
    except SyntaxError as exc:
        if exc.filename == _ANALYSIS_FILENAME:
            exc.filename = filename
        raise


def executable_lines(
    code: CodeType,
    *,
    source_lines: list[str] | tuple[str, ...] | None = None,
) -> set[int]:
    lines = {
        line for _, line in dis.findlinestarts(code) if line is not None and line > 0
    }
    for const in code.co_consts:
        if isinstance(const, CodeType):
            lines.update(executable_lines(const))
    if (
        sys.version_info < (3, 11)
        and source_lines is not None
        and lines == {1}
        and len(source_lines) >= 1
    ):
        # Python 3.10 attributes the synthetic return of an empty or
        # comment-only module to line 1.
        content = source_lines[0].lstrip()
        if not content or content.startswith("#"):
            lines.discard(1)
    return lines


def adjust_line(lines: Collection[int], requested_line: int) -> int:
    if not lines or requested_line in lines:
        return requested_line
    previous = [line for line in lines if line < requested_line]
    return max(previous) if previous else min(lines)


def adjust_breakpoint_line(
    filename: str,
    requested_line: int,
    code: CodeType | None = None,
    *,
    cache_key: str | None = None,
    allow_archive: bool = True,
) -> int:
    source_lines: list[str] | None = None
    if code is None:
        text = read_source(filename, cache_key=cache_key, allow_archive=allow_archive)
        code = compile_analysis(text, filename)
        source_lines = text.split("\n")
    return adjust_line(
        executable_lines(code, source_lines=source_lines), requested_line
    )


def is_executable_line(
    filename: str,
    line: int,
    code: CodeType | None = None,
    *,
    cache_key: str | None = None,
    allow_archive: bool = True,
    analysis: FileSourceAnalysis | None = None,
) -> bool:
    if code is None and analysis is not None and analysis.filename == filename:
        return line in analysis.executable_lines()
    source_lines: list[str] | None = None
    if code is None:
        text = read_source(filename, cache_key=cache_key, allow_archive=allow_archive)
        code = compile_analysis(text, filename)
        source_lines = text.split("\n")
    lines = executable_lines(code, source_lines=source_lines)
    if (
        sys.version_info < (3, 11)
        and source_lines is None
        and lines == {1}
        and line == 1
    ):
        try:
            text = read_source(
                filename, cache_key=cache_key, allow_archive=allow_archive
            )
        except (OSError, UnicodeError, ValueError):
            pass
        else:
            lines = executable_lines(code, source_lines=text.split("\n"))
    return line in lines


class FileSourceAnalysis:
    """Request-local source analysis for one ordinary on-disk Python file.

    Never shared across requests, and never constructed for mapped, template,
    generated (<...>), in-memory/REPL, archive, or reload sources.
    """

    def __init__(self, filename: str, *, cache_key: str | None = None):
        self.filename = filename
        self._cache_key = cache_key
        self._loaded = False
        self._text: str | None = None
        self._code: CodeType | None = None
        self._error: Exception | None = None
        self._executable_lines: frozenset[int] | None = None
        self._source_lines: list[str] | None = None
        self._columns_by_line: dict[int, set[tuple[int, int, int]]] | None = None

    @classmethod
    def for_file(
        cls, filename: str, *, cache_key: str | None = None
    ) -> FileSourceAnalysis | None:
        if (
            not filename.lower().endswith((".py", ".pyw"))
            or (filename.startswith("<") and filename.endswith(">"))
            or memory_source(filename, cache_key=cache_key) is not None
            or not os.path.isfile(filename)
        ):
            return None
        return cls(filename, cache_key=cache_key)

    def _ensure_compiled(self) -> tuple[str, CodeType]:
        if self._loaded:
            if self._error is not None:
                raise self._error
            assert self._text is not None and self._code is not None
            return self._text, self._code
        self._loaded = True
        try:
            text = read_source(
                self.filename, cache_key=self._cache_key, allow_archive=False
            )
            code = compile_analysis(text, self.filename)
        except (OSError, SyntaxError, UnicodeError, ValueError) as exc:
            self._error = exc
            raise
        self._text = text
        self._code = code
        return text, code

    def compiled(self) -> tuple[CodeType, list[str]]:
        text, code = self._ensure_compiled()
        if self._source_lines is None:
            self._source_lines = text.split("\n")
        return code, self._source_lines

    def executable_lines(self) -> frozenset[int]:
        if self._executable_lines is None:
            code, source_lines = self.compiled()
            self._executable_lines = frozenset(
                executable_lines(code, source_lines=source_lines)
            )
        return self._executable_lines

    def adjust_line(self, requested_line: int) -> int:
        return adjust_line(self.executable_lines(), requested_line)


def invalidate(filenames: Iterable[str]) -> None:
    for filename in filenames:
        linecache.cache.pop(filename, None)
