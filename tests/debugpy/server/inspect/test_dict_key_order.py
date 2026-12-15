# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for configurable dictionary/mapping key ordering and paging."""

from __future__ import annotations

from collections import OrderedDict, defaultdict
from collections.abc import Mapping
import math
import types

import pytest

from debugpy.common.configuration import (
    validate_dict_key_order,
    validate_integration_options,
)
from debugpy.server import api, eval as server_eval
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import MappingInspector, inspect_children
from debugpy.server.inspect.repr import formatted_repr

HEX = ValueFormat(hex=True)
DEFAULT_FMT = ValueFormat()


class _FakeFrame:
    def evaluate(self, expr: str):
        return eval(expr)


# ---------------------------------------------------------------------------
# Option validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["insertion", "sorted"])
def test_validate_dict_key_order_accepts_supported_values(value):
    assert validate_dict_key_order(value) == value
    validate_integration_options({"dictKeyOrder": value})


@pytest.mark.parametrize(
    "value",
    [None, True, False, 0, 1, "", "SORTED", "alphabetical", "keys", [], {}],
)
def test_validate_dict_key_order_rejects_invalid_values(value):
    with pytest.raises(ValueError, match="dictKeyOrder"):
        validate_dict_key_order(value)
    with pytest.raises(ValueError, match="dictKeyOrder"):
        validate_integration_options({"dictKeyOrder": value})


# ---------------------------------------------------------------------------
# Insertion vs sorted ordering in MappingInspector
# ---------------------------------------------------------------------------


def test_default_insertion_order_preserved():
    data = {"zeta": 1, "alpha": 2, "middle": 3}
    inspector = inspect_children(data)
    assert isinstance(inspector, MappingInspector)
    children = list(inspector.indexed_children())
    assert [c.key for c in children] == ["zeta", "alpha", "middle"]
    assert [c.value for c in children] == [1, 2, 3]
    assert [c.display_name(DEFAULT_FMT) for c in children] == [
        "'zeta'",
        "'alpha'",
        "'middle'",
    ]
    assert [c.expr("d") for c in children] == ["d['zeta']", "d['alpha']", "d['middle']"]


def test_sorted_string_keys_use_codepoint_order_not_repr_quotes():
    # Naive repr sorting puts "z'a" (double-quoted) before 'alpha' (single-quoted)
    # and 'a!' before 'a' because "'" (39) > "!" (33).
    data = {
        "zeta": 1,
        "z'a": 2,
        "alpha": 3,
        "Beta": 4,
        "a!": 5,
        "a": 6,
    }
    inspector = inspect_children(data, dict_key_order="sorted")
    children = list(inspector.indexed_children())
    assert [c.key for c in children] == ["Beta", "a", "a!", "alpha", "z'a", "zeta"]
    assert [c.value for c in children] == [4, 6, 5, 3, 2, 1]
    assert [
        c.expr("d") for c in children if isinstance(c.key, str) and "'" not in c.key
    ] == [
        "d['Beta']",
        "d['a']",
        "d['a!']",
        "d['alpha']",
        "d['zeta']",
    ]


def test_sorted_numeric_keys_and_special_floats():
    nan1 = float("nan")
    nan2 = float("nan")
    huge = 10**400
    data = {
        nan1: "nan1",
        float("inf"): "inf",
        10: "ten",
        2.5: "two_half",
        -0.5: "neg_half",
        huge: "huge",
        float("-inf"): "neg_inf",
        2: "two",
        False: "false",
        True: "true",
        nan2: "nan2",
        -10: "neg_ten",
    }
    inspector = inspect_children(data, dict_key_order="sorted")
    children = list(inspector.indexed_children())
    expected_values = [
        "neg_inf",
        "neg_ten",
        "neg_half",
        "false",
        "true",
        "two",
        "two_half",
        "ten",
        "huge",
        "inf",
        "nan1",
        "nan2",
    ]
    assert [c.value for c in children] == expected_values
    assert isinstance(children[-2].key, float) and math.isnan(children[-2].key)
    assert isinstance(children[-1].key, float) and math.isnan(children[-1].key)


