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
from debugpy.server.inspect.children import (
    ObjectInspector,
    inspect_children,
    is_tensor_like,
)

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


@pytest.mark.parametrize("grouped", [False, True])
def test_dynamic_getattr_not_invoked_during_inspection(monkeypatch, grouped):
    import threading
    import types

    from debugpy.common.util import is_debugpy_thread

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

    class DynamicThread(threading.Thread):
        def __init__(self):
            super().__init__()
            self._calls = []
            self.label = "worker"

        def __getattr__(self, name):
            self._calls.append(name)
            raise AttributeError(name)

    class Holder:
        def __init__(self, worker):
            self.worker = worker

    class SlottedDynamic:
        __slots__ = ("_calls", "ready", "unset")

        def __init__(self):
            self._calls = []
            self.ready = 1

        def __getattr__(self, name):
            self._calls.append(name)
            raise AttributeError(name)

    class CustomDirDynamic:
        def __init__(self):
            self._calls = []
            self.concrete = 7

        def __dir__(self):
            return ["concrete", "virtual_attr"]

        def __getattr__(self, name):
            self._calls.append(name)
            raise AttributeError(name)

    dyn_mod = types.ModuleType("dyn_mod")
    dyn_mod.__file__ = "dyn_mod.py"
    mod_calls: list[str] = []
    dyn_mod.concrete = 123

    def _mod_getattr(name):
        mod_calls.append(name)
        raise AttributeError(name)

    dyn_mod.__getattr__ = _mod_getattr  # type: ignore[attr-defined]
    dyn_mod.__dir__ = lambda: ["concrete", "lazy_symbol"]  # type: ignore[attr-defined]

    frame = _FakeFrame()
    try:
        worker = DynamicThread()
        holder = Holder(worker)
        holder_val = server_eval.Value(frame, holder, DEFAULT_FMT, evaluate_name="h")
        _ = holder_val.__getstate__()
        for child in holder_val.variables({"named", "indexed"}, DEFAULT_FMT, DEFAULT_FMT):
            _ = child.__getstate__()
        assert worker._calls == []
        assert is_debugpy_thread(worker) is False
        assert worker._calls == []

        slotted = SlottedDynamic()
        slotted_val = server_eval.Value(frame, slotted, DEFAULT_FMT, evaluate_name="s")
        _ = slotted_val.__getstate__()
        slotted_names = [
            v.name
            for v in slotted_val.variables({"named"}, DEFAULT_FMT, DEFAULT_FMT)
            if not isinstance(v, server_eval.SpecialVariablesContainer)
        ]
        assert "ready" in slotted_names
        assert "unset" not in slotted_names
        assert slotted._calls == []

        custom_dir = CustomDirDynamic()
        custom_val = server_eval.Value(
            frame, custom_dir, DEFAULT_FMT, evaluate_name="c"
        )
        _ = custom_val.__getstate__()
        custom_names = [
            v.name
            for v in custom_val.variables({"named"}, DEFAULT_FMT, DEFAULT_FMT)
            if not isinstance(v, server_eval.SpecialVariablesContainer)
        ]
        assert "concrete" in custom_names
        assert "virtual_attr" not in custom_names
        assert custom_dir._calls == []

        mod_val = server_eval.Value(frame, dyn_mod, DEFAULT_FMT, evaluate_name="m")
        _ = mod_val.__getstate__()
        mod_names = [
            v.name
            for v in mod_val.variables({"named"}, DEFAULT_FMT, DEFAULT_FMT)
            if not isinstance(v, server_eval.SpecialVariablesContainer)
        ]
        assert "concrete" in mod_names
        assert "lazy_symbol" not in mod_names
        assert mod_calls == []
    finally:
        server_eval.VariableContainer.invalidate(frame)


