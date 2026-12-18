import pytest
from collections import ChainMap, UserDict, UserList, UserString, deque
from collections.abc import Mapping, Sequence, Set
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from unittest.mock import Mock

from debugpy.server import eval as server_eval
from debugpy.server.errors import DebugpyServerError
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import (
    IterableInspector,
    MappingInspector,
    StrInspector,
    inspect_children,
)
from debugpy.server.inspect.repr import formatted_repr


@pytest.mark.parametrize("base", ["dec", "hex"])
@pytest.mark.parametrize("value", [0, 42, -42, 1_234_567_890_123, -1_234_567_890_123])
def test_int_repr(value, base):
    format = ValueFormat(hex=(base == "hex"))
    expected_repr = (hex if base == "hex" else repr)(value)
    assert formatted_repr(value, format) == expected_repr


def test_int_repr_derived():
    class CustomInt(int):
        def __repr__(self):
            return f"CustomInt({int(self)})"

    value = CustomInt(42)
    assert formatted_repr(value, ValueFormat()) == repr(value)


def test_int_children():
    inspector = inspect_children(42)

    assert inspector.indexed_children_count() == 0
    assert list(inspector.indexed_children()) == []

    # Primitives intentionally have no named children in the debugger UI
    # (denominator, imag, numerator, real are noise for most users)
    assert inspector.named_children_count() == 0
    assert list(inspector.named_children()) == []


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(0.0, id="zero"),
        pytest.param(float("inf"), id="inf"),
        pytest.param(float("-inf"), id="neg-inf"),
        pytest.param(float("nan"), id="nan"),
        pytest.param(Decimal("1.25"), id="decimal"),
        pytest.param(Fraction(2, 3), id="fraction"),
        pytest.param(1 + 2j, id="complex"),
    ],
)
def test_formatted_repr_non_int_numeric_types(value):
    assert formatted_repr(value, ValueFormat()) == repr(value)


def test_formatted_repr_truncates_to_max_length():
    value = list(range(10))
    fmt = ValueFormat(max_length=8, truncation_suffix="...")

    result = formatted_repr(value, fmt)

    assert len(result) == 8
    assert result.endswith("...")


def test_formatted_repr_uses_circular_reference_marker():
    value = []
    value.append(value)

    result = formatted_repr(value, ValueFormat(circular_ref_marker="<cycle>"))

    assert result == "[<cycle>]"


def test_inspect_children_list_items_and_len_child():
    inspector = inspect_children([10, 20])

    indexed = list(inspector.indexed_children())
    assert inspector.indexed_children_count() == 2
    assert [child.display_name(ValueFormat()) for child in indexed] == ["[0]", "[1]"]
    assert [child.value for child in indexed] == [10, 20]

    named = list(inspector.named_children())
    assert any(child.name == "len()" and child.value == 2 for child in named)


def test_inspect_children_dict_keys_and_values():
    inspector = inspect_children({"spam": 1, "eggs": 2})

    indexed = list(inspector.indexed_children())
    assert inspector.indexed_children_count() == 2
    assert [child.display_name(ValueFormat()) for child in indexed] == ["'spam'", "'eggs'"]
    assert [child.value for child in indexed] == [1, 2]


def test_inspect_children_dispatches_on_abc_not_concrete_type():
    # debugpy resolves children by dispatching on collections.abc.Mapping /
    # Iterable rather than a hardcoded list of concrete builtin types, so any
    # fundamental type that implements those protocols exposes children - even
    # the ones that a fixed type map would miss (mappingproxy, dict views, and
    # user-defined Mapping/Sequence subclasses).
    # See https://github.com/microsoft/debugpy/issues/1959.
    import types

    # types.MappingProxyType (e.g. cls.__dict__) is a Mapping.
    proxy = types.MappingProxyType({"spam": 1, "eggs": 2})
    proxy_indexed = list(inspect_children(proxy).indexed_children())
    assert [child.value for child in proxy_indexed] == [1, 2]

    # dict_keys / KeysView is a Set, hence Iterable.
    keys_inspector = inspect_children({"spam": 1, "eggs": 2}.keys())
    assert [child.value for child in keys_inspector.indexed_children()] == ["spam", "eggs"]

    # A user-defined Mapping is dispatched generically, not by concrete type.
    class MyMapping(Mapping):
        def __init__(self, data):
            self._data = data

        def __getitem__(self, key):
            return self._data[key]

        def __iter__(self):
            return iter(self._data)

        def __len__(self):
            return len(self._data)

    my_map_indexed = list(inspect_children(MyMapping({"a": 10})).indexed_children())
    assert [child.value for child in my_map_indexed] == [10]

    # A user-defined Sequence is dispatched as an Iterable.
    class MySequence(Sequence):
        def __init__(self, items):
            self._items = items

        def __getitem__(self, index):
            return self._items[index]

        def __len__(self):
            return len(self._items)

    my_seq_indexed = list(inspect_children(MySequence([7, 8, 9])).indexed_children())
    assert [child.value for child in my_seq_indexed] == [7, 8, 9]


