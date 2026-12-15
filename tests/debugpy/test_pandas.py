# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import ast
import os

import debugpy
import pytest

from debugpy.common.messaging import MessageHandlingError
from tests import debug


pytest.importorskip("pandas", reason="pandas is not installed")


def assert_backend(session, stop, backend):
    def evaluate(expression):
        return session.request(
            "evaluate", {"frameId": stop.frame_id, "expression": expression}
        )["result"]

    engine = "__import__('debugpy.server.tracing', fromlist=['tracer']).tracer._engine"
    frame = (
        "__import__('debugpy.server.tracing.frames', fromlist=['StackFrame'])"
        f".StackFrame.get({stop.frame_id}).python_frame"
    )
    expected = "SettraceEngine" if backend == "settrace" else "MonitoringEngine"
    assert ast.literal_eval(evaluate(f"type({engine}).__name__")) == expected
    if backend == "settrace":
        assert evaluate(f"{frame}.f_trace == {engine}._trace_callback") == "True"
    else:
        monitoring = "__import__('sys').monitoring"
        assert (
            evaluate(
                f"{monitoring}.get_local_events({monitoring}.DEBUGGER_ID, "
                f"{frame}.f_code) & {monitoring}.events.LINE != 0"
            )
            == "True"
        )
    loaded = ast.literal_eval(evaluate("__import__('debugpy').__file__"))
    assert os.path.realpath(loaded) == os.path.realpath(debugpy.__file__)


@pytest.mark.parametrize("grouped", [False, True])
def test_pandas_variables(pyfile, target, run, tracing_backend, grouped):
    @pyfile
    def code_to_debug():
        import pandas as pd
        import debuggee

        debuggee.setup()
        df = pd.DataFrame(
            [[10, 20, 30], [40, 50, 60]],
            columns=["amount", "amount", "category"],
            index=[100, 200],
        )
        series = pd.Series([10, 20, 30], index=[100, 100, 300], name="amount")
        multi = pd.Series(
            [10, 20, 30],
            index=pd.MultiIndex.from_tuples([("x", 1), ("x", 1), ("y", 2)]),
        )
        empty = pd.DataFrame(index=[100, 200])
        categorical = pd.Series(
            pd.Categorical(["one"], categories=["one", "two", "three"])
        )
        before = df.copy(deep=True)
        print(df.shape)  # @bp
        pd.testing.assert_frame_equal(df, before)
        assert series.tolist() == [10, 20, 30]
        assert multi.iloc[-1] == 30
        assert empty.shape == (2, 0)
        assert categorical.iloc[0] == "one"
        assert not hasattr(pd, "_debugpy_side_effect")

    with debug.Session() as session:
        session.config["variablePresentation"] = (
            {"special": "group", "function": "group"} if grouped else {}
        )
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)
        stop = session.wait_for_stop()
        assert_backend(session, stop, tracing_backend)
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        variables = session.request(
            "variables", {"variablesReference": scopes[0]["variablesReference"]}
        )["variables"]
        variables = {variable["name"]: variable for variable in variables}

        def children(variable, **arguments):
            return session.request(
                "variables",
                {"variablesReference": variable["variablesReference"], **arguments},
            )["variables"]

        def evaluate(expression, **arguments):
            return session.request(
                "evaluate",
                {"frameId": stop.frame_id, "expression": expression, **arguments},
            )["result"]

        df = variables["df"]
        assert df["indexedVariables"] == 3
        assert df["namedVariables"] == 7
        assert "shape=(2, 3)" in df["value"] and "'amount'" in df["value"]
        columns = children(df, filter="indexed")
        assert [column["name"] for column in columns] == [
            "[0] 'amount'",
            "[1] 'amount'",
            "[2] 'category'",
        ]
        assert len(children(df, filter="named")) == df["namedVariables"]
        all_children = children(df)
        assert len(all_children) == df["indexedVariables"] + df["namedVariables"]
        assert [
            (child["name"], child["value"], child["evaluateName"])
            for child in children(df, start=2, count=3)
        ] == [
            (child["name"], child["value"], child["evaluateName"])
            for child in all_children[2:5]
        ]
        assert [
            column["name"] for column in children(df, filter="indexed", count=0)
        ] == [column["name"] for column in columns]
        assert [
            column["name"]
            for column in children(df, filter="indexed", start=1, count=0)
        ] == [column["name"] for column in columns[1:]]
        assert children(df, filter="indexed", start=100, count=2) == []
        with pytest.raises(MessageHandlingError, match='Invalid "count"'):
            children(df, count=-1)
        for position, column in enumerate(columns):
            assert column["type"] == "Series"
            assert (
                evaluate(f"({column['evaluateName']}).equals(df.iloc[:, {position}])")
                == "True"
            )
            assert column["presentationHint"] == {"attributes": ["readOnly"]}

        for name in ("series", "multi"):
            value = variables[name]
            assert value["indexedVariables"] == 3
            items = children(value, filter="indexed")
            assert len({item["name"] for item in items}) == 3
            assert [item["value"] for item in items] == ["10", "20", "30"]
            for item in items:
                assert evaluate(item["evaluateName"]) == item["value"]
            assert [
                item["name"]
                for item in children(value, filter="indexed", start=1, count=1)
            ] == [items[1]["name"]]
        assert children(variables["series"], filter="indexed")[1]["name"] == "[1] 100"

        metadata = {child["name"]: child for child in children(df, filter="named")}
        axis = metadata["index"]
        assert axis["indexedVariables"] == 2
        axis_item = children(axis, filter="indexed", start=1, count=1)[0]
        assert axis_item["value"] == "200"
        assert evaluate(axis_item["evaluateName"]) == "200"
        assert variables["empty"]["indexedVariables"] == 0
        assert children(variables["empty"], filter="indexed") == []
        dtype = next(
            child
            for child in children(variables["categorical"], filter="named")
            if child["name"] == "dtype"
        )
        assert dtype["type"] == "CategoricalDtype"
        assert dtype["value"] == "CategoricalDtype(name='category')"
        assert dtype["indexedVariables"] == 0
        assert dtype["namedVariables"] == 3

        with pytest.raises(MessageHandlingError, match="read-only"):
            session.request(
                "setVariable",
                {
                    "variablesReference": df["variablesReference"],
                    "name": columns[0]["name"],
                    "value": "setattr(pd, '_debugpy_side_effect', True) or 99",
                },
            )
        assert evaluate("hasattr(pd, '_debugpy_side_effect')") == "False"
        session.request_continue()


