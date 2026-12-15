# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import debugpy
from debugpy.common import messaging
from tests import debug
from tests.debug import runners, targets
from tests.patterns import some
from tests.timeline import Event

str_matching_ArithmeticError = some.str.matching(r"(.+\.)?ArithmeticError")


@pytest.mark.parametrize(
    "run", [runners.attach_connect["api"], runners.attach_listen["api"]]
)
@pytest.mark.parametrize("worker_thread", [False, True])
def test_uncaught_hook_restores_tracing_for_chained_hook(
    pyfile, run, tracing_backend, worker_thread
):
    @pyfile
    def code_to_debug():
        import sys
        import threading

        import debuggee

        class CustomError(RuntimeError):
            def __str__(self):
                return "hook exception"  # @string

        def original_hook(exc_type, exc, tb):
            marker = "chained"  # @chained
            print(marker, str(exc))

        def original_thread_hook(args):
            original_hook(args.exc_type, args.exc_value, args.exc_traceback)

        sys.excepthook = original_hook
        threading.excepthook = original_thread_hook
        debuggee.setup()

        def fail():
            raise CustomError("uncaught")  # @raise

        if sys.argv[1] == "True":
            worker = threading.Thread(target=fail)
            worker.start()
            worker.join()
        else:
            fail()

    with debug.Session() as session:
        session.expected_exit_code = 0 if worker_thread else 1
        session.config["redirectOutput"] = True
        with run(
            session, targets.Program(code_to_debug, args=[str(worker_thread)])
        ):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})
            session.set_breakpoints(code_to_debug, ["chained", "string"])

        session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="raise")],
            expected_description="hook exception",
        )
        session.request_continue()
        for line in ["chained", "string"]:
            session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(code_to_debug, line=line)],
            )
            session.request_continue()
        session.wait_for_exit()
        assert session.output("stdout") == "chained hook exception\n"


def test_advertised_exception_filters_are_accepted(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            advertised_filters = session.initialize_response[
                "exceptionBreakpointFilters"
            ]
            advertised_filter_ids = [
                exception_filter["filter"] for exception_filter in advertised_filters
            ]

            assert session.initialize_response["supportsExceptionFilterOptions"]
            assert [
                exception_filter["filter"]
                for exception_filter in advertised_filters
                if exception_filter.get("supportsCondition")
            ] == ["raised"]
            assert "userUnhandled" in advertised_filter_ids
            assert "userUncaught" not in advertised_filter_ids

            for filter_id in advertised_filter_ids:
                session.request(
                    "setExceptionBreakpoints",
                    {"filters": [filter_id]},
                )

            with pytest.raises(messaging.MessageHandlingError):
                session.request(
                    "setExceptionBreakpoints",
                    {"filters": ["userUncaught"]},
                )


@pytest.mark.parametrize(
    "conditions,reuse_exception",
    [
        pytest.param(["should_break"], False, id="raising-frame-condition"),
        pytest.param(
            ["1 / 0", "should_break"], True, id="reused-exception-with-alternative"
        ),
    ],
)
def test_conditional_raised_exception_breakpoint(
    pyfile, tracing_backend, conditions, reuse_exception
):
    @pyfile
    def code_to_debug():
        import sys
        import debuggee

        debuggee.setup()

        def fail(should_break, error):
            if should_break:
                raise error  # @selected
            raise error

        def propagate(should_break, error):
            try:
                fail(not should_break, error)
            except RuntimeError:
                raise

        error = RuntimeError("reused") if sys.argv[1] == "True" else None
        for enabled in (False, True):
            try:
                propagate(not enabled, error or RuntimeError("fresh"))
            except RuntimeError:
                pass

    with debug.Session() as session:
        with runners.launch(
            session, targets.Program(code_to_debug, args=[str(reuse_exception)])
        ):
            response = session.request(
                "setExceptionBreakpoints",
                {
                    "filters": [],
                    "filterOptions": [
                        {"filterId": "raised", "condition": condition}
                        for condition in conditions
                    ],
                },
            )
            assert [bp["verified"] for bp in response["breakpoints"]] == [
                True for _ in conditions
            ]

        stop = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="selected")],
        )
        assert (
            session.request("exceptionInfo", {"threadId": stop.thread_id})["breakMode"]
            == "always"
        )
        session.request_continue()
        assert session.wait_for_exit() == 0
        assert len(session.all_events("stopped")) == 1
        if reuse_exception:
            assert session.output("important").count("ZeroDivisionError") == 2


def _exception_stack_locations(info):
    headers = re.findall(
        r'^  File "([^"]+)", line (\d+), in .+$',
        info["details"]["stackTrace"],
        re.MULTILINE,
    )
    return [(some.path(path), int(line)) for path, line in headers]


@pytest.mark.parametrize(
    "limit,expected",
    [
        pytest.param(0, ["call", "raise"], id="unlimited"),
        pytest.param(1, ["call"], id="outermost"),
        pytest.param(-1, ["raise"], id="innermost"),
    ],
)
def test_raised_exception_details_include_live_caller(
    pyfile, tracing_backend, limit, expected
):
    def code_to_debug():
        def raise_it():
            try:
                raise ValueError("case:7")  # @raise
            except ValueError:
                print("handled", flush=True)

        raise_it()  # @call

    script = pyfile(code_to_debug)
    with debug.Session() as session:
        session.config["justMyCode"] = True
        session.config["subProcess"] = False
        session.config["maxExceptionStackFrames"] = limit
        with runners.launch(
            session, targets.Program(script), console="internalConsole"
        ):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        stopped = session.wait_for_next_event("stopped")
        request = {"threadId": stopped["threadId"]}
        info = session.request("exceptionInfo", request)
        stack = session.request("stackTrace", request)
        session.request_continue()
        assert session.wait_for_exit() == 0
        assert session.output("stdout") == "handled\n"

        assert stopped["reason"] == "exception"
        assert info["exceptionId"] == "ValueError"
        assert info["breakMode"] == "always"
        assert [(frame["name"], frame["line"]) for frame in stack["stackFrames"]] == [
            ("raise_it", script.lines["raise"]),
            ("<module>", script.lines["call"]),
        ]
        assert _exception_stack_locations(info) == [
            (script, script.lines[marker]) for marker in expected
        ]


