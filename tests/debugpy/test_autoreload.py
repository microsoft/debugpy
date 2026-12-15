# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import ast
import os
from pathlib import Path
import time

import debugpy
import pytest

from tests import debug, timeline
from tests.debug import runners, targets
from tests.patterns import some

BEFORE = """state = []
def current_value():
    return "before"

class Worker:
    def current_value(self):
        return "before"
"""
AFTER = """state = []
def current_value():
    result = "after"
    answer = result
    return answer

class Worker:
    def current_value(self):
        return "after"
"""
ADAPTER = "__import__('debugpy.server.adapters', fromlist=['Adapter']).Adapter.instance"


def write_source(path, source):
    # Publish only complete contents to the polling watcher. Keep the temporary
    # outside its Python-file patterns and close it before replacing on Windows.
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(source, encoding="utf-8")
        for attempt in range(100):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                # The watcher can briefly hold the destination open on Windows.
                if attempt == 99:
                    raise
                time.sleep(0.01)
    finally:
        temporary.unlink(missing_ok=True)


@pytest.mark.parametrize("conflicts", [0, 2, 100])
def test_write_source_retries_are_bounded(tmp_path, monkeypatch, conflicts):
    path = tmp_path / "worker.py"
    path.write_text(BEFORE, encoding="utf-8")
    replace = Path.replace
    attempts = []
    delays = []

    def replace_with_conflicts(temporary, destination):
        assert destination == path
        assert path.read_text(encoding="utf-8") == BEFORE
        assert temporary.read_text(encoding="utf-8") == AFTER
        attempts.append(temporary)
        if len(attempts) <= conflicts:
            raise PermissionError("simulated sharing conflict")
        return replace(temporary, destination)

    monkeypatch.setattr(Path, "replace", replace_with_conflicts)
    monkeypatch.setattr(time, "sleep", delays.append)
    if conflicts == 100:
        with pytest.raises(PermissionError, match="simulated sharing conflict"):
            write_source(path, AFTER)
        assert path.read_text(encoding="utf-8") == BEFORE
        assert len(attempts) == 100
        assert delays == [0.01] * 99
    else:
        write_source(path, AFTER)
        assert path.read_text(encoding="utf-8") == AFTER
        assert len(attempts) == conflicts + 1
        assert delays == [0.01] * conflicts
    assert not path.with_suffix(".tmp").exists()


def evaluate(session, stop, expression):
    return session.request(
        "evaluate", {"frameId": stop.frame_id, "expression": expression}
    )["result"]


def output(session, text):
    return session.wait_for_next_event(
        "output", some.dict.containing({"output": some.str.containing(text)})
    )


def assert_backend(session, stop, backend):
    engine = "__import__('debugpy.server.tracing', fromlist=['tracer']).tracer._engine"
    frame = (
        "__import__('debugpy.server.tracing.frames', fromlist=['StackFrame'])"
        f".StackFrame.get({stop.frame_id}).python_frame"
    )
    expected = "SettraceEngine" if backend == "settrace" else "MonitoringEngine"
    assert (
        ast.literal_eval(evaluate(session, stop, f"type({engine}).__name__"))
        == expected
    )
    if backend == "settrace":
        assert (
            evaluate(session, stop, f"{frame}.f_trace == {engine}._trace_callback")
            == "True"
        )
    else:
        monitoring = "__import__('sys').monitoring"
        tool = f"{monitoring}.DEBUGGER_ID"
        entry_events = (
            f"({monitoring}.events.PY_START | "
            f"{monitoring}.events.PY_RESUME | "
            f"{monitoring}.events.PY_THROW)"
        )
        assert (
            evaluate(
                session,
                stop,
                f"{monitoring}.get_tool({tool}) == 'debugpy' and ("
                f"(({monitoring}.get_events({tool}) & {entry_events}) == {entry_events}) "
                f"if {engine}.uses_stop_entry_lines() else "
                f"(({monitoring}.get_events({tool}) | "
                f"{monitoring}.get_local_events({tool}, {frame}.f_code)) "
                f"& {monitoring}.events.LINE != 0)"
                ")",
            )
            == "True"
        )
    loaded = ast.literal_eval(evaluate(session, stop, "__import__('debugpy').__file__"))
    assert os.path.realpath(loaded) == os.path.realpath(debugpy.__file__)


