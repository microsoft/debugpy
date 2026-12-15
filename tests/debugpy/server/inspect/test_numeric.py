import pytest
from decimal import Decimal
from fractions import Fraction
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import inspect_children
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
    from collections.abc import Mapping, Sequence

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
