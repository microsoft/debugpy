# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import sys

import pytest

from tests import debug
from tests.patterns import some


@pytest.mark.parametrize("post_mortem", [False, True])
@pytest.mark.parametrize("debug_ranges", [False, True])
def test_exception_source_ranges(pyfile, target, run, post_mortem, debug_ranges):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy
        from debuggee import backchannel

        debuggee.setup()
        post_mortem = backchannel.receive()

        def inner(value):
            return value + (1 / 0)  # @raise

        def outer():
            return inner(  # @call
                10
            )  # @call_end

        try:
            outer()  # @outer
        except ZeroDivisionError as exc:
            if post_mortem:
                debugpy.trigger_exception_handler(exc, as_uncaught=False)

    with debug.Session() as session:
        if not debug_ranges:
            session.config["pythonArgs"] = ["-X", "no_debug_ranges"]
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.request(
                "setExceptionBreakpoints",
                {"filters": [] if post_mortem else ["raised"]},
            )
        backchannel.send(post_mortem)
        stop = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="raise")],
        )
        stack = session.request("stackTrace", {"threadId": stop.thread_id})
        frames = stack["stackFrames"]
        text = code_to_debug.read().splitlines()
        if sys.version_info >= (3, 11) and debug_ranges:
            raise_line = code_to_debug.lines["raise"]
            column = text[raise_line - 1].index("1 / 0") + 1
            assert frames[0] == some.dict.containing(
                {
                    "line": raise_line,
                    "column": column,
                    "endColumn": column + len("1 / 0"),
                }
            )
            call_line = code_to_debug.lines["call"]
            assert frames[1]["line"] == call_line
            if post_mortem:
                assert frames[1]["column"] == text[call_line - 1].index("inner(") + 1
            else:
                # This caller is outside the traceback at the initial raised stop.
                assert frames[1]["column"] == 1
            assert "endColumn" not in frames[1]
            assert "endLine" not in frames[1]
        else:
            for frame in frames:
                assert frame["column"] == 1
                assert "endLine" not in frame
                assert "endColumn" not in frame

        page = session.request(
            "stackTrace", {"threadId": stop.thread_id, "startFrame": 1, "levels": 1}
        )
        assert page["stackFrames"] == frames[1:2]
        assert page["totalFrames"] == stack["totalFrames"]
        session.request("setExceptionBreakpoints", {"filters": []})
        session.request_continue()


def test_raised_saved_exception_keeps_current_caller(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def original():
            1 / 0  # @original

        def reraiser(exc):
            raise exc  # @raise

        def caller():
            try:
                original()  # @old_call
            except ZeroDivisionError as exc:
                reraiser(exc)  # @current_call

        try:
            caller()
        except ZeroDivisionError:
            pass

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["current_call"])
        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="current_call")],
        )
        session.set_breakpoints(code_to_debug, [])
        session.request("setExceptionBreakpoints", {"filters": ["raised"]})
        session.request_continue()
        # Legacy tracing selects the original saved traceback frame at this stop.
        raise_marker = "raise" if sys.version_info >= (3, 12) else "original"
        stop = session.wait_for_stop(
            "exception",
            expected_frames=[
                some.dap.frame(code_to_debug, line=raise_marker),
                some.dap.frame(code_to_debug, line="current_call"),
            ],
        )
        stack = session.request("stackTrace", {"threadId": stop.thread_id})
        raised, caller = stack["stackFrames"][:2]
        if sys.version_info >= (3, 11):
            text = code_to_debug.read().splitlines()[code_to_debug.lines[raise_marker] - 1]
            expression = "raise exc" if raise_marker == "raise" else "1 / 0"
            column = text.index(expression) + 1
            assert (raised["column"], raised["endColumn"]) == (
                column, column + len(expression)
            )
        assert caller["column"] == 1
        assert "endColumn" not in caller
        assert "endLine" not in caller
        session.request("setExceptionBreakpoints", {"filters": []})
        session.request_continue()


def test_reraised_exception_keeps_traceback_occurrences(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()

        def capture():
            local_value = 42
            try:
                1 / 0  # @original
            except ZeroDivisionError as exc:
                try:
                    raise exc  # @rethrow
                except ZeroDivisionError as saved:
                    debugpy.trigger_exception_handler(saved, as_uncaught=False)
            return local_value

        capture()

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": []})
        stop = session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(code_to_debug, line="original")],
        )
        stack = session.request("stackTrace", {"threadId": stop.thread_id})
        frames = stack["stackFrames"]
        assert [frame["line"] for frame in frames] == [
            code_to_debug.lines["original"],
            code_to_debug.lines["rethrow"],
        ]
        assert len({frame["id"] for frame in frames}) == 2
        for index, frame in enumerate(frames):
            page = session.request(
                "stackTrace",
                {"threadId": stop.thread_id, "startFrame": index, "levels": 1},
            )
            assert page["stackFrames"] == [frame]
            value = session.request(
                "evaluate", {"frameId": frame["id"], "expression": "local_value"}
            )
            assert value["result"] == "42"
            scopes = session.request("scopes", {"frameId": frame["id"]})["scopes"]
            variables = session.request(
                "variables", {"variablesReference": scopes[0]["variablesReference"]}
            )["variables"]
            assert next(v["value"] for v in variables if v["name"] == "local_value") == "42"
        session.request_continue()