def test_dynamic_getattr_edge_cases():
    import types

    # 1. Hostile __class__ property must not escape child inspection.
    class HostileClassAttr:
        @property
        def __class__(self):
            raise RuntimeError("boom")

        @property
        def missing(self):
            raise AttributeError("missing")

        def __init__(self):
            self.ok = 1

        def __dir__(self):
            return ["missing", "ok"]

    hostile = HostileClassAttr()
    hostile_named = {c.name: c.value for c in inspect_children(hostile).named_children()}
    assert hostile_named["ok"] == 1

    # 2. ModuleType subclass whose __getattribute__ calls super() must not reach
    #    PEP 562 __getattr__ for dynamic-only names or tensor-metadata probing.
    sub_mod_calls: list[str] = []

    class SubModule(types.ModuleType):
        def __getattribute__(self, name):
            return super().__getattribute__(name)

    sub_mod = SubModule("sub_mod")
    sub_mod.__file__ = "sub_mod.py"
    sub_mod.concrete = 99
    sub_mod.__getattr__ = lambda name: (sub_mod_calls.append(name), f"dyn:{name}")[1]  # type: ignore[attr-defined]
    sub_mod.__dir__ = lambda: ["concrete", "lazy_attr"]  # type: ignore[attr-defined]

    sub_named = {c.name: c.value for c in inspect_children(sub_mod).named_children()}
    assert isinstance(sub_named["concrete"], AttributeError)
    assert "unavailable" in str(sub_named["concrete"])
    assert "lazy_attr" not in sub_named
    assert is_tensor_like(sub_mod) is False
    assert sub_mod_calls == []

    # 3. staticmethod / classmethod __getattribute__ descriptors bind properly.
    class StaticGetAttr:
        @staticmethod
        def __getattribute__(name):
            if name == "answer":
                return 42
            raise AttributeError(name)

        def __dir__(self):
            return ["answer"]

    static_named = {
        c.name: c.value for c in inspect_children(StaticGetAttr()).named_children()
    }
    assert static_named["answer"] == 42

    class ClassGetAttr:
        token = "cls-ok"

        @classmethod
        def __getattribute__(cls, name):
            if name == "token":
                return cls.__dict__["token"]
            raise AttributeError(name)

        def __dir__(self):
            return ["token"]

    cls_named = {
        c.name: c.value for c in inspect_children(ClassGetAttr()).named_children()
    }
    assert cls_named["token"] == "cls-ok"

    # 4. Proxy with custom __getattribute__ forwarding __dict__ preserves wrapped fields
    #    while still not triggering __getattr__.
    proxy_calls: list[str] = []

    class Target:
        def __init__(self):
            self.wrapped_field = "hello"

    class Proxy:
        __slots__ = ("_target",)

        def __init__(self, target):
            object.__setattr__(self, "_target", target)

        def __getattribute__(self, name):
            target = object.__getattribute__(self, "_target")
            if name == "__dict__":
                return object.__getattribute__(target, "__dict__")
            target_dict = object.__getattribute__(target, "__dict__")
            if name in target_dict:
                return target_dict[name]
            return object.__getattribute__(self, name)

        def __getattr__(self, name):
            proxy_calls.append(name)
            raise AttributeError(name)

    proxy = Proxy(Target())
    proxy_named = {c.name: c.value for c in inspect_children(proxy).named_children()}
    assert proxy_named["wrapped_field"] == "hello"
    assert proxy_calls == []


def test_inspection_does_not_compare_metaclasses():
    class Meta(type):
        def __eq__(self, other):
            pytest.fail("inspection compared two classes")

        __hash__ = type.__hash__

    class Tensor(metaclass=Meta):
        shape = (2,)
        dtype = "float32"

        def __getattr__(self, name):
            pytest.fail(f"inspection ran __getattr__ for {name}")

    tensor = Tensor()
    inspector = ObjectInspector(tensor)
    assert {c.name: c.value for c in inspector.named_children()}["shape"] == (2,)
    assert {c.name: c.value for c, _ in inspector.all_named_children()}["dtype"] == (
        "float32"
    )
    assert is_tensor_like(tensor)


