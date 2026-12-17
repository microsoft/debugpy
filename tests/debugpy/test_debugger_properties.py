# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import sys
from pathlib import Path

import pytest

import tests
from debugpy.common import messaging
from tests import debug, timeline
from tests.debug import runners, targets
from tests.patterns import some


RUNNERS = runners.with_tracing_backends(
    runners.all_launch + runners.all_attach_socket
    if tests.full
    else [runners.launch, runners.attach_connect["cli"]]
)
if hasattr(sys, "monitoring"):
    RUNNERS.append((runners.attach_connect["cli"], "settrace"))

LIFECYCLE_RUNNERS = [(runners.attach_connect["cli"], "settrace")]
if hasattr(sys, "monitoring"):
    LIFECYCLE_RUNNERS.append((runners.attach_connect["cli"], "monitoring"))

# Sanitized stock VS 18.7 / debugpy 1.8.20 launch and attach traffic.
VS_PROPERTIES = {
    "AllowOutOfProcessSymbols": 0,
    "DisableJITOptimization": 0,
    "EnableAutomaticDecompilation": 1,
    "EnableAutomaticDeoptimization": 1,
    "EnableFastEvaluate": 1,
    "InterpreterOptions": 1,
    "JustMyCodeStepping": 1,
    "MaximumInlineSites": 1000,
    "Native.LoadExports": 0,
    "NatvisComplexityLimit": 400,
    "NatvisRecursionLimit": 100,
    "StopOnExceptionCrossingManagedBoundary": 0,
    "WarnIfNoUserCodeOnLaunch": 1,
    "EnableStepFiltering": True,
}


def properties(session, **arguments):
    assert session.request("setDebuggerProperty", arguments) == {}


def set_condition_error_breakpoint(session, source, conditional_line, *other_lines):
    breakpoints = [
        {"line": source.lines[conditional_line], "condition": "missing"},
        *({"line": source.lines[line]} for line in other_lines),
    ]
    response = session.request(
        "setBreakpoints", {"source": {"path": source}, "breakpoints": breakpoints}
    )["breakpoints"]
    assert all(bp["verified"] for bp in response)
    return response


