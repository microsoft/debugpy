# -*- coding: utf-8 -*-
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest
import os
import re
import sys
import sysconfig
from pathlib import Path

import debugpy
import psutil
import tests
from tests import debug, test_data, timeline
from tests.debug import runners, targets
from tests.patterns import some
from debugpy.common import json, messaging

bp_root = test_data / "bp"
TRACING_BACKEND_RUNNERS = runners.with_tracing_backends(
    runners.all_launch + runners.all_attach_socket
    if tests.full
    else [runners.launch, runners.attach_connect["cli"]]
)


if not tests.full:

    @pytest.fixture(params=[runners.launch, runners.attach_connect["cli"]])
    def run(request):
        return request.param


@pytest.mark.parametrize("target", targets.all_named)
def test_path_with_ampersand(target, run):
    test_py = bp_root / "a&b" / "test.py"

    with debug.Session() as session:
        with run(session, target(test_py)):
            session.set_breakpoints(test_py, ["two"])

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(test_py, line="two")]
        )
        session.request_continue()


@pytest.mark.parametrize("target", targets.all_named)
def test_path_with_unicode(target, run):
    test_py = bp_root / "ನನ್ನ_ಸ್ಕ್ರಿಪ್ಟ್.py"

    with debug.Session() as session:
        with run(session, target(test_py)):
            session.set_breakpoints(test_py, ["bp"])

        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(test_py, name="ಏನಾದರೂ_ಮಾಡು", line="bp")],
        )
        session.request_continue()


@pytest.mark.skipif(
    os.getenv("DEBUGPY_TEST_NON_LATIN_PATHS") != "1",
    reason="requires the non-Latin checkout and installed-wheel CI layout",
)
def test_non_latin_install_paths():
    checkout = Path(__file__).resolve().parents[2]
    install = Path(sys.prefix).resolve()
    package = Path(debugpy.__file__).resolve()
    purelib = Path(sysconfig.get_path("purelib")).resolve()
    assert checkout.name == os.environ["CHECKOUT_PATH"] and not checkout.name.isascii()
    assert install.name == os.environ["VENV_NAME"] and not install.name.isascii()
    assert purelib.is_relative_to(install), purelib
    assert package == purelib / "debugpy" / "__init__.py", package

    program = test_data / "bp" / "report_paths.py"
    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with runners.launch["internalConsole"](
            session, targets.Program(program), cwd=str(checkout)
        ):
            (bp,) = session.set_breakpoints(program, ["bp"])
            assert bp["verified"]

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(program, line="bp")]
        )
        loaded, source, cwd, pid = backchannel.receive()
        assert Path(loaded).resolve() == package
        assert Path(source).resolve() == Path(str(program)).resolve()
        assert Path(cwd).resolve() == checkout
        debuggee = psutil.Process(pid)
        adapter = session.adapter
        assert package.parent / "adapter" in {
            path.resolve()
            for arg in adapter.cmdline()
            if (path := Path(arg)).is_absolute()
        }
        session.request_continue()
        session.wait_for_exit()
        assert session.exit_code == 0

    assert adapter.poll() == 0
    assert not debuggee.is_running()


@pytest.mark.parametrize("target", targets.all_named)
def test_breakpoint_in_user_module_shadowing_stdlib(target, run):
    # Regression for https://github.com/microsoft/debugpy/issues/1887: a user
    # submodule named "io.py" (whose basename shadows a stdlib module) must still
    # be traced and have its breakpoints honored. Old debugpy skipped any such
    # file via pydevd's DONT_TRACE['io.py'] = LIB_FILE basename blocklist, so
    # breakpoints in a project's own mypackage/io.py were silently dropped on
    # Python 3.12+. debugpy2 has no basename blocklist - it only declines to
    # trace its own package directory - so the breakpoint binds normally.
    test_root = test_data / "bp_io_shadow"
    main_py = test_root / "main.py"
    io_py = test_root / "mypackage" / "io.py"

    with debug.Session() as session:
        with run(session, target(main_py)):
            session.set_breakpoints(io_py, ["bp"])

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(io_py, line="bp")]
        )
        session.request_continue()


@pytest.mark.parametrize("target", targets.all_named)
def test_breakpoint_in_path_with_zip_segment(target, run):
    # Regression for https://github.com/microsoft/debugpy/issues/1964: a normal
    # directory whose name contains ".zip_" (it is a folder, not an archive) must
    # be treated as a literal filesystem path. Old debugpy rewrote path segments
    # around ".zip", so the reported source path no longer matched on disk, source
    # lookup failed, and breakpoints stayed unresolved. debugpy2 does no such
    # zip-path rewriting, so the breakpoint binds normally.
    test_py = test_data / "archive.zip_" / "script.py"

    with debug.Session() as session:
        with run(session, target(test_py)):
            session.set_breakpoints(test_py, ["bp"])

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(test_py, line="bp")]
        )
        session.request_continue()


