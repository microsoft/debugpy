# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import gc
import pathlib
import subprocess
import sys
import threading
import weakref
from abc import ABC
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from unittest.mock import Mock

import pytest

import debugpy
from debugpy.common import log
from debugpy.server import api, eval
from debugpy.server.errors import DebugpyServerError
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import (
    CustomInspector,
    NumpyInspector,
    inspect_children,
)
from debugpy.server.inspect.repr import formatted_repr


class Value:
    def __repr__(self):
        return "default"


@pytest.fixture
def register():
    handles = []

    def register(kind, selector, callback, **kwargs):
        function = getattr(debugpy, "register_variable_" + kind)
        handle = function(selector, callback, **kwargs)
        handles.append(handle)
        return handle

    yield register
    for handle in reversed(handles):
        handle.unregister()


@pytest.fixture(params=["formatter", "inspector"])
def provider(request, register):
    kind = request.param

    def add(selector, text, **kwargs):
        if kind == "formatter":
            callback = lambda value, options: text
        else:
            callback = lambda value: {"display": text}
        return register(kind, selector, callback, **kwargs)

    def display(value):
        if kind == "formatter":
            return formatted_repr(value, ValueFormat())
        children = inspect_children(value).named_children()
        return next(
            (child.value for child in children if child.name == "display"), "default"
        )

    return add, display


def test_registration_replacement_and_context_lifetime(provider):
    add, display = provider
    value = Value()
    original = add(Value, "original")
    assert display(value) == "original"
    with pytest.raises(ValueError, match="already registered"):
        add(Value, "duplicate")
    with add(Value, "replacement", replace=True) as replacement:
        assert not original.unregister()
        assert display(value) == "replacement"
    assert not replacement.unregister()
    assert display(value) == "default"


def test_context_manager_removes_registration_after_exception(provider):
    add, display = provider
    with pytest.raises(RuntimeError):
        with add(Value, "custom"):
            raise RuntimeError("application error")
    assert display(Value()) == "default"


def test_exact_mro_and_predicate_precedence(provider):
    add, display = provider

    class Left(Value):
        pass

    class Right(Value):
        pass

    class Child(Left, Right):
        pass

    first_predicate = add(lambda value: True, "first predicate")
    add(lambda value: True, "second predicate")
    base = add(Value, "base", include_subclasses=True)
    right = add(Right, "right", include_subclasses=True)
    left = add(Left, "left", include_subclasses=True)
    value = Child()
    assert display(value) == "left"
    exact = add(Child, "exact")
    assert display(value) == "exact"
    exact.unregister()
    assert display(value) == "left"
    left.unregister()
    assert display(value) == "right"
    right.unregister()
    assert display(value) == "base"
    base.unregister()
    assert display(value) == "first predicate"
    first_predicate.unregister()
    assert display(value) == "second predicate"


def test_virtual_bases_follow_concrete_bases(provider):
    add, display = provider

    class First(ABC):
        pass

    class Second(ABC):
        pass

    class Child(Value):
        pass

    First.register(Child)
    Second.register(Child)
    add(lambda value: True, "predicate")
    virtual = add(First, "first virtual", include_subclasses=True)
    add(Second, "second virtual", include_subclasses=True)
    concrete = add(Value, "concrete", include_subclasses=True)
    assert display(Child()) == "concrete"
    concrete.unregister()
    assert display(Child()) == "first virtual"
    virtual.unregister()
    assert display(Child()) == "second virtual"


def test_subclasses_are_opt_in(provider):
    add, display = provider

    class Child(Value):
        pass

    add(Value, "custom")
    assert display(Value()) == "custom"
    assert display(Child()) == "default"


def test_predicate_results_are_not_cached_by_type(provider):
    add, display = provider
    value = Value()
    value.selected = False
    add(lambda value: getattr(value, "selected", False), "selected")
    assert display(value) == "default"
    value.selected = True
    assert display(value) == "selected"
    assert display(Value()) == "default"


def test_replacing_predicate_keeps_registration_order(provider):
    add, display = provider
    predicate = lambda value: True
    old = add(predicate, "first")
    add(lambda value: True, "second")
    new = add(predicate, "replacement", replace=True)
    assert not old.unregister()
    assert display(Value()) == "replacement"
    new.unregister()
    assert display(Value()) == "second"


