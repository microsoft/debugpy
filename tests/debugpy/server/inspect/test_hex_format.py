# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for hex value formatting and child naming.

These assertions previously lived only inside the live ``test_hex_numbers``
debug session in tests/debugpy/test_evaluate.py, but they exercise pure
rendering logic in ``formatted_repr`` / ``inspect_children`` -- no debugger is
required to verify how ``ValueFormat(hex=True)`` renders containers, how indexed
and keyed children are named, and how the synthetic ``len()`` child is presented.

The live test retains a single wiring smoke that the variables request threads
the requested ``format`` through to this logic; the formatting matrix is owned
here.
"""

from __future__ import annotations

from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import inspect_children
from debugpy.server.inspect.repr import formatted_repr

HEX = ValueFormat(hex=True)


# ---------------------------------------------------------------------------
# Container repr in hex
# ---------------------------------------------------------------------------


def test_hex_scalar():
    assert formatted_repr(100, HEX) == "0x64"


def test_hex_list_repr():
    assert formatted_repr([1, 10, 100], HEX) == "[0x1, 0xa, 0x64]"


def test_hex_dict_repr():
    assert formatted_repr({10: 10, 100: 100, 1000: 1000}, HEX) == (
        "{0xa: 0xa, 0x64: 0x64, 0x3e8: 0x3e8}"
    )


def test_hex_nested_tuple_dict_repr():
    value = {(1, 10, 100): (10000, 100000, 100000)}
    assert formatted_repr(value, HEX) == (
        "{(0x1, 0xa, 0x64): (0x2710, 0x186a0, 0x186a0)}"
    )


# ---------------------------------------------------------------------------
# List children: bare-hex display names, hex values, evaluate-name exprs,
# plus the synthetic len() child.
# ---------------------------------------------------------------------------


def test_hex_list_children():
    inspector = inspect_children([1, 10, 100])

    indexed = list(inspector.indexed_children())
    assert [c.display_name(HEX) for c in indexed] == ["0x0", "0x1", "0x2"]
    assert [formatted_repr(c.value, HEX) for c in indexed] == ["0x1", "0xa", "0x64"]
    assert [c.expr("b") for c in indexed] == ["b[0]", "b[1]", "b[2]"]

    (len_child,) = [c for c in inspector.named_children() if c.name == "len()"]
    assert formatted_repr(len_child.value, HEX) == "0x3"
    assert len_child.expr("b") == "len(b)"
    assert len_child.presentation_hint() == {"attributes": ["readOnly"]}


# ---------------------------------------------------------------------------
# Dict children: key-repr display names (no brackets), hex values, exprs.
# ---------------------------------------------------------------------------


def test_hex_dict_children():
    inspector = inspect_children({10: 10, 100: 100, 1000: 1000})

    indexed = list(inspector.indexed_children())
    assert [c.display_name(HEX) for c in indexed] == ["0xa", "0x64", "0x3e8"]
    assert [formatted_repr(c.value, HEX) for c in indexed] == ["0xa", "0x64", "0x3e8"]
    assert [c.expr("c") for c in indexed] == ["c[10]", "c[100]", "c[1000]"]


def test_hex_dict_with_tuple_key_children():
    value = {(1, 10, 100): (10000, 100000, 100000)}
    inspector = inspect_children(value)

    (item,) = list(inspector.indexed_children())
    assert item.display_name(HEX) == "(0x1, 0xa, 0x64)"
    assert formatted_repr(item.value, HEX) == "(0x2710, 0x186a0, 0x186a0)"
    assert item.expr("d") == "d[(1, 10, 100)]"

    # The tuple value itself exposes hex-named indexed children.
    inner = list(inspect_children(item.value).indexed_children())
    assert [c.display_name(HEX) for c in inner] == ["0x0", "0x1", "0x2"]
    assert [formatted_repr(c.value, HEX) for c in inner] == ["0x2710", "0x186a0", "0x186a0"]
    assert [c.expr("d[(1, 10, 100)]") for c in inner] == [
        "d[(1, 10, 100)][0]",
        "d[(1, 10, 100)][1]",
        "d[(1, 10, 100)][2]",
    ]
