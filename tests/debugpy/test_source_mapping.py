# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import ast
import os
from pathlib import PurePosixPath, PureWindowsPath
import sys

import debugpy
import pytest

from debugpy.common import messaging
from tests import debug, timeline
from tests.debug import runners, targets
from tests.patterns import some


CELL = "value = 40\nvalue += 2\nprint(value)\n"
DEMO = (
    '# generated_demo.py\ncell = """value = 40\nvalue += 2\nprint(value)\n"""\n'
    '\nexec(compile(cell, "<generated-cell-1>", "exec"))\n'
)


def source_map(
    session, source, runtime="<generated-cell-1>", line=2, end_line=4, runtime_line=1
):
    return session.request(
        "setSourceMap",
        {
            "source": {"path": str(source)},
            "sourceMaps": []
            if runtime is None
            else [
                {
                    "line": line,
                    "endLine": end_line,
                    "runtimeSource": {"path": runtime},
                    "runtimeLine": runtime_line,
                }
            ],
        },
    )


def evaluate(session, stop, expression):
    return session.request(
        "evaluate",
        {
            "frameId": stop.frame_id,
            "expression": expression,
        },
    )["result"]


def changed_breakpoint(session, bp_id, count):
    session.timeline.wait_until(
        lambda: len(session.all_events("breakpoint")) >= count, freeze=True
    )
    events = session.all_events("breakpoint")
    assert len(events) == count
    session.timeline.observe_all(timeline.Event("breakpoint"))
    changed = events[-1]
    assert changed["reason"] == "changed"
    assert changed["breakpoint"]["id"] == bp_id
    return changed["breakpoint"]


def assert_runtime(session, stop, backend, filename, line, *, monitoring_local_line=True):
    frame = (
        "__import__('debugpy.server.tracing.frames', fromlist=['StackFrame'])"
        f".StackFrame.get({stop.frame_id}).python_frame"
    )
    engine = (
        "__import__('debugpy.server.tracing.tracer', fromlist=['tracer'])"
        ".tracer._engine"
    )
    actual = ast.literal_eval(
        evaluate(
            session,
            stop,
            f"({frame}.f_code.co_filename, {frame}.f_lineno, type({engine}).__name__)",
        )
    )
    expected_engine = "SettraceEngine" if backend == "settrace" else "MonitoringEngine"
    assert actual == (filename, line, expected_engine)
    if backend == "settrace":
        assert (
            evaluate(session, stop, f"{frame}.f_trace == {engine}._trace_callback")
            == "True"
        )
    else:
        monitoring = "__import__('sys').monitoring"
        assert (
            evaluate(
                session,
                stop,
                (
                    f"{monitoring}.get_local_events({monitoring}.DEBUGGER_ID, "
                    f"{frame}.f_code) & {monitoring}.events.LINE != 0"
                ),
            )
            == str(monitoring_local_line)
        )
    loaded = ast.literal_eval(evaluate(session, stop, "__import__('debugpy').__file__"))
    assert os.path.realpath(loaded) == os.path.realpath(debugpy.__file__)


@pytest.mark.parametrize("run", [runners.launch, runners.attach_connect["cli"]])
@pytest.mark.parametrize("map_first", [True, False])
def test_minimal_generated_source(tmpdir, run, tracing_backend, map_first):
    original = tmpdir / "generated_demo.py"
    original.write(DEMO)
    target = original
    if run.request == "attach":
        target = tmpdir / "attach_driver.py"
        target.write(
            "import debuggee\ndebuggee.setup()\nimport runpy\n"
            f"runpy.run_path({str(original)!r}, run_name='__main__')\n"
        )
    with debug.Session() as session:
        session.config.update({"justMyCode": False, "subProcess": False})
        session.ignore_unobserved.append(timeline.Event("breakpoint"))
        with run(session, targets.Program(target)):
            if map_first:
                assert source_map(session, original) == {}
            (bp,) = session.set_breakpoints(original, [3])
            if not map_first:
                source_map(session, original)

        if not map_first:
            changed = changed_breakpoint(session, bp["id"], 1)
            assert changed["line"] == 3
            assert changed["verified"]
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[
                some.dap.frame(original, line=3),
            ],
        )
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert_runtime(session, stop, tracing_backend, "<generated-cell-1>", 2)
        assert evaluate(session, stop, "value") == "40"
        assert stop.frames[0]["column"] == 1
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        local = next(scope for scope in scopes if scope["name"] == "local")
        assert some.path(local["source"]["path"]) == original
        assert local["line"] == 3
        session.request_continue()
    assert session.captured_stdout().splitlines() == [b"42"]