@pytest.mark.parametrize("run,tracing_backend", LIFECYCLE_RUNNERS, indirect=True)
def test_ide_os_update_preserves_mapped_breakpoint_and_source_reference(
    pyfile, tmp_path, run, tracing_backend
):
    @pyfile
    def unmapped():
        import debugpy

        debugpy.breakpoint()
        print("unmapped")

    @pyfile
    def mapped():
        import runpy
        import sys
        import debuggee

        debuggee.setup()
        runpy.run_path(sys.argv[1])  # @caller
        print("mapped")  # @bp

    remote = tmp_path / "remote"
    remote.mkdir()
    program = remote / "mapped.py"
    program.write_bytes(Path(str(mapped)).read_bytes())
    unix_path = "/Editor/Project/mapped.py"
    windows_path = r"\Editor\Project\mapped.py"

    with debug.Session() as session:
        session.config["pathMappings"] = [
            {"localRoot": "/Editor/Project", "remoteRoot": str(remote)}
        ]
        with run(session, targets.Program(str(program), args=[str(unmapped)])):
            (bp,) = session.set_breakpoints(unix_path, [mapped.lines["bp"]])
            assert bp["verified"]
            assert bp["source"]["path"] == unix_path

        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        reference = source["sourceReference"]
        assert reference > 0
        content = session.request("source", {"sourceReference": reference})["content"]
        assert content == Path(str(unmapped)).read_text(encoding="utf-8")
        assert stop.frames[-1]["source"] == {"path": unix_path, "sourceReference": 0}
        assert stop.frames[-1]["line"] == mapped.lines["caller"]

        properties(session, ideOS="WINDOWS")
        assert (
            session.request("source", {"sourceReference": reference})["content"]
            == content
        )
        frames = session.request("stackTrace", {"threadId": stop.thread_id})[
            "stackFrames"
        ]
        assert frames[0]["source"] == source
        assert frames[-1]["source"] == {"path": windows_path, "sourceReference": 0}
        assert frames[-1]["line"] == mapped.lines["caller"]
        session.request_continue()

        stop = session.wait_for_stop("breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert stop.frames[0]["source"] == {"path": windows_path, "sourceReference": 0}
        assert stop.frames[0]["line"] == mapped.lines["bp"]
        session.request_continue()


@pytest.mark.parametrize("run,tracing_backend", LIFECYCLE_RUNNERS, indirect=True)
def test_reattach_does_not_inherit_debugger_properties_or_stop(
    pyfile, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import time
        import debuggee
        from debuggee import scratchpad

        debuggee.setup()
        first_value = 1  # @first
        while not scratchpad.get("ready"):
            time.sleep(0.01)  # @reattached
        second_value = 2  # @condition
        assert first_value + second_value == 3  # @finish

    with debug.Session() as first:
        first.captured_output = set()
        first.expected_exit_code = None
        with run(first, targets.Program(code_to_debug)):
            sockets = first.expected_adapter_sockets.copy()
            properties(
                first,
                multiThreadsSingleNotification=False,
                skipSuspendOnBreakpointException=[],
            )
            (bp,) = set_condition_error_breakpoint(first, code_to_debug, "first")
        stop = first.wait_for_stop("breakpoint", all_threads_stopped=False)
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert "NameError" in stop.body["description"]
        first.disconnect()

    with debug.Session() as second:
        second.exit_code_unavailable = first.exit_code_unavailable
        second.expected_adapter_sockets = sockets
        second.config.update(first.config)
        connect = second.config["connect"]
        second.connect_to_adapter((connect["host"], connect["port"]))
        with second.request_attach():
            _, reattached, finish = set_condition_error_breakpoint(
                second, code_to_debug, "condition", "reattached", "finish"
            )

        fresh = second.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="reattached")],
        )
        assert fresh.body["hitBreakpointIds"] == [reattached["id"]]
        with pytest.raises(messaging.MessageHandlingError):
            second.request("scopes", {"frameId": stop.frame_id})
        second.scratchpad["ready"] = True
        second.request_continue()
        fresh = second.wait_for_stop("breakpoint")
        assert fresh.body["hitBreakpointIds"] == [finish["id"]]
        second.request_continue()
    first.wait_for_exit()


@pytest.mark.parametrize("run,tracing_backend", LIFECYCLE_RUNNERS, indirect=True)
def test_child_does_not_inherit_debugger_properties_or_stop(
    pyfile, run, tracing_backend
):
    @pyfile
    def child_code():
        import os

        child_pid = os.getpid()  # @condition
        assert child_pid > 0  # @finish

    @pyfile
    def parent_code():
        import subprocess
        import sys
        import threading
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        def start_child():
            assert backchannel.receive() == "start"
            subprocess.check_call([sys.executable, sys.argv[1]])
            backchannel.send("exited")

        worker = threading.Thread(target=start_child)
        worker.start()
        assert sys.executable  # @parent
        worker.join()

    with debug.Session() as parent:
        backchannel = parent.open_backchannel()
        with run(parent, targets.Program(parent_code, args=[str(child_code)])):
            properties(
                parent,
                multiThreadsSingleNotification=False,
                skipSuspendOnBreakpointException=[],
            )
            (bp,) = set_condition_error_breakpoint(parent, parent_code, "parent")
        parent_stop = parent.wait_for_stop("breakpoint", all_threads_stopped=False)
        assert parent_stop.body["hitBreakpointIds"] == [bp["id"]]
        assert "NameError" in parent_stop.body["description"]
        backchannel.send("start")

        with parent.wait_for_next_subprocess() as child:
            with child.start():
                _, finish = set_condition_error_breakpoint(
                    child, child_code, "condition", "finish"
                )
            stop = child.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(child_code, line="finish")],
            )
            assert stop.body["hitBreakpointIds"] == [finish["id"]]
            child.request_continue()
        assert backchannel.receive() == "exited"
        assert parent.request("scopes", {"frameId": parent_stop.frame_id})["scopes"]
        parent.request_continue()