@pytest.mark.parametrize("run", [runners.launch, runners.attach_connect["cli"]])
def test_body_reload_references_breakpoints_steps_and_recovery(
    pyfile, tmp_path, run, tracing_backend
):
    worker = tmp_path / "worker.py"
    worker.write_text(BEFORE, encoding="utf-8")

    @pyfile
    def driver():
        import os
        import sys

        sys.path.insert(0, sys.argv[1])
        import worker
        from worker import current_value as retained
        import debuggee

        debuggee.setup()
        instance = worker.Worker()
        instance.counter = 17
        bound = instance.current_value
        worker.state.append("kept")
        initial = retained(), bound()
        pid = os.getpid()
        object()  # @ready
        result = retained(), bound()
        object()  # @done
        assert initial == ("before", "before")
        assert result == ("after", "after")
        assert worker.state == ["kept"] and instance.counter == 17
        assert os.getpid() == pid

    with debug.Session() as session:
        session.config.update(
            {
                "autoReload": {"enable": True, "pollingInterval": 0.02},
            }
        )
        with run(session, targets.Program(driver, [str(tmp_path)]), cwd=str(tmp_path)):
            session.set_breakpoints(driver, ["ready", "done"])
        stop = session.wait_for_stop("breakpoint")
        assert_backend(session, stop, tracing_backend)
        pid = evaluate(session, stop, "pid")
        assert evaluate(session, stop, "initial") == "('before', 'before')"
        assert (
            evaluate(session, stop, f"{ADAPTER}._auto_reload._thread.is_alive()")
            == "True"
        )
        threads = session.request("threads", {})["threads"]
        assert not any(thread["name"] == "debugpy autoReload" for thread in threads)

        (bp,) = session.set_breakpoints(str(worker), [4])
        assert bp["verified"] and bp["line"] == 3
        worker_source = some.dict.containing({"path": str(worker.resolve())})
        source_changed = timeline.Event(
            "loadedSource",
            some.dict.containing({"reason": "changed", "source": worker_source}),
        )
        session.timeline.wait_until_realized(
            timeline.Event(
                "loadedSource",
                some.dict.containing({"reason": "new", "source": worker_source}),
            )
        )
        write_source(worker, "def current_value(:\n")
        rejected = output(session, "autoReload: rejected")
        assert rejected["category"] == "important"
        assert "SyntaxError" in rejected["output"]
        assert evaluate(session, stop, "retained()") == "'before'"
        session.request("stackTrace", {"threadId": stop.thread_id})
        session.timeline.wait_for_next(source_changed)

        write_source(worker, BEFORE.replace("state = []", "state = [1]"))
        rejected = output(session, "autoReload: rejected")
        assert "module statements" in rejected["output"]
        assert evaluate(session, stop, "bound()") == "'before'"
        session.request("stackTrace", {"threadId": stop.thread_id})
        session.timeline.wait_for_next(source_changed)

        # Fence on received changes, not responses that can overtake source events.
        with session.timeline.unfrozen():
            reload_start = session.timeline.mark("successful reload")
        write_source(worker, AFTER)
        output(session, "autoReload: reloaded")
        session.timeline.wait_for(reload_start >> source_changed)
        assert (
            len(session.timeline[reload_start:].all_occurrences_of(source_changed)) == 1
        )
        session.timeline.observe_all(timeline.Event("breakpoint"))
        changed = session.all_events("breakpoint")
        assert len(changed) == 1
        assert changed[0]["reason"] == "changed"
        assert changed[0]["breakpoint"]["id"] == bp["id"]
        assert changed[0]["breakpoint"]["line"] == 4
        assert evaluate(session, stop, "retained is worker.current_value") == "True"
        assert evaluate(session, stop, "bound.__self__ is instance") == "True"
        assert evaluate(session, stop, "worker.state") == "['kept']"
        assert evaluate(session, stop, "pid") == pid

        session.request_continue()
        updated = session.wait_for_stop("breakpoint")
        assert updated.body["hitBreakpointIds"] == [bp["id"]]
        assert updated.frames[0]["source"]["path"] == str(worker.resolve())
        assert updated.frames[0]["line"] == 4
        assert evaluate(session, updated, "result") == "'after'"
        assert_backend(session, updated, tracing_backend)
        session.request("next", {"threadId": updated.thread_id})
        stepped = session.wait_for_stop("step")
        assert stepped.frames[0]["source"]["path"] == str(worker.resolve())
        assert stepped.frames[0]["line"] == 5
        assert evaluate(session, stepped, "answer") == "'after'"
        session.set_breakpoints(str(worker), [])
        session.request_continue()
        done = session.wait_for_stop("breakpoint")
        assert done.frames[0]["line"] == driver.lines["done"]
        assert evaluate(session, done, "result") == "('after', 'after')"
        assert evaluate(session, done, "pid") == pid
        assert (
            len(session.timeline[reload_start:].all_occurrences_of(source_changed)) == 1
        )
        session.request_continue()