@pytest.mark.parametrize(
    "column_breakpoint",
    [
        pytest.param(False, id="line"),
        pytest.param(
            True, id="column",
            marks=pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions"),
        ),
    ],
)
def test_mapping_reactivates_an_already_running_generated_frame(
    pyfile, tmpdir, tracing_backend, column_breakpoint
):
    body = "value = 40\nbefore = value; after = before + 2\nprint(after)\n"
    original = tmpdir / "original.py"
    original.write("# editor\n" + body)
    breakpoint = {"line": 3}
    if column_breakpoint:
        breakpoint["column"] = body.splitlines()[1].index("before +") + 1
    cell = (
        "from debuggee import backchannel\n"
        "backchannel.send('entered')\n"
        "assert backchannel.receive() == 'run'\n" + body
    )

    @pyfile
    def driver():
        import debuggee
        import sys

        debuggee.setup()
        exec(compile(sys.argv[1], "<already-running>", "exec"))

    with debug.Session() as session:
        session.config.update({"justMyCode": False, "subProcess": False})
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(driver, args=[cell])):
            pass
        assert backchannel.receive() == "entered"
        (bp,) = session.request(
            "setBreakpoints",
            {"source": {"path": str(original)}, "breakpoints": [breakpoint]},
        )["breakpoints"]
        source_map(session, original, "<already-running>", runtime_line=4)
        assert changed_breakpoint(session, bp["id"], 1)["verified"]
        backchannel.send("run")
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(original, line=3)]
        )
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert_runtime(session, stop, tracing_backend, "<already-running>", 5)
        assert evaluate(session, stop, "value") == "40"
        assert evaluate(session, stop, "'before' in locals()") == str(column_breakpoint)
        assert evaluate(session, stop, "'after' in locals()") == "False"
        session.request_continue()
    assert session.captured_stdout().splitlines() == [b"42"]


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires detailed positions")
def test_column_breakpoint_rebinds_to_virtual_sources(pyfile, tmpdir, tracing_backend):
    original = tmpdir / "original.py"
    cell = "first = 1; second = first + 2\n"
    original.write("# editor\n" + cell)
    column = cell.index("first +") + 1

    @pyfile
    def driver():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        for filename, padding in (("<column-a>", 0), ("<column-b>", 2)):
            assert backchannel.receive() == "run"
            exec(compile(
                "\n" * padding + "first = 1; second = first + 2\n",
                filename, "exec",
            ), {})
            backchannel.send(filename)

    with debug.Session() as session:
        session.config.update({"justMyCode": False, "subProcess": False})
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(driver)):
            (bp,) = session.request(
                "setBreakpoints",
                {
                    "source": {"path": str(original)},
                    "breakpoints": [{"line": 2, "column": column}],
                },
            )["breakpoints"]
            assert bp["verified"]

        for count, (filename, line) in enumerate(
            (("<column-a>", 1), ("<column-b>", 3)), 1
        ):
            source_map(
                session, original, filename, line=2, end_line=2, runtime_line=line
            )
            changed = changed_breakpoint(session, bp["id"], count)
            assert changed["verified"]
            assert (changed["line"], changed["column"]) == (2, column)
            backchannel.send("run")
            stop = session.wait_for_stop(
                "breakpoint", expected_frames=[some.dap.frame(original, line=2)]
            )
            assert stop.body["hitBreakpointIds"] == [bp["id"]]
            assert evaluate(session, stop, "first") == "1"
            assert evaluate(session, stop, "'second' in locals()") == "False"
            assert_runtime(session, stop, tracing_backend, filename, line)
            session.request_continue()
            assert backchannel.receive() == filename


