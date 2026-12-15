# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Session-local original source text for observed framework templates."""

from __future__ import annotations

import os
from threading import RLock
from types import CodeType
from weakref import WeakValueDictionary

from debugpy.server import new_dap_id
from debugpy.server.frameworks.templates import WeakIdentityDictionary
from debugpy.server.tracing.frames import Source


class _Entry:
    def __init__(self, source: Source, text: str | None, generation: int):
        self.source = source
        self.text = text
        self.generation = generation
        self.revision = object()
        self.mime_type = (
            "text/html"
            if os.path.splitext(source.path)[1].lower() in (".html", ".htm")
            else "text/plain"
        )


class TemplateSources:
    """Associate source text with template identity without retaining templates."""

    def __init__(self):
        self._lock = RLock()
        self._files: dict[Source, _Entry] = {}
        self._anonymous: WeakValueDictionary[int, _Entry] = WeakValueDictionary()
        self._templates: WeakIdentityDictionary[_Entry] = WeakIdentityDictionary()
        self._origins: WeakIdentityDictionary[Source] = WeakIdentityDictionary()
        self._tracebacks: WeakIdentityDictionary[_Entry] = WeakIdentityDictionary()
        self._version = 0
        self._closed = False

    @property
    def version(self) -> int:
        return self._version

    def _entry(self, source: Source) -> _Entry | None:
        if source.template_id is not None:
            return self._anonymous.get(source.template_id)
        return self._files.get(source)

    def _new_anonymous(self, name: str, text: str | None, generation: int) -> _Entry:
        identity = new_dap_id()
        entry = _Entry(Source(name, template_id=identity), text, generation)
        self._anonymous[identity] = entry
        return entry

    def register(
        self,
        template: object,
        *,
        filename: str | None,
        display_name: str,
        text: str | None,
        generation: int = 0,
        origin: object | None = None,
    ) -> Source:
        file_source = Source(filename) if filename is not None else None
        with self._lock:
            if self._closed:
                return file_source or Source(display_name)
            # A second observation must not resolve the loaded object's filename
            # against a different cwd or lose its canonical path after deletion.
            entry = self._templates.get(template)
            if entry is None and file_source is not None:
                entry = self._files.get(file_source)
            if entry is None:
                if file_source is None:
                    entry = self._new_anonymous(display_name, text, generation)
                else:
                    entry = _Entry(file_source, text, generation)
                    self._files[file_source] = entry
                self._version += 1
            elif generation > entry.generation or (
                entry.source.template_id is not None
                and entry.text is None
                and text is not None
            ):
                if text != entry.text:
                    entry.text = text
                    entry.revision = object()
                    self._version += 1
                entry.generation = generation
            self._templates[template] = entry
            if origin is not None and entry.source.template_id is None:
                self._origins[origin] = entry.source
            return entry.source

    def register_exception(
        self,
        exception: BaseException,
        *,
        name: str,
        text: str | None,
        filename: str | None = None,
    ) -> Source:
        if filename is not None and filename.startswith("<") and filename.endswith(">"):
            filename = None
        return self.register(exception, filename=filename, display_name=name, text=text)

    def source_for_template(self, template: object) -> Source | None:
        with self._lock:
            entry = self._templates.get(template)
            return None if entry is None else entry.source

    def source_for_origin(self, origin: object) -> Source | None:
        with self._lock:
            return self._origins.get(origin)

    def source_for_code(self, code: CodeType) -> Source | None:
        with self._lock:
            entry = self._tracebacks.get(code)
            return None if entry is None else entry.source

    def map_code(self, code: CodeType, source: Source) -> None:
        with self._lock:
            entry = self._entry(source)
            if entry is not None:
                self._tracebacks[code] = entry

    def signature(self, source: Source) -> tuple | None:
        with self._lock:
            entry = self._entry(source)
            if entry is not None and entry.text is not None:
                return ("template", entry.revision)
            return None

    def content(self, source: Source) -> tuple[str | None, str] | None:
        with self._lock:
            entry = self._entry(source)
            return None if entry is None else (entry.text, entry.mime_type)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._version += 1
            self._files.clear()
            self._anonymous.clear()
            self._templates.clear()
            self._origins.clear()
            self._tracebacks.clear()

    def reset_for_fork(self) -> None:
        self._lock = RLock()
        self.close()