def test_source_location_changes_after_step(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        value = 1  # @first
        value = 2  # @second
        print(value)

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["first"])
        first = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="first")]
        )
        initial_stack = session.request("stackTrace", {"threadId": first.thread_id})
        for frame in initial_stack["stackFrames"]:
            assert frame["column"] == 1
            assert "endColumn" not in frame
            assert "endLine" not in frame
        session.request("next", {"threadId": first.thread_id})
        second = session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, line="second")]
        )
        stack = session.request("stackTrace", {"threadId": second.thread_id})
        frame = stack["stackFrames"][0]
        assert frame["line"] == code_to_debug.lines["second"]
        assert frame["column"] == 1
        assert "endColumn" not in frame
        assert "endLine" not in frame
        session.request_continue()


@pytest.mark.parametrize("just_my_code", [False, True])
def test_library_frame_hint_preserves_filtering(pyfile, target, run, just_my_code):
    @pyfile
    def library():
        def invoke(callback):
            callback()

    library_dir = library.dirpath().join("site-packages").ensure(dir=True)
    library_path = library_dir / library.basename
    library.move(library_path)

    @pyfile
    def code_to_debug():
        import sys
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        sys.path.insert(0, backchannel.receive())
        import library

        def callback():
            print("stopped")  # @bp

        library.invoke(callback)

    with debug.Session() as session:
        session.config["justMyCode"] = just_my_code
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["bp"])
        backchannel.send(str(library_dir))
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        stack = session.request("stackTrace", {"threadId": stop.thread_id})
        library_frames = [
            frame
            for frame in stack["stackFrames"]
            if frame.get("source", {}).get("path") == some.path(library_path)
        ]
        assert len(library_frames) == (0 if just_my_code else 1)
        for frame in library_frames:
            assert frame["presentationHint"] == "subtle"
        assert "presentationHint" not in stack["stackFrames"][0]
        session.request_continue()


@pytest.mark.parametrize("operation", ["bool", "str"])
def test_module_version_cannot_escape_stack_inspection(pyfile, target, run, operation):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        operation = backchannel.receive()

        class Version:
            def __bool__(self):
                if operation == "bool":
                    raise RuntimeError("Version truth testing failed")
                return True

            def __str__(self):
                raise RuntimeError("Version string conversion failed")

        globals()["__version__"] = Version()
        value = 42
        value += 0  # @bp

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["bp"])
        backchannel.send(operation)
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        stack = session.request("stackTrace", {"threadId": stop.thread_id})
        frame = stack["stackFrames"][0]
        modules = session.request("modules")["modules"]
        module = next(item for item in modules if item["id"] == frame["moduleId"])
        assert "version" not in module
        value = session.request("evaluate", {"frameId": frame["id"], "expression": "value"})
        assert value["result"] == "42"
        session.request_continue()


def test_paged_deep_stack_inspects_slices_across_pages(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        def recurse(depth):
            marker = f"depth-{depth}"
            if depth <= 0:
                return marker  # @leaf
            return recurse(depth - 1)

        recurse(30)

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["leaf"])
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="leaf")]
        )
        first_page = session.request(
            "stackTrace",
            {"threadId": stop.thread_id, "startFrame": 0, "levels": 5},
        )
        assert len(first_page["stackFrames"]) == 5
        assert first_page["totalFrames"] >= 31

        later_page = session.request(
            "stackTrace",
            {"threadId": stop.thread_id, "startFrame": 15, "levels": 5},
        )
        assert len(later_page["stackFrames"]) == 5
        assert later_page["totalFrames"] == first_page["totalFrames"]
        first_ids = {f["id"] for f in first_page["stackFrames"]}
        later_ids = {f["id"] for f in later_page["stackFrames"]}
        assert first_ids.isdisjoint(later_ids)

        target_frame_id = later_page["stackFrames"][0]["id"]
        evaluated = session.request(
            "evaluate", {"frameId": target_frame_id, "expression": "marker"}
        )
        assert evaluated["result"] == repr("depth-15")
        scopes = session.request("scopes", {"frameId": target_frame_id})["scopes"]
        variables = session.request(
            "variables", {"variablesReference": scopes[0]["variablesReference"]}
        )["variables"]
        assert next(v["value"] for v in variables if v["name"] == "marker") == repr(
            "depth-15"
        )
        session.request_continue()
