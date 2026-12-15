# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import importlib.util
import os
import sys
import sysconfig

import pytest

from tests import debug
from tests.debug import runners, targets
from tests.patterns import some


pytestmark = pytest.mark.skipif(
    sysconfig.get_config_var("Py_GIL_DISABLED"),
    reason="GUI integrations require a GIL-enabled Python build",
)


def _require(*modules):
    for module in modules:
        if importlib.util.find_spec(module) is None:
            pytest.skip(f"Optional GUI test dependency {module} is not installed")


def _evaluate(session, stop, expression):
    return session.request(
        "evaluate", {"expression": expression, "frameId": stop.frame_id}
    )["result"]


@pytest.mark.parametrize("binding", ["PySide6", "PyQt6"])
def test_qt_workers(pyfile, tracing_backend, binding):
    _require(binding)

    @pyfile
    def app():
        import importlib
        import sys
        import threading

        import debuggee

        debuggee.setup()
        import debugpy

        # Keep dependency import overhead out of the DAP timing assertions.
        debugpy.trace_this_thread(False)
        qt = importlib.import_module(sys.argv[1] + ".QtCore")
        debugpy.trace_this_thread(True)
        application = qt.QCoreApplication([])
        slot = qt.Slot if hasattr(qt, "Slot") else qt.pyqtSlot
        main_id = threading.get_ident()
        called = []

        def direct():
            assert threading.get_ident() != main_id
            called.append("direct")  # @direct

        def disconnected():
            raise AssertionError("A disconnected slot was called")

        def work(kind):
            assert threading.get_ident() != main_id
            first = kind  # @worker
            called.append(first)  # @next
            try:
                raise ValueError(f"{kind} raised")  # @raised
            except ValueError:
                pass

        class Thread(qt.QThread):
            def run(self):
                work("thread")

        class Worker(qt.QObject):
            @slot()
            def run(self):
                try:
                    work("queued")
                finally:
                    qt.QThread.currentThread().quit()

        class Runnable(qt.QRunnable):
            def run(self):
                work("runnable")

        thread = Thread()
        thread.start()
        assert thread.wait()

        thread = qt.QThread()
        worker = Worker()
        worker.moveToThread(thread)
        thread.started.connect(disconnected)
        thread.started.disconnect(disconnected)
        thread.started.connect(direct, qt.Qt.ConnectionType.DirectConnection)
        thread.started.connect(worker.run, qt.Qt.ConnectionType.QueuedConnection)
        thread.start()
        assert thread.wait()

        pool = qt.QThreadPool()
        runnable = Runnable()
        runnable.setAutoDelete(False)
        pool.start(runnable)
        assert pool.waitForDone()
        assert pool.tryStart(runnable)
        assert pool.waitForDone()
        assert application is qt.QCoreApplication.instance()
        assert called == ["thread", "direct", "queued", "runnable", "runnable"]

    with debug.Session() as session:
        session.config["qt"] = "auto" if binding == "PySide6" else "pyqt6"
        with runners.launch(session, targets.Program(app, [binding])):
            lines = ["worker"]
            if tracing_backend == "monitoring":
                lines.append("direct")
            session.set_breakpoints(app, lines)
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        for kind in ("thread", "queued", "runnable", "runnable"):
            if kind == "queued" and tracing_backend == "monitoring":
                session.wait_for_stop(
                    "breakpoint", expected_frames=[some.dap.frame(app, line="direct")]
                )
                session.request_continue()
            stop = session.wait_for_stop(
                "breakpoint", expected_frames=[some.dap.frame(app, line="worker")]
            )
            assert _evaluate(session, stop, "kind") == repr(kind)
            session.request("next", {"threadId": stop.thread_id}, freeze=False)
            session.wait_for_stop(
                "step", expected_frames=[some.dap.frame(app, line="next")]
            )
            session.request_continue()
            session.wait_for_stop(
                "exception",
                expected_frames=[some.dap.frame(app, line="raised")],
                expected_description=f"{kind} raised",
            )
            session.request_continue()


