# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest
import re
import sys
import sysconfig

from debugpy.common.messaging import InvalidMessageError, MessageHandlingError
from tests import debug, timeline
from tests.debug import runners, targets
from tests.patterns import some


_TRACING_BACKENDS = (
    ["monitoring", "settrace"] if sys.version_info >= (3, 12) else ["settrace"]
)


def test_evaluate(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        a = 1
        b = {"one": 1, 2: "two"}
        print(a, b)  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        # Evaluate a variable name.
        evaluate1 = session.request(
            "evaluate", {"expression": "a", "frameId": stop.frame_id}
        )
        assert evaluate1 == some.dict.containing({"type": "int", "result": "1"})

        # Evaluate dict indexing.
        evaluate2 = session.request(
            "evaluate", {"expression": "b[2]", "frameId": stop.frame_id}
        )
        assert evaluate2 == some.dict.containing({"type": "str", "result": "'two'"})

        # Evaluate an expression with a binary operator.
        session.request(
            "evaluate", {"expression": 'a + b["one"]', "frameId": stop.frame_id}
        )
        session.request_continue()


@pytest.mark.parametrize("run", [runners.launch, runners.attach_connect["api"]])
def test_rich_debug_console_results(pyfile, target, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee
        from rich import print as rich_print

        debuggee.setup()

        class Widget:
            def __repr__(self):
                return "plain-widget"

            def __rich_console__(self, console, options):
                yield "rich-widget"

        class BrokenWidget(Widget):
            def __rich_console__(self, console, options):
                raise ValueError("renderer failed")

        class EvaluationError(Exception):
            def __rich_console__(self, console, options):
                yield "unexpected error formatting"

        mapping = {"alpha": [1, 2], "beta": "x" * 75}
        widget = debuggee.widget = Widget()
        broken = BrokenWidget()
        mapping, widget, broken, rich_print  # @bp

    with debug.Session() as session:
        session.config["debugConsoleFormatter"] = "rich"
        session.config["redirectOutput"] = True
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        def evaluate(expression, *, frame_id=stop.frame_id, context="repl", **options):
            arguments = {"expression": expression, "context": context, **options}
            if frame_id is not None:
                arguments["frameId"] = frame_id
            return session.request("evaluate", arguments)

        result = evaluate("mapping")
        assert "\n" in result["result"]
        assert "'alpha': [1, 2]" in result["result"]
        assert result["type"] == "dict"
        children = session.request(
            "variables", {"variablesReference": result["variablesReference"]}
        )
        assert some.dict.containing({"value": "[1, 2]"}) in children["variables"]

        assert evaluate("widget")["result"].splitlines() == ["rich-widget"]
        frameless = evaluate("sys.modules['debuggee'].widget", frame_id=None)
        assert frameless["result"].splitlines() == ["rich-widget"]
        assert frameless["type"] == "Widget"
        assert frameless["variablesReference"] == 0
        for context in ("watch", "hover", "clipboard"):
            assert evaluate("widget", context=context)["result"] == "plain-widget"

        assert evaluate("broken")["result"] == "plain-widget"
        assert evaluate("raise EvaluationError('boom')")["result"] == (
            "EvaluationError('boom')"
        )
        assert evaluate("17", format={"hex": True})["result"] == "0x11"
        assert evaluate("''")["result"] == ""
        assert evaluate("'[bold]literal[/bold]'")["result"] == "[bold]literal[/bold]"
        assert (
            evaluate(
                "'abcdefghij'",
                format={"debugpy.maxLength": 5, "debugpy.truncationSuffix": "..."},
            )["result"]
            == "ab..."
        )
        assert evaluate("rich_print('explicit stdout')")["result"] == "None"
        session.request_continue()

    assert session.output("stdout") == "explicit stdout\n"


@pytest.mark.parametrize("run", [runners.launch])
def test_rich_debug_console_with_hidden_object_addresses(
    pyfile, target, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import debuggee
        import rich

        debuggee.setup()
        plain = object()
        bundle = {"plain": [plain]}
        plain, bundle, rich  # @bp

    with debug.Session() as session:
        session.config["debugConsoleFormatter"] = "rich"
        session.config["variablePresentation"] = {"showObjectAddress": False}
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        for expression, expected in (
            ("plain", "<object object>"),
            ("bundle", "{'plain': [<object object>]}"),
        ):
            result = session.request(
                "evaluate",
                {"expression": expression, "frameId": stop.frame_id, "context": "repl"},
            )
            assert result["result"] == expected
        result = session.request(
            "evaluate", {"expression": "[object()]", "context": "repl"}
        )
        assert result["result"] == "[<object object>]"
        session.request_continue()


def test_evaluate_private_attributes(pyfile, target, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import threading
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        calls = []

        class Base:
            __literal_error = 99

            def __init__(self):
                self.__value = 10
                self.expected_ident = threading.get_ident()

            @property
            def __thread_value(self):
                same_thread = threading.get_ident() == self.expected_ident
                calls.append(same_thread)
                assert same_thread
                return 42

            @property
            def __broken(self):
                calls.append("private getter")
                raise AttributeError("private getter failure")

            def inspect_me(self):
                alias = self

                def touch():
                    calls.append("touch")
                    return self

                def inner():
                    print("stopped")  # @bp

                inner()
                backchannel.send(
                    [self.__value, getattr(self, "__value", None), calls, alias is self]
                )
                return touch

        class _Derived(Base):
            def __init__(self):
                super().__init__()
                self.__value = 20

        def literal_getter(self):
            calls.append("literal getter")
            raise AttributeError("literal getter failure")

        setattr(Base, "__literal_error", property(literal_getter))
        thread = threading.Thread(
            target=lambda: _Derived().inspect_me(), name="application-worker"
        )
        thread.start()
        thread.join()

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})
        stop = session.wait_for_stop()
        frames = session.request("stackTrace", {"threadId": stop.thread_id})[
            "stackFrames"
        ]
        frame_id = next(
            frame["id"] for frame in frames if "inspect_me" in frame["name"]
        )
        assert frame_id != stop.frame_id

        def evaluate(expression, context="watch"):
            return session.request(
                "evaluate",
                {"expression": expression, "frameId": frame_id, "context": context},
            )

        for context in ("watch", "repl"):
            for expression, expected in (
                ("self.__value", "10"),
                ("self._Base__value", "10"),
                ("self._Derived__value", "20"),
                ("self.__thread_value", "42"),
            ):
                assert evaluate(expression, context)["result"] == expected
            assert evaluate("self.__class__", context)["type"] == "type"
            for expression, message in (
                ("self.__broken", "private getter failure"),
                ("self.__literal_error", "literal getter failure"),
                ("self.__missing", "__missing"),
                ("alias.__value", "__value"),
                ("touch().__value", "__value"),
            ):
                result = evaluate(expression, context)
                assert result["type"] == "AttributeError"
                assert message in result["result"]

        evaluate("self.__value = 99", "repl")
        assert evaluate("self.__value")["result"] == "99"
        assert (
            session.request(
                "setExpression",
                {"expression": "self.__value", "value": "100", "frameId": frame_id},
            )["value"]
            == "100"
        )
        assert evaluate("self.__value")["result"] == "100"
        assert evaluate("self._Base__value")["result"] == "10"
        session.request_continue()
        assert backchannel.receive() == [
            10,
            100,
            [True, "private getter", "literal getter", "touch"] * 2,
            True,
        ]


@pytest.mark.parametrize("worker", [False, True])
@pytest.mark.parametrize("older_frame", [False, True])
@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_evaluate_selected_thread_context(
    pyfile, target, run, tracing_backend, worker, older_frame
):
    @pyfile
    def code_to_debug():
        import contextvars
        import sqlite3
        import threading
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        request_context = contextvars.ContextVar("request_context")
        thread_state = threading.local()

        def outer():
            thread_state.value = "application-thread"
            request_context.set("application-context")
            connection = sqlite3.connect(":memory:")
            expected_ident = threading.get_ident()
            selected_name = "outer"
            assigned = None

            class ContextValue:
                def __repr__(self):
                    return repr(
                        (
                            threading.get_ident() == expected_ident,
                            getattr(thread_state, "value", "<missing>"),
                            request_context.get("<missing>"),
                        )
                    )

            context_value = ContextValue()

            def inner():
                selected_name = "inner"
                assigned = None
                print(connection, expected_ident, context_value)  # @bp
                backchannel.send([selected_name, repr(assigned)])

            inner()
            backchannel.send([selected_name, repr(assigned)])
            connection.close()

        if backchannel.receive():
            thread = threading.Thread(target=outer, name="application-worker")
            thread.start()
            thread.join()
        else:
            outer()

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        backchannel.send(worker)
        stop = session.wait_for_stop()
        frames = session.request("stackTrace", {"threadId": stop.thread_id})[
            "stackFrames"
        ]
        name = "outer" if older_frame else "inner"
        frame_id = next(frame["id"] for frame in frames if frame["name"] == name)

        expected = {
            "threading.get_ident() == expected_ident": "True",
            "getattr(thread_state, 'value', '<missing>')": "'application-thread'",
            "request_context.get('<missing>')": "'application-context'",
            "connection.execute('select 1').fetchone()": "(1,)",
            "selected_name": repr(name),
            "context_value": "(True, 'application-thread', 'application-context')",
        }
        actual = {
            expression: session.request(
                "evaluate",
                {"expression": expression, "frameId": frame_id, "context": "watch"},
            )["result"]
            for expression in expected
        }
        assert actual == expected

        session.request(
            "evaluate",
            {
                "expression": "assigned = threading.get_ident() == expected_ident",
                "frameId": frame_id,
                "context": "repl",
            },
        )
        assert (
            session.request(
                "evaluate", {"expression": "assigned", "frameId": frame_id}
            )["result"]
            == "True"
        )
        assert (
            session.request(
                "setExpression",
                {
                    "expression": "assigned",
                    "value": (
                        "context_value if threading.get_ident() == expected_ident "
                        "else 'wrong thread'"
                    ),
                    "frameId": frame_id,
                },
            )["value"]
            == expected["context_value"]
        )
        scopes = session.request("scopes", {"frameId": frame_id})["scopes"]
        assert (
            session.request(
                "setVariable",
                {
                    "variablesReference": scopes[0]["variablesReference"],
                    "name": "assigned",
                    "value": "(connection.execute('select 1').fetchone(), context_value)[1]",
                },
            )["value"]
            == expected["context_value"]
        )
        session.request_continue()
        assert backchannel.receive() == [
            "inner",
            "None" if older_frame else expected["context_value"],
        ]
        assert backchannel.receive() == [
            "outer",
            expected["context_value"] if older_frame else "None",
        ]


@pytest.mark.parametrize("resume_during_evaluation", [False, True])
def test_evaluate_queued_requests(
    pyfile, target, run, tracing_backend, resume_during_evaluation
):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        values = []

        def wait_in_evaluation():
            backchannel.send("evaluating")
            assert backchannel.receive() == "release"
            return 42

        print(values)  # @bp
        backchannel.send(values)

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)
        stop = session.wait_for_stop()
        running = session.send_request(
            "evaluate",
            {"expression": "wait_in_evaluation()", "frameId": stop.frame_id},
        )
        assert backchannel.receive() == "evaluating"
        queued = [
            session.send_request(
                "evaluate",
                {
                    "expression": f"values.append({index}) or len(values)",
                    "frameId": stop.frame_id,
                },
            )
            for index in range(3)
        ]
        assert stop.thread_id in {
            thread["id"] for thread in session.request("threads")["threads"]
        }

        if resume_during_evaluation:
            session.request_continue()
            for pending in queued:
                assert not pending.wait_for_response(raise_if_failed=False).success
        backchannel.send("release")
        response = running.wait_for_response(raise_if_failed=False)
        if resume_during_evaluation:
            assert not response.success
            assert backchannel.receive() == []
        else:
            assert response.body["result"] == "42"
            assert [
                pending.wait_for_response().body["result"] for pending in queued
            ] == ["1", "2", "3"]
            session.request_continue()
            assert backchannel.receive() == [0, 1, 2]


def test_evaluate_clipboard_not_truncated(pyfile, target, run):
    # Regression test for https://github.com/microsoft/debugpy/issues/1819:
    # "Copy Value" (context="clipboard") should copy the full value rather than
    # the tooltip-truncated repr, so large structures come through intact.
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        # Repr is well over the default tooltip budget (1024 chars), so the
        # default evaluate would truncate it but the clipboard context must not.
        big = {f"key{i:03d}": f"value{i:03d}" for i in range(100)}
        print(big)  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        expected = repr({f"key{i:03d}": f"value{i:03d}" for i in range(100)})
        assert len(expected) > 1024

        # Default (tooltip) context truncates.
        default = session.request(
            "evaluate", {"expression": "big", "frameId": stop.frame_id}
        )
        assert "⋯" in default["result"]

        # Clipboard context returns the full value, untruncated.
        clipboard = session.request(
            "evaluate",
            {
                "expression": "big",
                "frameId": stop.frame_id,
                "context": "clipboard",
            },
        )
        assert clipboard["result"] == expected
        assert "⋯" not in clipboard["result"]

        session.request_continue()


def test_scope_source_metadata(pyfile, target, run):
    # Regression test for https://github.com/microsoft/debugpy/issues/1085:
    # the local scope returned by the "scopes" request should carry the optional
    # DAP Scope metadata ("source" and the start/end lines of the range it covers)
    # so that clients can associate locals with their definition in the source.
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def fn():  # @def
            x = 1
            print(x)  # @bp

        fn()

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, [code_to_debug.lines["bp"]])

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]

        local_scope = scopes[0]
        assert local_scope["name"] == "local"
        assert local_scope["source"] == some.dict.containing(
            {"path": some.path(code_to_debug)}
        )
        # The range starts at the function definition and spans at least to the
        # breakpoint line.
        assert local_scope["line"] == code_to_debug.lines["def"]
        assert local_scope["endLine"] >= code_to_debug.lines["bp"]

        session.request_continue()


