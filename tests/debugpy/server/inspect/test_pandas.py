# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import pathlib
import subprocess
import sys
import textwrap
from unittest.mock import Mock

import pytest

import debugpy
from debugpy.server import api, eval as dap
from debugpy.server.errors import DebugpyServerError
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import (
    CustomInspector,
    NumpyInspector,
    inspect_children,
)
from debugpy.server.inspect.pandas import PandasChildObject, PandasInspector
from debugpy.server.inspect.repr import formatted_repr


@pytest.fixture
def pd():
    return pytest.importorskip("pandas")


@pytest.fixture(autouse=True)
def isolate_variables(monkeypatch):
    monkeypatch.setattr(dap.VariableContainer, "_all", {})


def make_value(pd, kind, labels):
    if kind == "DataFrame":
        return pd.DataFrame(
            [[10, 20, 30], [40, 50, 60]], columns=labels, index=[1000, 2000]
        )
    if kind == "Series":
        return pd.Series([10, 20, 30], index=labels, name="amount")
    return pd.Index(labels)


@pytest.mark.parametrize("kind", ["DataFrame", "Series", "Index"])
@pytest.mark.parametrize("labels", ["integer", "duplicate", "multiindex"])
def test_positional_children(pd, kind, labels):
    labels = {
        "integer": [100, 200, 300],
        "duplicate": ["same", "same", "other"],
        "multiindex": pd.MultiIndex.from_tuples([("a", 1), ("a", 1), ("b", 2)]),
    }[labels]
    value = make_value(pd, kind, labels)
    inspector = inspect_children(value)
    assert isinstance(inspector, PandasInspector)
    children = list(inspector.indexed_children())
    assert inspector.indexed_children_count() == len(children) == 3
    names = [child.display_name(ValueFormat()) for child in children]
    assert len(set(names)) == len(names)
    for position, child in enumerate(children):
        assert names[position].startswith(f"[{position}]")
        actual = eval(child.expr("objects[0]"), {"objects": [value]})
        if kind == "DataFrame":
            pd.testing.assert_series_equal(actual, child.value)
        else:
            assert actual == child.value
        assert child.presentation_hint() == {"attributes": ["readOnly"]}


@pytest.mark.parametrize("kind", ["DataFrame", "Series", "Index"])
@pytest.mark.parametrize("grouped", [False, True])
def test_counts_metadata_and_pages(pd, monkeypatch, kind, grouped):
    value = make_value(pd, kind, [100, 100, 300])
    monkeypatch.setitem(
        api._config,
        "variablePresentation",
        {"special": "group", "function": "group"} if grouped else {},
    )
    parent = dap.Value(None, value, ValueFormat(), evaluate_name="value")
    state = parent.__getstate__()
    inspector = inspect_children(value)
    named = list(inspector.named_children())
    assert state["namedVariables"] == len(named) == 7
    assert state["indexedVariables"] == 3
    assert all(
        child.presentation_hint() == {"attributes": ["readOnly"]} for child in named
    )
    assert dict((child.name, child.value) for child in named)["shape"] == value.shape
    assert all(category == "regular" for _, category in inspector.all_named_children())
    for filter in ({"indexed"}, {"named"}, {"indexed", "named"}):
        all_children = list(parent.variables(filter, ValueFormat(), ValueFormat()))
        expected_count = sum(
            state[key]
            for flag, key in (
                ("named", "namedVariables"),
                ("indexed", "indexedVariables"),
            )
            if flag in filter
        )
        assert len(all_children) == expected_count
        for start, count in (
            (0, 1),
            (1, 2),
            (2, 3),
            (3, 2),
            (9, 3),
            (20, 1),
            (2, None),
        ):
            children = list(
                parent.variables(filter, ValueFormat(), ValueFormat(), start, count)
            )
            stop = None if count is None else start + count
            expected = all_children[start:stop]
            assert [(child.name, child.evaluate_name) for child in children] == [
                (child.name, child.evaluate_name) for child in expected
            ]


@pytest.mark.parametrize("kind", ["DataFrame", "Series", "Index"])
@pytest.mark.parametrize("grouped", [False, True])
def test_deep_page_only_computes_requested_positions(pd, monkeypatch, kind, grouped):
    if kind == "DataFrame":
        value = pd.DataFrame([range(2000)])
    elif kind == "Series":
        value = pd.Series(range(20_000))
    else:
        value = pd.RangeIndex(1_000_000_000)
    positions = []
    original = PandasChildObject.__init__

    def create(child, position, *args):
        positions.append(position)
        original(child, position, *args)

    monkeypatch.setattr(PandasChildObject, "__init__", create)
    monkeypatch.setitem(
        api._config,
        "variablePresentation",
        {"special": "group", "function": "group"} if grouped else {},
    )
    parent = dap.Value(None, value, ValueFormat(max_length=100))
    size = inspect_children(value).indexed_children_count()
    children = list(
        parent.variables(
            {"indexed"}, ValueFormat(), ValueFormat(), start=size - 2, count=2
        )
    )
    assert len(children) == 2
    assert positions == [size - 2, size - 1]