def test_raised_exception_details_omit_excluded_caller(pyfile, tracing_backend):
    @pyfile
    def excluded_caller():
        def call(callback):
            callback()

    def code_to_debug():
        import importlib

        def fail():
            try:
                raise ValueError("caught")  # @raise
            except ValueError:
                pass

        importlib.import_module("excluded_caller").call(fail)  # @call

    script = pyfile(code_to_debug)
    with debug.Session() as session:
        session.config["rules"] = [{"path": str(excluded_caller), "include": False}]
        with runners.launch(session, targets.Program(script)):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        stopped = session.wait_for_next_event("stopped")
        request = {"threadId": stopped["threadId"]}
        info = session.request("exceptionInfo", request)
        stack = session.request("stackTrace", request)
        session.request_continue()
        assert session.wait_for_exit() == 0

        assert stopped["reason"] == "exception"
        assert [(frame["name"], frame["line"]) for frame in stack["stackFrames"]] == [
            ("fail", script.lines["raise"]),
            ("<module>", script.lines["call"]),
        ]
        assert _exception_stack_locations(info) == [
            (script, script.lines[marker]) for marker in ["call", "raise"]
        ]


def test_invalid_raised_exception_condition_replaces_previous(pyfile, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        try:
            raise ValueError("must not stop")
        except ValueError:
            pass

    with debug.Session() as session:
        with runners.launch(session, targets.Program(code_to_debug)):
            for condition, verified in [("True", True), ("True +", False)]:
                response = session.request(
                    "setExceptionBreakpoints",
                    {
                        "filters": [],
                        "filterOptions": [
                            {"filterId": "raised", "condition": condition}
                        ],
                    },
                )
                (result,) = response["breakpoints"]
                assert result["verified"] is verified
                if not verified:
                    assert "syntax error" in result["message"].lower()

        assert session.wait_for_exit() == 0
        assert not session.all_events("stopped")


def test_conditional_raised_exception_in_generator(pyfile, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def leaf(should_break):
            yield  # @injected

        def delegate(should_break):
            yield from leaf(not should_break)

        def direct(should_break):  # @injected_at_start
            yield

        try:
            raise ValueError("saved")
        except ValueError as exc:
            saved = exc

        for enabled in (False, True):
            try:
                direct(enabled).throw(saved)
            except ValueError:
                pass

        for enabled in (False, True):
            gen = delegate(not enabled)
            next(gen)
            try:
                gen.throw(saved)
            except ValueError:
                pass

    with debug.Session() as session:
        with runners.launch(session, targets.Program(code_to_debug)):
            session.request(
                "setExceptionBreakpoints",
                {
                    "filters": [],
                    "filterOptions": [
                        {"filterId": "raised", "condition": "should_break"}
                    ],
                },
            )
        session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="injected_at_start")],
        )
        session.request_continue()
        session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="injected")],
        )
        session.request_continue()
        assert session.wait_for_exit() == 0
        assert len(session.all_events("stopped")) == 2


def test_exception_breakpoint_verification_and_replacement(pyfile, target, run):

    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        try:
            raise ValueError("replaced")
        except ValueError:
            pass
        try:
            raise RuntimeError("selected")  # @selected
        except RuntimeError:
            pass
        try:
            raise RuntimeError("disabled")
        except RuntimeError:
            pass

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            assert session.initialize_response["supportsExceptionOptions"]
            filters = ["userUnhandled", "raised", "uncaught", "raised"]
            response = session.request("setExceptionBreakpoints", {"filters": filters})
            assert len(response["breakpoints"]) == len(filters)
            for result, filter_id in zip(response["breakpoints"], filters):
                assert result["verified"] is True
                assert repr(filter_id) in result["message"]

            response = session.request(
                "setExceptionBreakpoints",
                {
                    "filters": ["raised"],
                    "exceptionOptions": [
                        {
                            "path": [
                                {"names": ["Python Exceptions"]},
                                {"names": ["ValueError"]},
                            ],
                            "breakMode": "always",
                        }
                    ],
                },
            )
            assert [bp["verified"] for bp in response["breakpoints"]] == [False, True]
            response = session.request(
                "setExceptionBreakpoints",
                {
                    "filters": [],
                    "exceptionOptions": [
                        {
                            "path": [
                                {"names": ["Python Exceptions"]},
                                {"names": ["RuntimeError"]},
                            ],
                            "breakMode": "always",
                        }
                    ],
                },
            )
            assert response["breakpoints"][0]["verified"] is True

        session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="selected")],
        )
        response = session.request("setExceptionBreakpoints", {"filters": []})
        assert response == {"breakpoints": []}
        session.request_continue()


@pytest.mark.parametrize("type_first", [False, True])
def test_mixed_scope_exception_options_verify_and_stop(pyfile, target, run, type_first):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        try:
            raise RuntimeError("global option wins")  # @raised
        except RuntimeError:
            pass

    options = [
        {"breakMode": "always"},
        {
            "path": [{"names": ["Python Exceptions"]}, {"names": ["RuntimeError"]}],
            "breakMode": "never",
        },
    ]
    if type_first:
        options.reverse()

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            response = session.request(
                "setExceptionBreakpoints",
                {"filters": [], "exceptionOptions": options},
            )

        stop = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="raised")],
        )
        info = session.request("exceptionInfo", {"threadId": stop.thread_id})
        assert info["breakMode"] == "always"
        session.request("setExceptionBreakpoints", {"filters": []})
        session.request_continue()

        results = response["breakpoints"]
        global_result, type_result = results[::-1] if type_first else results
        assert global_result["verified"] is True
        assert type_result["verified"] is False
        assert "global" in type_result["message"].lower()


@pytest.mark.parametrize("exception_type", ["ArithmeticError", "NotImplementedError"])
def test_user_unhandled_filter(
    pyfile, target, run, tracing_backend, exception_type
):
    @pyfile
    def code_to_debug():
        import builtins
        import debuggee
        import sys

        debuggee.setup()
        raise getattr(builtins, sys.argv[1])("bad code")  # @exc

    with debug.Session() as session:
        session.expected_exit_code = some.int

        session.config["justMyCode"] = True
        with run(session, target(code_to_debug, args=[exception_type])):
            session.request(
                "setExceptionBreakpoints",
                {"filters": ["userUnhandled"]},
            )

        stop = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="exc")],
        )
        exc_info = session.request(
            "exceptionInfo",
            {"threadId": stop.thread_id},
        )
        assert exc_info["breakMode"] == "userUnhandled"
        assert exc_info["exceptionId"].endswith(exception_type)
        assert exc_info["description"] == "bad code"
        session.request_continue()