def test_evaluate_comprehension_sees_locals(pyfile, target, run):
    # Regression test for https://github.com/microsoft/debugpy/issues/1236:
    # local (and global) names must be visible inside comprehensions and other
    # nested scopes evaluated in the debug console. The breakpoint must be inside
    # a function so that f_locals and f_globals are distinct dicts, which is what
    # triggers the bug.
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def fn():
            x = 1
            y = [10, 20, 30]
            print(x, y)  # @bp

        fn()

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        # List comprehension referencing a local in its condition.
        result = session.request(
            "evaluate",
            {"expression": "[t for t in range(3) if x]", "frameId": stop.frame_id},
        )
        assert result == some.dict.containing({"result": "[0, 1, 2]"})

        # Nested comprehension referencing a local iterable.
        result2 = session.request(
            "evaluate",
            {"expression": "[v * x for v in y]", "frameId": stop.frame_id},
        )
        assert result2 == some.dict.containing({"result": "[10, 20, 30]"})

        # Generator expression passed to sum, also referencing a local.
        result3 = session.request(
            "evaluate",
            {"expression": "sum(v for v in y if x)", "frameId": stop.frame_id},
        )
        assert result3 == some.dict.containing({"result": "60"})

        session.request_continue()


def test_evaluate_top_level_await(pyfile, target, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import asyncio
        import sys
        import threading
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        multiplier = 2
        loops, threads, tasks, generators, finalized = [], [], [], [], []

        async def helper(value):
            await asyncio.sleep(0)  # @helper
            return value * multiplier

        def record_thread():
            threads.append(threading.current_thread())  # @executor
            return 42

        async def managed():
            loops.append(asyncio.get_running_loop())
            threads.append(threading.current_thread())
            started = asyncio.Event()

            async def background():
                try:
                    started.set()
                    await asyncio.sleep(1000)
                finally:
                    finalized.append("task")

            async def values():
                try:
                    yield 1
                finally:
                    finalized.append("generator")

            tasks.append(asyncio.create_task(background()))
            await started.wait()
            generator = values()
            generators.append(generator)
            await generator.__anext__()
            return await asyncio.to_thread(record_thread)

        async def emit():
            print("evaluation stdout")
            await asyncio.sleep(0)
            print("evaluation stderr", file=sys.stderr)
            return 7

        async def main():
            value = 21
            answer = 0
            pending = helper(value)
            value  # @bp
            pending.close()
            backchannel.send(answer)
            backchannel.send(await helper(value))

        asyncio.run(main())

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        def evaluate(expression, context=None):
            arguments = {"expression": expression, "frameId": stop.frame_id}
            if context is not None:
                arguments["context"] = context
            return session.request("evaluate", arguments)

        assert evaluate("await helper(value)")["result"] == "42"
        assert evaluate("await helper(value)", "repl")["result"] == "42"
        assert (
            evaluate("[await helper(value + i) for i in range(2)]")["result"]
            == "[42, 44]"
        )
        assert evaluate("answer = await helper(value)", "repl")["result"] == "None"
        assert evaluate("answer")["result"] == "42"
        assert evaluate("created = await helper(value)", "repl")["result"] == "None"
        assert evaluate("created")["result"] == "42"
        assert evaluate("pending")["type"] == "coroutine"
        assert evaluate("pending.cr_frame is not None")["result"] == "True"
        assert evaluate("await emit()")["result"] == "7"
        for _ in range(3):
            assert evaluate("await managed()")["result"] == "42"
        assert (
            evaluate("len(loops) == 3 and all(loop.is_closed() for loop in loops)")[
                "result"
            ]
            == "True"
        )
        assert (
            evaluate("len(threads) == 6 and all(not t.is_alive() for t in threads)")[
                "result"
            ]
            == "True"
        )
        assert evaluate("all(t.done() for t in tasks)")["result"] == "True"
        assert (
            evaluate("all(g.ag_frame is None for g in generators)")["result"] == "True"
        )
        assert (
            evaluate("finalized.count('task') == finalized.count('generator') == 3")[
                "result"
            ]
            == "True"
        )
        assert not any(
            thread["name"].startswith("debugpy evaluation")
            for thread in session.request("threads")["threads"]
        )

        session.request_continue()
        assert backchannel.receive() == 42
        application_stop = session.wait_for_stop()
        assert application_stop.frames[0]["line"] == code_to_debug.lines["helper"]
        session.request_continue()
        assert backchannel.receive() == 42

    assert "evaluation stdout\n" in session.output("stdout")
    assert "evaluation stderr\n" in session.output("stderr")


def test_evaluate_top_level_await_without_frame(pyfile, target, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import asyncio
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        async def helper(value):
            await asyncio.sleep(0)
            return value * 2

        value = 21
        answer = 0
        value  # @bp
        backchannel.send(answer)

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)
        session.wait_for_stop()

        def evaluate(expression, context="repl"):
            return session.request(
                "evaluate", {"expression": expression, "context": context}
            )

        assert evaluate("await helper(value)")["result"] == "42"
        assert evaluate("answer = await helper(value)")["result"] == "None"
        assert evaluate("answer")["result"] == "42"
        assert evaluate("created = await helper(value)")["result"] == "None"
        assert evaluate("created")["result"] == "42"
        assert evaluate("answer = 0", "watch")["type"] == "SyntaxError"
        assert evaluate("await helper(value)", "watch")["result"] == "42"
        session.request_continue()
        assert backchannel.receive() == 42


def test_evaluate_await_errors_and_partial_writeback(
    pyfile, target, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import asyncio
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        calls = []

        async def fail(error, suspend):
            calls.append(1)
            if suspend:
                await asyncio.sleep(0)
            raise error("evaluation failure")

        async def helper(value):
            await asyncio.sleep(0)
            return value * 2

        def main():
            value = 21
            answer = 0
            value  # @bp
            backchannel.send(answer)

        main()

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})
        stop = session.wait_for_stop()

        def evaluate(expression):
            return session.request(
                "evaluate",
                {"expression": expression, "frameId": stop.frame_id, "context": "repl"},
            )

        count = 0
        for error in ("ValueError", "SyntaxError"):
            for suspend in (False, True):
                result = evaluate(f"await fail({error}, {suspend!r})")
                assert result["type"] == error
                assert "evaluation failure" in result["result"]
                count += 1
                assert evaluate("len(calls)")["result"] == str(count)
        result = evaluate(
            "answer = await helper(value)\nraise ValueError('partial statement')"
        )
        assert result["type"] == "ValueError"
        assert evaluate("answer")["result"] == "42"
        session.request_continue()
        assert backchannel.receive() == 42


def test_evaluate_await_loop_affinity(pyfile, target, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import asyncio
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        async def main():
            loop = asyncio.get_running_loop()
            future = loop.create_future()
            completed = loop.create_future()
            completed.set_result(42)
            task = asyncio.create_task(asyncio.sleep(1000))
            event = asyncio.Event()
            waiter = asyncio.create_task(event.wait())
            reader = asyncio.StreamReader()

            async def indirect():
                return await future

            await asyncio.sleep(0)
            waiter.cancel()
            try:
                await waiter
            except asyncio.CancelledError:
                pass
            pass  # @bp
            future.set_result(42)
            backchannel.send(await future)
            event.set()
            backchannel.send(await event.wait())
            reader.feed_data(b"x")
            backchannel.send((await reader.read(1)).decode())
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        asyncio.run(main())

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)
        stop = session.wait_for_stop()

        def evaluate(expression):
            return session.request(
                "evaluate", {"expression": expression, "frameId": stop.frame_id}
            )

        for expression in (
            "await future",
            "await task",
            "await indirect()",
            "await asyncio.gather(indirect())",
            "await event.wait()",
            "await reader.read(1)",
        ):
            result = evaluate(expression)
            assert result["type"] == "RuntimeError"
            assert "event loop" in result["result"]
        assert evaluate("await completed")["result"] == "42"
        assert (
            evaluate(
                "not future.cancelled() and not task.cancelled() and "
                "not future._asyncio_future_blocking and not task._asyncio_future_blocking"
            )["result"]
            == "True"
        )
        assert (
            evaluate("await asyncio.sleep(0, asyncio.get_running_loop() is loop)")[
                "result"
            ]
            == "False"
        )
        session.request_continue()
        assert backchannel.receive() == 42
        assert backchannel.receive() is True
        assert backchannel.receive() == "x"


def test_variables(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        a = 1
        b = {"one": 1, 2: "two"}
        c = 3
        print([a, b, c])  # @bp

    with debug.Session() as session:
        session.config["variablePresentation"] = {"all": "hide", "protected": "inline"}
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]
        vars = session.request("variables", {"variablesReference": globals_ref})[
            "variables"
        ]

        # Variables must be sorted by name.
        a, b, c = (v for v in vars if v["name"] in ("a", "b", "c"))
        assert (a["name"], b["name"], c["name"]) == ("a", "b", "c")

        # Fetch children variables of the dict.
        b_vars = session.request(
            "variables", {"variablesReference": b["variablesReference"]}
        )["variables"]
        assert b_vars == [
            some.dict.containing(
                {
                    "type": "int",
                    "value": "1",
                    "name": "'one'",
                    "evaluateName": "b['one']",
                    "variablesReference": 0,
                }
            ),
            some.dict.containing(
                {
                    "type": "str",
                    "value": "'two'",
                    "name": "2",
                    "evaluateName": "b[2]",
                    "variablesReference": 0,
                }
            ),
            some.dict.containing(
                {
                    "type": "int",
                    "value": "2",
                    "name": "len()",
                    "evaluateName": "len(b)",
                    "variablesReference": 0,
                    "presentationHint": {"attributes": ["readOnly"]},
                }
            ),
        ]

        session.request_continue()


def test_variables_with_invalid_getattribute(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        class Evil:
            # __getattribute__ that raises for some attributes but works for others
            # (including the dunders that repr/inspection rely on).
            def __dir__(self):
                return ["good", "bad"]

            def __getattribute__(self, name):
                if name == "bad":
                    raise RuntimeError("boom")
                if name == "good":
                    return 42
                return object.__getattribute__(self, name)

        class Broken:
            # Every single attribute access raises - including repr lookups.
            def __getattribute__(self, name):
                raise RuntimeError("no access: " + name)

            def __repr__(self):
                raise RuntimeError("no repr")

        evil = Evil()  # noqa: F841
        broken = Broken()  # noqa: F841
        print("ready")  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]
        vars = session.request("variables", {"variablesReference": globals_ref})[
            "variables"
        ]

        # Inspecting both objects must not crash the variables request.
        (evil,) = (v for v in vars if v["name"] == "evil")
        (broken,) = (v for v in vars if v["name"] == "broken")

        # The Evil object exposes "good" and "bad"; expanding it must surface the
        # accessible attribute and gracefully report the failing one.
        assert evil["variablesReference"]
        evil_vars = session.request(
            "variables", {"variablesReference": evil["variablesReference"]}
        )["variables"]
        by_name = {v["name"]: v for v in evil_vars}
        assert by_name["good"]["value"] == "42"
        assert "boom" in by_name["bad"]["value"]

        # The fully-broken object can't be repr'd or inspected, but that must not
        # crash - a placeholder value is shown instead.
        assert "error" in broken["value"]

        session.request_continue()