def test_sorted_hex_format_keeps_numeric_order_and_canonical_expr():
    data = {16: "sixteen", 2: "two", 10: "ten"}
    inspector = inspect_children(data, dict_key_order="sorted")
    children = list(inspector.indexed_children())
    assert [c.key for c in children] == [2, 10, 16]
    assert [c.display_name(HEX) for c in children] == ["0x2", "0xa", "0x10"]
    assert [c.expr("d") for c in children] == ["d[2]", "d[10]", "d[16]"]
    assert [c.value for c in children] == ["two", "ten", "sixteen"]


def test_sorted_mixed_types_and_nested_tuples():
    data = {
        (2, "a"): "t_2_a",
        b"z": "bz",
        "a": "sa",
        None: "none",
        10: "i10",
        (1, "b"): "t_1_b",
        (1, 2): "t_1_2",
        (1,): "t_1",
        b"a": "ba",
        1 + 2j: "complex",
        frozenset({1}): "fset",
    }
    inspector = inspect_children(data, dict_key_order="sorted")
    children = list(inspector.indexed_children())
    assert [c.value for c in children] == [
        "none",
        "i10",
        "sa",
        "ba",
        "bz",
        "t_1",
        "t_1_2",
        "t_1_b",
        "t_2_a",
        "complex",
        "fset",
    ]


def test_sorted_deeply_nested_tuples_do_not_overflow_recursion():
    deep_a: object = "a"
    deep_b: object = "b"
    for _ in range(24):
        deep_a = (deep_a,)
        deep_b = (deep_b,)
    data = {deep_b: "b", deep_a: "a", (1,): "shallow"}
    inspector = inspect_children(data, dict_key_order="sorted")
    children = list(inspector.indexed_children())
    assert [c.value for c in children] == ["shallow", "a", "b"]


def test_sorted_never_invokes_user_comparison_methods():
    comparisons: list[tuple[str, str]] = []

    eq_calls: list[str] = []

    class NoOrder:
        def __init__(self, label: str):
            self.label = label

        def __repr__(self) -> str:
            return f"NoOrder({self.label!r})"

    class ExplodingCompare:
        def __init__(self, label: str):
            self.label = label

        def __repr__(self) -> str:
            return f"Exploding({self.label!r})"

        def __hash__(self) -> int:
            return hash(("Exploding", self.label))

        def __lt__(self, other):
            comparisons.append(("lt", self.label))
            raise RuntimeError("must not compare")

        def __le__(self, other):
            comparisons.append(("le", self.label))
            raise RuntimeError("must not compare")

        def __gt__(self, other):
            comparisons.append(("gt", self.label))
            raise RuntimeError("must not compare")

        def __ge__(self, other):
            comparisons.append(("ge", self.label))
            raise RuntimeError("must not compare")

        def __eq__(self, other):
            eq_calls.append(self.label)
            return self is other

    class EvilInt(int):
        def __lt__(self, other):
            comparisons.append(("int_lt", repr(self)))
            raise RuntimeError("must not compare int subclass")

        def __gt__(self, other):
            comparisons.append(("int_gt", repr(self)))
            raise RuntimeError("must not compare int subclass")

    class EvilStr(str):
        def __lt__(self, other):
            comparisons.append(("str_lt", repr(self)))
            raise RuntimeError("must not compare str subclass")

    class EvilTuple(tuple):
        def __lt__(self, other):
            comparisons.append(("tuple_lt", repr(self)))
            raise RuntimeError("must not compare tuple subclass")

    k_exp_b = ExplodingCompare("b")
    k_exp_a = ExplodingCompare("a")
    k_no_b = NoOrder("b")
    k_no_a = NoOrder("a")
    k_int_2 = EvilInt(2)
    k_int_1 = EvilInt(1)
    k_str_b = EvilStr("b")
    k_str_a = EvilStr("a")
    k_tup = EvilTuple((2, 1))
    k_nested = (1, ExplodingCompare("z"))
    k_nested2 = (1, ExplodingCompare("a"))

    data = {
        k_exp_b: "exp_b",
        k_no_b: "no_b",
        k_int_2: "int_2",
        k_str_b: "str_b",
        k_tup: "tup",
        k_nested: "nested_z",
        k_exp_a: "exp_a",
        k_no_a: "no_a",
        k_int_1: "int_1",
        k_str_a: "str_a",
        k_nested2: "nested_a",
    }
    comparisons.clear()  # Ignore any dict construction equality checks.
    eq_calls.clear()

    inspector = inspect_children(data, dict_key_order="sorted")
    assert isinstance(inspector, MappingInspector)
    # Key sorting itself must not call any ordering dunders or __eq__.
    sorted_keys = inspector.ordered_keys()
    assert comparisons == []
    assert eq_calls == []
    assert len(sorted_keys) == len(data)

    children = list(inspector.indexed_children())

    assert comparisons == []
    assert len(children) == len(data)
    assert {c.value for c in children} == set(data.values())
    # Exact tuple group comes before custom-object rank 5, and inside exact tuples
    # the nested ExplodingCompare keys sort by repr without invoking __lt__.
    assert [c.value for c in children[:2]] == ["nested_a", "nested_z"]
    # Exploding('a') precedes Exploding('b') and NoOrder('a') precedes NoOrder('b').
    values = [c.value for c in children]
    assert values.index("exp_a") < values.index("exp_b")
    assert values.index("no_a") < values.index("no_b")


