# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from collections import defaultdict
from functools import partial
import importlib
from pathlib import Path
import socket
import sys
import threading
from types import SimpleNamespace

import pytest

from debugpy import server
from debugpy.common import log, messaging
from debugpy.server import api, frameworks
from debugpy.server.tracing import (
    Breakpoint,
    Source,
    Thread,
    _state,
    breakpoints,
    pycompat,
)
from debugpy.server.tracing import tracer as global_tracer


@pytest.mark.parametrize(
    "callback, args",
    [
        ("_trace_py_start", ()),
        ("_trace_py_resume", ()),
        ("_trace_py_return", (None,)),
        ("_trace_py_yield", (None,)),
        ("_trace_py_throw", (ValueError(),)),
    ],
)
def test_idle_callbacks_do_not_enter_thread_registry(
    monkeypatch, tmp_path, callback, args
):
    tracer = type(global_tracer)()
    code = compile("pass", str(tmp_path / "application.py"), "exec")
    monkeypatch.setattr(tracer, "_this_thread", lambda: pytest.fail("No debugger work"))

    getattr(tracer, callback)(code, 1, *args)


@pytest.mark.parametrize(
    "callback, args",
    [
        ("_trace_py_start", ()),
        ("_trace_py_resume", ()),
        ("_trace_py_throw", (ValueError(),)),
    ],
)
def test_hidden_thread_entry_events_skip_code_classification(
    monkeypatch, tmp_path, callback, args
):
    tracer = type(global_tracer)()
    shared_code = compile("x = 1\n", str((tmp_path / "shared.py").resolve()), "exec")
    monkeypatch.setattr(
        threading.current_thread(), "is_debugpy_thread", True, raising=False
    )
    monkeypatch.setattr(
        tracer, "_code_tracing_info", lambda code: pytest.fail("No code classification")
    )

    assert getattr(tracer, callback)(shared_code, 0, *args) is None
    expected_internal = (
        tracer.DISABLE
        if callback != "_trace_py_throw" and pycompat.is_gil_enabled()
        else None
    )
    assert getattr(tracer, callback)(log.write.__code__, 0, *args) is expected_internal


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="Requires sys.monitoring")
@pytest.mark.parametrize("trace_debugpy", [False, True])
def test_channel_worker_bootstrap_and_teardown(monkeypatch, trace_debugpy):
    if trace_debugpy:
        monkeypatch.setenv("DEBUGPY_TRACE_DEBUGPY", "1")
    else:
        monkeypatch.delenv("DEBUGPY_TRACE_DEBUGPY", raising=False)
    tracer = type(global_tracer)()
    monitoring = sys.monitoring
    tool = monitoring.PROFILER_ID
    bootstrap = getattr(threading.Thread, "_bootstrap").__code__
    observed = []
    events = (
        ("entry", monitoring.events.PY_START),
        ("exit", monitoring.events.PY_RETURN),
    )

    def observe(phase, code, offset, *args):
        ident = threading.get_ident()
        registered = ident in getattr(threading, "_active")
        observed.append((ident, phase, registered, tracer._skip_monitoring_event(code)))

    monitoring.use_tool_id(tool, "debugpy-worker-test")
    try:
        for phase, event in events:
            monitoring.register_callback(tool, event, partial(observe, phase))
        monitoring.set_local_events(
            tool, bootstrap, monitoring.events.PY_START | monitoring.events.PY_RETURN
        )

        handled = threading.Event()
        handlers = messaging.MessageHandlers(probe_event=lambda event: handled.set())
        reader, writer = socket.socketpair()
        channel = messaging.JsonMessageChannel(
            messaging.JsonIOStream.from_socket(reader), handlers
        )
        peer = messaging.JsonIOStream.from_socket(writer)
        try:
            channel.start()
            assert channel._handler_thread is None
            peer.write_json({"seq": 1, "type": "event", "event": "probe"})
            assert handled.wait(5)
            parser = channel._parser_thread
            handler = channel._handler_thread
            assert parser is not None and handler is not None
        finally:
            peer.close()
            channel.wait(timeout=5)
        handler.join(5)
        assert not handler.is_alive()
    finally:
        monitoring.set_local_events(tool, bootstrap, 0)
        for _, event in events:
            monitoring.register_callback(tool, event, None)
        monitoring.free_tool_id(tool)

    assert sorted(observed) == sorted(
        (worker.ident, phase, False, not trace_debugpy)
        for worker in (parser, handler)
        for phase, _ in events
    )


