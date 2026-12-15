# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

# Multiple statements on one line are intentional debugger fixtures.
# ruff: noqa: E702

import sys
import sysconfig

import pytest

from debugpy.common import messaging
from tests import debug, timeline
from tests.debug import runners, targets


def _frame(session, stop):
    return session.request("stackTrace", {"threadId": stop.thread_id})["stackFrames"][0]


@pytest.mark.parametrize("command", ["stepIn", "next"])
def test_instruction_steps_on_same_line(pyfile, run, target, command, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee
        debuggee.setup()
        first = 1; second = first + 2  # @start
        final = second  # @after
        assert final == 3

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["start"])
        stop = session.wait_for_stop("breakpoint")
        before = _frame(session, stop)
        session.set_breakpoints(code_to_debug, [])
        session.request(command, {"threadId": stop.thread_id, "granularity": "instruction"})
        step = session.wait_for_stop("step")
        after = _frame(session, step)
        assert after["line"] == before["line"]
        if sys.version_info >= (3, 11):
            for _ in range(3):
                if after["column"] != before["column"]:
                    break
                session.request(command, {"threadId": step.thread_id, "granularity": "instruction"})
                step = session.wait_for_stop("step")
                after = _frame(session, step)
                assert after["line"] == before["line"]
            assert after["column"] != before["column"]
        session.request_continue()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_distinct_column_breakpoints(pyfile, run, target, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee
        debuggee.setup()
        first = 1; second = first + 2  # @columns
        assert second == 3

    text = code_to_debug.read_text(encoding="utf-8")
    line = next(i for i, value in enumerate(text.splitlines(), 1) if "# @columns" in value)
    source_line = text.splitlines()[line - 1]
    columns = [source_line.index("1") + 1, source_line.index("first +") + 1]
    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            response = session.request(
                "setBreakpoints",
                {"source": {"path": str(code_to_debug)}, "breakpoints": [
                    {"line": line, "column": column} for column in columns
                ]},
            )["breakpoints"]
            assert all(bp["verified"] for bp in response)
            assert [bp["column"] for bp in response] == columns
        first = session.wait_for_stop("breakpoint")
        assert _frame(session, first)["column"] == columns[0]
        session.request_continue()
        second = session.wait_for_stop("breakpoint")
        assert _frame(session, second)["column"] == columns[1]
        session.request_continue()


@pytest.mark.parametrize("start_at_one", [True, False])
def test_breakpoint_locations(tmpdir, tracing_backend, start_at_one):
    program = tmpdir / "locations.py"
    first_line = 'first = "\U0001f680"; second = 2'
    program.write_text(
        f"{first_line}\n# comment\n\ndef finish():\n    print(second)\nfinish()\n",
        "utf-8",
    )
    comment_only = tmpdir / "comment_only.py"
    comment_only.write_text("# comment\n", "utf-8")
    base = int(start_at_one)
    column, value_column = (
        len(first_line[: first_line.index(token)].encode("utf-16-le")) // 2 + base
        for token in ("second", "2")
    )

    with debug.Session() as session:
        session.capabilities.update(
            linesStartAt1=start_at_one, columnsStartAt1=start_at_one
        )
        session.config.update({"justMyCode": False, "subProcess": False})

        def locations(path=program, **bounds):
            return session.request(
                "breakpointLocations", {"source": {"path": str(path)}, **bounds}
            )["breakpoints"]

        with runners.launch(session, targets.Program(program)):
            assert (
                session.initialize_response["supportsBreakpointLocationsRequest"]
                is True
            )
            (bp,) = session.set_breakpoints(str(program), [base + 4])
            assert bp["verified"]

            mixed = locations(line=base, endLine=base + 4)
            starts = [(loc["line"], loc.get("column", base)) for loc in mixed]
            assert starts == sorted(set(starts))
            assert {line for line, _ in starts} == {base, base + 3, base + 4}
            assert locations(line=base + 1, endLine=base + 2) == []
            assert locations(comment_only, line=base) == []
            if sys.version_info >= (3, 11):
                assert locations(line=base, column=column, endColumn=column) == [
                    {"line": base, "column": column}
                ]
                assert locations(line=base, column=column + 1) == [
                    {"line": base, "column": value_column}
                ]
            else:
                assert mixed == [{"line": base}, {"line": base + 3}, {"line": base + 4}]
                assert locations(line=base, column=base + 1) == []
            with pytest.raises(messaging.MessageHandlingError, match="columns must be"):
                locations(line=base, column=base - 1)
            with pytest.raises(messaging.MessageHandlingError, match="Cannot analyze"):
                locations(tmpdir / "missing.py", line=base)

        stop = session.wait_for_stop()
        assert stop.body["reason"] == "breakpoint"
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        session.request_continue()


@pytest.mark.parametrize(
    ("lines_at_one", "columns_at_one"),
    [(False, False), (True, False), (False, True)],
    ids=["zero-based", "zero-based-columns", "zero-based-lines"],
)
def test_breakpoint_locations_round_trip(
    tmpdir, tracing_backend, lines_at_one, columns_at_one
):
    program = tmpdir / "locations.py"
    program.write("value = 1\nprint(value)\n")
    line = int(lines_at_one)
    column = int(columns_at_one)
    source = {"path": str(program)}

    with debug.Session() as session:
        session.capabilities.update(
            linesStartAt1=lines_at_one, columnsStartAt1=columns_at_one
        )
        session.config.update({"justMyCode": False, "subProcess": False})
        with runners.launch(session, targets.Program(program)):
            (location,) = session.request(
                "breakpointLocations",
                {"source": source, "line": line, "column": column, "endColumn": column},
            )["breakpoints"]
            if sys.version_info >= (3, 11):
                assert location == {"line": line, "column": column}
            else:
                assert location == {"line": line}
            (bp,) = session.request(
                "setBreakpoints", {"source": source, "breakpoints": [location]}
            )["breakpoints"]
            assert bp["verified"]
            assert bp["line"] == line
            if "column" in location:
                assert (bp["column"], bp["endColumn"]) == (
                    column,
                    column + len("value"),
                )
            else:
                assert "column" not in bp

        outcome = session.timeline.wait_for_next(
            timeline.Event("stopped") | timeline.Event("terminated"),
            freeze=False,
            observe=False,
        )
        assert outcome.event == "stopped", "Verified breakpoint was missed"
        stop = session.wait_for_stop()
        assert stop.body["reason"] == "breakpoint"
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        session.request_continue()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_column_breakpoint_without_setup(tmpdir, tracing_backend):
    program = tmpdir / "columns.py"
    cell = "first = 1; second = first + 2"
    column = cell.index("first +") + 1
    program.write(cell + "\nprint(second)\n")
    with debug.Session() as session:
        session.config.update({"justMyCode": False, "subProcess": False})
        with runners.launch(session, targets.Program(program)):
            (bp,) = session.request(
                "setBreakpoints",
                {
                    "source": {"path": str(program)},
                    "breakpoints": [{"line": 1, "column": column}],
                },
            )["breakpoints"]
            assert bp["verified"]
        outcome = session.timeline.wait_for_next(
            timeline.Event("stopped") | timeline.Event("terminated"),
            freeze=False,
            observe=False,
        )
        assert outcome.event == "stopped", "Verified column breakpoint was missed"
        stop = session.wait_for_stop("breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        frame = _frame(session, stop)
        assert (frame["line"], frame["column"]) == (1, column)
        for expression, expected in (("first", "1"), ("'second' in locals()", "False")):
            assert session.request(
                "evaluate", {"frameId": stop.frame_id, "expression": expression}
            )["result"] == expected
        session.request_continue()
        session.wait_for_exit()
        assert session.captured_stdout().splitlines() == [b"3"]


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_column_breakpoint_added_to_active_thread(pyfile, tracing_backend):
    @pyfile
    def code_to_debug():
        import threading

        import debuggee
        from debuggee import backchannel

        def work():
            backchannel.send("ready")
            assert backchannel.receive() == "run"
            first = 1; second = first + 2  # @column
            assert second == 3

        debuggee.setup()
        thread = threading.Thread(target=work)
        thread.start()
        thread.join()

    lines = code_to_debug.read_text(encoding="utf-8").splitlines()
    line = code_to_debug.lines["column"]
    column = lines[line - 1].index("first +") + 1
    with debug.Session() as session:
        session.config.update({"justMyCode": False, "subProcess": False})
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(code_to_debug)):
            pass
        assert backchannel.receive() == "ready"
        (bp,) = session.request(
            "setBreakpoints",
            {
                "source": {"path": str(code_to_debug)},
                "breakpoints": [{"line": line, "column": column}],
            },
        )["breakpoints"]
        assert bp["verified"]
        backchannel.send("run")
        outcome = session.timeline.wait_for_next(
            timeline.Event("stopped") | timeline.Event("terminated"),
            freeze=False,
            observe=False,
        )
        assert outcome.event == "stopped", "Late column breakpoint was missed"
        stop = session.wait_for_stop("breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        frame = _frame(session, stop)
        assert (frame["line"], frame["column"]) == (line, column)
        for expression, expected in (("first", "1"), ("'second' in locals()", "False")):
            assert session.request(
                "evaluate", {"frameId": stop.frame_id, "expression": expression}
            )["result"] == expected
        session.request_continue()


@pytest.mark.skipif(
    not sysconfig.get_config_var("Py_GIL_DISABLED")
    or sys.version_info[:2] not in {(3, 14), (3, 15)}
    or sys.version_info[:3] < (3, 14, 8)
    or sys.platform not in {"win32", "linux", "darwin"}
    or sys.flags.gil == 1,
    reason="Requires supported free-threaded CPython",
)
def test_monitoring_rebinds_column_in_same_active_frame(pyfile):
    @pyfile
    def code_to_debug():
        import sys
        import threading
        from sys import monitoring

        import debuggee
        from debuggee import backchannel

        waiting = threading.Event()
        release = threading.Event()

        def hot(value):
            return value + 1

        def work():
            for i in range(4):
                # fmt: off
                waiting.set(); release.wait(); hot(i); first = i; second = first + 2  # @column
                # fmt: on
                release.clear()
                backchannel.send(second)

        def report():
            assert not sys._is_gil_enabled()
            tool = monitoring.DEBUGGER_ID
            assert monitoring.get_tool(tool) == "debugpy"
            lines = monitoring.events.LINE
            instructions = monitoring.events.INSTRUCTION
            backchannel.send(
                [
                    bool(monitoring.get_events(tool) & lines),
                    bool(
                        monitoring.get_local_events(tool, work.__code__) & instructions
                    ),
                    bool(monitoring.get_local_events(tool, hot.__code__) & lines),
                ]
            )

        debuggee.setup()
        thread = threading.Thread(target=work)
        thread.start()
        for _ in range(4):
            assert waiting.wait(30)
            waiting.clear()
            backchannel.send("waiting")
            assert backchannel.receive() == "report"
            report()
            assert backchannel.receive() == "run"
            release.set()
        thread.join()

    line = code_to_debug.lines["column"]
    text = code_to_debug.read_text(encoding="utf-8").splitlines()[line - 1]
    first_column = text.index("first = i") + len("first = ") + 1
    second_column = text.index("first + 2") + 1

    with debug.Session() as session:
        session.config.update({"justMyCode": False, "subProcess": False})
        session.spawn_debuggee.env["DEBUGPY_USE_SETTRACE"] = "0"
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(code_to_debug)):
            pass

        for i, column in enumerate([first_column, None, second_column, None]):
            assert backchannel.receive() == "waiting"
            breakpoints = session.request(
                "setBreakpoints",
                {
                    "source": {"path": str(code_to_debug)},
                    "breakpoints": []
                    if column is None
                    else [{"line": line, "column": column}],
                },
            )["breakpoints"]
            backchannel.send("report")
            assert backchannel.receive() == [False, column is not None, False]
            backchannel.send("run")
            if column is not None:
                (bp,) = breakpoints
                assert bp["verified"]
                stop = session.wait_for_stop("breakpoint")
                assert stop.body["hitBreakpointIds"] == [bp["id"]]
                frame = _frame(session, stop)
                assert (frame["line"], frame["column"]) == (line, bp["column"])
                session.request_continue()
            assert backchannel.receive() == i + 2

        session.wait_for_exit()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_column_breakpoint_hits_each_finally_copy(pyfile, run, target):
    @pyfile
    def code_to_debug():
        import debuggee
        debuggee.setup()

        def finish(raise_error):
            try:
                if raise_error:
                    raise RuntimeError
            finally:
                marker = 2  # @finally
                assert marker == 2

        finish(False)
        try:
            finish(True)
        except RuntimeError:
            pass

    lines = code_to_debug.read_text(encoding="utf-8").splitlines()
    line = next(i for i, value in enumerate(lines, 1) if "# @finally" in value)
    column = lines[line - 1].index("2") + 1
    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            (response,) = session.request(
                "setBreakpoints",
                {
                    "source": {"path": str(code_to_debug)},
                    "breakpoints": [{"line": line, "column": column}],
                },
            )["breakpoints"]
            assert response["verified"]
        for expected in ("False", "True"):
            stop = session.wait_for_stop("breakpoint")
            assert _frame(session, stop)["column"] == column
            assert session.request(
                "evaluate",
                {
                    "frameId": stop.frame_id,
                    "expression": "raise_error",
                    "context": "watch",
                },
            )["result"] == expected
            session.request_continue()


@pytest.mark.parametrize("command", ["stepIn", "next"])
@pytest.mark.parametrize("granularity", ["line", "statement"])
def test_line_equivalent_steps(pyfile, run, target, command, granularity):
    @pyfile
    def code_to_debug():
        import debuggee
        debuggee.setup()
        first = 1; second = first + 2  # @start
        assert second == 3  # @after

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["start"])
        stop = session.wait_for_stop("breakpoint")
        before = _frame(session, stop)
        session.set_breakpoints(code_to_debug, [])
        session.request(command, {"threadId": stop.thread_id, "granularity": granularity})
        step = session.wait_for_stop("step")
        assert _frame(session, step)["line"] == before["line"] + 1
        session.request_continue()


