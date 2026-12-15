# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Trace Python entries on threads scheduled through the Qt 6 bindings."""

from __future__ import annotations

import functools
import inspect
import os
import sys
import threading
import weakref
from types import FunctionType

from debugpy.server.gui import QT_BINDINGS, loaded_qt_cores


_MISSING = object()


class _QtCoreLoader:
    def __init__(self, loader, observe):
        self._loader = loader
        self._observe = observe

    def create_module(self, spec):
        return self._loader.create_module(spec)

    def exec_module(self, module):
        module.__loader__ = module.__spec__.loader = self._loader
        self._loader.exec_module(module)
        self._observe()

    def __getattr__(self, name):
        return getattr(self._loader, name)


class _RunHook:
    def __init__(self, worker, owner, base):
        self.worker = weakref.ref(worker)
        self._base = base
        self.original = object.__getattribute__(worker, "__dict__").get("run", _MISSING)
        cls = type(worker)
        if self.original is _MISSING:
            descriptor = inspect.getattr_static(cls, "run")
            native_thread = owner._core.QThread
            # Calling the original native run can redispatch to the Python override.
            if descriptor is vars(native_thread)["run"]:
                exec_loop = inspect.getattr_static(native_thread, "exec")

                def invoke(worker, args, kwargs):
                    exec_loop.__get__(worker, cls)(*args, **kwargs)
            else:

                def invoke(worker, args, kwargs):
                    return descriptor.__get__(worker, cls)(*args, **kwargs)
        else:
            original = self.original

            def invoke(worker, args, kwargs):
                return original(*args, **kwargs)

        def run(*args, **kwargs):
            worker = self.worker()
            if worker is None:
                raise ReferenceError("The Qt worker no longer exists")
            if not owner.is_active():
                return invoke(worker, args, kwargs)
            with owner._engine.trace_native_callback(owner.is_active):
                return invoke(worker, args, kwargs)

        run._debugpy_qt_owner = owner
        self._run = weakref.ref(run)
        # Use the binding's setter so Shiboken clears its virtual-method cache.
        base.__setattr__(worker, "run", run)

    def restore(self):
        worker = self.worker()
        run = self._run()
        if worker is None or run is None:
            return
        namespace = object.__getattribute__(worker, "__dict__")
        if namespace.get("run") is not run:
            return
        if self.original is _MISSING:
            self._base.__delattr__(worker, "run")
        else:
            self._base.__setattr__(worker, "run", self.original)


class QtThreads:
    def __init__(self, mode, engine, report):
        packages = QT_BINDINGS.values() if mode == "auto" else (QT_BINDINGS[mode],)
        self._module_names = {f"{package}.QtCore" for package in packages}
        self._engine = engine
        self._report = weakref.WeakMethod(report)
        self._lock = threading.RLock()
        self._pid = os.getpid()
        self._closed = False
        self._ambiguous = False
        self._patches = []
        self._pending = weakref.WeakSet()
        self._core = None

    def start(self):
        sys.meta_path.insert(0, self)
        self._observe_bindings()

    def is_active(self):
        return not self._closed and not self._ambiguous and self._pid == os.getpid()

    def find_spec(self, fullname, path=None, target=None):
        if fullname not in self._module_names or not self.is_active():
            return None
        delegate = iter(tuple(sys.meta_path))
        for finder in delegate:
            if finder is self:
                break
        for finder in delegate:
            find_spec = getattr(finder, "find_spec", None)
            if find_spec is not None:
                spec = find_spec(fullname, path, target)
                if spec is not None:
                    if hasattr(spec.loader, "exec_module"):
                        spec.loader = _QtCoreLoader(spec.loader, self._observe_bindings)
                    return spec
        return None

    def _observe_bindings(self):
        with self._engine.suppress_current_thread_tracing(), self._lock:
            if not self.is_active():
                return
            cores = [
                core
                for core in loaded_qt_cores()
                if core.__name__ in self._module_names
            ]
            if len(cores) > 1:
                self._ambiguous = True
                self._restore_patches()
                message = (
                    "qt='auto' cannot choose between loaded PySide6 and PyQt6 bindings. "
                    "Select qt='pyside6' or qt='pyqt6' explicitly."
                )
            elif (
                self._engine.needs_native_thread_tracing
                and cores
                and self._core is None
            ):
                try:
                    self._install(cores[0])
                except (AttributeError, TypeError) as exc:
                    self._restore_patches()
                    message = f"Could not enable Qt thread tracing for {cores[0].__name__}: {exc}"
                else:
                    return
            else:
                return

        report = self._report()
        if report is not None:
            report(message)

    def _install(self, core):
        self._patch(core.QThread, "start", self._thread_start)
        self._patch(core.QThreadPool, "start", self._pool_start)
        self._patch(core.QThreadPool, "tryStart", self._pool_start)
        self._core = core

    def _patch(self, cls, name, wrap):
        original = vars(cls)[name]
        replacement = functools.wraps(original)(wrap(getattr(cls, name)))
        setattr(cls, name, replacement)
        self._patches.append((cls, name, original, replacement))

    def _thread_start(self, original):
        def start(thread, *args, **kwargs):
            hook = self._arm(thread, is_thread=True) if self.is_active() else None
            try:
                return original(thread, *args, **kwargs)
            except BaseException:
                self._unarm(hook)
                raise

        return start

    def _pool_start(self, original):
        def start(pool, *args, **kwargs):
            runnable = args[0] if args else kwargs.get("runnable")
            core = self._core
            hook = None
            if core is not None and isinstance(runnable, core.QRunnable):
                hook = self._arm(runnable)
            try:
                result = original(pool, *args, **kwargs)
            except BaseException:
                self._unarm(hook)
                raise
            if result is False:
                self._unarm(hook)
            return result

        return start

    def _arm(self, worker, *, is_thread=False):
        with self._engine.suppress_current_thread_tracing(), self._lock:
            if not self.is_active():
                return None
            core = self._core
            if core is None or (is_thread and core.QThread.isRunning(worker)):
                return None
            current = object.__getattribute__(worker, "__dict__").get("run")
            if (
                isinstance(current, FunctionType)
                and getattr(current, "_debugpy_qt_owner", None) is self
            ):
                # The same QRunnable may be enqueued multiple times with
                # autoDelete disabled. One wrapper covers concurrent dispatch.
                return None
            base = core.QThread if is_thread else core.QRunnable
            hook = _RunHook(worker, self, base)
            self._pending.add(hook)
            return hook

    def _unarm(self, hook):
        if hook is not None:
            with self._engine.suppress_current_thread_tracing(), self._lock:
                hook.restore()

    def _restore_patches(self):
        for cls, name, original, replacement in reversed(self._patches):
            if vars(cls).get(name) is replacement:
                setattr(cls, name, original)
        self._patches.clear()
        self._core = None
        for hook in tuple(self._pending):
            hook.restore()
        self._pending.clear()

    def close(self, *, after_fork=False):
        self._closed = True
        if after_fork:
            self._lock._at_fork_reinit()
        with self._engine.suppress_current_thread_tracing(), self._lock:
            if sys.meta_path is not None and self in sys.meta_path:
                sys.meta_path.remove(self)
            self._restore_patches()
