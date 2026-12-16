# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import sys
import pytest

from debugpy.common.configuration import (
    validate_integration_options,
    validate_prioritize_tensor_metadata,
)
from debugpy.server import api
from debugpy.server.eval import Value, VariableContainer
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.children import is_tensor_like
from debugpy.server.inspect.registry import inspectors as custom_inspectors


class FakeTorchTensor:
    """Iterable tensor-like object modeled after torch.Tensor."""

    def __init__(self, rows: list[list[float]]):
        self._rows = rows
        self.shape = (len(rows), len(rows[0])) if rows else (0,)
        self.dtype = "torch.float32"
        self.device = "cpu"
        self.ndim = 2
        self.requires_grad = False
        self.grad_fn = None
        self.a_first = 1
        self.z_last = 2

    def size(self):
        return self.shape

    def __len__(self):
        return len(self._rows)

    def __getitem__(self, index):
        return self._rows[index]

    def __iter__(self):
        return iter(self._rows)


class HostileObject:
    def __getattribute__(self, name: str):
        raise RuntimeError(f"boom on {name}")


class CallableShapeObject:
    def shape(self):
        return (2, 3)

    dtype = "float32"


class MappingWithShape(dict):
    shape = (2, 3)
    dtype = "float32"


class ClassWithShape:
    shape = (2, 3)
    dtype = "float32"


def test_validate_prioritize_tensor_metadata():
    assert validate_prioritize_tensor_metadata(False) is False
    assert validate_prioritize_tensor_metadata(True) is True

    for invalid in (None, "true", "false", 1, 0, [], {}):
        with pytest.raises(ValueError, match="prioritizeTensorMetadata"):
            validate_prioritize_tensor_metadata(invalid)

    validate_integration_options({})
    validate_integration_options({"prioritizeTensorMetadata": True})
    with pytest.raises(ValueError, match="prioritizeTensorMetadata"):
        validate_integration_options({"prioritizeTensorMetadata": "yes"})


def test_is_tensor_like_detection_and_safety():
    before_modules = set(sys.modules)

    assert is_tensor_like(FakeTorchTensor([[1.0, 2.0]])) is True
    assert is_tensor_like(ClassWithShape) is False
    assert is_tensor_like(ClassWithShape()) is True
    assert is_tensor_like(CallableShapeObject()) is False
    assert is_tensor_like(MappingWithShape(a=1)) is False
    assert is_tensor_like(HostileObject()) is False
    assert is_tensor_like(42) is False
    assert is_tensor_like("hello") is False
    assert is_tensor_like([1, 2, 3]) is False
    assert is_tensor_like(object()) is False

    # Known MRO match without importing torch.
    SimulatedTorchTensor = type("Tensor", (), {"__module__": "torch"})
    assert is_tensor_like(SimulatedTorchTensor()) is True
    assert is_tensor_like(SimulatedTorchTensor) is False

    for mod in ("torch", "tensorflow", "jax", "cupy", "mlx"):
        if mod not in before_modules:
            assert mod not in sys.modules


def test_is_tensor_like_does_not_invoke_dynamic_getattr(monkeypatch):
    monkeypatch.setattr(VariableContainer, "_all", {})
    monkeypatch.setitem(api._config, "variablePresentation", {})
    fmt = ValueFormat()

    class DynamicAttrObject:
        def __init__(self):
            self.calls: list[str] = []
            self.value = 1

        def __getattr__(self, name: str):
            self.calls.append(name)
            return (1, 2) if name == "shape" else "float32"

    obj = DynamicAttrObject()
    assert is_tensor_like(obj) is False
    assert obj.calls == []

    val = Value(None, obj, fmt, evaluate_name="obj", prioritize_tensor_metadata=True)
    _ = val.__getstate__()
    names = [v.name for v in val.variables({"indexed", "named"}, fmt, fmt)]
    assert "value" in names
    assert obj.calls == []


