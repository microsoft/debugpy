# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from collections import defaultdict
import contextlib
import errno
import faulthandler
import importlib
import io
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import traceback
from types import SimpleNamespace

import pytest

from debugpy.common import log, messaging
from debugpy.common._real_threading import RealCondition, reset_after_fork
from debugpy.server import api, frameworks, subprocess as debug_subprocess
from debugpy.server.adapters import Adapter
from debugpy.server.memory import BytesRegistry
from debugpy.server.frameworks.templates import TemplateLocations
from debugpy.server.tracing import Breakpoint, Source, Thread, _state, breakpoints


class _InheritedLock:
    """A locked inherited object that fails instead of hanging on access."""

    def __init__(self):
        self.lock = threading.Lock()
        self.lock.acquire()

    def acquire(self, *args, **kwargs):
        raise AssertionError("The child must replace, not acquire, an inherited lock")

    def release(self):
        raise AssertionError("The child must not release a parent's lock")

    def __enter__(self):
        self.acquire()

    def __exit__(self, *args):
        self.release()


class _Template:
    pass


@pytest.fixture(params=["settrace", "monitoring"])
def engine_type(request):
    if request.param == "monitoring" and not hasattr(sys, "monitoring"):
        pytest.skip("Requires sys.monitoring")
    module = importlib.import_module(
        "debugpy.server.tracing." + request.param + "_engine"
    )
    return getattr(module, request.param.capitalize() + "Engine")


def _make_state(monkeypatch, framework_name):
    tracer_module = importlib.import_module("debugpy.server.tracing.tracer")
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(Breakpoint, "_change_lock", threading.RLock())
    monkeypatch.setattr(Breakpoint, "_any_site_packages_bps", False)
    monkeypatch.setattr(Thread, "_all", {})
    monkeypatch.setattr(breakpoints, "_on_breakpoints_changed", lambda: None)
    monkeypatch.setattr(_state, "_deferred", threading.local())
    tracer = type(tracer_module.tracer)()
    tracer._started = True
    tracer._thread_reaper = _InheritedLock()
    monkeypatch.setattr(tracer_module, "tracer", tracer)

    state = SimpleNamespace(
        events=[], closed=[], connected=[], failures=[], callbacks=[], caches=[]
    )
    reader = SimpleNamespace(close=lambda: state.closed.append("reader"))
    writer = SimpleNamespace(close=lambda: state.closed.append("writer"))
    state.channel = SimpleNamespace(
        stream=SimpleNamespace(_reader=reader, _writer=writer),
        send_event=lambda event, body: state.events.append((event, body)),
    )
    state.locations = TemplateLocations(state.channel)
    state.locations.record(Source("observed.html"), {2})
    state.source = Source("fork.html")
    state.bp = Breakpoint(
        1, state.source, 1, is_template=True, channel=state.channel
    )
    state.adapter = SimpleNamespace(
        channel=state.channel, _template_locations=state.locations,
        _memory=BytesRegistry(),
    )
    state.memory_reference = state.adapter._memory.reference(
        1, 1, object(), b"parent payload"
    )
    state.framework = None
    state.original_hook = lambda: None
    state.patched_hook = lambda: None
    state.replacement_hook = lambda: None
    state.owner = SimpleNamespace(hook=state.patched_hook)
    state.other_owner = SimpleNamespace(hook=state.replacement_hook)
    if framework_name is not None:
        module_name, class_name = {
            "django": ("django", "DjangoFramework"),
            "jinja": ("jinja2", "Jinja2Framework"),
        }[framework_name]
        module = importlib.import_module("debugpy.server.frameworks." + module_name)
        state.framework = getattr(module, class_name)(state.adapter)
        state.framework._patches = [
            (owner, "hook", state.original_hook, state.patched_hook)
            for owner in (state.owner, state.other_owner)
        ]
        state.template = _Template()
        cache_names = (
            ("_observed_templates", "_executed_nodes", "_runtime_locations")
            if framework_name == "django" else ("_templates",)
        )
        for name in cache_names:
            cache = getattr(state.framework, name)
            cache[state.template] = None
            state.caches.append(cache)
    monkeypatch.setattr(frameworks, "_active_framework", state.framework)
    monkeypatch.setattr(Adapter, "instance", state.adapter)
    connected_event = threading.Event()
    connected_event.set()
    monkeypatch.setattr(Adapter, "connected_event", connected_event)
    state.readiness_condition = RealCondition()
    monkeypatch.setattr(Adapter, "_readiness_condition", state.readiness_condition)
    monkeypatch.setattr(Adapter, "_readiness_generation", 1)
    monkeypatch.setattr(api._settrace, "called", True)
    monkeypatch.setenv("DEBUGPY_SUBPROCESS_NOTIFY", "127.0.0.1:5678")
    monkeypatch.setenv("DEBUGPY_SUBPROCESS_TOKEN", "test-token")
    with _state._cvar:
        assert _state.defer_until_unlocked(state.callbacks.append, "stale")
    _state._deferred.draining = True
    state.deferred = _state._deferred
    state.tracer = tracer
    monkeypatch.setattr(
        debug_subprocess.log, "swallow_exception",
        lambda *args, **kwargs: state.failures.append(traceback.format_exc()),
    )
    return state