@pytest.mark.parametrize("grouped", [False, True])
def test_variables_uninitialized_slots(pyfile, target, run, grouped):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        calls = {"prop": 0, "broken": 0}

        class EmptySlots:
            __slots__ = ("only",)

        class Base:
            __slots__ = ("base_ready", "base_unset", "overridden_slot")

            def __init__(self):
                self.base_ready = 10

        class Item(Base):
            __slots__ = ("a", "b", "__value")

            def __init__(self, empty):
                super().__init__()
                self.a = 1
                print(empty)  # @before_init
                self.__value = "top"
                self.base_unset = 20
                print(self.a, self.b, self.__value, self.base_unset)  # @after_init

            @property
            def ok_prop(self):
                calls["prop"] += 1
                return 7

            @property
            def broken_prop(self):
                calls["broken"] += 1
                raise AttributeError("broken getter")

            @property
            def overridden_slot(self):
                raise AttributeError("overridden slot getter")

        empty = EmptySlots()
        Item(empty)

    with debug.Session() as session:
        session.config["variablePresentation"] = {
            "all": "inline",
            "special": "group" if grouped else "inline",
            "function": "group" if grouped else "inline",
            "protected": "inline",
        }
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "before_init")]
        )

        def evaluate(expression, context="watch"):
            return session.request(
                "evaluate",
                {
                    "expression": expression,
                    "frameId": stop.frame_id,
                    "context": context,
                },
            )

        def scope_vars():
            scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
            return {
                v["name"]: v
                for v in session.request(
                    "variables",
                    {"variablesReference": scopes[0]["variablesReference"]},
                )["variables"]
            }

        locals_before = scope_vars()
        assert locals_before["empty"]["variablesReference"] == 0
        self_var = locals_before["self"]
        assert self_var["namedVariables"] == 5

        calls_before_expand = (
            int(evaluate("calls['prop']")["result"]),
            int(evaluate("calls['broken']")["result"]),
        )
        self_children = {
            v["name"]: v
            for v in session.request(
                "variables", {"variablesReference": self_var["variablesReference"]}
            )["variables"]
        }
        calls_after_expand = (
            int(evaluate("calls['prop']")["result"]),
            int(evaluate("calls['broken']")["result"]),
        )
        # Expanding Variables invokes each @property getter once.
        assert calls_after_expand == (
            calls_before_expand[0] + 1,
            calls_before_expand[1] + 1,
        )

        assert self_children["a"]["value"] == "1"
        assert self_children["base_ready"]["value"] == "10"
        assert self_children["ok_prop"]["value"] == "7"
        assert self_children["broken_prop"]["type"] == "AttributeError"
        assert "broken getter" in self_children["broken_prop"]["value"]
        assert self_children["overridden_slot"]["type"] == "AttributeError"
        assert "overridden slot getter" in self_children["overridden_slot"]["value"]
        for omitted in ("b", "base_unset", "_Item__value"):
            assert omitted not in self_children
        if grouped and "special variables" in self_children:
            special_names = {
                v["name"]
                for v in session.request(
                    "variables",
                    {
                        "variablesReference": self_children["special variables"][
                            "variablesReference"
                        ]
                    },
                )["variables"]
            }
            assert special_names.isdisjoint({"b", "base_unset", "_Item__value"})

        # Explicit evaluate requests still report AttributeError for unassigned slots.
        for context in ("watch", "repl", "hover"):
            for expr in ("self.b", "self.base_unset", "self.__value"):
                res = evaluate(expr, context=context)
                assert res["type"] == "AttributeError"

        # Assigning unset slots via setExpression surfaces them in subsequent Variables requests.
        assert (
            session.request(
                "setExpression",
                {"expression": "self.b", "value": "2", "frameId": stop.frame_id},
            )["value"]
            == "2"
        )
        assert (
            session.request(
                "setExpression",
                {"expression": "empty.only", "value": "99", "frameId": stop.frame_id},
            )["value"]
            == "99"
        )

        updated_children = {
            v["name"]: v
            for v in session.request(
                "variables", {"variablesReference": self_var["variablesReference"]}
            )["variables"]
        }
        assert updated_children["b"]["value"] == "2"
        assert "base_unset" not in updated_children
        assert "_Item__value" not in updated_children

        locals_after_set = scope_vars()
        assert locals_after_set["self"]["namedVariables"] == 6
        assert locals_after_set["empty"]["variablesReference"] > 0
        assert locals_after_set["empty"]["namedVariables"] == 1
        empty_children = session.request(
            "variables",
            {"variablesReference": locals_after_set["empty"]["variablesReference"]},
        )["variables"]
        assert [
            (v["name"], v["value"])
            for v in empty_children
            if v["name"] not in ("special variables", "function variables")
        ] == [("only", "99")]

        session.request_continue()
        stop = session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "after_init")]
        )
        locals_final = scope_vars()
        assert locals_final["self"]["namedVariables"] == 8
        final_children = {
            v["name"]: v
            for v in session.request(
                "variables",
                {"variablesReference": locals_final["self"]["variablesReference"]},
            )["variables"]
        }
        assert final_children["b"]["value"] == "2"
        assert final_children["base_unset"]["value"] == "20"
        assert final_children["_Item__value"]["value"] == "'top'"

        session.request_continue()


def test_variable_sort(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        b_test = {"spam": "A", "eggs": "B", "abcd": "C"}  # noqa
        _b_test = 12  # noqa
        __b_test = 13  # noqa
        __b_test__ = 14  # noqa
        a_test = 1  # noqa
        _a_test = 2  # noqa
        __a_test = 3  # noqa
        __a_test__ = 4  # noqa
        c_test = {1: "one", 2: "two", 10: "ten"}  # noqa
        _c_test = 22  # noqa
        __c_test = 23  # noqa
        __c_test__ = 24  # noqa
        d = 3  # noqa
        print("done")  # @bp

    with debug.Session() as session:
        session.config["variablePresentation"] = {
            "special": "group",
            "protected": "inline",
        }
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]
        vars = session.request("variables", {"variablesReference": globals_ref})[
            "variables"
        ]

        var_names = [v["name"] for v in vars if "_test" in v["name"]]
        assert var_names == [
            "a_test",
            "b_test",
            "c_test",
            "_a_test",
            "_b_test",
            "_c_test",
            "__a_test",
            "__b_test",
            "__c_test",
        ]

        (special_vars_entry,) = (v for v in vars if v["name"] == "special variables")
        special_vars_variables = session.request(
            "variables",
            {"variablesReference": special_vars_entry["variablesReference"]},
        )["variables"]
        special_vars_variables = [
            v["name"] for v in special_vars_variables if "_test" in v["name"]
        ]
        assert special_vars_variables == ["__a_test__", "__b_test__", "__c_test__"]

        # String dict keys must be sorted as strings.
        (b_test,) = (v for v in vars if v["name"] == "b_test")
        b_test_vars = session.request(
            "variables", {"variablesReference": b_test["variablesReference"]}
        )["variables"]
        var_names = [v["name"] for v in b_test_vars]
        # Note that the special len() we manually create is not added to special variables.
        expected = [
            "special variables",
            "function variables",
            "'spam'",
            "'eggs'",
            "'abcd'",
            "len()",
        ]
        assert var_names == expected

        # Numeric dict keys must be sorted as numbers.
        if not "https://github.com/microsoft/ptvsd/issues/213":
            (c_test,) = (v for v in vars if v["name"] == "c_test")
            c_test_vars = session.request(
                "variables", {"variablesReference": c_test["variablesReference"]}
            )["variables"]
            var_names = [v["name"] for v in c_test_vars]
            # Note that the special len() we manually create is not added to special variables.
            expected = ["1", "2", "10", "len()"]

            assert var_names == expected

        session.request_continue()


@pytest.mark.parametrize("ret_vis", ("show", "hide", "default"))
def test_return_values(pyfile, target, run, ret_vis):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        class MyClass(object):
            def do_something(self):
                return "did something"

        def my_func():
            return "did more things"

        MyClass().do_something()  # @bp
        my_func()
        print("done")

    expected1 = some.dict.containing(
        {
            "name": "(return) MyClass.do_something",
            "value": "'did something'",
            "type": "str",
            "presentationHint": some.dict.containing(
                {"attributes": some.list.containing("readOnly")}
            ),
        }
    )

    expected2 = some.dict.containing(
        {
            "name": "(return) my_func",
            "value": "'did more things'",
            "type": "str",
            "presentationHint": some.dict.containing(
                {"attributes": some.list.containing("readOnly")}
            ),
        }
    )

    with debug.Session() as session:
        if ret_vis != "default":
            session.config["showReturnValue"] = ret_vis != "hide"

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        session.request("next", {"threadId": stop.thread_id})
        stop = session.wait_for_stop("step")
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]

        vars = session.request("variables", {"variablesReference": globals_ref})[
            "variables"
        ]
        ret_vars = [v for v in vars if v["name"].startswith("(return)")]
        assert ret_vars == ([expected1] if ret_vis != "hide" else [])

        session.request("next", {"threadId": stop.thread_id})
        stop = session.wait_for_stop("step")

        # Fetch fresh scopes after the step.
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]
        vars = session.request("variables", {"variablesReference": globals_ref})[
            "variables"
        ]
        ret_vars = [v for v in vars if v["name"].startswith("(return)")]
        assert ret_vars == ([expected1, expected2] if ret_vis != "hide" else [])

        session.request_continue()


# On Python 3, variable names can contain Unicode characters.
def test_unicode(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        globals()["\u16A0"] = 123
        debuggee.setup()
        debugpy.breakpoint()
        print("break")

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            pass

        stop = session.wait_for_stop()
        eval = session.request(
            "evaluate", {"expression": "\u16A0", "frameId": stop.frame_id}
        )
        assert eval == some.dict.containing({"type": "int", "result": "123"})
        session.request_continue()


# Numbers should be properly hex-formatted in all positions: variable values, list
# indices, dict keys etc.
def test_hex_numbers(pyfile, target, run):
    # Wiring smoke only: verify that the variables request threads
    # format={"hex": True} through to the value formatter, both at the top
    # level and for a nested (child) variablesReference. The exhaustive
    # hex-rendering / child-naming matrix is owned by the unit tests in
    # tests/debugpy/server/inspect/test_hex_format.py.
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        a = 100
        b = [1, 10, 100]
        print((a, b))  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]

        vars = session.request(
            "variables", {"variablesReference": globals_ref, "format": {"hex": True}}
        )["variables"]
        a, b = (v for v in vars if v["name"] in ("a", "b"))
        assert a == some.dict.containing(
            {
                "name": "a",
                "value": "0x64",
                "type": "int",
                "evaluateName": "a",
                "variablesReference": 0,
            }
        )
        assert b == some.dict.containing(
            {
                "name": "b",
                "value": "[0x1, 0xa, 0x64]",
                "type": "list",
                "evaluateName": "b",
                "variablesReference": some.dap.id,
            }
        )

        # The format must also reach children fetched via the nested reference.
        b_vars = session.request(
            "variables",
            {"variablesReference": b["variablesReference"], "format": {"hex": True}},
        )["variables"]
        assert b_vars[0] == some.dict.containing({"name": "0x0", "value": "0x1"})
        assert some.dict.containing(
            {"name": "len()", "value": "0x3"}
        ) in b_vars

        session.request_continue()


@pytest.mark.parametrize("grouped", [False, True])
def test_custom_variable_providers(pyfile, target, run, grouped):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()

        class Widget:
            def __init__(self, number):
                self.number = number

            def __repr__(self):
                return f"{type(self).__name__}({self.number})"

        class Broken(Widget):
            pass

        def formatter(value, options):
            number = hex(value.number) if options.hex else str(value.number)
            return f"Widget({number}, context={options.context!r})"

        def broken(*args):
            raise RuntimeError("provider failure")

        formatter_registration = debugpy.register_variable_formatter(Widget, formatter)
        inspector_registration = debugpy.register_variable_inspector(
            Widget, lambda value: {"z": value.number + 1, "a": value.number}
        )
        broken_formatter = debugpy.register_variable_formatter(Broken, broken)
        broken_inspector = debugpy.register_variable_inspector(Broken, broken)
        widget = Widget(17)
        debuggee.widget = widget
        broken_widget = Broken(5)
        ordinary = 23
        print(widget, broken_widget, ordinary)  # @bp
        formatter_registration.unregister()
        inspector_registration.unregister()
        broken_formatter.unregister()
        broken_inspector.unregister()

    with debug.Session() as session:
        if grouped:
            session.config["variablePresentation"] = {
                "all": "inline",
                "special": "group",
                "function": "group",
            }
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scope = session.request("scopes", {"frameId": stop.frame_id})["scopes"][0]
        variables = session.request(
            "variables",
            {
                "variablesReference": scope["variablesReference"],
                "format": {"hex": True},
            },
        )["variables"]
        widget = next(var for var in variables if var["name"] == "widget")
        assert widget == some.dict.containing(
            {
                "value": "Widget(0x11, context=None)",
                "namedVariables": 2,
                "indexedVariables": 0,
            }
        )
        assert some.dict.containing({"name": "ordinary", "value": "0x17"}) in variables
        assert (
            some.dict.containing({"name": "broken_widget", "value": "Broken(5)"})
            in variables
        )

        def evaluate(expression, **kwargs):
            return session.request(
                "evaluate",
                {"expression": expression, "frameId": stop.frame_id, **kwargs},
            )

        watch = evaluate("widget", context="watch")
        assert watch["result"] == "Widget(17, context='watch')"
        no_frame = session.request(
            "evaluate",
            {"expression": "sys.modules['debuggee'].widget", "context": "repl"},
        )
        assert no_frame == some.dict.containing(
            {"result": "Widget(17, context='repl')", "variablesReference": 0}
        )
        assert (
            evaluate("widget", context="clipboard")["result"]
            == "Widget(17, context='clipboard')"
        )
        assert (
            evaluate(
                "widget",
                format={"debugpy.maxLength": 8, "debugpy.truncationSuffix": "..."},
            )["result"]
            == "Widge..."
        )

        for reference in (widget["variablesReference"], watch["variablesReference"]):
            children = session.request(
                "variables", {"variablesReference": reference, "format": {"hex": True}}
            )["variables"]
            assert [(child["name"], child["value"]) for child in children] == [
                ("a", "0x11"),
                ("z", "0x12"),
            ]
            assert all("evaluateName" not in child for child in children)
            assert all(
                child["presentationHint"] == {"attributes": ["readOnly"]}
                for child in children
            )
            page = session.request(
                "variables", {"variablesReference": reference, "start": 1, "count": 1}
            )["variables"]
            assert [child["name"] for child in page] == ["z"]

        with pytest.raises(MessageHandlingError, match="read-only"):
            session.request(
                "setVariable",
                {
                    "variablesReference": widget["variablesReference"],
                    "name": "a",
                    "value": "setattr(widget, 'number', 99) or 100",
                },
            )
        assert evaluate("widget.number")["result"] == "17"
        updated = session.request(
            "setVariable",
            {
                "variablesReference": scope["variablesReference"],
                "name": "ordinary",
                "value": "24",
            },
        )
        assert updated["value"] == "24"
        assert evaluate("formatter_registration.unregister()")["result"] == "True"
        assert evaluate("inspector_registration.unregister()")["result"] == "True"
        assert evaluate("widget")["result"] == "Widget(17)"
        updated = session.request(
            "setVariable",
            {
                "variablesReference": widget["variablesReference"],
                "name": "number",
                "value": "19",
            },
        )
        assert updated["value"] == "19"
        assert evaluate("widget")["result"] == "Widget(19)"
        session.request_continue()