def test_internal_code_entry_does_not_wait_for_tracing_lock(monkeypatch):
    # Debugger threads hold the log lock while running debugpy code, and traced
    # threads log under _cvar; entry callbacks must not invert that order.
    from debugpy.server.tracing.breakpoints import Breakpoint, FunctionBreakpoint

    tracer = type(global_tracer)()
    code = log.write.__code__.replace(co_name="_debugpy_internal_entry_lock_probe")
    monkeypatch.setattr(Breakpoint, "_all", {1: object()})
    monkeypatch.setattr(Breakpoint, "_at", {})
    monkeypatch.setattr(FunctionBreakpoint, "_all", {1: object()})
    monkeypatch.setattr(FunctionBreakpoint, "_by_name", {code.co_name: [object()]})
    locked = threading.Event()
    release = threading.Event()

    def hold_lock():
        with _state._cvar:
            locked.set()
            release.wait(10)

    holder = threading.Thread(target=hold_lock, daemon=True)
    holder.start()
    assert locked.wait(10)
    entered = threading.Event()

    def enter():
        info = tracer._code_tracing_info(code)
        assert info.internal
        assert not info.line_breakpoints
        assert info.function_breakpoints == ()
        tracer._trace_py_start(code, 0)
        entered.set()

    try:
        threading.Thread(target=enter, daemon=True).start()
        assert entered.wait(10)
    finally:
        release.set()
        holder.join(10)


def test_hidden_thread_line_events_skip_filename_and_registry_lookups(monkeypatch):
    tracer = type(global_tracer)()
    tracer_module = importlib.import_module("debugpy.server.tracing.tracer")
    python_thread = SimpleNamespace(is_debugpy_thread=True)
    looked_up = []

    def classify(filename):
        looked_up.append(filename)
        return False

    monkeypatch.setattr(
        tracer_module, "_registered_python_thread", lambda ident: python_thread
    )
    monkeypatch.setattr(tracer_module, "is_internal_python_filename", classify)
    monkeypatch.setattr(tracer, "_this_thread", lambda: looked_up.append("thread"))
    code = log.write.__code__

    assert tracer._trace_line(code, 1) is None
    assert looked_up == []

    python_thread.is_debugpy_thread = False
    assert tracer._trace_line(code, 1) is None
    assert looked_up == [code.co_filename, "thread"]


@pytest.mark.parametrize("guard", ["suspended", "finalizing", "hidden"])
def test_line_guards_skip_thread_and_filename_lookups(monkeypatch, guard):
    tracer = type(global_tracer)()
    tracer_module = importlib.import_module("debugpy.server.tracing.tracer")

    def unexpected_lookup(*args):
        pytest.fail("Skipped LINE events must not perform lookups")

    monkeypatch.setattr(
        tracer._engine,
        "is_current_thread_tracing_suspended",
        lambda: guard == "suspended",
    )
    monkeypatch.setattr(
        tracer, "sys", SimpleNamespace(is_finalizing=lambda: guard == "finalizing")
    )
    monkeypatch.setattr(
        tracer_module, "is_hidden_thread_event", lambda code: guard == "hidden"
    )
    monkeypatch.setattr(tracer_module, "_registered_python_thread", unexpected_lookup)
    monkeypatch.setattr(tracer_module, "is_internal_python_filename", unexpected_lookup)
    monkeypatch.setattr(tracer, "_this_thread", unexpected_lookup)
    monkeypatch.setattr(pycompat, "is_gil_enabled", unexpected_lookup)

    assert (
        tracer._trace_line(
            log.write.__code__, 1, activate_breakpoint_code=lambda _: None
        )
        is None
    )