@pytest.mark.parametrize("granularity", ["line", "statement", "instruction"])
def test_step_out_granularity(pyfile, run, target, granularity):
    @pyfile
    def code_to_debug():
        import debuggee
        debuggee.setup()

        def inner():
            return 7  # @inner

        result = inner(); checkpoint = result  # @caller
        assert checkpoint == 7  # @after

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["inner"])
        stop = session.wait_for_stop("breakpoint")
        caller = session.request("stackTrace", {"threadId": stop.thread_id})["stackFrames"][1]
        session.set_breakpoints(code_to_debug, [])
        session.request("stepOut", {"threadId": stop.thread_id, "granularity": granularity})
        step = session.wait_for_stop("step")
        frame = _frame(session, step)
        assert frame["line"] == caller["line"] + (granularity != "instruction")
        session.request_continue()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_column_predicates_and_logpoint(pyfile, run, target):
    @pyfile
    def code_to_debug():
        import debuggee
        debuggee.setup()
        for index in range(3):
            first = index; second = first + 2  # @columns
        assert second == 4

    lines = code_to_debug.read_text(encoding="utf-8").splitlines()
    line = next(i for i, value in enumerate(lines, 1) if "# @columns" in value)
    column = lines[line - 1].index("first +") + 1
    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request("setBreakpoints", {
                "source": {"path": str(code_to_debug)},
                "breakpoints": [
                    {"line": line, "column": column, "hitCondition": "2"},
                    {"line": line, "column": column, "condition": "index == 1",
                     "logMessage": "column index={index}"},
                ],
            })
        stop = session.wait_for_stop("breakpoint")
        assert session.request("evaluate", {
            "frameId": stop.frame_id, "expression": "index", "context": "watch",
        })["result"] == "1"
        session.set_breakpoints(code_to_debug, [])
        session.request_continue()
    assert session.output("stdout").replace("\r\n", "\n") == "column index=1\n"