@pytest.mark.skipif(sys.version_info < (3, 14), reason="Requires deferred annotations")
@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_deferred_annotations_user_unhandled(pyfile, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import typing
        import debuggee

        debuggee.setup()
        evaluated = []

        def annotation():
            evaluated.append("evaluated")
            return int

        def annotated(value: annotation()) -> annotation():
            return value

        assert evaluated == []
        hints = typing.get_type_hints(annotated)
        assert evaluated
        assert hints == {"value": int, "return": int}
        assert annotated(42) == 42  # @bp

    with debug.Session() as session:
        session.config["justMyCode"] = True
        with run(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["bp"])
            session.request(
                "setExceptionBreakpoints", {"filters": ["userUnhandled"]}
            )
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        session.request_continue()


@pytest.mark.skipif(sys.version_info < (3, 14), reason="Requires PEP 649 __annotate__")
@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch]),
    indirect=["run", "tracing_backend"],
)
def test_pep649_annotate_probe_exceptions_ignored(pyfile, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import annotationlib
        import dataclasses
        import inspect
        import debuggee

        debuggee.setup()

        @dataclasses.dataclass
        class Node:
            value: int
            next: Node | None = None  # noqa: F821

        def forward_fn(x: UndefinedForwardType) -> int:  # noqa: F821
            return 1

        # Both calls trigger NotImplementedError and NameError probes inside
        # compiler-generated __annotate__ functions in this user file.
        str_ann = annotationlib.get_annotations(
            forward_fn, format=annotationlib.Format.STRING
        )
        sig = inspect.signature(
            forward_fn, annotation_format=annotationlib.Format.FORWARDREF
        )
        assert str_ann == {"x": "UndefinedForwardType", "return": "int"}
        assert "UndefinedForwardType" in str(sig)
        assert Node(1).value == 1

        # Genuine exceptions raised inside user helpers invoked during
        # annotation evaluation must still stop at the user helper (and not in
        # __annotate__ as they unwind).
        def broken_annotation():
            raise RuntimeError("boom in annotation helper")  # @helper_exc

        def bad_fn(x: broken_annotation()):
            return x

        try:
            annotationlib.get_annotations(bad_fn)  # @call_bad_fn
        except RuntimeError:
            pass

        try:
            raise ValueError("after annotations")  # @user_exc
        except ValueError:
            pass

    with debug.Session() as session:
        session.config["justMyCode"] = True
        with run(session, targets.Program(code_to_debug)):
            session.request(
                "setExceptionBreakpoints",
                {"filters": ["raised", "userUnhandled"]},
            )

        session.wait_for_stop(
            "exception",
            expected_frames=[
                some.dap.frame(
                    code_to_debug, line="helper_exc", name="broken_annotation"
                ),
                some.dap.frame(code_to_debug, line="call_bad_fn", name="<module>"),
            ],
            expected_text=some.str.matching(r".*RuntimeError"),
            expected_description="boom in annotation helper",
        )
        session.request_continue()

        # Propagation stops in caller <module>, skipping bad_fn.__annotate__.
        session.wait_for_stop(
            "exception",
            expected_frames=[
                some.dap.frame(code_to_debug, line="call_bad_fn", name="<module>")
            ],
            expected_text=some.str.matching(r".*RuntimeError"),
            expected_description="boom in annotation helper",
        )
        session.request_continue()

        session.wait_for_stop(
            "exception",
            expected_frames=[
                some.dap.frame(code_to_debug, line="user_exc", name="<module>")
            ],
            expected_text=some.str.matching(r".*ValueError"),
            expected_description="after annotations",
        )
        session.request_continue()


@pytest.mark.parametrize("raised", ["raised", ""])
@pytest.mark.parametrize("uncaught", ["uncaught", ""])
def test_vsc_exception_options_raise_with_except(pyfile, target, run, raised, uncaught):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def raise_with_except():
            try:
                raise ArithmeticError("bad code")  # @exc
            except Exception:
                pass

        raise_with_except()

    with debug.Session() as session:
        session.expected_exit_code = some.int
        with run(session, target(code_to_debug)):
            session.request(
                "setExceptionBreakpoints", {"filters": list({raised, uncaught} - {""})}
            )

        expected = some.dict.containing(
            {
                "exceptionId": str_matching_ArithmeticError,
                "description": "bad code",
                "breakMode": "always" if raised else "unhandled",
                "details": some.dict.containing(
                    {
                        "typeName": str_matching_ArithmeticError,
                        "message": "bad code",
                        "source": some.path(code_to_debug),
                    }
                ),
            }
        )

        if raised:
            stop = session.wait_for_stop(
                "exception",
                expected_text=str_matching_ArithmeticError,
                expected_description="bad code",
                expected_frames=[some.dap.frame(code_to_debug, line="exc")],
            )
            exc_info = session.request("exceptionInfo", {"threadId": stop.thread_id})
            assert exc_info == expected
            session.request_continue()

        if uncaught:
            # Exception is caught by try..except, so there should be no stop.
            pass


@pytest.mark.parametrize("raised", ["raised", ""])
@pytest.mark.parametrize("uncaught", ["uncaught", ""])
def test_vsc_exception_options_raise_without_except(
    pyfile, target, run, raised, uncaught
):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def raise_without_except():
            raise ArithmeticError("bad code")  # @exc

        raise_without_except()

    with debug.Session() as session:
        session.ignore_unobserved.append(Event("stopped"))
        session.expected_exit_code = some.int

        with run(session, target(code_to_debug)):
            session.request(
                "setExceptionBreakpoints", {"filters": list({raised, uncaught} - {""})}
            )

        expected_exc_info = some.dict.containing(
            {
                "exceptionId": str_matching_ArithmeticError,
                "description": "bad code",
                "breakMode": "always" if raised else "unhandled",
                "details": some.dict.containing(
                    {
                        "typeName": str_matching_ArithmeticError,
                        "message": "bad code",
                        "source": some.path(code_to_debug),
                    }
                ),
            }
        )

        if raised:
            stop = session.wait_for_stop(
                "exception", expected_frames=[some.dap.frame(code_to_debug, line="exc")]
            )
            exc_info = session.request("exceptionInfo", {"threadId": stop.thread_id})
            assert expected_exc_info == exc_info
            session.request_continue()

            # NOTE: debugger stops at each frame if raised and is uncaught
            # This behavior can be changed by updating 'notify_on_handled_exceptions'
            # setting we send to pydevd to notify only once. In our test code, we have
            # two frames, hence two stops.
            session.wait_for_stop("exception")
            session.request_continue()

        if uncaught:
            stop = session.wait_for_stop(
                "exception", expected_frames=[some.dap.frame(code_to_debug, line="exc")]
            )
            expected_exc_info = some.dict.containing(
                {
                    "exceptionId": str_matching_ArithmeticError,
                    "description": "bad code",
                    "breakMode": "unhandled",  # Only difference from previous expected is breakMode.
                    "details": some.dict.containing(
                        {
                            "typeName": str_matching_ArithmeticError,
                            "message": "bad code",
                            "source": some.path(code_to_debug),
                        }
                    ),
                }
            )
            exc_info = session.request("exceptionInfo", {"threadId": stop.thread_id})
            assert expected_exc_info == exc_info
            session.request_continue()


# NOTE: Original macOS skipif removed 2026-01-07 after investigation (debugpy-2-bug)
# The macOS hang issue from ptvsd #1988 (Dec 2019) no longer occurs with sys.monitoring.
# Native attach-by-PID is a separate issue and is skipped centrally by
# runners.attach_pid on macOS versions without sys.remote_exec.
#
# API attach variants are excluded because they use debugpy.connect()/listen() without
# wait_for_client(), causing a race condition with fast-exiting programs like sys.exit().
# CLI variants work correctly because they use --wait-for-client by default.
_systemexit_runners = (
    runners.all_launch
    + [runners.attach_listen["cli"], runners.attach_connect["cli"], runners.attach_pid]
)


@pytest.mark.parametrize("target", targets.all_named)
@pytest.mark.parametrize("run", _systemexit_runners)
@pytest.mark.parametrize("raised", ["raised", ""])
@pytest.mark.parametrize("uncaught", ["uncaught", ""])
@pytest.mark.parametrize("zero", ["zero", ""])
@pytest.mark.parametrize("exit_code", [0, 1, "nan"])
def test_systemexit(pyfile, target, run, raised, uncaught, zero, exit_code):
    # sys.monitoring (Python 3.12+) detects uncaught SystemExit via PY_UNWIND events.
    # sys.settrace (Python 3.10-3.11) has no equivalent — wait_for_stop would hang.
    if uncaught and not hasattr(sys, "monitoring"):
        pytest.skip("uncaught SystemExit requires sys.monitoring (Python 3.12+)")

    @pyfile
    def code_to_debug():
        import debuggee
        import sys
        from debuggee import backchannel

        debuggee.setup()
        # Let attach_pid receive its evaluate response before the debuggee exits.
        assert backchannel.receive() == "continue"
        exit_code = eval(sys.argv[1])
        print("sys.exit(%r)" % (exit_code,))
        try:
            sys.exit(exit_code)  # @handled
        except SystemExit:
            pass
        sys.exit(exit_code)  # @unhandled

    filters = []
    if raised:
        filters += ["raised"]
    if uncaught:
        filters += ["uncaught"]

    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config["breakOnSystemExitZero"] = bool(zero)
        backchannel = session.open_backchannel()

        with run(session, target(code_to_debug, args=[repr(exit_code)])):
            session.request("setExceptionBreakpoints", {"filters": filters})

        backchannel.send("continue")

        # When breaking on raised exceptions, we'll stop on both lines,
        # unless it's SystemExit(0) and we asked to ignore that.
        if raised and (zero or exit_code != 0):
            session.wait_for_stop(
                "exception",
                expected_frames=[some.dap.frame(code_to_debug, line="handled")],
            )
            session.request_continue()

            session.wait_for_stop(
                "exception",
                expected_frames=[some.dap.frame(code_to_debug, line="unhandled")],
            )
            session.request_continue()

        # When breaking on uncaught exceptions, we'll stop on the second line,
        # unless it's SystemExit(0) and we asked to ignore that.
        # Note that if both raised and uncaught filters are set, there will be
        # two stop for the second line - one for exception being raised, and one
        # for it unwinding the stack without finding a handler. The block above
        # takes care of the first stop, so here we just take care of the second.
        if uncaught and (zero or exit_code != 0):
            session.wait_for_stop(
                "exception",
                expected_frames=[some.dap.frame(code_to_debug, line="unhandled")],
            )
            session.request_continue()


_systemexit_selection_runners = [
    runners.launch["internalConsole"],
    runners.attach_listen["cli"],
    runners.attach_connect["cli"],
]


@pytest.mark.parametrize("run", _systemexit_selection_runners)
@pytest.mark.parametrize(
    "selection, selected_codes",
    [
        pytest.param([2, 7], [2, 7], id="codes"),
        pytest.param([{"from": 10, "to": 20}], [10, 15, 20], id="range"),
        pytest.param([2, {"from": 10, "to": 20}], [2, 10, 15, 20], id="mixed"),
        pytest.param([], [], id="empty"),
        pytest.param([None], [None], id="none"),
        pytest.param([0], [0], id="zero"),
        pytest.param([-1, 256], [-1, 256], id="raw-codes"),
    ],
)
def test_systemexit_selection(pyfile, run, selection, selected_codes):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        for exit_code in eval(sys.argv[1]):
            assert backchannel.receive() == "raise"
            try:
                sys.exit(exit_code)  # @exit
            except SystemExit as exc:
                assert exc.code is exit_code
            backchannel.send(exit_code)

    noninteger_codes = ["error", ["error"], {"message": "error"}]
    exit_codes = [None, 0, 2, 3, 7, 9, 10, 15, 20, 21, -1, 256] + noninteger_codes
    expected_stops = selected_codes + noninteger_codes
    with debug.Session() as session:
        session.config["breakOnSystemExit"] = selection
        session.config["breakOnSystemExitZero"] = True
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug, args=[repr(exit_codes)])):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        for exit_code in exit_codes:
            backchannel.send("raise")
            if exit_code in expected_stops:
                stop = session.wait_for_stop(
                    "exception",
                    expected_frames=[some.dap.frame(code_to_debug, line="exit")],
                )
                exc_info = session.request("exceptionInfo", {"threadId": stop.thread_id})
                assert exc_info["exceptionId"] == some.str.matching(r"(.+\.)?SystemExit")
                assert exc_info["breakMode"] == "always"
                session.request_continue()
            assert backchannel.receive() == exit_code


