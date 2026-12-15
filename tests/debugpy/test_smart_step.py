# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest

from debugpy.common.messaging import MessageHandlingError
from tests import debug
from tests.patterns import some


def _select(session, stop, label):
    targets = session.request("stepInTargets", {"frameId": stop.frame_id})["targets"]
    matches = [target for target in targets if target["label"] == label]
    assert len(matches) == 1, targets
    session.request(
        "stepIn", {"threadId": stop.thread_id, "targetId": matches[0]["id"]}
    )


def _evaluate(session, stop, expression):
    return session.request(
        "evaluate",
        {"frameId": stop.frame_id, "expression": expression, "context": "watch"},
    )["result"]


@pytest.mark.parametrize(
    "scenario,label,line,name,value",
    [
        ("sibling", "first()", "first_body", "first", "1"),
        ("sibling", "second()", "second_body", "second", "2"),
        ("nested", "factory()", "factory_body", "factory", "7"),
        ("nested", "obj.method(factory())", "method_body", "method", "7"),
        ("repeated", "echo(22)", "echo_body", "echo", "22"),
        ("kwargs", "echo(value=23, extra=3)", "echo_body", "echo", "23"),
        ("starargs", "echo(*args, **kwargs)", "echo_body", "echo", "29"),
        ("chained", "make().method(31)", "method_body", "method", "31"),
        ("decorated", "wrapped(37)", "wrapper_body", "wrapper", "37"),
        ("list_comp", "echo(value)", "echo_body", "echo", "2"),
        ("set_comp", "echo(value)", "echo_body", "echo", "3"),
        ("dict_comp", "echo(value)", "echo_body", "echo", "4"),
        ("nested_comp", "echo(value)", "echo_body", "echo", "5"),
        ("genexpr", "echo(value)", "echo_body", "echo", "6"),
        ("nested_genexpr", "echo(value)", "echo_body", "echo", "7"),
        ("python_consumer", "echo(value)", "echo_body", "echo", "8"),
        ("consumed_generator", "list(numbers(42))", "generator_body", "numbers", "42"),
        ("multiline", "obj.method( factory() )", "method_body", "method", "7"),
        ("conditional_true", "echo(1 if condition else 2)", "echo_body", "echo", "1"),
        ("conditional_false", "echo(1 if condition else 2)", "echo_body", "echo", "2"),
    ],
)
def test_selected_call(pyfile, run, target, scenario, label, line, name, value):
    @pyfile
    def code_to_debug():
        import sys
        import debuggee

        debuggee.setup()
        seen = []

        def first(value=1):
            seen.append(value)  # @first_body
            return value

        def second(value=2):
            return value  # @second_body

        def factory(value=7):
            return value  # @factory_body

        def echo(value, extra=0):
            return value  # @echo_body

        class Receiver:
            def method(self, value):
                return value  # @method_body

        obj = Receiver()

        def make():
            return obj

        def decorate(function):
            def wrapper(value):
                return function(value)  # @wrapper_body

            return wrapper

        @decorate
        def wrapped(value):
            return value

        def consume(values):
            return list(values)

        def numbers(value):
            yield value  # @generator_body

        args = (29,)
        kwargs = {"extra": 4}
        scenario = sys.argv[1]
        condition = scenario == "conditional_true"
        if scenario == "sibling":
            _result = first() + second()  # @sibling
        elif scenario == "nested":
            _result = obj.method(factory())  # @nested
        elif scenario == "repeated":
            _result = echo(11) + echo(22)  # @repeated
        elif scenario == "kwargs":
            _result = echo(value=23, extra=3)  # @kwargs
        elif scenario == "starargs":
            _result = echo(*args, **kwargs)  # @starargs
        elif scenario == "chained":
            _result = make().method(31)  # @chained
        elif scenario == "decorated":
            _result = wrapped(37)  # @decorated
        elif scenario == "list_comp":
            _result = [echo(value) for value in (2, 3)]  # @list_comp
        elif scenario == "set_comp":
            _result = {echo(value) for value in (3, 4)}  # @set_comp
        elif scenario == "dict_comp":
            _result = {value: echo(value) for value in (4, 5)}  # @dict_comp
        elif scenario == "nested_comp":
            _result = [[echo(value) for value in (5, 6)] for _ in (0,)]  # @nested_comp
        elif scenario == "genexpr":
            _result = list(echo(value) for value in (6, 7))  # @genexpr
        elif scenario == "nested_genexpr":
            _result = list(  # @nested_genexpr
                list(echo(value) for value in row) for row in ((7, 8),)
            )
        elif scenario == "python_consumer":
            _result = consume(echo(value) for value in (8, 9))  # @python_consumer
        elif scenario == "consumed_generator":
            _result = list(numbers(42))  # @consumed_generator
        elif scenario == "multiline":
            _result = obj.method(  # @multiline
                factory()
            )
        elif condition:
            _result = echo(1 if condition else 2)  # @conditional_true
        else:
            _result = echo(1 if condition else 2)  # @conditional_false

    with debug.Session() as session:
        with run(session, target(code_to_debug, args=[scenario])):
            session.set_breakpoints(code_to_debug, [scenario])
        stop = session.wait_for_stop("breakpoint")
        session.set_breakpoints(code_to_debug, [])
        _select(session, stop, label)
        entered = session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, line, name=name)]
        )
        assert _evaluate(session, entered, "value") == value
        if scenario == "sibling" and name == "second":
            assert _evaluate(session, entered, "seen") == "[1]"
        session.request_continue()