def test_sorted_handles_broken_repr_and_identical_repr_tiebreak():
    class BrokenRepr:
        def __repr__(self):
            raise RuntimeError("repr exploded")

    class SameRepr:
        def __repr__(self):
            return "SameRepr()"

    first_same = SameRepr()
    second_same = SameRepr()
    broken = BrokenRepr()
    data = {first_same: "first", broken: "broken", second_same: "second"}

    inspector = inspect_children(data, dict_key_order="sorted")
    children = list(inspector.indexed_children())

    assert len(children) == 3
    values = [c.value for c in children]
    assert values.index("first") < values.index("second")
    assert "broken" in values


def test_sorted_applies_to_mapping_subtypes_and_does_not_trigger_defaultdict():
    ordered = OrderedDict([("z", 1), ("a", 2), ("m", 3)])
    assert [
        c.key
        for c in inspect_children(ordered, dict_key_order="sorted").indexed_children()
    ] == ["a", "m", "z"]

    calls = 0

    def factory():
        nonlocal calls
        calls += 1
        return 99

    dd = defaultdict(factory, {"z": 1, "a": 2})
    assert [
        (c.key, c.value)
        for c in inspect_children(dd, dict_key_order="sorted").indexed_children()
    ] == [("a", 2), ("z", 1)]
    assert calls == 0

    proxy = types.MappingProxyType({"z": 1, "a": 2})
    assert [
        c.key
        for c in inspect_children(proxy, dict_key_order="sorted").indexed_children()
    ] == ["a", "z"]

    class CustomMapping(Mapping):
        def __init__(self, items):
            self._items = items

        def __getitem__(self, key):
            return self._items[key]

        def __iter__(self):
            return iter(self._items)

        def __len__(self):
            return len(self._items)

    cm = CustomMapping({"z": 1, "a": 2})
    assert [
        c.key for c in inspect_children(cm, dict_key_order="sorted").indexed_children()
    ] == ["a", "z"]


def test_dict_summary_repr_remains_in_insertion_order():
    data = {"zeta": 1, "alpha": 2, "middle": 3}
    assert formatted_repr(data, DEFAULT_FMT) == "{'zeta': 1, 'alpha': 2, 'middle': 3}"


