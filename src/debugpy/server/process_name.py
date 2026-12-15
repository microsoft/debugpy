# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Derive the DAP process-event name for debug servers.

The deterministic naming policy is:

* A named multiprocessing process uses its multiprocessing name.
* A CLI script, module, or code target uses its original target, or ``-c``.
* An attached process is inferred from ``__main__.__spec__``, ``__main__.__file__``,
  or ``sys.argv[0]``, in that order.
* Interactive execution, stdin, and unavailable targets use the executable
  basename, falling back to ``Python``.
"""

from __future__ import annotations

import __main__
import base64
import functools
import os
import sys
from types import ModuleType


_execution_target: tuple[str, str] | None = None
_multiprocessing_name_hint: str | None = None
_MULTIPROCESSING_NAME_ARG = "--debugpy-multiprocessing-name="
_MAX_MULTIPROCESSING_NAME_ARG_LENGTH = 4096


def set_execution_target(kind: str, target: str) -> None:
    """Record the original CLI target before the debug connection starts."""
    global _execution_target

    if kind not in {"file", "module", "code"}:
        raise ValueError(f"unsupported execution target kind: {kind!r}")
    _execution_target = (kind, "-c" if kind == "code" else target)


def multiprocessing_name_arg(name: str) -> str | None:
    """Encode a multiprocessing name for its spawned child's command line."""
    encoded = base64.urlsafe_b64encode(name.encode("utf-8")).decode("ascii")
    if len(encoded) > _MAX_MULTIPROCESSING_NAME_ARG_LENGTH:
        return None
    return _MULTIPROCESSING_NAME_ARG + encoded


def set_multiprocessing_name_hint(name: str) -> None:
    """Record a multiprocessing name before the child identity is installed."""
    global _multiprocessing_name_hint

    if name:
        _multiprocessing_name_hint = name


def set_multiprocessing_name_from_argv(argv: list[str]) -> None:
    """Read a parent-provided multiprocessing name from child startup arguments."""
    if "--multiprocessing-fork" not in argv:
        return

    for arg in argv:
        if not arg.startswith(_MULTIPROCESSING_NAME_ARG):
            continue
        encoded = arg[len(_MULTIPROCESSING_NAME_ARG) :]
        try:
            name = base64.b64decode(
                encoded.encode("ascii"), altchars=b"-_", validate=True
            ).decode("utf-8")
        except Exception:
            return
        set_multiprocessing_name_hint(name)
        return


@functools.cache
def prepare() -> ModuleType | None:
    """Complete optional imports once, without retrying failures on a daemon."""
    try:
        import multiprocessing
    except Exception:
        return None
    return multiprocessing


def _multiprocessing_process_name() -> str | None:
    try:
        multiprocessing = prepare()
        if multiprocessing is None:
            multiprocessing = sys.modules.get("multiprocessing")
        name = (
            multiprocessing.current_process().name
            if multiprocessing is not None
            else None
        )
    except Exception:
        name = None
    if isinstance(name, str) and name and name != "MainProcess":
        return name
    if _multiprocessing_name_hint is not None:
        return _multiprocessing_name_hint
    return name if isinstance(name, str) and name else None


def _from_main_module(main_module: ModuleType) -> str | None:
    spec = getattr(main_module, "__spec__", None)
    module_name = getattr(spec, "name", None)
    if module_name and module_name not in {"__main__", "__mp_main__"}:
        if module_name.endswith(".__main__"):
            module_name = module_name[: -len(".__main__")]
        return module_name

    filename = getattr(main_module, "__file__", None)
    if (
        isinstance(filename, str)
        and filename
        and not (filename.startswith("<") and filename.endswith(">"))
    ):
        return filename

    return None


def _fallback_name(argv: list[str], executable: str) -> str:
    if argv:
        argv_0 = argv[0]
        if argv_0 == "-c":
            return argv_0
        if argv_0 and not argv_0.startswith("-"):
            return argv_0

    executable_name = os.path.basename(executable)
    return executable_name or "Python"


def get_process_name() -> str:
    """Return the meaningful name used in the DAP ``process`` event."""
    return get_process_names()[0]


def get_process_names() -> tuple[str, str | None]:
    """Return the DAP display name and multiprocessing identity."""
    multiprocessing_name = _multiprocessing_process_name()
    if multiprocessing_name and multiprocessing_name != "MainProcess":
        return multiprocessing_name, multiprocessing_name

    if _execution_target is not None:
        return _execution_target[1], multiprocessing_name

    name = _from_main_module(__main__) or _fallback_name(sys.argv, sys.executable)
    return name, multiprocessing_name