@pytest.mark.parametrize(
    "scenario,label",
    [
        ("short_circuit", "skipped()"),
        ("native", "len([])"),
        ("lazy_generator", "numbers()"),
        ("caught_exception", "selected()"),
    ],
)
def test_unexecuted_target_falls_back(pyfile, run, target, scenario, label):
    @pyfile
    def code_to_debug():
        import sys
        import debuggee

        debuggee.setup()
        seen = []

        def skipped():
            raise AssertionError("must not execute")

        def selected():
            raise AssertionError("must not execute")

        def numbers():
            seen.append("generator")
            yield 1

        def unrelated():
            seen.append("unrelated")
            return 7

        def raises():
            raise ValueError("before selected call")

        enabled = False
        scenario = sys.argv[1]
        if scenario == "short_circuit":
            _result = (enabled and skipped()) or unrelated()  # @short_circuit
        elif scenario == "native":
            _result = len([]) + unrelated()  # @native
        elif scenario == "lazy_generator":
            _result = numbers()  # @lazy_generator
        else:
            try:
                _result = raises() + selected()  # @caught_exception
            except ValueError:  # @caught
                pass
        _checkpoint = seen  # @after

    with debug.Session() as session:
        with run(session, target(code_to_debug, args=[scenario])):
            session.set_breakpoints(code_to_debug, [scenario])
        stop = session.wait_for_stop("breakpoint")
        session.set_breakpoints(code_to_debug, [])
        _select(session, stop, label)
        line = "caught" if scenario == "caught_exception" else "after"
        entered = session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, line, name="<module>")],
        )
        expected = "['unrelated']" if scenario in ("native", "short_circuit") else "[]"
        assert _evaluate(session, entered, "seen") == expected
        session.request_continue()


@pytest.mark.parametrize("which", [1, 2])
def test_selected_await(pyfile, run, target, which):
    @pyfile
    def code_to_debug():
        import asyncio
        import debuggee

        debuggee.setup()
        seen = []

        async def coroutine(value):
            seen.append(value)  # @coroutine_body
            await asyncio.sleep(0)
            return value

        async def main():
            _result = await coroutine(1) + await coroutine(2)  # @calls

        asyncio.run(main())

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["calls"])
        stop = session.wait_for_stop("breakpoint")
        session.set_breakpoints(code_to_debug, [])
        _select(session, stop, f"coroutine({which})")
        entered = session.wait_for_stop(
            "step",
            expected_frames=[
                some.dap.frame(code_to_debug, "coroutine_body", name="coroutine")
            ],
        )
        assert _evaluate(session, entered, "(value, seen)") == (
            "(1, [])" if which == 1 else "(2, [1])"
        )
        session.request_continue()