@pytest.mark.parametrize("target", targets.all_named)
@pytest.mark.parametrize(
    "run,tracing_backend",
    TRACING_BACKEND_RUNNERS,
    indirect=["run", "tracing_backend"],
)
def test_hit_breakpoint_ids_reported(pyfile, target, run, tracing_backend):
    # Regression for https://github.com/microsoft/debugpy/issues/1366: the
    # "stopped" event with reason "breakpoint" must include "hitBreakpointIds"
    # listing the DAP id(s) of the breakpoint(s) that triggered the stop, so
    # clients can correlate a stop with the specific breakpoint that was hit.
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        print("first")  # @first
        print("second")  # @second

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            breakpoints = session.set_breakpoints(code_to_debug, ["second", "first"])

        for marker, bp in zip(("first", "second"), reversed(breakpoints)):
            stop = session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(code_to_debug, line=marker)],
            )
            assert stop.body("hitBreakpointIds", json.array()) == [bp("id", int)]
            session.request_continue()


@pytest.mark.parametrize("command", ["next", "programmatic"])
@pytest.mark.parametrize(
    "run,tracing_backend",
    TRACING_BACKEND_RUNNERS,
    indirect=["run", "tracing_backend"],
)
def test_hit_breakpoint_ids_cleared(pyfile, run, tracing_backend, command):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()
        value = 1  # @registered
        value += 1  # @step
        debugpy.breakpoint()
        assert value == 2  # @programmatic

    with debug.Session() as session:
        with run(session, targets.Program(code_to_debug)):
            bp = session.set_breakpoints(code_to_debug, ["registered"])[0]
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="registered")],
        )
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        if command == "next":
            session.request("next", {"threadId": stop.thread_id})
            step = session.wait_for_stop(
                "step", expected_frames=[some.dap.frame(code_to_debug, line="step")]
            )
            assert not step.body.get("hitBreakpointIds", [])
        session.request_continue()
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="programmatic")],
        )
        assert not stop.body.get("hitBreakpointIds", [])
        session.request_continue()


@pytest.mark.parametrize(
    "run,tracing_backend",
    TRACING_BACKEND_RUNNERS,
    indirect=["run", "tracing_backend"],
)
def test_hit_breakpoint_ids_same_location(pyfile, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        print("once")  # @bp

    with debug.Session() as session:
        with run(session, targets.Program(code_to_debug)):
            breakpoints = session.set_breakpoints(code_to_debug, ["bp", "bp"])
        assert len(breakpoints) == 2
        assert all(bp["verified"] for bp in breakpoints)
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="bp")],
        )
        line = stop.frames[0]["line"]
        applicable = {bp["id"] for bp in breakpoints if bp["line"] == line}
        assert applicable
        ids = stop.body.get("hitBreakpointIds", [])
        assert ids
        assert len(ids) == len(set(ids))
        assert set(ids) <= applicable
        session.request_continue()


@pytest.mark.parametrize("condition", [None, "i >= 0"])
@pytest.mark.parametrize(
    "run,tracing_backend",
    TRACING_BACKEND_RUNNERS,
    indirect=["run", "tracing_backend"],
)
def test_step_onto_breakpoint_reports_breakpoint(
    pyfile, run, tracing_backend, condition
):
    # Regression for https://github.com/microsoft/debugpy/issues/2144: stepping
    # onto a line with a satisfied stopping breakpoint must report reason
    # "breakpoint" with hitBreakpointIds, not reason "step".
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        i = 0
        for i in range(3):  # @loop
            value = i  # @body
        assert value == 2

    lines = code_to_debug.lines
    with debug.Session() as session:
        with run(session, targets.Program(code_to_debug)):
            bp = {"line": lines["loop"]}
            if condition is not None:
                bp["condition"] = condition
            (breakpoint,) = session.request(
                "setBreakpoints",
                {"source": {"path": code_to_debug}, "breakpoints": [bp]},
            )["breakpoints"]

        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="loop")],
        )
        assert stop.body["hitBreakpointIds"] == [breakpoint["id"]]

        session.request("next", {"threadId": stop.thread_id})
        stop = session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, line="body")]
        )
        assert not stop.body.get("hitBreakpointIds", [])

        session.request("next", {"threadId": stop.thread_id})
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="loop")],
        )
        assert stop.body["hitBreakpointIds"] == [breakpoint["id"]]

        # The completed step must be retired: continuing goes to the next
        # breakpoint hit, not a step stop on the following line.
        session.request_continue()
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="loop")],
        )
        assert stop.body["hitBreakpointIds"] == [breakpoint["id"]]

        # The loop line is evaluated once more when the loop exits.
        session.request_continue()
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="loop")],
        )
        assert stop.body["hitBreakpointIds"] == [breakpoint["id"]]
        session.request_continue()
        session.wait_for_exit()