@pytest.mark.parametrize("grouped", [False, True])
def test_custom_variable_synthetic_descendants(pyfile, target, run, grouped):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()

        class Widget:
            pass

        class Nested:
            number = 17
            __meta__ = 18

            def helper(self):
                return self.number

        nested = Nested()
        registration = debugpy.register_variable_inspector(
            Widget,
            lambda value: {
                "__meta__": 17,
                "helper": nested.helper,
                "object": nested,
                "items": [17],
                "mapping": {"item": 17},
            },
        )
        widget = Widget()
        number = 999
        events = []
        print(widget, number, events)  # @bp
        registration.unregister()

    with debug.Session() as session:
        if grouped:
            session.config["variablePresentation"] = {
                "all": "inline",
                "special": "group",
                "function": "group",
            }
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        def evaluate(expression):
            return session.request(
                "evaluate", {"expression": expression, "frameId": stop.frame_id}
            )

        def children(reference):
            return session.request("variables", {"variablesReference": reference})[
                "variables"
            ]

        parent = evaluate("widget")
        synthetic = {}
        for child in children(parent["variablesReference"]):
            if child["name"] in ("special variables", "function variables"):
                reference = child["variablesReference"]
                members = children(reference)
            else:
                reference = parent["variablesReference"]
                members = [child]
            for member in members:
                synthetic[member["name"]] = member
                assert "evaluateName" not in member
                assert member["presentationHint"] == {"attributes": ["readOnly"]}
                with pytest.raises(MessageHandlingError, match="read-only"):
                    session.request(
                        "setVariable",
                        {
                            "variablesReference": reference,
                            "name": member["name"],
                            "value": "events.append('RHS evaluated') or 99",
                        },
                    )

        assert set(synthetic) == {"__meta__", "helper", "object", "items", "mapping"}
        assert evaluate("events")["result"] == "[]"
        assert evaluate("number")["result"] == "999"
        for name in ("object", "items", "mapping"):
            descendants = children(synthetic[name]["variablesReference"])
            assert descendants
            assert all("evaluateName" not in child for child in descendants)
            if name == "object":
                assert (
                    some.dict.containing({"name": "number", "value": "17"})
                    in descendants
                )
            for child in descendants:
                if child["name"] in ("special variables", "function variables"):
                    members = children(child["variablesReference"])
                    assert members
                    assert all("evaluateName" not in member for member in members)

        session.request_continue()


def test_set_variable(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy
        from debuggee import backchannel

        debuggee.setup()
        a = 1
        debugpy.breakpoint()
        backchannel.send(a)

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            pass

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]
        vars = session.request("variables", {"variablesReference": globals_ref})[
            "variables"
        ]

        (a,) = (v for v in vars if v["name"] == "a")
        assert a == some.dict.containing(
            {
                "type": "int",
                "value": "1",
                "name": "a",
                "evaluateName": "a",
                "variablesReference": 0,
            }
        )

        set_a = session.request(
            "setVariable",
            {"variablesReference": globals_ref, "name": "a", "value": "1000"},
        )
        assert set_a == some.dict.containing({"type": "int", "value": "1000"})

        session.request_continue()
        assert backchannel.receive() == 1000


def test_set_expression(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        a = 1
        backchannel.send(a)  # @bp

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]

        vars = session.request("variables", {"variablesReference": globals_ref})[
            "variables"
        ]
        (a,) = (v for v in vars if v["name"] == "a")
        assert a == some.dict.containing(
            {
                "type": "int",
                "value": "1",
                "name": "a",
                "evaluateName": "a",
                "variablesReference": 0,
            }
        )

        set_a = session.request(
            "setExpression",
            {"frameId": stop.frame_id, "expression": "a", "value": "1000"},
        )
        assert set_a == some.dict.containing({"type": "int", "value": "1000"})

        with pytest.raises(MessageHandlingError, match=r"bad \{value\}"):
            session.request(
                "setExpression",
                {
                    "frameId": stop.frame_id,
                    "expression": "a",
                    "value": "int('bad {value}')",
                },
            )

        session.request_continue()
        assert backchannel.receive() == 1000


def test_inspection_does_not_retain_refs_after_resume(pyfile, target, run):
    # gh-1854: inspecting a variable in the Variables/Watch pane must not keep an
    # extra reference to the object alive once execution resumes. numpy's
    # array.resize(refcheck=True) raises ValueError if the array has more than
    # the expected number of references, so it is a precise probe: if debugpy
    # still holds a reference to the array from a prior "variables" request when
    # the resize executes, the operation fails. debugpy2 invalidates all variable
    # containers (and runs gc.collect()) on resume, so the resize must succeed.
    #
    # The probe is only valid where resize(refcheck=True) succeeds at baseline
    # (no debugger involved). It does not on:
    #   - free-threaded builds, where refcounts are not exact; and
    #   - some newer numpy/CPython combinations (e.g. numpy 2.4+ on CPython 3.14),
    #     where resize(refcheck=True) refuses even a module-global array with a
    #     single reference.
    # To avoid a false positive there, the debuggee first resizes an identical
    # array that debugpy never inspects; if even that baseline resize fails, the
    # oracle cannot distinguish a debugpy leak from the environment, so the test
    # skips itself.
    if sysconfig.get_config_var("Py_GIL_DISABLED"):
        pytest.skip("numpy resize(refcheck=True) is unreliable on free-threaded builds")
    pytest.importorskip("numpy", reason="numpy is not installed")

    @pyfile
    def code_to_debug():
        import numpy
        import debuggee

        debuggee.setup()
        from debuggee import backchannel

        # Baseline: an identical array that debugpy never inspects must resize
        # cleanly in this exact process and scope. If it cannot, the resize
        # oracle is unusable here regardless of debugpy.
        baseline = numpy.ones(3)
        try:
            baseline.resize(4, refcheck=True)
            backchannel.send("baseline_ok")
        except ValueError:
            backchannel.send("baseline_fail")

        x = numpy.ones(3)
        print(x)  # @bp
        try:
            x.resize(4, refcheck=True)
            backchannel.send("resized")
        except ValueError as exc:
            backchannel.send("error: " + str(exc))

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        baseline = backchannel.receive()
        if baseline == "baseline_fail":
            pytest.skip(
                "numpy resize(refcheck=True) fails at baseline in this environment "
                "(numpy/CPython version), so it cannot probe debugpy refcount behavior"
            )
        assert baseline == "baseline_ok"

        # Inspect x in the Variables pane: this creates a container that
        # references the array. Without invalidate-on-resume it would survive
        # into the resize() call below and inflate the refcount.
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        globals_ref = scopes[0]["variablesReference"]
        session.request("variables", {"variablesReference": globals_ref})

        session.request_continue()
        assert backchannel.receive() == "resized"


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch]),
    indirect=["run", "tracing_backend"],
)
def test_inspection_does_not_retain_frame_after_function_return(
    pyfile, target, run, tracing_backend
):
    if sysconfig.get_config_var("Py_GIL_DISABLED"):
        pytest.skip("frame cleanup timing is not deterministic on free-threaded builds")

    @pyfile
    def code_to_debug():
        import gc
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        gc.disable()
        released = []

        class Tracked:
            def __init__(self, label):
                self.label = label
                self.child = [label]

            def __del__(self):
                released.append(self.label)

        def baseline():
            value = Tracked("baseline")  # noqa: F841

        def inspected():
            value = Tracked("inspected")  # noqa: F841
            print("paused")  # @bp

        baseline()
        backchannel.send(released[:])
        inspected()
        before_gc = released[:]
        gc.collect()
        backchannel.send([before_gc, released[:]])

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop("breakpoint")
        assert backchannel.receive() == ["baseline"]

        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        locals_ref = next(
            scope["variablesReference"]
            for scope in scopes
            if scope["name"].lower() == "local"
        )
        variables = session.request("variables", {"variablesReference": locals_ref})[
            "variables"
        ]
        value = next(variable for variable in variables if variable["name"] == "value")
        session.request("variables", {"variablesReference": value["variablesReference"]})

        session.request_continue()
        before_gc, after_gc = backchannel.receive()
        assert before_gc == ["baseline", "inspected"], (before_gc, after_gc)


@pytest.mark.parametrize("awaited", [False, True])
def test_evaluate_thread_locks(pyfile, target, run, tracing_backend, awaited):
    @pyfile
    def code_to_debug():
        """
        The idea here is that a secondary thread does the processing of instructions,
        so, when all threads are stopped, doing an evaluation for:

        processor.process('xxx')

        would be locked until secondary threads start running.
        See: https://github.com/microsoft/debugpy/issues/157
        """

        import debuggee
        import asyncio
        import queue
        import threading

        debuggee.setup()

        class EchoThread(threading.Thread):
            def __init__(self, queue):
                threading.Thread.__init__(self)
                self._queue = queue

            def run(self):
                while True:
                    obj = self._queue.get()
                    if obj == "finish":
                        break

                    print("processed", obj.value)
                    obj.event.set()

        class NotificationObject(object):
            def __init__(self, value):
                self.value = value
                self.event = threading.Event()

        class Processor(object):
            def __init__(self, queue):
                self._queue = queue

            def process(self, i):
                obj = NotificationObject(i)
                self._queue.put(obj)
                assert obj.event.wait()

            def finish(self):
                self._queue.put("finish")

        async def process_async(value):
            await asyncio.sleep(0)
            return processor.process(value)

        if __name__ == "__main__":
            q = queue.Queue()
            echo_thread = EchoThread(q)
            processor = Processor(q)
            echo_thread.start()

            processor.process(1)
            processor.process(2)  # @bp
            processor.process(3)
            processor.finish()

    with debug.Session() as session:

        timeout_name = (
            "PYDEVD_UNBLOCK_THREADS_TIMEOUT"
            if tracing_backend == "settrace"
            else "DEBUGPY_UNBLOCK_THREADS_TIMEOUT"
        )
        session.config.env[timeout_name] = "0.05"

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        evaluate = session.request(
            "evaluate",
            {
                "expression": (
                    "await process_async('foo')"
                    if awaited
                    else "processor.process('foo')"
                ),
                "frameId": stop.frame_id,
            },
        )
        assert evaluate == some.dict.containing({"result": "None"})

        session.request_continue()


