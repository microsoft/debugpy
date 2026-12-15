# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations
import os
import typing

if typing.TYPE_CHECKING:
    __all__: list[str]

__all__ = []

_DEFAULT_PROCESS_SPAWN_TIMEOUT = 15.0
_DEFAULT_TERMINAL_SPAWN_TIMEOUT = 180.0
_DEFAULT_PROCESS_EXIT_TIMEOUT = 5.0


def _parse_timeout_env(environ, name, default):
    raw = environ.get(name)
    if raw is None:
        return default
    return float(raw) or None


def _resolve_terminal_spawn_timeout(environ, process_spawn_timeout):
    if "DEBUGPY_TERMINAL_SPAWN_TIMEOUT" in environ:
        return _parse_timeout_env(
            environ,
            "DEBUGPY_TERMINAL_SPAWN_TIMEOUT",
            _DEFAULT_TERMINAL_SPAWN_TIMEOUT,
        )
    if "DEBUGPY_PROCESS_SPAWN_TIMEOUT" in environ:
        return process_spawn_timeout
    return _DEFAULT_TERMINAL_SPAWN_TIMEOUT


# The lower time bound for assuming that the process hasn't spawned successfully.
PROCESS_SPAWN_TIMEOUT = _parse_timeout_env(
    os.environ, "DEBUGPY_PROCESS_SPAWN_TIMEOUT", _DEFAULT_PROCESS_SPAWN_TIMEOUT
)

# The lower time bound for assuming that a terminal-hosted launcher hasn't connected.
# Inherits an explicit DEBUGPY_PROCESS_SPAWN_TIMEOUT override unless
# DEBUGPY_TERMINAL_SPAWN_TIMEOUT is set.
TERMINAL_SPAWN_TIMEOUT = _resolve_terminal_spawn_timeout(
    os.environ, PROCESS_SPAWN_TIMEOUT
)

# The lower time bound for assuming that the process hasn't exited gracefully.
PROCESS_EXIT_TIMEOUT = _parse_timeout_env(
    os.environ, "DEBUGPY_PROCESS_EXIT_TIMEOUT", _DEFAULT_PROCESS_EXIT_TIMEOUT
)