def test_mapped_conditions_hit_counts_and_logpoint_locations(tmpdir, tracing_backend):
    original = tmpdir / "original.py"
    cell = "for value in range(3):\n    result = value * 2\n    print(result)\n"
    original.write("# editor\n" + cell)
    driver = tmpdir / "driver.py"
    driver.write(f'exec(compile({cell!r}, "<predicates>", "exec"))\n')
    with debug.Session() as session:
        session.config.update({"justMyCode": False, "subProcess": False})
        with runners.launch(session, targets.Program(driver)):
            source_map(session, original, "<predicates>")
            bp, _ = session.request(
                "setBreakpoints",
                {
                    "source": {"path": str(original)},
                    "breakpoints": [
                        {"line": 3, "condition": "value > 0", "hitCondition": "2"},
                        {"line": 4, "logMessage": "mapped value={value}"},
                    ],
                },
            )["breakpoints"]
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(original, line=3)]
        )
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert evaluate(session, stop, "value") == "1"
        assert_runtime(session, stop, tracing_backend, "<predicates>", 2)
        session.request_continue()
    assert session.captured_stdout().splitlines() == [b"0", b"2", b"4"]
    output = [
        event
        for event in session.all_events("output")
        if event.get("category") == "stdout"
        and event.get("output", "").startswith("mapped value=")
    ]
    assert [event["output"].strip() for event in output] == [
        "mapped value=0",
        "mapped value=1",
        "mapped value=2",
    ]
    for event in output:
        assert some.path(event["source"]["path"]) == original
        assert event["line"] == 4


def test_replacement_clearing_and_atomic_rejection(pyfile, tmpdir, tracing_backend):
    original = tmpdir / "original.py"
    original.write("# editor\n" + CELL)

    @pyfile
    def driver():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        for filename in ("<cell-a>", "<cell-a>", "<cell-b>", "<cell-a>"):
            assert backchannel.receive() == "run"
            exec(compile("value = 40\nvalue += 2\nprint(value)\n", filename, "exec"))
            backchannel.send(filename)
        print("done")  # @after

    with debug.Session() as session:
        session.config.update({"justMyCode": False, "subProcess": False})
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(driver)):
            source_map(session, original, "<cell-a>")
            (bp,) = session.set_breakpoints(original, [3])
            session.set_breakpoints(driver, ["after"])
        backchannel.send("run")
        first = session.wait_for_stop(
            "breakpoint",
            expected_frames=[
                some.dap.frame(original, line=3),
            ],
        )
        assert_runtime(session, first, tracing_backend, "<cell-a>", 2)
        with pytest.raises(Exception, match="overlap"):
            session.request(
                "setSourceMap",
                {
                    "source": {"path": str(original)},
                    "sourceMaps": [
                        {
                            "line": 2,
                            "endLine": 4,
                            "runtimeSource": {"path": "<cell-b>"},
                            "runtimeLine": 1,
                        },
                        {
                            "line": 4,
                            "endLine": 6,
                            "runtimeSource": {"path": "<cell-c>"},
                            "runtimeLine": 1,
                        },
                    ],
                },
            )
        with pytest.raises(Exception, match="already mapped"):
            source_map(session, tmpdir / "conflicting.py", "<cell-a>")
        session.request_continue()
        assert backchannel.receive() == "<cell-a>"
        backchannel.send("run")
        retained = session.wait_for_stop(
            "breakpoint",
            expected_frames=[
                some.dap.frame(original, line=3),
            ],
        )
        assert retained.body["hitBreakpointIds"] == [bp["id"]]
        source_map(session, original, "<cell-b>")
        changed_breakpoint(session, bp["id"], 1)
        session.request_continue()
        assert backchannel.receive() == "<cell-a>"
        backchannel.send("run")
        replacement = session.wait_for_stop(
            "breakpoint",
            expected_frames=[
                some.dap.frame(original, line=3),
            ],
        )
        assert replacement.body["hitBreakpointIds"] == [bp["id"]]
        assert_runtime(session, replacement, tracing_backend, "<cell-b>", 2)
        source_map(session, original, None)
        changed_breakpoint(session, bp["id"], 2)
        session.request_continue()
        assert backchannel.receive() == "<cell-b>"
        backchannel.send("run")
        session.wait_for_stop(
            "breakpoint",
            expected_frames=[
                some.dap.frame(driver, line="after"),
            ],
        )
        assert backchannel.receive() == "<cell-a>"
        session.request_continue()
    assert session.captured_stdout().splitlines() == [b"42"] * 4 + [b"done"]