@pytest.mark.parametrize("kind", ["formatter", "inspector"])
@pytest.mark.parametrize(
    "selector,callback,kwargs,error",
    [
        (42, lambda *args: None, {}, TypeError),
        (Value, None, {}, TypeError),
        (Value, lambda *args: None, {"include_subclasses": 1}, TypeError),
        (Value, lambda *args: None, {"replace": 1}, TypeError),
        (
            lambda value: True,
            lambda *args: None,
            {"include_subclasses": True},
            ValueError,
        ),
    ],
)
def test_invalid_registration(register, kind, selector, callback, kwargs, error):
    with pytest.raises(error):
        register(kind, selector, callback, **kwargs)


def test_formatters_do_not_implicitly_format_subclasses(register):
    class CustomInt(int):
        def __repr__(self):
            return f"CustomInt({int(self)})"

    register("formatter", int, lambda value, options: "custom int")
    assert formatted_repr(1, ValueFormat()) == "custom int"
    assert formatted_repr(True, ValueFormat()) == "True"
    assert formatted_repr(CustomInt(1), ValueFormat()) == "CustomInt(1)"


@pytest.mark.parametrize("kind", ["formatter", "inspector"])
def test_registration_holds_callback_until_removed(register, kind):
    class Callback:
        def __call__(self, *args):
            return "custom" if kind == "formatter" else {"display": "custom"}

    callback = Callback()
    reference = weakref.ref(callback)
    handle = register(kind, Value, callback)
    del callback
    gc.collect()
    assert reference() is not None
    handle.unregister()
    gc.collect()
    assert reference() is None


def test_discarding_handle_does_not_unregister():
    callback = lambda value, options: "custom"
    debugpy.register_variable_formatter(Value, callback)
    gc.collect()
    try:
        assert formatted_repr(Value(), ValueFormat()) == "custom"
    finally:
        debugpy.register_variable_formatter(Value, callback, replace=True).unregister()


@pytest.mark.parametrize("kind", ["formatter", "inspector"])
def test_callback_runs_outside_registry_lock(register, kind):
    entered = threading.Event()
    release = threading.Event()
    value = Value()

    def callback(*args):
        entered.set()
        assert release.wait(5)
        return "old" if kind == "formatter" else {"display": "old"}

    original = register(kind, Value, callback)

    def dispatch():
        if kind == "formatter":
            return formatted_repr(value, ValueFormat())
        return next(iter(inspect_children(value).named_children())).value

    with ThreadPoolExecutor(max_workers=2) as executor:
        future = executor.submit(dispatch)
        try:
            assert entered.wait(5)
            replacement = executor.submit(
                register,
                kind,
                Value,
                (lambda *args: "new")
                if kind == "formatter"
                else (lambda *args: {"display": "new"}),
                replace=True,
            ).result(timeout=3)
            assert not original.unregister()
        finally:
            release.set()
        assert future.result(timeout=5) == "old"
        assert dispatch() == "new"
        replacement.unregister()


def test_callback_can_remove_itself(register):
    def callback(value, options):
        handle.unregister()
        return "custom"

    handle = register("formatter", Value, callback)
    assert formatted_repr(Value(), ValueFormat()) == "custom"
    assert formatted_repr(Value(), ValueFormat()) == "default"


@pytest.mark.parametrize("kind", ["formatter", "inspector"])
def test_reentrant_provider_uses_normal_inspection(register, kind):
    if kind == "formatter":

        def callback(value, options):
            return formatted_repr(value, ValueFormat())

        register(kind, Value, callback)
        assert formatted_repr(Value(), ValueFormat()) == "default"
    else:

        def callback(value):
            assert not isinstance(inspect_children(value), CustomInspector)
            return {"display": "custom"}

        register(kind, Value, callback)
        assert next(iter(inspect_children(Value()).named_children())).value == "custom"


@pytest.mark.parametrize("kind", ["formatter", "inspector"])
@pytest.mark.parametrize("failure", ["exception", "invalid_result"])
def test_provider_failure_logs_and_falls_back(register, monkeypatch, kind, failure):
    diagnostic = Mock()
    monkeypatch.setattr(log, "swallow_exception", diagnostic)

    def callback(*args):
        if failure == "exception":
            raise SystemExit("plugin failed")
        return 42

    register(kind, Value, callback)
    value = Value()
    assert formatted_repr(value, ValueFormat()) == "default"
    assert not isinstance(inspect_children(value), CustomInspector)
    diagnostic.assert_called_once_with("Error in custom variable {0}.", kind)
    assert formatted_repr(42, ValueFormat()) == "42"


