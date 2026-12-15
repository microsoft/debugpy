# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest
import sys

from tests import debug
from tests.debug import runners, targets

# When debuggee exits, there's no guarantee currently that all "output" events have
# already been sent. To ensure that they are, all tests below must set a breakpoint
# on the last line of the debuggee, and stop on it. Since debugger sends its events
# sequentially, by the time we get to "stopped", we also have all the output events.


@pytest.mark.parametrize("run", runners.all)
def test_with_no_output(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        ()  # @wait_for_output

    with debug.Session() as session:
        session.config["redirectOutput"] = True

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop("breakpoint")
        session.request_continue()

    assert not session.output("stdout")
    assert not session.output("stderr")
    if session.debuggee is not None:
        assert not session.captured_stdout()
        assert not session.captured_stderr()


def test_with_tab_in_output(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        a = "\t".join(("Hello", "World"))
        print(a)
        ()  # @wait_for_output

    with debug.Session() as session:
        session.config["redirectOutput"] = True

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop()
        session.request_continue()

    assert session.output("stdout").startswith("Hello\tWorld")


@pytest.mark.parametrize("redirect_mode", ["internalConsole", "redirectOutput"])
def test_redirect_output_and_eval(pyfile, target, run, redirect_mode):
    @pyfile
    def code_to_debug():
        import debuggee
        import sys

        debuggee.setup()
        sys.stdout.write("line\n")
        ()  # @wait_for_output

    with debug.Session() as session:
        if redirect_mode == "redirectOutput":
            session.config["redirectOutput"] = True
        elif redirect_mode == "internalConsole":
            session.config["console"] = "internalConsole"
        else:
            raise AssertionError("Unexpected: " + redirect_mode)

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        session.request(
            "evaluate",
            {
                "expression": "sys.stdout.write('evaluated\\n')",
                "frameId": stop.frame_id,
                "context": "repl",
            },
        )

        session.request_continue()

    assert session.output("stdout") == "line\nevaluated\n"


@pytest.mark.parametrize("run", runners.all)
@pytest.mark.parametrize("redirect", ["enabled", "disabled"])
def test_redirect_output(pyfile, target, run, redirect):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        for i in [111, 222, 333, 444]:
            print(i)

        ()  # @wait_for_output

    with debug.Session() as session:
        session.config["redirectOutput"] = redirect == "enabled"

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop()
        session.request_continue()

    output = session.output("stdout")
    if redirect == "enabled":
        assert output == "111\n222\n333\n444\n"
    else:
        assert not output


@pytest.mark.parametrize(
    "console, redirect, expected",
    [
        (None, None, True),
        ("internalConsole", None, True),
        ("externalTerminal", True, True),
        ("externalTerminal", False, False),
    ],
)
def test_launcher_output_ownership_with_startup_capture(
    pyfile, console, redirect, expected
):
    @pyfile
    def code_to_debug():
        import debuggee
        import sys

        debuggee.setup()
        assert sys.stdout.fileno() >= 0
        assert sys.stderr.fileno() >= 0
        sys.stdout.write("launcher stdout\f\n")
        sys.stderr.write("launcher stderr\n")
        ()  # @wait_for_output

    with debug.Session() as session:
        def before_request(command, arguments):
            if command == "launch" and console is None:
                del arguments["console"]

        session.before_request = before_request
        session.config.env["DEBUGPY_EXTRA_ARGV"] = "--configure-redirectOutput true"
        if redirect is not None:
            session.config["redirectOutput"] = redirect
        with runners.launch(
            session, targets.Program(code_to_debug), console=console or "internalConsole"
        ):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop("breakpoint")
        session.request_continue()

    assert session.output("stdout") == ("launcher stdout\f\n" if expected else "")
    assert session.output("stderr") == ("launcher stderr\n" if expected else "")
    if console == "externalTerminal":
        assert session.captured_stdout().replace(b"\r\n", b"\n") == b"launcher stdout\f\n"


def test_non_ascii_output(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import sys

        debuggee.setup()
        a = b"\xc3\xa9 \xc3\xa0 \xc3\xb6 \xc3\xb9\n"
        sys.stdout.buffer.write(a)
        ()  # @wait_for_output

    with debug.Session() as session:
        session.config["redirectOutput"] = True

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop()
        session.request_continue()

    output = session.output("stdout").encode("utf-8", "replace")

    assert output in (
        b"\xc3\xa9 \xc3\xa0 \xc3\xb6 \xc3\xb9\n",
        b"\xc3\x83\xc2\xa9 \xc3\x83\xc2\xa0 \xc3\x83\xc2\xb6 \xc3\x83\xc2\xb9\n",
    )


if sys.platform == "win32":

    @pytest.mark.parametrize("redirect", [False, True])
    def test_external_console_cls(pyfile, redirect):
        @pyfile
        def code_to_debug():
            import ctypes as c
            from ctypes import wintypes as w
            import msvcrt
            import os
            import time

            import debuggee
            from debuggee import backchannel

            class Coord(c.Structure):
                _fields_ = [("x", w.SHORT), ("y", w.SHORT)]

            class ScreenInfo(c.Structure):
                _fields_ = [
                    ("size", Coord),
                    ("cursor", Coord),
                    ("attributes", w.WORD),
                    ("window", w.SMALL_RECT),
                    ("maximum_size", Coord),
                ]

            kernel32 = c.WinDLL("kernel32", use_last_error=True)
            read = kernel32.ReadConsoleOutputCharacterW
            read.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, Coord, c.POINTER(w.DWORD)]
            write = kernel32.WriteConsoleOutputCharacterW
            write.argtypes = [w.HANDLE, w.LPCWSTR, w.DWORD, Coord, c.POINTER(w.DWORD)]
            cursor = kernel32.SetConsoleCursorPosition
            cursor.argtypes = [w.HANDLE, Coord]
            screen = kernel32.GetConsoleScreenBufferInfo
            screen.argtypes = [w.HANDLE, c.POINTER(ScreenInfo)]

            def check(ok):
                if not ok:
                    raise c.WinError(c.get_last_error())

            debuggee.setup()
            marker = "console clear marker"
            cells = c.create_unicode_buffer(len(marker) + 1)
            count = w.DWORD()
            info = ScreenInfo()
            at = Coord(0, 5)
            fd = os.open("CONOUT$", os.O_RDWR | os.O_BINARY)
            try:
                console = msvcrt.get_osfhandle(fd)
                print(marker, flush=True)
                check(write(console, marker, len(marker), at, c.byref(count)))
                assert count.value == len(marker)
                check(cursor(console, Coord(10, 6)))
                assert os.system("cls") == 0

                # With redirection the launcher's reader clears asynchronously.
                deadline = time.monotonic() + 5
                while True:
                    check(read(console, cells, len(marker), at, c.byref(count)))
                    check(screen(console, c.byref(info)))
                    observed = [cells.value, [info.cursor.x, info.cursor.y]]
                    if observed == [" " * len(marker), [0, 0]]:
                        break
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.01)
                backchannel.send(observed)
            finally:
                os.close(fd)

        with debug.Session() as session:
            session.captured_output = set()
            session.config["redirectOutput"] = redirect
            backchannel = session.open_backchannel()

            def run_in_terminal(args, cwd, env):
                session.spawn_debuggee.env.update(env)
                session.spawn_debuggee(args[1:], cwd or None, args[0], new_console=True)
                session.debuggee_is_launcher = True
                return {}

            session.run_in_terminal = run_in_terminal
            with runners.launch(
                session, targets.Program(code_to_debug), console="externalTerminal"
            ):
                pass
            observed = backchannel.receive()

        assert session.output("stdout") == (
            "console clear marker\n\f" if redirect else ""
        )
        assert observed == [" " * len("console clear marker"), [0, 0]]

    @pytest.mark.parametrize("redirect_output", ["", "redirect_output"])
    def test_pythonw_output(pyfile, target, run, redirect_output):
        @pyfile
        def code_to_debug():
            import debuggee

            debuggee.setup()
            print("ok")
            ()  # @wait_for_output

        with debug.Session() as session:
            # Don't capture launcher output - we want to see how it handles not
            # having sys.stdin and sys.stdout available.
            session.captured_output = set()

            session.config["pythonPath"] = sys.executable + "/../pythonw.exe"
            session.config["redirectOutput"] = bool(redirect_output)

            with run(session, target(code_to_debug)):
                session.set_breakpoints(code_to_debug, all)

            session.wait_for_stop()
            session.request_continue()

        assert session.output("stdout") == ("ok\n" if redirect_output else "")