def _connect_after_reset(state, host, port, token):
    assert (host, port, token) == ("127.0.0.1", 5678, "test-token")
    with pytest.raises(ValueError, match="expired"):
        state.adapter._memory.get(state.memory_reference)
    assert Breakpoint._change_lock is not state.change_lock
    assert state.locations._generation_lock is not state.generation_lock
    # Assert acquisition nonblockingly before exercising any blocking APIs.
    for lock in (Breakpoint._change_lock, state.locations._generation_lock):
        assert lock.acquire(blocking=False)
        lock.release()
    assert Breakpoint._change_lock.acquire(blocking=False)
    try:
        assert Breakpoint._change_lock.acquire(blocking=False)
        Breakpoint._change_lock.release()
    finally:
        Breakpoint._change_lock.release()
    assert not state.locations.active
    assert not state.locations._lines
    assert not state.locations._generations
    assert frameworks.get_active_framework() is None
    if state.framework is not None:
        assert not state.framework._active
        assert not state.framework._patches
        assert state.owner.hook is state.original_hook
        assert state.other_owner.hook is state.replacement_hook
        assert all(len(cache) == 0 for cache in state.caches)
    assert _state._deferred is not state.deferred
    assert not state.deferred.callbacks
    assert not getattr(_state._deferred, "draining", False)
    assert state.callbacks == []
    assert not state.tracer._started
    assert state.tracer._thread_reaper is None
    assert state.closed == ["reader", "writer"]
    assert not Adapter.connected_event.is_set()
    assert Adapter._readiness_condition is not state.readiness_condition
    assert Adapter._readiness_generation == 0
    assert not api._settrace.called
    assert Breakpoint._all[1] is state.bp
    count = len(state.events)
    state.locations.record(state.source, {99})
    assert len(state.events) == count

    new_events = []

    def send_event(event, body):
        assert not _state._cvar._is_owned()
        new_events.append((event, body))

    adapter = Adapter.__new__(Adapter)
    adapter.channel = SimpleNamespace(send_event=send_event)
    adapter._template_locations = TemplateLocations(adapter.channel)
    adapter._execution = state.tracer
    request = messaging.Request(
        adapter.channel, 1, "initialize", messaging.MessageDict(None, {})
    )
    errors = []

    def initialize():
        try:
            with log._lock:
                pass
            adapter.initialize_request(request)
            bp = Breakpoint(
                2, state.source, 1, is_template=True, channel=adapter.channel
            )
            adapter._template_locations.record(state.source, {1})
            assert bp.verified
        except BaseException:
            errors.append(traceback.format_exc())

    handler = threading.Thread(target=initialize, daemon=True)
    handler.start()
    handler.join(5)
    assert not handler.is_alive(), "The new child handler blocked on inherited state"
    assert errors == []
    assert len(new_events) == 1
    assert new_events[0][0] == "breakpoint"
    assert new_events[0][1]["breakpoint"]["id"] == 2
    state.connected.append(adapter)


@pytest.mark.parametrize(
    "framework_name,separate_cache",
    [(None, False), ("django", False), ("jinja", False), ("jinja", True)],
)
def test_child_reset_replaces_locked_synchronization_before_reconnecting(
    monkeypatch, framework_name, separate_cache
):
    state = _make_state(monkeypatch, framework_name)
    caches = [state.locations]
    if separate_cache:
        state.framework._locations = TemplateLocations(state.channel)
        caches.append(state.framework._locations)
    state.change_lock = _InheritedLock()
    monkeypatch.setattr(Breakpoint, "_change_lock", state.change_lock)
    locks = []
    for cache in caches:
        cache._generation_lock = _InheritedLock()
        locks.append(cache._generation_lock)
    state.generation_lock = locks[0]
    original_close = TemplateLocations.close

    def close(cache):
        assert Breakpoint._change_lock is not state.change_lock
        assert all(
            old_cache._generation_lock is not lock
            for old_cache, lock in zip(caches, locks)
        )
        original_close(cache)

    create_local = threading.local

    def local():
        assert _state._deferred is state.deferred
        assert not state.deferred.callbacks
        return create_local()

    monkeypatch.setattr(_state, "threading", SimpleNamespace(local=local))
    monkeypatch.setattr(TemplateLocations, "close", close)
    monkeypatch.setattr(sys, "settrace", lambda trace: None)
    if hasattr(sys, "monitoring"):
        monkeypatch.setattr(sys.monitoring, "set_events", lambda *args: None)
    monkeypatch.setattr(
        api, "_configure_and_connect_subprocess",
        lambda *args: _connect_after_reset(state, *args),
    )

    # Model fork from inside a running callback: the drain borrows this queue.
    state.deferred.callbacks.appendleft(debug_subprocess._child_after_fork)
    state.deferred.draining = False
    with _state.drain_tracing_callbacks():
        pass

    assert state.failures == []
    assert len(state.connected) == 1
    assert state.callbacks == []
    assert state.change_lock.lock.locked()
    assert all(lock.lock.locked() for lock in locks)
    assert all(cache._closed for cache in caches)


def test_failed_child_reset_does_not_reconnect(monkeypatch, capfd):
    state = _make_state(monkeypatch, None)

    def fail_reset():
        raise RuntimeError("child reset failed: test-token")

    monkeypatch.setattr(state.tracer, "reset_for_fork", fail_reset)
    monkeypatch.setattr(sys, "settrace", lambda trace: None)
    if hasattr(sys, "monitoring"):
        monkeypatch.setattr(sys.monitoring, "set_events", lambda *args: None)
    monkeypatch.setattr(
        api, "_configure_and_connect_subprocess",
        lambda *args: state.connected.append(args),
    )
    debug_subprocess._child_after_fork()
    assert state.connected == []
    assert state.closed == []
    assert Adapter.instance is None
    assert len(state.failures) == 1
    assert "child reset failed" in state.failures[0]
    diagnostic = capfd.readouterr().err
    assert "subprocess initialization failed after fork" in diagnostic
    assert "pid={0}".format(os.getpid()) in diagnostic
    assert "resetting tracer state (RuntimeError)" in diagnostic
    assert "test-token" not in diagnostic


@pytest.mark.parametrize("already_suspended", [False, True])
def test_engine_disables_inherited_callbacks_without_resetting_state(
    monkeypatch, engine_type, already_suspended
):
    engine = engine_type(None)
    if already_suspended:
        engine.suspend_current_thread_tracing()
    thread_state = engine._thread_state
    disabled = []
    monkeypatch.setattr(sys, "settrace", lambda trace: disabled.append(("settrace", trace)))
    if hasattr(sys, "monitoring"):
        monkeypatch.setattr(
            sys.monitoring, "set_events",
            lambda tool, events: disabled.append(("monitoring", tool, events)),
        )

    def unexpected_shutdown(*args):
        pytest.fail("Fork cleanup must not use normal engine or thread shutdown")

    monkeypatch.setattr(engine, "shutdown", unexpected_shutdown)
    monkeypatch.setattr(threading, "settrace", unexpected_shutdown)

    engine.disable_inherited_tracing()

    expected = [("settrace", None)]
    if engine_type.__name__ == "MonitoringEngine":
        expected.append(("monitoring", sys.monitoring.DEBUGGER_ID, 0))
    assert disabled == expected
    assert engine._thread_state is thread_state
    assert engine.is_current_thread_tracing_suspended() is already_suspended