@pytest.mark.parametrize("kind", ["false_condition", "logpoint"])
@pytest.mark.parametrize(
    "run,tracing_backend",
    TRACING_BACKEND_RUNNERS,
    indirect=["run", "tracing_backend"],
)
def test_step_onto_non_stopping_breakpoint_reports_step(
    pyfile, run, tracing_backend, kind
):
    # Companion to #2144: a false-condition breakpoint or a logpoint on the
    # step target line does not turn the stop into a breakpoint stop.
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        for i in range(3):  # @loop
            value = i  # @body
        assert value == 2

    lines = code_to_debug.lines
    with debug.Session() as session:
        session.config["redirectOutput"] = True
        with run(session, targets.Program(code_to_debug)):
            if kind == "logpoint":
                body_bp = {"line": lines["body"], "logMessage": "body {i}"}
            else:
                body_bp = {"line": lines["body"], "condition": "i > 5"}
            session.request(
                "setBreakpoints",
                {
                    "source": {"path": code_to_debug},
                    "breakpoints": [{"line": lines["loop"]}, body_bp],
                },
            )

        for _ in range(3):
            stop = session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(code_to_debug, line="loop")],
            )
            session.request("next", {"threadId": stop.thread_id})
            stop = session.wait_for_stop(
                "step", expected_frames=[some.dap.frame(code_to_debug, line="body")]
            )
            assert not stop.body.get("hitBreakpointIds", [])
            session.request_continue()
        # The loop line is evaluated once more when the loop exits.
        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="loop")],
        )
        session.request_continue()
        session.wait_for_exit()

    if kind == "logpoint":
        assert session.output("stdout") == some.str.matching(
            r"body 0\r?\nbody 1\r?\nbody 2\r?\n"
        )



conditions = {
    ("condition", "i==5"): lambda i: i == 5,
    ("hitCondition", "5"): lambda i: i == 5,
    ("hitCondition", "==5"): lambda i: i == 5,
    ("hitCondition", ">5"): lambda i: i > 5,
    ("hitCondition", ">=5"): lambda i: i >= 5,
    ("hitCondition", "<5"): lambda i: i < 5,
    ("hitCondition", "<=5"): lambda i: i <= 5,
    ("hitCondition", "%3"): lambda i: i % 3 == 0,
}


@pytest.mark.parametrize("condition_kind, condition", list(conditions.keys()))
@pytest.mark.parametrize("target", targets.all_named)
def test_conditional_breakpoint(pyfile, target, run, condition_kind, condition):
    hit = conditions[condition_kind, condition]

    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        for i in range(1, 10):
            print(i)  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request(
                "setBreakpoints",
                {
                    "source": {"path": code_to_debug},
                    "breakpoints": [
                        {"line": code_to_debug.lines["bp"], condition_kind: condition}
                    ],
                },
            )

        for i in range(1, 10):
            if not hit(i):
                continue
            session.wait_for_stop(
                expected_frames=[some.dap.frame(code_to_debug, line="bp")]
            )
            var_i = session.get_variable("i")
            assert var_i == some.dict.containing(
                {"name": "i", "evaluateName": "i", "type": "int", "value": str(i)}
            )
            session.request_continue()


def test_crossfile_breakpoint(pyfile, target, run):
    @pyfile
    def script1():
        import debuggee

        debuggee.setup()

        def do_something():
            print("do something")  # @bp

    @pyfile
    def script2():
        import debuggee
        import script1

        debuggee.setup()
        script1.do_something()  # @bp
        print("Done")

    with debug.Session() as session:
        with run(session, target(script2)):
            session.set_breakpoints(script1, all)
            session.set_breakpoints(script2, all)

        session.wait_for_stop(expected_frames=[some.dap.frame(script2, line="bp")])
        session.request_continue()

        session.wait_for_stop(expected_frames=[some.dap.frame(script1, line="bp")])
        session.request_continue()