# ---------------------------------------------------------------------------
# Value container paging, caching, grouping, and invalidation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("page_size", [1, 2, 3, 5])
def test_value_sorted_paging_consistent_across_pages(monkeypatch, grouped, page_size):
    monkeypatch.setitem(
        api._config,
        "variablePresentation",
        {
            "all": "inline",
            "special": "group" if grouped else "inline",
            "protected": "inline",
            "class": "inline",
            "function": "group" if grouped else "inline",
        },
    )

    lookups: list[str] = []
    keys_calls = [0]

    class CountingMapping(Mapping):
        def __init__(self, backing: dict[str, int]):
            self._backing = backing

        def keys(self):
            keys_calls[0] += 1
            return self._backing.keys()

        def __getitem__(self, key: str) -> int:
            lookups.append(key)
            return self._backing[key]

        def __iter__(self):
            return iter(self._backing)

        def __len__(self) -> int:
            return len(self._backing)

    backing = {"zeta": 1, "alpha": 2, "delta": 3, "beta": 4, "gamma": 5, "epsilon": 6}
    mapping = CountingMapping(backing)
    frame = _FakeFrame()
    container = server_eval.Value(
        frame, mapping, DEFAULT_FMT, evaluate_name="m", dict_key_order="sorted"
    )
    try:
        full = list(container.variables({"named", "indexed"}, DEFAULT_FMT, DEFAULT_FMT))
        expected_pairs = [(v.name, v.value, v.evaluate_name) for v in full]

        # Re-page with a fresh Value to check lazy lookup and single keys() snapshot.
        lookups.clear()
        keys_calls[0] = 0
        paged_container = server_eval.Value(
            frame,
            CountingMapping(backing),
            DEFAULT_FMT,
            evaluate_name="m",
            dict_key_order="sorted",
        )
        try:
            paged: list[tuple[str, object, str | None]] = []
            start = 0
            while True:
                page = list(
                    paged_container.variables(
                        {"named", "indexed"},
                        DEFAULT_FMT,
                        DEFAULT_FMT,
                        start=start,
                        count=page_size,
                    )
                )
                if not page:
                    break
                paged.extend((v.name, v.value, v.evaluate_name) for v in page)
                start += len(page)

            assert paged == expected_pairs
            # Ordered keys are snapshotted once per Value container, not re-sorted per page.
            assert keys_calls[0] == 1
            # Each key value was only fetched once across all pages.
            assert lookups == sorted(backing)

            # Pure indexed paging also matches the exact sorted keys.
            indexed_paged: list[tuple[str, object, str | None]] = []
            start = 0
            while True:
                page = list(
                    paged_container.variables(
                        {"indexed"},
                        DEFAULT_FMT,
                        DEFAULT_FMT,
                        start=start,
                        count=page_size,
                    )
                )
                if not page:
                    break
                indexed_paged.extend((v.name, v.value, v.evaluate_name) for v in page)
                start += len(page)

            assert indexed_paged == [
                (repr(k), backing[k], f"m[{k!r}]") for k in sorted(backing)
            ]
            # Still reused the cached sorted key snapshot.
            assert keys_calls[0] == 1
        finally:
            server_eval.VariableContainer.invalidate(frame)
    finally:
        server_eval.VariableContainer.invalidate(frame)


def test_value_set_variable_invalidates_sorted_key_cache():
    data = {"zeta": 1, "middle": 2}
    frame = _FakeFrame()
    container = server_eval.Value(
        frame, data, DEFAULT_FMT, evaluate_name="d", dict_key_order="sorted"
    )
    try:
        before = [
            v.name for v in container.variables({"indexed"}, DEFAULT_FMT, DEFAULT_FMT)
        ]
        assert before == ["'middle'", "'zeta'"]

        container.set_variable("['alpha']", "3", DEFAULT_FMT)

        after = [
            (v.name, v.value)
            for v in container.variables({"indexed"}, DEFAULT_FMT, DEFAULT_FMT)
        ]
        assert after == [("'alpha'", 3), ("'middle'", 2), ("'zeta'", 1)]
    finally:
        server_eval.VariableContainer.invalidate(frame)


def test_value_named_only_filter_does_not_sort_keys():
    class FailIfKeysIterated(Mapping):
        def keys(self):
            raise AssertionError("keys() should not be called for filter={'named'}")

        def __getitem__(self, key):
            raise KeyError(key)

        def __iter__(self):
            raise AssertionError("__iter__() should not be called")

        def __len__(self):
            return 3

    frame = _FakeFrame()
    container = server_eval.Value(
        frame, FailIfKeysIterated(), DEFAULT_FMT, dict_key_order="sorted"
    )
    try:
        named = list(container.variables({"named"}, DEFAULT_FMT, DEFAULT_FMT))
        assert any(v.name == "len()" and v.value == 3 for v in named)
    finally:
        server_eval.VariableContainer.invalidate(frame)
