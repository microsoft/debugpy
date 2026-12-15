# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Optional, debuggee-side GUI integrations."""

from __future__ import annotations

import importlib.util
import os
import sys
import sysconfig
import threading
from dataclasses import dataclass

from debugpy.common import log, messaging
from debugpy.server.tracing._state import defer_until_unlocked


QT_BINDINGS = {"pyside6": "PySide6", "pyqt6": "PyQt6"}


def loaded_qt_cores():
    return tuple(
        module
        for package in QT_BINDINGS.values()
        if (module := sys.modules.get(f"{package}.QtCore")) is not None
        and getattr(module, "QCoreApplication", None) is not None
    )


def _available(module):
    return sys.modules.get(module) is not None or (
        importlib.util.find_spec(module) is not None
    )


@dataclass(frozen=True)
class GuiSettings:
    qt: str = "none"
    event_loop: str = "none"

    def check_dependencies(self):
        if self.qt == self.event_loop == "none":
            return
        if sysconfig.get_config_var("Py_GIL_DISABLED"):
            raise ValueError(
                "Qt and GUI event-loop integration require a GIL-enabled Python "
                "build. Use a non-free-threaded debuggee or set both options to 'none'."
            )

        def require(option, value, *modules):
            try:
                available = any(_available(module) for module in modules)
            except (ImportError, ValueError) as exc:
                raise ValueError(
                    f"{option}={value!r} could not check for "
                    f"{' or '.join(modules)} in the debuggee: {exc}"
                ) from exc
            if not available:
                raise ValueError(
                    f"{option}={value!r} requires {' or '.join(modules)}. "
                    "Install it in the debuggee's Python environment or set "
                    f"{option} to 'none'."
                )

        if self.qt in QT_BINDINGS:
            require("qt", self.qt, QT_BINDINGS[self.qt])
        elif self.qt == "auto":
            require("qt", self.qt, *QT_BINDINGS.values())

        if self.event_loop in ("qt", "qt6"):
            require("guiEventLoop", self.event_loop, *QT_BINDINGS.values())
        elif self.event_loop == "tk":
            for name in ("tkinter", "_tkinter"):
                require("guiEventLoop", self.event_loop, name)
        elif self.event_loop == "matplotlib":
            require("guiEventLoop", self.event_loop, "matplotlib")


class GuiSession:
    interval = 0.02

    def __init__(self, settings, engine, channel):
        self.settings = settings
        self.engine = engine
        self.channel = channel
        self._closed = False
        self._pid = os.getpid()
        self._pump_failed = False
        self._pump_warnings = set()
        self._qt_threads = None

    def start(self):
        qt = self.settings.qt
        if qt != "none" and (self.engine.needs_native_thread_tracing or qt == "auto"):
            from debugpy.server.qt_threads import QtThreads

            self._qt_threads = QtThreads(qt, self.engine, self._report)
            self._qt_threads.start()

    def retire(self):
        self._closed = True

    def close(self, *, after_fork=False):
        self.retire()
        if self._qt_threads is not None:
            self._qt_threads.close(after_fork=after_fork)
            self._qt_threads = None

    def can_pump_on(self):
        main = threading.main_thread()
        on_main_thread = (
            threading.get_native_id() == main.native_id
            if main.native_id is not None
            else threading.get_ident() == main.ident
        )
        return (
            self.settings.event_loop != "none"
            and not self._closed
            and not self._pump_failed
            and self._pid == os.getpid()
            and on_main_thread
        )

    def pump(self):
        if self._closed:
            return
        try:
            mode = self.settings.event_loop
            if mode in ("qt", "qt6"):
                cores = loaded_qt_cores()
                if len(cores) > 1:
                    self._warn_once(
                        "guiEventLoop='qt' cannot choose between loaded Qt 6 bindings. "
                        "Use a single Qt binding, or use 'matplotlib' for its canvas."
                    )
                elif cores:
                    self._pump_qt(cores[0])
            elif mode == "tk":
                tk = sys.modules.get("tkinter")
                root = getattr(tk, "_default_root", None)
                if root is not None:
                    self._pump_tk(root.tk)
            elif mode == "matplotlib":
                self._pump_matplotlib()
        except Exception as exc:
            # A failed toolkit call must not unwind the debugger's suspension loop.
            self._pump_failed = True
            self._report(f"guiEventLoop={mode!r} disabled after a toolkit error: {exc}")

    @staticmethod
    def _pump_qt(core):
        app = core.QCoreApplication.instance()
        if app is not None and app.thread() == core.QThread.currentThread():
            # Use the snapshot overload; do not wait for or chase newly posted events.
            core.QCoreApplication.processEvents(
                core.QEventLoop.ProcessEventsFlag.AllEvents
            )

    @staticmethod
    def _pump_tk(interpreter):
        try:
            # eval checks the Tcl interpreter's owner without executing any commands.
            interpreter.eval("")
        except RuntimeError as exc:
            if str(exc) != "Calling Tcl from different apartment":
                raise
            return
        interpreter.dooneevent(sys.modules["_tkinter"].DONT_WAIT)

    def _pump_matplotlib(self):
        helpers = sys.modules.get("matplotlib._pylab_helpers")
        if helpers is None:
            return
        manager = helpers.Gcf.get_active()
        if manager is None:
            return
        canvas = manager.canvas
        qt_backend = sys.modules.get("matplotlib.backends.backend_qtagg")
        tk_backend = sys.modules.get("matplotlib.backends.backend_tkagg")
        if isinstance(canvas, getattr(qt_backend, "FigureCanvasQTAgg", ())):
            compat = sys.modules.get("matplotlib.backends.qt_compat")
            core = getattr(compat, "QtCore", None)
            if core in loaded_qt_cores():
                self._pump_qt(core)
                return
        elif isinstance(canvas, getattr(tk_backend, "FigureCanvasTkAgg", ())):
            self._pump_tk(canvas.get_tk_widget().tk)
            return
        self._warn_once(
            "guiEventLoop='matplotlib' cannot process events for "
            f"{type(canvas).__module__}.{type(canvas).__name__}. "
            "Use QtAgg with a Qt 6 binding or TkAgg, or set guiEventLoop to 'none'."
        )

    def _warn_once(self, message):
        if message not in self._pump_warnings:
            self._pump_warnings.add(message)
            self._report(message)

    def _report(self, message):
        if self._closed or self._pid != os.getpid():
            return
        if defer_until_unlocked(self._report, message):
            return
        log.warning("{0}", message)
        channel = self.channel
        try:
            with channel:
                if not self._closed:
                    channel.send_event(
                        "output", {"category": "important", "output": message + "\n"}
                    )
        except messaging.JsonIOError as exc:
            if exc.stream is not channel.stream or not (
                isinstance(exc, messaging.NoMoreMessages)
                or isinstance(exc.cause, OSError)
            ):
                raise
            log.warning("GUI integration diagnostic channel closed: {0}", exc)