# NameError in condition is a special case: pydevd is configured to skip traceback for
# name errors. See https://github.com/microsoft/ptvsd/issues/853 for more details. For
# all other errors, we should be printing traceback.
@pytest.mark.parametrize("error_name", ["NameError", ""])
def test_error_in_condition(pyfile, target, run, error_name):
    error_name = error_name or "ZeroDivisionError"

    condition, expect_traceback = {
        "NameError": ("no_such_name", False),
        "ZeroDivisionError": ("1 / 0", True),
    }[error_name]

    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        for i in range(1, 10):  # @bp
            pass

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request(
                "setBreakpoints",
                {
                    "source": {"path": code_to_debug},
                    "breakpoints": [
                        {"line": code_to_debug.lines["bp"], "condition": condition}
                    ],
                },
            )
    occurrences = session.timeline.all_occurrences_of(
        timeline.Event("output", some.dict.containing({"category": "important"})),
    )

    if expect_traceback:
        assert len(occurrences) == 10
        for occurrence in occurrences:
            assert error_name in occurrence.body["output"]
    else:
        assert len(occurrences) == 0


@pytest.mark.parametrize("condition", ["condition", ""])
@pytest.mark.parametrize("target", targets.all_named)
def test_log_point(pyfile, target, run, condition):
    @pyfile
    def code_to_debug():
        import debuggee
        import sys

        debuggee.setup()
        for i in range(0, 10):
            sys.stderr.write(str(i * 10) + "\n")  # @bp
            sys.stderr.flush()
        ()  # @wait_for_output

    lines = code_to_debug.lines
    with debug.Session() as session:
        session.config["redirectOutput"] = True

        with run(session, target(code_to_debug)):
            bp = {"line": lines["bp"], "logMessage": "{i}"}
            if condition:
                bp["condition"] = "i == 5"
            session.request(
                "setBreakpoints",
                {
                    "source": {"path": code_to_debug},
                    "breakpoints": [bp, {"line": lines["wait_for_output"]}],
                },
            )

        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="wait_for_output")],
        )
        session.request_continue()

    # print() should produce both actual output, and "output" events on stderr,
    # but logpoints should only produce "output" events on stdout.
    if "internalConsole" not in str(run):
        assert not session.captured_stdout()

    if condition:
        expected_stdout = "5\r?\n"
    else:
        expected_stdout = "".join(
            (r"{0}\r?\n".format(re.escape(str(i))) for i in range(0, 10))
        )
    expected_stderr = "".join(
        (r"{0}\r?\n".format(re.escape(str(i * 10))) for i in range(0, 10))
    )
    assert session.output("stdout") == some.str.matching(expected_stdout)
    assert session.output("stderr") == some.str.matching(expected_stderr)


@pytest.mark.parametrize("target", targets.all_named)
def test_log_point_self_documenting_expression(pyfile, target, run):
    # Regression for https://github.com/microsoft/debugpy/issues/1326: a logpoint
    # message is evaluated as a Python f-string, so the f-string self-documenting
    # "=" form (e.g. "{i=}") emits both the expression text and its value.
    @pyfile
    def code_to_debug():
        import debuggee
        import sys

        debuggee.setup()
        for i in range(0, 3):
            sys.stderr.write(str(i) + "\n")  # @bp
            sys.stderr.flush()
        ()  # @wait_for_output

    lines = code_to_debug.lines
    with debug.Session() as session:
        session.config["redirectOutput"] = True

        with run(session, target(code_to_debug)):
            session.request(
                "setBreakpoints",
                {
                    "source": {"path": code_to_debug},
                    "breakpoints": [
                        {"line": lines["bp"], "logMessage": "{i=}"},
                        {"line": lines["wait_for_output"]},
                    ],
                },
            )

        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="wait_for_output")],
        )
        session.request_continue()

    expected_stdout = "".join(r"i={0}\r?\n".format(i) for i in range(0, 3))
    assert session.output("stdout") == some.str.matching(expected_stdout)



@pytest.mark.parametrize("run", [runners.launch])
def test_breakpoint_in_package_main(run):
    testpkgs = test_data / "testpkgs"
    main_py = testpkgs / "pkg1" / "__main__.py"

    with debug.Session() as session:
        session.expected_exit_code = 42
        session.config["cwd"] = testpkgs.strpath

        with run(session, targets.Module(name="pkg1")):
            session.set_breakpoints(main_py, ["two"])

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(main_py, line="two")]
        )
        session.request_continue()


def test_add_and_remove_breakpoint(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        for i in range(0, 10):
            print(i)  # @bp
        ()  # @wait_for_output

    with debug.Session() as session:
        session.config["redirectOutput"] = True

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )

        # Remove breakpoint inside the loop.
        session.set_breakpoints(code_to_debug, ["wait_for_output"])
        session.request_continue()

        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="wait_for_output")],
        )
        session.request_continue()

    expected_stdout = "".join(f"{i}\n" for i in range(0, 10))
    assert session.output("stdout") == expected_stdout