def test_evaluate_thread_locks_after_unblock_timeout(
    pyfile, target, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import queue
        import threading
        import time
        import debuggee

        debuggee.setup()

        q = queue.Queue()
        started = threading.Event()

        def worker():
            started.set()
            while True:
                item, done = q.get()
                if item is None:
                    return
                done.set()

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        started.wait()
        time.sleep(0.05)

        def process_after_timeout():
            # Exceed DEBUGPY_UNBLOCK_THREADS_TIMEOUT before waking the blocked
            # worker thread (which may not be in Thread.enumerate() yet).
            time.sleep(0.15)
            done = threading.Event()
            q.put(("work", done))
            assert done.wait(5.0)
            return "worker-ok"

        def spawn_after_timeout():
            # Exceed DEBUGPY_UNBLOCK_THREADS_TIMEOUT before spawning a new thread.
            time.sleep(0.15)
            done = threading.Event()

            def child_work():
                done.set()

            child = threading.Thread(target=child_work)
            child.start()
            assert done.wait(5.0)
            child.join(5.0)
            return "spawn-ok"

        print("stop here")  # @bp
        q.put((None, None))
        t.join(5.0)

    with debug.Session() as session:
        timeout_name = (
            "PYDEVD_UNBLOCK_THREADS_TIMEOUT"
            if tracing_backend == "settrace"
            else "DEBUGPY_UNBLOCK_THREADS_TIMEOUT"
        )
        session.config.env[timeout_name] = "0.05"

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        for expression, expected in (
            ("process_after_timeout()", "'worker-ok'"),
            ("spawn_after_timeout()", "'spawn-ok'"),
        ):
            evaluate = session.request(
                "evaluate",
                {"expression": expression, "frameId": stop.frame_id},
            )
            assert evaluate == some.dict.containing({"result": expected})

        session.request_continue()


def test_dynamic_getattr_not_invoked_during_variable_inspection(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import threading
        import debuggee

        debuggee.setup()

        class Holder:
            def __init__(self, worker):
                self.worker = worker

        class DynamicThread(threading.Thread):
            def __init__(self):
                super().__init__()
                self._ready = False
                self.label = "init-label"
                self.getattr_calls = []
                self.started_event = threading.Event()
                self.release_event = threading.Event()
                holder = Holder(self)
                assert holder.worker is self  # @bp_init
                self.start()

            def run(self):
                self.started_event.set()
                self.release_event.wait(5.0)

            def __getattr__(self, name):
                self.getattr_calls.append(name)
                if not self._ready:
                    raise AttributeError(name)
                return f"dyn:{name}"

        worker = DynamicThread()
        worker.started_event.wait(5.0)
        assert worker.is_alive()  # @bp_running
        worker.release_event.set()
        worker.join(5.0)

    with debug.Session() as session:
        session.config["prioritizeTensorMetadata"] = True

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        before = session.request(
            "evaluate",
            {"expression": "list(self.getattr_calls)", "frameId": stop.frame_id},
        )
        assert before == some.dict.containing({"result": "[]"})

        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        locals_ref = scopes[0]["variablesReference"]
        local_vars = {
            v["name"]: v
            for v in session.request("variables", {"variablesReference": locals_ref})[
                "variables"
            ]
        }
        assert "self" in local_vars
        assert "holder" in local_vars

        self_vars = {
            v["name"]: v
            for v in session.request(
                "variables", {"variablesReference": local_vars["self"]["variablesReference"]}
            )["variables"]
        }
        assert self_vars["label"]["value"] == "'init-label'"
        assert self_vars["_ready"]["value"] == "False"

        holder_vars = {
            v["name"]: v
            for v in session.request(
                "variables",
                {"variablesReference": local_vars["holder"]["variablesReference"]},
            )["variables"]
        }
        assert "worker" in holder_vars

        after_expand = session.request(
            "evaluate",
            {"expression": "list(self.getattr_calls)", "frameId": stop.frame_id},
        )
        assert after_expand == some.dict.containing({"result": "[]"})

        # Explicit evaluation of a dynamic attribute still invokes __getattr__.
        session.request(
            "evaluate",
            {"expression": "setattr(self, '_ready', True)", "frameId": stop.frame_id},
        )
        explicit = session.request(
            "evaluate",
            {"expression": "self.dynamic_value", "frameId": stop.frame_id},
        )
        assert explicit == some.dict.containing({"result": "'dyn:dynamic_value'"})

        after_explicit = session.request(
            "evaluate",
            {"expression": "list(self.getattr_calls)", "frameId": stop.frame_id},
        )
        assert after_explicit == some.dict.containing({"result": "['dynamic_value']"})

        session.request_continue()
        stop2 = session.wait_for_stop()

        # Thread enumeration while DynamicThread is alive must not invoke __getattr__.
        session.request("threads")
        after_threads = session.request(
            "evaluate",
            {"expression": "list(worker.getattr_calls)", "frameId": stop2.frame_id},
        )
        assert after_threads == some.dict.containing({"result": "['dynamic_value']"})

        session.request_continue()


def test_variables_preserve_safe_slotted_proxy_directory(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        calls = []

        class Target:
            def __init__(self):
                self.field = 4

            @property
            def property_value(self):
                return 6

        class Proxy:
            __slots__ = ("_target",)

            def __init__(self):
                self._target = Target()

            def __dir__(self):
                return dir(self._target)

            def __getattribute__(self, name):
                if name in {"field", "property_value"}:
                    return getattr(object.__getattribute__(self, "_target"), name)
                return object.__getattribute__(self, name)

            def __getattr__(self, name):
                calls.append(name)
                raise AttributeError(name)

        proxy = Proxy()
        assert proxy is not None  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        variables = session.request(
            "variables", {"variablesReference": scopes[0]["variablesReference"]}
        )["variables"]
        proxy = next(var for var in variables if var["name"] == "proxy")
        before = session.request(
            "evaluate", {"expression": "calls", "frameId": stop.frame_id}
        )
        assert before["result"] == "[]"
        assert proxy["variablesReference"], (proxy, variables)
        children = session.request(
            "variables", {"variablesReference": proxy["variablesReference"]}
        )["variables"]
        calls = session.request(
            "evaluate", {"expression": "calls", "frameId": stop.frame_id}
        )
        assert calls["result"] == "[]"
        assert {var["name"]: var["value"] for var in children} == {
            "field": "4",
            "property_value": "6",
        }
        session.request_continue()


@pytest.mark.parametrize(
    "locale,detail",
    [
        pytest.param("JA-jp", '無効な "variablesReference": -1', id="japanese"),
        pytest.param("zz-ZZ", 'Invalid "variablesReference": -1', id="unsupported"),
        pytest.param(None, 'Invalid "variablesReference": -1', id="missing"),
    ],
)
@pytest.mark.parametrize("run", [runners.launch, runners.attach_connect["api"]])
def test_invalid_variables_reference_locale(pyfile, locale, detail, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        value = 42
        print(value)  # @bp

    with debug.Session() as session:
        if locale is not None:
            session.capabilities["locale"] = locale
        with run(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        request = session.send_request("variables", {"variablesReference": -1})
        response = request.wait_for_response(raise_if_failed=False)
        assert isinstance(response.body, InvalidMessageError)
        assert response.message.json == {
            "seq": some.int,
            "type": "response",
            "request_seq": request.message.seq,
            "command": "variables",
            "success": False,
            "message": "Invalid message: " + detail,
        }
        assert session.get_variable("value", stop.frame_id)["value"] == "42"
        session.request_continue()


def test_variable_paging(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        xs = [i**2 for i in range(10)]
        print(xs)  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()

        evaluate = session.request(
            "evaluate", {"expression": "xs", "frameId": stop.frame_id}
        )
        assert evaluate == some.dict.containing(
            {
                "type": "list",
                "namedVariables": 1,
                "indexedVariables": 10,
                "variablesReference": some.int,
            }
        )

        # Indexed children first, then len() at the end
        expected = [
            some.dict.containing(
                {
                    "name": f"[{i}]",
                    "type": "int",
                    "value": repr(i**2),
                }
            )
            for i in range(10)
        ] + [
            some.dict.containing(
                {
                    "name": "len()",
                    "type": "int",
                    "value": repr(10),
                }
            )
        ]

        def request_children(*, start=None, count=None):
            body = {"variablesReference": evaluate["variablesReference"]}
            if start is not None:
                body["start"] = start
            if count is not None:
                body["count"] = count
            return session.request("variables", body)["variables"]

        # Slice from start.
        children = request_children(count=3)
        assert children == expected[:3]

        # Slice to end.
        children = request_children(start=7)
        assert children == expected[7:]

        # Slice in the middle.
        children = request_children(start=4, count=2)
        assert children == expected[4 : 4 + 2]

        # Slice past end.
        children = request_children(start=8, count=10)
        assert children == expected[8:]

        # Invalid start.
        with pytest.raises(InvalidMessageError):
            request_children(start=-1)

        session.request_continue()


def test_indexed_paging_registers_only_requested_children(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        xs = [[i] for i in range(1001)]
        print(xs[-1])  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        parent = session.request(
            "evaluate", {"expression": "xs", "frameId": stop.frame_id}
        )

        def handle_count():
            expr = "len(sys.modules['debugpy.server.eval'].VariableContainer._all)"
            result = session.request("evaluate", {"expression": expr})
            return int(result["result"])

        before = handle_count()
        children = session.request(
            "variables",
            {
                "variablesReference": parent["variablesReference"],
                "filter": "indexed",
                "start": 1000,
                "count": 1,
            },
        )["variables"]
        added = handle_count() - before
        session.request_continue()

        assert children == [
            some.dict.containing(
                {"name": "[1000]", "value": "[1000]", "variablesReference": some.dap.id}
            )
        ]
        assert added == 1


def test_set_variable_respects_scope(pyfile, target, run):
    """setVariable must change the variable in the requested scope.

    When the same name exists in both the local and global scope, changing it
    via the globals scope's variablesReference must update the global without
    touching the local of the same name, and vice versa. Port of upstream
    debugpy #1869.
    """

    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        x = "global_x"

        def func():
            x = "local_x"
            print(x)  # @bp
            backchannel.send(["local", x])

        func()
        backchannel.send(["global", x])

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        scopes_by_name = {
            s["name"].lower(): s["variablesReference"] for s in scopes
        }
        locals_ref = scopes_by_name["local"]
        globals_ref = scopes_by_name["global"]

        # Both scopes carry their own "x" with distinct values.
        local_vars = session.request(
            "variables", {"variablesReference": locals_ref}
        )["variables"]
        global_vars = session.request(
            "variables", {"variablesReference": globals_ref}
        )["variables"]
        assert some.dict.containing({"name": "x", "value": "'local_x'"}) in local_vars
        assert some.dict.containing({"name": "x", "value": "'global_x'"}) in global_vars

        # Changing the global "x" must not affect the local "x".
        set_global = session.request(
            "setVariable",
            {
                "variablesReference": globals_ref,
                "name": "x",
                "value": "'changed_global'",
            },
        )
        assert set_global == some.dict.containing({"value": "'changed_global'"})

        # Changing the local "x" must not affect the global "x".
        set_local = session.request(
            "setVariable",
            {
                "variablesReference": locals_ref,
                "name": "x",
                "value": "'changed_local'",
            },
        )
        assert set_local == some.dict.containing({"value": "'changed_local'"})

        session.request_continue()

        # The debuggee reports each value after the change, proving the scopes
        # were updated independently.
        assert backchannel.receive() == ["local", "changed_local"]
        assert backchannel.receive() == ["global", "changed_global"]


def test_set_variable_dict_item(pyfile, target, run):
    """setVariable must change a dict item, which is named by its key's repr.

    The name can't always be evaluated back into the key: it may be the repr
    of inf or of an enum member, or be truncated for a long key.
    """

    @pyfile
    def code_to_debug():
        import enum

        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        class Color(enum.Enum):
            RED = 1

        d = {"s": 1, 2: 2, float("inf"): 3, Color.RED: 4, "k" * 100: 5}
        print(d)  # @bp
        backchannel.send(list(d.values()))

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        d = session.get_variable("d", frame_id=stop.frame_id)
        items = [
            item
            for item in session.request(
                "variables", {"variablesReference": d["variablesReference"]}
            )["variables"]
            if item["name"] != "len()"
        ]
        assert len(items) == 5

        for i, item in enumerate(items):
            result = session.request(
                "setVariable",
                {
                    "variablesReference": d["variablesReference"],
                    "name": item["name"],
                    "value": str(10 + i),
                },
            )
            assert result == some.dict.containing({"value": str(10 + i)})

        session.request_continue()
        assert backchannel.receive() == [10, 11, 12, 13, 14]


def test_set_variable_dict_item_ambiguous_name(pyfile, target, run):
    """setVariable must not guess between dict items that are shown with the same name."""

    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        class Key:
            def __init__(self, n):
                self.n = n

            def __repr__(self):
                return "Key()"

        # the same repr, and reprs that only differ after the first 32 characters
        d = {Key(1): 1, Key(2): 2, "k" * 100 + "1": 3, "k" * 100 + "2": 4}
        print(d)  # @bp
        backchannel.send(list(d.values()))

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        d = session.get_variable("d", frame_id=stop.frame_id)
        names = [
            item["name"]
            for item in session.request(
                "variables", {"variablesReference": d["variablesReference"]}
            )["variables"]
            if item["name"] != "len()"
        ]
        assert len(names) == 4 and len(set(names)) == 2

        for name in names:
            with pytest.raises(MessageHandlingError, match="keys are shown as"):
                session.request(
                    "setVariable",
                    {
                        "variablesReference": d["variablesReference"],
                        "name": name,
                        "value": "10",
                    },
                )

        session.request_continue()
        assert backchannel.receive() == [1, 2, 3, 4]


@pytest.mark.parametrize(
    "backend, timeout, operation",
    [
        pytest.param(
            backend, "0.05", operation, id=f"{backend}-{operation}-configured",
        )
        for backend in _TRACING_BACKENDS
        for operation in ("property", "repr")
    ]
    + [
        pytest.param(
            _TRACING_BACKENDS[0], None, "repr", id="default-timeout-repr",
        ),
    ],
)
def test_variable_expansion_thread_locks(pyfile, target, run, backend, timeout, operation):
    @pyfile
    def code_to_debug():
        import debuggee
        import queue
        import sys
        import threading
        from debuggee import backchannel

        debuggee.setup()
        requests = queue.Queue()
        ready = threading.Event()
        blocking_enabled = False

        def worker():
            ready.set()
            while True:
                event = requests.get()
                if event is None:
                    return
                backchannel.send("processed")
                event.set()

        def enable_blocking():
            global blocking_enabled
            blocking_enabled = True

        def wait_for_worker():
            if not blocking_enabled:
                return False
            event = threading.Event()
            requests.put(event)
            return event.wait(10)

        class NeedsWorker:
            def __repr__(self):
                return str(wait_for_worker())

        class BlockingObject:
            def __dir__(self):
                return ["computed"]

            @property
            def computed(self):
                if sys.argv[1] == "property":
                    return wait_for_worker()
                return NeedsWorker()

        thread = threading.Thread(target=worker)
        thread.start()
        ready.wait()
        blocking_object = BlockingObject()
        print(blocking_object)  # @bp
        requests.put(None)
        thread.join()

    with debug.Session() as session:
        session.config.env["DEBUGPY_USE_SETTRACE"] = (
            "1" if backend == "settrace" else "0"
        )
        if timeout is not None:
            session.config.env["PYDEVD_UNBLOCK_THREADS_ON_VARIABLES_TIMEOUT"] = timeout
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug, args=[operation])):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop("breakpoint")
        value = session.request(
            "evaluate", {"frameId": stop.frame_id, "expression": "blocking_object"}
        )
        # Child-count discovery during evaluate must not consume the blocking probe.
        session.request(
            "evaluate", {"frameId": stop.frame_id, "expression": "enable_blocking()"}
        )
        children = session.request(
            "variables", {"variablesReference": value["variablesReference"]}
        )["variables"]
        computed = next(child for child in children if child["name"] == "computed")
        assert computed["value"] == "True"
        assert backchannel.receive() == "processed"
        session.request_continue()


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_nonlocal_variables(pyfile, target, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        def outer():
            explicit = 41
            implicit = "original"

            def inner():
                nonlocal explicit
                explicit += 1  # @bp
                backchannel.send([explicit, implicit])

            inner()
            backchannel.send([explicit, implicit])

        outer()

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop("breakpoint")
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        locals_ref = next(
            scope["variablesReference"]
            for scope in scopes
            if scope["name"].lower() == "local"
        )
        variables = session.request("variables", {"variablesReference": locals_ref})[
            "variables"
        ]
        values = {variable["name"]: variable["value"] for variable in variables}
        assert values["explicit"] == "41"
        assert values["implicit"] == "'original'"

        for name, old_value, new_value in (
            ("explicit", "41", "50"),
            ("implicit", "'original'", "'updated'"),
        ):
            assert session.request(
                "evaluate", {"frameId": stop.frame_id, "expression": name}
            )["result"] == old_value
            assert session.request(
                "setVariable",
                {"variablesReference": locals_ref, "name": name, "value": new_value},
            )["value"] == new_value
            assert session.request(
                "evaluate", {"frameId": stop.frame_id, "expression": name}
            )["result"] == new_value

        session.request_continue()
        assert backchannel.receive() == [51, "updated"]
        assert backchannel.receive() == [51, "updated"]


@pytest.mark.parametrize("frame_request", [False, True])
def test_evaluate_request_telemetry(pyfile, target, run, tracing_backend, frame_request):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        print("paused")  # @bp

    with debug.Session() as session:
        session.config["sendTelemetry"] = True
        session.ignore_unobserved.append(
            timeline.Event("output", some.dict.containing({"category": "telemetry"}))
        )
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop("breakpoint")
        arguments: dict[str, object] = {
            "expression": "__import__('time').sleep(0.25) or 42"
        }
        if frame_request:
            arguments["frameId"] = stop.frame_id
        assert session.request("evaluate", arguments)["result"] == "42"
        event = session.timeline.wait_until_realized(
            timeline.Event(
                "output",
                some.dict.containing(
                    {
                        "category": "telemetry",
                        "output": "request_handled",
                        "data": some.dict.containing({"command": "evaluate"}),
                    }
                ),
            )
        ).body
        assert event["data"]["elapsedMs"] >= 200
        session.request_continue()


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
@pytest.mark.parametrize("mode", [None, "insertion", "sorted"])
def test_dict_key_order(pyfile, target, run, tracing_backend, mode):
    @pyfile
    def code_to_debug():
        from collections import OrderedDict, defaultdict
        import debuggee

        debuggee.setup()

        comparisons = []

        class HostileKey:
            def __init__(self, label):
                self.label = label

            def __repr__(self):
                return f"HostileKey({self.label!r})"

            def __hash__(self):
                return hash(("HostileKey", self.label))

            def __lt__(self, other):
                comparisons.append(("lt", self.label))
                raise RuntimeError("unexpected __lt__")

            def __le__(self, other):
                comparisons.append(("le", self.label))
                raise RuntimeError("unexpected __le__")

            def __gt__(self, other):
                comparisons.append(("gt", self.label))
                raise RuntimeError("unexpected __gt__")

            def __ge__(self, other):
                comparisons.append(("ge", self.label))
                raise RuntimeError("unexpected __ge__")

            def __eq__(self, other):
                return self is other

        class HostileInt(int):
            def __lt__(self, other):
                comparisons.append(("int_lt", int(self)))
                raise RuntimeError("unexpected int subclass __lt__")

        basic = {"zeta": 1, "alpha": 2, "middle": 3}
        nested = {"outer_z": {"b": 20, "a": 10}, "outer_a": {10: "ten", 2: "two"}}
        ordered = OrderedDict([("z", 1), ("a", 2), ("m", 3)])
        factory_calls = [0]

        def make_default():
            factory_calls[0] += 1
            return -1

        dd = defaultdict(make_default, {"z": 1, "a": 2})
        mixed = {
            HostileKey("z"): "hz",
            "beta": "s_beta",
            10: "i_10",
            float("nan"): "f_nan",
            (1, "b"): "t_1_b",
            HostileInt(3): "hi_3",
            None: "none",
            2: "i_2",
            "alpha": "s_alpha",
            (1, 2): "t_1_2",
            HostileKey("a"): "ha",
        }
        comparisons.clear()
        print(basic, nested, ordered, dd, mixed)  # @bp

    with debug.Session() as session:
        if mode is not None:
            session.config["dictKeyOrder"] = mode
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop("breakpoint")
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        scope_vars = {
            v["name"]: v
            for v in session.request(
                "variables", {"variablesReference": scopes[0]["variablesReference"]}
            )["variables"]
        }

        def expand_var(name, *, extra=None):
            body = {"variablesReference": scope_vars[name]["variablesReference"]}
            if extra:
                body.update(extra)
            return session.request("variables", body)["variables"]

        basic_vars = expand_var("basic")
        expected_basic = (
            [("'alpha'", "2"), ("'middle'", "3"), ("'zeta'", "1"), ("len()", "3")]
            if mode == "sorted"
            else [("'zeta'", "1"), ("'alpha'", "2"), ("'middle'", "3"), ("len()", "3")]
        )
        assert [(v["name"], v["value"]) for v in basic_vars] == expected_basic

        # Expanding via evaluate (watch/hover) also respects dictKeyOrder.
        eval_basic = session.request(
            "evaluate", {"expression": "basic", "frameId": stop.frame_id}
        )
        eval_basic_vars = session.request(
            "variables", {"variablesReference": eval_basic["variablesReference"]}
        )["variables"]
        assert [(v["name"], v["value"]) for v in eval_basic_vars] == expected_basic

        # Verify every evaluateName resolves to the exact child value.
        for var in basic_vars:
            res = session.request(
                "evaluate",
                {"expression": var["evaluateName"], "frameId": stop.frame_id},
            )
            assert res["result"] == var["value"]

        if mode is None:
            # Exploratory unsupported DAP field 'sort' must not alter default order.
            unsorted_vars = expand_var("basic", extra={"sort": True})
            assert [(v["name"], v["value"]) for v in unsorted_vars] == expected_basic

        # Nested dicts, OrderedDict, and defaultdict also respect dictKeyOrder.
        nested_vars = expand_var("nested", extra={"filter": "indexed"})
        expected_outer = (
            ["'outer_a'", "'outer_z'"]
            if mode == "sorted"
            else ["'outer_z'", "'outer_a'"]
        )
        assert [v["name"] for v in nested_vars] == expected_outer
        for outer_var in nested_vars:
            inner_vars = session.request(
                "variables",
                {
                    "variablesReference": outer_var["variablesReference"],
                    "filter": "indexed",
                },
            )["variables"]
            if outer_var["name"] == "'outer_a'":
                assert [(v["name"], v["value"]) for v in inner_vars] == (
                    [("2", "'two'"), ("10", "'ten'")]
                    if mode == "sorted"
                    else [("10", "'ten'"), ("2", "'two'")]
                )
            else:
                assert [(v["name"], v["value"]) for v in inner_vars] == (
                    [("'a'", "10"), ("'b'", "20")]
                    if mode == "sorted"
                    else [("'b'", "20"), ("'a'", "10")]
                )
            for inner in inner_vars:
                res = session.request(
                    "evaluate",
                    {"expression": inner["evaluateName"], "frameId": stop.frame_id},
                )
                assert res["result"] == inner["value"]

        ordered_vars = expand_var("ordered", extra={"filter": "indexed"})
        assert [v["name"] for v in ordered_vars] == (
            ["'a'", "'m'", "'z'"] if mode == "sorted" else ["'z'", "'a'", "'m'"]
        )

        dd_vars = expand_var("dd", extra={"filter": "indexed"})
        assert [(v["name"], v["value"]) for v in dd_vars] == (
            [("'a'", "2"), ("'z'", "1")]
            if mode == "sorted"
            else [("'z'", "1"), ("'a'", "2")]
        )
        assert (
            session.request(
                "evaluate",
                {"expression": "factory_calls[0]", "frameId": stop.frame_id},
            )["result"]
            == "0"
        )

        # Mixed/non-orderable/hostile keys sort without invoking user comparisons.
        mixed_vars = expand_var("mixed", extra={"filter": "indexed"})
        if mode == "sorted":
            assert [v["value"] for v in mixed_vars] == [
                "'none'",
                "'i_2'",
                "'i_10'",
                "'f_nan'",
                "'s_alpha'",
                "'s_beta'",
                "'t_1_2'",
                "'t_1_b'",
                "'hi_3'",
                "'ha'",
                "'hz'",
            ]
        else:
            assert len(mixed_vars) == 11
            assert mixed_vars[0]["value"] == "'hz'"

        # Literal-keyed entries in mixed dict evaluate to their exact child values.
        for var in mixed_vars:
            if var["name"] in (
                "None",
                "2",
                "10",
                "'alpha'",
                "'beta'",
                "(1, 2)",
                "(1, 'b')",
            ):
                res = session.request(
                    "evaluate",
                    {"expression": var["evaluateName"], "frameId": stop.frame_id},
                )
                assert res["result"] == var["value"]

        assert (
            session.request(
                "evaluate", {"expression": "comparisons", "frameId": stop.frame_id}
            )["result"]
            == "[]"
        )

        session.request_continue()


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch]),
    indirect=["run", "tracing_backend"],
)
@pytest.mark.parametrize("grouped", [False, True])
def test_dict_key_order_paging(pyfile, target, run, tracing_backend, grouped):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        d = {
            "zeta": 7,
            "beta": 2,
            "epsilon": 5,
            "alpha": 1,
            "delta": 4,
            "gamma": 3,
            "eta": 6,
        }
        print(d)  # @bp

    with debug.Session() as session:
        session.config["dictKeyOrder"] = "sorted"
        if grouped:
            session.config["variablePresentation"] = {
                "special": "group",
                "function": "group",
                "protected": "inline",
            }
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop("breakpoint")
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        scope_vars = {
            v["name"]: v
            for v in session.request(
                "variables", {"variablesReference": scopes[0]["variablesReference"]}
            )["variables"]
        }
        ref = scope_vars["d"]["variablesReference"]

        expected_indexed = [
            ("'alpha'", "1", "d['alpha']"),
            ("'beta'", "2", "d['beta']"),
            ("'delta'", "4", "d['delta']"),
            ("'epsilon'", "5", "d['epsilon']"),
            ("'eta'", "6", "d['eta']"),
            ("'gamma'", "3", "d['gamma']"),
            ("'zeta'", "7", "d['zeta']"),
        ]

        # Paged filter="indexed" requests must concatenate to the exact sorted list.
        paged_indexed = []
        for start in (0, 2, 4, 6):
            page = session.request(
                "variables",
                {
                    "variablesReference": ref,
                    "filter": "indexed",
                    "start": start,
                    "count": 2,
                },
            )["variables"]
            paged_indexed.extend(
                (v["name"], v["value"], v["evaluateName"]) for v in page
            )
        assert paged_indexed == expected_indexed

        # Unfiltered paged requests must match the full unfiltered expansion.
        full_unfiltered = session.request("variables", {"variablesReference": ref})[
            "variables"
        ]
        expected_unfiltered = [
            (v["name"], v["value"], v.get("evaluateName")) for v in full_unfiltered
        ]

        paged_unfiltered = []
        start = 0
        while True:
            page = session.request(
                "variables",
                {"variablesReference": ref, "start": start, "count": 3},
            )["variables"]
            if not page:
                break
            paged_unfiltered.extend(
                (v["name"], v["value"], v.get("evaluateName")) for v in page
            )
            start += len(page)
        assert paged_unfiltered == expected_unfiltered

        # Every key's evaluateName resolves to its exact value.
        for _, expected_val, eval_name in paged_indexed:
            res = session.request(
                "evaluate", {"expression": eval_name, "frameId": stop.frame_id}
            )
            assert res["result"] == expected_val

        session.request_continue()


@pytest.mark.parametrize("run", [runners.attach_connect["api"]])
def test_dict_key_order_reattach_resets_to_insertion(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import time
        import debuggee
        import debugpy
        from debuggee import scratchpad

        debuggee.setup()
        data = {"zeta": 1, "alpha": 2, "middle": 3}
        debugpy.breakpoint()
        print(data)  # @first

        scratchpad["exit"] = False
        while not scratchpad["exit"]:
            time.sleep(0.1)
            debugpy.breakpoint()
            print(data)  # @second

    with debug.Session() as session1:
        session1.captured_output = set()
        session1.expected_exit_code = None
        session1.config["dictKeyOrder"] = "sorted"

        with run(session1, target(code_to_debug)):
            expected_adapter_sockets = session1.expected_adapter_sockets.copy()
            exit_code_unavailable = session1.exit_code_unavailable

        stop1 = session1.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "first")]
        )
        ref1 = session1.request(
            "evaluate", {"expression": "data", "frameId": stop1.frame_id}
        )["variablesReference"]
        vars1 = session1.request(
            "variables", {"variablesReference": ref1, "filter": "indexed"}
        )["variables"]
        assert [(v["name"], v["value"]) for v in vars1] == [
            ("'alpha'", "2"),
            ("'middle'", "3"),
            ("'zeta'", "1"),
        ]
        session1.disconnect()

    with debug.Session() as session2:
        session2.exit_code_unavailable = exit_code_unavailable
        session2.config.update(session1.config)
        del session2.config["dictKeyOrder"]
        session2.expected_adapter_sockets = expected_adapter_sockets
        if "connect" in session2.config:
            session2.connect_to_adapter(
                (session2.config["connect"]["host"], session2.config["connect"]["port"])
            )

        with session2.request_attach():
            pass

        stop2 = session2.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "second")]
        )
        ref2 = session2.request(
            "evaluate", {"expression": "data", "frameId": stop2.frame_id}
        )["variablesReference"]
        vars2 = session2.request(
            "variables", {"variablesReference": ref2, "filter": "indexed"}
        )["variables"]
        assert [(v["name"], v["value"]) for v in vars2] == [
            ("'zeta'", "1"),
            ("'alpha'", "2"),
            ("'middle'", "3"),
        ]
        session2.scratchpad["exit"] = True
        session2.request_continue()

    session1.wait_for_exit()


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
@pytest.mark.parametrize("enabled", [False, True])
def test_debug_console_breakpoints_opt_in_and_boundaries(
    pyfile, target, run, tracing_backend, enabled
):
    @pyfile
    def code_to_debug():
        import sys
        import debuggee
        import debugpy
        from debuggee import backchannel

        debuggee.setup()

        def helper(n):
            doubled = n * 2  # @inner_bp
            return doubled

        def programmatic():
            debugpy.breakpoint()
            return 99  # @prog_bp

        def exit_inside_eval():
            sys.exit(7)

        def caller():
            x = 21
            result = x + 1  # @outer_bp
            return result

        backchannel.send(caller())

    with debug.Session() as session:
        if enabled:
            session.config["debugConsoleBreakpoints"] = True
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["inner_bp", "outer_bp"])

        outer_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )

        # Non-REPL contexts stay untraced even when debugConsoleBreakpoints is enabled.
        for context in ("watch", "hover", "clipboard"):
            res = session.request(
                "evaluate",
                {
                    "expression": "helper(x)",
                    "frameId": outer_stop.frame_id,
                    "context": context,
                },
            )
            assert res["result"] == "42"

        if not enabled:
            # Default behavior: REPL evaluation also stays untraced.
            res = session.request(
                "evaluate",
                {
                    "expression": "helper(x)",
                    "frameId": outer_stop.frame_id,
                    "context": "repl",
                },
            )
            assert res["result"] == "42"
            session.request_continue()
            assert backchannel.receive() == 22
            return

        # Opted-in REPL evaluation stops at the breakpoint inside helper().
        eval_req = session.send_request(
            "evaluate",
            {
                "expression": "helper(x)",
                "frameId": outer_stop.frame_id,
                "context": "repl",
            },
        )
        inner_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "inner_bp")],
        )
        assert inner_stop.thread_id == outer_stop.thread_id
        # Inspect inner local variable while stopped inside the evaluated call.
        inner_n = session.request(
            "evaluate",
            {
                "expression": "n",
                "frameId": inner_stop.frame_id,
                "context": "watch",
            },
        )
        assert inner_n["result"] == "21"

        cont = session.request("continue", {"threadId": inner_stop.thread_id})
        assert cont == {"allThreadsContinued": True}

        eval_resp = eval_req.wait_for_response(freeze=False)
        assert eval_resp.body["result"] == "42"

        restored_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )
        assert restored_stop.thread_id == outer_stop.thread_id
        # Verify the evaluate response was delivered before the restored outer stop.
        with session.timeline.frozen():
            restored_stopped = session.timeline.all_occurrences_of(
                timeline.Event("stopped")
            )[-1]
            assert eval_resp.precedes(restored_stopped)

        # Programmatic debugpy.breakpoint() inside REPL evaluation also stops.
        prog_req = session.send_request(
            "evaluate",
            {
                "expression": "programmatic()",
                "frameId": restored_stop.frame_id,
                "context": "repl",
            },
        )
        prog_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "prog_bp")],
        )
        session.request("continue", {"threadId": prog_stop.thread_id})
        assert prog_req.wait_for_response(freeze=False).body["result"] == "99"
        restored_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )

        # sys.exit() inside a traced REPL evaluation returns SystemExit without
        # triggering an uncaught SystemExit stop.
        exit_resp = session.request(
            "evaluate",
            {
                "expression": "exit_inside_eval()",
                "frameId": restored_stop.frame_id,
                "context": "repl",
            },
        )
        assert exit_resp["type"] == "SystemExit"
        assert exit_resp["result"] == "SystemExit(7)"

        session.request_continue()
        assert backchannel.receive() == 22


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch]),
    indirect=["run", "tracing_backend"],
)
def test_debug_console_breakpoints_stepping(pyfile, target, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        def leaf(v):
            res = v + 10  # @leaf_line
            return res

        def helper(n):
            a = n * 2  # @step_bp
            b = leaf(a)  # @call_leaf
            return b + 1  # @helper_ret

        def caller():
            x = 5
            backchannel.send(x)  # @outer_bp

        caller()

    with debug.Session() as session:
        session.config["debugConsoleBreakpoints"] = True
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["outer_bp", "step_bp"])

        outer_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )

        eval_req = session.send_request(
            "evaluate",
            {
                "expression": "helper(x)",
                "frameId": outer_stop.frame_id,
                "context": "repl",
            },
        )
        stop1 = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "step_bp")],
        )

        # Step over to call_leaf.
        session.request("next", {"threadId": stop1.thread_id})
        stop2 = session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, "call_leaf")],
        )

        # Step into leaf().
        session.request("stepIn", {"threadId": stop2.thread_id})
        stop3 = session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, "leaf_line")],
        )

        # Step out of leaf() back to helper().
        session.request("stepOut", {"threadId": stop3.thread_id})
        stop4 = session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, "helper_ret")],
        )

        # Stepping out of helper() exits the evaluated expression cleanly and
        # restores the outer stop instead of stranding or advancing caller().
        session.request("stepOut", {"threadId": stop4.thread_id})
        assert eval_req.wait_for_response(freeze=False).body["result"] == "21"
        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )

        session.request_continue()
        assert backchannel.receive() == 5


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch]),
    indirect=["run", "tracing_backend"],
)
def test_debug_console_breakpoints_multithreaded_peer_preserved(
    pyfile, target, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import threading
        import time
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        started = threading.Event()
        stop_worker = threading.Event()
        ticks = [0]

        def worker():
            started.set()
            while not stop_worker.is_set():
                ticks[0] += 1
                time.sleep(0.005)

        def helper():
            a = 10  # @inner_bp
            b = a + 32  # @inner_step
            return b

        t = threading.Thread(target=worker, name="peer-worker")
        t.start()
        started.wait()
        while ticks[0] < 3:
            time.sleep(0.005)

        marker = "paused"  # @outer_bp
        stop_worker.set()
        t.join(5.0)
        backchannel.send(marker)

    with debug.Session() as session:
        session.config["debugConsoleBreakpoints"] = True
        session.config["steppingResumesAllThreads"] = True
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["outer_bp", "inner_bp"])

        outer_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )
        ticks_before = int(
            session.request(
                "evaluate",
                {
                    "expression": "ticks[0]",
                    "frameId": outer_stop.frame_id,
                    "context": "watch",
                },
            )["result"]
        )

        eval_req = session.send_request(
            "evaluate",
            {
                "expression": "helper()",
                "frameId": outer_stop.frame_id,
                "context": "repl",
            },
        )
        inner_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "inner_bp")],
            all_threads_stopped=True,
        )

        # Stepping inside the inner stop must NOT release the parked peer thread,
        # even when steppingResumesAllThreads is True.
        session.request("next", {"threadId": inner_stop.thread_id})
        step_stop = session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, "inner_step")],
            all_threads_stopped=True,
        )

        # Continuing the inner stop must report allThreadsContinued=False while
        # the peer thread remains parked at the outer stop.
        cont = session.request("continue", {"threadId": step_stop.thread_id})
        assert cont == {"allThreadsContinued": False}

        assert eval_req.wait_for_response(freeze=False).body["result"] == "42"
        restored_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
            all_threads_stopped=True,
        )

        ticks_after = int(
            session.request(
                "evaluate",
                {
                    "expression": "ticks[0]",
                    "frameId": restored_stop.frame_id,
                    "context": "watch",
                },
            )["result"]
        )
        # Allow at most 1 tick if the worker was between line events when S0 parked it,
        # never unbounded background advancement across inner step + continue.
        assert ticks_after - ticks_before <= 1

        session.request_continue()
        assert backchannel.receive() == "paused"


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_debug_console_breakpoints_nested_exception_and_disconnect(
    pyfile, target, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        def inner_fn(v):
            out = v * 3  # @inner_bp
            return out

        def outer_fn(v):
            out = v + 1  # @mid_bp
            return out

        def boom():
            try:
                raise ValueError("eval-boom")  # @boom_line
            except ValueError:
                return "caught"

        def uncaught_boom():
            raise ValueError("eval-uncaught")

        def main():
            x = 10
            print(x)  # @outer_bp
            backchannel.send("continued")

        main()

    with debug.Session() as session:
        session.config["debugConsoleBreakpoints"] = True
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["outer_bp", "mid_bp", "inner_bp"])

        outer_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )

        # Nested recursive REPL evaluation: S0 -> S1 (mid_bp) -> S2 (inner_bp).
        eval1_req = session.send_request(
            "evaluate",
            {
                "expression": "outer_fn(x)",
                "frameId": outer_stop.frame_id,
                "context": "repl",
            },
        )
        mid_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "mid_bp")],
        )

        eval2_req = session.send_request(
            "evaluate",
            {
                "expression": "inner_fn(v)",
                "frameId": mid_stop.frame_id,
                "context": "repl",
            },
        )
        inner_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "inner_bp")],
        )

        session.request("continue", {"threadId": inner_stop.thread_id})
        assert eval2_req.wait_for_response(freeze=False).body["result"] == "30"
        restored_mid = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "mid_bp")],
        )

        session.request("continue", {"threadId": restored_mid.thread_id})
        assert eval1_req.wait_for_response(freeze=False).body["result"] == "11"
        restored_outer = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )

        # Raised exception breakpoint during REPL evaluation stops, then restores S0.
        session.request("setExceptionBreakpoints", {"filters": ["raised"]})
        boom_req = session.send_request(
            "evaluate",
            {
                "expression": "boom()",
                "frameId": restored_outer.frame_id,
                "context": "repl",
            },
        )
        exc_stop = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, "boom_line")],
        )
        session.request("continue", {"threadId": exc_stop.thread_id})
        assert boom_req.wait_for_response(freeze=False).body["result"] == "'caught'"
        restored_outer2 = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )

        # Uncaught exception inside REPL evaluation is caught by the evaluator
        # and returned as a ValueError result without triggering an uncaught stop.
        session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})
        uncaught_resp = session.request(
            "evaluate",
            {
                "expression": "uncaught_boom()",
                "frameId": restored_outer2.frame_id,
                "context": "repl",
            },
        )
        assert uncaught_resp["type"] == "ValueError"
        assert "eval-uncaught" in uncaught_resp["result"]
        session.request("setExceptionBreakpoints", {"filters": []})

        # Disconnect while paused at an inner evaluation stop must release both
        # inner and outer stops cleanly (terminate on launch, continue on attach).
        disconnect_eval = session.send_request(
            "evaluate",
            {
                "expression": "outer_fn(x)",
                "frameId": restored_outer2.frame_id,
                "context": "repl",
            },
        )
        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "mid_bp")],
        )
        if run is runners.launch:
            session.expected_exit_code = some.int
        session.disconnect()
        session.timeline.wait_until_realized(
            timeline.Response(disconnect_eval, some.object), freeze=False
        )
        if run is not runners.launch:
            assert backchannel.receive() == "continued"


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch]),
    indirect=["run", "tracing_backend"],
)
def test_debug_console_breakpoints_formatting_isolated_and_outer_mutation_visible(
    pyfile, target, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        class Box:
            def __init__(self, value):
                self.value = value

            def __repr__(self):
                text = f"Box({self.value})"  # @repr_bp
                return text

        def make_box(state):
            state["count"] += 1  # @inner_bp
            return Box(state["count"])

        def caller():
            state = {"count": 10}
            x = 1
            print(state, x)  # @outer_bp
            backchannel.send([state["count"], x])

        caller()

    with debug.Session() as session:
        session.config["debugConsoleBreakpoints"] = True
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(
                code_to_debug, ["outer_bp", "inner_bp", "repr_bp"]
            )

        outer_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )
        # Prime outer scope inspection before running the traced evaluation.
        outer_scopes = session.request(
            "scopes", {"frameId": outer_stop.frame_id}
        )["scopes"]
        outer_locals_ref = next(
            s["variablesReference"]
            for s in outer_scopes
            if s["name"].lower() == "local"
        )

        # Expression `make_box(state)` hits inner_bp, returns Box(11), and formats
        # Box.__repr__ WITHOUT hitting repr_bp.
        eval_req = session.send_request(
            "evaluate",
            {
                "expression": "make_box(state)",
                "frameId": outer_stop.frame_id,
                "context": "repl",
            },
        )
        inner_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "inner_bp")],
        )
        session.request("continue", {"threadId": inner_stop.thread_id})

        # Must return directly without stopping at repr_bp!
        eval_body = eval_req.wait_for_response(freeze=False).body
        assert eval_body["result"] == "Box(11)"
        assert eval_body["variablesReference"] > 0

        restored_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )
        # Returned variablesReference remains valid on the restored outer stop.
        box_children = session.request(
            "variables", {"variablesReference": eval_body["variablesReference"]}
        )["variables"]
        assert some.dict.containing({"name": "value", "value": "11"}) in box_children

        # Multi-line exec-mode REPL statement also hits inner_bp and mutates outer
        # local `x` without leaving stale cached scope snapshots.
        mutate_req = session.send_request(
            "evaluate",
            {
                "expression": "x = 99\nmake_box(state)",
                "frameId": restored_stop.frame_id,
                "context": "repl",
            },
        )
        inner_stop2 = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "inner_bp")],
        )
        session.request("continue", {"threadId": inner_stop2.thread_id})
        assert mutate_req.wait_for_response(freeze=False).body["result"] == "None"
        restored_stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "outer_bp")],
        )

        # Outer frame locals reflect the live mutation (no stale cached snapshot).
        outer_vars = session.request(
            "variables", {"variablesReference": outer_locals_ref}
        )["variables"]
        assert some.dict.containing({"name": "x", "value": "99"}) in outer_vars
        assert (
            session.request(
                "evaluate",
                {
                    "expression": "x",
                    "frameId": restored_stop.frame_id,
                    "context": "watch",
                },
            )["result"]
            == "99"
        )

        session.request_continue()
        assert backchannel.receive() == [12, 99]


