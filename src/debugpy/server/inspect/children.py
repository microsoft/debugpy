# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import dataclasses
import itertools
import math
import types
from collections.abc import Iterable, Mapping
from debugpy.common import log
from debugpy.common.configuration import DictKeyOrder
from debugpy.common.inspection import VariableInspector
from debugpy.common.typing import override
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.repr import formatted_repr
from debugpy.server.inspect.registry import inspectors as custom_inspectors
from itertools import count


__all__ = [
    "TENSOR_METADATA_PRIORITY",
    "inspect_children",
    "is_tensor_like",
    "split_prioritized_tensor_children",
    "tensor_metadata_priority_index",
]

TENSOR_METADATA_PRIORITY: tuple[str, ...] = (
    "shape",
    "dtype",
    "device",
    "ndim",
    "requires_grad",
    "grad_fn",
    "size",
    "strides",
)
_TENSOR_METADATA_PRIORITY_INDEX: dict[str, int] = {
    name: index for index, name in enumerate(TENSOR_METADATA_PRIORITY)
}
_KNOWN_TENSOR_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("torch", ("Tensor", "TensorBase")),
    ("numpy", ("ndarray",)),
    ("tensorflow", ("Tensor", "EagerTensor", "Variable", "ResourceVariable")),
    ("jax", ("Array", "ArrayImpl", "Tracer")),
    ("jaxlib", ("Array", "ArrayImpl")),
    ("cupy", ("ndarray",)),
    ("mlx", ("array",)),
)

_MAX_SORT_KEY_DEPTH = 16
_SORT_KEY_FORMAT = ValueFormat(
    max_length=256,
    truncation_suffix="...",
    circular_ref_marker="↻",
)


def _safe_key_text(key: object) -> str:
    try:
        text = formatted_repr(key, _SORT_KEY_FORMAT)
        return str.__str__(text) if isinstance(text, str) else ""
    except BaseException:
        return ""


def _safe_type_name(key: object) -> str:
    try:
        name = type.__getattribute__(type(key), "__name__")
        return str.__str__(name) if isinstance(name, str) else ""
    except BaseException:
        return ""


def _key_sort_token(key: object, depth: int = 0) -> tuple[object, ...]:
    # Exact type checks ensure user comparison methods (__lt__, __eq__, etc.)
    # are never invoked, including for subclasses of built-in types.
    if key is None:
        return (0,)
    if type(key) is bool:
        return (1, 0, 1 if key else 0)
    if type(key) is int:
        return (1, 0, key)
    if type(key) is float:
        if math.isnan(key):
            return (1, 1, 0)
        return (1, 0, key)
    if type(key) is str:
        return (2, key)
    if type(key) is bytes:
        return (3, key)
    if type(key) is tuple:
        if depth < _MAX_SORT_KEY_DEPTH:
            return (4, 0, tuple(_key_sort_token(item, depth + 1) for item in key))
        return (4, 1, _safe_key_text(key))
    return (5, _safe_key_text(key), _safe_type_name(key))


def _mapping_sort_key(item: tuple[int, object]) -> tuple[tuple[object, ...], int]:
    index, key = item
    return (_key_sort_token(key), index)


def _sort_mapping_keys(keys: Iterable[object]) -> tuple[object, ...]:
    indexed = list(enumerate(keys))
    indexed.sort(key=_mapping_sort_key)
    return tuple(key for _, key in indexed)


class ChildObject:
    """
    Represents an object that is a child of another object that is accessible in some way.
    """

    value: object

    def __init__(self, value: object):
        self.value = value

    def accessor(self, format: ValueFormat) -> str:
        """
        Accessor used to retrieve this object.

        This is a display string and is not intended to be used for eval, but it should
        generally correlate to the expression that can be used to retrieve the object in
        some clear and obvious way. Some examples of accessors:

            "attr"  - value.attr
            "[key]" - value[key]
            "len()" - len(value)
        """
        raise NotImplementedError

    def display_name(self, format: ValueFormat) -> str:
        """
        The name to display in the debugger UI for this child.
        
        By default this is the same as accessor(), but may differ for certain
        child types (e.g., dict keys show just the key repr without brackets).
        """
        return self.accessor(format)

    def presentation_hint(self) -> dict[str, object] | None:
        """
        Returns the DAP presentation hint for this child, or None if no special hint.
        """
        return None

    def expr(self, parent_expr: str) -> str | None:
        """
        Returns an expression that can be used to retrieve this object from its parent,
        given the expression to compute the parent.
        """
        raise NotImplementedError


