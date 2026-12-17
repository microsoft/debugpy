# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import functools
import io
import sys
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, cast
from debugpy.common.inspection import VariableFormat, VariableFormatter
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.registry import formatters as custom_formatters
from debugpy.server.errors import DebugpyServerError

if TYPE_CHECKING:
    import numpy


__all__ = ["formatted_repr"]


class ReprTooLongError(DebugpyServerError):
    pass


class ReprBuilder:
    output: io.StringIO

    format: ValueFormat

    path: list[object]
    """
    Path to the current object being inspected, starting from the root object on which
    repr() was called, with each new element corresponding to a single nest() call.
    """

    chars_remaining: int
    """
    How many more characters are allowed in the output.

    Formatters can use this to optimize by appending larger chunks if there is enough
    space left for them. However, this is just a hint, and formatters aren't required
    to truncate their output - the ReprBuilder will take care of that automatically. 
    """

    def __init__(self, format: ValueFormat):
        self.output = io.StringIO()
        self.format = format
        self.path = []
        self.chars_remaining = max(0, self.format.max_length)

    def __str__(self) -> str:
        return self.output.getvalue()

    def append_text(self, text: str):
        if len(text) > self.chars_remaining:
            self.output.write(text[: self.chars_remaining])
            max_length = max(0, self.format.max_length)
            suffix = self.format.truncation_suffix[:max_length]
            self.output.seek(max_length - len(suffix))
            self.output.truncate()
            self.output.write(suffix)
            self.chars_remaining = 0
            raise ReprTooLongError
        self.output.write(text)
        self.chars_remaining -= len(text)

    def append_object(self, value: object):
        circular_ref_marker = self.format.circular_ref_marker
        if circular_ref_marker is not None and any(x is value for x in self.path):
            self.append_text(circular_ref_marker)
            return

        self.path.append(value)
        try:

            def invoke(formatter: VariableFormatter) -> str:
                options = VariableFormat(
                    hex=self.format.hex,
                    max_length=self.chars_remaining,
                    truncation_suffix=self.format.truncation_suffix,
                    circular_ref_marker=self.format.circular_ref_marker,
                    context=self.format.context,
                )
                text = formatter(value, options)
                if not isinstance(text, str):
                    raise TypeError("A variable formatter must return str")
                return str.__str__(text)

            text = custom_formatters.apply(value, invoke)
            if text is not None:
                self.append_text(text)
            elif not (
                self.format.numpy_array_summary != "off"
                and len(self.path) == 1
                and _append_numpy_summary(value, self)
            ):
                get_formatter(value)(value, self)
        finally:
            self.path.pop()


# Use type's descriptors directly rather than looking them up on the metaclass.
_TYPE_MRO = type.__dict__["__mro__"].__get__
_TYPE_DICT = type.__dict__["__dict__"].__get__
_TYPE_MODULE = type.__dict__["__module__"].__get__
_TYPE_QUALNAME = type.__dict__["__qualname__"].__get__


def _type_attribute(value_type: type, name: str):
    for base in _TYPE_MRO(value_type):
        namespace = _TYPE_DICT(base)
        if name in namespace:
            return namespace[name]
    return None


def _format_default_object_without_address(value: object) -> str:
    value_type = type(value)
    module = _TYPE_MODULE(value_type)
    qualname = str.__str__(_TYPE_QUALNAME(value_type))
    # isinstance() can consult the module value's user-defined __class__.
    if not issubclass(type(module), str):
        return f"<{qualname} object>"
    module = str.__str__(module)
    if module == "builtins":
        return f"<{qualname} object>"
    return f"<{module}.{qualname} object>"


def _try_append_default_object_without_address(
    value: object, builder: ReprBuilder, *, use_str: bool = False
) -> bool:
    if builder.format.show_object_address:
        return False
    try:
        value_type = type(value)
        if _type_attribute(value_type, "__repr__") is not object.__repr__:
            return False
        if use_str and _type_attribute(value_type, "__str__") is not object.__str__:
            return False
        builder.append_text(_format_default_object_without_address(value))
    except ReprTooLongError:
        raise
    except BaseException:
        return False
    return True


def format_object(value: object, builder: ReprBuilder):
    if _try_append_default_object_without_address(value, builder):
        return
    try:
        result = repr(value)
    except BaseException as exc:
        try:
            result = f"<repr() error: {exc}>"
        except BaseException:
            result = "<repr() error>"
    builder.append_text(result)


def format_numpy_scalar(value: object, builder: ReprBuilder):
    """Format numpy scalar types using str() for clean display (e.g. '123' not 'np.int32(123)')."""
    if builder.format.hex and hasattr(value, "__int__"):
        text = hex(int(value))
    else:
        # An unmasked 0-d object array delegates str() to its item. A masked
        # array needs str() to preserve the mask, which item() would bypass.
        if (
            not builder.format.show_object_address
            and getattr(getattr(value, "dtype", None), "kind", None) == "O"
            and not getattr(value, "mask", False)
            and _try_append_numpy_cell_without_address(value.item(), builder)
        ):
            return
        text = str(value)
    builder.append_text(text)


