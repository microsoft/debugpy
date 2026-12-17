# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest

from tests import debug
from tests.patterns import some


def test_set_next_statement(pyfile, run, target, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def func():
            print(1)  # @inner1
            print(2)  # @inner2

        print(3)  # @outer3
        func()

    line_numbers = code_to_debug.lines

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["inner1"])

        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "inner1")]
        )

        targets = session.request(
            "gotoTargets",
            {"source": {"path": code_to_debug}, "line": line_numbers["outer3"]},
        )["targets"]
        assert targets == [
            {"id": some.number, "label": some.str, "line": line_numbers["outer3"]}
        ]
        outer3_target = targets[0]["id"]

        with pytest.raises(Exception):
            session.request(
                "goto", {"threadId": stop.thread_id, "targetId": outer3_target}
            )

        targets = session.request(
            "gotoTargets",
            {"source": {"path": code_to_debug}, "line": line_numbers["inner2"]},
        )["targets"]
        assert targets == [
            {"id": some.number, "label": some.str, "line": line_numbers["inner2"]}
        ]
        inner2_target = targets[0]["id"]

        session.request("goto", {"threadId": stop.thread_id, "targetId": inner2_target})

        stop = session.wait_for_stop(
            "goto", expected_frames=[some.dap.frame(code_to_debug, "inner2")]
        )
        assert stop.frames[0]["column"] == 1
        assert "endColumn" not in stop.frames[0]
        assert "endLine" not in stop.frames[0]
        assert (
            session.request(
                "evaluate", {"expression": "1 + 1", "frameId": stop.frame_id}
            )["result"]
            == "2"
        )
        session.request_continue()


def test_step_in_targets(pyfile, run, target):
    """Test stepInTargets request returns call targets on a line."""
    
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def foo():
            return 1

        def bar():
            return 2

        _x = foo() + bar()  # @call_line

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["call_line"])

        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "call_line")]
        )
        
        # Get the frame ID from the stop
        stack = session.request(
            "stackTrace", {"threadId": stop.thread_id}
        )
        frame_id = stack["stackFrames"][0]["id"]
        
        # Request stepInTargets
        response = session.request("stepInTargets", {"frameId": frame_id})
        
        # Should have targets for the function calls on that line
        targets = response["targets"]
        assert len(targets) == 2
        
        # Each target should have id, label
        for target in targets:
            assert "id" in target
            assert "label" in target
        
        # The labels should contain the function call text
        labels = [t["label"] for t in targets]
        assert set(labels) == {"foo()", "bar()"}
        
        session.request_continue()


def test_step_in_with_target(pyfile, run, target, tracing_backend):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee

        debuggee.setup()

        def foo():
            return 1  # @in_foo

        def bar(warmup=False):
            if warmup and getattr(sys, "_is_gil_enabled", lambda: True)():  # @in_bar
                assert sys._getframe().f_trace is None
            return 2

        assert bar(warmup=True) == 2
        monitoring = getattr(sys, "monitoring", None)
        if (
            monitoring is not None
            and monitoring.get_tool(monitoring.DEBUGGER_ID) == "debugpy"
        ):
            assert (
                monitoring.get_local_events(monitoring.DEBUGGER_ID, bar.__code__) == 0
            )
        result = foo() + bar()  # @call_line
        assert result == 3  # @after_call

    with debug.Session() as session:
        session.config["showReturnValue"] = True
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["call_line"])

        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "call_line")]
        )
        response = session.request("stepInTargets", {"frameId": stop.frame_id})
        bar_target = next(t for t in response["targets"] if t["label"] == "bar()")
        session.request(
            "stepIn",
            {"threadId": stop.thread_id, "targetId": bar_target["id"]},
        )
        stop = session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, "in_bar", name="bar")],
        )

        session.request("stepOut", {"threadId": stop.thread_id})
        stop = session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, "after_call")]
        )
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        variables = session.request(
            "variables", {"variablesReference": scopes[0]["variablesReference"]}
        )["variables"]
        assert any(
            variable["name"] == "(return) bar" and variable["value"] == "2"
            for variable in variables
        )
        session.request_continue()


def test_step_over_nested_comprehension(pyfile, run, target):
    """Stepping over a nested list comprehension must not corrupt the
    comprehension's iteration variables or its result.

    Regression test for https://github.com/microsoft/debugpy/issues/1486,
    where stepping (F10) through a nested comprehension on Python 3.12 raised
    "RuntimeWarning: assigning None to unbound local" and produced wrong values.
    """

    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        x = 1  # noqa: F841  # @bp
        result = [i * j for i in [20, 40, 60] for j in [2, 4, 6]]  # @comp
        backchannel.send(result)

    expected = [i * j for i in [20, 40, 60] for j in [2, 4, 6]]

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["bp"])

        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )

        # Step over the assignment, landing on the comprehension line.
        session.request("next", {"threadId": stop.thread_id})
        stop = session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, "comp")]
        )

        # Step over the comprehension line itself.
        session.request("next", {"threadId": stop.thread_id})
        session.wait_for_stop("step")

        session.request_continue()

        assert backchannel.receive() == expected


@pytest.mark.parametrize(
    "scenario,start,command,landing",
    [
        ("generator_yield_over", "generator_yield", "next", "generator_last"),
        ("generator_yield_out", "generator_yield", "stepOut", "generator_body"),
        ("generator_return", "generator_last", "next", "after_generator"),
        ("coroutine_await_over", "coroutine_await", "next", "coroutine_last"),
        ("coroutine_await_out", "coroutine_await", "stepOut", "after_coroutine"),
        ("coroutine_return", "coroutine_last", "next", "after_coroutine"),
        ("generator_unwind", "generator_raise", "next", "generator_handled"),
        ("coroutine_unwind", "coroutine_raise", "next", "coroutine_handled"),
    ],
)
def test_step_generator_and_coroutine(
    pyfile, run, target, tracing_backend, scenario, start, command, landing
):
    @pyfile
    def code_to_debug():
        import asyncio
        import sys

        import debuggee

        debuggee.setup()
        scenario = sys.argv[1]

        def generator():
            yield 1  # @generator_yield
            return 2  # @generator_last

        def failing_generator():
            yield 1
            raise ValueError("generator")  # @generator_raise

        async def coroutine():
            await asyncio.sleep(0)  # @coroutine_await
            return 2  # @coroutine_last

        async def failing_coroutine():
            await asyncio.sleep(0)
            raise ValueError("coroutine")  # @coroutine_raise

        async def main():
            try:
                function = (
                    failing_coroutine if scenario == "coroutine_unwind" else coroutine
                )
                result = await function()
                result += 1  # @after_coroutine
            except ValueError:  # @coroutine_handled
                result = 0
            return result

        if scenario.startswith("generator"):
            try:
                function = (
                    failing_generator if scenario == "generator_unwind" else generator
                )
                for value in function():
                    value += 1  # @generator_body
                value = 3  # @after_generator
            except ValueError:  # @generator_handled
                value = 0
        else:
            asyncio.run(main())
        print("done")  # @end

    with debug.Session() as session:
        with run(session, target(code_to_debug, args=[scenario])):
            session.set_breakpoints(code_to_debug, [start, "end"])

        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, start)]
        )
        session.set_breakpoints(code_to_debug, ["end"])
        session.request(command, {"threadId": stop.thread_id})
        session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, landing)]
        )
        session.set_breakpoints(code_to_debug, [])
        session.request_continue()
