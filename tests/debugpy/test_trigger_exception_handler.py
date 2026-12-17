# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest

from tests import debug
from tests.debug import runners, targets
from tests.patterns import some
from tests.timeline import Event


@pytest.mark.parametrize("argument", ["current", "exception", "exc_info"])
def test_trigger_exception_handler_accepts_supported_inputs(
    pyfile, target, run, argument
):
    @pyfile
    def code_to_debug():
        import os
        import sys

        import debuggee
        import debugpy

        debuggee.setup()

        def risky_operation():
            raise ValueError("something went wrong")  # @raise

        argument = os.environ["TEST_TRIGGER_ARGUMENT"]
        try:
            risky_operation()
        except ValueError as exc:
            if argument == "current":
                debugpy.trigger_exception_handler()
            elif argument == "exception":
                debugpy.trigger_exception_handler(exc)
            else:
                exc_info = sys.exc_info()

        if argument == "exc_info":
            debugpy.trigger_exception_handler(exc_info)

    with debug.Session() as session:
        session.config.env["TEST_TRIGGER_ARGUMENT"] = argument
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})

        stop = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="raise")],
        )
        exc_info = session.request(
            "exceptionInfo", {"threadId": stop.thread_id}
        )
        assert exc_info == some.dict.containing(
            {
                "exceptionId": some.str.matching(r"(.+\.)?ValueError"),
                "description": "something went wrong",
                "breakMode": "unhandled",
            }
        )
        session.request_continue()


def test_trigger_exception_handler_respects_uncaught_filter(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()

        try:
            raise ValueError("something went wrong")
        except ValueError:
            debugpy.trigger_exception_handler()

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": []})

        occurrence = session.wait_for_next(Event("stopped") | Event("terminated"))
        assert occurrence.event == "terminated"


def test_trigger_exception_handler_can_repeat_same_exception(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()

        try:
            raise ValueError("something went wrong")  # @raise
        except ValueError as exc:
            debugpy.trigger_exception_handler(exc)
            debugpy.trigger_exception_handler(exc)

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request(
                "setExceptionBreakpoints",
                {"filters": ["uncaught"]},
            )

        for _ in range(2):
            session.wait_for_stop(
                "exception",
                expected_frames=[some.dap.frame(code_to_debug, line="raise")],
            )
            session.request_continue()


def test_trigger_exception_handler_respects_trace_this_thread(pyfile, target, run):
    """An opted-out thread must not stop in trigger_exception_handler()."""

    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()

        debugpy.trace_this_thread(False)
        try:
            raise ValueError("something went wrong")
        except ValueError:
            debugpy.trigger_exception_handler(as_uncaught=False)

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": []})

        occurrence = session.wait_for_next(Event("stopped") | Event("terminated"))
        assert occurrence.event == "terminated"


def test_trigger_exception_handler_can_force_stop(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()

        try:
            raise ValueError("something went wrong")  # @raise
        except ValueError:
            debugpy.trigger_exception_handler(as_uncaught=False)

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": []})

        stop = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="raise")],
        )
        exc_info = session.request(
            "exceptionInfo", {"threadId": stop.thread_id}
        )
        assert exc_info["breakMode"] == "unhandled"
        session.request_continue()


def test_trigger_exception_handler_restores_tracing(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()

        try:
            raise ValueError("something went wrong")
        except ValueError:
            debugpy.trigger_exception_handler(as_uncaught=False)

        print("check here")  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": []})
            session.set_breakpoints(code_to_debug, ["bp"])

        session.wait_for_stop("exception")
        session.request_continue()
        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="bp")],
        )
        session.request_continue()


