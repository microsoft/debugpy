# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""
DAP entities related to expression evaluation and inspection of variables and scopes.

Classes here are mostly wrappers around the actual object inspection logic implemented
in debugpy.server.inspect which adapts it to DAP, allowing debugpy.server.inspect to be
unit-tested in isolation.
"""

from __future__ import annotations

import itertools
from itertools import islice
import threading
from collections.abc import Iterable, Mapping
from types import CodeType
from typing import ClassVar, Optional
from weakref import WeakKeyDictionary

from debugpy import server
from debugpy.common import log
from debugpy.common.configuration import DictKeyOrder
from debugpy.common.typing import override
from debugpy.server.inspect import ValueFormat
from debugpy.server.errors import DebugpyServerError
from debugpy.server.inspect.children import (
    ChildObject,
    CustomInspector,
    IterableInspector,
    MappingInspector,
    NumpyInspector,
    ObjectInspector,
    PrimitiveInspector,
    StrInspector,
    inspect_children,
    is_tensor_like,
    split_prioritized_tensor_children,
    tensor_metadata_priority_index,
)
from debugpy.server.inspect.pandas import PandasInspector
from debugpy.server.inspect.registry import inspectors as custom_inspectors
from debugpy.server.inspect.repr import formatted_repr

StackFrame = "debugpy.server.tracing.StackFrame"
VariableFilter = "Set[Literal['named', 'indexed']]"


_lock = threading.RLock()
_EXACT_PRIMITIVE_TYPES = frozenset({int, float, bool, type(None), complex, str, bytes})
_EXACT_LEAF_VALUE_CLASSES: tuple[type, ...] = ()
_code_end_lines: WeakKeyDictionary[CodeType, int | None] = WeakKeyDictionary()


def _get_code_end_line(code: CodeType) -> int | None:
    try:
        return _code_end_lines[code]
    except KeyError:
        pass
    import dis

    max_line: int | None = None
    for _, lineno in dis.findlinestarts(code):
        if lineno is not None and (max_line is None or lineno > max_line):
            max_line = lineno
    _code_end_lines[code] = max_line
    return max_line


class VariableContainer:
    frame: StackFrame
    id: int
    _frame_key: int | None = None

    _last_id: ClassVar[int] = 0
    _all: ClassVar[dict[int, "VariableContainer"]] = {}
    _index_owner: ClassVar[dict[int, "VariableContainer"] | None] = None
    _by_frame: ClassVar[dict[int, set[int]]] = {}
    _indexed_count: ClassVar[int] = 0

    def __init__(self, frame: StackFrame, *, register: bool = True):
        self.frame = frame
        if not register:
            self.id = 0
            return
        with _lock:
            cls = VariableContainer
            cls._sync_index()
            cls._last_id += 1
            self.id = cls._last_id
            cls._all[self.id] = self
            cls._index_add(self)

    @classmethod
    def _index_add(cls, var: "VariableContainer") -> None:
        registry = VariableContainer
        frame_key = id(var.frame)
        var._frame_key = frame_key
        var_ids = registry._by_frame.get(frame_key)
        if var_ids is None:
            var_ids = set()
            registry._by_frame[frame_key] = var_ids
        if var.id not in var_ids:
            var_ids.add(var.id)
            registry._indexed_count += 1

    @classmethod
    def _sync_index(cls) -> None:
        registry = VariableContainer
        if (
            registry._index_owner is registry._all
            and len(registry._all) == registry._indexed_count
        ):
            return
        registry._index_owner = registry._all
        registry._by_frame = {}
        registry._indexed_count = 0
        for var in registry._all.values():
            registry._index_add(var)

    def __getstate__(self) -> dict[str, object]:
        return {"variablesReference": self.id}

    def __repr__(self):
        return f"{type(self).__name__}({self.id})"

    @classmethod
    def get(cls, id: int) -> "VariableContainer" | None:
        """Look up a container of any type in the shared registry."""
        with _lock:
            return cls._all.get(id)

    def variables(
        self,
        filter: VariableFilter,
        name_format: ValueFormat,
        value_format: ValueFormat,
        start: int = 0,
        count: Optional[int] = None,
    ) -> Iterable["Variable"]:
        raise NotImplementedError

    def set_variable(self, name: str, value_expr: str, format: ValueFormat) -> "Value":
        raise NotImplementedError

    @classmethod
    def invalidate(self, *frames: StackFrame) -> list["VariableContainer"]:
        """Retire handles while retaining their values for the caller to release."""
        if not frames:
            return []
        with _lock:
            registry = VariableContainer
            registry._sync_index()
            retired: list[VariableContainer] = []
            for frame in frames:
                frame_key = id(frame)
                var_ids = registry._by_frame.get(frame_key)
                if not var_ids:
                    continue
                for var_id in tuple(var_ids):
                    var = registry._all.get(var_id)
                    if var is None:
                        var_ids.discard(var_id)
                        registry._indexed_count -= 1
                    elif var.frame is frame:
                        retired.append(registry._all.pop(var_id))
                        var_ids.discard(var_id)
                        registry._indexed_count -= 1
                if not var_ids:
                    registry._by_frame.pop(frame_key, None)
            return retired


class Value(VariableContainer):
    value: object
    format: ValueFormat
    evaluate_name: str | None
    presentation_hint: dict[str, object] | None

    def __init__(
        self,
        frame: StackFrame,
        value: object,
        format: ValueFormat,
        evaluate_name: str | None = None,
        presentation_hint: dict[str, object] | None = None,
        dict_key_order: DictKeyOrder | None = None,
        prioritize_tensor_metadata: bool | None = None,
        show_length: bool | None = None,
    ):
        is_exact_leaf = (
            type(self) in _EXACT_LEAF_VALUE_CLASSES
            and type(value) in _EXACT_PRIMITIVE_TYPES
            and not custom_inspectors.has_entries
        )
        super().__init__(frame, register=not is_exact_leaf)
        self.value = value
        self.format = format
        self.evaluate_name = evaluate_name
        self.presentation_hint = presentation_hint
        self._dict_key_order_override: DictKeyOrder | None = dict_key_order
        self._prioritize_tensor_metadata_override: bool | None = (
            prioritize_tensor_metadata
        )
        self._show_length_override: bool | None = show_length
        self._mapping_keys_cache: tuple[DictKeyOrder, tuple[object, ...]] | None = None
        self._mapping_name_format: ValueFormat | None = None

    def _dict_key_order(self) -> DictKeyOrder:
        if self._dict_key_order_override is not None:
            return self._dict_key_order_override
        adapter = server.adapter()
        if adapter is not None:
            return getattr(adapter, "_dict_key_order", "insertion")
        return "insertion"

    def _prioritize_tensor_metadata(self) -> bool:
        if self._prioritize_tensor_metadata_override is not None:
            return self._prioritize_tensor_metadata_override
        adapter = server.adapter()
        if adapter is not None:
            return bool(getattr(adapter, "_prioritize_tensor_metadata", False))
        return False

    def _show_length(self) -> bool:
        if self._show_length_override is not None:
            return self._show_length_override
        from debugpy.server import api

        return bool(api.variable_presentation().get("showLength", True))

    @staticmethod
    def _uses_member_grouping(
        inspector: ObjectInspector, presentation: Mapping[str, object]
    ) -> bool:
        return not isinstance(inspector, (PandasInspector, PrimitiveInspector)) and (
            presentation.get("special") == "group"
            or presentation.get("function") == "group"
        )

    @staticmethod
    def _visible_named_members(
        inspector: ObjectInspector, presentation: Mapping[str, object]
    ) -> Iterable[tuple[ChildObject, str, bool]]:
        for child, category in inspector.all_named_children():
            mode = presentation.get(category, "inline")
            if mode != "hide":
                yield child, category, mode == "group"

    def _inspector(
        self,
        *,
        dict_key_order: DictKeyOrder = "insertion",
        ordered_keys: tuple[object, ...] | None = None,
    ) -> ObjectInspector:
        return inspect_children(
            self.value,
            dict_key_order=dict_key_order,
            ordered_keys=ordered_keys,
            show_length=self._show_length(),
        )

    @override
    def __getstate__(self) -> dict[str, object]:
        return self._get_value_state()

    def _get_value_state(self, text: str | None = None) -> dict[str, object]:
        value = self.value
        value_type = type(value)
        if value_type in _EXACT_PRIMITIVE_TYPES and not custom_inspectors.has_entries:
            state: dict[str, object] = {
                "variablesReference": 0,
                "type": value_type.__name__,
                "value": formatted_repr(value, self.format) if text is None else text,
            }
            if self.evaluate_name is not None:
                state["evaluateName"] = self.evaluate_name
            hint = self.presentation_hint
            if hint is None and value_type is str:
                hint = {"attributes": ["rawString"]}
            if hint is not None:
                state["presentationHint"] = hint
        else:
            from debugpy.server import api

            inspector = self._inspector()
            presentation = api.variable_presentation()
            if not self._show_length() and self._uses_member_grouping(
                inspector, presentation
            ):
                # Count the named page slots: inline members and one per visible group.
                named_count = 0
                grouped = set()
                for _, category, group in self._visible_named_members(
                    inspector, presentation
                ):
                    if group and category in ("special", "function"):
                        grouped.add(category)
                    else:
                        named_count += 1
                named_count += len(grouped)
            else:
                named_count = inspector.named_children_count()
            indexed_count = inspector.indexed_children_count()

            # If there are no children, don't return a variablesReference - the value
            # is not expandable. This is the case for primitives like int, float, bool.
            if named_count == 0 and indexed_count == 0:
                state = {"variablesReference": 0}
            else:
                if self.id == 0:
                    with _lock:
                        cls = VariableContainer
                        cls._sync_index()
                        cls._last_id += 1
                        self.id = cls._last_id
                        cls._all[self.id] = self
                        cls._index_add(self)
                state = super().__getstate__()
                state["namedVariables"] = named_count
                state["indexedVariables"] = indexed_count

            state.update(
                {
                    "type": self.typename,
                    "value": formatted_repr(value, self.format)
                    if text is None
                    else text,
                }
            )
            if self.evaluate_name is not None:
                state["evaluateName"] = self.evaluate_name

            # Compute presentation hint
            hint = self.presentation_hint
            if hint is None:
                # isinstance() consults value.__class__, which can raise for objects with
                # a misbehaving __getattribute__ (see microsoft/debugpy#1832).
                try:
                    is_str = isinstance(value, str)
                except BaseException:
                    is_str = False
                if is_str:
                    # Strings get rawString attribute to indicate they should be displayed as-is
                    hint = {"attributes": ["rawString"]}
            if hint is not None:
                state["presentationHint"] = hint

        adapter = server.adapter()
        if adapter is not None and getattr(adapter, "_memory", None) is not None:
            reference = adapter.memory_reference(self.frame, value)
            if reference is not None:
                state["memoryReference"] = reference
        return state

    @property
    def typename(self) -> str:
        try:
            return type(self.value).__name__
        except BaseException:
            return ""

    @override
    def variables(
        self,
        filter: VariableFilter,
        name_format: ValueFormat,
        value_format: ValueFormat,
        start: int = 0,
        count: Optional[int] = None,
    ) -> Iterable["Variable"]:
        """Compute and yield child variables with optional grouping support."""
        from debugpy.server import api
        
        stop = None if count is None else start + count
        log.info(
            "Computing {0} children of {1!r} in range({2}, {3}).",
            filter,
            self,
            start,
            stop,
        )

        dict_key_order = self._dict_key_order()
        cached_keys: tuple[object, ...] | None = None
        if (
            self._mapping_keys_cache is not None
            and self._mapping_keys_cache[0] == dict_key_order
        ):
            cached_keys = self._mapping_keys_cache[1]
        inspector = self._inspector(
            dict_key_order=dict_key_order, ordered_keys=cached_keys
        )
        if isinstance(inspector, MappingInspector) and "indexed" in filter:
            self._mapping_name_format = name_format

        def make_variable(child: ChildObject | range) -> Variable:
            if isinstance(child, range):
                return IndexedVariablesGroup(
                    self.frame,
                    self.value,
                    child.start,
                    child.stop,
                    value_format,
                    evaluate_name=self.evaluate_name,
                    show_length=self._show_length_override,
                )
            display_name = child.display_name(name_format)
            if self.evaluate_name is not None:
                evaluate_name = child.expr(self.evaluate_name)
            else:
                evaluate_name = None
            return Variable(
                self.frame,
                display_name,
                child.value,
                value_format,
                evaluate_name=evaluate_name,
                presentation_hint=child.presentation_hint(),
                dict_key_order=self._dict_key_order_override,
                prioritize_tensor_metadata=self._prioritize_tensor_metadata_override,
                show_length=self._show_length_override,
            )

        prioritize_tensor = (
            self._prioritize_tensor_metadata()
            and not isinstance(
                inspector,
                (
                    CustomInspector,
                    PandasInspector,
                    MappingInspector,
                    PrimitiveInspector,
                    StrInspector,
                ),
            )
            and is_tensor_like(self.value)
        )

        def indexed_children() -> Iterable[ChildObject | range]:
            if isinstance(inspector, NumpyInspector):
                # The whole NumPy range occupies one slot in the variables page.
                array_len = inspector.indexed_children_count()
                if array_len > 0:
                    yield range(array_len)
            else:
                yield from inspector.indexed_children()

        # Check if variable presentation grouping is enabled
        var_presentation = api.variable_presentation()

        if "named" not in filter or not self._uses_member_grouping(
            inspector, var_presentation
        ):
            # Simple path: no grouping, just return children as-is
            # Indexed children first (the actual data), then named children (like len())
            children: Iterable[ChildObject | range]
            if isinstance(inspector, MappingInspector):
                if (
                    "indexed" in filter
                    and dict_key_order == "sorted"
                    and cached_keys is None
                ):
                    self._mapping_keys_cache = (
                        dict_key_order,
                        inspector.ordered_keys(),
                    )
                children = inspector.children_page(
                    "indexed" in filter, "named" in filter, start, stop
                )
                for child in children:
                    yield make_variable(child)
                return
            if isinstance(inspector, PandasInspector):
                children = inspector.children_page(
                    "indexed" in filter, "named" in filter, start, stop
                )
                for child in children:
                    yield make_variable(child)
                return
            if prioritize_tensor and "named" in filter:
                prioritized_children, remaining_children = (
                    split_prioritized_tensor_children(inspector.named_children())
                )
                children = itertools.chain(
                    prioritized_children,
                    indexed_children() if "indexed" in filter else (),
                    remaining_children,
                )
            else:
                children = itertools.chain(
                    indexed_children() if "indexed" in filter else (),
                    inspector.named_children() if "named" in filter else (),
                )
            for child in itertools.islice(children, start, stop):
                yield make_variable(child)
            return

        # Grouping path: collect named children into groups based on category
        prioritized_vars: list[tuple[int, Variable]] = []
        special_vars = []  # dunder attributes
        function_vars = []  # callable attributes
        regular_named = []  # normal attributes and synthetic len()

        for child, category, group in self._visible_named_members(
            inspector, var_presentation
        ):
            var = make_variable(child)
            if prioritize_tensor and category == "regular":
                priority = tensor_metadata_priority_index(child.name)
                if priority is not None:
                    prioritized_vars.append((priority, var))
                    continue
            if group:
                if category == "special":
                    special_vars.append(var)
                elif category == "function":
                    function_vars.append(var)
                else:
                    regular_named.append(var)
            else:  # inline
                regular_named.append(var)

        if self._show_length() and not isinstance(inspector, CustomInspector):
            # Add synthetic len() child
            try:
                from debugpy.server.inspect.children import LenChildObject

                regular_named.append(make_variable(LenChildObject(self.value)))
            except BaseException:
                pass

        # Build prefix (prioritized tensor metadata, then grouped containers),
        # then indexed children, then regular named vars.
        prefix: list[Variable] = []
        if prioritized_vars:
            prioritized_vars.sort(key=lambda item: item[0])
            prefix.extend(var for _, var in prioritized_vars)
        if special_vars:
            special_vars.sort(key=lambda v: v.name)
            prefix.append(
                SpecialVariablesContainer(
                    self, "special variables", special_vars, value_format
                )
            )
        if function_vars:
            function_vars.sort(key=lambda v: v.name)
            prefix.append(
                SpecialVariablesContainer(
                    self, "function variables", function_vars, value_format
                )
            )

        page_start = max(0, start)
        page_stop = stop
        if page_stop is not None and page_stop <= page_start:
            return
        yield from prefix[page_start:page_stop]
        page_start = max(0, page_start - len(prefix))
        page_stop = None if page_stop is None else max(0, page_stop - len(prefix))
        if page_stop is not None and page_stop <= page_start:
            return

        if "indexed" in filter:
            if isinstance(inspector, MappingInspector) and dict_key_order == "sorted":
                keys = inspector.ordered_keys()
                if cached_keys is None:
                    self._mapping_keys_cache = (dict_key_order, keys)
                for child in inspector.indexed_children(page_start, page_stop):
                    yield make_variable(child)
                indexed_count = len(keys)
                page_start = max(0, page_start - indexed_count)
                page_stop = (
                    None if page_stop is None else max(0, page_stop - indexed_count)
                )
            else:
                remaining = itertools.chain(indexed_children(), regular_named)
                for entry in itertools.islice(remaining, page_start, page_stop):
                    yield entry if isinstance(entry, Variable) else make_variable(entry)
                return

        if page_stop is not None and page_stop <= page_start:
            return
        yield from regular_named[page_start:page_stop]

    @override
    def set_variable(self, name: str, value_expr: str, format: ValueFormat) -> "Value":
        inspector = self._inspector()
        if isinstance(inspector, CustomInspector):
            raise DebugpyServerError("Custom variable inspection children are read-only.")
        if isinstance(inspector, PandasInspector):
            raise DebugpyServerError(
                "Pandas inspection children are read-only; use an explicit expression."
            )
        bracketed = name.startswith("[") and name.endswith("]")
        mapping_key = None
        matched_mapping_key = False
        if isinstance(inspector, MappingInspector) and not bracketed:
            matches = inspector.matching_keys(
                name, format, name_format=self._mapping_name_format
            )
            if matches:
                if not inspector.editable:
                    raise DebugpyServerError(
                        "Collection inspection children are read-only."
                    )
                if len(matches) > 1:
                    raise DebugpyServerError("Ambiguous mapping child name.")
                mapping_key = matches[0]
                matched_mapping_key = True
        if (
            isinstance(inspector, MappingInspector)
            and not inspector.editable
            and bracketed
        ) or (
            isinstance(inspector, IterableInspector)
            and not inspector.editable
            and (
                bracketed
                or (
                    name.startswith("0x")
                    and bool(name[2:])
                    and all(char in "0123456789abcdefABCDEF" for char in name[2:])
                )
            )
        ):
            raise DebugpyServerError("Collection inspection children are read-only.")
        value = self.frame.evaluate(value_expr)
        if matched_mapping_key:
            self.value[mapping_key] = value
            result = self.value[mapping_key]
        elif bracketed:
            key_expr = name[1:-1]
            key = self.frame.evaluate(key_expr)
            self.value[key] = value
            result = self.value[key]
        else:
            setattr(self.value, name, value)
            result = getattr(self.value, name)
        self._mapping_keys_cache = None
        return Value(
            self.frame,
            result,
            format,
            dict_key_order=self._dict_key_order_override,
            prioritize_tensor_metadata=self._prioritize_tensor_metadata_override,
            show_length=self._show_length_override,
        )


class Result(Value):
    @override
    def __getstate__(self) -> dict[str, object]:
        return self.to_response()

    def to_response(self, text: str | None = None) -> dict[str, object]:
        state = self._get_value_state(text)
        state["result"] = state.pop("value")
        return state


class Variable(Value):
    name: str

    def __init__(
        self,
        frame: StackFrame,
        name: str,
        value: object,
        format: ValueFormat,
        evaluate_name: str | None = None,
        presentation_hint: dict[str, object] | None = None,
        dict_key_order: DictKeyOrder | None = None,
        prioritize_tensor_metadata: bool | None = None,
        show_length: bool | None = None,
    ):
        super().__init__(
            frame,
            value,
            format,
            evaluate_name=evaluate_name,
            presentation_hint=presentation_hint,
            dict_key_order=dict_key_order,
            prioritize_tensor_metadata=prioritize_tensor_metadata,
            show_length=show_length,
        )
        self.name = name

    @override
    def __getstate__(self) -> dict[str, object]:
        state = super().__getstate__()
        state["name"] = self.name
        return state


_EXACT_LEAF_VALUE_CLASSES = (Value, Result, Variable)


class _ScopeObject:
    """Adapter exposing scope storage and return values as attributes.

    Kept at module scope so Scope instances do not create a per-instance class
    closure cycle back to Scope/StackFrame/f_locals, enabling immediate refcount
    reclamation on resume without gc.collect().
    """

    __slots__ = ("_frame", "_name", "_storage", "_return_values")

    def __init__(
        self,
        frame: StackFrame,
        name: str,
        storage: dict[str, object],
        return_values: dict[str, object],
    ):
        object.__setattr__(self, "_frame", frame)
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_storage", storage)
        object.__setattr__(self, "_return_values", return_values)

    def __dir__(self):
        keys = list(object.__getattribute__(self, "_storage").keys())
        keys.extend(object.__getattribute__(self, "_return_values").keys())
        return keys

    def __getattribute__(self, attr_name: str):
        if attr_name == "__class__":
            return _ScopeObject
        return_values = object.__getattribute__(self, "_return_values")
        if attr_name in return_values:
            return return_values[attr_name]
        storage = object.__getattribute__(self, "_storage")
        try:
            return storage[attr_name]
        except KeyError:
            raise AttributeError(attr_name) from None

    def __setattr__(self, attr_name: str, value: object) -> None:
        name = object.__getattribute__(self, "_name")
        frame = object.__getattribute__(self, "_frame")
        if name == "local" and frame.python_frame is not None:
            from debugpy.server.tracing import pycompat

            python_frame = frame.python_frame
            # RHS evaluation can consume the previous locals snapshot.
            python_frame.f_locals[attr_name] = value
            pycompat.sync_locals_to_frame(python_frame)
        else:
            object.__getattribute__(self, "_storage")[attr_name] = value


class Scope(Variable):
    @override
    def _inspector(self) -> ObjectInspector:
        # _ScopeObject is debugger bookkeeping, not an application value.
        return ObjectInspector(self.value)

    def __init__(
        self,
        frame: StackFrame,
        name: str,
        storage: dict[str, object],
        return_values: dict[str, object] | None = None,
    ):
        self._return_values = return_values or {}
        self._storage = storage

        super().__init__(
            frame,
            name,
            _ScopeObject(frame, name, storage, self._return_values),
            ValueFormat(),
        )
        # Scopes are containers, not expressions.
        # Variables inside a scope should have evaluateName like "i", not "local.i".
        self.evaluate_name = None
        self._special_vars_container = None  # Lazy-created special variables container

    def _visible_variable_count(self) -> int:
        from debugpy.server import api

        var_pres = api.variable_presentation()
        if not var_pres:
            return len(self._storage) + len(self._return_values)

        default_mode = var_pres.get("all", "inline")
        protected_mode = var_pres.get("protected", default_mode)
        special_mode = var_pres.get("special", default_mode)

        count = len(self._return_values)
        has_grouped_special = False
        for name in self._storage:
            if name.startswith("__") and name.endswith("__"):
                if special_mode == "hide":
                    continue
                if special_mode == "group":
                    has_grouped_special = True
                    continue
            elif name.startswith("_"):
                if protected_mode == "hide":
                    continue
            count += 1
        if has_grouped_special:
            count += 1
        return count

    @override
    def __getstate__(self) -> dict[str, object]:
        named_count = self._visible_variable_count()
        if named_count == 0:
            state: dict[str, object] = {"name": self.name, "variablesReference": 0}
        else:
            state = {
                "name": self.name,
                "variablesReference": self.id,
                "namedVariables": named_count,
                "indexedVariables": 0,
            }
        # The local scope maps onto the source range of the function (or module)
        # whose frame it belongs to. Reporting "source" and the start/end lines lets
        # clients associate locals with their definition in the source, as permitted
        # by the optional fields of the DAP Scope type.
        # See https://github.com/microsoft/debugpy/issues/1085.
        if self.name == "local":
            python_frame = self.frame.python_frame
            if python_frame is not None:
                code = python_frame.f_code
                source, line, mapped = self.frame.source().map_to_client(self.frame.line)
                state["source"] = source
                state["line"] = line if mapped else code.co_firstlineno
                if not mapped:
                    end_line = _get_code_end_line(code)
                    if end_line is not None:
                        state["endLine"] = end_line
            else:
                # Synthetic frames (e.g. Django/Jinja template frames) have no
                # Python code object, so the code-object-derived line range is
                # unavailable. Report the source and line the frame can still
                # provide; all of these are optional fields of the DAP Scope type.
                state["source"] = self.frame.source()
                state["line"] = self.frame.line

            if getattr(server.adapter(), "_source_paths", None) is None:
                # Default scope paths remain canonical, unlike mapped stack paths.
                source = state["source"]
                source_state = source.__getstate__()
                if "path" in source_state:
                    source_state["path"] = source.path
                    if source_state.get("sourceReference") == 0:
                        del source_state["sourceReference"]
                state["source"] = source_state
        return state

    def _categorize_variable(self, name: str) -> str:
        """Categorize a variable by its name prefix.

        Returns: 'special', 'protected', 'private', or 'regular'
        Note: Only special/protected/private can be hidden/grouped; regular is always shown.
        """
        if name.startswith("__") and name.endswith("__"):
            return "special"  # dunder variables
        elif name.startswith("__"):
            return "private"  # private variables (double underscore but not dunder)
        elif name.startswith("_"):
            return "protected"  # protected variables (single underscore)
        else:
            return "regular"

    def _get_presentation_mode(
        self, category: str, var_pres: dict[str, str] | None = None
    ) -> str:
        """Get the presentation mode for a variable category.

        Returns 'inline', 'group', or 'hide'.
        Note: 'regular' always returns 'inline'.
        """
        if category == "regular":
            return "inline"  # Regular variables are always shown inline

        if var_pres is None:
            from debugpy.server import api

            var_pres = api.variable_presentation()
        if not var_pres:
            return "inline"

        # Get the default from 'all', then override with specific category
        default = var_pres.get("all", "inline")

        if category == "private" or category == "protected":
            # Private (__x) uses the 'protected' setting
            return var_pres.get("protected", default)
        elif category == "special":
            return var_pres.get("special", default)

        return default

    @override
    def variables(
        self,
        filter: VariableFilter,
        name_format: ValueFormat,
        value_format: ValueFormat,
        start: int = 0,
        count: int | None = None,
    ) -> Iterable["Variable"]:
        """Override to get variables directly from storage and implement presentation."""
        from debugpy.server import api

        var_pres = api.variable_presentation()
        # Build list of all variables directly from storage (not through ObjectInspector)
        # This ensures we get ALL variable names, including dunder ones like __a_test
        all_vars = []
        
        # Get all variable names from storage
        for name in self._storage.keys():
            category = self._categorize_variable(name)
            mode = self._get_presentation_mode(category, var_pres)
            if mode == "hide":
                continue  # Skip hidden variables before constructing Variable

            try:
                value = self._storage[name]
            except KeyError:
                continue
            
            var = Variable(
                self.frame,
                name,
                value,
                value_format,
                evaluate_name=name,  # Scope variables have themselves as evaluateName
            )

            if category == "special" and mode == "group":
                all_vars.append(("special", var))
            else:
                all_vars.append((category, var))
        
        # Add return values (keys already have "(return) " prefix from tracing)
        for name, value in self._return_values.items():
            var = Variable(
                self.frame,
                name,  # Already has "(return) " prefix
                value,
                value_format,
                evaluate_name=name,
            )
            var.presentation_hint = {"attributes": ["readOnly"]}
            all_vars.append(("other", var))
        
        # Sort by category priority then by name
        category_order = {"regular": 0, "protected": 1, "private": 2, "other": 3, "special": 4}
        all_vars.sort(key=lambda x: (category_order.get(x[0], 99), x[1].name))
        
        # Separate special vars for potential grouping
        special_vars = [v for cat, v in all_vars if cat == "special"]
        normal_vars = [v for cat, v in all_vars if cat != "special"]
        
        # Yield normal variables
        yield from normal_vars
        
        # If we have special vars to group, yield a container for them
        if special_vars:
            yield SpecialVariablesContainer(self, "special variables", special_vars, value_format)


class SpecialVariablesContainer(Variable):
    """A synthetic container for grouped variables (e.g., 'special variables', 'function variables')."""
    
    def __init__(
        self,
        parent: Value,
        name: str,
        grouped_vars: list["Variable"],
        format: ValueFormat,
    ):
        # We don't have a real value, just store the pre-computed variables
        self._parent = parent
        self._grouped_vars = grouped_vars
        super().__init__(parent.frame, name, None, format)
        self.evaluate_name = None  # Not evaluatable
    
    @override
    def __getstate__(self) -> dict[str, object]:
        return {
            "name": self.name,
            "variablesReference": self.id,
            "namedVariables": len(self._grouped_vars),
            "indexedVariables": 0,
            "value": "",
        }
    
    @override
    def variables(
        self,
        filter: VariableFilter,
        name_format: ValueFormat,
        value_format: ValueFormat,
        start: int = 0,
        count: int | None = None,
    ) -> Iterable["Variable"]:
        """Return the pre-computed grouped variables."""
        stop = None if count is None else start + count
        yield from islice(self._grouped_vars, start, stop)

    @override
    def set_variable(self, name: str, value_expr: str, format: ValueFormat) -> "Value":
        result = self._parent.set_variable(name, value_expr, format)
        for variable in self._grouped_vars:
            if variable.name == name:
                variable.value = result.value
                variable.format = format
                break
        return result


class IndexedVariablesGroup(Variable):
    """A synthetic container for a range of indexed variables (e.g., [0:2])."""

    def __init__(
        self,
        frame: StackFrame,
        parent_value: object,
        start_idx: int,
        stop_idx: int,
        format: ValueFormat,
        evaluate_name: str | None = None,
        show_length: bool | None = None,
    ):
        self.parent_value = parent_value
        self.start_idx = start_idx
        self.stop_idx = stop_idx
        name = f"[{start_idx}:{stop_idx}] "
        super().__init__(
            frame,
            name,
            None,
            format,
            evaluate_name=evaluate_name,
            show_length=show_length,
        )

    def _item_indices(self) -> range | None:
        try:
            size = len(self.parent_value)
        except TypeError:
            log.swallow_exception(
                "Unable to determine length for NumPy range {0!r}:",
                self.name,
                level="info",
            )
            return None
        return range(self.start_idx, min(self.stop_idx, size))

    @override
    def __getstate__(self) -> dict[str, object]:
        indices = self._item_indices()
        if indices is None:
            indexed_count = 0
        else:
            indexed_count = len(indices) + (1 if self._show_length() else 0)
        return {
            "name": self.name,
            "variablesReference": self.id,
            "namedVariables": 0,
            "indexedVariables": indexed_count,
            "value": "",
        }

    @override
    def variables(
        self,
        filter: VariableFilter,
        name_format: ValueFormat,
        value_format: ValueFormat,
        start: int = 0,
        count: int | None = None,
    ) -> Iterable["Variable"]:
        indices = self._item_indices()
        if indices is None:
            return

        stop = None if count is None else start + count
        for i in indices[start:stop]:
            try:
                item_value = self.parent_value[i]
            except IndexError:
                log.swallow_exception(
                    "Unable to read index {0} in NumPy range {1!r}:",
                    i,
                    self.name,
                    level="info",
                )
                break
            eval_name = f"({self.evaluate_name})[{i}]" if self.evaluate_name else None
            yield Variable(
                self.frame,
                str(i),
                item_value,
                value_format,
                evaluate_name=eval_name,
                show_length=self._show_length_override,
            )

        if not self._show_length():
            return
        length_index = len(indices)
        if start <= length_index and (stop is None or length_index < stop):
            from debugpy.server.inspect.children import LenChildObject

            try:
                len_child = LenChildObject(self.parent_value)
            except TypeError:
                log.swallow_exception(
                    "Unable to read len() for NumPy range {0!r}:",
                    self.name,
                    level="info",
                )
                return
            yield Variable(
                self.frame,
                len_child.name,
                len_child.value,
                value_format,
                presentation_hint=len_child.presentation_hint(),
                show_length=self._show_length_override,
            )
