# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import dataclasses
import dis
import functools
import itertools
import math
import types
from collections.abc import (
    Iterable,
    Mapping,
    MutableMapping,
    MutableSequence,
    Sequence,
    Set,
    Sized,
)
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

    def __init__(
        self, key: object, value: object, use_brackets: bool = True, *, read_only=False
    ):
        super().__init__(value)
        self.key = key
        self.use_brackets = use_brackets
        self.indexer = None
        self._read_only = read_only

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

    @override
    def presentation_hint(self) -> dict[str, object] | None:
        return {"attributes": ["readOnly"]} if self._read_only else None

    def __eq__(self, other):
        if not isinstance(other, IndexedChildObject):
            return False
        return (self.key, self.value) == (other.key, other.value)


class IterableChildObject(IndexedChildObject):
    def __init__(
        self, key: int, value: object, *, indexable: bool, sized: bool, editable: bool
    ):
        super().__init__(key, value, read_only=not editable)
        self._indexable = indexable
        self._sized = sized

    @override
    def expr(self, parent_expr: str) -> str | None:
        if self._indexable:
            return super().expr(parent_expr)
        if self._sized:
            return f"list({parent_expr})[{self.key}]"
        return None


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
_PARTIAL_PLACEHOLDER = getattr(functools, "Placeholder", None)
_SAFE_DIR_CONST_TYPES = (
    type(None),
    bool,
    int,
    float,
    str,
    bytes,
    types.CodeType,
)
_DIR_MISSING = object()


def _mro_lookup(obj_type: type, name: str) -> tuple[bool, object]:
    for owner in _TYPE_MRO(obj_type):
        namespace = _TYPE_DICT(owner)
        if name in namespace:
            return True, namespace[name]
    return False, None


class _UnprovenDirectory(Exception):
    """The directory uses an operation that inspection cannot verify."""


def _dir_instance_dict(
    obj: object, obj_type: type, check: _DirectoryCheck
) -> dict[str, object] | None:
    found, descriptor = check.lookup(obj_type, "__dict__")
    if not found:
        return None
    descriptor_type = type(descriptor)
    if (
        descriptor_type is not types.GetSetDescriptorType
        and descriptor_type is not types.MemberDescriptorType
    ) or descriptor.__name__ != "__dict__":
        # A shadowed __dict__ can still store overrides of class members.
        raise _UnprovenDirectory
    try:
        namespace = descriptor.__get__(obj, obj_type)
    except (AttributeError, TypeError) as exc:
        raise _UnprovenDirectory from exc
    if not issubclass(type(namespace), dict):
        raise _UnprovenDirectory
    return namespace


def _check_dir_consts(value: object, budget: list[int]) -> None:
    budget[0] -= 1
    if budget[0] < 0:
        raise _UnprovenDirectory
    value_type = type(value)
    if any(value_type is allowed for allowed in _SAFE_DIR_CONST_TYPES):
        return
    if value_type is tuple or value_type is frozenset:
        for item in value:
            _check_dir_consts(item, budget)
        return
    raise _UnprovenDirectory


def _bind_dir_member(
    member: object, receiver: object, check: _DirectoryCheck
) -> object:
    if type(member) is types.FunctionType:
        return types.MethodType(member, receiver)
    if type(member) is staticmethod:
        return member.__func__
    if not check.lookup(type(member), "__get__")[0]:
        return member
    raise _UnprovenDirectory