def test_breakpoint_in_nonexistent_file(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            breakpoints = session.set_breakpoints("nonexistent_file.py", [1])
            assert breakpoints == [
                {
                    "verified": False,
                    "message": "Breakpoint in file that does not exist.",
                    "source": some.dict.containing(
                        {"path": some.path("nonexistent_file.py")}
                    ),
                    "line": 1,
                    "id": some.int,
                }
            ]


@pytest.mark.parametrize("just_my_code", [False, True])
def test_backend_breakpoint_exclusion_diagnostics(pyfile, run, just_my_code):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

    using_settrace = (
        not hasattr(sys, "monitoring")
        or os.environ.get("DEBUGPY_USE_SETTRACE", "").strip() == "1"
    )
    with debug.Session() as session:
        session.config["justMyCode"] = just_my_code
        with run(session, targets.Program(code_to_debug)):
            for path, message in [
                (
                    os.__file__,
                    "The sys.settrace backend skips standard-library line breakpoints "
                    "during normal execution.",
                ),
                (
                    json.__file__,
                    "The sys.settrace backend excludes this internal source "
                    "from line breakpoint tracing.",
                ),
            ]:
                (bp,) = session.set_breakpoints(path, [1])
                assert bp["verified"] is (not using_settrace)
                if using_settrace:
                    assert bp["message"] == message
                else:
                    assert "message" not in bp
                session.set_breakpoints(path, [])


@pytest.mark.parametrize("just_my_code", [False, True])
def test_explicit_library_breakpoint_is_not_excluded_by_stack_filters(
    pyfile, tmp_path, run, just_my_code
):
    library = tmp_path / "site-packages" / "example.py"
    library.parent.mkdir()
    library.write_text("value = 42\n")

    @pyfile
    def code_to_debug():
        import debuggee
        import sys

        debuggee.setup()
        with open(sys.argv[1]) as source:
            exec(compile(source.read(), sys.argv[1], "exec"))

    with debug.Session() as session:
        session.config.update({
            "justMyCode": just_my_code,
            "rules": [{"path": str(library), "include": False}],
        })
        with run(session, targets.Program(code_to_debug, args=[str(library)])):
            (bp,) = session.set_breakpoints(str(library), [1])
            assert bp["verified"]
            assert "message" not in bp
        stop = session.wait_for_stop("breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        # Also validate after configurationDone, when the filters are active.
        (replacement,) = session.set_breakpoints(str(library), [1])
        assert replacement["verified"]
        assert "message" not in replacement
        session.request_continue()


def test_invalid_breakpoints(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        # For markers below, rN = requested breakpoint, eN = expected breakpoint.
        # If there's no eN for some rN, it's assumed to be the same line.
        # fmt: off
        b = True
        while b:
            pass         # @r0
            break

        print()
        [               # @r1,e2,e2-314
            1, 2, 3,
        ]               # @r2

        print()         # @e3,e4
        print(1,        # @r3
              2, 3,     # @r4
              4, 5, 6)
        # fmt: on

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            requested_markers = ["r" + str(i) for i in range(0, 3)]

            bps = session.set_breakpoints(code_to_debug, requested_markers)
            actual_lines = [bp["line"] for bp in bps]

            expected_markers = []
            for r in requested_markers:
                e_generic = "e" + r[1:]
                e_versioned = (
                    e_generic
                    + "-"
                    + str(sys.version_info.major)
                    + str(sys.version_info.minor)
                )
                for e in e_versioned, e_generic, r:
                    if e in code_to_debug.lines:
                        expected_markers.append(e)
                        break

            expected_lines = [
                code_to_debug.lines[marker] for marker in expected_markers
            ]
            assert actual_lines == expected_lines

        # Now let's make sure that we hit all of the expected breakpoints,
        # and stop where we expect them to be.

        # If there's multiple breakpoints on the same line, we only stop once,
        # so remove duplicates first.
        expected_lines = sorted(set(expected_lines))
        while expected_lines:
            expected_line = expected_lines.pop(0)
            session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(code_to_debug, line=expected_line)],
            )
            session.request_continue()


def test_deep_stacks(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def deep_stack(level):
            if level <= 0:
                print("done")  # @bp
                return level
            deep_stack(level - 1)

        deep_stack(100)

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        assert len(stop.frames) > 100

        # Now try to retrieve the same stack in chunks, and check that it matches.
        frames = []
        for _ in range(5):
            stack_trace = session.request(
                "stackTrace",
                {"threadId": stop.thread_id, "startFrame": len(frames), "levels": 25},
            )

            assert stack_trace["totalFrames"] > 0
            frames += stack_trace["stackFrames"]

        assert stop.frames == frames
        session.request_continue()


@pytest.mark.parametrize("target", targets.all)
@pytest.mark.parametrize("func", ["breakpoint", "debugpy.breakpoint"])
def test_break_api(pyfile, target, run, func):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy  # noqa
        import sys

        debuggee.setup()
        func = eval(sys.argv[1])
        func()
        print("break here")  # @break

    with debug.Session() as session:
        target = target(code_to_debug, args=[func])
        with run(session, target):
            pass

        session.wait_for_stop(
            expected_frames=[some.dap.frame(target.source, target.lines["break"])]
        )
        session.request_continue()


@pytest.mark.parametrize("target", targets.all_named)
@pytest.mark.parametrize(
    "run,tracing_backend",
    TRACING_BACKEND_RUNNERS,
    indirect=["run", "tracing_backend"],
)
def test_function_breakpoint(pyfile, target, run, tracing_backend):
    """Test that function breakpoints stop when entering the named function."""

    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def decoy():
            return "never called"

        def my_function():
            x = 1  # @inside
            return x

        print("before")  # @before
        result = my_function()
        print("after", result)  # @after

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            # Set a function breakpoint on "my_function"
            response = session.request(
                "setFunctionBreakpoints",
                {
                    "breakpoints": [{"name": "decoy"}, {"name": "my_function"}],
                },
            )

        # Should stop at the start of my_function
        # Note: function breakpoints stop at the function's first line (the def line)
        stop_info = session.wait_for_stop("function breakpoint")

        # Verify we're in my_function
        assert len(stop_info.frames) > 0
        assert stop_info.frames[0]["name"] == "my_function"
        assert stop_info.body["hitBreakpointIds"] == [response["breakpoints"][1]["id"]]

        session.request_continue()


@pytest.mark.parametrize(
    "run,tracing_backend",
    TRACING_BACKEND_RUNNERS,
    indirect=["run", "tracing_backend"],
)
@pytest.mark.parametrize(
    "invalid_breakpoint,error",
    [
        pytest.param({}, '"name" must be specified', id="missing-name"),
        pytest.param(
            {"name": "invalid", "condition": "("},
            "Syntax error in condition",
            id="invalid-condition",
        ),
    ],
)
def test_invalid_function_breakpoint_replacement(
    pyfile, run, tracing_backend, invalid_breakpoint, error
):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def original():
            return "original"

        def replacement():
            return "replacement"

        original()

        replacement()
        original()

        original()
        replacement()

        replacement()
        print("done")  # @done

    with debug.Session() as session:

        def set_function_breakpoints(*breakpoints):
            return session.request(
                "setFunctionBreakpoints", {"breakpoints": list(breakpoints)}
            )["breakpoints"]

        def expect_function_stop(name, breakpoint):
            stop = session.wait_for_stop("function breakpoint")
            assert stop.frames[0]["name"] == name
            assert stop.body["hitBreakpointIds"] == [breakpoint["id"]]

        with run(session, targets.Program(code_to_debug)):
            (original,) = set_function_breakpoints({"name": "original"})
            (done,) = session.set_breakpoints(code_to_debug, ["done"])

        expect_function_stop("original", original)
        with pytest.raises(messaging.InvalidMessageError, match=error):
            set_function_breakpoints({"name": "replacement"}, invalid_breakpoint)

        session.request_continue()
        expect_function_stop("original", original)

        (replacement,) = set_function_breakpoints({"name": "replacement"})
        session.request_continue()
        expect_function_stop("replacement", replacement)

        assert set_function_breakpoints() == []
        session.request_continue()
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="done")]
        )
        assert stop.body["hitBreakpointIds"] == [done["id"]]
        session.request_continue()