_NUMPY_STATISTICS_MAX_ELEMENTS = 4096


def _append_numpy_summary(value: object, builder: ReprBuilder) -> bool:
    ndarray = getattr(sys.modules.get("numpy"), "ndarray", None)
    if ndarray is None or type(value) is not ndarray:
        return False

    array = cast("numpy.ndarray", value)
    dtype = array.dtype
    builder.append_text(f"ndarray(shape={array.shape}, dtype={dtype.name}")
    if builder.format.numpy_array_summary == "statistics":
        if array.size == 0:
            builder.append_text(", statistics skipped: empty array")
        elif array.size > _NUMPY_STATISTICS_MAX_ELEMENTS:
            builder.append_text(
                f", statistics skipped: more than {_NUMPY_STATISTICS_MAX_ELEMENTS} elements"
            )
        elif dtype.kind not in "biuf":
            builder.append_text(", statistics skipped: unsupported dtype")
        else:
            builder.append_text(f", min={array.min()!s}, max={array.max()!s}")
    builder.append_text(")")
    return True


def format_numpy_array(value: object, builder: ReprBuilder):
    """Format numpy ndarrays incrementally with numpy-style nested brackets.

    numpy's own repr()/str() is exponential in the number of dimensions and will
    happily render tens of millions of elements for high-dimensional arrays,
    freezing the Variables pane (microsoft/debugpy#1310, #1494, #1660). Rendering
    element-by-element lets ReprBuilder truncate as soon as max_length is reached,
    so the cost is bounded by max_length regardless of array size or shape.
    """
    builder.append_text("array(")
    _append_numpy_nd(value, builder)
    builder.append_text(")")


def _append_numpy_nd(value: object, builder: ReprBuilder):
    if _try_append_numpy_cell_without_address(value, builder):
        return
    # A numpy scalar (0-d) renders as its value; an array renders as bracketed rows.
    if getattr(value, "ndim", 0) == 0:
        builder.append_text(str(value))
        return
    builder.append_text("[")
    for i, item in enumerate(value):
        if i > 0:
            builder.append_text(", ")
        _append_numpy_nd(item, builder)
    builder.append_text("]")


def format_int(value: int, builder: ReprBuilder):
    fs = "{:#x}" if builder.format.hex else "{}"
    text = fs.format(value)
    builder.append_text(text)


def format_iterable(
    value: Iterable,
    builder: ReprBuilder,
    *,
    prefix: str = None,
    suffix: str = None,
    append_item: Callable[[object], None] | None = None,
):
    if append_item is None:
        append_item = builder.append_object
    if prefix is None:
        prefix = type(value).__name__ + "(("
    builder.append_text(prefix)

    for i, item in enumerate(value):
        if i > 0:
            builder.append_text(", ")
        append_item(item)

    if suffix is None:
        suffix = "))"
    builder.append_text(suffix)


def format_mapping(
    value: Mapping,
    builder: ReprBuilder,
    *,
    prefix: str = None,
    suffix: str = None,
    append_item: Callable[[object], None] | None = None,
):
    if append_item is None:
        append_item = builder.append_object
    if prefix is None:
        prefix = type(value).__name__ + "(("
    builder.append_text(prefix)

    for i, (key, value) in enumerate(value.items()):
        if i > 0:
            builder.append_text(", ")
        append_item(key)
        builder.append_text(": ")
        append_item(value)

    if suffix is None:
        suffix = "))"
    builder.append_text(suffix)


def format_strlike(
    value: str | bytes | bytearray, builder: ReprBuilder, *, prefix: str, suffix: str
):
    builder.append_text(prefix)

    i = 0
    while i < len(value):
        # Optimistically assume that no escaping will be needed.
        chunk_size = max(1, builder.chars_remaining)
        chunk = repr(value[i : i + chunk_size])
        chunk = chunk[len(prefix) : -len(suffix)]
        builder.append_text(chunk)
        i += chunk_size

    builder.append_text(suffix)


def format_tuple(
    value: tuple,
    builder: ReprBuilder,
    *,
    append_item: Callable[[object], None] | None = None,
):
    suffix = ",)" if len(value) == 1 else ")"
    format_iterable(value, builder, prefix="(", suffix=suffix, append_item=append_item)


format_str = functools.partial(format_strlike, prefix="'", suffix="'")

format_bytes = functools.partial(format_strlike, prefix="b'", suffix="'")

format_bytearray = functools.partial(format_strlike, prefix="bytearray(b'", suffix="')")

format_list = functools.partial(format_iterable, prefix="[", suffix="]")

format_set = functools.partial(format_iterable, prefix="{", suffix="}")

format_frozenset = functools.partial(format_iterable, prefix="frozenset({", suffix="})")

