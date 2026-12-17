# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Settrace return classification and source exclusions.

Tests run without a DAP session or shared step state.
"""

from __future__ import annotations

import ast
import gc
import inspect
import os
import queue
import sys
import threading
import weakref
from functools import partial
from types import SimpleNamespace

import pytest

from debugpy.common.util import hide_thread_from_debugger
from debugpy.server.tracing.settrace_engine import SettraceEngine
from debugpy.server.tracing import frame_classification, settrace_engine
from debugpy.server.tracing import tracer as global_tracer
from debugpy.server.debugger_properties import DEFAULT_DEBUGGER_PROPERTIES
from tests.tests._frames import fake_frame


@pytest.fixture
def engine(monkeypatch):
    thread = SimpleNamespace(is_traced=True, return_values={})
    completed = []
    tracer = SimpleNamespace(
        _started=True,
        is_trace_excluded=lambda filename: False,
        _has_instruction_work=lambda: True,
        _this_thread=lambda: thread,
        _needs_instruction_events=lambda code: False,
        _step_manager=SimpleNamespace(
            has_step=lambda thread: True,
            frame_returned=lambda thread, frame: completed.append(id(frame)),
        ),
        _exception_handler=SimpleNamespace(matches_raise_filter=lambda exc: False),
        _invalidate_code_info=lambda: None,
    )
    engine = SettraceEngine(tracer)
    monkeypatch.setattr(engine, "_handle_call", lambda frame: engine._trace_callback)
    monkeypatch.setattr(engine, "_handle_line", lambda frame: engine._trace_callback)
    engine.completed = completed
    return engine


def test_internal_exclusion_matches_runtime_skip():
    tracer = type(global_tracer)()
    tracer._started = True
    tracer._pause_requested = True
    engine = SettraceEngine(tracer)
    frame = fake_frame(frame_classification.__file__)
    frame.f_code = compile("pass", frame_classification.__file__, "exec")
    assert engine.breakpoint_exclusion_reason(frame.f_code.co_filename) is not None
    # No thread or handler state is needed: the callback rejects this source first.
    assert engine._trace_callback(frame, "call", None) is None


def test_stdlib_exclusion_matches_normal_execution_skip():
    thread = SimpleNamespace(is_traced=True)
    engine = SettraceEngine(
        SimpleNamespace(
            _this_thread=lambda: thread,
            _pause_requested=False,
            _breakpoint_requested=False,
            _step_manager=SimpleNamespace(has_step=lambda thread: False),
            _matches_console_script_entry=lambda thread, frame: False,
        )
    )
    frame = fake_frame(os.__file__)
    assert "during normal execution" in engine.breakpoint_exclusion_reason(
        frame.f_code.co_filename
    )
    # Returning before frame evaluation proves the existing fast path is in effect.
    assert engine._handle_line(frame) == engine._trace_callback


def _trace(engine, action):
    previous_trace = sys.gettrace()

    def dispatch(frame, event, arg):
        if frame.f_code.co_filename == "<settrace-test>":
            return engine._trace_callback(frame, event, arg)
        return None

    sys.settrace(dispatch)
    try:
        return action()
    finally:
        sys.settrace(previous_trace)


def test_hard_exclusion_reactivates_the_same_active_frame_on_its_owner(
    monkeypatch, tmp_path
):
    tracer = type(global_tracer)()
    engine = SettraceEngine(tracer)
    tracer._engine = engine
    tracer._started = True

    class TracedThread:
        id = 123
        is_traced = True

    thread = TracedThread()
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    monkeypatch.setattr(tracer, "_needs_instruction_events", lambda code: False)
    monkeypatch.setattr(tracer._step_manager, "has_step", lambda thread: False)
    filename = str(tmp_path / "active.py")
    ready = [threading.Event() for _ in range(3)]
    release = [threading.Event() for _ in range(3)]
    observed = []
    failures = []
    namespace = {"ready": ready, "release": release}
    exec(
        compile(
            "def run():\n"
            " for stage in range(3):\n"
            "  ready[stage].set()\n"
            "  release[stage].wait()\n"
            "  value = stage\n",
            filename,
            "exec",
        ),
        namespace,
    )

    def line(frame):
        if frame.f_lineno == 5:
            observed.append((frame.f_locals["stage"], id(frame)))
        return engine._trace_callback

    monkeypatch.setattr(engine, "_handle_line", line)
    monkeypatch.setattr(engine, "_handle_call", lambda frame: engine._trace_callback)
    monkeypatch.setattr(engine, "_needs_frame_tracing", lambda frame: frame.f_code.co_filename == filename)
    settrace = sys.settrace
    gettrace = sys.gettrace
    monkeypatch.setattr(sys, "gettrace", lambda: engine._trace_callback)

    def no_foreign_frames():
        raise AssertionError("Policy reactivation must not sample foreign live frames")

    monkeypatch.setattr(sys, "_current_frames", no_foreign_frames)

    def dispatch(frame, event, arg):
        if frame.f_code.co_filename == filename:
            return engine._trace_callback(frame, event, arg)
        return None

    def run():
        previous = gettrace()
        settrace(dispatch)
        try:
            namespace["run"]()
        except BaseException as exc:
            failures.append(exc)
        finally:
            settrace(previous)

    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert ready[0].wait(10)
        release[0].set()
        assert ready[1].wait(10)
        tracer.configure_debugger_properties(DEFAULT_DEBUGGER_PROPERTIES.update({
            "dontTraceStartPatterns": [filename],
            "dontTraceEndPatterns": [],
        }))
        release[1].set()
        assert ready[2].wait(10)
        tracer.configure_debugger_properties(DEFAULT_DEBUGGER_PROPERTIES)
        release[2].set()
    finally:
        for event in release:
            event.set()
        worker.join(10)
    assert not worker.is_alive()
    assert not failures
    assert [stage for stage, _ in observed] == [0, 2]
    assert observed[0][1] == observed[1][1]


def _generator(source, *, same_line=False):
    tree = ast.parse(source)
    if same_line:
        for node in ast.walk(tree):
            if hasattr(node, "lineno"):
                node.lineno = node.end_lineno = 1
    namespace = {}
    exec(compile(tree, "<settrace-test>", "exec"), namespace)
    return namespace["gen"]()


@pytest.mark.parametrize("delegated", [False, True])
@pytest.mark.parametrize("operation", ["throw", "close", "exhaust"])
@pytest.mark.parametrize("value", ["None", "1"])
def test_yield_then_completion(engine, delegated, operation, value):
    source = f"def gen():\n yield {value}\n"
    if delegated:
        source = source.replace("gen", "inner")
        source += "def gen():\n yield from inner()\n"
    iterator = _generator(source)
    origin_id = id(iterator.gi_frame)

    def run():
        next(iterator)
        assert origin_id not in engine.completed
        assert engine.completed == []
        if operation == "throw":
            with pytest.raises(ValueError):
                iterator.throw(ValueError())
        elif operation == "close":
            iterator.close()
        else:
            with pytest.raises(StopIteration):
                next(iterator)
        assert iterator.gi_frame is None
        assert engine.completed.count(origin_id) == 1

    _trace(engine, run)


@pytest.mark.parametrize("exception", [ValueError, StopIteration])
@pytest.mark.parametrize("same_line", [False, True])
@pytest.mark.parametrize("delegated", [False, True])
@pytest.mark.parametrize("loop", [False, True])
def test_caught_throw_yields_without_completing(
    engine, exception, same_line, delegated, loop
):
    if loop:
        source = (
            "def gen():\n"
            " while True:\n"
            "  try: yield None\n"
            f"  except {exception.__name__}: pass\n"
        )
    else:
        source = (
            "def gen():\n"
            " try: yield None\n"
            f" except {exception.__name__}: yield None\n"
        )
    if delegated:
        source = source.replace("gen", "inner")
        source += "def gen():\n yield from inner()\n"
    iterator = _generator(source, same_line=same_line)
    origin_id = id(iterator.gi_frame)

    def run():
        assert next(iterator) is None
        assert iterator.throw(exception()) is None
        assert engine.completed == []
        iterator.close()
        assert engine.completed.count(origin_id) == 1

    _trace(engine, run)


def test_yield_from_stop_iteration_then_yield(engine):
    iterator = _generator(
        "def inner():\n"
        " yield None\n"
        "def gen():\n"
        " yield from inner(); yield None\n"
    )
    origin_id = id(iterator.gi_frame)

    def run():
        next(iterator)
        next(iterator)
        assert origin_id not in engine.completed
        iterator.close()
        assert engine.completed.count(origin_id) == 1

    _trace(engine, run)


@pytest.mark.parametrize("same_line", [False, True])
def test_close_caught_and_yielded_is_still_suspension(engine, same_line):
    iterator = _generator(
        "def gen():\n"
        " try: yield None\n"
        " except GeneratorExit: yield None\n",
        same_line=same_line,
    )
    origin_id = id(iterator.gi_frame)

    def run():
        next(iterator)
        with pytest.raises(RuntimeError, match="ignored GeneratorExit"):
            iterator.close()
        assert engine.completed == []
        iterator.close()
        assert engine.completed == [origin_id]

    _trace(engine, run)


def test_nested_callback_while_handling_exception_then_yield(engine):
    iterator = _generator(
        "class Catch:\n"
        " def __enter__(self): pass\n"
        " def __exit__(self, *args):\n"
        "  nested = inner()\n"
        "  next(nested)\n"
        "  nested.close()\n"
        "  return True\n"
        "def inner():\n"
        " yield None\n"
        "def gen():\n"
        " with Catch(): yield None\n"
        " yield None\n",
        same_line=True,
    )
    origin_id = id(iterator.gi_frame)

    def run():
        next(iterator)
        assert iterator.throw(ValueError()) is None
        assert origin_id not in engine.completed
        iterator.close()
        assert engine.completed.count(origin_id) == 1

    _trace(engine, run)


def _suspended_frame():
    iterator = _generator("def gen():\n yield None\n yield None\n")
    next(iterator)
    return iterator, iterator.gi_frame


@pytest.mark.parametrize("event", ["line", "opcode", "call"])
def test_execution_after_exception_clears_history(engine, event):
    iterator, frame = _suspended_frame()
    try:
        callback = engine._trace_callback(
            frame, "exception", (ValueError, ValueError(), None)
        )
        callback = callback(frame, event, None)
        callback(frame, "return", None)
        assert engine.completed == []
    finally:
        iterator.close()


def test_nested_exception_events_do_not_erase_outer_history(engine):
    outer, outer_frame = _suspended_frame()
    inner, inner_frame = _suspended_frame()
    try:
        outer_callback = engine._trace_callback(
            outer_frame, "exception", (ValueError, ValueError(), None)
        )
        inner_callback = engine._trace_callback(
            inner_frame, "exception", (GeneratorExit, GeneratorExit(), None)
        )
        inner_callback(inner_frame, "return", None)
        outer_callback(outer_frame, "return", None)
        assert engine.completed == [id(inner_frame), id(outer_frame)]
    finally:
        outer.close()
        inner.close()


def test_exception_history_is_frame_local_across_threads(engine):
    iterator, frame = _suspended_frame()
    try:
        callback = engine._trace_callback(
            frame, "exception", (ValueError, ValueError(), None)
        )
        other = threading.Thread(
            target=lambda: engine._trace_callback(frame, "return", None)
        )
        other.start()
        other.join()
        assert engine.completed == []
        callback(frame, "return", None)
        assert engine.completed == [id(frame)]
    finally:
        iterator.close()


def test_history_retains_no_frame_or_exception(engine):
    class Error(Exception):
        pass

    iterator, frame = _suspended_frame()
    error = Error()
    iterator_ref = weakref.ref(iterator)
    error_ref = weakref.ref(error)
    callback = engine._trace_callback(frame, "exception", (Error, error, None))
    assert isinstance(callback, partial)
    assert callback.args == ()
    assert callback.keywords == {"_exception_offset": frame.f_lasti}
    del frame, iterator, error
    gc.collect()
    assert iterator_ref() is None
    assert error_ref() is None


@pytest.mark.parametrize("state", ["suspended", "not_started", "not_traced", "no_step"])
def test_ignored_return_drops_exception_history(engine, state):
    iterator, frame = _suspended_frame()
    try:
        callback = engine._trace_callback(
            frame, "exception", (ValueError, ValueError(), None)
        )
        if state == "suspended":
            engine.suspend_current_thread_tracing()
        elif state == "not_started":
            engine._tracer._started = False
        elif state == "not_traced":
            engine._tracer._this_thread().is_traced = False
        else:
            engine._tracer._step_manager.has_step = lambda thread: False
        callback = callback(frame, "return", None)
        assert callback == engine._trace_callback
        assert engine.completed == []
    finally:
        iterator.close()


def test_shutdown_and_reinstall_discard_frame_history(engine, monkeypatch):
    iterator, frame = _suspended_frame()
    previous_trace = sys.gettrace()
    monkeypatch.setattr(threading, "settrace", lambda callback: None)
    try:
        frame.f_trace = engine._trace_callback(
            frame, "exception", (ValueError, ValueError(), None)
        )
        engine.shutdown()
        # install() uses a fresh global callback for resumed generators.
        _trace(engine, lambda: next(iterator))
        assert engine.completed == []
    finally:
        sys.settrace(previous_trace)
        iterator.close()


@pytest.mark.parametrize("all_threads", [True, False])
@pytest.mark.parametrize("gil_enabled", [True, False])
def test_install_and_shutdown_cover_existing_threads(
    engine, monkeypatch, all_threads, gil_enabled
):
    first = fake_frame()
    second = fake_frame()
    first.f_trace = second.f_trace = None
    all_calls = []
    current_calls = []
    future_calls = []
    main_calls = []
    legacy_calls = []
    with monkeypatch.context() as patch:
        patch.setattr(sys, "settrace", current_calls.append)
        patch.setattr(threading, "settrace", future_calls.append)
        patch.setattr(sys, "_getframe", lambda: SimpleNamespace(f_back=first))
        patch.setattr(sys, "_current_frames", lambda: {1: first, 2: second})
        patch.setattr(sys, "_is_gil_enabled", lambda: gil_enabled, raising=False)
        patch.setattr(
            settrace_engine,
            "_legacy_main_thread_trace",
            SimpleNamespace(set_trace=main_calls.append),
            raising=False,
        )
        patch.setattr(
            settrace_engine,
            "_legacy_thread_trace",
            SimpleNamespace(set_trace=legacy_calls.append),
            raising=False,
        )
        if all_threads:
            patch.setattr(
                threading, "settrace_all_threads", all_calls.append, raising=False
            )
        else:
            patch.delattr(threading, "settrace_all_threads", raising=False)
        engine.install()
        engine.shutdown()

    assert first.f_trace == engine._trace_callback
    if all_threads:
        assert second.f_trace == (engine._trace_callback if gil_enabled else None)
        assert all_calls == [engine._trace_callback, None]
        assert not current_calls and not future_calls and not main_calls
        assert not legacy_calls
    else:
        assert second.f_trace is None
        assert (
            current_calls
            == future_calls
            == main_calls
            == legacy_calls
            == [engine._trace_callback, None]
        )


@pytest.mark.skipif(
    sys.implementation.name != "cpython" or hasattr(threading, "settrace_all_threads"),
    reason="Requires legacy CPython thread tracing",
)
def test_legacy_thread_trace_installs_on_existing_workers_but_not_hidden_threads():
    helper = settrace_engine._legacy_thread_trace
    assert helper is not None
    queues = [queue.Queue(), queue.Queue()]
    ready = [threading.Event(), threading.Event()]
    done = queue.Queue()
    events = []

    def worker(index):
        ready[index].set()
        while True:
            value = queues[index].get()
            if value is None:
                return
            events.append((index, value))
            done.put((index, value))

    def trace(frame, event, arg):
        if frame.f_code is worker.__code__ and event == "line":
            events.append(("trace", frame.f_locals["index"]))
        return trace

    threads = [
        threading.Thread(target=worker, args=(index,), name=f"worker-{index}")
        for index in range(2)
    ]
    hide_thread_from_debugger(threads[1])
    for thread in threads:
        thread.start()
    for event in ready:
        assert event.wait(5)

    try:
        helper.set_trace(trace)
        for ident, frame in sys._current_frames().items():
            if ident not in {thread.ident for thread in threads}:
                continue
            while frame is not None and frame.f_code is not worker.__code__:
                frame = frame.f_back
            if frame is not None:
                frame.f_trace = trace
        for work_queue in queues:
            work_queue.put("run")
        assert {done.get(timeout=5) for _ in threads} == {(0, "run"), (1, "run")}
        assert (0, "run") in events
        assert (1, "run") in events
        assert ("trace", 0) in events
        assert ("trace", 1) not in events
        events.clear()
        helper.set_trace(None)
        for work_queue in queues:
            work_queue.put("again")
        assert {done.get(timeout=5) for _ in threads} == {(0, "again"), (1, "again")}
        assert len(events) == 2
        assert set(events) == {(0, "again"), (1, "again")}
    finally:
        helper.set_trace(None)
        for work_queue in queues:
            work_queue.put(None)
        for thread in threads:
            thread.join(timeout=5)


@pytest.mark.parametrize("implementation,version,bootstrap", [
    ("cpython", (3, 11), False),
    ("cpython", (3, 12), True),
    ("cpython", (3, 13), False),
    ("pypy", (3, 12), False),
])
def test_opcode_bootstrap_is_lazy_and_preserves_frame_selection(
    monkeypatch, implementation, version, bootstrap,
):
    frame = fake_frame("<opcode-test>")
    enabled = False
    tracer = SimpleNamespace(
        _started=True,
        _needs_instruction_events=lambda code: enabled,
        is_trace_excluded=lambda filename: False,
    )
    interpreter = SimpleNamespace(**vars(sys.implementation))
    interpreter.name = implementation
    with monkeypatch.context() as patch:
        patch.setattr(sys, "implementation", interpreter)
        patch.setattr(sys, "version_info", version)
        engine = SettraceEngine(tracer)
    calls = []
    monkeypatch.setattr(engine, "_needs_frame_tracing", lambda frame: True)
    monkeypatch.setattr(
        sys, "settrace",
        lambda callback: calls.append((callback, frame.f_trace_opcodes)),
    )
    engine._trace_callback(frame, "call", None)
    assert not frame.f_trace_opcodes
    assert not calls

    enabled = True
    engine._trace_callback(frame, "call", None)
    assert frame.f_trace_opcodes
    expected = [(engine._trace_callback, True)] if bootstrap else []
    assert calls == expected
    engine._trace_callback(frame, "call", None)
    assert calls == expected

    enabled = False
    engine._trace_callback(frame, "call", None)
    assert not frame.f_trace_opcodes
    assert calls == expected


@pytest.mark.parametrize("operation", ["install", "on_breakpoints_changed"])
def test_active_frames_bootstrap_opcode_events(engine, monkeypatch, operation):
    frame = fake_frame("<opcode-test>")
    frame.f_trace_opcodes = False
    engine._needs_opcode_bootstrap = True
    engine._tracer._needs_instruction_events = lambda code: True
    monkeypatch.setattr(engine, "_needs_frame_tracing", lambda frame: True)
    calls = []
    monkeypatch.setattr(
        sys, "settrace",
        lambda callback: calls.append((callback, frame.f_trace_opcodes)),
    )
    monkeypatch.setattr(sys, "_current_frames", lambda: {1: frame})
    monkeypatch.setattr(sys, "_getframe", lambda: SimpleNamespace(f_back=frame))
    monkeypatch.setattr(
        threading, "settrace_all_threads", lambda callback: None, raising=False,
    )
    getattr(engine, operation)()
    assert frame.f_trace_opcodes
    assert calls[-1] == (engine._trace_callback, True)


def test_legacy_main_thread_trace_coalesces_shutdown(monkeypatch):
    factory = getattr(settrace_engine, "_MainThreadTrace", None)
    assert factory is not None, "legacy tracing has no retained main-thread callback"
    helper = factory()
    pending = []
    monkeypatch.setattr(
        helper, "_add_pending_call", lambda callback, arg: pending.append(callback) or 0
    )
    calls = []
    frame = SimpleNamespace(f_trace=None, f_back=None)
    callback = lambda *args: None
    with monkeypatch.context() as patch:
        patch.setattr(sys, "settrace", calls.append)
        patch.setattr(sys, "_getframe", lambda: SimpleNamespace(f_back=frame))
        helper.set_trace(callback)
        helper.set_trace(None)
        assert len(pending) == 1
        assert pending.pop()(None) == 0
        assert calls == [None]
        assert frame.f_trace is None
        helper.set_trace(callback)
        assert pending.pop()(None) == 0
        assert calls == [None, callback]
        assert frame.f_trace is callback


def test_legacy_main_thread_trace_queue_failure_is_explicit(monkeypatch):
    factory = getattr(settrace_engine, "_MainThreadTrace", None)
    assert factory is not None, "legacy tracing has no retained main-thread callback"
    helper = factory()
    monkeypatch.setattr(helper, "_add_pending_call", lambda *args: -1)
    with pytest.raises(RuntimeError, match="pending call"):
        helper.set_trace(lambda *args: None)
    queued = []
    monkeypatch.setattr(
        helper, "_add_pending_call", lambda *args: queued.append(args) or 0
    )
    helper.set_trace(None)
    assert len(queued) == 1


def test_enable_breakpointed_code_tracing_releases_frames_without_gc(
    engine, monkeypatch
):
    class _TrackedFrame:
        f_back = None
        f_trace = None

    other_ref = None
    seen_frames = []

    def refresh_and_materialize_locals(frame):
        # Simulate CPython 3.10 settrace materializing f_locals mid-iteration.
        _ = sys._getframe(1).f_locals
        seen_frames.append(type(frame).__name__)

    def fake_current_frames():
        nonlocal other_ref
        current = sys._getframe(1)
        _ = current.f_locals
        other = _TrackedFrame()
        other_ref = weakref.ref(other)
        return {threading.get_ident(): current, -1: other}

    monkeypatch.setattr(sys, "_is_gil_enabled", lambda: True, raising=False)
    monkeypatch.setattr(sys, "_current_frames", fake_current_frames)
    monkeypatch.setattr(engine, "_refresh_frame", refresh_and_materialize_locals)

    was_enabled = gc.isenabled()
    gc.disable()
    try:
        engine.enable_breakpointed_code_tracing()
        assert "_TrackedFrame" in seen_frames
        assert other_ref is not None and other_ref() is None
    finally:
        if was_enabled:
            gc.enable()


def test_enable_breakpointed_code_tracing_preserves_callers_when_generator_detaches(
    engine, monkeypatch
):
    caller = fake_frame("<worker>")
    caller.f_trace = None
    gen = fake_frame("<genexpr>", co_flags=inspect.CO_GENERATOR, f_back=caller)
    gen.f_trace = None

    def needs_tracing(frame):
        if frame is gen:
            # Simulate CPython clearing f_back when a generator completes mid-refresh.
            gen.f_back = None
        return True

    monkeypatch.setattr(sys, "_is_gil_enabled", lambda: True, raising=False)
    monkeypatch.setattr(sys, "_getframe", lambda: SimpleNamespace(f_back=None))
    monkeypatch.setattr(sys, "_current_frames", lambda: {-1: gen})
    monkeypatch.setattr(engine, "_needs_frame_tracing", needs_tracing)

    engine.enable_breakpointed_code_tracing()
    assert gen.f_trace == engine._trace_callback
    assert caller.f_trace == engine._trace_callback


@pytest.mark.parametrize(
    "co_flags",
    [inspect.CO_GENERATOR, inspect.CO_COROUTINE, inspect.CO_ASYNC_GENERATOR],
)
def test_enable_breakpointed_code_tracing_retries_detached_generator_snapshot(
    engine, monkeypatch, co_flags
):
    detached = fake_frame("<gen>", co_flags=co_flags, f_back=None)
    detached.f_trace = None
    caller = fake_frame("<worker>", f_back=None)
    caller.f_trace = None
    snapshots = [{-1: detached}, {-1: caller}]
    calls = 0

    def fake_current_frames():
        nonlocal calls
        result = snapshots[min(calls, len(snapshots) - 1)]
        calls += 1
        return result

    monkeypatch.setattr(sys, "_is_gil_enabled", lambda: True, raising=False)
    monkeypatch.setattr(sys, "_getframe", lambda: SimpleNamespace(f_back=None))
    monkeypatch.setattr(sys, "_current_frames", fake_current_frames)
    monkeypatch.setattr(engine, "_needs_frame_tracing", lambda frame: True)

    engine.enable_breakpointed_code_tracing()
    assert calls == 2
    assert detached.f_trace == engine._trace_callback
    assert caller.f_trace == engine._trace_callback


def test_other_thread_frames_bounds_detached_generator_retries(monkeypatch):
    detached = fake_frame("<c-called-gen>", co_flags=inspect.CO_GENERATOR, f_back=None)
    calls = 0

    def fake_current_frames():
        nonlocal calls
        calls += 1
        return {-1: detached}

    monkeypatch.setattr(sys, "_current_frames", fake_current_frames)

    frames = settrace_engine._other_thread_frames()
    assert calls == 1 + settrace_engine._MAX_DETACHED_GENERATOR_RETRIES
    assert frames == [detached]


def test_gil_enable_breakpointed_code_tracing_bumps_generation_for_other_threads(
    engine, monkeypatch
):
    own = fake_frame("<main>")
    own.f_trace = None
    caller = fake_frame("<worker>")
    caller.f_trace = None
    active = fake_frame("<stdlib>", f_back=caller)
    active.f_trace = engine._trace_callback

    monkeypatch.setattr(sys, "_is_gil_enabled", lambda: True, raising=False)
    monkeypatch.setattr(sys, "_getframe", lambda: SimpleNamespace(f_back=own))
    monkeypatch.setattr(sys, "_current_frames", lambda: {})
    monkeypatch.setattr(engine, "_needs_frame_tracing", lambda frame: True)

    engine.enable_breakpointed_code_tracing()
    assert engine._tracing_generation == 1
    assert own.f_trace == engine._trace_callback
    assert engine._thread_state.tracing_generation == 1

    # Current thread already recorded this generation and skips a redundant refresh.
    refreshed = []
    monkeypatch.setattr(engine, "_refresh_frames", refreshed.append)
    engine._refresh_owned_frames(own)
    assert refreshed == []

    # Another thread that missed the cross-thread walk self-heals on its next callback.
    monkeypatch.undo()
    monkeypatch.setattr(engine, "_needs_frame_tracing", lambda frame: True)
    other = threading.Thread(
        target=lambda: engine._trace_callback(active, "line", None)
    )
    other.start()
    other.join()
    assert caller.f_trace == engine._trace_callback


def test_legacy_main_thread_callback_reports_original_error(monkeypatch):
    factory = getattr(settrace_engine, "_MainThreadTrace", None)
    assert factory is not None, "legacy tracing has no retained main-thread callback"
    helper = factory()
    pending = []
    monkeypatch.setattr(
        helper, "_add_pending_call", lambda callback, arg: pending.append(callback) or 0
    )
    original = RuntimeError("main-thread trace installation failed")
    errors = []

    def fail(callback):
        raise original

    helper.set_trace(lambda *args: None)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "settrace", fail)
        patch.setattr(
            settrace_engine.log,
            "swallow_exception",
            lambda *args: errors.append(sys.exc_info()[1]),
        )
        assert pending.pop()(None) == 0
    assert errors == [original]
