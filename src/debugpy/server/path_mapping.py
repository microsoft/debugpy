# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Path mapping for remote debugging.

Translates between local (client) and remote (debuggee) paths based on
pathMappings configuration.
"""

from __future__ import annotations

import ntpath
import os
import posixpath
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

from debugpy.common import log


def _resolve_path(path: str) -> str:
    # Keep lexical normalization ahead of filesystem alias resolution.
    return str(Path(os.path.abspath(path)).resolve())


def normalize_client_os(client_os: str) -> str:
    client_os = client_os.upper()
    if client_os == "WIN":
        client_os = "WINDOWS"
    if client_os not in ("WINDOWS", "UNIX"):
        raise ValueError(
            f"Unsupported clientOS: {client_os!r}; use WINDOWS or UNIX."
        )
    return client_os


def _translate_path(
    path: PurePath, source_root: PurePath, target_root: PurePath
) -> str | None:
    try:
        relative = path.relative_to(source_root)
    except ValueError:
        return None
    if ".." in relative.parts:
        return None
    return str(target_root.joinpath(*relative.parts))


class PathMapper:
    """Translates paths between local (client) and remote (debuggee) paths.

    Client paths are lexical: relative client roots only match relative client
    filenames, never absolute filenames based on the debuggee's cwd. Relative
    remote roots, including ".", resolve against the debuggee's cwd unless a
    server root is supplied for ".".

    client_os selects WINDOWS (also WIN) or UNIX conventions. If omitted, infer
    from unambiguous client roots, otherwise use the host's conventions.
    Ambiguous roots such as //host/share need client_os to override that default.
    Conflicting inferred conventions require an explicit client_os.
    The first configured match wins in either direction, including aliases.
    """

    def __init__(
        self,
        mappings: list[dict],
        client_os: str | None = None,
        *,
        remote_root: str | None = None,
    ):
        roots = [
            (str(m.get("localRoot", "")), str(m.get("remoteRoot", "")))
            for m in mappings
        ]
        roots = [(local, remote) for local, remote in roots if local and remote]
        if client_os is None:
            conventions: set[str] = set()
            for local, _ in roots:
                if "\\" in local or (len(local) > 1 and local[1] == ":"):
                    conventions.add("WINDOWS")
                elif local.startswith("/") and not local.startswith("//"):
                    conventions.add("UNIX")
            if len(conventions) > 1:
                raise ValueError(
                    "Path mappings use mixed client path conventions; specify clientOS."
                )
            client_os = next(
                iter(conventions), "WINDOWS" if os.name == "nt" else "UNIX"
            )
        self._set_client_conventions(client_os)
        self._roots: list[tuple[str, PurePath, PurePath]] = []
        for local, remote in roots:
            if remote == "." and remote_root:
                remote = remote_root
            resolved_remote = PurePath(_resolve_path(remote))
            logical_root = PurePath(Path(remote).absolute())
            self._roots.append((local, resolved_remote, logical_root))
        self._set_mappings()
        for local_root, remote_root, _ in self._mappings:
            log.info("Path mapping: {0!r} <-> {1!r}", str(local_root), str(remote_root))

    @property
    def client_os(self) -> str:
        return self._client_os

    def _set_client_conventions(self, client_os: str) -> None:
        self._client_os = normalize_client_os(client_os)
        if self._client_os == "WINDOWS":
            self._client_path_type: type[PurePath] = PureWindowsPath
            self._client_normpath = ntpath.normpath
        else:
            self._client_path_type = PurePosixPath
            self._client_normpath = posixpath.normpath

    def _set_mappings(self) -> None:
        self._mappings = [
            (
                self._client_path_type(self._client_normpath(local)),
                remote_root,
                logical_root,
            )
            for local, remote_root, logical_root in self._roots
        ]

    def with_client_os(self, client_os: str) -> PathMapper:
        client_os = normalize_client_os(client_os)
        if client_os == self.client_os:
            return self
        mapper = object.__new__(PathMapper)
        mapper._set_client_conventions(client_os)
        # Remote roots were resolved at configuration time, not against a later cwd.
        mapper._roots = self._roots
        mapper._set_mappings()
        return mapper

    def local_to_remote(
        self, local_path: str, *, resolve_symlinks: bool = True
    ) -> str | None:
        """Translate a local (client) path to a remote (debuggee) path.

        Returns the translated path, or None if no mapping matches.
        """
        resolved = self._client_path_type(self._client_normpath(local_path))

        for local_root, remote_root, logical_root in self._mappings:
            if not resolve_symlinks:
                remote_root = logical_root
            result = _translate_path(resolved, local_root, remote_root)
            if result is not None:
                return result
        return None

    def remote_to_local(
        self,
        remote_path: str,
        *,
        resolve_symlinks: bool = True,
        canonical_path: str | None = None,
    ) -> str | None:
        """Translate a remote (debuggee) path to a local (client) path.

        Returns the translated path, or None if no mapping matches.
        """
        try:
            resolved = PurePath(
                _resolve_path(remote_path) if canonical_path is None else canonical_path
            )
        except (OSError, RuntimeError):
            log.swallow_exception("Could not resolve remote path {0!r}:", remote_path)
            resolved = PurePath(remote_path)

        for local_root, remote_root, logical_root in self._mappings:
            if not resolve_symlinks:
                result = _translate_path(PurePath(remote_path), logical_root, local_root)
                if result is not None:
                    return result
            result = _translate_path(resolved, remote_root, local_root)
            if result is not None:
                return result
        return None

    def is_mapped(self, remote_path: str) -> bool:
        """Check if a remote path falls within any mapping."""
        return self.remote_to_local(remote_path) is not None