@pytest.mark.parametrize("origin_index", [0, 1])
def test_target_ids_across_queries_frames_and_stops(pyfile, run, target, origin_index):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def first():
            return 1

        def second():
            return 2  # @second_body

        def inner():
            _result = first() + second()  # @inner_calls

        def outer():
            _result = inner(), second()

        outer()

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["inner_calls"])
        stop = session.wait_for_stop("breakpoint")
        request = {"frameId": stop.frame_id}
        original = session.request("stepInTargets", request)["targets"]
        assert session.request("stepInTargets", request)["targets"] == original
        caller = session.request("stepInTargets", {"frameId": stop.frames[1]["id"]})[
            "targets"
        ]
        assert [item["label"] for item in caller] == ["second()"]
        assert not ({item["id"] for item in original} & {item["id"] for item in caller})
        selected = next(
            item
            for item in (original, caller)[origin_index]
            if item["label"] == "second()"
        )
        with pytest.raises(MessageHandlingError):
            session.request("stepIn", {"threadId": stop.thread_id, "targetId": 999999})
        session.request(
            "stepIn", {"threadId": stop.thread_id, "targetId": selected["id"]}
        )
        entered = session.wait_for_stop(
            "step",
            expected_frames=[
                some.dap.frame(code_to_debug, "second_body", name="second")
            ],
        )
        assert entered.frames[1]["name"] == ("inner", "outer")[origin_index]
        with pytest.raises(MessageHandlingError):
            session.request(
                "stepIn", {"threadId": entered.thread_id, "targetId": selected["id"]}
            )
        session.request_continue()


def test_targeted_library_call_enters_user_callback(pyfile, run, target):
    @pyfile
    def code_to_debug():
        import json
        import debuggee

        debuggee.setup()

        def unrelated():
            return {1, 2}

        def callback(value):
            return list(value)  # @callback

        _result = json.dumps(unrelated(), default=callback)  # @call

    with debug.Session() as session:
        session.config["justMyCode"] = True
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["call"])
        stop = session.wait_for_stop("breakpoint")
        session.set_breakpoints(code_to_debug, [])
        _select(session, stop, "json.dumps(unrelated(), default=callback)")
        session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, "callback")]
        )
        session.request_continue()


def test_async_comprehension_target(pyfile, run, target):
    @pyfile
    def code_to_debug():
        import asyncio
        import debuggee

        debuggee.setup()

        async def source():
            await asyncio.sleep(0)
            yield 7

        async def selected(value):
            return value  # @selected

        async def main():
            _result = [await selected(value) async for value in source()]  # @call

        asyncio.run(main())

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["call"])
        stop = session.wait_for_stop("breakpoint")
        session.set_breakpoints(code_to_debug, [])
        _select(session, stop, "selected(value)")
        entered = session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, "selected")]
        )
        assert _evaluate(session, entered, "value") == "7"
        session.request_continue()


@pytest.mark.parametrize("outcome", ["returned", "unwound"])
def test_coroutine_finishes_without_selected_call(pyfile, run, target, outcome):
    @pyfile
    def code_to_debug():
        import asyncio
        import sys
        import debuggee

        debuggee.setup()

        def selected():
            raise AssertionError("must not execute")

        async def fails():
            await asyncio.sleep(0)
            raise ValueError()

        async def origin():
            if sys.argv[1] == "unwound":
                return await fails() + selected()  # @unwound
            enabled = False
            return enabled and selected()  # @returned

        async def main():
            try:
                await origin()
            except ValueError:  # @caught
                pass
            _checkpoint = 1  # @after

        asyncio.run(main())

    with debug.Session() as session:
        with run(session, target(code_to_debug, args=[outcome])):
            session.set_breakpoints(code_to_debug, [outcome])
        stop = session.wait_for_stop("breakpoint")
        session.set_breakpoints(code_to_debug, [])
        _select(session, stop, "selected()")
        session.wait_for_stop(
            "step",
            expected_frames=[
                some.dap.frame(
                    code_to_debug, "caught" if outcome == "unwound" else "after"
                )
            ],
        )
        session.request_continue()


@pytest.mark.parametrize("kind", ["regular", "generator", "coroutine"])
@pytest.mark.parametrize("as_uncaught", [False, True])
def test_post_mortem_traceback_has_no_step_targets(
    pyfile, run, target, kind, as_uncaught
):
    @pyfile
    def code_to_debug():
        import asyncio
        import sys
        import debuggee
        import debugpy

        debuggee.setup()

        def selected():
            raise AssertionError("must not execute")

        def regular():
            return 1 / 0 + selected()  # @regular

        def generator():
            yield 1 / 0 + selected()  # @generator

        async def coroutine():
            return 1 / 0 + selected()  # @coroutine

        try:
            if sys.argv[1] == "regular":
                regular()
            elif sys.argv[1] == "generator":
                next(generator())
            else:
                asyncio.run(coroutine())
        except ZeroDivisionError:
            debugpy.trigger_exception_handler(as_uncaught=sys.argv[2] == "True")
        _checkpoint = 1  # @after

    with debug.Session() as session:
        with run(session, target(code_to_debug, args=[kind, str(as_uncaught)])):
            session.request(
                "setExceptionBreakpoints",
                {"filters": ["uncaught"] if as_uncaught else []},
            )
            session.set_breakpoints(code_to_debug, ["after"])
        stop = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, kind, name=kind)],
        )
        for frame in stop.frames:
            assert session.request("stepInTargets", {"frameId": frame["id"]}) == {
                "targets": []
            }
        with pytest.raises(MessageHandlingError, match="post-mortem"):
            session.request("stepIn", {"threadId": stop.thread_id, "targetId": 999999})
        session.request_continue()
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "after")]
        )
        session.request_continue()