def _dir_member(
    receiver: object, name: str, check: _DirectoryCheck, *, explicit: bool = False
) -> object:
    obj_type = type(receiver)
    if obj_type is _DirSuper:
        raise _UnprovenDirectory
    _, getter = check.lookup(obj_type, "__getattribute__")
    if not explicit and type(receiver) is type:
        # A plain class lookup needs no binding for ordinary functions.
        if check.lookup(type, name)[0] and name != "__getattribute__":
            raise _UnprovenDirectory
        found, member = check.lookup(receiver, name)
        if found:
            if type(member) is staticmethod:
                return member.__func__
            member_type = type(member)
            if (
                member_type is types.FunctionType
                or member is object.__getattribute__
                or not check.lookup(member_type, "__get__")[0]
            ):
                return member
        raise _UnprovenDirectory
    if (
        not explicit
        and getter is not object.__getattribute__
        and getter is not _MODULE_GETATTRIBUTE
        and getter is not types.SimpleNamespace.__getattribute__
    ):
        raise _UnprovenDirectory

    found, member = check.lookup(obj_type, name)
    if found and type(member) is types.MemberDescriptorType:
        try:
            return _MEMBER_DESCRIPTOR_GET(member, receiver, obj_type)
        except (AttributeError, TypeError) as exc:
            raise _UnprovenDirectory from exc
    if found and (
        check.lookup(type(member), "__set__")[0]
        or check.lookup(type(member), "__delete__")[0]
    ):
        raise _UnprovenDirectory
    namespace = (
        _MODULE_DICT(receiver)
        if getter is _MODULE_GETATTRIBUTE
        else _dir_instance_dict(receiver, obj_type, check)
    )
    if namespace is not None:
        entry = check.snapshot_dict(namespace).get(name, _DIR_MISSING)
        if entry is not _DIR_MISSING:
            return entry
    if not found:
        raise _UnprovenDirectory
    return _bind_dir_member(member, receiver, check)


@dataclasses.dataclass(frozen=True)
class _DirSuper:
    owner: type
    receiver: object

    def member(self, name: str, check: _DirectoryCheck) -> object:
        if name != "__dir__":
            raise _UnprovenDirectory
        found, member = check.lookup(type(self.receiver), name, after=self.owner)
        if not found:
            raise _UnprovenDirectory
        return _bind_dir_member(member, self.receiver, check)


