# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for __slots__ attribute inspection."""

from __future__ import annotations

from collections.abc import Mapping
import dataclasses

import pytest

from debugpy.server import api, eval as server_eval
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import inspect_children

DEFAULT_FMT = ValueFormat()


class _FakeFrame:
    def evaluate(self, expr: str):
        return eval(expr)


def test_uninitialized_direct_inherited_and_private_slots_omitted():
    class Base:
        __slots__ = ("base_set", "base_unset", "__base_value")

        def __init__(self):
            self.base_set = "base"

    class Child(Base):
        __slots__ = ("child_set", "child_unset", "__child_value")

        def __init__(self):
            super().__init__()
            self.child_set = "child"

    item = Child()
    inspector = inspect_children(item)

    assert [(c.name, c.value) for c in inspector.named_children()] == [
        ("base_set", "base"),
        ("child_set", "child"),
    ]
    assert inspector.named_children_count() == 2

    all_names = {child.name for child, _ in inspector.all_named_children()}
    assert {"base_set", "child_set"} <= all_names
    assert all_names.isdisjoint(
        {"base_unset", "child_unset", "_Base__base_value", "_Child__child_value"}
    )

    # Assigning previously unset slots exposes them; deleting hides them again.
    item.child_unset = 42
    item._Child__child_value = "visible"
    assert [(c.name, c.value) for c in inspector.named_children()] == [
        ("_Child__child_value", "visible"),
        ("base_set", "base"),
        ("child_set", "child"),
        ("child_unset", 42),
    ]
    assert inspector.named_children_count() == 4

    del item.child_unset
    assert [c.name for c in inspector.named_children()] == [
        "_Child__child_value",
        "base_set",
        "child_set",
    ]


def test_mixed_slots_dict_dataclass_and_unmangled_underscore_class():
    class BaseSlots:
        __slots__ = ("slot_set", "slot_unset")

        def __init__(self):
            self.slot_set = 1

    class Mixed(BaseSlots):
        def __init__(self):
            super().__init__()
            self.dynamic_attr = 2

    mixed = Mixed()
    assert [(c.name, c.value) for c in inspect_children(mixed).named_children()] == [
        ("dynamic_attr", 2),
        ("slot_set", 1),
    ]

    @dataclasses.dataclass(slots=True)
    class SlottedDataclass:
        ready: int
        later: int = dataclasses.field(init=False)

    dc = SlottedDataclass(ready=5)
    assert [(c.name, c.value) for c in inspect_children(dc).named_children()] == [
        ("ready", 5)
    ]

    # Leading-underscore-only class names do not mangle __private slot names.
    class _:
        __slots__ = ("__raw", "ok")

        def __init__(self):
            self.ok = 9

    underscored = _()
    all_names = {c.name for c, _ in inspect_children(underscored).all_named_children()}
    assert "ok" in all_names
    assert "__raw" not in all_names


def test_property_call_counts_and_attribute_errors_preserved():
    ok_calls = 0
    broken_calls = 0
    override_calls = 0

    class Base:
        __slots__ = ("unset_slot", "overridden_slot")

    class Derived(Base):
        __slots__ = ("ready",)

        def __init__(self):
            self.ready = 10

        @property
        def ok_prop(self):
            nonlocal ok_calls
            ok_calls += 1
            return 20

        @property
        def broken_prop(self):
            nonlocal broken_calls
            broken_calls += 1
            raise AttributeError("broken property getter")

        @property
        def overridden_slot(self):
            nonlocal override_calls
            override_calls += 1
            raise AttributeError("overridden slot property")

    obj = Derived()
    inspector = inspect_children(obj)

    named = {c.name: c.value for c in inspector.named_children()}
    assert set(named) == {"broken_prop", "ok_prop", "overridden_slot", "ready"}
    assert named["ready"] == 10
    assert named["ok_prop"] == 20
    assert isinstance(named["broken_prop"], AttributeError)
    assert "broken property getter" in str(named["broken_prop"])
    assert isinstance(named["overridden_slot"], AttributeError)
    assert "overridden slot property" in str(named["overridden_slot"])
    assert (ok_calls, broken_calls, override_calls) == (1, 1, 1)

    all_named = {
        c.name: c.value
        for c, cat in inspector.all_named_children()
        if cat not in ("special", "function")
    }
    assert set(all_named) == {"broken_prop", "ok_prop", "overridden_slot", "ready"}
    assert isinstance(all_named["broken_prop"], AttributeError)
    assert isinstance(all_named["overridden_slot"], AttributeError)
    assert (ok_calls, broken_calls, override_calls) == (2, 2, 2)


