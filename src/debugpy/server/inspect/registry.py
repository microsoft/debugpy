# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from typing import Callable, Generic, TypeVar

from debugpy.common import log
from debugpy.common.inspection import (
    VariableFormatter,
    VariableInspector,
    VariableRegistration,
    VariableSelector,
)


Callback = TypeVar("Callback")
Result = TypeVar("Result")


@dataclass(frozen=True, eq=False)
class _Entry(Generic[Callback]):
    selector: VariableSelector
    type_selector: type | None
    callback: Callback
    include_subclasses: bool
    token: object


class _Registry(Generic[Callback]):
    def __init__(self, kind: str):
        self._kind = kind
        self._entries: tuple[_Entry[Callback], ...] = ()
        self._after_fork()
        register_at_fork = getattr(os, "register_at_fork", None)
        if register_at_fork is not None:
            register_at_fork(after_in_child=self._after_fork)

    def _after_fork(self):
        self._lock = threading.RLock()
        self._local = threading.local()

    def register(
        self,
        selector: VariableSelector,
        callback: Callback,
        *,
        include_subclasses: bool = False,
        replace: bool = False,
    ) -> VariableRegistration:
        type_selector = selector if isinstance(selector, type) else None
        if type_selector is None and not callable(selector):
            raise TypeError("selector must be a type or a predicate")
        if not callable(callback):
            raise TypeError(f"{self._kind} must be callable")
        if type(include_subclasses) is not bool or type(replace) is not bool:
            raise TypeError("include_subclasses and replace must be bool")
        if include_subclasses and type_selector is None:
            raise ValueError("include_subclasses requires a type selector")

        token = object()
        entry = _Entry(selector, type_selector, callback, include_subclasses, token)
        with self._lock:
            previous = self._entries
            for index, existing in enumerate(previous):
                if existing.selector is selector:
                    if not replace:
                        raise ValueError(
                            f"A {self._kind} is already registered for selector"
                        )
                    self._entries = previous[:index] + (entry,) + previous[index + 1 :]
                    break
            else:
                self._entries = previous + (entry,)
        return VariableRegistration(lambda: self._unregister(token))

    def _unregister(self, token: object) -> bool:
        with self._lock:
            previous = self._entries
            self._entries = tuple(
                entry for entry in previous if entry.token is not token
            )
            return len(previous) != len(self._entries)

    @property
    def has_entries(self) -> bool:
        return bool(self._entries)

    def apply(
        self, value: object, invoke: Callable[[Callback], Result]
    ) -> Result | None:
        entries = self._entries
        if not entries:
            return None

        value_type = type(value)
        mro = type.__getattribute__(value_type, "__mro__")

        def priority(entry: _Entry[Callback]) -> tuple[int, int]:
            if entry.type_selector is None:
                return (3, 0)
            if entry.type_selector is value_type:
                return (0, 0)
            if entry.include_subclasses:
                for index, base in enumerate(mro[1:]):
                    if base is entry.type_selector:
                        return (1, index)
                return (2, 0)
            return (4, 0)

        active = getattr(self._local, "active", None)
        if active is None:
            active = self._local.active = set()

        for entry in sorted(entries, key=priority):
            key = (entry.token, id(value))
            if key in active:
                continue
            active.add(key)
            try:
                try:
                    if entry.type_selector is not None:
                        matches = entry.type_selector is value_type
                        if not matches and entry.include_subclasses:
                            matches = any(base is entry.type_selector for base in mro)
                            if not matches:
                                matches = issubclass(value_type, entry.type_selector)
                    else:
                        matches = entry.selector(value)
                        if type(matches) is not bool:
                            raise TypeError("A variable predicate must return bool")
                except BaseException:
                    log.swallow_exception(
                        "Error in custom variable {0} selector.", self._kind
                    )
                    continue
                if matches:
                    try:
                        return invoke(entry.callback)
                    except BaseException:
                        log.swallow_exception(
                            "Error in custom variable {0}.", self._kind
                        )
                        return None
            finally:
                active.remove(key)
        return None


formatters = _Registry[VariableFormatter]("formatter")
inspectors = _Registry[VariableInspector]("inspector")
