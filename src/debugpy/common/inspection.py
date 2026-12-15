# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import sys
from dataclasses import dataclass
from types import TracebackType
from typing import Callable, Mapping, Union


@dataclass(frozen=True)
class VariableFormat:
    """Immutable formatting options passed to a variable formatter.

    max_length is the remaining character budget, including any truncation
    suffix. context is the DAP evaluate context, or None for variables.
    """

    hex: bool = False
    max_length: int = sys.maxsize
    truncation_suffix: str = ""
    circular_ref_marker: str | None = None
    context: str | None = None


class VariableRegistration:
    """A process-local registration, retained until explicitly removed.

    unregister() is idempotent and returns whether it removed the active
    registration. A replaced registration cannot remove its replacement.
    A with statement unregisters on exit; garbage collection does not.
    """

    __slots__ = ("_unregister",)

    def __init__(self, unregister: Callable[[], bool]):
        self._unregister = unregister

    def unregister(self) -> bool:
        """Remove this registration, returning False if already inactive."""
        return self._unregister()

    def __enter__(self) -> VariableRegistration:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.unregister()


VariableSelector = Union[type, Callable[[object], bool]]
VariableFormatter = Callable[[object, VariableFormat], str]
VariableInspector = Callable[[object], Mapping[str, object]]