@pytest.mark.parametrize(
    "value,editable",
    [
        ({"a": 1}, True),
        (UserDict({"a": 1}), True),
        (MappingProxyType({"a": 1}), False),
        (ChainMap({"a": 1}), True),
    ],
)
def test_mapping_abc_children_keep_key_expressions(value, editable):
    inspector = inspect_children(value)
    assert isinstance(inspector, MappingInspector)
    assert inspector.editable is editable
    (child,) = inspector.indexed_children()
    assert child.value == 1
    assert child.expr("value") == "value['a']"
    assert child.presentation_hint() == (
        None if editable else {"attributes": ["readOnly"]}
    )


@pytest.mark.parametrize(
    "value,editable",
    [
        ([1, 2], True),
        ((1, 2), False),
        (range(1, 3), False),
        (deque([1, 2]), True),
        (UserList([1, 2]), True),
        (UserString("ab"), False),
        (bytearray(b"ab"), True),
    ],
)
def test_sequence_abc_children_keep_index_expressions(value, editable):
    inspector = inspect_children(value)
    assert isinstance(inspector, IterableInspector)
    assert inspector.indexable
    assert inspector.editable is editable
    children = list(inspector.indexed_children())
    assert [child.value for child in children] == list(value)
    assert [child.expr("value") for child in children] == ["value[0]", "value[1]"]
    assert all(
        child.presentation_hint()
        == (None if editable else {"attributes": ["readOnly"]})
        for child in children
    )


@pytest.mark.parametrize("readonly", [False, True])
@pytest.mark.parametrize("readonly_view", [False, True])
def test_memoryview_children_follow_readonly_and_support_assignment(
    readonly, readonly_view
):
    backing = b"ab" if readonly else bytearray(b"ab")
    value = memoryview(backing)
    if readonly_view:
        value = value.toreadonly()
    editable = not (readonly or readonly_view)
    inspector = inspect_children(value)
    assert isinstance(inspector, IterableInspector)
    assert inspector.indexable
    assert inspector.editable is editable
    children = list(inspector.indexed_children())
    assert [child.value for child in children] == [ord("a"), ord("b")]
    assert [child.expr("value") for child in children] == ["value[0]", "value[1]"]
    assert all(
        child.presentation_hint()
        == (None if editable else {"attributes": ["readOnly"]})
        for child in children
    )

    frame = Mock()
    frame.evaluate.side_effect = lambda expression: eval(expression)
    parent = server_eval.Value(frame, value, ValueFormat(), evaluate_name="value")
    (child,) = parent.variables(
        {"indexed"}, ValueFormat(), ValueFormat(), start=0, count=1
    )
    assert child.name == "[0]"
    assert child.presentation_hint == (
        None if editable else {"attributes": ["readOnly"]}
    )
    if editable:
        result = parent.set_variable(child.name, "120", ValueFormat())
        assert result.value == 120
        assert bytes(value) == b"xb"
        frame.evaluate.assert_any_call("120")
    else:
        with pytest.raises(DebugpyServerError, match="read-only"):
            parent.set_variable(child.name, "side_effect()", ValueFormat())
        assert bytes(value) == b"ab"
        frame.evaluate.assert_not_called()


