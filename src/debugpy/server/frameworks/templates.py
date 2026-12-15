# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Session-local executable locations observed by template integrations."""

from __future__ import annotations

from collections.abc import Iterable
from threading import Lock
from typing import Generic, TypeVar
from weakref import ref

from debugpy.common.messaging import JsonMessageChannel
from debugpy.common.typing import override
from debugpy.server.tracing import Breakpoint, Source


class _IdentityRef(ref):
    def __init__(self, key, callback=None):
        super().__init__(key, callback)
        self._id = id(key)

    @override
    def __hash__(self) -> int:
        return self._id

    @override
    def __eq__(self, other: object) -> bool:
        if self is other:
            return True
        key = self()
        return isinstance(other, _IdentityRef) and key is not None and key is other()

    @override
    def __ne__(self, other: object) -> bool:
        return not self == other


_Value = TypeVar("_Value")


class WeakIdentityDictionary(Generic[_Value]):
    """Weak cache that never invokes a key's custom equality or hashing."""

    def __init__(self):
        self._data: dict[ref, _Value] = {}
        self_ref = ref(self)

        def remove(reference):
            cache = self_ref()
            if cache is not None:
                # A single dict operation is safe even during GC under _cvar.
                # Dead identity refs cannot match a new key with a reused ID.
                cache._data.pop(reference, None)

        self._remove = remove

    def __getitem__(self, key: object) -> _Value:
        return self._data[_IdentityRef(key)]

    def __setitem__(self, key: object, value: _Value) -> None:
        self._data[_IdentityRef(key, self._remove)] = value

    def get(self, key: object) -> _Value | None:
        return self._data.get(_IdentityRef(key))

    def __contains__(self, key: object) -> bool:
        return _IdentityRef(key) in self._data

    def __len__(self) -> int:
        return len(self._data)

    def clear(self) -> None:
        self._data.clear()


class TemplateLines(frozenset[int]):
    """Observed locations, with negative evidence only for a complete template."""

    __slots__ = ("_complete",)

    def __new__(cls, lines: Iterable[int], *, complete: bool = True):
        result = super().__new__(cls, lines)
        result._complete = complete
        return result

    @property
    def complete(self) -> bool:
        return self._complete


class TemplateLocations:
    def __init__(self, channel: JsonMessageChannel):
        self._channel = channel
        self._lines: dict[Source, TemplateLines] = {}
        self._generations: dict[Source, int] = {}
        self._generation_lock = Lock()
        self._next_generation = 0
        self._closed = False

    @property
    def active(self) -> bool:
        with Breakpoint.changing():
            return not self._closed

    def get(self, source: Source) -> TemplateLines | None:
        """Incomplete sets verify known lines without rejecting unseen lines."""
        with Breakpoint.changing():
            return self._lines.get(source)

    def next_generation(self) -> int:
        # Never acquire _cvar or the breakpoint change lock while holding this
        # lock: compilation can be observed inside a breakpoint expression.
        with self._generation_lock:
            self._next_generation += 1
            return self._next_generation

    def record(
        self,
        source: Source,
        executable_lines: Iterable[int],
        *,
        generation: int | None = None,
        complete: bool = True,
    ) -> bool:
        """Record full or partial evidence, returning whether it was admitted."""
        # Anonymous templates cannot bind breakpoints. Keep their locations
        # with their weakly owned framework bindings, not in this path catalogue.
        if source.template_id is not None:
            return False
        lines = TemplateLines(executable_lines, complete=complete)
        if generation is None:
            generation = self.next_generation() if complete else 0
        with Breakpoint.changing():
            if self._closed:
                return False
            if not complete and generation != 0:
                raise ValueError("Incomplete template observations require generation zero.")
            previous_generation = self._generations.get(source, -1)
            previous = self._lines.get(source)
            if generation < previous_generation:
                return False
            if previous is not None:
                if previous.complete and (not complete or generation == previous_generation):
                    return False
                if not complete and generation == previous_generation:
                    lines = TemplateLines(previous | lines, complete=False)
                if (
                    generation == previous_generation
                    and previous.complete == complete
                    and previous == lines
                ):
                    # Unchanged partial evidence still admits new runtime proofs.
                    return True
            self._generations[source] = generation
            self._lines[source] = lines
            Breakpoint.verify_templates(source, self._channel, lines)
            return True

    def confirm(
        self, source: Source, line: int, *, generation: int, complete: bool = True
    ) -> None:
        """Add a runtime-proven location without upgrading incomplete evidence."""
        with Breakpoint.changing():
            if self._closed:
                return
            if not complete and generation != 0:
                raise ValueError("Incomplete template observations require generation zero.")
            if not complete and generation == 0 and source not in self._generations:
                self.record(source, {line}, generation=0, complete=False)
                return
            if self._generations.get(source) != generation:
                return
            lines = self._lines[source]
            if (not complete and lines.complete) or line in lines:
                return
            lines = TemplateLines(lines | {line}, complete=lines.complete)
            self._lines[source] = lines
            Breakpoint.verify_templates(source, self._channel, lines)

    def close(self) -> None:
        # Old framework callbacks must stay inert even if the channel is reused.
        with Breakpoint.changing():
            self._closed = True
            self._lines.clear()
            self._generations.clear()

    def reset_for_fork(self) -> None:
        """Replace inherited generation synchronization in the fork child."""
        self._generation_lock = Lock()