class NamedChildObject(ChildObject):
    """
    Child object that has a predefined accessor used to access it.

    This includes not just attributes, but all children that do not require repr() of
    index, key etc to compute the accessor.
    """

    def __init__(self, name: str, value: object):
        super().__init__(value)
        self.name = name

    @override
    def accessor(self, format: ValueFormat) -> str:
        return self.name

    @override
    def expr(self, parent_expr: str) -> str:
        accessor = self.accessor(ValueFormat())
        return f"({parent_expr}).{accessor}"
    
    def __eq__(self, other):
        if not isinstance(other, NamedChildObject):
            return False
        return (self.name, self.value) == (other.name, other.value)


class LenChildObject(NamedChildObject):
    """
    A synthetic child object that represents the return value of len().
    """

    def __init__(self, parent: object):
        super().__init__("len()", len(parent))

    @override
    def expr(self, parent_expr: str) -> str:
        return f"len({parent_expr})"

    @override
    def presentation_hint(self) -> dict[str, object] | None:
        return {"attributes": ["readOnly"]}


class CustomChildObject(NamedChildObject):
    @override
    def expr(self, parent_expr: str) -> None:
        return None

    @override
    def presentation_hint(self) -> dict[str, object] | None:
        return {"attributes": ["readOnly"]}


class IndexedChildObject(ChildObject):
    """
    Child object that has a computed accessor.
    """

    key: object
    use_brackets: bool

    def __init__(self, key: object, value: object, use_brackets: bool = True):
        super().__init__(value)
        self.key = key
        self.use_brackets = use_brackets
        self.indexer = None

    @override
    def accessor(self, format: ValueFormat) -> str:
        key_format = dataclasses.replace(format, max_length=format.max_length - 2)
        key_repr = formatted_repr(self.key, key_format)
        return f"[{key_repr}]"

    @override
    def display_name(self, format: ValueFormat) -> str:
        """Format the display name for this indexed item.
        
        For list indices: show with brackets like "[0]"
        For dict keys: show just the key repr like "'spam'"
        With hex format for list indices: bare hex like "0x0"
        """
        key_format = dataclasses.replace(format, max_length=format.max_length)
        if not self.use_brackets:
            # Dict keys: just show the key repr
            return formatted_repr(self.key, key_format)
        if format.hex:
            # List with hex format: bare hex index
            return formatted_repr(self.key, key_format)
        # List without hex: bracketed index
        return self.accessor(format)

    @override
    def expr(self, parent_expr: str) -> str:
        accessor = self.accessor(ValueFormat())
        return f"{parent_expr}{accessor}"
    
    def __eq__(self, other):
        if not isinstance(other, IndexedChildObject):
            return False
        return (self.key, self.value) == (other.key, other.value)


def _child_category(name: str, value: object) -> str:
    if name.startswith("__") and name.endswith("__"):
        return "special"
    if name.startswith("__"):
        return "private"
    if name.startswith("_"):
        return "protected"
    if _is_callable_safe(value):
        return "function"
    return "regular"


_TYPE_MRO = type.__dict__["__mro__"].__get__
_TYPE_DICT = type.__dict__["__dict__"].__get__
_MEMBER_DESCRIPTOR_GET = types.MemberDescriptorType.__get__
_MODULE_GETATTRIBUTE = types.ModuleType.__getattribute__
_MODULE_DICT = types.ModuleType.__dict__["__dict__"].__get__


def _mro_lookup(obj_type: type, name: str) -> tuple[bool, object]:
    for owner in _TYPE_MRO(obj_type):
        namespace = _TYPE_DICT(owner)
        if name in namespace:
            return True, namespace[name]
    return False, None