def test_tensor_ordering_default_vs_prioritized_non_grouping(monkeypatch):
    monkeypatch.setattr(VariableContainer, "_all", {})
    monkeypatch.setitem(api._config, "variablePresentation", {})
    fmt = ValueFormat()
    tensor = FakeTorchTensor([[1.0, 2.0], [3.0, 4.0]])

    default_val = Value(
        None, tensor, fmt, evaluate_name="t", prioritize_tensor_metadata=False
    )
    default_names = [
        v.name for v in default_val.variables({"indexed", "named"}, fmt, fmt)
    ]
    assert default_names[:2] == ["[0]", "[1]"]
    assert default_names.index("a_first") < default_names.index("shape")

    prioritized_val = Value(
        None, tensor, fmt, evaluate_name="t", prioritize_tensor_metadata=True
    )
    prioritized_vars = list(prioritized_val.variables({"indexed", "named"}, fmt, fmt))
    prioritized_names = [v.name for v in prioritized_vars]

    expected_prefix = [
        "shape",
        "dtype",
        "device",
        "ndim",
        "requires_grad",
        "grad_fn",
        "[0]",
        "[1]",
    ]
    assert prioritized_names[: len(expected_prefix)] == expected_prefix
    assert prioritized_names.count("shape") == 1
    assert "size" not in prioritized_names[: len(expected_prefix)]
    assert prioritized_vars[0].evaluate_name == "(t).shape"
    assert prioritized_vars[1].evaluate_name == "(t).dtype"

    # Filter = indexed must never leak named metadata.
    indexed_only = [v.name for v in prioritized_val.variables({"indexed"}, fmt, fmt)]
    assert indexed_only == ["[0]", "[1]"]

    # Filter = named must return prioritized metadata first, no indexed children.
    named_only = [v.name for v in prioritized_val.variables({"named"}, fmt, fmt)]
    assert named_only[:6] == [
        "shape",
        "dtype",
        "device",
        "ndim",
        "requires_grad",
        "grad_fn",
    ]
    assert "[0]" not in named_only and "[1]" not in named_only

    # Paging must match full list without duplicates or omissions.
    paged: list[str] = []
    for start in range(0, len(prioritized_names), 3):
        paged.extend(
            v.name
            for v in prioritized_val.variables(
                {"indexed", "named"}, fmt, fmt, start=start, count=3
            )
        )
    assert paged == prioritized_names


def test_tensor_ordering_with_variable_presentation_grouping(monkeypatch):
    monkeypatch.setattr(VariableContainer, "_all", {})
    monkeypatch.setitem(
        api._config,
        "variablePresentation",
        {"special": "group", "function": "group"},
    )
    fmt = ValueFormat()
    tensor = FakeTorchTensor([[1.0, 2.0], [3.0, 4.0]])

    val = Value(None, tensor, fmt, evaluate_name="t", prioritize_tensor_metadata=True)
    names = [v.name for v in val.variables({"indexed", "named"}, fmt, fmt)]

    assert names[:6] == [
        "shape",
        "dtype",
        "device",
        "ndim",
        "requires_grad",
        "grad_fn",
    ]
    assert names[6:8] == ["special variables", "function variables"]
    assert names[8:10] == ["[0]", "[1]"]
    assert names.count("shape") == 1
    assert "size" not in names[:10]

    # Even with function="inline", callable size() must not be prioritized.
    monkeypatch.setitem(
        api._config,
        "variablePresentation",
        {"special": "group", "function": "inline"},
    )
    inline_fn_names = [v.name for v in val.variables({"indexed", "named"}, fmt, fmt)]
    assert inline_fn_names[:6] == [
        "shape",
        "dtype",
        "device",
        "ndim",
        "requires_grad",
        "grad_fn",
    ]
    assert inline_fn_names[6] == "special variables"
    assert inline_fn_names[7:9] == ["[0]", "[1]"]
    assert "size" in inline_fn_names[9:]


def test_custom_inspector_not_reordered(monkeypatch):
    monkeypatch.setattr(VariableContainer, "_all", {})
    monkeypatch.setitem(api._config, "variablePresentation", {})
    fmt = ValueFormat()

    class CustomTensor:
        shape = (2, 3)
        dtype = "float32"

    def custom_children(obj):
        return {"first_custom": 1, "shape": obj.shape}

    registration = custom_inspectors.register(CustomTensor, custom_children)
    try:
        val = Value(
            None,
            CustomTensor(),
            fmt,
            evaluate_name="ct",
            prioritize_tensor_metadata=True,
        )
        names = [v.name for v in val.variables({"indexed", "named"}, fmt, fmt)]
        assert names == ["first_custom", "shape"]
    finally:
        registration.unregister()