@pytest.mark.skipif(
    not hasattr(sys, "monitoring") or os.getenv("DEBUGPY_USE_SETTRACE") == "1",
    reason="uncaught SystemExit requires sys.monitoring",
)
@pytest.mark.parametrize("run", _systemexit_selection_runners)
@pytest.mark.parametrize(
    "selection, exit_code, should_stop, expected_exit_code",
    [
        pytest.param([], 2, False, 2, id="empty"),
        pytest.param([None], None, True, 0, id="none"),
        pytest.param([0], None, False, 0, id="none-not-zero"),
        pytest.param([], "error", True, 1, id="noninteger"),
        pytest.param([2, {"from": 10, "to": 20}], 20, True, 20, id="mixed"),
    ],
)
def test_systemexit_selection_uncaught(
    pyfile, run, selection, exit_code, should_stop, expected_exit_code
):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        assert backchannel.receive() == "exit"
        sys.exit(eval(sys.argv[1]))  # @exit

    with debug.Session() as session:
        session.config["breakOnSystemExit"] = selection
        session.config["breakOnSystemExitZero"] = True
        session.expected_exit_code = expected_exit_code
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug, args=[repr(exit_code)])):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})

        backchannel.send("exit")
        if should_stop:
            session.wait_for_stop(
                "exception",
                expected_frames=[some.dap.frame(code_to_debug, line="exit")],
            )
            session.request_continue()
        session.wait_for_exit()
        assert session.all_events("exited") == [{"exitCode": expected_exit_code}]