def _has_module_getattr(obj: object, obj_type: type) -> bool:
    return issubclass(obj_type, types.ModuleType) and "__getattr__" in (
        _MODULE_DICT(obj) or ()
    )


def _has_dynamic_getattr(obj: object) -> bool:
    obj_type = type(obj)
    try:
        found, _ = _mro_lookup(obj_type, "__getattr__")
        return found or _has_module_getattr(obj, obj_type)
    except BaseException:
        return False


class _UnsafeModuleLookup(AttributeError):
    """A module override cannot be called without risking PEP 562 fallback."""


def _getattr_no_dynamic(obj: object, name: str) -> object:
    """Read ``name`` from ``obj`` without invoking ``__getattr__`` fallback."""
    obj_type = type(obj)
    try:
        found, getattribute = _mro_lookup(obj_type, "__getattribute__")
    except BaseException:
        found, getattribute = False, None
    if getattribute is _MODULE_GETATTRIBUTE:
        return object.__getattribute__(obj, name)
    if getattribute is not object.__getattribute__ and _has_module_getattr(
        obj, obj_type
    ):
        # DECISION: An override can delegate to the module getter, which can run
        # the hook even for a descriptor that raises. Don't display its backing value.
        raise _UnsafeModuleLookup(
            f"{name!r} is unavailable without risking module __getattr__"
        )
    if (
        found
        and getattribute is not object.__getattribute__
        and getattribute is not type.__getattribute__
    ):
        try:
            getter_found, desc_get = _mro_lookup(type(getattribute), "__get__")
        except BaseException:
            getter_found, desc_get = False, None
        bound = (
            desc_get(getattribute, obj, obj_type)
            if getter_found and _is_callable_safe(desc_get)
            else getattribute
        )
        if _is_callable_safe(bound):
            return bound(name)
    if issubclass(obj_type, type):
        return type.__getattribute__(obj, name)
    return object.__getattribute__(obj, name)


def _safe_dir(obj: object) -> Iterable[str]:
    """Return attribute names without triggering ``__getattr__`` via ``object.__dir__``."""
    if not _has_dynamic_getattr(obj):
        return dir(obj)

    obj_type = type(obj)
    _, dir_fn = _mro_lookup(obj_type, "__dir__")
    try:
        inst_dict = _getattr_no_dynamic(obj, "__dict__")
    except _UnsafeModuleLookup:
        # ModuleType.__dir__ itself reads __dict__ through the unsafe override.
        # Its default directory can be obtained from the real module namespace.
        if dir_fn is not types.ModuleType.__dir__:
            return ()
        namespace = _MODULE_DICT(obj) or {}
        if "__dir__" in namespace:
            return sorted(namespace["__dir__"]())
        return sorted(namespace)
    except BaseException:
        inst_dict = None
    if dir_fn is not object.__dir__:
        # DECISION: A custom directory can delegate to object.__dir__, which
        # looks up __dict__ dynamically. If we can't call it, don't guess names:
        # reading those attributes might execute getters the directory excludes.
        if inst_dict is None:
            return ()
        return dir(obj)

    names: set[str] = set()
    if issubclass(type(inst_dict), dict):
        names.update(k for k in dict.__iter__(inst_dict) if isinstance(k, str))

    owners = _TYPE_MRO(obj_type)
    try:
        apparent_type = _getattr_no_dynamic(obj, "__class__")
    except BaseException:
        apparent_type = obj_type
    if apparent_type is not obj_type and issubclass(type(apparent_type), type):
        # Proxies can forward __class__ as well as __dict__.
        owners += _TYPE_MRO(apparent_type)
    for owner in owners:
        names.update(k for k in _TYPE_DICT(owner) if isinstance(k, str))
    return sorted(names)


def _is_dynamic_only_attr(obj: object, name: str) -> bool:
    """Return True when ``name`` has no concrete dict/MRO entry and ``obj`` uses ``__getattr__``."""
    if not _has_dynamic_getattr(obj):
        return False
    obj_type = type(obj)
    try:
        inst_dict = (
            _MODULE_DICT(obj)
            if issubclass(obj_type, types.ModuleType)
            else object.__getattribute__(obj, "__dict__")
        )
        if isinstance(inst_dict, dict) and name in inst_dict:
            return False
    except BaseException:
        pass
    try:
        found, _ = _mro_lookup(obj_type, name)
        if found:
            return False
    except BaseException:
        return False
    return True