def test_pandas_evaluated_previews(pyfile, target, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import pandas as pd
        import debuggee

        debuggee.setup()
        series = pd.Series(range(15), index=range(100, 115), name="amount")
        df = pd.DataFrame(
            [[row * 20 + column for column in range(20)] for row in range(20)],
            columns=[f"c{column:02}" for column in range(20)],
        )
        pd.set_option("display.max_rows", None)
        pd.set_option("display.max_columns", None)
        pd.set_option("display.max_colwidth", None)
        before = df.copy(deep=True)
        print(series.name)  # @bp
        pd.testing.assert_frame_equal(df, before)
        assert series.iloc[-1] == 14
        assert pd.get_option("display.max_rows") is None
        assert pd.get_option("display.max_columns") is None
        assert pd.get_option("display.max_colwidth") is None

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)
        stop = session.wait_for_stop()
        assert_backend(session, stop, tracing_backend)

        def evaluate(expression, **arguments):
            return session.request(
                "evaluate",
                {"frameId": stop.frame_id, "expression": expression, **arguments},
            )["result"]

        for context in ("watch", "hover"):
            text = evaluate("series", context=context)
            assert "shape=(15,)" in text and "name='amount'" in text
            assert "dtype=" in text and "100: 0" in text
            assert "..." in text and "114: 14" not in text
            text = evaluate("df", context=context)
            assert "'c00'" in text and "'c19'" not in text
            assert len(text) <= 1024
        for context in ("clipboard", "repl"):
            assert "114: 14" in evaluate("series", context=context)
        assert "'c19'" in evaluate("df", context="clipboard")
        for expression in ("series", "df"):
            text = evaluate(
                expression,
                context="clipboard",
                format={"debugpy.maxLength": 40, "debugpy.truncationSuffix": "..."},
            )
            assert len(text) == 40 and text.endswith("...")
        assert "0x64: 0x0" in evaluate("series", format={"hex": True})
        session.request_continue()