@pytest.mark.parametrize("setting", [None, {"enable": False}])
def test_disabled_has_no_observer(pyfile, tmp_path, setting, tracing_backend):
    worker = tmp_path / "worker.py"
    worker.write_text(BEFORE, encoding="utf-8")

    @pyfile
    def driver():
        import sys
        import debuggee

        sys.path.insert(0, sys.argv[1])
        import worker

        debuggee.setup()
        object()  # @ready
        assert worker.current_value() == "before"

    with debug.Session() as session:
        if setting is not None:
            session.config["autoReload"] = setting
        with runners.launch(
            session, targets.Program(driver, [str(tmp_path)]), cwd=str(tmp_path)
        ):
            session.set_breakpoints(driver, ["ready"])
        stop = session.wait_for_stop("breakpoint")
        assert_backend(session, stop, tracing_backend)
        assert evaluate(session, stop, f"{ADAPTER}._auto_reload is None") == "True"
        assert (
            evaluate(
                session,
                stop,
                "not any(t.name == 'debugpy autoReload' for t in __import__('threading').enumerate())",
            )
            == "True"
        )
        worker.write_text(AFTER, encoding="utf-8")
        session.request_continue()


def test_pyw_reload_and_breakpoint_are_python_locations(
    pyfile, tmp_path, tracing_backend
):
    @pyfile
    def driver():
        import debuggee

        debuggee.setup()

        def current_value():
            return "before"  # @body

        retained = current_value
        object()  # @ready
        result = retained()
        assert result == "after"

    program = tmp_path / "driver.pyw"
    original = Path(str(driver)).read_text(encoding="utf-8")
    program.write_text(original, encoding="utf-8")
    with debug.Session() as session:
        session.config["autoReload"] = {
            "enable": True,
            "watchDirectories": [str(tmp_path)],
            "pollingInterval": 0.02,
        }
        with runners.launch(session, targets.Program(str(program))):
            session.set_breakpoints(str(program), [driver.lines["ready"]])
        ready = session.wait_for_stop("breakpoint")
        (bp,) = session.set_breakpoints(str(program), [driver.lines["body"]])
        assert bp["verified"]
        program.write_text(
            original.replace('return "before"', 'return "after"'), encoding="utf-8"
        )
        output(session, "autoReload: reloaded")
        assert evaluate(session, ready, "retained is current_value") == "True"
        session.request_continue()
        updated = session.wait_for_stop("breakpoint")
        assert updated.body["hitBreakpointIds"] == [bp["id"]]
        assert updated.frames[0]["source"]["path"] == str(program.resolve())
        assert updated.frames[0]["line"] == driver.lines["body"]
        assert_backend(session, updated, tracing_backend)
        session.set_breakpoints(str(program), [])
        session.request_continue()


def test_active_invocation_finishes_old_body(pyfile, tmp_path, tracing_backend):
    before = (
        'def current_value():\n    value = "before"\n'
        "    object()\n    return value\n"
    )
    worker = tmp_path / "worker.py"
    worker.write_text(before, encoding="utf-8")

    @pyfile
    def driver():
        import sys
        import debuggee

        sys.path.insert(0, sys.argv[1])
        import worker

        debuggee.setup()
        first = worker.current_value()
        second = worker.current_value()
        object()  # @done
        assert (first, second) == ("before", "after")

    with debug.Session() as session:
        session.config.update(
            {
                "autoReload": {
                    "enable": True,
                    "watchDirectories": [str(tmp_path)],
                    "pollingInterval": 0.02,
                },
            }
        )
        with runners.launch(session, targets.Program(driver, [str(tmp_path)])):
            session.set_breakpoints(str(worker), [3])
            session.set_breakpoints(driver, ["done"])
        stop = session.wait_for_stop("breakpoint")
        assert_backend(session, stop, tracing_backend)
        assert evaluate(session, stop, "value") == "'before'"
        worker.write_text(before.replace('"before"', '"after"'), encoding="utf-8")
        output(session, "autoReload: reloaded")
        frame = (
            "__import__('debugpy.server.tracing.frames', fromlist=['StackFrame'])"
            f".StackFrame.get({stop.frame_id}).python_frame"
        )
        assert (
            evaluate(
                session,
                stop,
                f"{frame}.f_code is __import__('worker').current_value.__code__",
            )
            == "False"
        )
        session.request("next", {"threadId": stop.thread_id})
        stepped = session.wait_for_stop("step")
        assert stepped.frames[0]["line"] == 4
        assert evaluate(session, stepped, "value") == "'before'"
        session.set_breakpoints(str(worker), [])
        session.request_continue()
        done = session.wait_for_stop("breakpoint")
        assert evaluate(session, done, "(first, second)") == "('before', 'after')"
        session.request_continue()