@pytest.mark.parametrize("framework", ["django", "jinja"])
@pytest.mark.parametrize("expression_kind", ["condition", "logpoint", "function-condition"])
def test_template_loading_in_breakpoint_expression(pyfile, tmpdir, framework, expression_kind):
    template_path = tmpdir / "expression.html"
    template_path.write("{{ value }}")

    @pyfile
    def code_to_debug():
        import sys
        from pathlib import Path

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        framework, path = sys.argv[1:]
        if framework == "django":
            from django.template import Context, Engine, Origin, Template
            engine = Engine()
        else:
            from jinja2 import Environment, FileSystemLoader
            environment = Environment(loader=FileSystemLoader(str(Path(path).parent)))

        loaded = []

        def load_and_render():
            if framework == "django":
                if not loaded:
                    loaded.append(Template(
                        Path(path).read_text(), origin=Origin(path), engine=engine
                    ))
                return loaded[0].render(Context({"value": "evaluated"}))
            template = environment.get_template(Path(path).name)
            return template.render(value="evaluated")

        def evaluate_marker():
            pass  # @evaluate

        # Exercise both compilation and cached rendering during evaluation.
        for _ in range(2):
            evaluate_marker()
        backchannel.send("evaluated")
        assert backchannel.receive() == "render"
        assert load_and_render() == "evaluated"

    with debug.Session() as session:
        session.config[framework] = True
        backchannel = session.open_backchannel()
        with runners.launch(
            session, targets.Program(code_to_debug, args=[framework, str(template_path)])
        ):
            template_bp = session.set_breakpoints(template_path, [1])[0]
            assert not template_bp["verified"]
            condition = "(load_and_render(), False)[1]"
            if expression_kind == "function-condition":
                session.request(
                    "setFunctionBreakpoints",
                    {"breakpoints": [{"name": "evaluate_marker", "condition": condition}]},
                )
            else:
                bp = {"line": code_to_debug.lines["evaluate"]}
                if expression_kind == "condition":
                    bp["condition"] = condition
                else:
                    bp["logMessage"] = "template: {load_and_render()}"
                session.request(
                    "setBreakpoints",
                    {"source": {"path": code_to_debug}, "breakpoints": [bp]},
                )

        session.wait_for_next_event(
            "breakpoint",
            {
                "reason": "changed",
                "breakpoint": {
                    "id": template_bp["id"], "verified": True, "line": 1,
                    "source": template_bp["source"],
                },
            },
        )
        assert backchannel.receive() == "evaluated"
        backchannel.send("render")
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(
                some.dap.source(template_path), line=1,
                name="Django Template" if framework == "django" else "template",
            )],
        )
        assert stop.body["hitBreakpointIds"] == [template_bp["id"]]
        session.request_continue()
    if expression_kind == "logpoint":
        assert session.output("stdout") == "template: evaluated\n" * 2