def test_child_disables_inherited_callbacks_before_releasing_state(
    monkeypatch, engine_type
):
    state = _make_state(monkeypatch, "jinja")
    engine = state.tracer._engine = engine_type(state.tracer)
    disabled = []
    observed = []
    disable_inherited_tracing = engine.disable_inherited_tracing

    def disable():
        disabled.append("engine")
        disable_inherited_tracing()

    monkeypatch.setattr(engine, "disable_inherited_tracing", disable)
    monkeypatch.setattr(sys, "settrace", lambda trace: disabled.append(("settrace", trace)))
    if hasattr(sys, "monitoring"):
        monkeypatch.setattr(
            sys.monitoring, "set_events",
            lambda tool, events: disabled.append(("monitoring", tool, events)),
        )
    expected = ["engine", ("settrace", None)]
    if engine_type.__name__ == "MonitoringEngine":
        expected.append(("monitoring", sys.monitoring.DEBUGGER_ID, 0))

    class Payload:
        def __del__(self):
            observed.append(list(disabled))

    payload = Payload()
    with _state._cvar:
        assert _state.defer_until_unlocked(lambda value: None, payload)
    del payload
    retire_framework = frameworks.reset_for_fork

    def retire(adapter):
        assert disabled == expected
        retire_framework(adapter)

    monkeypatch.setattr(frameworks, "reset_for_fork", retire)
    monkeypatch.setattr(
        api, "_configure_and_connect_subprocess",
        lambda *args: state.connected.append(args),
    )

    debug_subprocess._child_after_fork()

    assert observed == [expected]
    assert len(state.connected) == 1
    assert state.failures == []


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="Requires sys.monitoring")
def test_child_disables_settrace_when_monitoring_tool_is_unused(monkeypatch):
    from debugpy.server.tracing.monitoring_engine import MonitoringEngine

    state = _make_state(monkeypatch, None)
    state.tracer._engine = MonitoringEngine(state.tracer)
    disabled = []

    def unused_monitoring_tool(tool, events):
        assert disabled == [None]
        assert (tool, events) == (sys.monitoring.DEBUGGER_ID, 0)
        raise ValueError("tool 0 is not in use")

    monkeypatch.setattr(sys, "settrace", disabled.append)
    monkeypatch.setattr(sys.monitoring, "set_events", unused_monitoring_tool)
    monkeypatch.setattr(
        api, "_configure_and_connect_subprocess",
        lambda *args: state.connected.append(args),
    )
    debug_subprocess._child_after_fork()
    assert disabled == [None]
    assert len(state.connected) == 1
    assert state.failures == []


@pytest.mark.parametrize("already_suspended", [False, True])
def test_fork_reset_suspends_tracing_while_releasing_deferred_objects(
    monkeypatch, already_suspended
):
    state = _make_state(monkeypatch, None)
    engine = state.tracer._engine
    if already_suspended:
        engine.suspend_current_thread_tracing()
    observed = []

    class Payload:
        def __del__(self):
            observed.append(engine.is_current_thread_tracing_suspended())

    payload = Payload()
    with _state._cvar:
        assert _state.defer_until_unlocked(lambda value: None, payload)
    del payload
    state.tracer.reset_for_fork()
    assert observed == [True]
    assert engine.is_current_thread_tracing_suspended() is already_suspended


@pytest.mark.parametrize("already_suspended", [False, True])
@pytest.mark.parametrize("child", [False, True])
def test_fork_suppresses_callbacks_until_bootstrap_finishes(
    monkeypatch, already_suspended, child
):
    state = _make_state(monkeypatch, None)
    engine = state.tracer._engine
    if already_suspended:
        engine.suspend_current_thread_tracing()
    bootstrapped = []

    def fork():
        assert engine.is_current_thread_tracing_suspended()
        assert log._lock._is_owned()
        return 0 if child else 123

    def bootstrap():
        assert engine.is_current_thread_tracing_suspended()
        assert not log._lock._is_owned()
        bootstrapped.append(True)

    monkeypatch.setitem(debug_subprocess._original_funcs, "fork", fork)
    monkeypatch.setattr(debug_subprocess, "_child_after_fork", bootstrap)
    if not hasattr(os, "fork"):
        monkeypatch.setattr(
            debug_subprocess, "reset_after_fork", lambda lock: contextlib.nullcontext()
        )
    assert debug_subprocess._fork_wrapper() == (0 if child else 123)
    assert bootstrapped == ([True] if child else [])
    assert engine.is_current_thread_tracing_suspended() is already_suspended
    assert not log._lock._is_owned()


