# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Real threading primitives, saved before gevent can patch them.

gevent.monkey.patch_all() replaces _thread.allocate_lock (and other primitives)
with gevent-aware versions. Our debugger needs real OS-level synchronization
primitives that bypass gevent entirely, because:

1. Thread suspension (_cvar.wait()) must truly block the OS thread — the handler
   thread (a separate real OS thread) wakes it up via notify_all().
2. The handler/parser threads need real locks for their Condition variables,
   since gevent's hub may be blocked when they need to communicate.

This module MUST be imported before user code can call monkey.patch_all().
"""

import _thread as _real_thread_module
import contextlib
import contextvars
import sys
import threading
from types import CodeType
from typing import Callable

try:
    from _queue import SimpleQueue as RealSimpleQueue
except ImportError:  # pragma: no cover
    from queue import SimpleQueue as RealSimpleQueue  # noqa: F401

from debugpy.common.typing import override

_real_allocate_lock = _real_thread_module.allocate_lock
_real_get_ident = _real_thread_module.get_ident
_real_rlock = _real_thread_module.RLock
_real_start_new_thread = _real_thread_module.start_new_thread
_real_start_joinable_thread = getattr(
    _real_thread_module, "start_joinable_thread", None
)
_real_thread_handle = getattr(_real_thread_module, "_ThreadHandle", None)
_hidden_thread = _real_thread_module._local()


@contextlib.contextmanager
def reset_after_fork(lock):
    """Reset an RLock or RLock-backed condition for child initialization."""
    owned = lock._is_owned()
    state = lock._release_save() if owned else None
    try:
        lock._at_fork_reinit()
        yield
    finally:
        # The surviving thread can still have active lock scopes on its stack.
        # Restore them only after the new debugger threads finish configuring.
        if owned:
            lock._acquire_restore(state)


class RealCondition(threading.Condition):
    """A threading.Condition that uses real OS locks for waiters.

    After gevent.monkey.patch_all(), threading.Condition.wait() creates waiter
    locks via the patched _thread.allocate_lock. When a greenlet blocks on such
    a lock with no other greenlets available, gevent raises LoopExit. Even for
    real OS threads, gevent locks may route through the hub, which can deadlock
    if the hub's OS thread is itself blocked.

    By using saved real OS locks (captured at import time, before gevent
    patches), we bypass gevent entirely.
    """

    _is_owned: Callable[[], bool]

    def __init__(self, lock=None):
        super().__init__(_real_rlock() if lock is None else lock)

    @override
    def wait(self, timeout=None):
        if not self._is_owned():
            raise RuntimeError("cannot wait on un-acquired lock")
        waiter = _real_allocate_lock()
        waiter.acquire()
        self._waiters.append(waiter)
        saved_state = self._release_save()
        gotit = False
        try:
            if timeout is None:
                waiter.acquire()
                gotit = True
            else:
                if timeout > 0:
                    gotit = waiter.acquire(True, timeout)
                else:
                    gotit = waiter.acquire(False)
            return gotit
        finally:
            self._acquire_restore(saved_state)
            if not gotit:
                try:
                    self._waiters.remove(waiter)
                except ValueError:
                    pass


class _RealEvent(threading.Event):
    def __init__(self):
        self._cond = RealCondition(_real_allocate_lock())
        self._flag = False


class RealThread(threading.Thread):
    """A stdlib thread whose startup cannot be redirected to a greenlet."""

    _initialized: bool
    _bootstrap: Callable[[], None]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._started = _RealEvent()
        if _real_thread_handle is not None:
            handle = _real_thread_handle()
            if hasattr(self, "_os_thread_handle"):
                self._os_thread_handle = handle
            else:
                self._handle = handle

    @override
    def start(self):
        if not self._initialized:
            raise RuntimeError("thread.__init__() not called")
        if self._started.is_set():
            raise RuntimeError("threads can only be started once")

        # Python 3.14+ runs the bootstrap in this context.
        if hasattr(self, "_context") and self._context is None:
            self._context = (
                contextvars.copy_context()
                if getattr(sys.flags, "thread_inherit_context", False)
                else contextvars.Context()
            )

        bootstrap = (
            self._bootstrap_hidden if getattr(self, "is_debugpy_thread", False) else self._bootstrap
        )

        with getattr(threading, "_active_limbo_lock"):
            getattr(threading, "_limbo")[self] = self
        try:
            if _real_start_joinable_thread is None:
                _real_start_new_thread(bootstrap, ())
            else:
                handle = (
                    self._os_thread_handle
                    if hasattr(self, "_os_thread_handle")
                    else self._handle
                )
                _real_start_joinable_thread(
                    bootstrap, handle=handle, daemon=self.daemon
                )
        except Exception:
            with getattr(threading, "_active_limbo_lock"):
                del getattr(threading, "_limbo")[self]
            raise
        self._started.wait()

    def _bootstrap_hidden(self):
        # Keep the marker after threading unregisters the worker, until thread exit.
        _hidden_thread.active = True
        self._bootstrap()

    def _delete(self):
        # The ident function can change after this thread was registered.
        with getattr(threading, "_active_limbo_lock"):
            del getattr(threading, "_active")[self.ident]


_hidden_bootstrap_code = RealThread._bootstrap_hidden.__code__


def is_hidden_thread_event(code: CodeType) -> bool:
    # The wrapper itself can receive events before assigning the marker.
    return code is _hidden_bootstrap_code or getattr(_hidden_thread, "active", False)