@pytest.mark.parametrize(
    "work", ["breakpoint", "pause", "entry", "template", "reconnect"]
)
def test_free_threaded_line_skips_unrelated_frames_until_needed(
    monkeypatch, tmp_path, work
):
    tracer = type(global_tracer)()
    tracer_module = importlib.import_module("debugpy.server.tracing.tracer")
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: False)
    monkeypatch.setattr(server, "adapter", lambda: None)
    monkeypatch.setattr(Thread, "_all", {})
    monkeypatch.setattr(Thread, "_current", threading.local())
    thread = Thread.from_python_thread(None)
    assert thread is not None
    lookups = []

    def lookup_thread():
        lookups.append("thread")
        return Thread.from_python_thread(None)

    monkeypatch.setattr(tracer, "_this_thread", lookup_thread)
    monkeypatch.setattr(frameworks, "_active_framework", None)
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(
        breakpoints, "_on_breakpoints_changed", tracer._invalidate_code_info
    )
    path = tmp_path / "debugpy-workload.py"
    program = "def cold():\n    return -1\n\nvalue = 1\n"
    path.write_text(program, encoding="utf-8")
    source = Source(str(path))
    code = compile(program, source.path, "exec")
    Breakpoint(1, source, 2)
    tracer._trace_py_start(code, 0)

    def classify(filename, **kwargs):
        lookups.append(filename)
        return False

    monkeypatch.setattr(tracer_module, "is_internal_python_filename", classify)

    class FrameRequested(Exception):
        pass

    def currentframe():
        raise FrameRequested

    monkeypatch.setattr(
        tracer_module, "inspect", SimpleNamespace(currentframe=currentframe)
    )

    def trace_line():
        return tracer._trace_line(code, 4, activate_breakpoint_code=lambda code: None)

    assert trace_line() is None
    assert lookups == []

    events = []
    if work == "breakpoint":
        Breakpoint(2, source, 4)
        tracer._trace_py_start(code, 0)
    elif work == "pause":
        tracer._pause_requested = True
    elif work == "entry":
        monkeypatch.setitem(api._config, "stopOnEntry", True)
    elif work == "template":
        monkeypatch.setattr(
            frameworks,
            "_active_framework",
            SimpleNamespace(breakpoint_location=lambda *_: None),
        )
    else:
        channel = SimpleNamespace(
            send_event=lambda name, body: events.append((name, body))
        )
        monkeypatch.setattr(server, "adapter", lambda: SimpleNamespace(channel=channel))

    with pytest.raises(FrameRequested):
        trace_line()
    assert lookups[-2:] == [source.path, "thread"]
    if work == "reconnect":
        assert events == [
            (
                "thread",
                {"reason": "started", "threadId": thread.id, "name": thread.name},
            )
        ]
        lookups.clear()
        assert trace_line() is None
        assert lookups == []


def test_empty_drain_does_not_probe_tracing_lock(monkeypatch):
    def is_owned():
        raise AssertionError("An empty drain needs no tracing-lock probe")

    monkeypatch.setattr(_state, "_deferred", SimpleNamespace())
    monkeypatch.setattr(_state, "_cvar", SimpleNamespace(_is_owned=is_owned))
    with _state.drain_tracing_callbacks():
        with _state.drain_tracing_callbacks():
            pass
    with pytest.raises(ValueError, match="original error"):
        with _state.drain_tracing_callbacks():
            raise ValueError("original error")