def test_predicate_failure_logs_and_tries_next_provider(register, monkeypatch):
    diagnostic = Mock()
    monkeypatch.setattr(log, "swallow_exception", diagnostic)

    def predicate(value):
        raise RuntimeError("predicate failed")

    register("formatter", predicate, lambda value, options: "wrong")
    register("formatter", lambda value: True, lambda value, options: "custom")
    assert formatted_repr(Value(), ValueFormat()) == "custom"
    diagnostic.assert_called_once_with(
        "Error in custom variable {0} selector.", "formatter"
    )


def test_invalid_predicate_result_logs_and_falls_back(register, monkeypatch):
    diagnostic = Mock()
    monkeypatch.setattr(log, "swallow_exception", diagnostic)
    register("formatter", lambda value: "not bool", lambda value, options: "wrong")
    assert formatted_repr(Value(), ValueFormat()) == "default"
    assert diagnostic.call_count == 1


def test_reentrant_predicate_uses_normal_formatting(register):
    def predicate(value):
        assert formatted_repr(value, ValueFormat()) == "default"
        return True

    register("formatter", predicate, lambda value, options: "custom")
    assert formatted_repr(Value(), ValueFormat()) == "custom"


def test_predicate_class_lookup_does_not_run_during_dispatch(register):
    class Predicate:
        broken = False

        @property
        def __class__(self):
            if self.broken:
                raise RuntimeError("no __class__")
            return type(self)

        def __call__(self, value):
            return False

    predicate = Predicate()
    register("formatter", predicate, lambda value, options: "wrong")
    register("inspector", predicate, lambda value: {})
    predicate.broken = True
    assert formatted_repr(Value(), ValueFormat()) == "default"
    assert not isinstance(inspect_children(Value()), CustomInspector)


@pytest.mark.parametrize("max_length", [-1, 0, 1, 2, 3, 7])
@pytest.mark.parametrize("suffix", ["", "...", "long suffix"])
def test_custom_output_is_bounded_even_for_short_budgets(register, max_length, suffix):
    register("formatter", Value, lambda value, options: "x" * 100)
    format = ValueFormat(max_length=max_length, truncation_suffix=suffix)
    result = formatted_repr(Value(), format)
    budget = max(0, max_length)
    assert len(result) == budget
    expected_suffix = suffix[:budget]
    assert result == "x" * (budget - len(expected_suffix)) + expected_suffix


def test_format_options_are_immutable_and_use_remaining_budget(register):
    observed = []

    def formatter(value, options):
        assert isinstance(options, debugpy.VariableFormat)
        with pytest.raises(FrozenInstanceError):
            options.max_length = 1
        observed.append(options)
        return "X(0x10)" if options.hex else "X(16)"

    register("formatter", Value, formatter)
    format = ValueFormat(
        hex=True,
        max_length=8,
        truncation_suffix="...",
        circular_ref_marker="<cycle>",
        context="watch",
    )
    assert formatted_repr([Value()], format) == "[X(0x..."
    assert observed == [
        debugpy.VariableFormat(
            hex=True,
            max_length=7,
            truncation_suffix="...",
            circular_ref_marker="<cycle>",
            context="watch",
        )
    ]


@pytest.mark.parametrize("max_length", [0, 1, 2, 3, 7])
def test_error_text_is_also_bounded(max_length):
    class Broken(Value):
        def __iter__(self):
            raise RuntimeError("very long failure")

    result = formatted_repr(
        Broken(), ValueFormat(max_length=max_length, truncation_suffix="...")
    )
    assert len(result) <= max_length