def test_shadowed_metaclass_dict_and_guarded_getattribute_on_initialized_slot():
    class ShadowMeta(type):
        @property
        def __dict__(cls):
            return dict(type.__dict__["__dict__"].__get__(cls))

    class ShadowSlotted(metaclass=ShadowMeta):
        __slots__ = ("ready", "unset")

        def __init__(self):
            self.ready = 7

    shadow = ShadowSlotted()
    assert [(c.name, c.value) for c in inspect_children(shadow).named_children()] == [
        ("ready", 7)
    ]

    class GuardedSlots:
        __slots__ = ("allowed", "denied_but_set", "unset")

        def __init__(self):
            object.__setattr__(self, "allowed", 1)
            object.__setattr__(self, "denied_but_set", 2)

        def __getattribute__(self, name):
            if name == "denied_but_set":
                raise AttributeError("slot access denied")
            return object.__getattribute__(self, name)

    guarded = GuardedSlots()
    children = {c.name: c.value for c in inspect_children(guarded).named_children()}
    assert set(children) == {"allowed", "denied_but_set"}
    assert children["allowed"] == 1
    assert isinstance(children["denied_but_set"], AttributeError)
    assert "slot access denied" in str(children["denied_but_set"])


def test_slotted_mapping_subclass_omits_uninitialized_slots():
    class SlottedMapping(Mapping):
        __slots__ = ("_data", "label", "unset_meta")

        def __init__(self, data: dict[str, int]):
            self._data = data
            self.label = "primary"

        def __getitem__(self, key: str) -> int:
            return self._data[key]

        def __iter__(self):
            return iter(self._data)

        def __len__(self) -> int:
            return len(self._data)

    mapping = SlottedMapping({"k": 1})
    inspector = inspect_children(mapping)
    assert [(c.key, c.value) for c in inspector.indexed_children()] == [("k", 1)]
    named = {c.name: c.value for c in inspector.named_children()}
    assert "unset_meta" not in named
    assert named["label"] == "primary"
    assert named["len()"] == 1


@pytest.mark.parametrize("grouped", [False, True])
def test_value_container_counts_and_presentation_modes(monkeypatch, grouped):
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

    class AllUnassigned:
        __slots__ = ("a", "b")

    class Partial:
        __slots__ = ("a", "b", "__value")

        def __init__(self):
            self.a = 1

    frame = _FakeFrame()
    try:
        empty = AllUnassigned()
        empty_val = server_eval.Value(frame, empty, DEFAULT_FMT, evaluate_name="empty")
        empty_state = empty_val.__getstate__()
        assert empty_state["variablesReference"] == 0
        assert "namedVariables" not in empty_state

        empty.a = 99
        assigned_state = server_eval.Value(
            frame, empty, DEFAULT_FMT, evaluate_name="empty"
        ).__getstate__()
        assert assigned_state["variablesReference"] > 0
        assert assigned_state["namedVariables"] == 1

        partial = Partial()
        partial_val = server_eval.Value(frame, partial, DEFAULT_FMT, evaluate_name="p")
        partial_state = partial_val.__getstate__()
        assert partial_state["namedVariables"] == 1

        vars_list = list(partial_val.variables({"named"}, DEFAULT_FMT, DEFAULT_FMT))
        non_group_vars = [
            (v.name, v.value)
            for v in vars_list
            if not isinstance(v, server_eval.SpecialVariablesContainer)
        ]
        assert non_group_vars == [("a", 1)]
    finally:
        server_eval.VariableContainer.invalidate(frame)