@pytest.mark.parametrize("binding", ["PySide6", "PyQt6"])
def test_uncaught_qt_worker_exception_chains_to_application(
    pyfile, tracing_backend, binding
):
    _require(binding)

    @pyfile
    def app():
        import importlib
        import sys

        import debuggee

        seen = []
        sys.excepthook = lambda _, exc, tb: seen.append(str(exc))
        qt = importlib.import_module(sys.argv[1] + ".QtCore")
        debuggee.setup()

        class Worker(qt.QThread):
            def run(self):
                raise RuntimeError("Qt worker failed")  # @uncaught

        worker = Worker()
        worker.start()
        assert worker.wait()
        assert seen == ["Qt worker failed"]

    with debug.Session() as session:
        session.config["qt"] = binding.lower()
        with runners.attach_connect["api"](session, targets.Program(app, [binding])):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})
        session.wait_for_stop(
            "exception",
            expected_frames=[some.dap.frame(app, line="uncaught")],
            expected_description="Qt worker failed",
        )
        session.request_continue()


@pytest.mark.parametrize(
    "mode, toolkit",
    [
        ("qt", "PySide6"),
        ("qt6", "PyQt6"),
        ("tk", "tk"),
        ("matplotlib", "PySide6"),
        ("matplotlib", "tk"),
    ],
    ids=["pyside6", "pyqt6", "tk", "qtagg", "tkagg"],
)
def test_gui_events_during_main_thread_stop(pyfile, tracing_backend, mode, toolkit):
    if toolkit == "tk":
        _require("tkinter", "_tkinter")
        if sys.platform.startswith("linux") and not os.getenv("DISPLAY"):
            pytest.skip("Tk GUI tests require a display (for example Xvfb)")
    else:
        _require(toolkit)
    if mode == "matplotlib":
        _require("matplotlib")

    @pyfile
    def app():
        import importlib
        import sys
        import threading

        import debuggee
        import debugpy
        from debuggee import backchannel

        mode, toolkit = sys.argv[1:]
        if mode != "matplotlib":
            debuggee.setup()
            debugpy.trace_this_thread(False)
        main_id = threading.get_native_id()
        if toolkit != "tk":
            widgets = importlib.import_module(toolkit + ".QtWidgets")
            core = importlib.import_module(toolkit + ".QtCore")
            application = widgets.QApplication([])
        if mode == "matplotlib":
            import matplotlib
            import matplotlib.pyplot as plt

            backend = "TkAgg" if toolkit == "tk" else "QtAgg"
            matplotlib.use(backend)
            figure = plt.figure()
            if toolkit == "tk":
                window = figure.canvas.get_tk_widget()
        elif toolkit == "tk":
            import tkinter

            window = tkinter.Tk()
            window.withdraw()
        if mode == "matplotlib":
            # Test pumping an existing canvas, not tracing backend imports.
            debuggee.setup()
        else:
            debugpy.trace_this_thread(True)

        def callback():
            assert threading.get_native_id() == main_id
            debugpy.breakpoint()
            try:
                raise ValueError("GUI callback")  # @callback
            except ValueError:
                debugpy.trigger_exception_handler(as_uncaught=False)
            backchannel.send("gui callback ran")

        def schedule():
            if toolkit == "tk":
                window.after(0, callback)
            else:
                core.QTimer.singleShot(0, callback)

        waiting = True  # @pause
        assert waiting  # @next
        if mode == "matplotlib":
            assert matplotlib.get_backend() == backend
            plt.close(figure)
        elif toolkit == "tk":
            window.destroy()
        else:
            assert application is widgets.QApplication.instance()

    with debug.Session() as session:
        session.config["guiEventLoop"] = mode
        env = {
            "QT_API": toolkit.lower(),
            "QT_QPA_PLATFORM": "offscreen",
        }
        if mode == "matplotlib":
            session.spawn_debuggee.env.update(env)
            run = runners.attach_listen["api"]
        else:
            session.config["env"] = env
            run = runners.launch
        backchannel = session.open_backchannel(timeout=20)
        with run(session, targets.Program(app, [mode, toolkit])):
            session.set_breakpoints(app, ["pause", "callback"])

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(app, line="pause")]
        )
        session.request("setExceptionBreakpoints", {"filters": ["raised"]})
        assert _evaluate(session, stop, "schedule()") == "None"
        assert backchannel.receive() == "gui callback ran"
        frames = session.request("stackTrace", {"threadId": stop.thread_id})[
            "stackFrames"
        ]
        assert frames[0]["id"] == stop.frame_id
        assert (
            _evaluate(session, stop, "threading.get_native_id() == main_id") == "True"
        )
        session.request("next", {"threadId": stop.thread_id}, freeze=False)
        session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(app, line="next")]
        )
        session.request_continue()