def test_reentrant_drain_processes_work_added_by_callback(monkeypatch):
    monkeypatch.setattr(_state, "_deferred", SimpleNamespace())
    called = []

    def callback():
        called.append("first")
        with _state.drain_tracing_callbacks(), _state._cvar:
            assert _state.defer_until_unlocked(called.append, "second")
        assert called == ["first"]

    with _state.drain_tracing_callbacks():
        with _state._cvar:
            assert _state.defer_until_unlocked(callback)
            with _state.drain_tracing_callbacks():
                assert called == []
        assert called == []
    assert called == ["first", "second"]
    assert not _state._deferred.callbacks
    assert not _state._deferred.draining


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="Requires sys.monitoring")
def test_entry_fast_skip_preserves_gil_disable_and_non_gil_fast_exit(
    monkeypatch, tmp_path
):
    tracer = type(global_tracer)()
    path = tmp_path / "entry_target.py"
    path.write_text("x = 1\n", encoding="utf-8")
    code = compile("x = 1\n", str(path.resolve()), "exec")

    # On GIL-enabled builds, PY_THROW caching must not suppress DISABLE on
    # PY_START or PY_RESUME.
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: True)
    assert tracer._trace_py_throw(code, 0, ValueError()) is None
    assert id(code) in tracer._entry_skip[2]
    assert tracer._trace_py_start(code, 0) is tracer.DISABLE
    assert tracer._trace_py_resume(code, 0) is tracer.DISABLE

    # On free-threaded fallback (arm_code=None, GIL off), entry events never
    # return DISABLE and fast-skip repeat calls.
    tracer._invalidate_code_info()
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: False)
    assert tracer._trace_py_start(code, 0) is None
    assert id(code) in tracer._entry_skip[2]
    monkeypatch.setattr(
        tracer,
        "_skip_monitoring_event",
        lambda c: pytest.fail("Non-GIL fast exit should skip thread checks"),
    )
    assert tracer._trace_py_start(code, 0) is None
    assert tracer._trace_py_resume(code, 0) is None
    assert tracer._trace_py_throw(code, 0, ValueError()) is None


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="Requires sys.monitoring")
def test_entry_callbacks_ignore_cleared_globals_during_finalization(
    monkeypatch, tmp_path
):
    tracer = type(global_tracer)()
    tracer_module = importlib.import_module("debugpy.server.tracing.tracer")
    path = tmp_path / "finalizing_entry.py"
    path.write_text("x = 1\n", encoding="utf-8")
    code = compile("x = 1\n", str(path.resolve()), "exec")
    cached_code = compile("y = 2\n", str(path.resolve()), "exec")

    # Populate _entry_skip for one code object to exercise both hit and miss paths.
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: False)
    assert tracer._trace_py_start(cached_code, 0) is None
    assert id(cached_code) in tracer._entry_skip[2]

    trace_start, trace_resume, trace_throw = tracer._make_selective_entry_callbacks(
        lambda c, info: pytest.fail("Finalizing callback must not arm code")
    )
    monkeypatch.setattr(tracer, "sys", SimpleNamespace(is_finalizing=lambda: True))
    monkeypatch.setattr(pycompat, "is_gil_enabled", None)
    monkeypatch.setattr(tracer_module, "is_hidden_thread_event", None)

    for clear_pycompat_ref in (False, True):
        if clear_pycompat_ref:
            monkeypatch.setattr(tracer_module, "pycompat", None)
        for target in (code, cached_code):
            assert tracer._trace_py_start(target, 0) is None
            assert tracer._trace_py_resume(target, 0) is None
            assert tracer._trace_py_throw(target, 0, ValueError()) is None
            assert trace_start(target, 0) is None
            assert trace_resume(target, 0) is None
            assert trace_throw(target, 0, ValueError()) is None


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="Requires sys.monitoring")
def test_monitoring_callbacks_disable_or_fast_skip_internal_debugpy_code(
    monkeypatch, tmp_path
):
    from debugpy.server.tracing import frames

    tracer = type(global_tracer)()
    tracer_module = importlib.import_module("debugpy.server.tracing.tracer")
    internal_code = compile(
        "x = 1\ny = 2\n", str(Path(frames.__file__).resolve()), "exec"
    )
    repo_like_dir = tmp_path / "debugpy2"
    repo_like_dir.mkdir()
    user_path = repo_like_dir / "user_script.py"
    user_path.write_text("x = 1\n", encoding="utf-8")
    user_code = compile("x = 1\n", str(user_path.resolve()), "exec")

    assert tracer._is_debugpy_internal_code(internal_code) is True
    assert tracer._is_debugpy_internal_code(user_code) is False

    monkeypatch.setattr(
        tracer,
        "_monitoring_event_thread",
        lambda c: pytest.fail("Internal code should return before thread lookup"),
    )
    monkeypatch.setattr(
        tracer,
        "_skip_monitoring_event",
        lambda c: pytest.fail("Internal code should return before skip check"),
    )

    # Under GIL (arm_code=None), LINE / PY_START / PY_RESUME return DISABLE;
    # PY_THROW avoids _active_skip_codes so start/resume still disable cleanly.
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: True)
    assert tracer._trace_line(internal_code, 1) is tracer.DISABLE
    assert tracer._trace_line(internal_code, 1, allow_disable=False) is None
    assert tracer._trace_line(internal_code, 1, instruction=True) is None
    assert tracer._trace_py_throw(internal_code, 0, ValueError()) is None
    assert id(internal_code) not in tracer._active_skip_codes
    assert tracer._trace_py_start(internal_code, 0) is tracer.DISABLE
    assert tracer._trace_py_resume(internal_code, 0) is tracer.DISABLE

    monkeypatch.setattr(tracer._engine, "uses_stop_entry_lines", lambda: True)
    assert tracer._trace_py_start(internal_code, 0) is None
    assert tracer._trace_py_resume(internal_code, 0) is None
    monkeypatch.setattr(tracer._engine, "uses_stop_entry_lines", lambda: False)

    # Selective entry callbacks (Py_GIL_DISABLED _live_code_supported) never
    # return DISABLE even if the GIL is temporarily enabled.
    tracer._invalidate_code_info()
    selective_code = compile("s = 1\n", str(Path(frames.__file__).resolve()), "exec")
    trace_start, trace_resume, trace_throw = tracer._make_selective_entry_callbacks(
        lambda c, info: pytest.fail("Internal code must not arm")
    )
    assert trace_start(selective_code, 0) is None
    assert id(selective_code) in tracer._active_skip_codes
    assert trace_resume(selective_code, 0) is None
    assert trace_throw(selective_code, 0, ValueError()) is None

    # On free-threaded fallback (GIL disabled), callbacks never return DISABLE
    # and instead populate _active_skip_codes for entry events.
    tracer._invalidate_code_info()
    internal_code_ft = compile(
        "a = 1\nb = 2\n", str(Path(frames.__file__).resolve()), "exec"
    )
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: False)
    assert tracer._trace_line(internal_code_ft, 1) is None
    assert tracer._trace_py_start(internal_code_ft, 0) is None
    assert id(internal_code_ft) in tracer._active_skip_codes
    assert tracer._trace_py_resume(internal_code_ft, 0) is None
    assert tracer._trace_py_throw(internal_code_ft, 0, ValueError()) is None

    # Suspended-tracing and finalization guards must precede internal-code checks.
    tracer._invalidate_code_info()
    monkeypatch.setattr(
        tracer._engine, "is_current_thread_tracing_suspended", lambda: True
    )
    monkeypatch.setattr(
        pycompat, "is_gil_enabled", lambda: pytest.fail("Suspended must skip GIL check")
    )
    assert tracer._trace_line(internal_code, 1) is None
    assert tracer._trace_py_start(internal_code, 0) is None
    assert tracer._trace_py_resume(internal_code, 0) is None
    assert tracer._trace_py_throw(internal_code, 0, ValueError()) is None

    monkeypatch.setattr(
        tracer._engine, "is_current_thread_tracing_suspended", lambda: False
    )
    monkeypatch.setattr(tracer, "sys", SimpleNamespace(is_finalizing=lambda: True))
    monkeypatch.setattr(tracer_module, "pycompat", None)
    assert tracer._trace_line(internal_code, 1) is None
    assert tracer._trace_py_start(internal_code, 0) is None
    assert tracer._trace_py_resume(internal_code, 0) is None
    assert tracer._trace_py_throw(internal_code, 0, ValueError()) is None