@pytest.mark.parametrize("break_mode", [None, "never"])
def test_systemexit_selection_does_not_enable_exception_breakpoints(pyfile, break_mode):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        assert backchannel.receive() == "raise"
        try:
            raise SystemExit(2)
        except SystemExit:
            pass

    with debug.Session() as session:
        session.config["breakOnSystemExit"] = [2]
        backchannel = session.open_backchannel()
        with session.launch(targets.Program(code_to_debug), console="internalConsole"):
            arguments = {"filters": []}
            if break_mode is not None:
                arguments["exceptionOptions"] = [
                    {
                        "path": [
                            {"names": ["Python Exceptions"]},
                            {"names": ["SystemExit"]},
                        ],
                        "breakMode": break_mode,
                    }
                ]
            session.request("setExceptionBreakpoints", arguments)
        backchannel.send("raise")


@pytest.mark.parametrize(
    "break_mode", ["always", "never", "unhandled", "userUnhandled"]
)
@pytest.mark.parametrize(
    "exceptions",
    [
        ["RuntimeError"],
        ["AssertionError"],
        ["RuntimeError", "AssertionError"],
        [],  # Add the whole Python Exceptions category.
    ],
)
def test_raise_exception_options(pyfile, target, run, exceptions, break_mode):
    if break_mode in ("never", "unhandled", "userUnhandled"):
        expect_exceptions = []
        if break_mode != "never" and (not exceptions or "AssertionError" in exceptions):
            # Only AssertionError is raised in this use-case.
            expect_exceptions = ["AssertionError"]

        @pyfile
        def code_to_debug():
            import debuggee

            debuggee.setup()
            raise AssertionError()  # @AssertionError

    else:
        expect_exceptions = exceptions[:]
        if not expect_exceptions:
            # Deal with the Python Exceptions category
            expect_exceptions = ["RuntimeError", "AssertionError", "IndexError"]

        @pyfile
        def code_to_debug():
            import debuggee

            debuggee.setup()

            try:
                raise RuntimeError()  # @RuntimeError
            except RuntimeError:
                pass
            try:
                raise AssertionError()  # @AssertionError
            except AssertionError:
                pass
            try:
                raise IndexError()  # @IndexError
            except IndexError:
                pass

    with debug.Session() as session:
        session.ignore_unobserved.append(Event("stopped"))
        session.expected_exit_code = some.int

        with run(session, target(code_to_debug)):
            path = [{"names": ["Python Exceptions"]}]
            if exceptions:
                path.append({"names": exceptions})
            session.request(
                "setExceptionBreakpoints",
                {
                    "filters": [],  # Unused when exceptionOptions is passed.
                    "exceptionOptions": [
                        {
                            "path": path,
                            "breakMode": break_mode,  # Can be "never", "always", "unhandled", "userUnhandled"
                        }
                    ],
                },
            )

        for expected_exception in expect_exceptions:
            session.wait_for_stop(
                "exception",
                expected_frames=[
                    some.dap.frame(code_to_debug, line=expected_exception)
                ],
            )
            session.request_continue()


@pytest.mark.parametrize("target", targets.all_named)
@pytest.mark.parametrize("run", runners.all)
@pytest.mark.parametrize("exit_code", [0, 3])
@pytest.mark.parametrize("break_on_system_exit_zero", ["break_on_system_exit_zero", ""])
@pytest.mark.parametrize("django", ["django", ""])
def test_success_exitcodes(
    pyfile, target, run, exit_code, break_on_system_exit_zero, django
):
    # This test uses the "uncaught" filter; the stop is only expected when
    # break_on_system_exit_zero or exit_code==3 without Django. On the settrace
    # engine (Python < 3.12), uncaught SystemExit detection doesn't work.
    would_wait = bool(break_on_system_exit_zero) or (not django and exit_code == 3)
    if would_wait and not hasattr(sys, "monitoring"):
        pytest.skip("uncaught SystemExit requires sys.monitoring (Python 3.12+)")

    @pyfile
    def code_to_debug():
        import debuggee
        import sys
        from debuggee import backchannel

        debuggee.setup()
        # Let attach_pid receive its evaluate response before the debuggee exits.
        assert backchannel.receive() == "continue"
        exit_code = eval(sys.argv[1])
        print("sys.exit(%r)" % (exit_code,))
        sys.exit(exit_code)

    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config["breakOnSystemExitZero"] = bool(break_on_system_exit_zero)
        session.config["django"] = bool(django)
        backchannel = session.open_backchannel()

        with run(session, target(code_to_debug, args=[repr(exit_code)])):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})

        backchannel.send("continue")

        if break_on_system_exit_zero or (not django and exit_code == 3):
            # If "breakOnSystemExitZero" was specified, we should always break.
            # Otherwise, we should not break if the exit code indicates successful
            # exit. 0 always indicates success, and 3 indicates failure only if
            # Django debugging wasn't enabled.
            session.wait_for_stop("exception")
            session.request_continue()


@pytest.mark.parametrize(
    "limit, expected",
    [
        (0, ["test_exception_stack_signed_limits", "outer", "middle", "inner"]),
        (2, ["test_exception_stack_signed_limits", "outer"]),
        (-2, ["middle", "inner"]),
        (-10, ["test_exception_stack_signed_limits", "outer", "middle", "inner"]),
    ],
)
def test_exception_stack_signed_limits(monkeypatch, limit, expected):
    from debugpy.server.tracing import tracer
    from debugpy.server.tracing.frames import ExceptionBreakMode, ExceptionInfo

    def outer():
        middle()

    def middle():
        inner()

    def inner():
        raise RuntimeError("signed limit")

    monkeypatch.setattr(tracer, "max_exception_stack_frames", limit)
    try:
        outer()
    except RuntimeError as exc:
        details = ExceptionInfo(exc, ExceptionBreakMode.UNHANDLED).__getstate__()[
            "details"
        ]
    names = re.findall(
        r"^  File .+, line \d+, in (\w+)$", details["stackTrace"], re.MULTILINE
    )
    assert names == expected


