# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest

from tests import debug
from tests.patterns import some

numpy = pytest.importorskip("numpy", reason="numpy is not installed")


def test_object_array_preview_hides_only_default_object_addresses():
    from debugpy.server.inspect import ValueFormat
    from debugpy.server.inspect.repr import formatted_repr

    class Plain:
        pass

    class CustomRepr:
        def __repr__(self):
            return "<custom repr at 0x1234>"

    class CustomStr(Plain):
        def __str__(self):
            return "<custom str at 0x5678>"

    plain, custom_repr, custom_str = Plain(), CustomRepr(), CustomStr()
    hidden_plain = f"<{Plain.__module__}.{Plain.__qualname__} object>"
    array = numpy.array([[plain, custom_repr, custom_str]], dtype=object)
    hide = ValueFormat(show_object_address=False)

    assert formatted_repr(array, ValueFormat()) == (
        f"array([[{plain!r}, {custom_repr!r}, {custom_str!s}]])"
    )
    assert formatted_repr(array, hide) == (
        f"array([[{hidden_plain}, {custom_repr!r}, {custom_str!s}]])"
    )

    for item, expected in (
        (plain, hidden_plain),
        (custom_repr, repr(custom_repr)),
        (custom_str, str(custom_str)),
    ):
        scalar = numpy.array(item, dtype=object)
        assert formatted_repr(scalar, ValueFormat()) == str(item)
        assert formatted_repr(scalar, hide) == expected


@pytest.mark.parametrize(
    "cell", [pytest.param({"value": 1}, id="dict"), pytest.param([1], id="list")]
)
def test_masked_object_scalar_preview_preserves_mask(cell):
    from debugpy.server.inspect import ValueFormat
    from debugpy.server.inspect.repr import formatted_repr

    data = numpy.empty((), dtype=object)
    data[()] = cell
    masked = numpy.ma.array(data, mask=True)

    assert formatted_repr(masked, ValueFormat()) == "--"
    assert formatted_repr(masked, ValueFormat(show_object_address=False)) == "--"


@pytest.mark.parametrize("shape,index", [((), ()), ((1, 1), (0, 0))])
def test_object_array_preview_hides_addresses_inside_builtin_container_cells(
    shape, index
):
    from debugpy.server.inspect import ValueFormat
    from debugpy.server.inspect.repr import formatted_repr

    class Plain:
        pass

    class CustomList(list):
        def __repr__(self):
            return "<custom list repr at 0x1234>"

    plain = Plain()
    custom = CustomList([plain])
    cell = {"items": [plain, (plain,), custom]}
    array = numpy.empty(shape, dtype=object)
    array[index] = cell

    def preview(value):
        return f"array([[{value}]])" if shape else value

    hidden = f"<{Plain.__module__}.{Plain.__qualname__} object>"
    hide = ValueFormat(show_object_address=False, circular_ref_marker="<cycle>")
    assert formatted_repr(array, ValueFormat()) == preview(repr(cell))
    expected = f"{{'items': [{hidden}, ({hidden},), {custom!r}]}}"
    assert formatted_repr(array, hide) == preview(expected)

    cell["self"] = cell
    assert formatted_repr(array, hide) == preview(expected[:-1] + ", 'self': <cycle>}")


@pytest.mark.parametrize(
    ("start", "count", "indices", "include_length"),
    [
        pytest.param(500, 2, [510, 511], False, id="deep-page"),
        pytest.param(0, 1, [10], False, id="first-page"),
        pytest.param(999, 5, [1009], True, id="last-page"),
        pytest.param(1000, 1, [], True, id="length-only"),
        pytest.param(1001, 1, [], False, id="past-end"),
        pytest.param(999, None, [1009], True, id="unbounded-tail"),
    ],
)
def test_ndarray_range_paging(monkeypatch, start, count, indices, include_length):
    from debugpy.server.eval import (
        IndexedVariablesGroup,
        VariableContainer,
        ValueFormat,
    )

    class CountedArray:
        def __init__(self):
            self.values = numpy.arange(1010) * 2
            self.reads = []

        def __len__(self):
            return len(self.values)

        def __getitem__(self, index):
            self.reads.append(index)
            return self.values[index]

    array = CountedArray()
    registry = {}
    monkeypatch.setattr(VariableContainer, "_all", registry)
    fmt = ValueFormat()
    # The array can shrink after the debugger creates the group.
    group = IndexedVariablesGroup(None, array, 10, 1020, fmt, "values")
    assert group.__getstate__()["indexedVariables"] == 1001

    page = list(group.variables({"indexed"}, fmt, fmt, start, count))

    expected: list[tuple[str, int, str | None]] = [
        (str(i), i * 2, f"(values)[{i}]") for i in indices
    ]
    if include_length:
        expected.append(("len()", len(array), None))
    assert [(item.name, item.value, item.evaluate_name) for item in page] == expected
    if include_length:
        assert page[-1].id == 0
        assert page[-1].__getstate__()["presentationHint"] == {
            "attributes": ["readOnly"]
        }
    assert all(item.id != 0 for item in page[: len(indices)])
    assert array.reads == indices
    assert set(registry) - {group.id} == {item.id for item in page if item.id != 0}


