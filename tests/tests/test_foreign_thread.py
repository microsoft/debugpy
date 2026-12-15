# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Regression tests for foreign-thread handling (microsoft/debugpy#2016).

The tracer resolves the current thread on every suspend/event. Calling
threading.current_thread() on a thread created outside the threading module
(e.g. by a C extension or _thread.start_new_thread) materializes a _DummyThread
whose _DeleteDummyThreadOnDel finalizer prints a benign TypeError at interpreter
shutdown on Python 3.13+. debugpy must resolve such threads without forcing
_DummyThread creation.
"""

import _thread
import threading

from debugpy.server.tracing import frames


def test_current_python_thread_managed_thread_matches_current_thread():
    # On a normal threading-managed thread the helper returns the same object as
    # threading.current_thread().
    assert frames._current_python_thread() is threading.current_thread()


def test_current_python_thread_no_dummy_for_foreign_thread():
    result = {}
    done = threading.Event()

    def worker():
        try:
            ident = threading.get_ident()
            t = frames._current_python_thread()
            result["ident"] = t.ident
            result["expected"] = ident
            # debugpy must NOT have materialized a _DummyThread in
            # threading._active for this foreign thread.
            active = threading._active.get(ident)
            result["active_type"] = (
                type(active).__name__ if active is not None else None
            )
        finally:
            done.set()

    _thread.start_new_thread(worker, ())
    assert done.wait(5), "worker thread did not finish"
    assert result["ident"] == result["expected"]
    # If the helper regressed to threading.current_thread(), a _DummyThread would
    # appear in threading._active and this assertion would fail.
    assert result["active_type"] != "_DummyThread", (
        "debugpy materialized a _DummyThread for a foreign thread"
    )