@pytest.mark.parametrize("trace_debugpy", [False, True])
def test_settrace_skips_hidden_threads_and_suspended_callees(
    monkeypatch, trace_debugpy
):
    from debugpy.common import util
    from debugpy.common._real_threading import RealThread
    from debugpy.server.tracing.settrace_engine import SettraceEngine

    if trace_debugpy:
        monkeypatch.setenv("DEBUGPY_TRACE_DEBUGPY", "1")
    else:
        monkeypatch.delenv("DEBUGPY_TRACE_DEBUGPY", raising=False)

    tracer = type(global_tracer)()
    engine = SettraceEngine(tracer)
    tracer._engine = engine
    tracer._started = True
    observed = {}

    def hidden_installer():
        engine.install()
        observed["installer_trace"] = sys.gettrace() is not None
        engine.on_execution_state_changed()
        observed["after_state_change"] = sys.gettrace() is not None

        def spawned_hidden():
            observed["spawned_hidden_trace"] = sys.gettrace() is not None

        worker = RealThread(target=spawned_hidden, name="hidden-probe")
        util.hide_thread_from_debugger(worker)
        worker.start()
        worker.join(5)

    installer = RealThread(target=hidden_installer, name="hidden-installer")
    util.hide_thread_from_debugger(installer)
    try:
        installer.start()
        installer.join(5)
        assert observed == {
            "installer_trace": trace_debugpy,
            "after_state_change": trace_debugpy,
            "spawned_hidden_trace": trace_debugpy,
        }
        engine.shutdown()

        # On a traced user thread, suspend_current_thread_tracing must return None
        # on 'call' so callees entered while suspended do not fire line events.
        engine._handle_call = lambda frame: engine._trace_callback
        engine._handle_line = lambda frame: engine._trace_callback

        def user_runner():
            events = []
            orig_cb = engine._trace_callback

            def recording_cb(frame, event, arg, **kw):
                if frame.f_code.co_name == "suspended_callee":
                    events.append(event)
                res = orig_cb(frame, event, arg, **kw)
                return recording_cb if res == orig_cb else res

            def suspended_callee():
                total = 0
                for idx in range(5):
                    total += idx
                return total

            sys.settrace(recording_cb)
            try:
                previous = engine.suspend_current_thread_tracing()
                try:
                    events.clear()
                    observed["callee_sum"] = suspended_callee()
                    suspended_events = list(events)
                finally:
                    engine.resume_current_thread_tracing(previous)
                events.clear()
                suspended_callee()
                resumed_events = list(events)
            finally:
                sys.settrace(None)
            observed["callee_events"] = suspended_events
            observed["resumed_events"] = resumed_events

        user_thread = threading.Thread(
            target=user_runner, name="user-probe", daemon=True
        )
        user_thread.start()
        user_thread.join(5)
        assert observed["callee_sum"] == 10
        assert observed["callee_events"] == ["call"]
        assert "line" in observed["resumed_events"]
    finally:
        engine.shutdown()