@pytest.mark.parametrize("framework", ["django", "jinja"])
@pytest.mark.parametrize("register_before_reload", [False, True])
def test_template_reload_before_lazy_observation(
    pyfile, tmpdir, tracing_backend, framework, register_before_reload
):
    template_path = tmpdir / "reload.html"
    template_path.write("{{ value }}")

    @pyfile
    def code_to_debug():
        import sys
        from pathlib import Path

        import debuggee
        from debuggee import backchannel

        framework, filename, registration = sys.argv[1:]
        path = Path(filename)
        if framework == "django":
            from django.template import Context, Engine, Origin, Template
            engine = Engine()

            def load():
                return Template(path.read_text(), origin=Origin(filename), engine=engine)

            def render(template):
                return template.render(Context({"value": "value"}))

            old = load()
        else:
            from jinja2 import Environment, FileSystemLoader

            def environment():
                return Environment(
                    loader=FileSystemLoader(str(path.parent)), auto_reload=False
                )

            old_environment = environment()
            old = old_environment.get_template(path.name)

            def load():
                return environment().get_template(path.name)

            def render(template):
                return template.render(value="value")

        debuggee.setup()
        if registration == "before":
            backchannel.send("old-loaded")
            assert backchannel.receive() == "observe-old"
            assert render(old) == "value"
            backchannel.send("old-rendered")
            assert backchannel.receive() == "replace"
        path.write_text("\n{{ value }}")
        replacement = load()
        if framework == "jinja":
            assert old_environment.get_template(path.name) is old
        assert render(old) == "value"
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        assert render(replacement) == "\nvalue"

    with debug.Session() as session:
        session.config[framework] = True
        backchannel = session.open_backchannel()
        with runners.attach_connect["api"](
            session, targets.Program(code_to_debug, args=[
                framework, str(template_path),
                "before" if register_before_reload else "after",
            ])
        ):
            if register_before_reload:
                bps = session.set_breakpoints(template_path, [1, 2])
                assert all(not bp["verified"] for bp in bps)

        def expect_validation(statuses):
            for original, status in zip(bps, statuses):
                body = session.wait_for_next_event(
                    "breakpoint",
                    some.dict.containing({
                        "breakpoint": some.dict.containing({"id": original["id"]}),
                    }),
                )
                expected = {
                    "id": original["id"],
                    "source": original["source"],
                    "line": original["line"],
                    "verified": status,
                }
                if not status:
                    expected["message"] = "No executable code at this template line."
                assert body == {"reason": "changed", "breakpoint": expected}

        if register_before_reload:
            assert backchannel.receive() == "old-loaded"
            backchannel.send("observe-old")
            expect_validation([True, False])
            stop = session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(
                    template_path, line=1,
                    name="Django Template" if framework == "django" else "template",
                )],
            )
            assert stop.body["hitBreakpointIds"] == [bps[0]["id"]]
            session.request_continue()
            assert backchannel.receive() == "old-rendered"
            backchannel.send("replace")
            expect_validation([False, True])
        assert backchannel.receive() == "ready"
        if register_before_reload:
            bp = bps[1]
        else:
            bp = session.set_breakpoints(template_path, [2])[0]
            assert bp["verified"]
        backchannel.send("render")
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(
                some.dap.source(template_path), line=2,
                name="Django Template" if framework == "django" else "template",
            )],
        )
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        session.request_continue()