class _CustomSet(Set):
    def __init__(self, values):
        self._values = set(values)

    def __contains__(self, value):
        return value in self._values

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)


@pytest.mark.parametrize(
    "value",
    [
        {1, 2},
        frozenset({1, 2}),
        _CustomSet({1, 2}),
        {"a": 1, "b": 2}.keys(),
        {"a": 1, "b": 2}.values(),
        {"a": 1, "b": 2}.items(),
    ],
)
def test_non_indexable_collection_children_have_safe_expressions(value):
    inspector = inspect_children(value)
    assert isinstance(inspector, IterableInspector)
    assert not inspector.indexable
    children = list(inspector.indexed_children())
    assert len(children) == len(value)
    assert [child.value for child in children] == list(value)
    for index, child in enumerate(children):
        assert child.expr("value") == f"list(value)[{index}]"
        assert eval(child.expr("value"), {"value": value}) == child.value
        assert child.presentation_hint() == {"attributes": ["readOnly"]}


def test_unsized_iterable_children_do_not_advertise_an_expression():
    inspector = inspect_children(iter([1, 2]))
    assert isinstance(inspector, IterableInspector)
    child = next(iter(inspector.indexed_children()))
    assert child.value == 1
    assert child.expr("value") is None
    assert child.presentation_hint() == {"attributes": ["readOnly"]}


def test_non_indexable_collection_dap_children_are_read_only():
    frame = Mock()
    value = {"a": 1, "b": 2}.keys()
    parent = server_eval.Value(frame, value, ValueFormat(), evaluate_name="value")
    children = list(parent.variables({"indexed"}, ValueFormat(), ValueFormat()))
    assert [child.evaluate_name for child in children] == [
        "list(value)[0]",
        "list(value)[1]",
    ]
    assert all(
        child.presentation_hint == {"attributes": ["readOnly"]} for child in children
    )
    for name in ("[0]", "0x0"):
        with pytest.raises(DebugpyServerError, match="read-only"):
            parent.set_variable(name, "side_effect()", ValueFormat())
    frame.evaluate.assert_not_called()


def test_immutable_mapping_and_sequence_children_reject_assignment():
    frame = Mock()
    for value, name in [(MappingProxyType({"a": 1}), "['a']"), ((1, 2), "[0]")]:
        parent = server_eval.Value(frame, value, ValueFormat(), evaluate_name="value")
        with pytest.raises(DebugpyServerError, match="read-only"):
            parent.set_variable(name, "side_effect()", ValueFormat())
    frame.evaluate.assert_not_called()


def test_immutable_mapping_rejects_displayed_key_but_preserves_named_attributes():
    class ImmutableMapping(Mapping):
        def __init__(self):
            self._data = {"a": 1}
            self.note = "old"

        def __getitem__(self, key):
            return self._data[key]

        def __iter__(self):
            return iter(self._data)

        def __len__(self):
            return len(self._data)

    value = ImmutableMapping()
    frame = Mock()
    frame.evaluate.return_value = "new"
    parent = server_eval.Value(frame, value, ValueFormat(), evaluate_name="value")
    (child,) = parent.variables({"indexed"}, ValueFormat(), ValueFormat())
    assert child.name == "'a'"
    with pytest.raises(DebugpyServerError, match="read-only"):
        parent.set_variable(child.name, "side_effect()", ValueFormat())
    frame.evaluate.assert_not_called()
    assert value._data == {"a": 1}
    assert not hasattr(value, "'a'")

    parent.set_variable("note", "'new'", ValueFormat())
    assert value.note == "new"
    frame.evaluate.assert_called_once_with("'new'")


def test_mutable_mapping_accepts_displayed_key_names():
    frame = Mock()
    frame.evaluate.return_value = 2
    value = {"a": 1}
    parent = server_eval.Value(frame, value, ValueFormat(), evaluate_name="value")
    (child,) = parent.variables({"indexed"}, ValueFormat(), ValueFormat())
    assert child.name == "'a'"
    parent.set_variable(child.name, "2", ValueFormat())
    assert value == {"a": 2}
    frame.evaluate.assert_called_once_with("2")


