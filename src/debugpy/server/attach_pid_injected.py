# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Script injected into the debuggee process during attach-to-PID.

This script is injected into the target process via:
- sys.remote_exec (Python 3.14+)
- Native code injection via gdb/lldb or a Windows DLL (fallback)

It sets up debugpy in the target process to listen or connect.
"""

import os


__file__ = os.path.abspath(__file__)
_debugpy_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))


def _get_main_thread_id(*, current_thread_is_main=False):
    import _thread
    import sys

    get_main_ident = getattr(_thread, "_get_main_thread_ident", None)
    if get_main_ident is not None:
        return get_main_ident()

    current = _thread.get_ident()
    if current_thread_is_main or (
        sys.platform.startswith("linux") and _thread.get_native_id() == os.getpid()
    ):
        # Linux exposes the process leader as both the PID and native thread ID.
        return current

    candidates = []
    for ident, frame in sys._current_frames().items():
        while frame.f_back is not None:
            frame = frame.f_back
        module_entry = (
            frame.f_code.co_name == "<module>"
            and frame.f_globals.get("__name__") == "__main__"
        )
        runpy_entry = frame.f_code.co_name in (
            "_run_module_as_main",
            "run_module",
            "run_path",
        ) and os.path.basename(frame.f_code.co_filename) in (
            "runpy.py",
            "<frozen runpy>",
        )
        if module_entry or runpy_entry:
            candidates.append(ident)

    if len(candidates) > 1 and current in candidates:
        candidates.remove(current)
    if len(candidates) != 1:
        raise RuntimeError(
            "Cannot identify the main Python thread before importing threading"
        )
    return candidates[0]


def _loaded_threading_is_authoritative(threading):
    import _thread

    if threading is None or hasattr(_thread, "_get_main_thread_ident"):
        return False
    lock = getattr(threading, "_active_limbo_lock", None)
    if lock is not None:
        with lock:
            if threading._SHUTTING_DOWN:
                raise RuntimeError(
                    "Cannot initialize threading while the interpreter is shutting down"
                )
    return True


def _prepare_threading(*, current_thread_is_main=False):
    import _thread
    import sys

    threading = sys.modules.get("threading")
    if _loaded_threading_is_authoritative(threading):
        # Older CPython does not expose a frame-independent runtime identity.
        # An application-owned threading import is already authoritative.
        return

    try:
        main_ident = _get_main_thread_id(
            current_thread_is_main=current_thread_is_main
        )
    except RuntimeError:
        # The application can finish importing threading while the injected
        # worker is inspecting frames, including during interpreter shutdown.
        threading = sys.modules.get("threading")
        if _loaded_threading_is_authoritative(threading):
            return
        raise
    current_ident = _thread.get_ident()
    if threading is None:
        import threading

    with threading._active_limbo_lock:
        if threading._SHUTTING_DOWN:
            raise RuntimeError(
                "Cannot initialize threading while the interpreter is shutting down"
            )
        main = threading.main_thread()
        if main.ident != main_ident:
            # A worker-owned sentinel is released when the injector exits,
            # before the real main thread reaches threading._shutdown().
            sentinel = threading._allocate_lock()
            sentinel.acquire()
            with threading._shutdown_locks_lock:
                threading._shutdown_locks.discard(main._tstate_lock)
            # _shutdown releases the main sentinel explicitly; it must not be
            # added to the other-thread join set after shutdown has started.
            main._tstate_lock = sentinel
            if threading._active.get(main.ident) is main:
                del threading._active[main.ident]
            main._ident = main_ident
            threading._active[main_ident] = main
        if sys.platform == "win32":
            # CPython's Windows thread ident is the native thread ID.
            main._native_id = main_ident
        elif current_ident != main_ident:
            # POSIX does not expose the original main thread's native ID from
            # another thread. Do not retain the bootstrap worker's native ID,
            # including on runtimes that already initialize the correct ident.
            main._native_id = None


def attach(setup, descriptor):
    if descriptor["candidate"]["version"] != 1:
        raise RuntimeError("Incompatible private PID attach bootstrap")
    try:
        import sys

        _prepare_threading(
            current_thread_is_main=descriptor.get("current_thread_is_main", False)
        )
        sys.path.insert(0, _debugpy_dir)
        try:
            import debugpy
            import debugpy.server
            from debugpy.common import json, log
            from debugpy.server import api
        finally:
            assert sys.path[0] == _debugpy_dir
            del sys.path[0]

        if getattr(api, "PID_ATTACH_VERSION", None) != 1:
            raise RuntimeError(
                "The loaded debugpy does not support private PID attach receipt "
                "version 1; it will not be replaced or retried."
            )
        with api._reserve_pid_attach(descriptor):
            if setup["log_to"] is not None:
                debugpy.log_to(setup["log_to"])
            _loggable_setup = dict(setup)
            if _loggable_setup.get("adapter_access_token") is not None:
                _loggable_setup["adapter_access_token"] = "<redacted>"
            log.info("Configuring injected debugpy: {0}", json.repr(_loggable_setup))

            if setup.get("config") is not None:
                debugpy.configure(setup["config"])

            if setup["mode"] == "listen":
                debugpy.listen(setup["address"])
            elif setup["mode"] == "connect":
                debugpy.connect(
                    setup["address"], access_token=setup["adapter_access_token"]
                )
            else:
                raise AssertionError("Invalid PID attach startup mode")
            api._wait_for_pid_attach()

    except BaseException:
        # The standalone gate retains and reports the original exception, even
        # when logging or the package import is only partially initialized.
        raise

    log.info("debugpy injected successfully")