def test_ndarray(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import numpy
        import debuggee

        debuggee.setup()
        a = numpy.array([123, 456], numpy.int32)
        print(a)  # @bp

    with debug.Session() as session:
        session.config["variablePresentation"] = {"all": "hide", "protected": "inline"}
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]
        vars = session.request(
            "variables",
            {"variablesReference": globals_ref},
        )["variables"]
        print(vars)

        # Fetch children variables of the array.
        (a,) = (v for v in vars if v["name"] == "a")
        a_vars = session.request(
            "variables",
            {"variablesReference": a["variablesReference"]},
        )["variables"]
        print(a_vars)

        # Fetch the actual array items
        (items,) = (v for v in a_vars if v["name"] == "[0:2] ")
        a_items = session.request(
            "variables",
            {"variablesReference": items["variablesReference"]},
        )["variables"]
        print(a_items)

        assert a_items == [
            some.dict.containing(
                {
                    "type": "int32",
                    "name": "0",
                    "value": "123",
                    "variablesReference": some.int,
                }
            ),
            some.dict.containing(
                {
                    "type": "int32",
                    "name": "1",
                    "value": "456",
                    "variablesReference": some.int,
                }
            ),
            some.dict.containing(
                {
                    "type": "int",
                    "name": "len()",
                    "value": "2",
                    "presentationHint": {"attributes": ["readOnly"]},
                    "variablesReference": 0,
                }
            ),
        ]

        tail = session.request(
            "variables",
            {"variablesReference": items["variablesReference"], "start": 1, "count": 0},
        )["variables"]
        assert [(item["name"], item["value"]) for item in tail] == [
            ("1", "456"),
            ("len()", "2"),
        ]

        session.request_continue()


def test_large_ndarray_is_paged_not_dumped(pyfile, target, run):
    # gh-1310 / gh-1494 / gh-1660 / gh-1968: the Variables pane must not freeze on
    # large / high-dimensional arrays. The (6,)*10 array is presented as six
    # indexed children (its first dimension), with a bounded value preview.
    @pyfile
    def code_to_debug():
        import numpy
        import debuggee

        debuggee.setup()
        # 6**10 == 60_466_176 elements; a naive full enumeration would hang.
        q_table = numpy.zeros((6,) * 10)
        print(q_table.size)  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]
        vars = session.request(
            "variables",
            {"variablesReference": globals_ref},
        )["variables"]

        (q,) = (v for v in vars if v["name"] == "q_table")

        # Paged by first dimension only - NOT by total element count.
        assert q["indexedVariables"] == 6
        # The repr is truncated, not a multi-megabyte dump.
        assert len(q["value"]) <= 1100

        # Expanding the array yields the indexed-range group plus named children.
        a_vars = session.request(
            "variables",
            {"variablesReference": q["variablesReference"]},
        )["variables"]
        (items,) = (v for v in a_vars if v["name"].startswith("[0:"))
        assert items["indexedVariables"] == 6 + 1  # 6 rows + len()

        session.request_continue()


