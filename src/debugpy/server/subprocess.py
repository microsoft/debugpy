# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Monkey-patches process creation APIs to enable subprocess debugging.

- exec*: Notifies the adapter before process replacement so it can keep
  the session alive and match the replacement process when it reconnects.
- fork: In the child process, disconnects from the parent's debug session
  and establishes a new connection to the adapter.
- multiprocessing: Makes the known process name available to spawn and fork
  children so the early debug connection can report it without delaying tracing.
"""

from __future__ import annotations

import contextlib
import os
import sys
import threading

from debugpy.common import log, messaging
from debugpy.common._real_threading import _real_rlock, reset_after_fork

_original_funcs = {}
_patched = False
_multiprocessing_start = threading.local()
_pool_terminate_lock = _real_rlock()
_POOL_TERMINATE_JOIN_GRACE_SECONDS = 0.05


def patch_exec_functions():
    """Patch process creation for replacement, fork, and spawn handling."""
    global _patched
    if _patched:
        return
    _patched = True

    exec_names = [
        "execl", "execle", "execlp", "execlpe",
        "execv", "execve", "execvp", "execvpe",
    ]

    for name in exec_names:
        original = getattr(os, name, None)
        if original is not None:
            _original_funcs[name] = original
            setattr(os, name, _make_exec_wrapper(name, original))
            log.debug("Patched os.{0} for subprocess debugging", name)

    # Also patch os.fork for fork-based multiprocessing
    if hasattr(os, "fork"):
        _original_funcs["fork"] = os.fork
        os.fork = _fork_wrapper
        log.debug("Patched os.fork for subprocess debugging")

    _patch_multiprocessing_spawn()


def _patch_multiprocessing_spawn():
    try:
        from multiprocessing import spawn
        from multiprocessing.process import BaseProcess

        _original_funcs["BaseProcess.start"] = BaseProcess.start
        _original_funcs["spawn.get_command_line"] = spawn.get_command_line
        BaseProcess.start = _multiprocessing_start_wrapper
        spawn.get_command_line = _multiprocessing_command_line_wrapper
        log.debug("Patched multiprocessing spawn process naming")

        if hasattr(os, "fork"):
            from multiprocessing import forkserver

            _original_funcs["forkserver.main"] = forkserver.main
            _original_funcs["forkserver._serve_one"] = forkserver._serve_one
            forkserver._serve_one = _forkserver_serve_one_wrapper
            log.debug("Patched multiprocessing forkserver child bootstrap")
    except Exception:
        log.swallow_exception("Failed to patch multiprocessing subprocess debugging")


def _is_pool_worker_process(process):
    pool_mod = sys.modules.get("multiprocessing.pool")
    if pool_mod is None:
        return False
    pool_worker = getattr(pool_mod, "worker", None)
    if pool_worker is None or getattr(process, "_target", None) is not pool_worker:
        return False
    proc_mod = sys.modules.get("multiprocessing.process")
    base_process = getattr(proc_mod, "BaseProcess", None)
    return base_process is not None and type(process).run is base_process.run


def _is_popen_fork_launch(frame):
    popen_fork = sys.modules.get("multiprocessing.popen_fork")
    if popen_fork is None:
        return False
    popen_cls = getattr(popen_fork, "Popen", None)
    launch = getattr(popen_cls, "_launch", None)
    return launch is not None and frame.f_code is launch.__code__


def _wrap_pool_worker_target(process, connect_info, engine, previous_tracing):
    """Defer adapter connection until a forked Pool worker receives real work.

    CPython's Pool._terminate_pool() acquires inqueue._rlock permanently in
    _help_stuff_finish() and relies on SIGTERM to kill workers not already
    waiting on that lock. If the process has a non-exiting SIGTERM handler
    (e.g. Streamlit/uvicorn):

    1. Blocking workers on adapter connection/configuration before inqueue.get()
       lets idle workers deadlock on inqueue._rlock when the pool exits.
    2. Leaving tracing active across outqueue.put() -> inqueue.get() slows the
       last worker enough for the parent to acquire inqueue._rlock first.
    """
    original_worker = process._target

    def _pool_worker_wrapper(
        inqueue, outqueue, initializer=None, initargs=(), *rest, **kwargs
    ):
        connected = False
        tracing_suspended = True
        saved_tracing = previous_tracing

        def resume_tracing():
            nonlocal tracing_suspended
            if tracing_suspended:
                tracing_suspended = False
                engine.resume_current_thread_tracing(saved_tracing)

        def suspend_tracing():
            nonlocal tracing_suspended, saved_tracing
            if not tracing_suspended:
                tracing_suspended = True
                saved_tracing = engine.suspend_current_thread_tracing()

        def ensure_connected():
            nonlocal connected
            try:
                if not connected:
                    connected = True
                    if _connect_child_after_fork(connect_info):
                        log.info("Deferred Pool worker subprocess connection complete")
            finally:
                resume_tracing()

        wrapped_initializer = initializer
        if initializer is not None:

            def wrapped_initializer(*args, **kw):
                ensure_connected()
                result = initializer(*args, **kw)
                suspend_tracing()
                return result

        original_get = inqueue.get
        original_put = outqueue.put

        def wrapped_get(*args, **kw):
            task = original_get(*args, **kw)
            if task is None:
                return None
            ensure_connected()
            return task

        def wrapped_put(*args, **kw):
            suspend_tracing()
            return original_put(*args, **kw)

        inqueue.get = wrapped_get
        outqueue.put = wrapped_put
        try:
            return original_worker(
                inqueue, outqueue, wrapped_initializer, initargs, *rest, **kwargs
            )
        finally:
            if inqueue.get is wrapped_get:
                inqueue.get = original_get
            if outqueue.put is wrapped_put:
                outqueue.put = original_put
            resume_tracing()

    process._target = _pool_worker_wrapper


def _ensure_pool_terminate_patched():
    """Lazily patch Pool._terminate_pool on POSIX once a Pool worker starts."""
    if not hasattr(os, "fork"):
        return
    if "Pool._terminate_pool" in _original_funcs:
        return
    with _pool_terminate_lock:
        if "Pool._terminate_pool" in _original_funcs:
            return
        pool_mod = sys.modules.get("multiprocessing.pool")
        pool_cls = getattr(pool_mod, "Pool", None) if pool_mod is not None else None
        if pool_cls is None:
            return
        terminate_descriptor = pool_cls.__dict__.get("_terminate_pool")
        help_finish = getattr(pool_cls, "_help_stuff_finish", None)
        if not isinstance(terminate_descriptor, classmethod) or help_finish is None:
            return
        import inspect

        sig = inspect.signature(terminate_descriptor.__func__)
        required = ("inqueue", "pool", "worker_handler", "task_handler")
        if not all(name in sig.parameters for name in required):
            return
        _original_funcs["Pool._terminate_pool"] = terminate_descriptor
        _original_funcs["Pool._terminate_pool_sig"] = sig
        _original_funcs["Pool._help_stuff_finish"] = getattr(
            help_finish, "__func__", help_finish
        )
        pool_cls._terminate_pool = classmethod(_pool_terminate_wrapper)
        log.debug("Patched multiprocessing.pool.Pool._terminate_pool")


def _unblock_terminated_pool_inqueue(inqueue, pool, worker_handler, task_handler):
    """Release Pool's locked inqueue and send EOF sentinels to stranded workers.

    CPython's Pool._help_stuff_finish() acquires inqueue._rlock permanently and
    relies on SIGTERM (from p.terminate()) to kill workers that did not acquire
    _rlock first. When a non-exiting SIGTERM handler is installed (e.g.
    Streamlit/uvicorn), a worker that finishes a task after _rlock was acquired
    blocks permanently in inqueue._rlock.acquire() while Pool._terminate_pool()
    blocks in p.join(). Once worker_handler and task_handler have exited and
    p.terminate() has been delivered, draining leftover raw items, releasing
    _rlock, and enqueueing None sentinels lets stranded workers exit cleanly
    without executing cancelled tasks.
    """
    if worker_handler.is_alive() or task_handler.is_alive():
        return

    reader = getattr(inqueue, "_reader", None)
    rlock = getattr(inqueue, "_rlock", None)
    put = getattr(inqueue, "put", None)
    if (
        reader is None
        or rlock is None
        or put is None
        or not hasattr(reader, "poll")
        or not hasattr(reader, "recv_bytes")
    ):
        return

    try:
        while reader.poll():
            reader.recv_bytes()
    except (EOFError, OSError, ValueError):
        pass

    alive_count = sum(1 for proc in list(pool) if proc.is_alive())
    try:
        rlock.release()
    except (OSError, ValueError):
        return

    for _ in range(alive_count):
        try:
            put(None)
        except (OSError, ValueError):
            break


def _pool_terminate_wrapper(cls, *args, **kwargs):
    original = _original_funcs["Pool._terminate_pool"]
    sig = _original_funcs["Pool._terminate_pool_sig"]
    original_help = _original_funcs["Pool._help_stuff_finish"]
    cls_help = getattr(cls, "_help_stuff_finish", None)
    if getattr(cls_help, "__func__", cls_help) is not original_help:
        return original.__get__(None, cls)(*args, **kwargs)

    try:
        bound = sig.bind(cls, *args, **kwargs)
    except TypeError:
        return original.__get__(None, cls)(*args, **kwargs)

    arguments = bound.arguments
    inqueue = arguments["inqueue"]
    pool = arguments["pool"]
    worker_handler = arguments["worker_handler"]
    task_handler = arguments["task_handler"]
    if (
        not hasattr(task_handler, "join")
        or not hasattr(task_handler, "is_alive")
        or not hasattr(worker_handler, "is_alive")
    ):
        return original.__get__(None, cls)(*args, **kwargs)

    terminate_thread = threading.current_thread()
    unblocked_inqueue = False
    wrapped_procs = set()
    saved_joins = []

    def _wrap_proc_join(proc):
        original_join = proc.join
        had_instance_join = "join" in proc.__dict__

        def wrapped_join(*join_args, **join_kwargs):
            nonlocal unblocked_inqueue
            if (
                threading.current_thread() is not terminate_thread
                or join_args
                or join_kwargs
            ):
                return original_join(*join_args, **join_kwargs)
            original_join(_POOL_TERMINATE_JOIN_GRACE_SECONDS)
            if proc.is_alive() and not unblocked_inqueue:
                unblocked_inqueue = True
                _unblock_terminated_pool_inqueue(
                    inqueue, pool, worker_handler, task_handler
                )
            return original_join()

        proc.join = wrapped_join
        saved_joins.append((proc, had_instance_join, original_join, wrapped_join))

    original_task_join = task_handler.join
    had_task_instance_join = "join" in task_handler.__dict__

    def wrapped_task_join(*join_args, **join_kwargs):
        result = original_task_join(*join_args, **join_kwargs)
        if (
            threading.current_thread() is terminate_thread
            and not join_args
            and not join_kwargs
            and not worker_handler.is_alive()
            and not task_handler.is_alive()
            and pool
            and hasattr(pool[0], "terminate")
        ):
            for proc in list(pool):
                if proc not in wrapped_procs and hasattr(proc, "join"):
                    wrapped_procs.add(proc)
                    _wrap_proc_join(proc)
        return result

    task_handler.join = wrapped_task_join
    try:
        return original.__get__(None, cls)(*args, **kwargs)
    finally:
        if task_handler.__dict__.get("join") is wrapped_task_join:
            if had_task_instance_join:
                task_handler.join = original_task_join
            else:
                task_handler.__dict__.pop("join", None)
        for proc, had_instance_join, original_join, wrapped_join in saved_joins:
            if proc.__dict__.get("join") is wrapped_join:
                if had_instance_join:
                    proc.join = original_join
                else:
                    proc.__dict__.pop("join", None)


def _multiprocessing_start_wrapper(process):
    previous_name = getattr(_multiprocessing_start, "name", None)
    previous_pool_worker = getattr(_multiprocessing_start, "pool_worker", None)
    is_pool_worker = _is_pool_worker_process(process)
    if is_pool_worker:
        _ensure_pool_terminate_patched()
    _multiprocessing_start.name = process.name
    _multiprocessing_start.pool_worker = process if is_pool_worker else None
    try:
        return _original_funcs["BaseProcess.start"](process)
    finally:
        if previous_name is None:
            del _multiprocessing_start.name
        else:
            _multiprocessing_start.name = previous_name
        if previous_pool_worker is None:
            if hasattr(_multiprocessing_start, "pool_worker"):
                del _multiprocessing_start.pool_worker
        else:
            _multiprocessing_start.pool_worker = previous_pool_worker


def _multiprocessing_command_line_wrapper(*args, **kwargs):
    command_line = _original_funcs["spawn.get_command_line"](*args, **kwargs)
    if getattr(sys, "frozen", False):
        return command_line

    name = getattr(_multiprocessing_start, "name", None)
    if name:
        from debugpy.server import process_name

        name_arg = process_name.multiprocessing_name_arg(name)
        if name_arg is not None:
            command_line.append(name_arg)
    return command_line


def _forkserver_serve_one_wrapper(*args, **kwargs):
    context = getattr(_multiprocessing_start, "fork_context", None)
    if context is not None:
        del _multiprocessing_start.fork_context
        with context:
            _child_after_fork()
    return _original_funcs["forkserver._serve_one"](*args, **kwargs)


def _make_exec_wrapper(name, original):
    def wrapper(*args, **kwargs):
        channel = _notify_process_replaced()
        try:
            return original(*args, **kwargs)
        finally:
            # A successful exec never returns here. Balance each notice, including
            # when an exec convenience function calls another patched exec function.
            if channel is not None:
                try:
                    channel.send_event("debugpyProcessReplaceFailed")
                except messaging.JsonIOError:
                    log.swallow_exception("Failed to report unsuccessful exec")

    wrapper.__name__ = name
    wrapper.__qualname__ = f"os.{name}"
    return wrapper


def _notify_process_replaced():
    """Send 'exited' event with processReplaced reason to the adapter."""
    from debugpy.server.adapters import Adapter

    try:
        adapter = Adapter.instance
        if adapter is not None and adapter.channel is not None:
            channel = adapter.channel
            log.info("Notifying adapter of process replacement (exec).")
            channel.send_event(
                "exited",
                {"exitCode": 0, "debugpyReason": "processReplaced"},
            )
            return channel
    except Exception:
        log.swallow_exception("Failed to notify adapter of process replacement")
    return None


def _fork_wrapper():
    """Wrapper around os.fork that reconnects the child to the adapter."""
    from debugpy.server.tracing import _state
    from debugpy.server.tracing.tracer import tracer

    original_fork = _original_funcs["fork"]
    engine = tracer._engine
    with contextlib.ExitStack() as context:
        previous_tracing = engine.suspend_current_thread_tracing()
        resume_tracing = True

        def _maybe_resume_tracing():
            if resume_tracing:
                engine.resume_current_thread_tracing(previous_tracing)

        context.callback(_maybe_resume_tracing)
        with log.forking() as log_lock:
            pid = original_fork()

        if pid == 0:
            context.enter_context(reset_after_fork(log_lock))
            context.enter_context(reset_after_fork(_pool_terminate_lock))
            context.enter_context(reset_after_fork(_state._monitoring_lock))
            context.enter_context(reset_after_fork(_state._cvar))
            name = getattr(_multiprocessing_start, "name", None)
            if name:
                from debugpy.server import process_name

                process_name.set_multiprocessing_name_hint(name)

            pool_worker = getattr(_multiprocessing_start, "pool_worker", None)
            _multiprocessing_start.pool_worker = None
            caller_frame = sys._getframe(1)

            # Only the forkserver's own fork defers bootstrap, not user forks in
            # preloaded modules. Its selector cleanup can close a reused kqueue fd.
            forkserver_main = _original_funcs.get("forkserver.main")
            if (
                forkserver_main is not None
                and caller_frame.f_code is forkserver_main.__code__
            ):
                _multiprocessing_start.fork_context = context.pop_all()
            elif pool_worker is not None and _is_popen_fork_launch(caller_frame):
                connect_info = _reset_child_after_fork()
                if connect_info is not None:
                    resume_tracing = False
                    _wrap_pool_worker_target(
                        pool_worker, connect_info, engine, previous_tracing
                    )
            else:
                _child_after_fork()

        return pid


def _report_fork_failure(stage, error):
    message = (
        "debugpy: subprocess initialization failed after fork "
        "(pid={0}, ppid={1}) while {2} ({3}). See debugger logs for details.\n"
    ).format(os.getpid(), os.getppid(), stage, type(error).__name__)
    try:
        os.write(2, message.encode("utf-8"))
    except OSError:
        pass
    log.swallow_exception("Failed to set up subprocess debugging after fork")


def _reset_child_after_fork():
    """Reset inherited debugger state in a forked child and return connect config."""
    stage = "reading subprocess configuration"
    adapter = None
    try:
        from debugpy.server.adapters import Adapter
        from debugpy.server import api

        adapter = Adapter.instance
        # Read the subprocess notification address from the environment
        notify_addr = os.environ.get("DEBUGPY_SUBPROCESS_NOTIFY")
        if not notify_addr:
            return None

        access_token = os.environ.get("DEBUGPY_SUBPROCESS_TOKEN")

        # Parse host:port
        if ":" in notify_addr:
            host, port_str = notify_addr.rsplit(":", 1)
            port = int(port_str)
        else:
            host = "127.0.0.1"
            port = int(notify_addr)

        # Disable inherited callbacks before resetting synchronization or
        # retiring framework hooks. Keep Adapter.instance available to reset
        # its template cache, including sessions without an active framework.
        from debugpy.server.tracing.tracer import tracer

        stage = "disabling inherited tracing callbacks"
        tracer._engine.disable_inherited_tracing()

        stage = "resetting tracer state"
        tracer.reset_for_fork()

        # Disconnect from parent's adapter connection without triggering handlers.
        # After fork, the old channel's reader/handler threads are dead. We must
        # avoid channel.close() which could trigger disconnect handlers that
        # race with the new connection. Instead, close the raw socket and
        # clear instance state manually.
        stage = "closing the inherited adapter connection"
        if adapter is not None:
            try:
                # Close the underlying socket directly, bypassing channel handlers
                adapter.channel.stream._reader.close()
            except Exception:
                pass
            try:
                if adapter.channel.stream._writer is not adapter.channel.stream._reader:
                    adapter.channel.stream._writer.close()
            except Exception:
                pass
            Adapter.instance = None

        stage = "resetting subprocess readiness"
        Adapter.reset_readiness_after_fork()

        # Reset session state so connect() works fresh
        api._settrace.called = False

        return (host, port, access_token)
    except Exception as error:
        if adapter is not None and Adapter.instance is adapter:
            Adapter.instance = None
        _report_fork_failure(stage, error)
        return None


def _connect_child_after_fork(connect_info):
    """Connect a reset forked child to the debug adapter."""
    host, port, access_token = connect_info
    try:
        from debugpy.server import api

        api._configure_and_connect_subprocess(host, port, access_token)
        return True
    except Exception as error:
        _report_fork_failure("connecting to the debug adapter", error)
        return False


def _child_after_fork():
    """Called in the child process after fork to establish a new debug connection."""
    connect_info = _reset_child_after_fork()
    if connect_info is not None:
        _connect_child_after_fork(connect_info)