@pytest.mark.parametrize(
    "run,tracing_backend",
    TRACING_BACKEND_RUNNERS,
    indirect=["run", "tracing_backend"],
)
@pytest.mark.parametrize(
    "mode",
    ["default", "session_opt_out", "per_bp_opt_out", "per_bp_override"],
)
def test_exact_line_breakpoints(pyfile, run, tracing_backend, mode):
    # Regression for #389: preserve line relocation by default, and allow opting
    # out via launch/attach adjustBreakpointLines=False or per-breakpoint
    # adjustLine=False without stopping on neighboring executable lines.
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        first = 1  # @first
        # comment-only line  # @comment

        second = 2  # @second
        print(first + second)

    lines = code_to_debug.lines
    comment_line = lines["comment"]
    blank_line = comment_line + 1
    first_line = lines["first"]
    second_line = lines["second"]

    with debug.Session() as session:
        if mode in ("session_opt_out", "per_bp_override"):
            session.config["adjustBreakpointLines"] = False

        with run(session, targets.Program(code_to_debug)):
            if mode == "default":
                specs = [{"line": comment_line}]
            elif mode == "session_opt_out":
                specs = [
                    {"line": comment_line},
                    {"line": blank_line},
                    {"line": second_line},
                ]
            elif mode == "per_bp_opt_out":
                specs = [
                    {"line": comment_line, "adjustLine": False},
                    {"line": blank_line, "adjustLine": False},
                    {"line": second_line, "adjustLine": False},
                ]
            else:
                specs = [
                    {"line": comment_line, "adjustLine": True},
                    {"line": blank_line},
                ]

            response = session.request(
                "setBreakpoints",
                {"source": {"path": str(code_to_debug)}, "breakpoints": specs},
            )
            bps = response["breakpoints"]

            if mode == "default":
                assert len(bps) == 1
                assert bps[0]["verified"] is True
                assert bps[0]["line"] == first_line
            elif mode in ("session_opt_out", "per_bp_opt_out"):
                assert [(bp["line"], bp["verified"]) for bp in bps] == [
                    (comment_line, False),
                    (blank_line, False),
                    (second_line, True),
                ]
                assert bps[0]["message"] == "No executable code at this line."
                assert bps[1]["message"] == "No executable code at this line."
            else:
                assert [(bp["line"], bp["verified"]) for bp in bps] == [
                    (first_line, True),
                    (blank_line, False),
                ]
                assert bps[1]["message"] == "No executable code at this line."

        if mode in ("default", "per_bp_override"):
            expected_line = first_line
            expected_id = bps[0]["id"]
        else:
            expected_line = second_line
            expected_id = bps[2]["id"]

        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line=expected_line)],
        )
        assert stop.body["hitBreakpointIds"] == [expected_id]
        session.request_continue()


def test_exact_line_invalid_option_rejected(pyfile):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        x = 1  # @bp
        print(x)

    with pytest.raises(messaging.MessageHandlingError, match="adjustBreakpointLines"):
        with debug.Session() as session:
            session.config["adjustBreakpointLines"] = "false"
            with runners.launch(session, targets.Program(code_to_debug)):
                pass

    with debug.Session() as session:
        with runners.launch(session, targets.Program(code_to_debug)):
            with pytest.raises(messaging.MessageHandlingError, match="adjustLine"):
                session.request(
                    "setBreakpoints",
                    {
                        "source": {"path": str(code_to_debug)},
                        "breakpoints": [
                            {"line": code_to_debug.lines["bp"], "adjustLine": "no"}
                        ],
                    },
                )