@pytest.mark.parametrize("summary", [None, "metadata", "statistics"])
def test_repl_ndarray_summary_preserves_paging(pyfile, target, run, summary):
    @pyfile
    def code_to_debug():
        import numpy
        import debuggee

        debuggee.setup()
        scalar = numpy.array(7, dtype="int32")
        empty = numpy.empty((0, 3), dtype="float32")
        objects = numpy.array([object(), object()])
        exact_limit = numpy.arange(8192, dtype="int32")[::-2]
        large = numpy.arange(100_000, dtype="int32")
        print(scalar.size, empty.size, objects.size, exact_limit.size, large.size)  # @bp

    with debug.Session() as session:
        if summary is not None:
            session.config["variablePresentation"] = {"numpyArraySummary": summary}
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        frame_id = session.wait_for_stop().frame_id

        def evaluate(expression, context="repl", **options):
            return session.request(
                "evaluate",
                {
                    "frameId": frame_id,
                    "context": context,
                    "expression": expression,
                    **options,
                },
            )

        result = evaluate("large")
        watch = evaluate("large", "watch")
        assert result["indexedVariables"] == watch["indexedVariables"] == 100_000
        assert watch["result"].startswith("array([0, 1, 2")
        if summary is None:
            assert result["result"] == watch["result"]
        else:
            large_text = "ndarray(shape=(100000,), dtype=int32"
            if summary == "statistics":
                large_text += ", statistics skipped: more than 4096 elements"
            assert result["result"] == large_text + ")"
            truncated = evaluate(
                "scalar",
                format={"debugpy.maxLength": 10, "debugpy.truncationSuffix": ".."},
            )
            assert truncated["result"] == "ndarray(.."
            if summary == "metadata":
                assert evaluate("scalar")["result"] == "ndarray(shape=(), dtype=int32)"
            else:
                assert evaluate("scalar")["result"] == (
                    "ndarray(shape=(), dtype=int32, min=7, max=7)"
                )
                assert evaluate("empty")["result"] == (
                    "ndarray(shape=(0, 3), dtype=float32, statistics skipped: empty array)"
                )
                assert evaluate("objects")["result"] == (
                    "ndarray(shape=(2,), dtype=object, statistics skipped: unsupported dtype)"
                )
                assert evaluate("exact_limit")["result"] == (
                    "ndarray(shape=(4096,), dtype=int32, min=1, max=8191)"
                )
                bound = numpy.finfo(numpy.longdouble).max
                assert evaluate(
                    "numpy.array([-numpy.finfo(numpy.longdouble).max, "
                    "numpy.finfo(numpy.longdouble).max])"
                )["result"] == (
                    f"ndarray(shape=(2,), dtype={bound.dtype.name}, "
                    f"min={-bound!s}, max={bound!s})"
                )

        children = session.request(
            "variables", {"variablesReference": result["variablesReference"]}
        )["variables"]
        (items,) = (v for v in children if v["name"].startswith("[0:"))
        page = session.request(
            "variables",
            {
                "variablesReference": items["variablesReference"],
                "start": 80_123,
                "count": 2,
            },
        )["variables"]
        assert [(v["name"], v["value"]) for v in page] == [
            ("80123", "80123"),
            ("80124", "80124"),
        ]
        session.request_continue()