def test_custom_children_snapshot_and_empty_view(register):
    children = {"z": 20, "a": 10}
    handle = register("inspector", Value, lambda value: children)
    inspector = inspect_children(Value())
    children["new"] = 30
    assert inspector.named_children_count() == 2
    assert inspector.indexed_children_count() == 0
    assert list(inspector.indexed_children()) == []
    assert [(child.name, child.value) for child in inspector.named_children()] == [
        ("a", 10),
        ("z", 20),
    ]
    for child in inspector.named_children():
        assert child.expr("parent") is None
        assert child.presentation_hint() == {"attributes": ["readOnly"]}
    handle.unregister()
    register("inspector", Value, lambda value: {})
    assert inspect_children(Value()).named_children_count() == 0


def test_invalid_child_names_log_and_fall_back(register, monkeypatch):
    diagnostic = Mock()
    monkeypatch.setattr(log, "swallow_exception", diagnostic)
    register("inspector", Value, lambda value: {42: "child"})
    assert not isinstance(inspect_children(Value()), CustomInspector)
    diagnostic.assert_called_once_with("Error in custom variable {0}.", "inspector")


@pytest.mark.parametrize("grouped", [False, True])
def test_dap_custom_children_are_synthetic_and_paged(register, monkeypatch, grouped):
    monkeypatch.setattr(eval.VariableContainer, "_all", {})
    monkeypatch.setitem(
        api._config,
        "variablePresentation",
        {"special": "group" if grouped else "inline", "function": "inline"},
    )
    register("inspector", list, lambda value: {"z": 2, "a": 1})
    parent = eval.Value(None, [1, 2, 3], ValueFormat())
    state = parent.__getstate__()
    assert state["namedVariables"] == 2
    assert state["indexedVariables"] == 0
    children = list(
        parent.variables({"named", "indexed"}, ValueFormat(), ValueFormat())
    )
    assert [child.name for child in children] == ["a", "z"]
    assert all("evaluateName" not in child.__getstate__() for child in children)
    page = list(
        parent.variables({"named"}, ValueFormat(), ValueFormat(), start=1, count=1)
    )
    assert [child.name for child in page] == ["z"]


def test_custom_inspection_does_not_replace_scopes(register, monkeypatch):
    monkeypatch.setattr(eval.VariableContainer, "_all", {})
    register("inspector", lambda value: True, lambda value: {})
    scope = eval.Scope(None, "globals", {"value": 42})
    assert scope.__getstate__()["variablesReference"] == scope.id
    children = list(scope.variables({"named"}, ValueFormat(), ValueFormat()))
    assert [child.name for child in children] == ["value"]
    assert children[0].evaluate_name == "value"


def test_custom_child_assignment_rejects_before_evaluating(register, monkeypatch):
    monkeypatch.setattr(eval.VariableContainer, "_all", {})
    register("inspector", Value, lambda value: {"synthetic": 42})
    frame = Mock()
    parent = eval.Value(frame, Value(), ValueFormat())
    with pytest.raises(DebugpyServerError, match="read-only"):
        parent.set_variable("synthetic", "side_effect()", ValueFormat())
    frame.evaluate.assert_not_called()


@pytest.mark.parametrize(
    "name,value,group_name",
    [
        ("__meta__", 17, "special variables"),
        ("helper", lambda: 17, "function variables"),
    ],
)
def test_custom_group_assignment_rejects_before_evaluating(
    register, monkeypatch, name, value, group_name
):
    monkeypatch.setattr(eval.VariableContainer, "_all", {})
    monkeypatch.setitem(
        api._config,
        "variablePresentation",
        {"special": "group", "function": "group"},
    )
    register("inspector", Value, lambda _: {name: value})
    frame = Mock()
    parent = eval.Value(frame, Value(), ValueFormat(), evaluate_name="parent")
    group = next(
        child
        for child in parent.variables({"named"}, ValueFormat(), ValueFormat())
        if child.name == group_name
    )
    with pytest.raises(DebugpyServerError, match="read-only"):
        group.set_variable(name, "side_effect()", ValueFormat())
    frame.evaluate.assert_not_called()