def _is_uninitialized_slot(obj: object, name: str) -> bool:
    obj_type = type(obj)
    try:
        found, descriptor = _mro_lookup(obj_type, name)
    except BaseException:
        return False
    if not found or not isinstance(descriptor, types.MemberDescriptorType):
        return False
    try:
        _MEMBER_DESCRIPTOR_GET(descriptor, obj, obj_type)
    except AttributeError:
        return True
    except BaseException:
        return False
    return False


class ObjectInspector:
    """
    Inspects a generic object, providing access to its children (attributes, items etc).
    """

    value: object

    def __init__(self, value: object, *, show_length: bool = True):
        self.value = value
        self._show_length = show_length

    def children(self) -> Iterable[ChildObject]:
        yield from self.named_children()
        yield from self.indexed_children()

    def indexed_children_count(self) -> int:
        return 0

    def indexed_children(self) -> Iterable[IndexedChildObject]:
        return ()

    def named_children_count(self) -> int:
        return len(tuple(self.named_children()))

    def all_named_children(self) -> Iterable[tuple[NamedChildObject, str]]:
        """Get all named children with their category for presentation grouping.
        
        Yields (child, category) tuples where category is one of:
        - "special": dunder attributes (__xxx__)
        - "function": callable attributes
        - "protected": single underscore prefix (_xxx)
        - "private": double underscore prefix but not dunder (__xxx)
        - "regular": normal attributes
        """
        try:
            names = _safe_dir(self.value)
        except BaseException:
            return

        for name in names:
            try:
                value = _getattr_no_dynamic(self.value, name)
            except AttributeError as exc:
                if _is_uninitialized_slot(self.value, name) or _is_dynamic_only_attr(
                    self.value, name
                ):
                    continue
                value = exc
            except BaseException as exc:
                value = exc

            yield (NamedChildObject(name, value), _child_category(name, value))

    def named_children(self) -> Iterable[NamedChildObject]:
        def attrs():
            try:
                names = _safe_dir(self.value)
            except BaseException:
                names = ()

            for name in names:
                # Skip dunder attributes for regular objects - they're usually not useful
                # Scope has its own logic for handling variablePresentation
                if name.startswith("__"):
                    continue
                try:
                    value = _getattr_no_dynamic(self.value, name)
                except AttributeError as exc:
                    if _is_uninitialized_slot(
                        self.value, name
                    ) or _is_dynamic_only_attr(self.value, name):
                        continue
                    value = exc
                except BaseException as exc:
                    value = exc
                if _is_callable_safe(value):
                    continue
                yield NamedChildObject(name, value)

            if self._show_length:
                # Synthetic len() child for sized containers
                try:
                    yield LenChildObject(self.value)
                except BaseException:
                    pass

        return sorted(attrs(), key=lambda var: var.name)


class CustomInspector(ObjectInspector):
    def __init__(self, value: object, contents: tuple[tuple[str, object], ...]):
        super().__init__(value)
        self._children = tuple(CustomChildObject(name, item) for name, item in contents)

    @override
    def named_children_count(self) -> int:
        return len(self._children)

    @override
    def named_children(self) -> Iterable[NamedChildObject]:
        return self._children

    @override
    def indexed_children_count(self) -> int:
        return 0

    @override
    def all_named_children(self) -> Iterable[tuple[NamedChildObject, str]]:
        for child in self._children:
            yield child, _child_category(child.name, child.value)


class _LengthIndexedInspector(ObjectInspector):
    """Counts indexed children for inspectors that enumerate a sized container."""

    @override
    def indexed_children_count(self) -> int:
        try:
            return len(self.value)
        except BaseException:
            return 0


class IterableInspector(_LengthIndexedInspector):
    value: Iterable

    @override
    def indexed_children(self) -> Iterable[IndexedChildObject]:
        yield from super().indexed_children()
        try:
            it = iter(self.value)
        except BaseException:
            return
        for i in count():
            try:
                item = next(it)
            except StopIteration:
                break
            except BaseException:
                log.exception("Error retrieving next item.")
                break
            yield IndexedChildObject(i, item)