def test_failed_native_fork_restores_tracing_and_logging(monkeypatch):
    state = _make_state(monkeypatch, None)

    def fork():
        assert state.tracer._engine.is_current_thread_tracing_suspended()
        assert log._lock._is_owned()
        raise OSError("fork failed")

    monkeypatch.setitem(debug_subprocess._original_funcs, "fork", fork)
    with pytest.raises(OSError, match="fork failed"):
        debug_subprocess._fork_wrapper()
    assert not state.tracer._engine.is_current_thread_tracing_suspended()
    assert not log._lock._is_owned()


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Requires POSIX lock reinitialization")
@pytest.mark.parametrize("already_suspended", [False, True])
@pytest.mark.parametrize("fail", [False, True])
def test_forkserver_defers_bootstrap_and_restores_surviving_scopes(
    monkeypatch, already_suspended, fail
):
    state = _make_state(monkeypatch, None)
    engine = state.tracer._engine
    if already_suspended:
        engine.suspend_current_thread_tracing()
    bootstrapped = []
    phase = "preload"

    def bootstrap():
        assert engine.is_current_thread_tracing_suspended()
        assert not log._lock._is_owned()
        assert not _state._cvar._is_owned()
        bootstrapped.append(phase)
        if fail and phase == "worker":
            raise RuntimeError("bootstrap failed")

    def ordinary_fork():
        before = len(bootstrapped)
        assert debug_subprocess._fork_wrapper() == 0
        assert len(bootstrapped) == before + 1
        assert engine.is_current_thread_tracing_suspended() is already_suspended
        assert log._lock._is_owned()
        assert _state._cvar._is_owned()

    def serve_one(value, *, keyword):
        nonlocal phase
        assert (value, keyword) == ("positional", "named")
        phase = "grandchild"
        ordinary_fork()
        return "served"

    def main():
        nonlocal phase
        ordinary_fork()
        phase = "worker"
        assert debug_subprocess._fork_wrapper() == 0
        assert bootstrapped == ["preload"]
        assert engine.is_current_thread_tracing_suspended()
        assert not log._lock._is_owned()
        assert not _state._cvar._is_owned()
        return debug_subprocess._forkserver_serve_one_wrapper(
            "positional", keyword="named"
        )

    monkeypatch.setitem(debug_subprocess._original_funcs, "fork", lambda: 0)
    monkeypatch.setitem(debug_subprocess._original_funcs, "forkserver.main", main)
    monkeypatch.setitem(
        debug_subprocess._original_funcs, "forkserver._serve_one", serve_one
    )
    monkeypatch.setattr(debug_subprocess, "_child_after_fork", bootstrap)
    with log._lock, log._lock, _state._cvar, _state._cvar:
        if fail:
            with pytest.raises(RuntimeError, match="bootstrap failed"):
                main()
            assert bootstrapped == ["preload", "worker"]
        else:
            assert main() == "served"
            assert bootstrapped == ["preload", "worker", "grandchild"]
        assert engine.is_current_thread_tracing_suspended() is already_suspended
        assert log._lock._is_owned()
        assert _state._cvar._is_owned()
        phase = "after_worker"
        assert debug_subprocess._forkserver_serve_one_wrapper(
            "positional", keyword="named"
        ) == "served"
        assert bootstrapped[-1] == "grandchild"
        assert len(bootstrapped) == (3 if fail else 4)


@pytest.mark.parametrize("fail", [False, True])
@pytest.mark.skipif(not hasattr(os, "fork"), reason="Requires POSIX lock reinitialization")
def test_child_reset_temporarily_releases_surviving_lock_scopes(fail):
    condition = RealCondition()
    acquired = []
    errors = []

    def acquire():
        try:
            with condition:
                acquired.append(True)
        except BaseException:
            errors.append(traceback.format_exc())

    with condition, condition:
        try:
            with reset_after_fork(condition):
                assert not condition._is_owned()
                worker = threading.Thread(target=acquire, daemon=True)
                worker.start()
                worker.join(5)
                assert not worker.is_alive()
                if fail:
                    raise RuntimeError("bootstrap failed")
        except RuntimeError:
            if not fail:
                raise
        assert condition._is_owned()
    assert acquired == [True]
    assert errors == []
    assert condition.acquire(blocking=False)
    condition.release()


def _fork_scenario(held_state=None):
    with pytest.MonkeyPatch.context() as monkeypatch:
        state = _make_state(monkeypatch, "jinja")
        state.change_lock = Breakpoint._change_lock
        state.generation_lock = state.locations._generation_lock
        release = threading.Event()
        response_owned = threading.Event()
        generation_owned = threading.Event()
        inherited_owned = threading.Event()
        fork_waiting = threading.Event()
        written = threading.Event()
        errors = []
        checkpoints = {
            "response_owned": response_owned,
            "generation_owned": generation_owned,
            "inherited_owned": inherited_owned,
            "fork_waiting": fork_waiting,
            "written": written,
        }

        def send_event(event, body):
            assert not _state._cvar._is_owned()
            state.events.append((event, body))
            response_owned.set()
            assert release.wait(30)

        state.channel.send_event = send_event

        def run_worker(fn):
            def target():
                try:
                    fn()
                except BaseException:
                    errors.append(traceback.format_exc())

            return target

        def publish():
            state.bp.update_validation(state.channel, verified=True)

        def allocate_generation():
            with state.generation_lock:
                generation_owned.set()
                assert release.wait(30)

        base_workers = [
            threading.Thread(name="publish", target=run_worker(publish), daemon=True),
            threading.Thread(
                name="allocate_generation",
                target=run_worker(allocate_generation),
                daemon=True,
            ),
        ]
        inherited_lock = None
        inherited_worker = None
        if held_state in ("tracing", "readiness", "client_wait"):
            inherited_lock = {
                "tracing": _state._cvar,
                "readiness": Adapter.connected_event._cond,
                "client_wait": Adapter._readiness_condition,
            }[held_state]

            def hold_inherited_lock():
                with inherited_lock:
                    inherited_owned.set()
                    assert release.wait(30)

            inherited_worker = threading.Thread(
                name="hold_inherited_lock",
                target=run_worker(hold_inherited_lock),
                daemon=True,
            )
        elif held_state == "logging":
            real_lock = log._lock
            fork_thread = threading.get_ident()

            class ObservedLock:
                def __getattr__(self, name):
                    return getattr(real_lock, name)

                def __enter__(self):
                    if threading.get_ident() == fork_thread:
                        fork_waiting.set()
                    real_lock.acquire()
                    return self

                def __exit__(self, *args):
                    real_lock.release()

            class Output(io.StringIO):
                def flush(self):
                    inherited_owned.set()
                    assert fork_waiting.wait(5)
                    written.set()

            sink = log.LogFile.__new__(log.LogFile)
            sink.file = Output()
            sink._levels = frozenset(["warning"])
            monkeypatch.setattr(log, "_lock", ObservedLock())
            monkeypatch.setattr(log, "_files", {"controlled": sink})
            inherited_worker = threading.Thread(
                name="log_write",
                target=run_worker(
                    lambda: log.write("warning", "fork logging contention")
                ),
                daemon=True,
            )

        workers = list(base_workers)
        if inherited_worker is not None:
            workers.append(inherited_worker)

        def wait_checkpoint(event, name, timeout=5):
            if event.wait(timeout):
                return
            try:
                sys.stderr.flush()
                faulthandler.dump_traceback(all_threads=True)
            except (OSError, ValueError, io.UnsupportedOperation):
                pass
            checkpoint_state = {key: flag.is_set() for key, flag in checkpoints.items()}
            worker_state = [
                f"{worker.name}(ident={worker.ident}, alive={worker.is_alive()})"
                for worker in workers
            ]
            details = [
                f"Timed out waiting for {name} (held_state={held_state!r})",
                f"checkpoints={checkpoint_state}",
                f"workers={worker_state}",
            ]
            if errors:
                details.append("worker errors:\n" + "".join(errors))
            raise AssertionError("\n".join(details))

        native_fork = os.fork

        def fork():
            if held_state == "logging":
                assert written.is_set(), "Fork ran before the log write finished"
            return native_fork()

        monkeypatch.setitem(debug_subprocess._original_funcs, "fork", fork)
        monkeypatch.setattr(
            api, "_configure_and_connect_subprocess",
            lambda *args: _connect_after_reset(state, *args),
        )
        try:
            # Let publish release _state._cvar and park in send_event before
            # starting a worker that holds an inherited debugger lock.
            for worker in base_workers:
                worker.start()
            wait_checkpoint(response_owned, "response_owned")
            wait_checkpoint(generation_owned, "generation_owned")
            assert _state._cvar.acquire(blocking=False)
            _state._cvar.release()
            if inherited_worker is not None:
                inherited_worker.start()
                wait_checkpoint(inherited_owned, "inherited_owned")
                if inherited_lock is not None:
                    if inherited_lock.acquire(blocking=False):
                        inherited_lock.release()
                        raise AssertionError(
                            f"Expected inherited lock to be held before fork "
                            f"(held_state={held_state!r})"
                        )
            with contextlib.ExitStack() as scopes:
                if held_state == "owned":
                    for lock in (log._lock, _state._cvar):
                        scopes.enter_context(lock)
                        scopes.enter_context(lock)
                pid = debug_subprocess._fork_wrapper()
                if held_state == "owned":
                    assert log._lock._is_owned()
                    assert _state._cvar._is_owned()
            if pid == 0:
                if state.failures:
                    print("".join(state.failures), file=sys.stderr, flush=True)
                os._exit(0 if len(state.connected) == 1 and not state.failures else 1)
            assert Breakpoint._change_lock is state.change_lock
            assert state.locations._generation_lock is state.generation_lock
            assert not state.change_lock.acquire(blocking=False)
            assert not state.generation_lock.acquire(blocking=False)
            if inherited_lock is not None:
                if inherited_lock.acquire(blocking=False):
                    inherited_lock.release()
                    raise AssertionError(
                        f"Expected inherited lock to remain held in parent "
                        f"(held_state={held_state!r})"
                    )
            assert not state.locations._closed
            assert frameworks.get_active_framework() is state.framework
            assert state.framework._active
            assert all(len(cache) == 1 for cache in state.caches)
            assert state.owner.hook is state.patched_hook
            assert _state._deferred is state.deferred
            assert state.deferred.callbacks
            assert state.deferred.draining
            assert state.closed == []
            assert Adapter.instance is state.adapter
            assert Adapter.connected_event.is_set()
            assert Adapter._readiness_condition is state.readiness_condition
            assert Adapter._readiness_generation == 1
        finally:
            release.set()
            fork_waiting.set()
            for worker in workers:
                if worker.ident is not None:
                    worker.join(5)
                    assert not worker.is_alive()
        assert errors == []
        _, status = os.waitpid(pid, 0)
        assert os.waitstatus_to_exitcode(status) == 0