class _DirectoryCheck:
    """Check a bounded subset of directory code without running it.

    Follow actual receivers and arguments rather than matching names to any
    nearby object. Everything outside the supported subset fails closed.
    """

    def __init__(self) -> None:
        self.remaining = 256
        self.disassembly_bytes_remaining = 16 * 1024
        self.namespace_bytes_remaining = 64 * 1024
        # Bound total collection work, not just the largest individual result.
        self.elements_remaining = 4096
        # Retain the originals so a recycled id cannot select a stale snapshot.
        self._dicts: dict[int, tuple[dict[str, object], dict[str, object]]] = {}
        self._class_namespaces: dict[int, tuple[type, dict[str, object]]] = {}
        self._mros: dict[int, tuple[type, tuple[type, ...]]] = {}

    def _charge_namespace(self, size: int) -> None:
        self.namespace_bytes_remaining -= size
        if self.namespace_bytes_remaining < 0:
            raise _UnprovenDirectory

    def _charge_elements(self, count: int) -> None:
        self.elements_remaining -= count
        if self.elements_remaining < 0:
            raise _UnprovenDirectory

    @staticmethod
    def _snapshot_items(
        items: Iterable[tuple[object, object]], count: int
    ) -> dict[str, object]:
        snapshot: dict[str, object] = {}
        try:
            for index, (key, value) in enumerate(items):
                # Check before hashing and stop if a concurrent edit grows the input.
                if index >= count or type(key) is not str:
                    raise _UnprovenDirectory
                snapshot[key] = value
        except RuntimeError as exc:
            raise _UnprovenDirectory from exc
        if len(snapshot) != count:
            raise _UnprovenDirectory
        return snapshot

    def snapshot_dict(self, namespace: dict[str, object]) -> dict[str, object]:
        key = id(namespace)
        if key not in self._dicts:
            count = dict.__len__(namespace)
            # Iteration can traverse deleted entries, so charge table storage too.
            self._charge_namespace(max(dict.__sizeof__(namespace), count * 8))
            snapshot = self._snapshot_items(dict.items(namespace), count)
            self._dicts[key] = namespace, snapshot
        return self._dicts[key][1]

    def _class_namespace(self, owner: type) -> dict[str, object]:
        key = id(owner)
        if key not in self._class_namespaces:
            namespace = _TYPE_DICT(owner)
            count = len(namespace)
            self._charge_namespace((count + 1) * 64)
            self._class_namespaces[key] = (
                owner,
                self._snapshot_items(namespace.items(), count),
            )
        return self._class_namespaces[key][1]

    def _mro(self, obj_type: type) -> tuple[type, ...]:
        key = id(obj_type)
        if key not in self._mros:
            mro = _TYPE_MRO(obj_type)
            for owner in mro:
                self._class_namespace(owner)
            self._mros[key] = obj_type, mro
        return self._mros[key][1]

    def lookup(
        self, obj_type: type, name: str, *, after: type | None = None
    ) -> tuple[bool, object]:
        seen_after = after is None
        for owner in self._mro(obj_type):
            if not seen_after:
                if owner is after:
                    seen_after = True
                continue
            namespace = self._class_namespace(owner)
            if name in namespace:
                return True, namespace[name]
        return False, None

    def _checked_namespace(self, namespace: object) -> dict[str, object]:
        # Function lookup may honor dict-subclass hooks rather than use dict.get.
        if type(namespace) is not dict:
            raise _UnprovenDirectory
        return self.snapshot_dict(namespace)

    def _snapshot_names(self, value: object) -> tuple[str, ...]:
        if (
            type(value) is not tuple
            and type(value) is not frozenset
            and type(value) is not list
            and type(value) is not set
        ):
            raise _UnprovenDirectory
        count = len(value)
        cost = max(count, set.__sizeof__(value) // 16) if type(value) is set else count
        self._charge_elements(cost)
        try:
            # A mutable input can grow after len(); never copy past the limit.
            names = (
                value
                if type(value) is tuple
                else tuple(itertools.islice(value, count + 1))
            )
        except RuntimeError as exc:
            raise _UnprovenDirectory from exc
        if len(names) != count or any(type(name) is not str for name in names):
            raise _UnprovenDirectory
        return names

    def directory(self, obj: object) -> list[str]:
        obj_type = type(obj)
        if obj_type is _DirSuper:
            raise _UnprovenDirectory
        _, member = self.lookup(obj_type, "__dir__")
        if member is object.__dir__:
            # The default implementation looks up both __dict__ and __class__.
            _, getter = self.lookup(obj_type, "__getattribute__")
            _, cls = self.lookup(obj_type, "__class__")
            found_dict, _ = self.lookup(obj_type, "__dict__")
            mro = self._mro(obj_type)
            if (
                (
                    getter is not object.__getattribute__
                    and getter is not types.SimpleNamespace.__getattribute__
                )
                or cls is not object.__dict__["__class__"]
                or any(type(owner) is not type for owner in mro)
            ):
                raise _UnprovenDirectory
            names: set[str] = set()
            if found_dict or self.lookup(obj_type, "__getattr__")[0]:
                inst_dict = self._checked_namespace(
                    _dir_instance_dict(obj, obj_type, self)
                )
                self._charge_elements(len(inst_dict))
                names.update(inst_dict)
            for owner in mro:
                namespace = self._class_namespace(owner)
                self._charge_elements(len(namespace))
                names.update(namespace)
            self._charge_elements(len(names))
            return sorted(names)
        result = self._snapshot_names(
            self.call(_bind_dir_member(member, obj, self), [])
        )
        self._charge_elements(len(result))
        # dir() converts the custom result to a sorted list before returning it.
        return sorted(result)

    def member(self, receiver: object, name: str) -> object:
        if type(receiver) is _DirSuper:
            return receiver.member(name, self)
        obj_type = type(receiver)
        _, getter = self.lookup(obj_type, "__getattribute__")
        if type(getter) is types.FunctionType and not issubclass(obj_type, type):
            # Prove the override's path for this name, never substitute a raw
            # slot read for a normal access that could fall back to __getattr__.
            return self.call(getter, [receiver, name])
        return _dir_member(receiver, name, self)

    def call(self, fn: object, args: list[object]) -> object:
        self._consume()
        if fn is dir and len(args) == 1:
            return self.directory(args[0])
        if fn is object.__getattribute__ and len(args) == 2 and type(args[1]) is str:
            return _dir_member(args[0], args[1], self, explicit=True)
        if len(args) == 1 and (fn is sorted or fn is set or fn is list or fn is tuple):
            names = self._snapshot_names(args[0])
            if fn is not tuple:
                self._charge_elements(len(names))
            if fn is sorted:
                return sorted(names)
            if fn is set:
                return set(names)
            if fn is list:
                return list(names)
            return names
        if type(fn) is functools.partial:
            if fn.keywords:
                raise _UnprovenDirectory
            if _PARTIAL_PLACEHOLDER is not None and any(
                arg is _PARTIAL_PLACEHOLDER for arg in fn.args
            ):
                raise _UnprovenDirectory
            return self.call(fn.func, [*fn.args, *args])
        if type(fn) is types.MethodType:
            args = [fn.__self__, *args]
            fn = fn.__func__
        if type(fn) is not types.FunctionType:
            raise _UnprovenDirectory
        return self._function(fn, args)

    def _consume(self) -> None:
        self.remaining -= 1
        if self.remaining < 0:
            raise _UnprovenDirectory

    def _function(self, fn: types.FunctionType, args: list[object]) -> object:
        code = fn.__code__
        # dis scans bytecode and line data before yielding instructions. On
        # CPython 3.11+, check inline bytecode storage before fetching co_code,
        # which may first materialize a deoptimized copy.
        storage = code.__sizeof__()
        if storage > self.disassembly_bytes_remaining:
            raise _UnprovenDirectory
        self.disassembly_bytes_remaining -= (
            max(storage, len(code.co_code))
            + len(code.co_linetable)
            + len(getattr(code, "co_exceptiontable", b""))
        )
        if self.disassembly_bytes_remaining < 0:
            raise _UnprovenDirectory
        positional = code.co_varnames[: code.co_argcount]
        raw_defaults = fn.__defaults__
        if raw_defaults is None:
            defaults: tuple[object, ...] = ()
        elif type(raw_defaults) is tuple:
            defaults = raw_defaults
        else:
            raise _UnprovenDirectory
        if not len(positional) - len(defaults) <= len(args) <= len(positional):
            raise _UnprovenDirectory
        missing = len(positional) - len(args)
        if missing:
            args = [*args, *defaults[-missing:]]
        locals_ = dict(zip(positional, args))
        if code.co_kwonlyargcount:
            kwdefaults = fn.__kwdefaults__
            if kwdefaults is None:
                raise _UnprovenDirectory
            kwdefaults = self.snapshot_dict(kwdefaults)
            for name in code.co_varnames[
                code.co_argcount : code.co_argcount + code.co_kwonlyargcount
            ]:
                value = kwdefaults.get(name, _DIR_MISSING)
                if value is _DIR_MISSING:
                    raise _UnprovenDirectory
                locals_[name] = value
        globals_ = builtins_ = None
        raw_closure = fn.__closure__
        if raw_closure is None:
            closure: tuple[types.CellType, ...] = ()
        elif type(raw_closure) is tuple:
            closure = raw_closure
        else:
            raise _UnprovenDirectory
        cells = dict(zip(code.co_freevars, closure))
        raw_consts = code.co_consts
        if type(raw_consts) is not tuple:
            raise _UnprovenDirectory
        _check_dir_consts(raw_consts, [256])
        stack: list[object] = []
        # Keep strong references so only checker-built containers can be updated.
        owned_collections: dict[int, list[str] | set[str]] = {}
        instructions = list(
            itertools.islice(dis.get_instructions(code), self.remaining + 1)
        )
        if len(instructions) > self.remaining:
            raise _UnprovenDirectory
        offsets = {inst.offset: index for index, inst in enumerate(instructions)}
        pc = 0
        while pc < len(instructions):
            self._consume()
            inst = instructions[pc]
            pc += 1
            op, val = inst.opname, inst.argval
            if op in {
                "RESUME",
                "COPY_FREE_VARS",
                "NOP",
                "NOT_TAKEN",
                "PRECALL",
                "PUSH_NULL",
            }:
                # The checker uses bound methods, so CPython's call markers
                # and their version-dependent positions are not needed.
                continue
            if op in {"LOAD_CONST", "LOAD_SMALL_INT"}:
                stack.append(val)
            elif op == "LOAD_GLOBAL":
                if globals_ is None:
                    globals_ = self._checked_namespace(fn.__globals__)
                value = globals_.get(val, _DIR_MISSING)
                if value is _DIR_MISSING:
                    if builtins_ is None:
                        builtins_ = self._checked_namespace(fn.__builtins__)
                    value = builtins_.get(val, _DIR_MISSING)
                if value is _DIR_MISSING:
                    raise _UnprovenDirectory
                stack.append(value)
            elif op in {"LOAD_FAST", "LOAD_FAST_CHECK", "LOAD_FAST_BORROW"}:
                stack.append(locals_[val])
            elif op in {"LOAD_FAST_LOAD_FAST", "LOAD_FAST_BORROW_LOAD_FAST_BORROW"}:
                stack.extend(locals_[name] for name in val)
            elif op == "STORE_FAST":
                locals_[val] = stack.pop()
            elif op == "STORE_FAST_LOAD_FAST":
                store, load = val
                locals_[store] = stack.pop()
                stack.append(locals_[load])
            elif op == "STORE_FAST_STORE_FAST":
                first, second = val
                locals_[first] = stack.pop()
                locals_[second] = stack.pop()
            elif op == "ROT_TWO":
                if len(stack) < 2:
                    raise _UnprovenDirectory
                stack[-2], stack[-1] = stack[-1], stack[-2]
            elif op == "LOAD_DEREF":
                try:
                    stack.append(cells[val].cell_contents)
                except ValueError as exc:
                    raise _UnprovenDirectory from exc
            elif op in {"LOAD_ATTR", "LOAD_METHOD"}:
                stack.append(self.member(stack.pop(), val))
            elif op == "LOAD_SUPER_ATTR":
                receiver, owner, factory = stack.pop(), stack.pop(), stack.pop()
                if (
                    factory is not super
                    or type(owner) is not type
                    or (inst.arg or 0) & 2
                ):
                    raise _UnprovenDirectory
                stack.append(_DirSuper(owner, receiver).member(val, self))
            elif op in {"CALL", "CALL_FUNCTION", "CALL_METHOD"}:
                count = inst.arg or 0
                passed = stack[len(stack) - count :]
                del stack[len(stack) - count :]
                callee = stack.pop()
                if (
                    callee is super
                    and not passed
                    and positional
                    and "__class__" in cells
                ):
                    try:
                        owner = cells["__class__"].cell_contents
                    except ValueError as exc:
                        raise _UnprovenDirectory from exc
                    if type(owner) is not type:
                        raise _UnprovenDirectory
                    stack.append(_DirSuper(owner, locals_[positional[0]]))
                else:
                    stack.append(self.call(callee, passed))
            elif op == "COMPARE_OP" and val == "==":
                right, left = stack.pop(), stack.pop()
                if type(left) is not str or type(right) is not str:
                    raise _UnprovenDirectory
                stack.append(left == right)
            elif op == "CONTAINS_OP":
                names, name = stack.pop(), stack.pop()
                if type(name) is not str:
                    raise _UnprovenDirectory
                stack.append((name in self._snapshot_names(names)) != bool(inst.arg))
            elif op in {"POP_JUMP_IF_FALSE", "POP_JUMP_FORWARD_IF_FALSE"}:
                # This covers getters that special-case a string name and
                # otherwise delegate. Never ask an opaque value for its truth.
                condition = stack.pop()
                if type(condition) is not bool:
                    raise _UnprovenDirectory
                if not condition:
                    pc = offsets[val]
            elif op in {"BUILD_LIST", "BUILD_TUPLE", "BUILD_SET"}:
                count = inst.arg or 0
                self._charge_elements(2 * count)
                start = len(stack) - count
                values = self._snapshot_names(stack[start:])
                build = {"BUILD_LIST": list, "BUILD_TUPLE": tuple, "BUILD_SET": set}[op]
                collection = build(values)
                if type(collection) is list or type(collection) is set:
                    owned_collections[id(collection)] = collection
                stack[start:] = [collection]
            elif op in {"LIST_EXTEND", "SET_UPDATE"}:
                values = stack.pop()
                depth = inst.arg or 0
                if not depth:
                    raise _UnprovenDirectory
                names = self._snapshot_names(values)
                self._charge_elements(len(names))
                collection = owned_collections.get(id(stack[-depth]))
                if op == "LIST_EXTEND" and type(collection) is list:
                    collection.extend(names)
                elif op == "SET_UPDATE" and type(collection) is set:
                    collection.update(names)
                else:
                    raise _UnprovenDirectory
            elif op in {"BINARY_OP", "BINARY_OR", "BINARY_ADD"}:
                right, left = stack.pop(), stack.pop()
                collection_type = type(left)
                operator = {"BINARY_OR": "|", "BINARY_ADD": "+"}.get(op, inst.argrepr)
                if type(right) is not collection_type or not (
                    (operator == "|" and collection_type is set)
                    or (
                        operator == "+"
                        and (collection_type is list or collection_type is tuple)
                    )
                ):
                    raise _UnprovenDirectory
                left_names = self._snapshot_names(left)
                right_names = (
                    left_names if right is left else self._snapshot_names(right)
                )
                self._charge_elements(len(left_names) + len(right_names))
                if collection_type is set:
                    combined_set = set(left_names)
                    combined_set.update(right_names)
                    stack.append(combined_set)
                elif collection_type is list:
                    combined_list = list(left_names)
                    combined_list.extend(right_names)
                    stack.append(combined_list)
                else:
                    stack.append(left_names + right_names)
            elif op == "RETURN_VALUE":
                return stack.pop()
            elif op == "RETURN_CONST":
                return val
            else:
                raise _UnprovenDirectory
        raise _UnprovenDirectory


def _safe_custom_dir(obj: object) -> list[str] | None:
    try:
        return _DirectoryCheck().directory(obj)
    except (_UnprovenDirectory, IndexError, KeyError):
        return None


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
    """Return attribute names, avoiding known dynamic fallback during enumeration."""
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
        # DECISION: A custom directory that delegates to object.__dir__ looks up
        # __dict__ dynamically and would trigger __getattr__ when no __dict__ is
        # available. If we must skip it, don't guess names: reading those
        # attributes might execute getters the directory excludes.
        # A custom directory is also skipped if its receiver lookups or calls
        # cannot be verified without invoking user code.
        if inst_dict is None:
            custom_names = _safe_custom_dir(obj)
            return () if custom_names is None else custom_names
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

    def __init__(self, value: Iterable, *, show_length: bool = True):
        super().__init__(value, show_length=show_length)
        self.indexable = isinstance(value, Sequence) and not isinstance(value, Set)
        if type(value) is memoryview:
            self.editable = not value.readonly
        else:
            self.editable = self.indexable and isinstance(value, MutableSequence)
        self._sized = isinstance(value, Sized)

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
            yield IterableChildObject(
                i, item, indexable=self.indexable, sized=self._sized, editable=self.editable
            )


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
        self.editable = isinstance(value, MutableMapping)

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

    def matching_keys(
        self, name: str, format: ValueFormat, *, name_format: ValueFormat | None = None
    ) -> list[object]:
        formats = [format]
        if name_format is not None and name_format not in formats:
            formats.append(name_format)
        for candidate in tuple(formats):
            alternative = dataclasses.replace(candidate, hex=not candidate.hex)
            if alternative not in formats:
                formats.append(alternative)
        default = ValueFormat()
        if default not in formats:
            formats.append(default)
        matches = []
        for key in self._iter_keys():
            child = IndexedChildObject(key, None, use_brackets=False)
            if any(child.display_name(candidate) == name for candidate in formats):
                matches.append(key)
                if len(matches) == 2:
                    break
        return matches

    def _make_child(self, key: object) -> IndexedChildObject:
        try:
            value = self.value[key]
        except BaseException as exc:
            value = exc
        return IndexedChildObject(
            key, value, use_brackets=False, read_only=not self.editable
        )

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
            yield IndexedChildObject(i, ord(ch), read_only=True)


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