class MappingInspector(_LengthIndexedInspector):
    value: Mapping

    def __init__(
        self,
        value: Mapping,
        *,
        key_order: DictKeyOrder = "insertion",
        ordered_keys: tuple[object, ...] | None = None,
        show_length: bool = True,
    ):
        super().__init__(value, show_length=show_length)
        self._key_order: DictKeyOrder = key_order
        self._ordered_keys = ordered_keys

    def _iter_keys(self) -> Iterable[object]:
        try:
            keys = self.value.keys()
            it = iter(keys)
        except BaseException:
            return
        while True:
            try:
                yield next(it)
            except StopIteration:
                break
            except BaseException:
                break

    def _make_child(self, key: object) -> IndexedChildObject:
        try:
            value = self.value[key]
        except BaseException as exc:
            value = exc
        return IndexedChildObject(key, value, use_brackets=False)

    def ordered_keys(self) -> tuple[object, ...]:
        if self._ordered_keys is None:
            if self._key_order == "sorted":
                self._ordered_keys = _sort_mapping_keys(self._iter_keys())
            else:
                self._ordered_keys = tuple(self._iter_keys())
        return self._ordered_keys

    @override
    def indexed_children(
        self, start: int = 0, stop: int | None = None
    ) -> Iterable[IndexedChildObject]:
        start = max(0, start)
        if stop is not None and stop <= start:
            return
        if self._key_order == "sorted":
            for key in self.ordered_keys()[start:stop]:
                yield self._make_child(key)
            return
        for key in itertools.islice(self._iter_keys(), start, stop):
            yield self._make_child(key)

    def children_page(
        self, indexed: bool, named: bool, start: int, stop: int | None
    ) -> Iterable[NamedChildObject | IndexedChildObject]:
        start = max(0, start)
        if stop is not None and stop <= start:
            return
        if indexed:
            if self._key_order == "sorted":
                keys = self.ordered_keys()
                for key in keys[start:stop]:
                    yield self._make_child(key)
                size = len(keys)
            else:
                seen = 0
                for key in self._iter_keys():
                    if stop is not None and seen >= stop:
                        return
                    if seen >= start:
                        yield self._make_child(key)
                    seen += 1
                size = seen
            start = max(0, start - size)
            stop = None if stop is None else max(0, stop - size)
        if named:
            if stop is not None and stop <= start:
                return
            yield from itertools.islice(self.named_children(), start, stop)


# Indexing str yields str, which is not very useful for debugging. What we want is to
# show the ordinal character values, similar to how it works for bytes & bytearray.
class StrInspector(IterableInspector):
    @override
    def indexed_children(self) -> Iterable[IndexedChildObject]:
        for i, ch in enumerate(self.value):
            yield IndexedChildObject(i, ord(ch))


class PrimitiveInspector(ObjectInspector):
    """Inspector for primitive types that should not be expandable in the debugger.
    
    Primitives like int, float, bool, None have attributes (e.g. bit_length on int)
    but these are not useful to show as children in the variables view.
    """

    @override
    def named_children_count(self) -> int:
        return 0

    @override
    def named_children(self) -> Iterable[NamedChildObject]:
        return ()

    @override
    def indexed_children_count(self) -> int:
        return 0

    @override
    def indexed_children(self) -> Iterable[IndexedChildObject]:
        return ()


class NumpyInspector(ObjectInspector):
    """Inspector for numpy ndarrays.
    
    Reports indexed children count but does not yield them directly —
    grouping into ranges like [0:N] is handled at the eval.py level.
    """

    @override
    def indexed_children_count(self) -> int:
        try:
            return len(self.value)
        except BaseException:
            return 0

    @override
    def indexed_children(self) -> Iterable[IndexedChildObject]:
        return ()


# Types that should not be expandable in the variables view.
# These have attributes, but they're not useful for debugging.
PRIMITIVE_TYPES = (int, float, bool, type(None), complex, str, bytes)


