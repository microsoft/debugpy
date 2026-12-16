# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import dataclasses
import sys
from collections.abc import Iterable
from typing import Literal

from debugpy.common.typing import override
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import (
    CustomChildObject,
    IndexedChildObject,
    LenChildObject,
    NamedChildObject,
    ObjectInspector,
)
from debugpy.server.inspect.repr import ReprBuilder, formatted_repr


PandasKind = Literal["DataFrame", "Series", "Index", "ExtensionDtype"]

_PREVIEW_ROWS = 10
_PREVIEW_COLUMNS = 10


def pandas_kind(value: object) -> PandasKind | None:
    pandas = sys.modules.get("pandas")
    if pandas is None:
        return None
    bases = type.__getattribute__(type(value), "__mro__")
    for kind in ("DataFrame", "Series", "Index"):
        cls = vars(pandas).get(kind)
        if cls is not None and any(base is cls for base in bases):
            return kind
    dtypes = sys.modules.get("pandas.core.dtypes.base")
    if dtypes is not None:
        cls = vars(dtypes).get("ExtensionDtype")
        if cls is not None and any(base is cls for base in bases):
            return "ExtensionDtype"
    return None


class PandasChildObject(IndexedChildObject):
    def __init__(self, position: int, label: object, value: object, kind: PandasKind):
        super().__init__(label, value)
        self.position = position
        self.kind = kind

    @override
    def accessor(self, format: ValueFormat) -> str:
        if self.kind == "DataFrame":
            return f"iloc[:, {self.position}]"
        if self.kind == "Series":
            return f"iloc[{self.position}]"
        return f"[{self.position}]"

    @override
    def display_name(self, format: ValueFormat) -> str:
        position = hex(self.position) if format.hex else str(self.position)
        prefix = f"[{position}]"
        if self.kind == "Index":
            return prefix
        label_format = dataclasses.replace(
            format, max_length=max(0, format.max_length - len(prefix) - 1)
        )
        return f"{prefix} {formatted_repr(self.key, label_format)}"

    @override
    def expr(self, parent_expr: str) -> str:
        separator = "" if self.kind == "Index" else "."
        return f"({parent_expr}){separator}{self.accessor(ValueFormat())}"

    @override
    def presentation_hint(self) -> dict[str, object]:
        return {"attributes": ["readOnly"]}


class PandasMetadataChild(NamedChildObject):
    @override
    def presentation_hint(self) -> dict[str, object]:
        return {"attributes": ["readOnly"]}


class PandasInspector(ObjectInspector):
    def __init__(self, value: object, kind: PandasKind, *, show_length: bool = True):
        super().__init__(value, show_length=show_length)
        self.kind = kind
        if kind == "DataFrame":
            self._attributes = ("columns", "dtypes", "index", "ndim", "shape", "size")
        elif kind == "Series":
            self._attributes = ("dtype", "index", "name", "ndim", "shape", "size")
        elif kind == "Index":
            self._attributes = ("dtype", "name", "names", "ndim", "shape", "size")
        else:
            self._attributes = ("kind", "name", "na_value")
        if kind != "ExtensionDtype" and show_length:
            self._attributes += ("len()",)

    @override
    def indexed_children_count(self) -> int:
        if self.kind == "ExtensionDtype":
            return 0
        if self.kind == "DataFrame":
            return self.value.shape[1]
        return len(self.value)

    @override
    def named_children_count(self) -> int:
        return len(self._attributes)

    @override
    def indexed_children(
        self, start: int = 0, stop: int | None = None
    ) -> Iterable[IndexedChildObject]:
        size = self.indexed_children_count()
        stop = size if stop is None else min(size, stop)
        for position in range(start, stop):
            if self.kind == "DataFrame":
                label = self.value.columns[position]
                item = self.value.iloc[:, position]
            elif self.kind == "Series":
                label = self.value.index[position]
                item = self.value.iloc[position]
            else:
                label = position
                item = self.value[position]
            yield PandasChildObject(position, label, item, self.kind)

    @override
    def named_children(
        self, start: int = 0, stop: int | None = None
    ) -> Iterable[NamedChildObject]:
        for name in self._attributes[start:stop]:
            try:
                child = (
                    LenChildObject(self.value)
                    if name == "len()"
                    else PandasMetadataChild(name, getattr(self.value, name))
                )
            except BaseException as exc:
                child = CustomChildObject(name, exc)
            yield child

    @override
    def all_named_children(self) -> Iterable[tuple[NamedChildObject, str]]:
        for child in self.named_children():
            yield child, "regular"

    def children_page(
        self, indexed: bool, named: bool, start: int, stop: int | None
    ) -> Iterable[NamedChildObject | IndexedChildObject]:
        if indexed:
            size = self.indexed_children_count()
            yield from self.indexed_children(start, stop)
            start = max(0, start - size)
            stop = None if stop is None else max(0, stop - size)
        if named:
            yield from self.named_children(start, stop)


def format_pandas(value: object, builder: ReprBuilder):
    kind = pandas_kind(value)
    if kind == "ExtensionDtype":
        builder.append_text(f"{type(value).__name__}(name=")
        builder.append_object(value.name)
        builder.append_text(")")
        return
    explicit = builder.format.context in ("repl", "clipboard")
    builder.append_text(f"{type(value).__name__}(shape=")
    builder.append_object(value.shape)

    if kind == "DataFrame":
        rows, columns = value.shape
        row_limit = rows if explicit else min(rows, _PREVIEW_ROWS)
        column_limit = columns if explicit else min(columns, _PREVIEW_COLUMNS)
        builder.append_text(", columns=[")
        for column in range(column_limit):
            if column:
                builder.append_text(", ")
            builder.append_object(value.columns[column])
        if column_limit < columns:
            builder.append_text(", ...")
        builder.append_text("], rows={")
        for row in range(row_limit):
            if row:
                builder.append_text(", ")
            builder.append_object(value.index[row])
            builder.append_text(": [")
            for column in range(column_limit):
                if column:
                    builder.append_text(", ")
                builder.append_object(value.iat[row, column])
            if column_limit < columns:
                builder.append_text(", ...")
            builder.append_text("]")
        if row_limit < rows:
            builder.append_text(", ...")
        builder.append_text("})")
    else:
        builder.append_text(", name=")
        builder.append_object(value.name)
        builder.append_text(", dtype=")
        builder.append_object(value.dtype)
        builder.append_text(", data=")
        builder.append_text("{" if kind == "Series" else "[")
        size = len(value)
        limit = size if explicit else min(size, _PREVIEW_ROWS)
        for position in range(limit):
            if position:
                builder.append_text(", ")
            if kind == "Series":
                builder.append_object(value.index[position])
                builder.append_text(": ")
                builder.append_object(value.iat[position])
            else:
                builder.append_object(value[position])
        if limit < size:
            builder.append_text(", ...")
        builder.append_text("})" if kind == "Series" else "])")
