# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Session-local, backend-independent generated-source line mappings."""

from __future__ import annotations

from dataclasses import dataclass
from threading import RLock

from debugpy.server.tracing.frames import Source


def source_map_path(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError("must be a non-empty source path without null characters")
    return value


@dataclass(frozen=True)
class SourceMapEntry:
    line: int
    end_line: int
    runtime_source: Source
    runtime_line: int

    def __post_init__(self):
        source_map_path(self.runtime_source.path)
        if any(
            type(line) is not int or line < 1
            for line in (self.line, self.end_line, self.runtime_line)
        ):
            raise ValueError("source map lines must be positive integers")
        if self.end_line < self.line:
            raise ValueError("source map endLine must not precede line")

    @property
    def runtime_end_line(self) -> int:
        return self.runtime_line + self.end_line - self.line


class SourceMaps:
    def __init__(self):
        self._lock = RLock()
        self._by_source: dict[Source, tuple[SourceMapEntry, ...]] = {}
        self._by_runtime: dict[str, tuple[Source, tuple[SourceMapEntry, ...]]] = {}
        self._has_mappings = False
        self._version = 0

    @property
    def version(self) -> int:
        return self._version

    def replace(self, source: Source, entries: list[SourceMapEntry]) -> None:
        source_map_path(source.path)
        ordered = tuple(sorted(entries, key=lambda entry: entry.line))
        for previous, entry in zip(ordered, ordered[1:]):
            if entry.line <= previous.end_line:
                raise ValueError("source map editor ranges must not overlap")

        by_runtime: dict[str, list[SourceMapEntry]] = {}
        for entry in ordered:
            by_runtime.setdefault(entry.runtime_source.path, []).append(entry)
        for runtime_entries in by_runtime.values():
            runtime_entries.sort(key=lambda entry: entry.runtime_line)
            for previous, entry in zip(runtime_entries, runtime_entries[1:]):
                if entry.runtime_line <= previous.runtime_end_line:
                    raise ValueError("source map runtime ranges must not overlap")

        with self._lock:
            for path in by_runtime:
                owner = self._by_runtime.get(path)
                if owner is not None and owner[0] != source:
                    raise ValueError(
                        f"Runtime source {path!r} is already mapped from {owner[0].path!r}"
                    )

            # Validate the complete replacement before retiring any old destinations.
            for entry in self._by_source.pop(source, ()):
                self._by_runtime.pop(entry.runtime_source.path, None)
            if ordered:
                self._by_source[source] = ordered
            for path, runtime_entries in by_runtime.items():
                self._by_runtime[path] = source, tuple(runtime_entries)
            self._has_mappings = bool(self._by_runtime)
            self._version += 1

    def to_runtime(self, source: Source, line: int) -> tuple[Source, int, bool]:
        with self._lock:
            for entry in self._by_source.get(source, ()):
                if entry.line <= line <= entry.end_line:
                    return (
                        entry.runtime_source,
                        entry.runtime_line + line - entry.line,
                        True,
                    )
        return source, line, False

    def to_editor(self, source: Source, line: int) -> tuple[Source, int, bool]:
        if not self._has_mappings:
            return source, line, False
        with self._lock:
            owner = self._by_runtime.get(source.path)
            if owner is not None:
                editor, entries = owner
                for entry in entries:
                    if entry.runtime_line <= line <= entry.runtime_end_line:
                        return editor, entry.line + line - entry.runtime_line, True
        return source, line, False

    def has_runtime_source(self, filename: str) -> bool:
        if not self._has_mappings:
            return False
        with self._lock:
            return filename in self._by_runtime

    def clear(self) -> None:
        with self._lock:
            if self._by_source or self._by_runtime:
                self._version += 1
            self._by_source.clear()
            self._by_runtime.clear()
            self._has_mappings = False