@pytest.mark.parametrize("run,tracing_backend", RUNNERS, indirect=True)
def test_vs_property_replay_and_rejected_requests_leave_channel_usable(
    pyfile, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        value = 42  # @bp
        assert value == 42

    with debug.Session() as session:
        session.capabilities["clientID"] = "visualstudio"
        session.capabilities["supportsDebuggerProperties"] = True
        with run(session, targets.Program(code_to_debug)):
            assert session.initialize_response["supportsDebuggerProperties"]
            for name, value in VS_PROPERTIES.items():
                properties(session, **{name: value})
            for invalid in (False, 0, [], {"multiThreadsSingleNotification": 1}):
                with pytest.raises(messaging.MessageHandlingError):
                    session.request("setDebuggerProperty", invalid)
            with pytest.raises(messaging.MessageHandlingError):
                session.request("futureUnsupportedDebuggerRequest", {})
            properties(session, UnknownFutureHostProperty={"supported": False})
            session.set_breakpoints(code_to_debug, ["bp"])
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        session.request_continue()


@pytest.mark.parametrize("kind", ["line", "column", "function"])
@pytest.mark.parametrize("run,tracing_backend", RUNNERS, indirect=True)
def test_exclusion_update_reactivates_active_invocation_and_preserves_hit_count(
    pyfile, run, tracing_backend, kind
):
    if kind == "column" and sys.version_info < (3, 11):
        pytest.skip("Column breakpoints require Python 3.11 or later.")

    @pyfile
    def code_to_debug():
        import sys
        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        def observe(value):
            return value

        def active():
            for stage in range(3):
                backchannel.send([stage, id(sys._getframe())])
                assert backchannel.receive() == "go"
                observed = observe(stage)  # @active
                assert observed == stage

        active()
        finished = True  # @finish
        assert finished

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            breakpoints = [{"line": code_to_debug.lines["finish"]}]
            if kind != "function":
                breakpoint = {
                    "line": code_to_debug.lines["active"],
                    "hitCondition": "2",
                }
                if kind == "column":
                    breakpoint["column"] = 9
                breakpoints.insert(0, breakpoint)
            response = session.request(
                "setBreakpoints",
                {
                    "source": {"path": code_to_debug},
                    "breakpoints": breakpoints,
                },
            )
            if kind == "function":
                response = session.request(
                    "setFunctionBreakpoints",
                    {"breakpoints": [{"name": "observe", "hitCondition": "2"}]},
                )
        first = backchannel.receive()
        assert first[0] == 0
        backchannel.send("go")
        second = backchannel.receive()
        assert second == [1, first[1]]
        properties(
            session,
            dontTraceStartPatterns=[],
            dontTraceEndPatterns=["code_to_debug.py"],
        )
        backchannel.send("go")
        third = backchannel.receive()
        assert third == [2, first[1]]
        properties(session, dontTraceStartPatterns=[], dontTraceEndPatterns=[])
        backchannel.send("go")
        if kind == "function":
            stopped = session.wait_for_stop("function breakpoint")
            assert stopped.frames[0]["name"] == "observe"
        else:
            stopped = session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(code_to_debug, line="active")],
            )
        assert stopped.body["hitBreakpointIds"] == [response["breakpoints"][0]["id"]]
        session.request_continue()
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="finish")]
        )
        session.request_continue()
    assert len(session.all_occurrences_of(timeline.Event("stopped"))) == 2