def test_trigger_exception_handler_no_op_and_invalid_paths(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        import debugpy

        debuggee.setup()

        try:
            debugpy.trigger_exception_handler("not an exception")
            sys.exit(1)
        except ValueError:
            pass

        debugpy.trigger_exception_handler()
        debugpy.trigger_exception_handler(ValueError("never raised"))

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": []})

        occurrence = session.wait_for_next(Event("stopped") | Event("terminated"))
        assert occurrence.event == "terminated"


def test_trigger_exception_handler_uses_historical_traceback_lines(
    pyfile, target, run
):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        import debugpy

        debuggee.setup()

        def inner():
            raise ValueError("something went wrong")  # @raise

        def outer():
            inner()  # @call

        try:
            outer()  # @outer
        except ValueError:
            exc_info = sys.exc_info()

        debugpy.trigger_exception_handler(exc_info, as_uncaught=False)

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": []})

        session.wait_for_stop(
            "exception",
            expected_frames=[
                some.dap.frame(code_to_debug, line="raise"),
                some.dap.frame(code_to_debug, line="call"),
                some.dap.frame(code_to_debug, line="outer"),
            ],
        )
        session.request_continue()


@pytest.mark.parametrize("as_uncaught", [True, False])
def test_trigger_exception_handler_preserves_exception_local(
    pyfile, target, run, as_uncaught
):
    @pyfile
    def code_to_debug():
        import os
        import sys

        import debuggee
        import debugpy

        debuggee.setup()

        def risky_operation():
            __exception__ = "user sentinel"  # noqa: F841
            raise ValueError("something went wrong")

        try:
            risky_operation()
        except ValueError:
            debugpy.trigger_exception_handler(
                as_uncaught=os.environ["TEST_AS_UNCAUGHT"] == "1"
            )
            tb = sys.exc_info()[2]
            while tb.tb_next is not None:
                tb = tb.tb_next
            assert tb.tb_frame.f_locals["__exception__"] == "user sentinel"

    with debug.Session() as session:
        session.config.env["TEST_AS_UNCAUGHT"] = "1" if as_uncaught else "0"
        with run(session, target(code_to_debug)):
            session.request(
                "setExceptionBreakpoints",
                {"filters": ["uncaught"] if as_uncaught else []},
            )

        session.wait_for_stop("exception")
        session.request_continue()


@pytest.mark.parametrize("run", [runners.launch["internalConsole"]])
@pytest.mark.parametrize(
    "enabled, failure",
    [
        pytest.param(True, "assertion", id="opt-in-failure"),
        pytest.param(True, "helper", id="opt-in-pytest-fail"),
        pytest.param(False, "assertion", id="default-failure"),
        pytest.param(True, None, id="opt-in-success"),
    ],
)
def test_pytest_failure_stop(pyfile, tmp_path, run, enabled, failure):
    @pyfile
    def test_suite():
        import os

        import pytest

        def test_outcome():
            try:
                raise LookupError("expected and caught")
            except LookupError:
                result = "caught"

            failure = os.environ["PYTEST_FAILURE_MODE"]
            if failure == "helper":
                pytest.fail("explicit failure")  # @helper_failure
            expected = "wrong" if failure == "assertion" else "caught"
            assert result == expected  # @assertion_failure

        @pytest.mark.xfail(reason="expected failure")
        def test_expected_failure():
            raise ValueError("expected by pytest")

    config = tmp_path / "pytest.ini"
    config.write_text("[pytest]\n", encoding="utf-8")
    args = ["-q", "-c", str(config), "--noconftest", str(test_suite)]
    if enabled:
        args += ["-p", "debugpy.pytest_plugin"]

    fails = failure is not None
    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config["redirectOutput"] = True
        session.config.env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        session.config.env["PYTEST_ADDOPTS"] = ""
        session.config.env["PYTEST_FAILURE_MODE"] = failure or ""
        with run(session, targets.Module(name="pytest", args=args)):
            session.request("setExceptionBreakpoints", {"filters": []})

        if enabled and fails:
            stop = session.wait_for_stop(
                "exception",
                expected_frames=[
                    some.dap.frame(
                        test_suite, line=f"{failure}_failure", name="test_outcome"
                    )
                ],
            )
            assert session.get_variable("result", stop.frame_id)["value"] == "'caught'"
            session.request_continue()

        occurrence = session.wait_for_next(Event("stopped") | Event("terminated"))
        assert occurrence.event == "terminated"
        assert session.exit_code == (1 if fails else 0)
        stdout = session.output("stdout")
        assert ("1 failed" if fails else "1 passed") in stdout
        assert "1 xfailed" in stdout