@pytest.mark.parametrize("delegated", [False, True])
@pytest.mark.parametrize("outcome", ["throw", "close"])
def test_generator_unwinds_without_selected_call(
    pyfile, run, target, delegated, outcome
):
    @pyfile
    def code_to_debug():
        import sys
        import debuggee

        debuggee.setup()

        def selected():
            raise AssertionError("must not execute")

        def source():
            yield None

        def origin():
            if sys.argv[1] == "True":
                return (yield from source()) + selected()  # @delegated
            return (yield None) + selected()  # @direct

        iterator = origin()
        next(iterator)
        if sys.argv[2] == "throw":
            try:
                iterator.throw(ValueError("stop generator"))
            except ValueError:  # @caught
                pass
        else:
            iterator.close()
        _checkpoint = 1  # @after

    with debug.Session() as session:
        with run(session, target(code_to_debug, args=[str(delegated), outcome])):
            session.request("setExceptionBreakpoints", {"filters": []})
            session.set_breakpoints(
                code_to_debug, ["delegated" if delegated else "direct"]
            )
        stop = session.wait_for_stop("breakpoint")
        session.set_breakpoints(code_to_debug, [])
        _select(session, stop, "selected()")
        session.wait_for_stop(
            "step",
            expected_frames=[
                some.dap.frame(code_to_debug, "caught" if outcome == "throw" else "after")
            ],
        )
        session.request_continue()


@pytest.mark.parametrize("caught_throw", [False, True])
def test_generator_suspension_preserves_selected_call(
    pyfile, run, target, caught_throw
):
    @pyfile
    def code_to_debug():
        import sys
        import debuggee

        debuggee.setup()
        seen = []

        def selected():
            return 42  # @selected

        def source():
            try:
                value = yield None
            except ValueError:
                seen.append("caught")
                value = yield None
            seen.append(value)
            return value

        def origin():
            return (yield from source()) + selected()  # @call

        iterator = origin()
        next(iterator)
        if sys.argv[1] == "True":
            iterator.throw(ValueError("caught in generator"))
        try:
            iterator.send(1)
        except StopIteration:
            pass

    with debug.Session() as session:
        with run(session, target(code_to_debug, args=[str(caught_throw)])):
            session.request("setExceptionBreakpoints", {"filters": []})
            session.set_breakpoints(code_to_debug, ["call"])
        stop = session.wait_for_stop("breakpoint")
        session.set_breakpoints(code_to_debug, [])
        _select(session, stop, "selected()")
        entered = session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, "selected", name="selected")],
        )
        assert _evaluate(session, entered, "seen") == (
            "['caught', 1]" if caught_throw else "[1]"
        )
        session.request_continue()


def test_exception_interrupts_selected_call(pyfile, run, target):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def first():
            raise ValueError()  # @interruption

        def selected():
            return 2

        try:
            _result = first() + selected()  # @calls
        except ValueError:
            pass

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["calls"])
        stop = session.wait_for_stop("breakpoint")
        session.set_breakpoints(code_to_debug, [])
        session.request("setExceptionBreakpoints", {"filters": ["raised"]})
        _select(session, stop, "selected()")
        session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, "interruption")],
        )
        session.request("setExceptionBreakpoints", {"filters": []})
        session.request_continue()


def test_breakpoint_interrupts_selected_call(pyfile, run, target):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def first():
            return 1  # @interruption

        def second():
            return 2

        _result = first() + second()  # @calls

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["calls", "interruption"])
        stop = session.wait_for_stop("breakpoint")
        _select(session, stop, "second()")
        session.wait_for_stop(
            "breakpoint",
            expected_frames=[
                some.dap.frame(code_to_debug, "interruption", name="first")
            ],
        )
        session.request_continue()