def test_numpy_ndarray_prioritized_and_paged(monkeypatch):
    numpy = pytest.importorskip("numpy", reason="numpy is not installed")
    monkeypatch.setattr(VariableContainer, "_all", {})
    monkeypatch.setitem(api._config, "variablePresentation", {})
    fmt = ValueFormat()
    arr = numpy.arange(24, dtype=numpy.float32).reshape(2, 3, 4)

    default_val = Value(
        None, arr, fmt, evaluate_name="arr", prioritize_tensor_metadata=False
    )
    default_names = [
        v.name for v in default_val.variables({"indexed", "named"}, fmt, fmt)
    ]
    assert default_names[0] == "[0:2] "

    prioritized_val = Value(
        None, arr, fmt, evaluate_name="arr", prioritize_tensor_metadata=True
    )
    prioritized_vars = list(prioritized_val.variables({"indexed", "named"}, fmt, fmt))
    prioritized_names = [v.name for v in prioritized_vars]
    expected_prefix = [
        "shape",
        "dtype",
        *(["device"] if hasattr(arr, "device") else []),
        "ndim",
        "size",
        "strides",
        "[0:2] ",
    ]
    assert prioritized_names[: len(expected_prefix)] == expected_prefix
    assert prioritized_names.count("shape") == 1
    assert prioritized_vars[0].evaluate_name == "(arr).shape"

    indexed_only = [v.name for v in prioritized_val.variables({"indexed"}, fmt, fmt)]
    assert indexed_only == ["[0:2] "]

    paged: list[str] = []
    for start in range(0, len(prioritized_names), 4):
        paged.extend(
            v.name
            for v in prioritized_val.variables(
                {"indexed", "named"}, fmt, fmt, start=start, count=4
            )
        )
    assert paged == prioritized_names


@pytest.mark.parametrize("prioritize_tensor", [False, True])
def test_numpy_ndarray_grouped_filter_consistency(monkeypatch, prioritize_tensor):
    numpy = pytest.importorskip("numpy", reason="numpy is not installed")
    monkeypatch.setattr(VariableContainer, "_all", {})
    monkeypatch.setitem(
        api._config,
        "variablePresentation",
        {"special": "group", "function": "group"},
    )
    fmt = ValueFormat()
    arr = numpy.arange(6, dtype=numpy.float32).reshape(2, 3)

    val = Value(
        None,
        arr,
        fmt,
        evaluate_name="arr",
        prioritize_tensor_metadata=prioritize_tensor,
    )
    unfiltered_names = [v.name for v in val.variables({"indexed", "named"}, fmt, fmt)]
    named_names = [v.name for v in val.variables({"named"}, fmt, fmt)]
    indexed_names = [v.name for v in val.variables({"indexed"}, fmt, fmt)]

    assert indexed_names == ["[0:2] "]
    assert list(val.variables({"indexed"}, fmt, fmt, start=1, count=1)) == []
    assert "special variables" in named_names
    assert "function variables" in named_names
    assert [n for n in unfiltered_names if n != "[0:2] "] == named_names

    if prioritize_tensor:
        expected_prefix = [
            "shape",
            "dtype",
            *(["device"] if hasattr(arr, "device") else []),
            "ndim",
            "size",
            "strides",
            "special variables",
            "function variables",
            "[0:2] ",
        ]
        assert unfiltered_names[: len(expected_prefix)] == expected_prefix
    else:
        assert unfiltered_names[:3] == [
            "special variables",
            "function variables",
            "[0:2] ",
        ]

    paged: list[str] = []
    for start in range(0, len(unfiltered_names), 3):
        paged.extend(
            v.name
            for v in val.variables({"indexed", "named"}, fmt, fmt, start=start, count=3)
        )
    assert paged == unfiltered_names

    monkeypatch.setitem(
        api._config,
        "variablePresentation",
        {"special": "hide", "function": "group"},
    )
    unfiltered_hidden = [v.name for v in val.variables({"indexed", "named"}, fmt, fmt)]
    named_hidden = [v.name for v in val.variables({"named"}, fmt, fmt)]
    assert "special variables" not in unfiltered_hidden
    assert "function variables" in unfiltered_hidden
    assert [n for n in unfiltered_hidden if n != "[0:2] "] == named_hidden