def test_disconnect_retires_gui_pass_and_qt_hooks_before_reattach(
    pyfile, tracing_backend
):
    _require("PySide6")

    @pyfile
    def app():
        import time

        import debuggee
        import debugpy
        from debuggee import backchannel, scratchpad
        from PySide6 import QtCore as qt

        application = qt.QCoreApplication([])
        original_start = vars(qt.QThread)["start"]

        class Worker(qt.QThread):
            def run(self):
                assert self.stage  # @restarted

        worker = Worker()
        worker.stage = "before attach"
        worker.start()
        assert worker.wait()
        debuggee.setup()
        worker.stage = "after attach"
        worker.start()
        assert worker.wait()
        ticks = []

        def block():
            backchannel.send("entered Qt callback")
            assert backchannel.receive() == "return"
            qt.QTimer.singleShot(0, lambda: ticks.append("late"))

        ready = True  # @first
        assert ready
        assert vars(qt.QThread)["start"] is original_start
        assert "run" not in vars(worker)
        backchannel.send("restored")

        scratchpad["finished"] = False
        while not scratchpad["finished"]:
            time.sleep(0.02)
            debugpy.breakpoint()

        assert ticks == []
        application.processEvents()
        assert ticks == ["late"]

    with debug.Session() as first:
        first.expected_exit_code = None
        first.captured_output = set()
        first.config.update({"qt": "pyside6", "guiEventLoop": "qt"})
        backchannel = first.open_backchannel(timeout=20)
        with runners.attach_connect["api"](first, targets.Program(app)):
            first.set_breakpoints(app, ["restarted", "first"])
            sockets = first.expected_adapter_sockets.copy()
            exit_code_unavailable = first.exit_code_unavailable
        stop = first.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(app, line="restarted")]
        )
        assert _evaluate(first, stop, "self.stage") == "'after attach'"
        first.request_continue()
        stop = first.wait_for_stop("breakpoint")
        installed = _evaluate(
            first, stop, 'vars(qt.QThread)["start"] is not original_start'
        )
        assert installed == str(tracing_backend == "settrace")
        assert _evaluate(first, stop, "qt.QTimer.singleShot(0, block)") == "None"
        assert backchannel.receive() == "entered Qt callback"
        first.disconnect()
        backchannel.send("return")
        assert backchannel.receive() == "restored"

    with debug.Session() as second:
        second.captured_output = set()
        second.expected_exit_code = None
        second.exit_code_unavailable = exit_code_unavailable
        second.config.update(first.config)
        del second.config["qt"]
        del second.config["guiEventLoop"]
        second.expected_adapter_sockets = sockets
        second.connect_to_adapter(
            (second.config["connect"]["host"], second.config["connect"]["port"])
        )
        with second.request_attach():
            pass
        stop = second.wait_for_stop("breakpoint")
        assert (
            _evaluate(second, stop, 'vars(qt.QThread)["start"] is original_start')
            == "True"
        )
        assert _evaluate(second, stop, "ticks") == "[]"
        assert (
            _evaluate(second, stop, 'scratchpad.__setitem__("finished", True)')
            == "None"
        )
        second.request_continue()
        second.wait_for_exit()