def _is_callable_safe(value: object) -> bool:
    try:
        return callable(value)
    except BaseException:
        return False


def is_tensor_like(value: object) -> bool:
    """Return True when ``value`` is a tensor/ndarray-like instance.

    Never imports third-party libraries and guards against hostile
    ``__getattribute__`` implementations. Class objects, primitives, and
    mappings are excluded.
    """
    obj_type = type(value)
    try:
        mro = _TYPE_MRO(obj_type)
    except BaseException:
        return False
    if issubclass(obj_type, type) or issubclass(obj_type, PRIMITIVE_TYPES):
        return False
    try:
        if isinstance(value, Mapping):
            return False
    except BaseException:
        return False

    for base in mro:
        try:
            module = type.__getattribute__(base, "__module__")
            name = type.__getattribute__(base, "__name__")
        except BaseException:
            continue
        if not isinstance(module, str) or not isinstance(name, str):
            continue
        for mod_prefix, type_names in _KNOWN_TENSOR_TYPES:
            if (
                module == mod_prefix or module.startswith(f"{mod_prefix}.")
            ) and name in type_names:
                return True

    try:
        shape = _getattr_no_dynamic(value, "shape")
        dtype = _getattr_no_dynamic(value, "dtype")
    except BaseException:
        return False
    if _is_callable_safe(shape) or _is_callable_safe(dtype):
        return False
    return True


def tensor_metadata_priority_index(name: str) -> int | None:
    return _TENSOR_METADATA_PRIORITY_INDEX.get(name)


def split_prioritized_tensor_children(
    children: Iterable[NamedChildObject],
) -> tuple[list[NamedChildObject], list[NamedChildObject]]:
    prioritized: list[tuple[int, NamedChildObject]] = []
    remaining: list[NamedChildObject] = []
    for child in children:
        priority = _TENSOR_METADATA_PRIORITY_INDEX.get(child.name)
        if priority is not None:
            prioritized.append((priority, child))
        else:
            remaining.append(child)
    prioritized.sort(key=lambda item: item[0])
    return ([child for _, child in prioritized], remaining)


def inspect_children(
    value: object,
    *,
    dict_key_order: DictKeyOrder = "insertion",
    ordered_keys: tuple[object, ...] | None = None,
    show_length: bool = True,
) -> ObjectInspector:
    def invoke(inspector: VariableInspector) -> tuple[tuple[str, object], ...]:
        contents = inspector(value)
        if not isinstance(contents, Mapping):
            raise TypeError("A variable inspector must return a mapping")
        items = tuple(contents.items())
        if any(not isinstance(name, str) for name, _ in items):
            raise TypeError("Variable inspector child names must be str")
        normalized = ((str.__str__(name), item) for name, item in items)
        return tuple(sorted(normalized, key=lambda item: item[0]))

    contents = custom_inspectors.apply(value, invoke)
    if contents is not None:
        return CustomInspector(value, contents)

    from debugpy.server.inspect.pandas import PandasInspector, pandas_kind

    kind = pandas_kind(value)
    if kind is not None:
        return PandasInspector(value, kind, show_length=show_length)

    # Check for numpy ndarray before generic Iterable match
    try:
        module = type(value).__module__
        type_name = type(value).__name__
        if module is not None and module.startswith("numpy") and type_name == "ndarray":
            return NumpyInspector(value, show_length=show_length)
    except BaseException:
        pass

    # isinstance() consults value.__class__, which can raise for objects with a
    # misbehaving __getattribute__ (see microsoft/debugpy#1832). If any of these
    # checks blows up, fall back to generic object inspection, which is fully
    # guarded against attribute-access failures.
    try:
        if isinstance(value, PRIMITIVE_TYPES):
            return PrimitiveInspector(value)
        elif isinstance(value, str):
            return StrInspector(value, show_length=show_length)
        elif isinstance(value, Mapping):
            return MappingInspector(
                value,
                key_order=dict_key_order,
                ordered_keys=ordered_keys,
                show_length=show_length,
            )
        elif isinstance(value, Iterable):
            return IterableInspector(value, show_length=show_length)
    except BaseException:
        pass
    return ObjectInspector(value, show_length=show_length)