def test_settrace_finalizing_guard_detaches_without_module_globals(monkeypatch):
    from debugpy.server.tracing import settrace_engine
    from debugpy.server.tracing.settrace_engine import SettraceEngine

    engine = SettraceEngine(None)

    monkeypatch.setattr(threading, "_active", None)
    assert settrace_engine._is_hidden_thread(12345) is False
    monkeypatch.undo()

    def unexpected_lookup(*args, **kwargs):
        pytest.fail("Finalizing settrace callback must not access module globals")

    monkeypatch.setattr(
        engine,
        "_sys",
        SimpleNamespace(
            is_finalizing=lambda: True,
            gettrace=sys.gettrace,
            settrace=sys.settrace,
        ),
    )
    monkeypatch.setattr(settrace_engine, "sys", None)
    monkeypatch.setattr(settrace_engine, "threading", None)
    monkeypatch.setattr(settrace_engine, "_is_hidden_thread", unexpected_lookup)
    monkeypatch.setattr(settrace_engine, "is_hidden_thread_event", unexpected_lookup)

    observed = {}

    def run_during_finalization():
        def finalize_callback():
            return 42

        sys.settrace(engine._trace_callback)
        try:
            observed["result"] = finalize_callback()
            observed["trace_after"] = sys.gettrace()
        finally:
            sys.settrace(None)

    worker = threading.Thread(target=run_during_finalization, daemon=True)
    worker.start()
    worker.join(5)
    assert observed == {"result": 42, "trace_after": None}


def test_settrace_worker_listen_shutdown_has_no_unraisable_stderr():
    import os
    from pathlib import Path
    import subprocess
    import debugpy

    package_parent = str(Path(debugpy.__file__).resolve().parent.parent)
    script = (
        "import _thread, sys, time\n"
        "done = _thread.allocate_lock()\n"
        "done.acquire()\n"
        "def attach_worker():\n"
        "    if sys.argv[1] not in sys.path:\n"
        "        sys.path.insert(0, sys.argv[1])\n"
        "    import debugpy\n"
        "    debugpy.listen(('127.0.0.1', 0))\n"
        "    done.release()\n"
        "_thread.start_new_thread(attach_worker, ())\n"
        "done.acquire()\n"
        "time.sleep(0.05)\n"
    )
    env = dict(os.environ)
    env["DEBUGPY_USE_SETTRACE"] = "1"
    result = subprocess.run(
        [sys.executable, "-Xfrozen_modules=off", "-c", script, package_parent],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