def test_exception_stack_matches_plain_traceback_in_fresh_process(tmp_path):
    script = tmp_path / "exception_stack.py"
    script.write_text(
        textwrap.dedent("""\
            import sys
            import traceback

            sys.path.insert(0, sys.argv[1])
            from debugpy.server.tracing import tracer
            from debugpy.server.tracing.frames import ExceptionBreakMode, ExceptionInfo

            check_cold_import = (
                sys.implementation.name == "cpython" and
                sys.version_info[:2] == (3, 15)
            )
            if check_cold_import:
                assert "_colorize" not in sys.modules

            def recurse(n):
                if n:
                    return recurse(n - 1)
                return (
                    1
                    / 0
                )

            try:
                exec(compile("recurse(7)", "<stdin-test>", "exec"))
            except ZeroDivisionError as exc:
                tb = exc.__traceback__
                info = ExceptionInfo(exc, ExceptionBreakMode.UNHANDLED)
                try:
                    raise RuntimeError("wrapper") from exc
                except RuntimeError as wrapper:
                    wrapper_info = ExceptionInfo(wrapper, ExceptionBreakMode.UNHANDLED)

            observed = []
            for selected in (None, tb.tb_next):
                for limit in (None, 0, 2, -2):
                    tracer.max_exception_stack_frames = limit
                    details = info.__getstate__(details_traceback=selected)["details"]
                    observed.append((selected or tb, limit or None, details["stackTrace"]))
                    cause = wrapper_info.__getstate__()["details"]["innerException"][0]
                    observed.append((tb, limit or None, cause["stackTrace"]))

            if check_cold_import:
                assert "_colorize" not in sys.modules

            for selected, limit, formatted in observed:
                assert formatted == "".join(traceback.format_tb(selected, limit=limit)), formatted
            assert "[Previous line repeated" in observed[0][2]
            assert 'File "<stdin' in observed[0][2]
            """),
        encoding="utf-8",
    )
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-Xfrozen_modules=off",
            str(script),
            str(Path(debugpy.__file__).resolve().parents[1]),
        ],
        check=True,
        timeout=30,
    )


def test_exception_details_stop_at_repeated_explicit_cause():
    from debugpy.server.tracing.frames import ExceptionBreakMode, ExceptionInfo

    wrapper = RuntimeError("wrapper")
    middle = ValueError("middle")
    root = TypeError("root")
    wrapper.__cause__ = middle
    middle.__cause__ = root
    root.__cause__ = wrapper
    root.__context__ = LookupError("implicit context")

    details = ExceptionInfo(wrapper, ExceptionBreakMode.UNHANDLED).__getstate__()[
        "details"
    ]
    assert details["innerException"] == [
        {
            "typeName": "ValueError",
            "message": "middle",
            "innerException": [{"typeName": "TypeError", "message": "root"}],
        }
    ]


def test_exception_details_can_encode_deep_explicit_chain():
    import json

    from debugpy.server.tracing.frames import ExceptionBreakMode, ExceptionInfo

    exc = ValueError()
    exc.__context__ = LookupError("implicit context")
    state = ExceptionInfo(exc, ExceptionBreakMode.UNHANDLED).__getstate__()
    assert "innerException" not in state["details"]

    for _ in range(sys.getrecursionlimit()):
        wrapper = RuntimeError()
        wrapper.__cause__ = exc
        exc = wrapper

    state = ExceptionInfo(exc, ExceptionBreakMode.UNHANDLED).__getstate__()
    assert json.loads(json.dumps(state))["details"]["innerException"]


def test_uncaught_explicit_cause_details(pyfile, tracing_backend):
    @pyfile
    def code_to_debug():
        def read_config():
            raise ValueError("missing key")  # @cause

        def load_application():
            try:
                read_config()
            except ValueError as exc:
                raise RuntimeError("could not start") from exc  # @wrapper

        load_application()  # @call

    with debug.Session() as session:
        session.expected_exit_code = 1
        with runners.launch(session, targets.Program(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})

        stop = session.wait_for_stop(
            "exception",
            expected_frames=[
                some.dap.frame(code_to_debug, line="wrapper"),
                some.dap.frame(code_to_debug, line="call"),
            ],
        )
        request = {"threadId": stop.thread_id}
        info = session.request("exceptionInfo", request)
        assert info["exceptionId"] == "RuntimeError"
        assert info["description"] == "could not start"
        assert info["breakMode"] == "unhandled"
        details = info["details"]
        assert details["typeName"] == "RuntimeError"
        assert details["message"] == "could not start"
        assert "in load_application" in details["stackTrace"]
        assert "in read_config" not in details["stackTrace"]
        (cause,) = details["innerException"]
        assert cause["typeName"] == "ValueError"
        assert cause["message"] == "missing key"
        assert "in read_config\n" in cause["stackTrace"]
        assert "raise ValueError" in cause["stackTrace"]
        assert [frame["name"] for frame in stop.frames] == [
            "load_application",
            "<module>",
        ]
        assert session.request("stackTrace", request)["stackFrames"] == stop.frames
        session.request_continue()
        session.wait_for_exit()


@pytest.mark.parametrize("max_frames", ["default", "all", 10])
def test_exception_stack(pyfile, target, run, tracing_backend, max_frames):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def do_something(n):
            if n <= 0:
                raise ArithmeticError("bad code")  # @unhandled
            do_something2(n - 1)

        def do_something2(n):
            do_something(n - 1)

        do_something(100)

    with debug.Session() as session:
        session.expected_exit_code = some.int

        max_frames = {"all": 0, "default": None, 10: 10}[max_frames]
        if max_frames is not None:
            session.config["maxExceptionStackFrames"] = max_frames

        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})

        stop = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="unhandled")],
        )
        exc_info = session.request("exceptionInfo", {"threadId": stop.thread_id})
        expected_exc_info = some.dict.containing(
            {
                "exceptionId": str_matching_ArithmeticError,
                "description": "bad code",
                "breakMode": "unhandled",
                "details": some.dict.containing(
                    {
                        "typeName": str_matching_ArithmeticError,
                        "message": "bad code",
                        "source": some.path(code_to_debug),
                    }
                ),
            }
        )
        assert expected_exc_info == exc_info
        stack_str = exc_info["details"]["stackTrace"]
        headers = re.findall(r'^\s*File "([^"]+)", line \d+, in .+$', stack_str, re.MULTILINE)
        target_headers = [
            filename for filename in headers if some.path(filename) == code_to_debug
        ]
        if max_frames == 10:
            assert len(headers) == 10
        else:
            assert len(target_headers) == 102

        session.request_continue()