@pytest.mark.parametrize("rows,columns", [(0, 0), (0, 3), (3, 0), (3, 2)])
def test_empty_axes(pd, rows, columns):
    frame = pd.DataFrame(index=range(rows), columns=range(columns))
    inspector = inspect_children(frame)
    assert (
        inspector.indexed_children_count()
        == len(list(inspector.indexed_children()))
        == columns
    )
    assert (
        inspector.named_children_count() == len(list(inspector.named_children())) == 7
    )
    preview = formatted_repr(frame, ValueFormat())
    assert f"shape=({rows}, {columns})" in preview
    assert "<error" not in preview
    for value in (pd.Series([], dtype="Int64", name="empty"), pd.RangeIndex(0)):
        assert inspect_children(value).indexed_children_count() == 0
        assert list(inspect_children(value).indexed_children()) == []
        assert "shape=(0,)" in formatted_repr(value, ValueFormat())


def test_mixed_and_missing_values(pd):
    frame = pd.DataFrame(
        {
            "number": [1.5, float("nan")],
            "nullable": pd.Series([1, pd.NA], dtype="Int64"),
            "text": pd.Series(["x", None], dtype=object),
        }
    )
    before = frame.copy(deep=True)
    text = formatted_repr(frame, ValueFormat())
    for expected in ("1.5", "nan", "<NA>", "'x'", "None", "'nullable'"):
        assert expected in text
    pd.testing.assert_frame_equal(frame, before)


@pytest.mark.parametrize("kind", ["DataFrame", "Series"])
def test_default_preview_has_measured_cell_bounds(pd, monkeypatch, kind):
    value = (
        pd.DataFrame([[1] * 20] * 30)
        if kind == "DataFrame"
        else pd.Series(range(30), name="bounded")
    )
    accesses = []
    indexer_type = type(value.iat)
    original = indexer_type.__getitem__

    def getitem(indexer, key):
        if indexer.obj is value:
            accesses.append(key)
        return original(indexer, key)

    def forbidden(*args, **kwargs):
        raise AssertionError("Eager pandas rendering or conversion")

    monkeypatch.setattr(indexer_type, "__getitem__", getitem)
    for cls in (pd.DataFrame, pd.Series):
        for name in ("__repr__", "to_string", "to_numpy"):
            monkeypatch.setattr(cls, name, forbidden)
        for name in ("T", "style", "values"):
            monkeypatch.setattr(cls, name, property(forbidden), raising=False)
    monkeypatch.setattr(pd.RangeIndex, "_values", property(forbidden))
    options = ("display.max_rows", "display.max_columns", "display.max_colwidth")
    before = tuple(pd.get_option(name) for name in options)
    with pd.option_context(*(item for name in options for item in (name, None))):
        preview = formatted_repr(value, ValueFormat(max_length=10_000))
        assert "..." in preview
        assert "<error" not in preview
        assert len(accesses) == (100 if kind == "DataFrame" else 10)
        assert all(pd.get_option(name) is None for name in options)
        # Counting and serializing axis metadata must not reflect over .values.
        parent = dap.Value(None, value, ValueFormat(max_length=100))
        assert parent.__getstate__()["namedVariables"] == 7
        index = next(
            child
            for child in parent.variables({"named"}, ValueFormat(), ValueFormat())
            if child.name == "index"
        )
        assert index.__getstate__()["indexedVariables"] == len(value)
    assert tuple(pd.get_option(name) for name in options) == before


def test_budgets_contexts_and_hex(pd):
    value = pd.Series(range(15), index=range(100, 115), name="amount")
    default = formatted_repr(value, ValueFormat())
    assert "name='amount'" in default and "dtype=" in default
    assert "..." in default and "114: 14" not in default
    for context in ("clipboard", "repl"):
        text = formatted_repr(value, ValueFormat(context=context))
        assert "114: 14" in text and "..." not in text
    assert "0x64: 0x0" in formatted_repr(value, ValueFormat(hex=True))
    for limit in (0, 1, 2, 3, 17, 100):
        text = formatted_repr(
            value, ValueFormat(max_length=limit, truncation_suffix="...")
        )
        assert len(text) <= limit
        assert text.endswith("..."[:limit])