def _forkserver_descriptor_scenario():
    from multiprocessing import forkserver

    with pytest.MonkeyPatch.context() as monkeypatch:
        state = _make_state(monkeypatch, None)
        state.change_lock = Breakpoint._change_lock
        state.generation_lock = state.locations._generation_lock
        selector_fd = os.open(os.devnull, os.O_RDONLY)
        native_fork = os.fork

        def fork():
            pid = native_fork()
            if pid == 0:
                # macOS does not inherit kqueue descriptors across fork.
                os.close(selector_fd)
            return pid

        def connect(*args):
            state.connection = socket.socket()
            assert state.connection.fileno() == selector_fd
            _connect_after_reset(state, *args)

        def serve_one():
            assert len(state.connected) == 1
            os.fstat(state.connection.fileno())
            assert not state.tracer._engine.is_current_thread_tracing_suspended()
            return 0

        def main():
            pid = debug_subprocess._fork_wrapper()
            if pid == 0:
                code = 1
                try:
                    # forkserver closes its selector after os.fork() returns.
                    try:
                        os.close(selector_fd)
                    except OSError as error:
                        if error.errno != errno.EBADF:
                            raise
                    code = forkserver._serve_one()
                except BaseException:
                    traceback.print_exc()
                finally:
                    os._exit(code)
            _, status = os.waitpid(pid, 0)
            assert os.waitstatus_to_exitcode(status) == 0
            assert state.connected == []
            assert Adapter.instance is state.adapter

        monkeypatch.setitem(debug_subprocess._original_funcs, "fork", fork)
        monkeypatch.setattr(forkserver, "main", main)
        monkeypatch.setattr(forkserver, "_serve_one", serve_one)
        monkeypatch.setattr(api, "_configure_and_connect_subprocess", connect)
        debug_subprocess._patch_multiprocessing_spawn()
        try:
            forkserver.main()
        finally:
            os.close(selector_fd)


def _fork_active_debugger_endpoint():
    import debugpy

    debugpy.configure(subProcess=False)
    endpoint = debugpy.listen(("127.0.0.1", 0), in_process_debug_adapter=True)
    assert debugpy.get_debugger_endpoint() == endpoint

    pid = os.fork()
    if pid == 0:
        inherited = debugpy.get_debugger_endpoint()
        if inherited is not None:
            print(
                f"Child inherited endpoint {inherited!r}", file=sys.stderr, flush=True
            )
        os._exit(0 if inherited is None else 1)

    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 0, f"Forked child failed: {status}"
    assert debugpy.get_debugger_endpoint() == endpoint
    with socket.create_connection(endpoint, timeout=5):
        pass


