# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Session-local logical source presentation, independent of source equality."""

from __future__ import annotations

from threading import RLock
from typing import TYPE_CHECKING

from debugpy.server.path_mapping import PathMapper

if TYPE_CHECKING:
    from debugpy.server.tracing.frames import Source


class SourcePaths:
    """Present known aliases without changing canonical breakpoint/read paths."""

    def __init__(self, mapper: PathMapper | None = None):
        self._mapper = mapper
        self._aliases: dict[str, tuple[str, str, bool]] = {}
        self._version = 0
        self._lock = RLock()

    @property
    def version(self) -> int:
        return self._version

    def reconfigure(self, mapper: PathMapper | None) -> None:
        with self._lock:
            if self._mapper is not mapper:
                self._mapper = mapper
                self._version += 1

    def register_client(self, source: Source, client_path: str) -> None:
        is_client_path = (
            self._mapper is not None
            and self._mapper.local_to_remote(client_path, resolve_symlinks=False)
            is not None
        )
        if not is_client_path:
            client_path = source.logical_path
        with self._lock:
            if source.path not in self._aliases:
                self._aliases[source.path] = (
                    client_path,
                    source.logical_path,
                    is_client_path,
                )
                self._version += 1

    def from_client(self, path: str) -> Source:
        from debugpy.server.tracing.frames import Source

        if self._mapper is not None:
            remote_path = self._mapper.local_to_remote(path, resolve_symlinks=False)
            if remote_path is not None:
                path = remote_path
        return Source(path)

    def server_path(self, source: Source) -> str:
        with self._lock:
            alias = self._aliases.get(source.path)
            return source.logical_path if alias is None else alias[1]

    def _presentation(self, source: Source) -> tuple[str, bool]:
        alias = self._aliases.get(source.path)
        if alias is not None:
            return alias[0], alias[2]
        if self._mapper is not None:
            path = self._mapper.remote_to_local(
                source.logical_path,
                resolve_symlinks=False,
                canonical_path=source.path,
            )
            if path is not None:
                return path, True
        return source.logical_path, False

    def client_path(self, source: Source) -> str:
        with self._lock:
            return self._presentation(source)[0]

    def source(self, source: Source) -> dict:
        with self._lock:
            path, is_client_path = self._presentation(source)
            state: dict[str, object] = {"path": path}
            if self._mapper is not None and is_client_path:
                state["sourceReference"] = 0
            return state