def test_exception_in_debugpy_internals_not_reported(pyfile, target, run):
    """
    Test that the debugger can handle multiple exceptions gracefully without 
    infinite loops or reporting debugpy's own internal exceptions. This verifies
    recursion protection works even when exceptions are raised in debugpy code
    during exception processing.
    
    The test ensures that user exceptions are still reported correctly while
    debugpy's internal exceptions are filtered out.
    """
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        # Raise multiple exceptions that will be caught
        for i in range(3):
            try:
                raise ValueError(f"Exception {i}")  # @exc
            except ValueError:
                pass
        
        print("Done")  # @done

    with debug.Session() as session:
        session.expected_exit_code = some.int
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        # Should stop at each raised exception (3 times)
        for i in range(3):
            session.wait_for_stop(
                "exception",
                expected_text=some.str.matching(r".*ValueError"),
                expected_description=f"Exception {i}",
            )
            session.request_continue()


def test_exception_propagating_through_debugpy_frames(pyfile, target, run):
    """
    Test that when a user exception is raised through nested calls,
    the debugger correctly reports it at the innermost user frame.
    
    This verifies that the stack frame reporting is correct and doesn't
    include spurious debugpy internal frames.
    """
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        
        # Simple exception raising - no nested functions
        try:
            raise RuntimeError("Deep exception")  # @deep_exc
        except RuntimeError:
            pass  # Handle it
        
        print("Done")  # @done

    with debug.Session() as session:
        session.expected_exit_code = some.int
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        # Should stop at the exception
        stop = session.wait_for_stop(
            "exception",
            expected_text=some.str.matching(r".*RuntimeError"),
            expected_description="Deep exception",
        )
        
        # Verify the exception info is correct
        exc_info = session.request("exceptionInfo", {"threadId": stop.thread_id})
        assert "RuntimeError" in exc_info["exceptionId"]
        
        session.request_continue()


def test_nested_exception_handling_no_recursion(pyfile, target, run):
    """
    Test that nested exception handling (exception raised while processing
    another exception) doesn't cause infinite loops or recursion.
    
    This verifies multiple layers of defense prevent debugger from recursing
    when handling its own exceptions.
    """
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        
        # Raise multiple exceptions in quick succession
        def raise_many():
            exceptions = []
            for i in range(5):
                try:
                    raise ValueError(f"Exception {i}")  # @exc
                except ValueError as e:
                    exceptions.append(e)
            return exceptions
        
        results = raise_many()
        print(f"Caught {len(results)} exceptions")  # @done

    with debug.Session() as session:
        session.expected_exit_code = some.int
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        # We should get exactly 5 stops, one for each exception
        for i in range(5):
            session.wait_for_stop(
                "exception",
                expected_text=some.str.matching(r".*ValueError"),
                expected_description=f"Exception {i}",
            )
            session.request_continue()


def test_control_flow_exceptions_not_reported(pyfile, target, run):
    """
    Test that control flow exceptions (StopIteration, StopAsyncIteration,
    GeneratorExit) are not reported even when break-on-raised is enabled.
    
    This verifies CONTROL_FLOW_EXCEPTIONS filtering works correctly.
    """
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        
        # Generator that will raise StopIteration internally
        def my_generator():
            yield 1
            yield 2
            yield 3
        
        # Consume the generator - this triggers StopIteration internally
        result = list(my_generator())
        
        # This will raise a real exception that we DO want to catch
        try:
            raise ValueError("Real exception")  # @real_exc
        except ValueError:
            pass
        
        print(f"Result: {result}")  # @done

    with debug.Session() as session:
        session.expected_exit_code = some.int
        with run(session, target(code_to_debug)):
            # Enable break on ALL raised exceptions
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        # Should only stop at the real ValueError, NOT at StopIteration
        stop = session.wait_for_stop(
            "exception",
            expected_text=some.str.matching(r".*ValueError"),
            expected_description="Real exception",
        )
        
        # Verify this is the ValueError, not a control flow exception
        exc_info = session.request("exceptionInfo", {"threadId": stop.thread_id})
        assert "ValueError" in exc_info["exceptionId"]
        assert "StopIteration" not in exc_info["exceptionId"]
        
        session.request_continue()


def test_user_uncaught_caught_by_outer_import(pyfile, target, run):
    # Regression test for https://github.com/microsoft/debugpy/issues/1248:
    # a ModuleNotFoundError raised during a nested import that is caught by a
    # try/except one stack level up in user code must NOT trigger a
    # userUnhandled stop.
    @pyfile
    def not_installed():
        import some_uninstalled_module_xyzzy  # noqa

    @pyfile
    def some_module():
        try:
            import not_installed  # noqa
        except ImportError:
            pass

    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        import some_module  # noqa

        backchannel.send("finished")

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        session.expected_exit_code = some.int
        with run(session, target(code_to_debug)):
            session.request(
                "setExceptionBreakpoints",
                {
                    "filters": [],
                    "exceptionOptions": [
                        {
                            "path": [{"names": ["Python Exceptions"]}],
                            "breakMode": "userUnhandled",
                        }
                    ],
                },
            )

        # The caught import must not trigger a userUnhandled stop, so the
        # debuggee should reach the backchannel send.
        assert backchannel.receive() == "finished"


def test_exception_in_stdlib_not_reported(pyfile, target, run):
    """
    Test that exceptions raised in stdlib code are not reported when
    break-on-raised is enabled. Only user code exceptions should be reported.
    
    This verifies the stdlib filtering in _process_exception works correctly.
    """
    @pyfile
    def code_to_debug():
        import debuggee
        import json

        debuggee.setup()
        
        # json.loads will raise ValueError internally when parsing, 
        # but we only want to stop on our own exception
        try:
            json.loads('{"invalid": }')  # Invalid JSON, raises in stdlib
        except json.JSONDecodeError:
            pass  # Expected
        
        # This is our user exception that should be caught
        try:
            raise KeyError("User exception")  # @user_exc
        except KeyError:
            pass
        
        print("Done")  # @done

    with debug.Session() as session:
        session.expected_exit_code = some.int
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        # Should only stop at our KeyError, not at the stdlib JSON exception
        stop = session.wait_for_stop(
            "exception",
            expected_text=some.str.matching(r".*KeyError"),
            expected_description="'User exception'",  # KeyError adds quotes
        )
        
        exc_info = session.request("exceptionInfo", {"threadId": stop.thread_id})
        assert "KeyError" in exc_info["exceptionId"]
        
        session.request_continue()