@pytest.mark.parametrize("kind", ["series", "index", "dtypes", "dtype"])
def test_categorical_dtype_never_renders_the_category_vocabulary(pd, monkeypatch, kind):
    dtype = pd.CategoricalDtype([f"category-{i}" for i in range(10_000)])
    series = pd.Series(["category-0"], dtype=dtype)
    value = {
        "series": series,
        "index": pd.CategoricalIndex(series),
        "dtypes": series.to_frame().dtypes,
        "dtype": dtype,
    }[kind]
    calls = []

    def forbidden_repr(value):
        calls.append(value)
        raise AssertionError("CategoricalDtype.__repr__ renders all categories")

    monkeypatch.setattr(pd.CategoricalDtype, "__repr__", forbidden_repr)
    with pd.option_context("display.max_seq_items", None):
        preview = formatted_repr(
            value, ValueFormat(max_length=128, truncation_suffix="...")
        )
        parent = dap.Value(None, value, ValueFormat(max_length=128))
        children = list(parent.variables({"named"}, ValueFormat(), ValueFormat()))
        for child in children:
            if isinstance(child.value, pd.CategoricalDtype):
                assert "category" in child.__getstate__()["value"]
    assert not calls
    assert "category" in preview and "<repr() error" not in preview
    assert len(preview) <= 128


def test_errors_are_visible_without_changing_options_or_contents(pd):
    class Broken:
        def __repr__(self):
            raise RuntimeError("broken scalar")

    class BrokenSeries(pd.Series):
        @property
        def iat(self):
            raise RuntimeError("unavailable cells")

    broken = Broken()
    value = pd.Series([broken], name="error")
    options = ("display.max_rows", "display.max_columns", "display.max_colwidth")
    before = tuple(pd.get_option(name) for name in options)
    assert "<repr() error: broken scalar>" in formatted_repr(value, ValueFormat())
    assert value.iloc[0] is broken
    assert "<error: unavailable cells>" in formatted_repr(
        BrokenSeries([1]), ValueFormat()
    )
    assert tuple(pd.get_option(name) for name in options) == before


def test_metadata_errors_are_visible_and_not_evaluable(pd):
    class Frame(pd.DataFrame):
        @property
        def dtypes(self):
            raise RuntimeError("unavailable dtypes")

    inspector = inspect_children(Frame([[1]]))
    child = next(
        child for child in inspector.named_children() if child.name == "dtypes"
    )
    assert isinstance(child.value, RuntimeError)
    assert child.expr("frame") is None
    assert "unavailable dtypes" in formatted_repr(child.value, ValueFormat())


@pytest.mark.parametrize("kind", ["DataFrame", "Series", "Index"])
def test_read_only_rejects_before_rhs_evaluation(pd, kind):
    value = make_value(pd, kind, [100, 200, 300])
    frame = Mock()
    parent = dap.Value(frame, value, ValueFormat())
    for name in ("[0] 100", "shape"):
        with pytest.raises(DebugpyServerError, match="read-only"):
            parent.set_variable(name, "side_effect()", ValueFormat())
    frame.evaluate.assert_not_called()


@pytest.mark.parametrize("kind", ["DataFrame", "Series", "Index"])
def test_custom_providers_take_precedence(pd, kind):
    value = make_value(pd, kind, [100, 200, 300])
    with debugpy.register_variable_formatter(
        type(value), lambda value, options: "custom"
    ):
        assert formatted_repr(value, ValueFormat()) == "custom"
    with debugpy.register_variable_inspector(type(value), lambda value: {"custom": 42}):
        assert isinstance(inspect_children(value), CustomInspector)
    assert isinstance(inspect_children(value), PandasInspector)
    assert "shape=" in formatted_repr(value, ValueFormat())
    numpy = pytest.importorskip("numpy")
    array = numpy.array([1, 2], dtype=numpy.int32)
    assert isinstance(inspect_children(array), NumpyInspector)
    assert formatted_repr(array, ValueFormat()) == "array([1, 2])"


def test_pandas_is_optional_and_never_imported():
    source = str(pathlib.Path(debugpy.__file__).parent.parent)
    code = f"import sys; sys.path.insert(0, {source!r})\n" + textwrap.dedent(
        """
        import importlib.abc
        attempts = []
        class NoPandas(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname == "pandas" or fullname.startswith("pandas."):
                    attempts.append(fullname)
                    raise ModuleNotFoundError("pandas is unavailable")
        sys.meta_path.insert(0, NoPandas())
        import debugpy
        from debugpy.server.inspect import ValueFormat
        from debugpy.server.inspect.children import inspect_children
        from debugpy.server.inspect.repr import formatted_repr
        assert formatted_repr([1, 2], ValueFormat()) == "[1, 2]"
        assert inspect_children({"a": 1}).indexed_children_count() == 1
        assert not attempts, attempts
        assert "pandas" not in sys.modules
        """
    )
    subprocess.run([sys.executable, "-I", "-B", "-c", code], check=True, timeout=15)
