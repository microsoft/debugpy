# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for __slots__ attribute inspection."""

from __future__ import annotations

from collections.abc import Mapping
import dataclasses
import dis
import functools
import types

import pytest

from debugpy.server import api, eval as server_eval
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import (
    _DirectoryCheck,
    _DirSuper,
    _UnprovenDirectory,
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
        for child in holder_val.variables(
            {"named", "indexed"}, DEFAULT_FMT, DEFAULT_FMT
        ):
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
    hostile_named = {
        c.name: c.value for c in inspect_children(hostile).named_children()
    }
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

    class SlottedDirectObjectDir:
        __slots__ = ("ready",)

        def __init__(self):
            self.ready = 8

        def __dir__(self):
            return object.__dir__(self)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class SlottedHelperDelegatingDir:
        __slots__ = ("ready",)

        def __init__(self):
            self.ready = 9

        def _base_dir(self):
            return super().__dir__()

        def __dir__(self):
            return self._base_dir()

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class SlottedDefaultBoundDir:
        __slots__ = ("ready",)

        def __init__(self):
            self.ready = 10

        def __dir__(self, base_dir=object.__dir__):
            return base_dir(self)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class SlottedKwDefaultBoundDir:
        __slots__ = ("ready",)

        def __init__(self):
            self.ready = 11

        def __dir__(self, *, base_dir=object.__dir__):
            return base_dir(self)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class SlottedDescriptorAliasDir:
        __slots__ = ("ready",)
        _base_dir = object.__dir__

        def __init__(self):
            self.ready = 12

        def __dir__(self):
            return self._base_dir()

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    import types

    helper_mod = types.ModuleType("dir_helper_mod")
    helper_mod.base_dir = lambda inst: object.__dir__(inst)  # type: ignore[attr-defined]

    class SlottedModuleQualifiedDir:
        __slots__ = ("ready",)

        def __init__(self):
            self.ready = 13

        def __dir__(self):
            return helper_mod.base_dir(self)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class SlottedInstanceCallbackDir:
        __slots__ = ("ready", "_directory")

        def __init__(self):
            self.ready = 14
            self._directory = object.__dir__

        def __dir__(self):
            return self._directory(self)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    import functools

    @functools.lru_cache(maxsize=None)
    def cached_delegating_dir(inst):
        return tuple(object.__dir__(inst))

    class SlottedLruCacheHelperDir:
        __slots__ = ("ready",)

        def __init__(self):
            self.ready = 15

        def __dir__(self):
            return cached_delegating_dir(self)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class CallableDelegatingHelper:
        def __call__(self, inst):
            return object.__dir__(inst)

    callable_helper = CallableDelegatingHelper()

    class SlottedCallableHelperDir:
        __slots__ = ("ready",)

        def __init__(self):
            self.ready = 16

        def __dir__(self):
            return callable_helper(self)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class SlottedBoundSuperDir:
        __slots__ = ("ready", "_directory")

        def __init__(self):
            self.ready = 17
            self._directory = super().__dir__

        def __dir__(self):
            return self._directory()

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class DelegatingProvider:
        def names(self, inst):
            return object.__dir__(inst)

    class SlottedDelegatingProviderDir:
        __slots__ = ("ready", "_provider")

        def __init__(self):
            self.ready = 18
            self._provider = DelegatingProvider()

        def __dir__(self):
            return self._provider.names(self)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    for obj in (
        Slotted(),
        SlottedDirectObjectDir(),
        SlottedHelperDelegatingDir(),
        SlottedDefaultBoundDir(),
        SlottedKwDefaultBoundDir(),
        SlottedDescriptorAliasDir(),
        SlottedModuleQualifiedDir(),
        SlottedInstanceCallbackDir(),
        SlottedLruCacheHelperDir(),
        SlottedCallableHelperDir(),
        SlottedBoundSuperDir(),
        SlottedDelegatingProviderDir(),
    ):
        inspector = ObjectInspector(obj)
        assert not list(inspector.named_children())
        assert not list(inspector.all_named_children())
        assert obj.ready in (7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18)
    assert calls == []


def test_skipped_custom_directory_does_not_expose_hidden_getter():
    calls = []

    class Slotted:
        __slots__ = ()

        def __dir__(self):
            return [name for name in super().__dir__() if name != "hidden"]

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
    assert obj.visible == 7  # type: ignore[attr-defined]
    inspector = ObjectInspector(obj)
    assert not list(inspector.named_children())
    assert not list(inspector.all_named_children())
    assert calls == []


def test_slotted_custom_directory_and_proxy_without_forwarded_dict_or_class():
    calls = []

    class FilteredSlotted:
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

    filtered = FilteredSlotted()
    filtered_inspector = ObjectInspector(filtered)
    for children in (
        filtered_inspector.named_children(),
        (c for c, _ in filtered_inspector.all_named_children()),
    ):
        attrs = {c.name: c.value for c in children}
        assert attrs == {"visible": 7}
    assert calls == []

    class Target:
        def __init__(self):
            self.field = 4

        @property
        def property_value(self):
            return 6

    class SlottedProxy:
        __slots__ = ("_target",)

        def __init__(self):
            self._target = Target()

        def __dir__(self):
            return dir(object.__getattribute__(self, "_target"))

        def __getattribute__(self, name):
            if name in {"field", "property_value"}:
                return getattr(object.__getattribute__(self, "_target"), name)
            return object.__getattribute__(self, name)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class SubSlottedProxy(SlottedProxy):
        __slots__ = ()

        def __dir__(self):
            return sorted(set(super().__dir__()) | {"extra"})

        def __getattribute__(self, name):
            if name == "extra":
                return 11
            return super().__getattribute__(name)

    class ProviderWithWrappedProp:
        @property
        def __wrapped__(self):
            calls.append("__wrapped__ getter")
            return None

        def names(self):
            return ["visible"]

    class SlottedProviderDir:
        __slots__ = ("_provider",)

        def __init__(self):
            self._provider = ProviderWithWrappedProp()

        def __dir__(self):
            return self._provider.names()

        def __getattribute__(self, name):
            if name == "visible":
                return 21
            return object.__getattribute__(self, name)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    for proxy, expected in (
        (SlottedProxy(), {"field": 4, "property_value": 6}),
        (SubSlottedProxy(), {"field": 4, "property_value": 6, "extra": 11}),
        (SlottedProviderDir(), {"visible": 21}),
    ):
        inspector = ObjectInspector(proxy)
        for children in (
            inspector.named_children(),
            (c for c, _ in inspector.all_named_children()),
        ):
            attrs = {c.name: c.value for c in children}
            for key, val in expected.items():
                assert attrs[key] == val
    assert calls == []


def test_slotted_directory_waits_for_target_slot():
    calls = []

    class Target:
        visible = 7

    class Proxy:
        __slots__ = ("target",)
        visible = 7

        def __dir__(self):
            return dir(self.target)

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    proxy = Proxy()
    inspector = ObjectInspector(proxy)
    assert not list(inspector.named_children())
    assert not list(inspector.all_named_children())
    assert calls == []

    proxy.target = Target()
    assert {c.name: c.value for c in inspector.named_children()}["visible"] == 7
    assert {c.name: c.value for c, _ in inspector.all_named_children()}["visible"] == 7
    assert calls == []


@pytest.fixture
def proxy_directory():
    calls = []

    class Proxy:
        __slots__ = ("callback", "callbacks", "provider")
        visible = 7

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    return Proxy, calls


def test_unresolved_directory_lookups_do_not_call_getattr(proxy_directory):
    Proxy, calls = proxy_directory

    class Base(Proxy):
        __slots__ = ()

        def __dir__(self):
            return ["visible"]

    class ExplicitSuper(Base):
        __slots__ = ()

        def __dir__(self):
            return super(Base, self).__dir__()

    class DelegatingBase(Proxy):
        __slots__ = ()

        def __dir__(self):
            return super().__dir__()

    class AliasedSuper(DelegatingBase):
        __slots__ = ()
        __dir__ = DelegatingBase.__dir__

    class Helpers:
        @staticmethod
        def names(obj):
            return object.__dir__(obj)

    class Descriptor:
        def __get__(self, obj, owner):
            calls.append("descriptor")
            return object.__dir__

    def direct_dict(self):
        return list(self.__dict__)

    def getattr_dict(self):
        return list(getattr(self, "__dict__"))

    def vars_dict(self):
        return list(vars(self))

    def class_helper(self):
        return Helpers.names(self)

    def descriptor_helper(self):
        return self.directory(self)

    def indexed(self):
        return self.callbacks[0](self)

    def from_mro(self):
        return type(self).__mro__[-1].__dir__(self)

    def string_lookup(self):
        return getattr(self, "callback")(self)

    def missing_helper(self):
        return self.names()

    directories = (
        direct_dict,
        getattr_dict,
        vars_dict,
        class_helper,
        descriptor_helper,
        indexed,
        from_mro,
        string_lookup,
        missing_helper,
    )
    proxies = [ExplicitSuper(), AliasedSuper()]
    for directory in directories:
        cls = type(
            directory.__name__,
            (Proxy,),
            {"__slots__": (), "__dir__": directory, "directory": Descriptor()},
        )
        proxy = cls()
        proxy.callback = object.__dir__
        proxy.callbacks = [object.__dir__]
        proxies.append(proxy)
    for proxy in proxies:
        inspector = ObjectInspector(proxy)
        assert not list(inspector.named_children()), type(proxy).__name__
        assert not list(inspector.all_named_children()), type(proxy).__name__
        assert calls == [], type(proxy).__name__


def test_directory_helper_binding_and_instance_storage(proxy_directory):
    Proxy, calls = proxy_directory

    class SlottedProvider:
        __slots__ = ("callback",)

        def __init__(self, callback):
            self.callback = callback

        def names(self, obj):
            return self.callback(obj)

    safe = SlottedProvider(lambda obj: ["visible"])
    delegating = SlottedProvider(object.__dir__)

    class TwoProviders(Proxy):
        __slots__ = ()

        def __dir__(self, first=safe, second=delegating):
            return first.names(self) + second.names(self)

    class BoundHelper(Proxy):
        __slots__ = ()

        def __dir__(self):
            return self.callback(self)

    class DictProvider:
        def names(self, obj):
            return self.callback(obj)

    class DictHelper(Proxy):
        __slots__ = ()

        def __dir__(self):
            return self.provider.names(self)

    class CountingDict(dict):
        def __contains__(self, key):
            calls.append("contains")
            return super().__contains__(key)

        def __getitem__(self, key):
            calls.append("getitem")
            return super().__getitem__(key)

    directly_bound = BoundHelper()
    directly_bound.callback = delegating.names
    partially_bound = BoundHelper()
    partially_bound.callback = functools.partial(delegating.names)
    dict_helper = DictHelper()
    dict_helper.provider = DictProvider()
    dict_helper.provider.callback = object.__dir__
    for proxy in (TwoProviders(), directly_bound, partially_bound, dict_helper):
        inspector = ObjectInspector(proxy)
        assert not list(inspector.named_children()), type(proxy).__name__
        assert not list(inspector.all_named_children()), type(proxy).__name__
        assert calls == [], type(proxy).__name__

    safe_bound = BoundHelper()
    safe_bound.callback = safe.names
    safe_dict = DictHelper()
    safe_dict.provider = DictProvider()
    safe_dict.provider.__dict__ = CountingDict(names=lambda obj: ["visible"])
    for proxy in (safe_bound, safe_dict):
        inspector = ObjectInspector(proxy)
        assert {c.name: c.value for c in inspector.named_children()} == {"visible": 7}
        assert {c.name: c.value for c, _ in inspector.all_named_children()} == {
            "visible": 7
        }
        assert calls == []


@pytest.mark.parametrize(
    "case",
    [
        "hasattr",
        "default_hasattr",
        "closed_hasattr",
        "partial_hasattr",
        "alias",
        "captured_receiver",
        "fused_locals",
        "overridden_slot",
        "helper_argument",
        "provider_chain",
        "module_chain",
        "missing_provider_member",
        "missing_module_member",
        "dir_target",
    ],
)
def test_custom_directory_skips_unproven_lookups(proxy_directory, case):
    Proxy, calls = proxy_directory

    class Dynamic:
        __slots__ = ()

        def __getattr__(self, name):
            calls.append(name)
            raise AttributeError(name)

    class Provider:
        def names(self, inst):
            return inst.extra

        def base_names(self, inst):
            return object.__dir__(inst)

    def direct(self):
        return ["visible"] if hasattr(self, "extra") else []

    def default(self, check=hasattr):
        return ["visible"] if check(self, "extra") else []

    check = hasattr

    def closed(self):
        return ["visible"] if check(self, "extra") else []

    def partial(self, check=functools.partial(hasattr)):
        return ["visible"] if check(self, "extra") else []

    def alias(self):
        other = self
        return other.names()

    def captured(self):
        def names():
            return self.extra

        return names()

    def combine(names, extra):
        return names + extra

    def fused(self, names=("visible",)):
        return combine(names, self.extra)

    def target(self):
        return dir(self.provider)

    def helper(self):
        return self.provider.names(self)

    def chained(self):
        return self.provider.inner.base_names(self)

    namespace = types.ModuleType("directory_provider")
    namespace.__dict__.update(
        inner=Provider(), __getattr__=lambda name: getattr(Dynamic(), name)
    )

    def module_chain(self):
        return namespace.inner.base_names(self)

    def provider_missing(self):
        return self.provider.names()

    def module_missing(self):
        return namespace.names()

    def slot_override(self, name):
        if name == "provider":
            raise AttributeError(name)
        return object.__getattribute__(self, name)

    directory, provider = {
        "hasattr": (direct, None),
        "default_hasattr": (default, None),
        "closed_hasattr": (closed, None),
        "partial_hasattr": (partial, None),
        "alias": (alias, None),
        "captured_receiver": (captured, None),
        "fused_locals": (fused, None),
        "overridden_slot": (target, Provider()),
        "helper_argument": (helper, Provider()),
        "provider_chain": (chained, types.SimpleNamespace(inner=Provider())),
        "module_chain": (module_chain, None),
        "missing_provider_member": (provider_missing, Dynamic()),
        "missing_module_member": (module_missing, None),
        "dir_target": (target, Dynamic()),
    }[case]
    members: dict[str, object] = {"__slots__": (), "__dir__": directory}
    if case == "overridden_slot":
        members["__getattribute__"] = slot_override
    proxy = type("DirectoryProxy", (Proxy,), members)()
    proxy.provider = provider
    inspector = ObjectInspector(proxy)
    assert not list(inspector.named_children())
    assert not list(inspector.all_named_children())
    assert calls == []


def test_custom_directory_follows_resolved_alias_and_helper_argument(proxy_directory):
    Proxy, calls = proxy_directory

    class Provider:
        def names(self, inst):
            return inst.extra

    class WithProvider(Proxy):
        __slots__ = ("extra",)

        def __dir__(self):
            alias = self
            return alias.provider.inner.names(alias)

    proxy = WithProvider()
    proxy.provider = types.SimpleNamespace(inner=Provider())
    inspector = ObjectInspector(proxy)
    assert not list(inspector.named_children())
    assert calls == []

    proxy.extra = ["visible"]
    assert {c.name: c.value for c in inspector.named_children()} == {"visible": 7}
    assert {c.name: c.value for c, _ in inspector.all_named_children()} == {
        "visible": 7
    }
    assert calls == []


def test_custom_directory_skips_provider_with_shadowed_dict(proxy_directory):
    Proxy, calls = proxy_directory

    class Provider:
        @property
        def __dict__(self):
            return {}

        def names(self):
            return ["visible"]

    class WithProvider(Proxy):
        __slots__ = ()

        def __dir__(self):
            return self.provider.names()

    provider = Provider()
    provider.names = lambda: ["visible"]
    proxy = WithProvider()
    proxy.provider = provider
    assert not list(ObjectInspector(proxy).named_children())
    assert calls == []


def test_custom_directory_skips_nonstandard_instance_names(proxy_directory):
    Proxy, calls = proxy_directory

    class Label(str):
        pass

    class Provider:
        pass

    class WithProvider(Proxy):
        __slots__ = ()

        def __dir__(self):
            return self.provider.names()

    proxy = WithProvider()
    proxy.provider = Provider()
    proxy.provider.__dict__[Label("names")] = lambda: ["visible"]
    assert not list(ObjectInspector(proxy).named_children())
    assert calls == []


def test_custom_directory_skips_nonstandard_keyword_names(proxy_directory):
    Proxy, calls = proxy_directory

    class Label(str):
        pass

    class Defaults(dict):
        pass

    def directory(self, *, names=("visible",)):
        return names

    directory.__kwdefaults__ = {Label("names"): ("visible",)}
    with_keyword = type(
        "WithKeyword", (Proxy,), {"__slots__": (), "__dir__": directory}
    )
    assert not list(ObjectInspector(with_keyword()).named_children())
    directory.__kwdefaults__ = Defaults(names=("visible",))
    children = ObjectInspector(with_keyword()).named_children()
    assert {c.name: c.value for c in children} == {"visible": 7}
    assert calls == []


@pytest.mark.parametrize("lookup", ["globals", "builtins"])
@pytest.mark.parametrize("namespace_type", ["key-subclass", "dict-subclass"])
def test_custom_directory_skips_nonstandard_global_names(
    proxy_directory, lookup, namespace_type
):
    Proxy, calls = proxy_directory

    class Label(str):
        pass

    class Namespace(dict):
        pass

    def directory(self):
        return tuple(("visible",))

    if namespace_type == "key-subclass":
        namespace = {Label("tuple"): tuple}
    else:
        namespace = Namespace(tuple=tuple)
    globals_ = namespace if lookup == "globals" else {"__builtins__": namespace}
    custom_dir = types.FunctionType(directory.__code__, globals_)
    cls = type("WithGlobals", (Proxy,), {"__slots__": (), "__dir__": custom_dir})
    assert not list(ObjectInspector(cls()).named_children())
    assert calls == []


@pytest.mark.parametrize("lookup", ["globals", "builtins", "sparse-globals"])
def test_custom_directory_limits_namespace_scans(proxy_directory, lookup):
    Proxy, calls = proxy_directory

    def directory(self):
        return tuple(("visible",))

    namespace = {"tuple": tuple}
    globals_ = {"__builtins__": namespace} if lookup == "builtins" else namespace
    custom_dir = types.FunctionType(directory.__code__, globals_)
    cls = type("WithGlobals", (Proxy,), {"__slots__": (), "__dir__": custom_dir})
    inspector = ObjectInspector(cls())
    assert inspector.named_children_count() == 1

    padding = {f"unused_{index}": None for index in range(16_384)}
    namespace.update(padding)
    if lookup == "sparse-globals":
        # Deleting keys individually leaves the allocated table large.
        for key in padding:
            del namespace[key]

    assert inspector.named_children_count() == 0
    assert calls == []


@pytest.mark.parametrize("names", [("other",), {"other"}])
def test_custom_directory_combines_builtin_dir_with_list(proxy_directory, names):
    Proxy, calls = proxy_directory

    class Provider:
        def __dir__(self):
            return names

    class WithProvider(Proxy):
        __slots__ = ()
        other = 8

        def __dir__(self):
            return dir(self.provider) + ["visible"]

    proxy = WithProvider()
    proxy.provider = Provider()
    assert {c.name: c.value for c in ObjectInspector(proxy).named_children()} == {
        "other": 8,
        "visible": 7,
    }
    assert calls == []


@pytest.mark.parametrize("operation", ["store-load", "store-store"])
def test_custom_directory_follows_fused_stores(proxy_directory, operation):
    Proxy, calls = proxy_directory

    def copy(names):
        saved = names
        return saved

    def swap(left, right):
        first, second = right, left
        if first == "other" and second == "visible":
            return (first, second)
        return ()

    def copy_directory(self):
        return copy(("other", "visible"))

    def swap_directory(self):
        return swap("visible", "other")

    class WithLocals(Proxy):
        __slots__ = ()
        other = 8
        __dir__ = copy_directory if operation == "store-load" else swap_directory

    assert {
        c.name: c.value for c in ObjectInspector(WithLocals()).named_children()
    } == {
        "other": 8,
        "visible": 7,
    }
    assert calls == []


@pytest.mark.parametrize("collection", ["list", "set"])
def test_custom_directory_shows_three_literal_names(proxy_directory, collection):
    Proxy, calls = proxy_directory

    def list_directory(self):
        return ["visible", "second", "third"]

    def set_directory(self):
        return {"visible", "second", "third"}

    directory = list_directory if collection == "list" else set_directory
    cls = type(
        "WithLiteralNames",
        (Proxy,),
        {"__slots__": (), "__dir__": directory, "second": 8, "third": 9},
    )
    assert {c.name: c.value for c in ObjectInspector(cls()).named_children()} == {
        "second": 8,
        "third": 9,
        "visible": 7,
    }
    assert calls == []


def test_custom_directory_skips_nonstandard_class_dict_keys(proxy_directory):
    Proxy, calls = proxy_directory
    eq_calls = []

    class CustomKey(str):
        def __eq__(self, other):
            eq_calls.append(other)
            return super().__eq__(other)

        def __hash__(self):
            return super().__hash__()

    Target = type("Target", (), {CustomKey("field"): 1})

    class WithCustomTargetKey(Proxy):
        __slots__ = ("_target",)

        def __init__(self):
            self._target = Target()

        def __dir__(self):
            return dir(object.__getattribute__(self, "_target"))

    assert ObjectInspector(WithCustomTargetKey()).named_children() == []
    assert calls == []
    assert eq_calls == []


@pytest.mark.skipif(
    not hasattr(functools, "Placeholder"),
    reason="functools.Placeholder requires Python 3.14+",
)
def test_custom_directory_skips_partial_placeholder(proxy_directory):
    Proxy, calls = proxy_directory

    def helper(first, second):
        return first(second)

    class WithPlaceholder(Proxy):
        __slots__ = ()
        __dir__ = functools.partial(helper, functools.Placeholder, object.__dir__)

    assert ObjectInspector(WithPlaceholder()).named_children() == []
    assert calls == []


def test_custom_directory_skips_tuple_subclass_defaults_and_closure(proxy_directory):
    Proxy, calls = proxy_directory

    def safe_fn(_obj):
        return ("visible",)

    class EvilDefaults(tuple):
        def __getitem__(self, index):
            return safe_fn

    def with_default(self, helper=object.__dir__):
        return helper(self)

    with_default.__defaults__ = EvilDefaults((object.__dir__,))

    class WithEvilDefaults(Proxy):
        __slots__ = ()
        __dir__ = with_default

    assert ObjectInspector(WithEvilDefaults()).named_children() == []
    assert calls == []

    class EvilClosure(tuple):
        def __iter__(self):
            yield types.CellType(safe_fn)

    def make_closed(helper):
        def closed_dir(self):
            return helper(self)

        return closed_dir

    template = make_closed(object.__dir__)
    evil_dir = types.FunctionType(
        template.__code__,
        template.__globals__,
        closure=EvilClosure((types.CellType(object.__dir__),)),
    )

    class WithEvilClosure(Proxy):
        __slots__ = ()
        __dir__ = evil_dir

    assert ObjectInspector(WithEvilClosure()).named_children() == []
    assert calls == []


def test_custom_directory_skips_opaque_code_constants_without_repr(proxy_directory):
    Proxy, calls = proxy_directory
    repr_calls = []

    class Opaque:
        def __repr__(self):
            repr_calls.append("repr")
            return "<opaque>"

    def template(self):
        return ("visible",)

    bad_code = template.__code__.replace(
        co_consts=(*template.__code__.co_consts, Opaque())
    )
    bad_dir = types.FunctionType(bad_code, template.__globals__)

    class WithOpaqueConst(Proxy):
        __slots__ = ()
        __dir__ = bad_dir

    assert ObjectInspector(WithOpaqueConst()).named_children() == []
    assert calls == []
    assert repr_calls == []


def test_custom_directory_caches_shared_namespace_across_helper_calls(proxy_directory):
    Proxy, calls = proxy_directory

    shared_globals = {f"g_{index}": index for index in range(700)}
    exec(
        "def first_half():\n"
        "    return tuple(('visible',))\n"
        "def second_half():\n"
        "    return tuple(('other',))\n"
        "def directory(self):\n"
        "    return first_half() + second_half()\n",
        shared_globals,
    )

    class WithSharedGlobals(Proxy):
        __slots__ = ()
        other = 8
        __dir__ = shared_globals["directory"]

    assert {
        c.name: c.value for c in ObjectInspector(WithSharedGlobals()).named_children()
    } == {
        "other": 8,
        "visible": 7,
    }
    assert calls == []


def test_directory_check_reuses_namespace_and_mro_snapshots():
    class OriginalBase:
        inherited = "original base"

    class NewBase:
        inherited = "new base"

    class Provider(OriginalBase):
        names = ("original name",)

    namespace = {"names": Provider.names}
    check = _DirectoryCheck()
    initial = check.snapshot_dict(namespace)
    assert check.lookup(Provider, "names") == (True, ("original name",))

    namespace["names"] = ("new name",)
    Provider.names = ("new name",)
    Provider.__bases__ = (NewBase,)

    assert check.snapshot_dict(namespace) is initial
    assert initial["names"] == ("original name",)
    assert check.lookup(Provider, "names") == (True, ("original name",))
    assert check.lookup(Provider, "inherited") == (True, "original base")
    assert _DirectoryCheck().lookup(Provider, "inherited") == (True, "new base")


@pytest.mark.parametrize("collection", [list, set])
def test_directory_check_snapshots_mutable_names(collection):
    names = collection(["visible"])
    snapshot = _DirectoryCheck()._snapshot_names(names)
    names.clear()
    assert snapshot == ("visible",)


def test_directory_check_uses_one_budget_for_collection_calls():
    check = _DirectoryCheck()
    check.elements_remaining = 5
    assert check.call(sorted, [("second", "first")]) == ["first", "second"]
    with pytest.raises(_UnprovenDirectory):
        check.call(list, [("third",)])


def test_directory_check_bounds_disassembly_before_scanning(monkeypatch):
    def directory():
        return ("visible",)

    def unexpected_disassembly(code):
        pytest.fail("over-budget code reached disassembly")

    monkeypatch.setattr(dis, "get_instructions", unexpected_disassembly)
    check = _DirectoryCheck()
    # The code object fits, but its line table exceeds the remaining budget.
    check.disassembly_bytes_remaining = directory.__code__.__sizeof__()
    with pytest.raises(_UnprovenDirectory):
        check.call(directory, [])


def test_directory_check_uses_one_budget_for_disassembly():
    def directory():
        return ("visible",)

    check = _DirectoryCheck()
    check.disassembly_bytes_remaining = 2 * directory.__code__.__sizeof__()
    assert check.call(directory, []) == ("visible",)
    with pytest.raises(_UnprovenDirectory):
        check.call(directory, [])


def test_directory_check_treats_super_marker_as_internal():
    check = _DirectoryCheck()
    marker = _DirSuper(object, object())
    with pytest.raises(_UnprovenDirectory):
        check.directory(marker)
    with pytest.raises(_UnprovenDirectory):
        check.call(object.__getattribute__, [marker, "__class__"])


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