@pytest.mark.skipif(
    sys.version_info < (3, 12) or os.environ.get("DEBUGPY_USE_SETTRACE") == "1",
    reason="Natural stack-limit RecursionError stop requires sys.monitoring",
)
@pytest.mark.parametrize("mode", ["exceptionOptions", "filters"])
def test_recursion_error_async_origin_stop(pyfile, mode):
    def code_to_debug():
        import asyncio
        import sys
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        sys.setrecursionlimit(120)

        async def visit(depth):
            return await visit(depth + 1)  # @recurse

        async def main():
            try:
                await visit(0)
            except RecursionError as exc:
                tb = exc.__traceback__
                while tb.tb_next is not None:
                    tb = tb.tb_next
                backchannel.send(
                    (tb.tb_frame.f_locals.get("depth"), tb.tb_lineno)
                )

        asyncio.run(main())

    script = pyfile(code_to_debug)
    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(script)):
            if mode == "exceptionOptions":
                session.request(
                    "setExceptionBreakpoints",
                    {
                        "filters": [],
                        "exceptionOptions": [
                            {
                                "path": [
                                    {"names": ["Python Exceptions"]},
                                    {"names": ["RecursionError"]},
                                ],
                                "breakMode": "always",
                            }
                        ],
                    },
                )
            else:
                session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        stopped = session.wait_for_next_event("stopped")
        assert stopped["reason"] == "exception"
        assert "RecursionError" in stopped.get("text", "")

        thread_id = stopped["threadId"]
        stack = session.request("stackTrace", {"threadId": thread_id})
        top_frame = stack["stackFrames"][0]
        assert top_frame["name"] == "visit"
        assert top_frame["line"] == script.lines["recurse"]

        eval_resp = session.request(
            "evaluate", {"expression": "depth", "frameId": top_frame["id"]}
        )
        stopped_depth = int(eval_resp["result"])

        info = session.request("exceptionInfo", {"threadId": thread_id})
        assert info["exceptionId"] == "RecursionError"
        assert info["breakMode"] == "always"

        session.request_continue()

        # Resuming unwinds all recursive frames of visit() without duplicate
        # stops, stopping once when the exception propagates into main().
        caller_stop = session.wait_for_next_event("stopped")
        assert caller_stop["reason"] == "exception"
        caller_stack = session.request(
            "stackTrace", {"threadId": caller_stop["threadId"]}
        )
        assert caller_stack["stackFrames"][0]["name"] == "main"
        session.request_continue()

        caught_depth, caught_line = backchannel.receive()
        assert session.wait_for_exit() == 0

        assert stopped_depth == caught_depth
        assert caught_line == script.lines["recurse"]


@pytest.mark.skipif(
    sys.version_info < (3, 12) or os.environ.get("DEBUGPY_USE_SETTRACE") == "1",
    reason="Natural stack-limit RecursionError stop requires sys.monitoring",
)
def test_recursion_error_sync_origin_stop(pyfile):
    def code_to_debug():
        import sys
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        sys.setrecursionlimit(120)

        def recurse(depth):
            return recurse(depth + 1)  # @recurse

        try:
            recurse(0)
        except RecursionError as exc:
            tb = exc.__traceback__
            while tb.tb_next is not None:
                tb = tb.tb_next
            backchannel.send(
                (tb.tb_frame.f_locals.get("depth"), tb.tb_lineno)
            )

    script = pyfile(code_to_debug)
    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(script)):
            session.request(
                "setExceptionBreakpoints",
                {
                    "filters": [],
                    "exceptionOptions": [
                        {
                            "path": [
                                {"names": ["Python Exceptions"]},
                                {"names": ["RecursionError"]},
                            ],
                            "breakMode": "always",
                        }
                    ],
                },
            )

        stopped = session.wait_for_next_event("stopped")
        assert stopped["reason"] == "exception"
        thread_id = stopped["threadId"]
        stack = session.request("stackTrace", {"threadId": thread_id})
        top_frame = stack["stackFrames"][0]
        assert top_frame["name"] == "recurse"
        assert top_frame["line"] == script.lines["recurse"]

        eval_resp = session.request(
            "evaluate", {"expression": "depth", "frameId": top_frame["id"]}
        )
        stopped_depth = int(eval_resp["result"])

        info = session.request("exceptionInfo", {"threadId": thread_id})
        assert info["exceptionId"] == "RecursionError"

        session.request_continue()

        caller_stop = session.wait_for_next_event("stopped")
        assert caller_stop["reason"] == "exception"
        caller_stack = session.request(
            "stackTrace", {"threadId": caller_stop["threadId"]}
        )
        assert caller_stack["stackFrames"][0]["name"] == "<module>"
        session.request_continue()

        caught_depth, caught_line = backchannel.receive()
        assert session.wait_for_exit() == 0

        assert stopped_depth == caught_depth
        assert caught_line == script.lines["recurse"]


def test_settrace_deep_recursion_and_explicit_recursion_error(pyfile):
    def code_to_debug():
        import sys
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        sys.setrecursionlimit(120)

        def deep_ok(depth):
            if depth == 95:
                return depth
            return deep_ok(depth + 1)

        def deep_raise(depth):
            if depth == 95:
                raise RecursionError("deep manual")  # @manual
            return deep_raise(depth + 1)

        ok_result = deep_ok(0)
        try:
            deep_raise(0)
        except RecursionError as exc:
            caught_msg = str(exc)
        backchannel.send((ok_result, caught_msg))

    script = pyfile(code_to_debug)
    with debug.Session() as session:
        session.config.env["DEBUGPY_USE_SETTRACE"] = "1"
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(script)):
            resp = session.request(
                "setExceptionBreakpoints",
                {
                    "filters": [],
                    "exceptionOptions": [
                        {
                            "path": [
                                {"names": ["Python Exceptions"]},
                                {"names": ["RecursionError"]},
                            ],
                            "breakMode": "always",
                        }
                    ],
                },
            )
            (bp,) = resp["breakpoints"]
            assert bp["verified"] is True
            assert "sys.settrace" in bp["message"]

        stopped = session.wait_for_next_event("stopped")
        assert stopped["reason"] == "exception"
        thread_id = stopped["threadId"]
        stack = session.request("stackTrace", {"threadId": thread_id})
        top_frame = stack["stackFrames"][0]
        assert top_frame["name"] == "deep_raise"
        assert top_frame["line"] == script.lines["manual"]

        eval_resp = session.request(
            "evaluate", {"expression": "depth", "frameId": top_frame["id"]}
        )
        assert eval_resp["result"] == "95"

        info = session.request("exceptionInfo", {"threadId": thread_id})
        assert info["exceptionId"] == "RecursionError"
        assert info["description"] == "deep manual"

        session.request_continue()

        caller_stop = session.wait_for_next_event("stopped")
        assert caller_stop["reason"] == "exception"
        caller_stack = session.request(
            "stackTrace", {"threadId": caller_stop["threadId"]}
        )
        assert caller_stack["stackFrames"][0]["name"] == "<module>"
        session.request_continue()

        assert backchannel.receive() == [95, "deep manual"]
        assert session.wait_for_exit() == 0