@pytest.mark.parametrize("mutable", [False, True])
@pytest.mark.parametrize("key_kind", ["string", "object", "default_object"])
@pytest.mark.parametrize(
    "name_format",
    [
        ValueFormat(max_length=32, truncation_suffix="\u2307\u22ef"),
        ValueFormat(max_length=12, truncation_suffix="..."),
    ],
)
def test_mapping_set_variable_uses_displayed_name_format(
    mutable, key_kind, name_format
):
    class Key:
        def __repr__(self):
            return "Key(" + "x" * 80 + ")"

    class ImmutableMapping(Mapping):
        def __init__(self, data):
            self._data = data

        def __getitem__(self, key):
            return self._data[key]

        def __iter__(self):
            return iter(self._data)

        def __len__(self):
            return len(self._data)

    if key_kind == "string":
        key = "x" * 80
    elif key_kind == "object":
        key = Key()
    else:
        key = object()
    data = {key: 1}
    value = data if mutable else ImmutableMapping(data)
    frame = Mock()
    frame.evaluate.return_value = 2
    parent = server_eval.Value(frame, value, ValueFormat(), evaluate_name="value")
    (child,) = parent.variables({"indexed"}, name_format, ValueFormat())
    assert child.name == formatted_repr(key, name_format)
    full_name = formatted_repr(key, ValueFormat())
    assert (child.name != full_name) == (len(full_name) > name_format.max_length)

    if mutable:
        parent.set_variable(child.name, "2", ValueFormat(max_length=1024))
        assert data == {key: 2}
        frame.evaluate.assert_called_once_with("2")
    else:
        with pytest.raises(DebugpyServerError, match="read-only"):
            parent.set_variable(
                child.name, "side_effect()", ValueFormat(max_length=1024)
            )
        assert data == {key: 1}
        assert not hasattr(value, child.name)
        frame.evaluate.assert_not_called()


def test_mapping_named_variables_preserve_indexed_name_format():
    key = "x" * 80
    value = {key: 1}
    frame = Mock()
    frame.evaluate.return_value = 2
    parent = server_eval.Value(frame, value, ValueFormat(), evaluate_name="value")
    name_format = ValueFormat(max_length=12, truncation_suffix="...")
    (child,) = parent.variables({"indexed"}, name_format, ValueFormat())
    list(parent.variables({"named"}, ValueFormat(), ValueFormat()))
    parent.set_variable(child.name, "2", ValueFormat(max_length=1024))
    assert value == {key: 2}


def test_mapping_truncated_display_name_collision_is_rejected_before_assignment():
    name_format = ValueFormat(max_length=12, truncation_suffix="...")
    keys = ["same-prefix-" + "x" * 80, "same-prefix-" + "y" * 80]
    value = dict.fromkeys(keys, 1)
    frame = Mock()
    parent = server_eval.Value(frame, value, ValueFormat(), evaluate_name="value")
    children = list(parent.variables({"indexed"}, name_format, ValueFormat()))
    assert len(children) == 2
    assert children[0].name == children[1].name
    assert formatted_repr(keys[0], ValueFormat()) != formatted_repr(
        keys[1], ValueFormat()
    )
    with pytest.raises(DebugpyServerError, match="Ambiguous"):
        parent.set_variable(
            children[0].name, "side_effect()", ValueFormat(max_length=1024)
        )
    assert value == dict.fromkeys(keys, 1)
    frame.evaluate.assert_not_called()


def test_mapping_display_name_collision_is_rejected_before_assignment():
    class SameRepr:
        def __repr__(self):
            return "same"

    value = {SameRepr(): 1, SameRepr(): 2}
    frame = Mock()
    parent = server_eval.Value(frame, value, ValueFormat(), evaluate_name="value")
    with pytest.raises(DebugpyServerError, match="Ambiguous"):
        parent.set_variable("same", "side_effect()", ValueFormat())
    frame.evaluate.assert_not_called()


def test_string_inspector_children_are_read_only():
    children = list(StrInspector("ab").indexed_children())
    assert [child.value for child in children] == [ord("a"), ord("b")]
    assert [child.expr("value") for child in children] == ["value[0]", "value[1]"]
    assert all(
        child.presentation_hint() == {"attributes": ["readOnly"]} for child in children
    )
