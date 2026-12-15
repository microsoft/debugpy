# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Session-local watches on Python local and module-global bindings."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from types import CodeType, FrameType
from typing import Literal, NamedTuple
from weakref import ReferenceType, ref

from debugpy.server import new_dap_id
from debugpy.server.tracing import pycompat
from debugpy.server.tracing._state import _GENERATOR_AND_COROUTINE_FLAGS
from debugpy.server.tracing.breakpoints import Condition, HitCondition


UNAVAILABLE = "Data breakpoints require sys.monitoring on a supported CPython version."
DataBreakpointScope = Literal["local", "global"]


@dataclass(eq=False)
class DataBreakpoint:
    id: int
    data_id: str
    condition: Condition | None
    hit_condition: HitCondition | None
    hit_count: int = 0

    @classmethod
    def prepare(cls, data_id: str, condition: str, hit_condition: str) -> DataBreakpoint:
        id = new_dap_id()
        return cls(
            id,
            data_id,
            Condition(id, condition) if condition else None,
            HitCondition(id, hit_condition) if hit_condition else None,
        )

    def options(self) -> tuple[str | None, str | None]:
        return (
            self.condition.expression if self.condition else None,
            self.hit_condition.hit_condition if self.hit_condition else None,
        )

    def count_hit(self) -> bool:
        self.hit_count += 1
        return self.hit_condition is None or self.hit_condition.test(self.hit_count)


def unverified(message: str) -> dict[str, object]:
    return {"verified": False, "message": message}


class Discovery(NamedTuple):
    kind: DataBreakpointScope
    frame_id: int
    thread_id: int
    stop_token: object
    name: str
    offsets: frozenset[int] = frozenset()
    globals_id: int | None = None


class BoundLocal(NamedTuple):
    frame: FrameType
    thread_id: int
    name: str
    offsets: frozenset[int]


class BoundGlobal(NamedTuple):
    globals_dict: dict[str, object]
    name: str


class _GlobalStores(NamedTuple):
    names: frozenset[str]
    by_offset: dict[int, tuple[str, bool]]


_EMPTY_GLOBAL_STORES = _GlobalStores(frozenset(), {})


class _Index(NamedTuple):
    live_codes: frozenset[int]
    stores: dict[int, frozenset[int]]
    targets_by_frame: dict[int, tuple[str, ...]]
    global_names: frozenset[str]
    globals_by_key: dict[tuple[int, str], tuple[str, ...]]