format_dict = functools.partial(format_mapping, prefix="{", suffix="}")


_numpy_cell_containers = {
    list: format_list,
    tuple: format_tuple,
    set: format_set,
    frozenset: format_frozenset,
    dict: format_dict,
}


def _try_append_numpy_cell_without_address(value: object, builder: ReprBuilder) -> bool:
    if builder.format.show_object_address:
        return False
    return _try_append_default_object_without_address(
        value, builder, use_str=True
    ) or _try_append_numpy_cell_container(value, builder)


def _try_append_numpy_cell_container(value: object, builder: ReprBuilder) -> bool:
    # Descend only into exact built-in containers. A subclass may provide its
    # own str/repr, and hashing its type could invoke the metaclass.
    value_type = type(value)
    formatter = (
        _numpy_cell_containers.get(value_type) if type(value_type) is type else None
    )
    if formatter is None or not value:
        return False
    if any(item is value for item in builder.path):
        marker = builder.format.circular_ref_marker
        builder.append_text("..." if marker is None else marker)
        return True

    def append_item(item: object):
        # A built-in container uses repr(), not the str() used for a NumPy cell.
        if not _try_append_numpy_cell_container(item, builder):
            format_object(item, builder)

    builder.path.append(value)
    try:
        formatter(value, builder, append_item=append_item)
    finally:
        builder.path.pop()
    return True


Formatter = "Callable[[object, ReprBuilder], None]"

formatters: Mapping[type, Formatter] = {
    int: format_int,
    str: format_str,
    bytes: format_bytes,
    bytearray: format_bytearray,
    tuple: format_tuple,
    list: format_list,
    set: format_set,
    frozenset: format_frozenset,
    dict: format_dict,
}


def get_formatter(value: object) -> Formatter:
    # First let's see if we have a formatter for this specific type. Matching on type
    # here must be exact, i.e. no subtypes. The reason for this is that repr must,
    # insofar as possible, reconstitute the original object if eval'd; but if we use
    # a base class repr for a subclass, evaling it will produce instance of that base
    # class instead. This matters when editing variable values, since repr of the value
    # is the text that user will be editing. So if we show a dict repr for a subclass
    # of dict, and user edits it and saves, the value will be silently overwritten with
    # a plain dict. To avoid data loss, we must always use generic repr in cases where
    # we don't know the type exactly.
    formatter = formatters.get(type(value), None)
    if formatter is not None:
        return formatter

    from debugpy.server.inspect.pandas import format_pandas, pandas_kind

    if pandas_kind(value) is not None:
        return format_pandas

    # Numpy scalar types (int32, float64, etc.) should display clean values.
    # Numpy ndarrays also have .item(), but must NOT be formatted via str()/repr(),
    # which is exponential in the number of dimensions; they are rendered
    # incrementally instead so output stays bounded (microsoft/debugpy#1310).
    try:
        module = type(value).__module__
        if module is not None and module.startswith("numpy") and hasattr(value, "item"):
            if getattr(value, "ndim", 0) == 0:
                return format_numpy_scalar
            return format_numpy_array
    except BaseException:
        pass

    # If there's no specific formatter for this type, pick a generic formatter instead.
    # For this, we do want subtype matching, because those generic formatters produce
    # repr that includes the type name following the standard pattern for those types -
    # so e.g. a Sequence of type T will be formatted as "T((items))".
    # isinstance() consults value.__class__, which can raise for objects with a
    # misbehaving __getattribute__ (see microsoft/debugpy#1832); fall back to the
    # generic object formatter (which guards repr() itself) in that case.
    try:
        if isinstance(value, Mapping):
            return format_mapping
        elif isinstance(value, Iterable):
            return format_iterable
    except BaseException:
        pass
    return format_object


_NONE_TYPE = type(None)


def formatted_repr(value: object, format: ValueFormat) -> str:
    if not custom_formatters.has_entries:
        value_type = type(value)
        max_length = max(0, format.max_length)
        if value_type is int:
            try:
                text = hex(value) if format.hex else str(value)
            except BaseException:
                text = None
            if text is not None and len(text) <= max_length:
                return text
        elif value_type is str:
            if len(value) + 2 <= max_length:
                text = repr(value)
                if text[0] == "'" and len(text) <= max_length:
                    return text
        elif value_type is bool:
            text = "True" if value else "False"
            if len(text) <= max_length:
                return text
        elif value_type is _NONE_TYPE:
            if max_length >= 4:
                return "None"
        elif value_type is float:
            text = repr(value)
            if len(text) <= max_length:
                return text

    builder = ReprBuilder(format)
    try:
        builder.append_object(value)
    except ReprTooLongError:
        pass
    except BaseException as exc:
        try:
            text = f"<error: {exc}>"
        except BaseException:
            text = "<error>"
        try:
            builder.append_text(text)
        except ReprTooLongError:
            pass
    return str(builder)