def test_reattach_retires_worker_and_configuration(pyfile, tmp_path, tracing_backend):
    worker = tmp_path / "worker.py"
    worker.write_text(BEFORE, encoding="utf-8")

    @pyfile
    def driver():
        import os
        import sys
        import time
        import debuggee
        import debugpy
        from debuggee import scratchpad

        sys.path.insert(0, sys.argv[1])
        import worker

        debuggee.setup()
        pid = os.getpid()
        debugpy.breakpoint()
        scratchpad["exit"] = False
        while not scratchpad["exit"]:
            time.sleep(0.02)
            debugpy.breakpoint()
        assert worker.current_value() == "again"
        assert os.getpid() == pid

    with debug.Session() as first:
        first.captured_output = set()
        first.expected_exit_code = None
        first.config.update(
            {
                "subProcess": False,
                "autoReload": {
                    "enable": True,
                    "watchDirectories": [str(tmp_path)],
                    "pollingInterval": 0.02,
                },
            }
        )
        with runners.attach_connect["cli"](
            first, targets.Program(driver, [str(tmp_path)])
        ):
            sockets = first.expected_adapter_sockets.copy()
            exit_code_unavailable = first.exit_code_unavailable
        stop = first.wait_for_stop("breakpoint")
        pid = evaluate(first, stop, "pid")
        assert_backend(first, stop, tracing_backend)
        assert (
            evaluate(
                first,
                stop,
                f"__import__('debuggee').scratchpad.__setitem__('old_watcher', {ADAPTER}._auto_reload)",
            )
            == "None"
        )
        assert (
            evaluate(
                first,
                stop,
                f"__import__('debuggee').scratchpad.__setitem__('old_thread', {ADAPTER}._auto_reload._thread)",
            )
            == "None"
        )
        worker.write_text(BEFORE.replace('"before"', '"after"'), encoding="utf-8")
        output(first, "autoReload: reloaded")
        first.disconnect()

    with debug.Session() as second:
        second.captured_output = set()
        second.expected_exit_code = None
        second.exit_code_unavailable = exit_code_unavailable
        second.config.update(first.config)
        second.config.pop("autoReload")
        second.expected_adapter_sockets = sockets.copy()
        second.connect_to_adapter(
            (second.config["connect"]["host"], second.config["connect"]["port"])
        )
        with second.request_attach():
            pass
        stop = second.wait_for_stop("breakpoint")
        assert evaluate(second, stop, "pid") == pid
        assert evaluate(second, stop, f"{ADAPTER}._auto_reload is None") == "True"
        assert evaluate(second, stop, "scratchpad['old_thread'].is_alive()") == "False"
        assert evaluate(second, stop, "scratchpad['old_watcher']._sources") == "{}"
        worker.write_text(BEFORE.replace('"before"', '"again"'), encoding="utf-8")
        assert evaluate(second, stop, "worker.current_value()") == "'after'"
        worker.write_text(BEFORE.replace('"before"', '"after"'), encoding="utf-8")
        second.disconnect()

    with debug.Session() as third:
        third.exit_code_unavailable = exit_code_unavailable
        third.config.update(first.config)
        third.expected_adapter_sockets = sockets.copy()
        third.connect_to_adapter(
            (third.config["connect"]["host"], third.config["connect"]["port"])
        )
        with third.request_attach():
            pass
        stop = third.wait_for_stop("breakpoint")
        assert evaluate(third, stop, "pid") == pid
        assert (
            evaluate(
                third, stop, f"{ADAPTER}._auto_reload is scratchpad['old_watcher']"
            )
            == "False"
        )
        assert (
            evaluate(
                third,
                stop,
                "len([t for t in __import__('threading').enumerate() if t.name == 'debugpy autoReload'])",
            )
            == "1"
        )
        worker.write_text(BEFORE.replace('"before"', '"again"'), encoding="utf-8")
        output(third, "autoReload: reloaded")
        assert evaluate(third, stop, "worker.current_value()") == "'again'"
        third.scratchpad["exit"] = True
        third.request_continue()
    first.wait_for_exit()