@pytest.mark.parametrize("run", [runners.attach_connect["api"]])
def test_debug_console_breakpoints_reattach_resets_to_false(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import time
        import debuggee
        import debugpy
        from debuggee import scratchpad

        debuggee.setup()

        def helper():
            val = 77  # @inner_bp
            return val

        debugpy.breakpoint()
        print(helper)  # @first

        scratchpad["exit"] = False
        while not scratchpad["exit"]:
            time.sleep(0.1)
            debugpy.breakpoint()
            print(helper)  # @second

    with debug.Session() as session1:
        session1.captured_output = set()
        session1.expected_exit_code = None
        session1.config["debugConsoleBreakpoints"] = True

        with run(session1, target(code_to_debug)):
            session1.set_breakpoints(code_to_debug, ["inner_bp"])
            expected_adapter_sockets = session1.expected_adapter_sockets.copy()
            exit_code_unavailable = session1.exit_code_unavailable

        stop1 = session1.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "first")]
        )
        eval1 = session1.send_request(
            "evaluate",
            {
                "expression": "helper()",
                "frameId": stop1.frame_id,
                "context": "repl",
            },
        )
        inner1 = session1.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, "inner_bp")],
        )
        session1.request("continue", {"threadId": inner1.thread_id})
        assert eval1.wait_for_response(freeze=False).body["result"] == "77"
        session1.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "first")]
        )
        session1.disconnect()

    with debug.Session() as session2:
        session2.exit_code_unavailable = exit_code_unavailable
        session2.config.update(session1.config)
        del session2.config["debugConsoleBreakpoints"]
        session2.expected_adapter_sockets = expected_adapter_sockets
        if "connect" in session2.config:
            session2.connect_to_adapter(
                (session2.config["connect"]["host"], session2.config["connect"]["port"])
            )

        with session2.request_attach():
            session2.set_breakpoints(code_to_debug, ["inner_bp"])

        stop2 = session2.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "second")]
        )
        # Reattached session defaults to False, so helper() must not stop at inner_bp.
        assert (
            session2.request(
                "evaluate",
                {
                    "expression": "helper()",
                    "frameId": stop2.frame_id,
                    "context": "repl",
                },
            )["result"]
            == "77"
        )
        session2.scratchpad["exit"] = True
        session2.request_continue()

    session1.wait_for_exit()