@pytest.mark.parametrize("kind", ["line", "column", "function"])
@pytest.mark.parametrize("run,tracing_backend", RUNNERS, indirect=True)
def test_condition_error_policy_updates_existing_breakpoints(
    pyfile, run, tracing_backend, kind
):
    if kind == "column" and sys.version_info < (3, 11):
        pytest.skip("Column breakpoints require Python 3.11 or later.")

    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def conditional():
            value = 1  # @condition
            assert value == 1

        conditional()

    with debug.Session() as session:
        with run(session, targets.Program(code_to_debug)):
            breakpoint = {"condition": "missing_condition_name"}
            if kind == "function":
                breakpoint["name"] = "conditional"
                response = session.request(
                    "setFunctionBreakpoints", {"breakpoints": [breakpoint]}
                )
            else:
                breakpoint["line"] = code_to_debug.lines["condition"]
                if kind == "column":
                    breakpoint["column"] = 5
                response = session.request(
                    "setBreakpoints",
                    {
                        "source": {"path": code_to_debug},
                        "breakpoints": [breakpoint],
                    },
                )
            properties(session, skipSuspendOnBreakpointException=[])
        stopped = session.wait_for_stop(
            "function breakpoint" if kind == "function" else "breakpoint"
        )
        assert stopped.frames[0]["name"] == "conditional"
        assert stopped.body["hitBreakpointIds"] == [response["breakpoints"][0]["id"]]
        assert "missing_condition_name" in stopped.body["description"]
        assert "NameError" in stopped.body["description"]
        session.request_continue()
    errors = session.all_occurrences_of(
        timeline.Event("output", some.dict.containing({"category": "important"}))
    )
    assert not errors


@pytest.mark.parametrize("run,tracing_backend", RUNNERS, indirect=True)
def test_logpoint_condition_errors_print_but_never_suspend(
    pyfile, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        value = 1  # @log
        assert value == 1  # @finish

    with debug.Session() as session:
        with run(session, targets.Program(code_to_debug)):
            session.request(
                "setBreakpoints",
                {
                    "source": {"path": code_to_debug},
                    "breakpoints": [
                        {
                            "line": code_to_debug.lines["log"],
                            "condition": "missing_condition_name",
                            "logMessage": "not emitted",
                        },
                        {"line": code_to_debug.lines["finish"]},
                    ],
                },
            )
            properties(
                session,
                skipSuspendOnBreakpointException=[],
                skipPrintBreakpointException=[],
            )
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="finish")]
        )
        session.request_continue()
    errors = session.all_occurrences_of(
        timeline.Event("output", some.dict.containing({"category": "important"}))
    )
    assert len(errors) == 1
    assert "NameError" in errors[0].body["output"]


@pytest.mark.parametrize("run,tracing_backend", RUNNERS, indirect=True)
def test_exception_exclusion_is_live_and_separate_from_condition_policy(
    pyfile, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        try:
            raise ValueError("excluded")
        except ValueError:
            pass
        backchannel.send("excluded exception passed")
        assert backchannel.receive() == "go"
        try:
            raise ValueError("eligible")  # @eligible
        except ValueError:
            pass

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})
            properties(
                session,
                dontTraceStartPatterns=[],
                dontTraceEndPatterns=["code_to_debug.py"],
                skipSuspendOnBreakpointException=["ValueError"],
            )
        assert backchannel.receive() == "excluded exception passed"
        properties(session, dontTraceStartPatterns=[], dontTraceEndPatterns=[])
        backchannel.send("go")
        stopped = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="eligible")],
        )
        assert stopped.body["description"] == "eligible"
        session.request_continue()


@pytest.mark.parametrize("run,tracing_backend", RUNNERS, indirect=True)
def test_pause_in_excluded_code_keeps_eligible_caller_inspectable(
    pyfile, run, tracing_backend
):
    @pyfile
    def excluded_loop():
        def spin(backchannel):
            import time
            import debuggee

            backchannel.send("ready")
            while not debuggee.scratchpad["finish"]:
                time.sleep(0.01)

    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        debuggee.scratchpad["finish"] = False
        import excluded_loop
        from debuggee import backchannel

        excluded_loop.spin(backchannel)  # @caller

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            properties(
                session,
                dontTraceStartPatterns=[],
                dontTraceEndPatterns=["excluded_loop.py"],
            )
        assert backchannel.receive() == "ready"
        session.request("pause", {})
        session.wait_for_stop(
            "pause", expected_frames=[some.dap.frame(code_to_debug, line="caller")]
        )
        session.scratchpad["finish"] = True
        session.request_continue()