class DataBreakpoints:
    """Mutations are made under _cvar; the callback index is replaced, not mutated."""

    def __init__(self, *, on_index_changed: Callable[[], None] | None = None) -> None:
        self._on_index_changed = on_index_changed
        self._discoveries: dict[str, Discovery] = {}
        self._bound: dict[str, BoundLocal | BoundGlobal] = {}
        self._active: dict[str, DataBreakpoint] = {}
        self._index = _Index(frozenset(), {}, {}, frozenset(), {})
        self._global_watch_token = object()
        self._decoded: dict[
            int, tuple[ReferenceType[CodeType], dict[str, frozenset[int]]]
        ] = {}
        self._decoded_global: dict[
            int, tuple[ReferenceType[CodeType], _GlobalStores]
        ] = {}

    @property
    def global_watch_token(self) -> object:
        return self._global_watch_token

    @staticmethod
    def target_kind(data_id: str) -> DataBreakpointScope:
        return "global" if data_id.startswith("py-global:") else "local"

    def discover(
        self,
        frame: FrameType,
        frame_id: int,
        thread_id: int,
        stop_token: object,
        name: str,
        *,
        scope: DataBreakpointScope | None = None,
    ) -> str:
        code = frame.f_code
        is_module_frame = frame.f_locals is frame.f_globals and not (
            code.co_flags & inspect.CO_OPTIMIZED
        )
        if scope == "global":
            return self._discover_global(frame, frame_id, thread_id, stop_token, name)
        if scope == "local":
            if is_module_frame:
                return self._discover_global(
                    frame, frame_id, thread_id, stop_token, name
                )
            return self._discover_local(frame, frame_id, thread_id, stop_token, name)
        if is_module_frame:
            return self._discover_global(frame, frame_id, thread_id, stop_token, name)
        if (
            name in code.co_varnames
            or name in code.co_cellvars
            or name in code.co_freevars
            or (
                not code.co_flags & inspect.CO_OPTIMIZED
                and name.isidentifier()
                and (
                    name in frame.f_locals
                    or any(
                        store_name == name and is_name_store
                        for store_name, is_name_store in self._global_stores(
                            code
                        ).by_offset.values()
                    )
                )
            )
        ):
            return self._discover_local(frame, frame_id, thread_id, stop_token, name)
        if (
            name.isidentifier()
            and isinstance(frame.f_globals, dict)
            and name in frame.f_globals
        ):
            return self._discover_global(frame, frame_id, thread_id, stop_token, name)
        if (
            not code.co_flags & inspect.CO_OPTIMIZED
            or code.co_flags & _GENERATOR_AND_COROUTINE_FLAGS
        ):
            raise ValueError(
                "Only locals in ordinary Python function calls or module globals can be watched."
            )
        raise ValueError(
            "Only a bare local or module-global variable name can be watched."
        )

    def _discover_local(
        self,
        frame: FrameType,
        frame_id: int,
        thread_id: int,
        stop_token: object,
        name: str,
    ) -> str:
        code = frame.f_code
        if (
            not code.co_flags & inspect.CO_OPTIMIZED
            or code.co_flags & _GENERATOR_AND_COROUTINE_FLAGS
        ):
            raise ValueError(
                "Only locals in ordinary Python function calls can be watched."
            )
        if not name.isidentifier() or name not in code.co_varnames:
            raise ValueError("Only a bare local variable name can be watched.")
        for data_id, target in self._bound.items():
            if (
                isinstance(target, BoundLocal)
                and target.frame is frame
                and target.name == name
            ):
                return data_id
        for data_id, target in self._discoveries.items():
            if (
                target.kind == "local"
                and target.frame_id == frame_id
                and target.stop_token is stop_token
                and target.name == name
            ):
                return data_id

        key = id(code)
        cached = self._decoded.get(key)
        if cached is None or cached[0]() is not code:
            if len(self._decoded) >= 1024:
                self._decoded.clear()
            cached = ref(code), pycompat.fast_local_store_offsets(code)
            self._decoded[key] = cached
        stores = cached[1].get(name)
        if not stores:
            raise ValueError("No supported assignment instructions for this local variable.")
        data_id = f"py-local:{new_dap_id()}"
        self._discoveries[data_id] = Discovery(
            "local", frame_id, thread_id, stop_token, name, stores
        )
        return data_id

    def _discover_global(
        self,
        frame: FrameType,
        frame_id: int,
        thread_id: int,
        stop_token: object,
        name: str,
    ) -> str:
        if not name.isidentifier():
            raise ValueError("Only a bare global variable name can be watched.")
        globals_dict = frame.f_globals
        if not isinstance(globals_dict, dict) or name not in globals_dict:
            raise ValueError("Only an existing module-global variable can be watched.")
        for data_id, target in self._bound.items():
            if (
                isinstance(target, BoundGlobal)
                and target.globals_dict is globals_dict
                and target.name == name
            ):
                return data_id
        globals_id = id(globals_dict)
        for data_id, target in self._discoveries.items():
            if (
                target.kind == "global"
                and target.thread_id == thread_id
                and target.stop_token is stop_token
                and target.globals_id == globals_id
                and target.name == name
            ):
                return data_id

        data_id = f"py-global:{new_dap_id()}"
        self._discoveries[data_id] = Discovery(
            "global",
            frame_id,
            thread_id,
            stop_token,
            name,
            globals_id=globals_id,
        )
        return data_id

    def replace(
        self, requests: Iterable[DataBreakpoint | str], resolve: Callable[[Discovery], FrameType | None],
    ) -> tuple[list[dict[str, object]], tuple[CodeType, ...]]:
        replacement: dict[str, DataBreakpoint] = {}
        results: list[dict[str, object]] = []
        for bp in requests:
            if isinstance(bp, str):
                results.append(unverified(bp))
                continue
            data_id = bp.data_id
            if data_id in replacement:
                results.append(
                    unverified("This variable is already watched in the request.")
                )
                continue
            if data_id not in self._bound:
                discovery = self._discoveries.get(data_id)
                frame = resolve(discovery) if discovery is not None else None
                if discovery is None or frame is None:
                    results.append(unverified("Unknown or expired dataId."))
                    continue
                if discovery.kind == "local":
                    self._bound[data_id] = BoundLocal(
                        frame,
                        discovery.thread_id,
                        discovery.name,
                        discovery.offsets,
                    )
                else:
                    self._bound[data_id] = BoundGlobal(frame.f_globals, discovery.name)
                del self._discoveries[data_id]

            existing = self._active.get(data_id)
            if existing is not None and existing.options() == bp.options():
                bp = existing
            replacement[data_id] = bp
            results.append({"id": bp.id, "verified": True})

        changed = {}
        for data_id in self._active.keys() ^ replacement.keys():
            target = self._bound[data_id]
            if isinstance(target, BoundLocal):
                code = target.frame.f_code
                changed[id(code)] = code
        self._active = replacement
        self._reindex()
        return results, tuple(changed.values())

    def _reindex(self) -> None:
        stores: dict[int, set[int]] = {}
        frames: dict[int, list[str]] = {}
        live_codes: set[int] = set()
        global_names: set[str] = set()
        globals_by_key: dict[tuple[int, str], list[str]] = {}
        for data_id, target in self._bound.items():
            if isinstance(target, BoundLocal):
                live_codes.add(id(target.frame.f_code))
                frames.setdefault(id(target.frame), []).append(data_id)
                if data_id in self._active:
                    stores.setdefault(id(target.frame.f_code), set()).update(
                        target.offsets
                    )
            elif data_id in self._active:
                global_names.add(target.name)
                globals_by_key.setdefault(
                    (id(target.globals_dict), target.name), []
                ).append(data_id)
        previous_global_names = self._index.global_names
        self._index = _Index(
            frozenset(live_codes),
            {code: frozenset(offsets) for code, offsets in stores.items()},
            {frame: tuple(ids) for frame, ids in frames.items()},
            frozenset(global_names),
            {key: tuple(ids) for key, ids in globals_by_key.items()},
        )
        if self._index.global_names != previous_global_names:
            self._global_watch_token = object()
        if self._on_index_changed is not None:
            self._on_index_changed()

    def _global_stores(self, code: CodeType) -> _GlobalStores:
        cache = self._decoded_global
        key = id(code)
        cached = cache.get(key)
        if cached is not None and cached[0]() is code:
            return cached[1]
        by_offset = pycompat.global_store_offsets(code)
        info = (
            _GlobalStores(
                frozenset(name for name, _ in by_offset.values()),
                by_offset,
            )
            if by_offset
            else _EMPTY_GLOBAL_STORES
        )
        if len(cache) >= 8192:
            # Replace the cache dictionary instead of clearing in place so
            # concurrent lock-free readers never race with clear().
            cache = {}
            self._decoded_global = cache
        cache[key] = (ref(code), info)
        return info

    def active_global_names(self) -> frozenset[str]:
        return self._index.global_names

    def has_active_globals(self) -> bool:
        return bool(self._index.global_names)

    def has_live_targets(self) -> bool:
        return bool(self._index.live_codes)

    def tracks(self, code: CodeType) -> bool:
        return id(code) in self._index.live_codes

    def watches_global_names(self, code: CodeType, names: frozenset[str]) -> bool:
        if not names:
            return False
        co_names = code.co_names
        if not co_names or names.isdisjoint(co_names):
            return False
        return not names.isdisjoint(self._global_stores(code).names)

    def watches_in_index(self, code: CodeType, index: _Index) -> bool:
        if index.stores and id(code) in index.stores:
            return True
        if not index.global_names:
            return False
        return self.watches_global_names(code, index.global_names)

    def watches(self, code: CodeType) -> bool:
        return self.watches_in_index(code, self._index)

    def is_store(self, code: CodeType, offset: int) -> bool:
        index = self._index
        if offset in index.stores.get(id(code), ()):
            return True
        global_names = index.global_names
        if not global_names:
            return False
        cached = self._decoded_global.get(id(code))
        if cached is not None and cached[0]() is code:
            store = cached[1].by_offset.get(offset)
            return store is not None and store[0] in global_names
        co_names = code.co_names
        if not co_names or global_names.isdisjoint(co_names):
            return False
        store = self._global_stores(code).by_offset.get(offset)
        return store is not None and store[0] in global_names

    def tracks_frame(self, frame: FrameType) -> bool:
        return id(frame) in self._index.targets_by_frame

    def may_match(self, frame: FrameType, offset: int) -> bool:
        index = self._index
        if id(frame) in index.targets_by_frame and offset in index.stores.get(
            id(frame.f_code), ()
        ):
            return True
        global_names = index.global_names
        if not global_names:
            return False
        code = frame.f_code
        co_names = code.co_names
        if not co_names or global_names.isdisjoint(co_names):
            return False
        store = self._global_stores(code).by_offset.get(offset)
        if store is None:
            return False
        name, is_name_store = store
        if name not in global_names:
            return False
        namespace = frame.f_locals if is_name_store else frame.f_globals
        return (id(namespace), name) in index.globals_by_key

    def matching(self, frame: FrameType, offset: int) -> tuple[DataBreakpoint, ...]:
        index = self._index
        matched: list[DataBreakpoint] = []
        for data_id in index.targets_by_frame.get(id(frame), ()):
            bp = self._active.get(data_id)
            if bp is None:
                continue
            target = self._bound[data_id]
            if (
                isinstance(target, BoundLocal)
                and target.frame is frame
                and offset in target.offsets
            ):
                matched.append(bp)
        global_names = index.global_names
        if global_names:
            code = frame.f_code
            co_names = code.co_names
            if co_names and not global_names.isdisjoint(co_names):
                store = self._global_stores(code).by_offset.get(offset)
                if store is not None:
                    name, is_name_store = store
                    if name in global_names:
                        namespace = frame.f_locals if is_name_store else frame.f_globals
                        for data_id in index.globals_by_key.get(
                            (id(namespace), name), ()
                        ):
                            bp = self._active.get(data_id)
                            if bp is None:
                                continue
                            target = self._bound[data_id]
                            if (
                                isinstance(target, BoundGlobal)
                                and target.globals_dict is namespace
                            ):
                                matched.append(bp)
        return tuple(matched)

    def is_active(self, bp: DataBreakpoint) -> bool:
        return self._active.get(bp.data_id) is bp

    def forget_discoveries(self, thread_id: int) -> None:
        if self._discoveries:
            self._discoveries = {
                key: value for key, value in self._discoveries.items() if value.thread_id != thread_id
            }

    def retire_frame(
        self, frame: FrameType
    ) -> tuple[list[BoundLocal], list[DataBreakpoint]]:
        return self._retire_locals(self._index.targets_by_frame.get(id(frame), ()))

    def retire_thread(self, thread_id: int) -> list[BoundLocal]:
        return self._retire_locals(
            [
                key
                for key, target in self._bound.items()
                if isinstance(target, BoundLocal) and target.thread_id == thread_id
            ]
        )[0]

    def _retire_locals(
        self, data_ids: Sequence[str]
    ) -> tuple[list[BoundLocal], list[DataBreakpoint]]:
        retired: list[BoundLocal] = []
        expired: list[DataBreakpoint] = []
        for key in data_ids:
            target = self._bound.pop(key)
            assert isinstance(target, BoundLocal)
            retired.append(target)
            if (bp := self._active.pop(key, None)) is not None:
                expired.append(bp)
        if retired:
            self._reindex()
        return retired, expired

    def clear(self) -> list[BoundLocal | BoundGlobal]:
        retired = list(self._bound.values())
        self._discoveries.clear()
        self._bound.clear()
        self._active.clear()
        self._decoded.clear()
        self._decoded_global = {}
        if self._index.global_names:
            self._global_watch_token = object()
        self._index = _Index(frozenset(), {}, {}, frozenset(), {})
        if self._on_index_changed is not None:
            self._on_index_changed()
        return retired