@pytest.mark.parametrize("use_override", [False, True])
def test_module_descriptor_error_does_not_call_module_getattr(use_override):
    from types import ModuleType

    class Module(ModuleType):
        @property
        def shape(self):
            raise AttributeError("shape not ready")

    class DelegatingModule(Module):
        def __getattribute__(self, name):
            return super().__getattribute__(name)

    calls = []

    def module_getattr(name):
        calls.append(name)
        return (2,)

    module = (DelegatingModule if use_override else Module)("test_module")
    module.__getattr__ = module_getattr  # type: ignore[attr-defined]
    module.__dir__ = lambda: ["dtype", "shape"]  # type: ignore[attr-defined]
    module.dtype = "float32"  # type: ignore[attr-defined]

    inspector = ObjectInspector(module)
    for children in (
        inspector.named_children(),
        (c for c, _ in inspector.all_named_children()),
    ):
        attrs = {c.name: c.value for c in children}
        assert isinstance(attrs["shape"], AttributeError)
        if use_override:
            assert isinstance(attrs["dtype"], AttributeError)
            assert "unavailable" in str(attrs["shape"])
        else:
            assert attrs["dtype"] == "float32"
            assert str(attrs["shape"]) == "shape not ready"
    assert not is_tensor_like(module)
    assert calls == []
    assert module.shape == (2,)
    assert calls == ["shape"]


@pytest.mark.parametrize("custom_dir", [False, True])
def test_module_override_does_not_display_backing_value(custom_dir):
    from types import ModuleType

    override_calls = []
    fallback_calls = []

    class Module(ModuleType):
        def __getattribute__(self, name):
            override_calls.append(name)
            if name == "answer":
                return 42
            return super().__getattribute__(name)

    def module_getattr(name):
        fallback_calls.append(name)
        raise AttributeError(name)

    module = Module("test_module")
    module.answer = 1  # type: ignore[attr-defined]
    module.hidden = 2  # type: ignore[attr-defined]
    module.__getattr__ = module_getattr  # type: ignore[attr-defined]
    if custom_dir:
        module.__dir__ = lambda: ["answer", "lazy"]  # type: ignore[attr-defined]

    inspector = ObjectInspector(module)
    for children in (
        inspector.named_children(),
        (c for c, _ in inspector.all_named_children()),
    ):
        attrs = {c.name: c.value for c in children}
        assert isinstance(attrs["answer"], AttributeError)
        assert "unavailable" in str(attrs["answer"])
        assert "lazy" not in attrs
        assert ("hidden" in attrs) is not custom_dir
    assert override_calls == fallback_calls == []

    assert module.answer == 42
    del module.__getattr__
    assert {c.name: c.value for c in inspector.named_children()}["answer"] == 42


def test_delegating_dir_on_slotted_object_does_not_call_getattr():
    calls = []

    class Slotted:
        __slots__ = ("ready", "unset")

        def __init__(self):
            self.ready = 7

        def __dir__(self):
            return super().__dir__()

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    obj = Slotted()
    inspector = ObjectInspector(obj)
    assert not list(inspector.named_children())
    assert not list(inspector.all_named_children())
    assert obj.ready == 7
    assert calls == []


def test_skipped_custom_directory_does_not_expose_hidden_getter():
    calls = []

    class Slotted:
        __slots__ = ()

        def __dir__(self):
            return ["visible"]

        def __getattribute__(self, name):
            if name == "visible":
                return 7
            return object.__getattribute__(self, name)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

        @property
        def hidden(self):
            calls.append("hidden getter")
            return 9

    obj = Slotted()
    assert dir(obj) == ["visible"]
    assert obj.visible == 7  # type: ignore[attr-defined]
    inspector = ObjectInspector(obj)
    assert not list(inspector.named_children())
    assert not list(inspector.all_named_children())
    assert calls == []


def test_inspection_lists_proxy_and_forwarded_class_attributes():
    calls = []

    class Target:
        def __init__(self):
            self.field = 4

        @property
        def property_value(self):
            return 6

    class Proxy:
        __slots__ = ("_target",)
        label = "own"

        def __init__(self):
            self._target = Target()

        def __getattribute__(self, name):
            if name in {"__class__", "__dict__", "field", "property_value"}:
                return getattr(object.__getattribute__(self, "_target"), name)
            return object.__getattribute__(self, name)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    inspector = ObjectInspector(Proxy())
    for children in (
        inspector.named_children(),
        (c for c, _ in inspector.all_named_children()),
    ):
        attrs = {c.name: c.value for c in children}
        assert attrs["field"] == 4
        assert attrs["property_value"] == 6
        assert attrs["label"] == "own"
    assert calls == []
