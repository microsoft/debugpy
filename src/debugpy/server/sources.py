# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Session-local identities and availability for observed sources."""

from __future__ import annotations

import linecache
import os
import stat
import sys
from collections.abc import Iterable
from contextlib import contextmanager
from functools import partial
from threading import RLock, local
from types import ModuleType
from typing import TYPE_CHECKING, Callable

from debugpy.common import log
from debugpy.server import new_dap_id, source_code

if TYPE_CHECKING:
    from debugpy.server.frameworks.template_sources import TemplateSources
    from debugpy.server.path_mapping import PathMapper
    from debugpy.server.source_paths import SourcePaths
    from debugpy.server.tracing.frames import Source


class _Entry:
    # Generated dataclass constructors have a traceable "<string>" filename.
    def __init__(
        self,
        source: Source,
        presentation_source: Source,
        reference: int,
        signature: tuple | None,
        state: dict,
        aliases: list[str],
        loaded: bool = True,
    ):
        self.source = source
        self.presentation_source = presentation_source
        self.reference = reference
        self.signature = signature
        self.state = state
        self.aliases = aliases
        self.loaded = loaded


_SourceObservations = dict[tuple[str, str, str, int | None], tuple[_Entry, dict]]


class SourceRegistry:
    """Keep references valid for a session, including across content replacement."""

    def __init__(
        self,
        mapper: PathMapper | None = None,
        paths: SourcePaths | None = None,
        templates: TemplateSources | None = None,
        *,
        remote_sources: bool = False,
    ):
        self._mapper = mapper
        self._paths = paths
        self._templates = templates
        self._remote_sources = remote_sources
        self._entries: dict[Source, _Entry] = {}
        self._aliases: dict[str, _Entry] = {}
        self._references: dict[int, _Entry] = {}
        self._events: list[dict] = []
        self._lock = RLock()
        self.event_lock = RLock()
        self._tls = local()
        self._generation = 0
        self._closed = False

    @property
    def cache_token(self) -> tuple[object, ...]:
        return (
            self._generation,
            None if self._paths is None else self._paths.version,
            None if self._templates is None else self._templates.version,
        )

    def _signature(
        self, source: Source, aliases: list[str], *, is_template: bool
    ) -> tuple[tuple | None, str]:
        if source.template_id is not None:
            return self._template_signature(source), source.runtime_path

        keys = dict.fromkeys((source.runtime_path, *aliases, source.path))
        if not is_template:
            for key in keys:
                content = source_code.memory_source(key)
                if content is not None:
                    return ("memory", content), key
        file_keys = (
            (source.path,) if is_template else dict.fromkeys((source.path, *aliases))
        )
        for key in file_keys:
            signature = self._stat_file_signature(key)
            if signature is not None:
                return signature, key
        if is_template:
            return self._template_signature(source), source.path
        for key in keys:
            signature = source_code.archive_signature(key)
            if signature is not None:
                return signature, key
        for key in keys:
            content = source_code.cached_file_source(key)
            if content is not None:
                return ("cached-file", content), key
        log.debug("Source unavailable: {0!r}", source.path)
        return None, source.runtime_path

    def _template_content(self, source: Source) -> tuple[str | None, str] | None:
        if self._templates is not None:
            return self._templates.content(source)
        return None

    def _template_signature(self, source: Source) -> tuple | None:
        if self._templates is not None:
            return self._templates.signature(source)
        return None

    def _alias_entry(self, source: Source) -> _Entry | None:
        return self._aliases.get(source.runtime_path) or self._aliases.get(source.path)

    def _entry(self, source: Source) -> _Entry | None:
        entry = self._alias_entry(source)
        if entry is not None:
            return entry
        if os.path.isabs(source.path):
            canonical = os.path.normcase(source.path)
            for key, entry in self._aliases.items():
                try:
                    if os.path.normcase(os.path.abspath(key)) == canonical:
                        return entry
                except (OSError, ValueError):
                    pass
        return None

    def _register_aliases(self, entry: _Entry, source: Source) -> None:
        for key in (source.runtime_path, source.path):
            if key not in entry.aliases:
                entry.aliases.append(key)
            self._aliases.setdefault(key, entry)

    def _state(self, source: Source, reference: int, signature: tuple | None) -> dict:
        if source.template_id is not None:
            return {"name": source.path, "sourceReference": reference}
        state: dict[str, object]
        if self._paths is not None:
            state = self._paths.source(source)
        else:
            state = {"path": source.path}
            if self._mapper is not None:
                local = self._mapper.remote_to_local(
                    source.path, canonical_path=source.path
                )
                if local is not None:
                    state = {"path": local, "sourceReference": 0}
        generated = source.path.startswith("<") and source.path.endswith(">")
        if generated:
            state = {"name": source.path}
        if (
            reference in self._references
            or signature is None
            or signature[0] in ("memory", "archive", "cached-file", "template")
            or (self._mapper is not None and state.get("sourceReference") != 0)
            or (self._remote_sources and self._mapper is None)
        ):
            state["sourceReference"] = reference
        return state

    def _stat_file_signature(self, path: str) -> tuple | None:
        stat_cache = getattr(self._tls, "stat_cache", None)
        if stat_cache is not None and path in stat_cache:
            return stat_cache[path]
        try:
            info = os.stat(path)
        except (OSError, ValueError):
            signature = None
        else:
            signature = (
                ("file", info.st_mtime_ns, info.st_size, info.st_ino)
                if stat.S_ISREG(info.st_mode)
                else None
            )
        if stat_cache is not None:
            stat_cache[path] = signature
        return signature

    def known_source(self, filename: str) -> Source | None:
        """Return a cached absolute file Source if its stat signature still matches."""
        if not filename or not os.path.isabs(filename):
            return None
        if source_code.memory_source(filename) is not None:
            return None
        with self._lock:
            if self._closed:
                return None
            entry = self._aliases.get(filename)
            if (
                entry is None
                or not entry.loaded
                or entry.signature is None
                or entry.signature[0] != "file"
            ):
                return None
            if entry.source.runtime_path == filename:
                candidate = entry.source
            elif entry.presentation_source.runtime_path == filename:
                candidate = entry.presentation_source
            else:
                return None
            if candidate.template_id is not None:
                return None
            expected_signature = entry.signature
        if self._stat_file_signature(filename) == expected_signature:
            return candidate
        return None

    def _try_unchanged_file_entry(self, source: Source) -> _Entry | None:
        if source.template_id is not None or self._template_content(source) is not None:
            return None
        entry = self._aliases.get(source.runtime_path)
        if (
            entry is None
            or not entry.loaded
            or entry.signature is None
            or entry.signature[0] != "file"
            or source.runtime_path not in entry.aliases
            or source.path not in entry.aliases
            or not os.path.isabs(entry.source.path)
            or not os.path.isabs(entry.presentation_source.runtime_path)
        ):
            return None
        for key in entry.aliases:
            if source_code.memory_source(key) is not None:
                return None
        expected = entry.signature
        if self._stat_file_signature(entry.source.path) != expected:
            return None
        presentation_path = entry.presentation_source.runtime_path
        if (
            presentation_path != entry.source.path
            and self._stat_file_signature(presentation_path) != expected
        ):
            return None
        if (
            source.runtime_path != entry.source.path
            and source.runtime_path != presentation_path
            and self._stat_file_signature(source.runtime_path) != expected
        ):
            return None
        if self._paths is not None or self._mapper is not None:
            state = self._state(entry.presentation_source, entry.reference, expected)
            if state != entry.state:
                entry.state = state
                self._generation += 1
                if state.get("sourceReference", 0) > 0:
                    self._references[entry.reference] = entry
                self._events.append({"reason": "changed", "source": dict(state)})
        return entry

    def _observe(self, source: Source, *, observed: bool) -> _Entry:
        unchanged = self._try_unchanged_file_entry(source)
        if unchanged is not None:
            return unchanged
        is_template = (
            source.template_id is not None or self._template_content(source) is not None
        )
        if (
            not is_template
            and source.path == source.runtime_path
            and not (source.path.startswith("<") and source.path.endswith(">"))
            and os.path.isfile(source.runtime_path)
        ):
            source = type(source)(source.runtime_path)
            is_template = self._template_content(source) is not None
        # A template's relative spelling can be reused after a change of cwd.
        entry = self._entries.get(source) if is_template else self._entry(source)
        if entry is None:
            aliases = (
                []
                if is_template
                else list(dict.fromkeys((source.runtime_path, source.path)))
            )
            signature, source_key = self._signature(
                source, aliases, is_template=is_template
            )
            # Server object IDs are negative; DAP source references must be positive.
            reference = -new_dap_id()
            state = self._state(source, reference, signature)
            resolved = source if is_template else type(source)(source_key)
            entry = _Entry(resolved, source, reference, signature, state, aliases)
            self._entries[source] = entry
            if not is_template:
                if os.path.isabs(source.runtime_path):
                    self._register_aliases(entry, source)
                self._register_aliases(entry, entry.source)
            self._generation += 1
            reason = "new"
        else:
            if not is_template:
                self._register_aliases(entry, source)
            signature, source_key = self._signature(
                source, entry.aliases, is_template=is_template
            )
            entry.source = source if is_template else type(source)(source_key)
            if not is_template:
                self._register_aliases(entry, entry.source)
                # Read/cache aliases must not replace the first runtime spelling.
                entry.presentation_source = type(source)(
                    entry.presentation_source.runtime_path
                )
            state = self._state(entry.presentation_source, entry.reference, signature)
            loaded = (
                observed
                or signature is not None
                or (entry.signature is None and entry.loaded)
            )
            reason = None
            if loaded != entry.loaded:
                reason = "new" if loaded else "removed"
            elif loaded and (signature != entry.signature or state != entry.state):
                reason = "changed"
            if (
                signature != entry.signature
                or loaded != entry.loaded
                or state != entry.state
            ):
                self._generation += 1
            entry.signature, entry.loaded = signature, loaded
            entry.state = state
        if state.get("sourceReference", 0) > 0:
            self._references[entry.reference] = entry
        if reason is not None:
            self._events.append({"reason": reason, "source": dict(state)})
        return entry

    def source(
        self,
        source: Source,
        *,
        observations: _SourceObservations | None = None,
        observed_entries: set[_Entry] | None = None,
    ) -> dict:
        if observations is None:
            observations = getattr(self._tls, "observations", None)
        # Serialization can happen under the tracing lock. Queue notifications
        # here; only request handlers may publish them, after releasing that lock.
        with self._lock:
            if self._closed:
                return {"path": source.path}
            if observations is None:
                entry = self._observe(source, observed=True)
                if observed_entries is not None:
                    observed_entries.add(entry)
                return dict(entry.state)
            key = (
                source.path,
                source.runtime_path,
                source.logical_path,
                source.template_id,
            )
            cached = observations.get(key)
            if cached is not None:
                entry, state = cached
                # Another spelling can update the entry or bind a shared alias.
                alias = (
                    None
                    if source.template_id is not None
                    else self._alias_entry(source)
                )
                if entry.state is state and (alias is None or alias is entry):
                    if observed_entries is not None:
                        observed_entries.add(entry)
                    return dict(state)
            entry = self._observe(source, observed=True)
            observations[key] = (entry, entry.state)
            if observed_entries is not None:
                observed_entries.add(entry)
            return dict(entry.state)

    def source_observer(
        self, *, observed_entries: set[_Entry] | None = None
    ) -> Callable[[Source], dict]:
        """Return a serializer for one stack snapshot attempt."""
        return partial(
            self.source, observations={}, observed_entries=observed_entries
        )

    @contextmanager
    def observing(self):
        """Reuse source observations across one request/response on this thread."""
        observations: _SourceObservations = {}
        stat_cache: dict[str, tuple | None] = {}
        previous = getattr(self._tls, "observations", None)
        previous_stats = getattr(self._tls, "stat_cache", None)
        self._tls.observations = observations
        self._tls.stat_cache = stat_cache
        try:
            yield
        finally:
            self._tls.observations = previous
            self._tls.stat_cache = previous_stats

    def resolve(self, reference: int) -> Source:
        with self._lock:
            entry = self._references.get(reference)
            if entry is None or self._closed:
                raise ValueError(f"Unknown sourceReference: {reference}")
            return entry.source

    def content(self, reference: int) -> tuple[str, str | None]:
        source = self.resolve(reference)
        template = self._template_content(source)
        if source.template_id is not None:
            if template is not None and template[0] is not None:
                return template[0], template[1]
            raise source_code.SourceUnavailable(
                "no original template text was captured or retained"
            )
        if template is not None:
            text, mime_type = template
            try:
                with open(source.path, encoding="utf-8", newline="") as file:
                    return file.read(), mime_type
            except (FileNotFoundError, NotADirectoryError, UnicodeError):
                if text is not None:
                    return text, mime_type
                raise
        return source_code.read_source(source.path, cache_key=source.runtime_path), None

    def contains(self, filename: str) -> bool:
        with self._lock:
            return not self._closed and filename in self._aliases

    def refresh(self, *, exclude: Iterable[_Entry] | None = None) -> None:
        excluded = None if exclude is None else set(exclude)
        with self._lock:
            if not self._closed:
                self._generation += 1
                for entry in list(self._entries.values()):
                    if excluded is not None and entry in excluded:
                        continue
                    self._observe(entry.source, observed=False)

    def reconfigure(self, mapper: PathMapper | None, paths: SourcePaths | None) -> None:
        with self._lock:
            self._mapper, self._paths = mapper, paths
            self._generation += 1
            if self._closed:
                return
            for entry in self._entries.values():
                state = self._state(
                    entry.presentation_source, entry.reference, entry.signature
                )
                if state != entry.state:
                    entry.state = state
                    if entry.loaded:
                        self._events.append({"reason": "changed", "source": dict(state)})

    def loaded_sources(self) -> list[dict]:
        from debugpy.server.tracing.frames import Source

        # Snapshot dictionaries, not application objects/frames in registry state.
        filenames = set()
        for module in list(sys.modules.values()):
            if not isinstance(module, ModuleType):
                continue
            filename = ModuleType.__getattribute__(module, "__dict__").get("__file__")
            if type(filename) is str:
                if filename.endswith((".pyc", ".pyo")):
                    filename = filename[:-1]
                if filename.endswith((".py", ".pyw")) and (
                    os.path.isfile(filename)
                    or source_code.archive_signature(filename) is not None
                ):
                    filenames.add(filename)
        for filename in list(linecache.cache):
            if (
                type(filename) is str
                and source_code.memory_source(filename) is not None
            ):
                filenames.add(filename)
        with self._lock:
            if self._closed:
                return []
            observed: set[_Entry] = set()
            for filename in sorted(filenames):
                observed.add(self._observe(Source(filename), observed=False))
            self.refresh(exclude=observed)
            return [
                dict(entry.state) for entry in self._entries.values() if entry.loaded
            ]

    def drain_events(self) -> list[dict]:
        with self._lock:
            events, self._events = self._events, []
            return events

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._generation += 1
            self._entries.clear()
            self._aliases.clear()
            self._references.clear()
            self._events.clear()
