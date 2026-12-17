# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import sys

if __name__ == "__main__":
    # noDebug runs this file directly. Remove the helper directory before
    # importing anything it could shadow, such as the standard-library typing.
    if not (sys.flags.isolated or getattr(sys.flags, "safe_path", False)):
        del sys.path[0]

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from importlib.metadata import EntryPoint


def resolve(name: str) -> EntryPoint:
    from importlib.metadata import entry_points

    matches = entry_points(group="console_scripts", name=name)
    if not matches:
        sys.exit(f"Console script {name!r} is not installed in the selected Python.")
    if len(matches) != 1:
        sys.exit(f"Console script {name!r} is ambiguous in the selected Python.")
    (entry_point,) = matches
    return entry_point


def invoke(entry_point: Callable[[], object]) -> None:
    sys.exit(entry_point())


if __name__ == "__main__":
    del sys.argv[0]
    invoke(resolve(sys.argv[0]).load())
