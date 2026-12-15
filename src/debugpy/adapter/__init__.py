# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations
import typing

if typing.TYPE_CHECKING:
    __all__: list[str]
    from debugpy.common.capabilities import CAPABILITIES, EXCEPTION_FILTERS

__all__ = ["CAPABILITIES", "EXCEPTION_FILTERS", "access_token"]

access_token = None
"""Access token used to authenticate with this adapter."""


def __getattr__(name: str):
    # Defer these re-exports so stdio startup can redirect stderr before log imports.
    if name in ("CAPABILITIES", "EXCEPTION_FILTERS"):
        from debugpy.common import capabilities

        value = getattr(capabilities, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