@pytest.mark.parametrize("logical_mode", [False, True])
def test_path_mapping_and_goto(tmpdir, tracing_backend, logical_mode):
    remote = tmpdir.mkdir("remote")
    original = remote / "original.py"
    original.write("# editor\n" + CELL)
    driver = remote / "driver.py"
    driver.write("exec(compile(" + repr(CELL) + ', "<path-mapped>", "exec"))\n')
    client_root = (
        PurePosixPath("/__editor__/project")
        if os.name == "nt"
        else PureWindowsPath(r"Z:\Editor\project")
    )
    client_source = str(client_root / "original.py")
    with debug.Session() as session:
        session.config.update(
            {
                "justMyCode": False,
                "subProcess": False,
                "resolveSymlinks": not logical_mode,
                "pathMappings": [
                    {"localRoot": str(client_root), "remoteRoot": str(remote)}
                ],
            }
        )
        with runners.launch(session, targets.Program(driver)):
            source_map(session, client_source, "<path-mapped>", end_line=10)
            (bp,) = session.set_breakpoints(client_source, [3])
            assert bp["verified"]
            assert bp["source"]["path"] == client_source
        stop = session.wait_for_stop("breakpoint")
        assert stop.frames[0]["source"] == {"path": client_source, "sourceReference": 0}
        assert stop.frames[0]["line"] == 3
        assert_runtime(session, stop, tracing_backend, "<path-mapped>", 2)
        (invalid,) = session.request(
            "gotoTargets",
            {"source": {"path": client_source}, "line": 10},
        )["targets"]
        with pytest.raises(messaging.MessageHandlingError, match="same code block"):
            session.request(
                "goto", {"threadId": stop.thread_id, "targetId": invalid["id"]}
            )
        assert_runtime(session, stop, tracing_backend, "<path-mapped>", 2)
        (target,) = session.request(
            "gotoTargets",
            {
                "source": {"path": client_source},
                "line": 4,
            },
        )["targets"]
        assert target["line"] == 4
        session.request("goto", {"threadId": stop.thread_id, "targetId": target["id"]})
        moved = session.wait_for_stop("goto")
        assert moved.frames[0]["source"]["path"] == client_source
        assert moved.frames[0]["line"] == 4
        assert_runtime(session, moved, tracing_backend, "<path-mapped>", 3)
        assert evaluate(session, moved, "value") == "40"
        session.request_continue()
    assert session.captured_stdout().splitlines() == [b"40"]


