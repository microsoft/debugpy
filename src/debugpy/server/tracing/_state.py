# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Shared module-level state for the tracing package.

Holds the single global condition variable that guards all breakpoint and
stepping state, the generator/coroutine code flags, and the breakpoint-change
notification hook. Kept in its own dependency-light module so the topical
submodules (frames, stepping, breakpoints) can share it without importing each
other or the package __init__ (which would create import cycles).
"""

from __future__ import annotations

import inspect
import threading
from collections import deque
from contextlib import contextmanager
from functools import partial

from debugpy.common._real_threading import RealCondition, _real_rlock


# Combined code object flags for generators, coroutines, and async generators.
# Used to detect frames that can yield/suspend and resume later.
_GENERATOR_AND_COROUTINE_FLAGS = (
    inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR
)

# Shared for all global state pertaining to breakpoints and stepping.
# Use RLock to allow reentrant acquisition (e.g., _trace_line -> is_triggered)
# Use RealCondition so gevent's monkey-patching doesn't affect our locks.
_cvar = RealCondition(threading.RLock())
# Serialize binding publication with monitoring mask writes. Acquire before
# _cvar, and do not hold _cvar while calling the monitoring runtime.
_monitoring_lock = _real_rlock()

_deferred = threading.local()


def defer_until_unlocked(callback, *args, **kwargs) -> bool:
    """Queue reentrant work that must not acquire locks or send events under _cvar."""
    if not _cvar._is_owned():
        return False
    if not hasattr(_deferred, "callbacks"):
        _deferred.callbacks = deque()
    _deferred.callbacks.append(partial(callback, *args, **kwargs))
    return True


class _TracingCallbackDrain:
    __slots__ = ()

    def __enter__(self):
        pass

    def __exit__(self, exc_type, exc_value, traceback):
        callbacks = getattr(_deferred, "callbacks", ())
        if callbacks and not getattr(_deferred, "draining", False) and not _cvar._is_owned():
            _deferred.draining = True
            try:
                while callbacks:
                    callbacks.popleft()()
            finally:
                # Do not retain user objects if a callback aborts the drain.
                if callbacks:
                    callbacks.clear()
                _deferred.draining = False


_callback_drain = _TracingCallbackDrain()


def drain_tracing_callbacks():
    """Drain deferred work after the outermost tracing lock has been released."""
    return _callback_drain


def reset_for_fork():
    """Discard inherited deferred work in the child without running callbacks."""
    global _deferred
    deferred = _deferred
    callbacks = getattr(deferred, "callbacks", None)
    if callbacks is not None:
        # An interrupted drain can still hold a reference to this queue.
        callbacks.clear()
    _deferred = threading.local()


def _invalidate_breakpoint_bindings():
    from debugpy.server.tracing.tracer import tracer

    tracer._invalidate_code_info()


@contextmanager
def changing_breakpoint_bindings(*, needs_lines: bool = True):
    from debugpy.server.tracing.tracer import tracer

    prepared = False
    try:
        with tracer._engine.suppress_current_thread_tracing(), _monitoring_lock:
            if needs_lines:
                prepared = tracer._engine.prepare_breakpoint_change()
            with _cvar:
                yield
    except Exception:
        if prepared:
            tracer._engine.on_execution_state_changed()
        raise


def _on_breakpoints_changed():
    """Notify the tracing engine that breakpoint state has changed."""
    # Imported lazily: the tracer is created at the bottom of the tracing
    # package __init__, but Breakpoint.__init__ calls this during construction,
    # which can happen during module initialization.
    from debugpy.server.tracing.tracer import tracer as _t

    _t._engine.on_breakpoints_changed()
