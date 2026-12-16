# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import re

import pytest

from debugpy.common.configuration import (
    validate_integration_options,
    validate_variable_presentation,
)
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import inspect_children
from debugpy.server.inspect.repr import ReprBuilder, format_object, formatted_repr

HEX_ADDRESS_RE = re.compile(r" at 0x[0-9a-fA-F]+>$")


def test_validate_variable_presentation():
    assert validate_variable_presentation({}) == {}
    valid = {
        "all": "hide",
        "protected": "inline",
        "showLength": False,
        "showObjectAddress": False,
    }
    assert validate_variable_presentation(valid) == valid
    validate_integration_options({"variablePresentation": valid})

    with pytest.raises(ValueError, match="variablePresentation"):
        validate_variable_presentation("hide")

    for key in ("showLength", "showObjectAddress"):
        for bad in ("false", 0, 1, None, []):
            with pytest.raises(ValueError, match=f"variablePresentation\\.{key}"):
                validate_variable_presentation({key: bad})


def test_inspect_children_show_length_toggle():
    class SizedBox:
        def __init__(self):
            self.label = "box"

        def __len__(self):
            return 3

    for container, expected_indexed in (
        ([10, 20], ["[0]", "[1]"]),
        ({"a": 1, "b": 2}, ["'a'", "'b'"]),
        ((10, 20), ["[0]", "[1]"]),
    ):
        default_inspector = inspect_children(container)
        default_names = [
            child.display_name(ValueFormat()) for child in default_inspector.children()
        ]
        assert "len()" in default_names
        assert default_inspector.named_children_count() == 1

        hidden_inspector = inspect_children(container, show_length=False)
        hidden_names = [
            child.display_name(ValueFormat()) for child in hidden_inspector.children()
        ]
        assert "len()" not in hidden_names
        assert hidden_inspector.named_children_count() == 0
        assert hidden_names == expected_indexed

    box = SizedBox()
    box_default = [
        child.display_name(ValueFormat()) for child in inspect_children(box).children()
    ]
    assert "label" in box_default
    assert "len()" in box_default

    box_hidden = [
        child.display_name(ValueFormat())
        for child in inspect_children(box, show_length=False).children()
    ]
    assert "label" in box_hidden
    assert "len()" not in box_hidden


def test_formatted_repr_show_object_address():
    class Plain:
        pass

    class Derived(Plain):
        pass

    class Outer:
        class Inner:
            pass

    class CustomRepr:
        def __repr__(self):
            return "<CustomRepr object at 0x12345678>"

    class HostileGetAttribute:
        def __getattribute__(self, name):
            raise RuntimeError("must not be called")

    plain = Plain()
    derived = Derived()
    inner = Outer.Inner()
    custom = CustomRepr()
    hostile = HostileGetAttribute()
    builtin_obj = object()

    default_fmt = ValueFormat()
    no_addr_fmt = ValueFormat(show_object_address=False)

    assert HEX_ADDRESS_RE.search(formatted_repr(plain, default_fmt))
    assert HEX_ADDRESS_RE.search(formatted_repr(builtin_obj, default_fmt))

    plain_no_addr = formatted_repr(plain, no_addr_fmt)
    assert not HEX_ADDRESS_RE.search(plain_no_addr)
    assert plain_no_addr == f"<{Plain.__module__}.{Plain.__qualname__} object>"

    derived_no_addr = formatted_repr(derived, no_addr_fmt)
    assert derived_no_addr == f"<{Derived.__module__}.{Derived.__qualname__} object>"

    inner_no_addr = formatted_repr(inner, no_addr_fmt)
    assert (
        inner_no_addr == f"<{Outer.Inner.__module__}.{Outer.Inner.__qualname__} object>"
    )

    assert formatted_repr(builtin_obj, no_addr_fmt) == "<object object>"

    # User-defined __repr__ must never be rewritten even when it looks like a hex address.
    assert formatted_repr(custom, default_fmt) == "<CustomRepr object at 0x12345678>"
    assert formatted_repr(custom, no_addr_fmt) == "<CustomRepr object at 0x12345678>"

    # Checking default object.__repr__ must not invoke user __getattribute__.
    hostile_no_addr = formatted_repr(hostile, no_addr_fmt)
    assert (
        hostile_no_addr
        == f"<{HostileGetAttribute.__module__}.{HostileGetAttribute.__qualname__} object>"
    )

    # Nested containers also respect show_object_address for plain objects only.
    nested = formatted_repr([plain, custom], no_addr_fmt)
    assert plain_no_addr in nested
    assert "<CustomRepr object at 0x12345678>" in nested


def test_default_repr_uses_type_metadata_not_metaclass_properties():
    reads = []

    class Metadata(type):
        @property
        def __mro__(cls):
            reads.append("mro")
            return type.mro(cls)

        @property
        def __dict__(cls):
            reads.append("dict")
            return type.__dict__["__dict__"].__get__(cls)

        @property
        def __module__(cls):
            reads.append("module")
            return "display_alias"

    class Plain(metaclass=Metadata):
        pass

    class Custom(Plain):
        def __repr__(self):
            return "custom"

    reads.clear()
    for value, expected in (
        (Plain(), f"<{__name__}.{Plain.__qualname__} object>"),
        (Custom(), "custom"),
    ):
        builder = ReprBuilder(ValueFormat(show_object_address=False))
        format_object(value, builder)
        assert str(builder) == expected

    assert reads == []


def test_default_repr_ignores_non_string_module_without_inspecting_it():
    reads = []

    class ModuleAlias:
        @property
        def __class__(self):
            reads.append("__class__")
            return str

    class Plain:
        pass

    Plain.__module__ = ModuleAlias()
    fmt = ValueFormat(show_object_address=False)
    assert formatted_repr(Plain(), fmt) == f"<{Plain.__qualname__} object>"
    assert reads == []