def _run_fork_scenario(scenario, *args):
    process = subprocess.Popen(
        [
            sys.executable, "-Xfrozen_modules=off", "-c",
            "from tests.tests.test_fork_reset import {0}; "
            "{0}(*{1!r})".format(scenario.__name__, args),
        ],
        cwd=Path(__file__).resolve().parents[2],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        text=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = process.communicate(timeout=5)
        pytest.fail("Fork reset scenario exceeded its process bound:\n" + stdout + stderr)
    assert process.returncode == 0, stdout + stderr


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Requires POSIX os.fork")
@pytest.mark.parametrize(
    "held_state", [None, "tracing", "readiness", "client_wait", "logging", "owned"]
)
def test_fork_while_debugger_state_is_owned_preserves_parent(held_state):
    _run_fork_scenario(_fork_scenario, held_state)


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Requires POSIX os.fork")
def test_forked_child_does_not_report_parent_debugger_endpoint():
    _run_fork_scenario(_fork_active_debugger_endpoint)


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Requires POSIX os.fork")
def test_forkserver_cleanup_does_not_close_new_debugger_connection():
    _run_fork_scenario(_forkserver_descriptor_scenario)


def test_pool_worker_detection_rejects_non_pool_and_custom_run():
    import multiprocessing
    import multiprocessing.pool

    class CustomRunProcess(multiprocessing.Process):
        def run(self):
            return super().run()

    pool_process = multiprocessing.Process(target=multiprocessing.pool.worker)
    regular_process = multiprocessing.Process(target=lambda: None)
    custom_process = CustomRunProcess(target=multiprocessing.pool.worker)

    assert debug_subprocess._is_pool_worker_process(pool_process)
    assert not debug_subprocess._is_pool_worker_process(regular_process)
    assert not debug_subprocess._is_pool_worker_process(custom_process)


@pytest.mark.parametrize("with_initializer", [False, True])
def test_pool_worker_deferred_connect_orders_queues_and_initializer(
    monkeypatch, with_initializer
):
    events = []
    suspended = [True]

    class FakeEngine:
        def suspend_current_thread_tracing(self):
            previous = suspended[0]
            events.append(("suspend_tracing", previous))
            suspended[0] = True
            return previous

        def resume_current_thread_tracing(self, previous):
            events.append(("resume_tracing", previous))
            suspended[0] = previous

    class FakeInQueue:
        def __init__(self, items):
            self._items = iter(items)

        def get(self):
            events.append(("inqueue.get", suspended[0]))
            return next(self._items)

    class FakeOutQueue:
        def put(self, item):
            events.append(("outqueue.put", item, suspended[0]))

    def fake_worker(inqueue, outqueue, initializer=None, initargs=(), *rest, **kwargs):
        get = inqueue.get
        put = outqueue.put
        if initializer is not None:
            initializer(*initargs)
        while True:
            task = get()
            events.append(("task", task, suspended[0]))
            if task is None:
                break
            put(f"result:{task}")

    def fake_connect(connect_info):
        events.append(("connect", connect_info, suspended[0]))
        return True

    def user_initializer(tag):
        events.append(("initializer", tag, suspended[0]))

    monkeypatch.setattr(debug_subprocess, "_connect_child_after_fork", fake_connect)
    process = SimpleNamespace(_target=fake_worker)
    connect_info = ("127.0.0.1", 5678, "tok")
    inqueue = FakeInQueue(["work-1", "work-2", None])
    outqueue = FakeOutQueue()
    original_get = inqueue.get
    original_put = outqueue.put

    debug_subprocess._wrap_pool_worker_target(
        process, connect_info, FakeEngine(), False
    )
    process._target(
        inqueue,
        outqueue,
        user_initializer if with_initializer else None,
        ("init-arg",) if with_initializer else (),
    )

    assert inqueue.get == original_get
    assert outqueue.put == original_put
    assert suspended == [False]
    if with_initializer:
        assert events == [
            ("connect", connect_info, True),
            ("resume_tracing", False),
            ("initializer", "init-arg", False),
            ("suspend_tracing", False),
            ("inqueue.get", True),
            ("resume_tracing", False),
            ("task", "work-1", False),
            ("suspend_tracing", False),
            ("outqueue.put", "result:work-1", True),
            ("inqueue.get", True),
            ("resume_tracing", False),
            ("task", "work-2", False),
            ("suspend_tracing", False),
            ("outqueue.put", "result:work-2", True),
            ("inqueue.get", True),
            ("task", None, True),
            ("resume_tracing", False),
        ]
    else:
        assert events == [
            ("inqueue.get", True),
            ("connect", connect_info, True),
            ("resume_tracing", False),
            ("task", "work-1", False),
            ("suspend_tracing", False),
            ("outqueue.put", "result:work-1", True),
            ("inqueue.get", True),
            ("resume_tracing", False),
            ("task", "work-2", False),
            ("suspend_tracing", False),
            ("outqueue.put", "result:work-2", True),
            ("inqueue.get", True),
            ("task", None, True),
            ("resume_tracing", False),
        ]


@pytest.mark.parametrize("mode", ["sentinel", "eof"])
def test_pool_worker_deferred_connect_skips_connect_when_idle_or_eof(monkeypatch, mode):
    events = []

    class FakeEngine:
        def suspend_current_thread_tracing(self):
            events.append("suspend_tracing")
            return False

        def resume_current_thread_tracing(self, previous):
            events.append(("resume_tracing", previous))

    class IdleOrBrokenQueue:
        def get(self):
            if mode == "eof":
                raise EOFError("parent closed pipe")
            return None

    class FakeOutQueue:
        def put(self, item):
            events.append(("outqueue.put", item))

    def fake_worker(inqueue, outqueue, initializer=None, initargs=(), *rest, **kwargs):
        try:
            task = inqueue.get()
        except EOFError:
            events.append("worker_eof")
        else:
            events.append(("worker_task", task))

    monkeypatch.setattr(
        debug_subprocess,
        "_connect_child_after_fork",
        lambda connect_info: events.append("connect"),
    )
    process = SimpleNamespace(_target=fake_worker)
    inqueue = IdleOrBrokenQueue()
    outqueue = FakeOutQueue()
    original_get = inqueue.get
    original_put = outqueue.put

    debug_subprocess._wrap_pool_worker_target(
        process, ("127.0.0.1", 5678, None), FakeEngine(), False
    )
    process._target(inqueue, outqueue)

    assert inqueue.get == original_get
    assert outqueue.put == original_put
    expected_event = "worker_eof" if mode == "eof" else ("worker_task", None)
    assert events == [expected_event, ("resume_tracing", False)]


def test_pool_worker_deferred_connect_failure_reports_and_continues(monkeypatch):
    reported = []
    connect_calls = []
    ran_tasks = []
    results = []
    suspended = [True]

    class FakeEngine:
        def suspend_current_thread_tracing(self):
            previous = suspended[0]
            suspended[0] = True
            return previous

        def resume_current_thread_tracing(self, previous):
            suspended[0] = previous

    class FakeInQueue:
        def __init__(self):
            self._items = iter(["task-1", "task-2", None])

        def get(self):
            return next(self._items)

    class FakeOutQueue:
        def put(self, item):
            results.append((item, suspended[0]))

    def fake_worker(inqueue, outqueue, initializer=None, initargs=(), *rest, **kwargs):
        get = inqueue.get
        put = outqueue.put
        while True:
            task = get()
            if task is None:
                break
            ran_tasks.append((task, suspended[0]))
            put(f"done:{task}")

    def failing_connect(host, port, access_token):
        connect_calls.append((host, port, access_token))
        raise RuntimeError("adapter unavailable")

    monkeypatch.setattr(api, "_configure_and_connect_subprocess", failing_connect)
    monkeypatch.setattr(
        debug_subprocess,
        "_report_fork_failure",
        lambda stage, error: reported.append((stage, type(error))),
    )

    process = SimpleNamespace(_target=fake_worker)
    debug_subprocess._wrap_pool_worker_target(
        process, ("127.0.0.1", 5678, "tok"), FakeEngine(), False
    )
    process._target(FakeInQueue(), FakeOutQueue())

    assert connect_calls == [("127.0.0.1", 5678, "tok")]
    assert ran_tasks == [("task-1", False), ("task-2", False)]
    assert results == [("done:task-1", True), ("done:task-2", True)]
    assert suspended == [False]
    assert reported == [("connecting to the debug adapter", RuntimeError)]


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Requires POSIX os.fork")
def test_fork_wrapper_defers_pool_worker_and_clears_for_grandchild(monkeypatch):
    import multiprocessing
    import multiprocessing.pool
    from debugpy.server.tracing.tracer import tracer

    calls = []
    connect_info = ("127.0.0.1", 5678, "tok")

    def fake_reset_child_after_fork():
        calls.append("reset")
        return connect_info

    def fake_child_after_fork():
        calls.append("child_after_fork")

    def fake_start(process):
        # Simulate Popen._launch calling os.fork() for the pool worker.
        assert debug_subprocess._fork_wrapper() == 0
        # Tracing stays suspended until the wrapped pool target receives work.
        assert tracer._engine.is_current_thread_tracing_suspended()
        # A subsequent grandchild fork must not inherit pool_worker deferral.
        assert debug_subprocess._fork_wrapper() == 0
        assert tracer._engine.is_current_thread_tracing_suspended()

    monkeypatch.setitem(
        debug_subprocess._original_funcs, "BaseProcess.start", fake_start
    )
    monkeypatch.setitem(debug_subprocess._original_funcs, "fork", lambda: 0)
    monkeypatch.setattr(
        debug_subprocess, "_reset_child_after_fork", fake_reset_child_after_fork
    )
    monkeypatch.setattr(debug_subprocess, "_child_after_fork", fake_child_after_fork)
    monkeypatch.setattr(debug_subprocess, "_is_popen_fork_launch", lambda frame: True)

    prior_desc = multiprocessing.pool.Pool.__dict__["_terminate_pool"]
    unpatched_desc = debug_subprocess._original_funcs.get(
        "Pool._terminate_pool", prior_desc
    )
    monkeypatch.setattr(multiprocessing.pool.Pool, "_terminate_pool", prior_desc)
    multiprocessing.pool.Pool._terminate_pool = unpatched_desc
    monkeypatch.delitem(
        debug_subprocess._original_funcs, "Pool._terminate_pool", raising=False
    )
    monkeypatch.delitem(
        debug_subprocess._original_funcs, "Pool._terminate_pool_sig", raising=False
    )
    monkeypatch.delitem(
        debug_subprocess._original_funcs, "Pool._help_stuff_finish", raising=False
    )

    process = multiprocessing.Process(
        target=multiprocessing.pool.worker, name="ForkPoolWorker-1"
    )
    previous = tracer._engine.is_current_thread_tracing_suspended()
    try:
        debug_subprocess._multiprocessing_start_wrapper(process)
        assert calls == ["reset", "child_after_fork"]
        assert process._target is not multiprocessing.pool.worker
        assert (
            multiprocessing.pool.Pool.__dict__["_terminate_pool"].__func__
            is debug_subprocess._pool_terminate_wrapper
        )
    finally:
        tracer._engine.resume_current_thread_tracing(previous)


def _pool_terminate_stranded_worker_scenario():
    import inspect
    import multiprocessing
    import multiprocessing.pool
    import signal
    import time

    ctx = multiprocessing.get_context("fork")
    inqueue = ctx.SimpleQueue()
    ready = ctx.Event()
    received = ctx.SimpleQueue()

    def stranded_worker():
        signal.signal(signal.SIGTERM, lambda signum, frame: None)
        ready.set()
        # Blocks on inqueue._rlock because the parent holds it (simulating
        # Pool._help_stuff_finish), and retries sem_wait() after SIGTERM.
        item = inqueue.get()
        received.put(item)

    class FakeHandler:
        def __init__(self, alive=False):
            self._alive = alive

        def is_alive(self):
            return self._alive

        def join(self):
            self._alive = False

    worker_handler = FakeHandler(alive=False)
    task_handler = FakeHandler(alive=True)

    proc = ctx.Process(target=stranded_worker)
    pool_workers = [proc]
    inqueue.put(("cancelled-task",))

    # Acquire inqueue._rlock before starting the worker so the worker is
    # guaranteed to block on _rlock.acquire() just like a last-worker race.
    inqueue._rlock.acquire()
    proc.start()
    assert ready.wait(timeout=10)
    # Give the worker a brief moment to enter inqueue._rlock.acquire().
    time.sleep(0.05)

    def fake_original_terminate(
        cls,
        taskqueue,
        inqueue,
        outqueue,
        pool,
        change_notifier,
        worker_handler,
        task_handler,
        result_handler,
        cache,
    ):
        for p in pool:
            if p.exitcode is None:
                p.terminate()
        task_handler.join()
        for p in pool:
            if p.is_alive():
                p.join()

    help_finish = multiprocessing.pool.Pool._help_stuff_finish
    debug_subprocess._original_funcs["Pool._terminate_pool"] = classmethod(
        fake_original_terminate
    )
    debug_subprocess._original_funcs["Pool._terminate_pool_sig"] = inspect.signature(
        fake_original_terminate
    )
    debug_subprocess._original_funcs["Pool._help_stuff_finish"] = getattr(
        help_finish, "__func__", help_finish
    )
    debug_subprocess._POOL_TERMINATE_JOIN_GRACE_SECONDS = 0.02

    try:
        debug_subprocess._pool_terminate_wrapper(
            multiprocessing.pool.Pool,
            None,
            inqueue,
            None,
            pool_workers,
            None,
            worker_handler,
            task_handler,
            None,
            {},
        )
        assert not proc.is_alive()
        assert proc.exitcode == 0
        # Cancelled queued task must have been drained; worker only gets None.
        assert received.get() is None
        # Temporary instance join wrappers must be cleaned up.
        assert "join" not in task_handler.__dict__
        assert "join" not in proc.__dict__
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=5)


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Requires POSIX os.fork")
def test_pool_terminate_wrapper_unblocks_stranded_worker_and_drains_cancelled_tasks():
    _run_fork_scenario(_pool_terminate_stranded_worker_scenario)