def test_prioritize_tensor_metadata_dap(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import numpy
        import debuggee

        debuggee.setup()

        class FakeTensor:
            def __init__(self):
                self._rows = [[1.0, 2.0], [3.0, 4.0]]
                self.shape = (2, 2)
                self.dtype = "float32"
                self.device = "cpu"
                self.ndim = 2
                self.requires_grad = False
                self.grad_fn = None
                self.alpha = 1

            def size(self):
                return self.shape

            def __len__(self):
                return len(self._rows)

            def __getitem__(self, index):
                return self._rows[index]

            def __iter__(self):
                return iter(self._rows)

        arr = numpy.arange(24, dtype=numpy.float32).reshape(2, 3, 4)
        tensor = FakeTensor()
        print(arr.shape, tensor.shape)  # @bp

    with debug.Session() as session:
        session.config["prioritizeTensorMetadata"] = True
        session.config["variablePresentation"] = {
            "special": "group",
            "function": "group",
        }
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        locals_ref = scopes[0]["variablesReference"]
        local_vars = session.request(
            "variables",
            {"variablesReference": locals_ref},
        )["variables"]

        (arr_var,) = (v for v in local_vars if v["name"] == "arr")
        arr_children = session.request(
            "variables",
            {"variablesReference": arr_var["variablesReference"]},
        )["variables"]
        arr_names = [v["name"] for v in arr_children]
        expected_arr_prefix = [
            "shape",
            "dtype",
            *(["device"] if hasattr(numpy.zeros(1), "device") else []),
            "ndim",
            "size",
            "strides",
            "special variables",
            "function variables",
            "[0:2] ",
        ]
        assert arr_names[: len(expected_arr_prefix)] == expected_arr_prefix
        assert arr_children[0]["value"] == "(2, 3, 4)"
        assert arr_children[0]["evaluateName"] == "(arr).shape"

        (tensor_var,) = (v for v in local_vars if v["name"] == "tensor")
        tensor_children = session.request(
            "variables",
            {"variablesReference": tensor_var["variablesReference"]},
        )["variables"]
        tensor_names = [v["name"] for v in tensor_children]
        assert tensor_names[:10] == [
            "shape",
            "dtype",
            "device",
            "ndim",
            "requires_grad",
            "grad_fn",
            "special variables",
            "function variables",
            "[0]",
            "[1]",
        ]
        assert tensor_children[0]["value"] == "(2, 2)"
        assert tensor_children[0]["evaluateName"] == "(tensor).shape"

        # Indexed-only filter must not leak named metadata.
        tensor_indexed = session.request(
            "variables",
            {
                "variablesReference": tensor_var["variablesReference"],
                "filter": "indexed",
            },
        )["variables"]
        assert [v["name"] for v in tensor_indexed] == ["[0]", "[1]"]

        session.request_continue()


def test_prioritize_tensor_metadata_invalid_config(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

    with pytest.raises(Exception, match="prioritizeTensorMetadata"):
        with debug.Session() as session:
            session.config["prioritizeTensorMetadata"] = "yes"
            with run(session, target(code_to_debug)):
                pass


@pytest.mark.parametrize("prioritize_tensor", [False, True])
def test_ndarray_filter_named_matches_unfiltered_grouped(
    pyfile, target, run, prioritize_tensor
):
    @pyfile
    def code_to_debug():
        import numpy
        import debuggee

        debuggee.setup()
        arr = numpy.arange(6, dtype=numpy.int32).reshape(2, 3)
        empty = numpy.array([], dtype=numpy.int32)
        print(arr.shape, empty.shape)  # @bp

    with debug.Session() as session:
        session.config["prioritizeTensorMetadata"] = prioritize_tensor
        session.config["variablePresentation"] = {
            "special": "group",
            "function": "group",
        }
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        locals_ref = scopes[0]["variablesReference"]
        local_vars = {
            v["name"]: v
            for v in session.request("variables", {"variablesReference": locals_ref})[
                "variables"
            ]
        }

        arr_ref = local_vars["arr"]["variablesReference"]
        unfiltered = session.request("variables", {"variablesReference": arr_ref})[
            "variables"
        ]
        named_only = session.request(
            "variables", {"variablesReference": arr_ref, "filter": "named"}
        )["variables"]
        indexed_only = session.request(
            "variables", {"variablesReference": arr_ref, "filter": "indexed"}
        )["variables"]

        unfiltered_names = [v["name"] for v in unfiltered]
        named_names = [v["name"] for v in named_only]
        assert [v["name"] for v in indexed_only] == ["[0:2] "]
        assert "special variables" in named_names
        assert "function variables" in named_names
        assert [n for n in unfiltered_names if n != "[0:2] "] == named_names

        paged: list[str] = []
        for start in range(0, len(unfiltered_names), 4):
            page = session.request(
                "variables",
                {"variablesReference": arr_ref, "start": start, "count": 4},
            )["variables"]
            paged.extend(v["name"] for v in page)
        assert paged == unfiltered_names

        empty_ref = local_vars["empty"]["variablesReference"]
        empty_unfiltered = [
            v["name"]
            for v in session.request("variables", {"variablesReference": empty_ref})[
                "variables"
            ]
        ]
        empty_named = [
            v["name"]
            for v in session.request(
                "variables", {"variablesReference": empty_ref, "filter": "named"}
            )["variables"]
        ]
        empty_indexed = session.request(
            "variables", {"variablesReference": empty_ref, "filter": "indexed"}
        )["variables"]
        assert empty_indexed == []
        assert empty_unfiltered == empty_named

        session.request_continue()