def test_reattach_does_not_inherit_source_maps(pyfile, tmpdir, tracing_backend):
    original = tmpdir / "original.py"
    original.write("# editor\n" + CELL)

    @pyfile
    def driver():
        import time
        import debuggee
        import debugpy
        from debuggee import scratchpad

        debuggee.setup()
        cell = "value = 40\nvalue += 2\nprint(value)\n"
        exec(compile(cell, "<reattach>", "exec"))
        scratchpad["run_second"] = False
        while not scratchpad["run_second"]:
            time.sleep(0.05)
            debugpy.breakpoint()
        exec(compile(cell, "<reattach>", "exec"))
        print("done")  # @after

    with debug.Session() as first:
        first.captured_output = set()
        first.expected_exit_code = None
        first.config.update({"justMyCode": False, "subProcess": False})
        with runners.attach_connect["cli"](first, targets.Program(driver)):
            sockets = first.expected_adapter_sockets.copy()
            exit_code_unavailable = first.exit_code_unavailable
            source_map(first, original, "<reattach>")
            first.set_breakpoints(original, [3])
        stop = first.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(original, line=3)]
        )
        assert_runtime(first, stop, tracing_backend, "<reattach>", 2)
        first.disconnect()

    with debug.Session() as second:
        second.exit_code_unavailable = exit_code_unavailable
        second.config.update(first.config)
        second.expected_adapter_sockets = sockets
        second.connect_to_adapter(
            (second.config["connect"]["host"], second.config["connect"]["port"])
        )
        with second.request_attach():
            second.set_breakpoints(original, [3])
            (after_bp,) = second.set_breakpoints(driver, ["after"])
        stop = second.wait_for_stop("breakpoint")
        assert (
            evaluate(
                second,
                stop,
                "__import__('debugpy.server.adapters', fromlist=['Adapter'])"
                ".Adapter.instance._source_maps.has_runtime_source('<reattach>')",
            )
            == "False"
        )
        second.scratchpad["run_second"] = True
        second.request_continue()
        after = second.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(driver, line="after")]
        )
        assert after.body["hitBreakpointIds"] == [after_bp["id"]]
        second.request_continue()
    first.wait_for_exit()


def test_multiple_sources_stepping_and_step_targets(tmpdir, tracing_backend):
    original = tmpdir / "original.py"
    cell1 = "def add():\n    return 42\nvalue = add()\nprint(value)\n"
    cell2 = "result = 43\nprint(result)\n"
    original.write("# editor\n" + cell1 + "\n" + cell2)
    driver = tmpdir / "driver.py"
    driver.write(
        f'exec(compile({cell1!r}, "<first>", "exec"))\n'
        f'exec(compile({cell2!r}, "<second>", "exec"))\n'
        'print("done")\n'
    )
    with debug.Session() as session:
        session.config.update({"justMyCode": False, "subProcess": False})
        with runners.launch(session, targets.Program(driver)):
            session.request(
                "setSourceMap",
                {
                    "source": {"path": str(original)},
                    "sourceMaps": [
                        {
                            "line": 2,
                            "endLine": 5,
                            "runtimeSource": {"path": "<first>"},
                            "runtimeLine": 1,
                        },
                        {
                            "line": 7,
                            "endLine": 8,
                            "runtimeSource": {"path": "<second>"},
                            "runtimeLine": 1,
                        },
                    ],
                },
            )
            session.set_breakpoints(original, [4, 7])
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[
                some.dap.frame(original, line=4),
            ],
        )
        targets_ = session.request("stepInTargets", {"frameId": stop.frame_id})[
            "targets"
        ]
        add = next(target for target in targets_ if "add" in target["label"])
        assert add["line"] == 4
        assert "column" not in add
        assert "endColumn" not in add
        session.request("stepIn", {"threadId": stop.thread_id, "targetId": add["id"]})
        inside = session.wait_for_stop(
            "step",
            expected_frames=[
                some.dap.frame(original, line=3),
            ],
        )
        assert_runtime(
            session, inside, tracing_backend, "<first>", 2, monitoring_local_line=False
        )
        session.request("stepOut", {"threadId": inside.thread_id})
        after = session.wait_for_stop(
            "step",
            expected_frames=[
                some.dap.frame(original, line=5),
            ],
        )
        assert_runtime(session, after, tracing_backend, "<first>", 4)
        session.request_continue()
        second = session.wait_for_stop(
            "breakpoint",
            expected_frames=[
                some.dap.frame(original, line=7),
            ],
        )
        assert_runtime(session, second, tracing_backend, "<second>", 1)
        session.request("next", {"threadId": second.thread_id})
        session.wait_for_stop(
            "step",
            expected_frames=[
                some.dap.frame(original, line=8),
            ],
        )
        session.request_continue()
    assert session.captured_stdout().splitlines() == [b"42", b"43", b"done"]