def test_pool_terminate_wrapper_preserves_normal_exit_skips_threadpool_and_restores(
    monkeypatch,
):
    import inspect
    import multiprocessing.pool

    unblock_calls = []

    def fake_unblock(inqueue, pool, worker_handler, task_handler):
        unblock_calls.append((inqueue, pool, worker_handler, task_handler))

    monkeypatch.setattr(
        debug_subprocess, "_unblock_terminated_pool_inqueue", fake_unblock
    )
    monkeypatch.setattr(debug_subprocess, "_POOL_TERMINATE_JOIN_GRACE_SECONDS", 0.01)

    class FakeHandler:
        def __init__(self, alive=False):
            self._alive = alive

        def is_alive(self):
            return self._alive

        def join(self):
            self._alive = False

    class FakeProc:
        def __init__(self, exits_during_grace=True):
            self.exits_during_grace = exits_during_grace
            self._alive = True
            self.join_calls = []

        def terminate(self):
            pass

        def is_alive(self):
            return self._alive

        def join(self, timeout=None):
            self.join_calls.append(timeout)
            if self.exits_during_grace:
                self._alive = False

    def fake_original_terminate(
        cls,
        taskqueue,
        inqueue,
        outqueue,
        pool,
        change_notifier,
        worker_handler,
        task_handler,
        result_handler,
        cache,
    ):
        task_handler.join()
        for p in pool:
            if p.is_alive():
                p.join()
        if cache.get("raise"):
            raise RuntimeError("boom")

    help_finish = multiprocessing.pool.Pool._help_stuff_finish
    monkeypatch.setitem(
        debug_subprocess._original_funcs,
        "Pool._terminate_pool",
        classmethod(fake_original_terminate),
    )
    monkeypatch.setitem(
        debug_subprocess._original_funcs,
        "Pool._terminate_pool_sig",
        inspect.signature(fake_original_terminate),
    )
    monkeypatch.setitem(
        debug_subprocess._original_funcs,
        "Pool._help_stuff_finish",
        getattr(help_finish, "__func__", help_finish),
    )

    # 1. Normal exiting worker: grace join succeeds immediately, no unblock.
    proc = FakeProc(exits_during_grace=True)
    task_handler = FakeHandler(alive=True)
    debug_subprocess._pool_terminate_wrapper(
        multiprocessing.pool.Pool,
        None,
        object(),
        None,
        [proc],
        None,
        FakeHandler(alive=False),
        task_handler,
        None,
        {},
    )
    assert unblock_calls == []
    assert proc.join_calls == [0.01, None]
    assert "join" not in proc.__dict__
    assert "join" not in task_handler.__dict__

    # 2. ThreadPool overrides _help_stuff_finish: passed straight through untouched.
    thread_proc = FakeProc(exits_during_grace=False)
    thread_task_handler = FakeHandler(alive=True)
    debug_subprocess._pool_terminate_wrapper(
        multiprocessing.pool.ThreadPool,
        None,
        object(),
        None,
        [thread_proc],
        None,
        FakeHandler(alive=False),
        thread_task_handler,
        None,
        {},
    )
    assert unblock_calls == []
    assert thread_proc.join_calls == [None]

    # 3. Exception during termination still restores pre-existing instance joins.
    failing_proc = FakeProc(exits_during_grace=True)

    def custom_proc_join(timeout=None):
        failing_proc.join_calls.append(("custom", timeout))

    failing_proc.join = custom_proc_join
    failing_task = FakeHandler(alive=True)

    def custom_task_join():
        failing_task._alive = False

    failing_task.join = custom_task_join
    with pytest.raises(RuntimeError, match="boom"):
        debug_subprocess._pool_terminate_wrapper(
            multiprocessing.pool.Pool,
            None,
            object(),
            None,
            [failing_proc],
            None,
            FakeHandler(alive=False),
            failing_task,
            None,
            {"raise": True},
        )
    assert failing_proc.__dict__["join"] is custom_proc_join
    assert failing_task.__dict__["join"] is custom_task_join


def test_unblock_terminated_pool_inqueue_skips_when_handlers_alive():
    class AliveHandler:
        def is_alive(self):
            return True

    class DeadHandler:
        def is_alive(self):
            return False

    class GuardedInQueue:
        def __init__(self):
            self.touched = False

        @property
        def _reader(self):
            self.touched = True
            return None

    inqueue = GuardedInQueue()
    debug_subprocess._unblock_terminated_pool_inqueue(
        inqueue, [], AliveHandler(), DeadHandler()
    )
    debug_subprocess._unblock_terminated_pool_inqueue(
        inqueue, [], DeadHandler(), AliveHandler()
    )
    assert not inqueue.touched