@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("kind", ["object", "list", "dict", "numpy"])
def test_synthetic_descendants_have_no_evaluate_name(
    register, monkeypatch, grouped, kind
):
    class Nested:
        number = 17
        __meta__ = 18

        def helper(self):
            return self.number

    if kind == "object":
        nested = Nested()
    elif kind == "list":
        nested = [17]
    elif kind == "dict":
        nested = {"item": 17}
    else:
        numpy = pytest.importorskip("numpy")
        nested = numpy.array([17])

    monkeypatch.setattr(eval.VariableContainer, "_all", {})
    monkeypatch.setitem(
        api._config,
        "variablePresentation",
        {"special": "group", "function": "group"} if grouped else {},
    )
    register("inspector", Value, lambda value: {"computed": nested})
    parent = eval.Value(None, Value(), ValueFormat(), evaluate_name="parent")
    (computed,) = parent.variables({"named"}, ValueFormat(), ValueFormat())
    assert computed.evaluate_name is None
    descendants = list(
        computed.variables({"named", "indexed"}, ValueFormat(), ValueFormat())
    )
    assert descendants
    for child in descendants:
        assert "evaluateName" not in child.__getstate__()
        if isinstance(
            child, (eval.SpecialVariablesContainer, eval.IndexedVariablesGroup)
        ):
            grouped_children = list(
                child.variables({"named", "indexed"}, ValueFormat(), ValueFormat())
            )
            assert grouped_children
            assert all(
                "evaluateName" not in item.__getstate__() for item in grouped_children
            )


@pytest.mark.parametrize("scope", [False, True])
def test_ordinary_group_assignment_uses_its_parent(monkeypatch, scope):
    class Ordinary:
        __meta__ = 17

    monkeypatch.setattr(eval.VariableContainer, "_all", {})
    monkeypatch.setitem(api._config, "variablePresentation", {"special": "group"})
    frame = Mock(python_frame=sys._getframe())
    frame.evaluate.return_value = 23
    storage = {"__meta__": 17}
    value = Ordinary()
    parent = (
        eval.Scope(frame, "globals", storage)
        if scope
        else eval.Value(frame, value, ValueFormat(), evaluate_name="ordinary")
    )
    group = next(
        child
        for child in parent.variables({"named"}, ValueFormat(), ValueFormat())
        if child.name == "special variables"
    )
    result = group.set_variable("__meta__", "23", ValueFormat())
    assert result.value == 23
    assert (storage["__meta__"] if scope else value.__meta__) == 23
    frame.evaluate.assert_called_once_with("23")
    (member,) = (
        child
        for child in group.variables({"named"}, ValueFormat(), ValueFormat())
        if child.name == "__meta__"
    )
    assert member.evaluate_name == ("__meta__" if scope else "(ordinary).__meta__")
    assert member.value == 23


def test_numpy_defaults_survive_registration_and_removal(register):
    numpy = pytest.importorskip("numpy")
    array = numpy.array([1, 2], dtype=numpy.int32)
    handle = register("formatter", numpy.ndarray, lambda value, options: "custom array")
    assert formatted_repr(array, ValueFormat()) == "custom array"
    assert isinstance(inspect_children(array), NumpyInspector)
    handle.unregister()
    assert formatted_repr(array, ValueFormat()) == "array([1, 2])"
    assert formatted_repr(numpy.int32(17), ValueFormat(hex=True)) == "0x11"
    assert isinstance(inspect_children(array), NumpyInspector)


@pytest.mark.parametrize("register_first", [False, True])
def test_public_types_preserve_lazy_imports(register_first):
    source = str(pathlib.Path(debugpy.__file__).parent.parent)
    code = (
        f"import sys; sys.path.insert(0, {source!r}); import debugpy; "
        "assert debugpy.VariableFormat().hex is False; "
        "assert callable(debugpy.register_variable_formatter); "
        "assert callable(debugpy.register_variable_inspector); "
        "assert debugpy.VariableRegistration.__doc__; "
        "assert not any(name.startswith(('debugpy.server', 'debugpy.adapter', "
        "'debugpy.launcher')) for name in sys.modules)"
    )
    if register_first:
        code += (
            "; handle = debugpy.register_variable_formatter(int, "
            "lambda value, options: 'custom'); "
            "from debugpy.server.inspect import ValueFormat; "
            "from debugpy.server.inspect.repr import formatted_repr; "
            "assert formatted_repr(17, ValueFormat()) == 'custom'; "
            "assert not any(name.startswith(('debugpy.adapter', 'debugpy.launcher')) "
            "for name in sys.modules); "
            "assert handle.unregister(); "
            "assert formatted_repr(17, ValueFormat()) == '17'"
        )
    subprocess.run([sys.executable, "-I", "-B", "-c", code], check=True, timeout=15)