@pytest.mark.parametrize("run", [runners.launch])
def test_debug_console_breakpoints_invalid_option(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

    with debug.Session() as session:
        session.expected_exit_code = None
        session.config["debugConsoleBreakpoints"] = "yes"
        with pytest.raises(MessageHandlingError, match="debugConsoleBreakpoints"):
            with run(session, target(code_to_debug)):
                pass


@pytest.mark.parametrize(
    "var_presentation,expect_len,expect_address",
    [
        (None, True, True),
        ({"showLength": False}, False, True),
        ({"showObjectAddress": False}, True, False),
        (
            {
                "all": "hide",
                "protected": "inline",
                "showLength": False,
                "showObjectAddress": False,
            },
            False,
            False,
        ),
        (
            {
                "special": "group",
                "function": "group",
                "showLength": False,
                "showObjectAddress": False,
            },
            False,
            False,
        ),
        (
            {"special": "hide", "function": "group", "showLength": False},
            False,
            True,
        ),
    ],
)
def test_variable_presentation_length_and_address(
    pyfile, target, run, var_presentation, expect_len, expect_address
):
    @pyfile
    def code_to_debug():
        from enum import IntEnum

        import debuggee

        debuggee.setup()

        class Plain:
            def __init__(self):
                self.value = 1

        class CustomRepr:
            def __repr__(self):
                return "<CustomRepr object at 0x12345678>"

        class SizedBox:
            def __init__(self):
                self.label = "box"

            def __len__(self):
                return 2

            def describe(self):
                return self.label

        class EmptyBox:
            def __len__(self):
                return 0

            def label(self):
                return "empty"

        class SizedOnly:
            def __len__(self):
                return 2

        class Number(IntEnum):
            ONE = 1

        items = [10, 20]
        empty = []
        zero = EmptyBox()
        mapping = {"one": 1, 2: "two"}
        plain = Plain()
        custom = CustomRepr()
        box = SizedBox()
        sized = SizedOnly()
        bundle = [plain, custom]
        one = Number.ONE
        print(items, empty, zero, mapping, plain, custom, box, bundle, one)  # @bp
        print(sized)

    address_re = re.compile(r" at 0x[0-9a-fA-F]+>")

    with debug.Session() as session:
        if var_presentation is not None:
            session.config["variablePresentation"] = var_presentation
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop("breakpoint")
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        locals_ref = scopes[0]["variablesReference"]
        variables = {
            v["name"]: v
            for v in session.request("variables", {"variablesReference": locals_ref})[
                "variables"
            ]
        }

        def child_names(var):
            return [
                c["name"]
                for c in session.request(
                    "variables", {"variablesReference": var["variablesReference"]}
                )["variables"]
            ]

        # Synthetic len() visibility on list, dict, and custom sized object
        # without losing indexed elements, mapping entries, or attributes.
        items_children = child_names(variables["items"])
        assert "[0]" in items_children and "[1]" in items_children
        assert ("len()" in items_children) is expect_len
        assert variables["items"]["indexedVariables"] == 2

        if expect_len:
            assert child_names(variables["sized"]) == ["len()"]
        else:
            empty = variables["empty"]
            groups = [
                f"{kind} variables"
                for kind in ("special", "function")
                if var_presentation.get(kind) == "group"
            ]
            if groups:
                assert empty["variablesReference"] > 0
                assert empty["indexedVariables"] == 0
                assert empty["namedVariables"] == len(groups)
                assert child_names(empty) == groups

                box = variables["box"]
                named_page = session.request(
                    "variables",
                    {
                        "variablesReference": box["variablesReference"],
                        "filter": "named",
                        "start": 0,
                        "count": box["namedVariables"],
                    },
                )["variables"]
                assert box["namedVariables"] == len(groups) + 1
                assert [child["name"] for child in named_page] == [*groups, "label"]
            else:
                assert empty["variablesReference"] == 0
                assert variables["sized"]["variablesReference"] == 0

            if var_presentation.get("function") == "group":
                zero = variables["zero"]
                assert zero["variablesReference"] > 0
                assert zero["indexedVariables"] == 0
                assert zero["namedVariables"] == len(groups)
                assert child_names(zero) == groups

        assert variables["one"]["variablesReference"] == 0

        mapping_children = child_names(variables["mapping"])
        assert "'one'" in mapping_children and "2" in mapping_children
        assert ("len()" in mapping_children) is expect_len
        assert variables["mapping"]["indexedVariables"] == 2

        box_children = child_names(variables["box"])
        assert "label" in box_children
        assert ("len()" in box_children) is expect_len
        assert variables["box"]["indexedVariables"] == 0

        # Default object address visibility in variables, nested containers, and evaluate.
        plain_value = variables["plain"]["value"]
        assert bool(address_re.search(plain_value)) is expect_address
        if not expect_address:
            assert plain_value.endswith(".Plain object>")

        eval_plain = session.request(
            "evaluate", {"expression": "plain", "frameId": stop.frame_id}
        )["result"]
        assert bool(address_re.search(eval_plain)) is expect_address

        # User-defined __repr__ must never be rewritten.
        assert variables["custom"]["value"] == "<CustomRepr object at 0x12345678>"
        eval_custom = session.request(
            "evaluate", {"expression": "custom", "frameId": stop.frame_id}
        )["result"]
        assert eval_custom == "<CustomRepr object at 0x12345678>"

        bundle_value = variables["bundle"]["value"]
        assert "<CustomRepr object at 0x12345678>" in bundle_value
        if not expect_address:
            assert plain_value in bundle_value

        session.request_continue()


@pytest.mark.parametrize("run", [runners.attach_connect["api"]])
def test_reattach_preserves_configured_variable_presentation(
    pyfile, target, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        def inspect_data(data):
            print(data)  # @inspect

        debuggee.setup()
        data = [object()]
        for phase in ("first", "second"):
            assert backchannel.receive() == phase
            inspect_data(data)

    def check_presentation(session, *, show_length):
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "inspect")]
        )
        value = session.request(
            "evaluate", {"expression": "data", "frameId": stop.frame_id}
        )
        assert value["result"] == "[<object object>]"
        children = session.request(
            "variables", {"variablesReference": value["variablesReference"]}
        )["variables"]
        names = {child["name"] for child in children}
        assert {"[0]", "special variables", "function variables"} <= names
        assert ("len()" in names) is show_length

    startup_config = {
        "variablePresentation": {
            "special": "group",
            "showLength": False,
            "showObjectAddress": False,
        }
    }

    with debug.Session() as first, debug.Session() as second:
        first.captured_output = set()
        first.expected_exit_code = None
        first.config["variablePresentation"] = {"showLength": True}
        # Release each fresh call only after its DAP source breakpoint is set
        # and the attach is configured, without relying on an API breakpoint.
        backchannel = first.open_backchannel()
        with run(
            first, target(code_to_debug), wait=False, startup_config=startup_config
        ):
            expected_adapter_sockets = first.expected_adapter_sockets.copy()
            first.set_breakpoints(code_to_debug, ["inspect"])
        backchannel.send("first")
        check_presentation(first, show_length=True)
        first.disconnect()

        second.exit_code_unavailable = first.exit_code_unavailable
        second.config.update(first.config)
        del second.config["variablePresentation"]
        second.expected_adapter_sockets = expected_adapter_sockets
        connect = second.config["connect"]
        second.connect_to_adapter((connect["host"], connect["port"]))
        with second.request_attach():
            second.set_breakpoints(code_to_debug, ["inspect"])
        backchannel.send("second")
        check_presentation(second, show_length=False)
        second.request_continue()

        first.wait_for_exit()


@pytest.mark.parametrize("run", [runners.launch])
@pytest.mark.parametrize(
    "bad_presentation,expected_match",
    [
        ("hide", "variablePresentation"),
        ({"showLength": "false"}, "variablePresentation.showLength"),
        ({"showObjectAddress": 0}, "variablePresentation.showObjectAddress"),
    ],
)
def test_variable_presentation_invalid_option(
    pyfile, target, run, bad_presentation, expected_match
):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

    with debug.Session() as session:
        session.expected_exit_code = None
        session.config["variablePresentation"] = bad_presentation
        with pytest.raises(MessageHandlingError, match=expected_match):
            with run(session, target(code_to_debug)):
                pass
