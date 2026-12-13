# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from tests import debug


def test_broken_matplotlib_module_does_not_break_debuggee(pyfile, target, run):
    # Some libraries put a stand-in object into sys.modules["matplotlib"] when
    # matplotlib isn't installed (colour-science uses a MagicMock). Activating
    # the matplotlib GUI integration on it fails, and that failure must not be
    # raised into the code being debugged.
    @pyfile
    def code_to_debug():
        import sys
        import types
        import debuggee

        debuggee.setup()

        stand_in = types.ModuleType("matplotlib")
        stand_in.__version__ = "1.0"
        stand_in.rcParams = {"backend": "agg"}
        sys.modules["matplotlib"] = stand_in

        result = "reached"  # @bp
        print(result)

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        # pydevd only sets up GUI event loop support when it thinks a display
        # is available (always on Windows and macOS, DISPLAY on Linux).
        session.config.env.update({"DISPLAY": ":0"})

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        assert stop.frames[0]["line"] == code_to_debug.lines["bp"]
        session.request_continue()

    assert session.output("stdout") == "reached\n"
    assert session.output("stderr") == ""