@pytest.mark.parametrize("run,tracing_backend", RUNNERS, indirect=True)
def test_step_through_excluded_code_preserves_single_thread_completion(
    pyfile, run, tracing_backend
):
    @pyfile
    def excluded_step():
        def work():
            value = 1  # @inside
            return value

    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        import excluded_step

        excluded_step.work()  # @before
        result = excluded_step.work()  # @after
        assert result == 1

    with debug.Session() as session:
        session.config["stopAllThreadsOnSuspend"] = True
        with run(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["before"])
        stopped = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="before")]
        )
        properties(
            session,
            dontTraceStartPatterns=[],
            dontTraceEndPatterns=["excluded_step.py"],
        )
        session.request("stepIn", {"threadId": stopped.thread_id, "singleThread": True})
        stopped = session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, line="after")],
            all_threads_stopped=False,
        )
        properties(session, dontTraceStartPatterns=[], dontTraceEndPatterns=[])
        session.request("stepIn", {"threadId": stopped.thread_id, "singleThread": True})
        session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(excluded_step, line="inside")],
            all_threads_stopped=False,
        )
        session.request_continue()


@pytest.mark.parametrize("run,tracing_backend", RUNNERS, indirect=True)
def test_notification_mode_only_updates_implicit_future_suspend_scope(
    pyfile, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        first = 1  # @first
        second = 2  # @second
        assert first + second == 3

    with debug.Session() as session:
        with run(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["first", "second"])
            properties(session, multiThreadsSingleNotification=False)
        stopped = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="first")],
            all_threads_stopped=False,
        )
        properties(session, multiThreadsSingleNotification=True)
        assert session.request("stackTrace", {"threadId": stopped.thread_id})[
            "stackFrames"
        ]
        session.request_continue()
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="second")]
        )
        session.request_continue()


@pytest.mark.parametrize("run,tracing_backend", RUNNERS, indirect=True)
def test_individual_global_notifications_have_ready_stacks_and_matching_resumes(
    pyfile, run, tracing_backend
):
    @pyfile
    def code_to_debug():
        import threading
        import time
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        debuggee.scratchpad["finish"] = False

        def spin():
            backchannel.send(threading.current_thread().name)
            while not debuggee.scratchpad["finish"]:
                time.sleep(0.01)

        workers = [threading.Thread(target=spin, name=f"worker-{i}") for i in range(2)]
        for worker in workers:
            worker.start()
        while not debuggee.scratchpad["finish"]:
            time.sleep(0.01)
        for worker in workers:
            worker.join()

    with debug.Session() as session:
        session.config["stopAllThreadsOnSuspend"] = True
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            properties(session, multiThreadsSingleNotification=False)
        assert {backchannel.receive(), backchannel.receive()} == {
            "worker-0",
            "worker-1",
        }
        session.request("pause", {})
        stopped_ids = set()
        stopped = session.timeline.wait_for_next(
            timeline.Event("stopped"), freeze=False
        )
        for index in range(3):
            if index:
                stopped = session.timeline.wait_for(
                    stopped >> timeline.Event("stopped"), freeze=False
                )
            ident = stopped.body["threadId"]
            assert ident not in stopped_ids
            stopped_ids.add(ident)
        for ident in stopped_ids:
            stack = session.request("stackTrace", {"threadId": ident})
            assert stack["stackFrames"]
        properties(session, multiThreadsSingleNotification=True)
        session.scratchpad["finish"] = True
        session.request("continue", {"threadId": next(iter(stopped_ids))})
    continued = session.all_occurrences_of(timeline.Event("continued"))
    assert {event.body["threadId"] for event in continued} == stopped_ids
    assert all(event.body["allThreadsContinued"] for event in continued)
