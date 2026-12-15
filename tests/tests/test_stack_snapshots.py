# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import gc
import io
from pathlib import Path
import sys
import threading
from types import ModuleType, SimpleNamespace
import weakref

import pytest

from debugpy import server
from debugpy.common import log, messaging
from debugpy.server.adapters._inspection import _InspectionHandlers
from debugpy.server.debugger_properties import DEFAULT_DEBUGGER_PROPERTIES
from debugpy.server.eval import VariableContainer
from debugpy.server.modules import ModuleRegistry
from debugpy.server.source_mapping import SourceMapEntry, SourceMaps
from debugpy.server.sources import SourceRegistry
from debugpy.server.tracing import _cvar, frames, pycompat, tracer as global_tracer
from debugpy.server.tracing.frames import Source, StackFrame, Thread
from tests.tests._frames import fake_frame


@pytest.fixture
def snapshot_thread(monkeypatch, tmp_path):
    monkeypatch.setattr(Thread, "_all", {})
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(StackFrame, "_format_options", {})
    monkeypatch.setattr(VariableContainer, "_all", {})
    filename = str(tmp_path / "snapshot.py")
    text = "first = 1\nsecond = 20\n"
    python_frame = fake_frame(filename)
    python_frame.f_code = compile(text, filename, "exec")
    python_frame.f_lasti = 0

    def unexpected_position(*args):
        pytest.fail("Ordinary stack snapshots must not resolve instruction positions")

    monkeypatch.setattr(pycompat, "code_position", unexpected_position)
    snapshots = {123: python_frame}
    monkeypatch.setattr(
        frames,
        "sys",
        SimpleNamespace(
            _current_frames=lambda: snapshots,
            _is_gil_enabled=lambda: True,
        ),
    )
    thread = Thread(SimpleNamespace(ident=123, name="snapshot-thread"))
    return thread, python_frame, snapshots


def test_live_stack_refreshes_locations(snapshot_thread):
    thread, python_frame, _ = snapshot_thread
    (first,) = thread.get_stack_trace()
    first_state = first.__getstate__()
    assert (first_state["line"], first_state["column"]) == (1, 1)
    assert "endColumn" not in first_state

    python_frame.f_lineno = 2
    python_frame.f_lasti = 2
    (second,) = thread.get_stack_trace()
    second_state = second.__getstate__()
    assert second.id == first.id
    assert (second_state["line"], second_state["column"]) == (2, 1)
    assert "endColumn" not in second_state

    python_frame.f_lasti = 4
    (third,) = thread.get_stack_trace()
    third_state = third.__getstate__()
    assert (third_state["line"], third_state["column"]) == (2, 1)
    assert "endColumn" not in third_state
    assert thread.current_frame is None
    assert thread._cached_stack is None


def test_pattern_updates_refilter_cached_stacks_without_revoking_frame_handles(
    snapshot_thread, monkeypatch, tmp_path
):
    thread, python_frame, _ = snapshot_thread
    caller = fake_frame(str(tmp_path / "caller.py"))
    caller.f_code = compile("pass", caller.f_code.co_filename, "exec")
    python_frame.f_back = caller
    thread.current_frame = python_frame
    original = thread.get_stack_trace()
    assert len(original) == 2
    properties = DEFAULT_DEBUGGER_PROPERTIES.update({
        "dontTraceStartPatterns": [],
        "dontTraceEndPatterns": ["snapshot.py"],
    })
    monkeypatch.setattr(global_tracer, "_debugger_properties", properties)
    filtered = thread.get_stack_trace()
    assert [frame.id for frame in filtered] == [original[1].id]
    assert StackFrame.get(original[0].id) is original[0]
    monkeypatch.setattr(global_tracer, "_debugger_properties", DEFAULT_DEBUGGER_PROPERTIES)
    restored = thread.get_stack_trace()
    assert [frame.id for frame in restored] == [frame.id for frame in original]


def test_live_stack_refreshes_frame_chain(snapshot_thread):
    thread, python_frame, snapshots = snapshot_thread
    original = thread.get_stack_trace()
    caller = fake_frame(python_frame.f_code.co_filename, lineno=2)
    caller.f_code = python_frame.f_code
    caller.f_lasti = 2
    snapshots[123] = caller
    refreshed = thread.get_stack_trace()
    assert original[0].python_frame is None
    assert StackFrame.get(original[0].id) is None
    assert [frame.python_frame for frame in refreshed] == [caller]
    assert refreshed[0].__getstate__()["line"] == 2
    assert thread.current_frame is None


@pytest.mark.skipif(
    not hasattr(sys, "monitoring")
    or not getattr(sys, "_is_gil_enabled", lambda: True)(),
    reason="Requires sys.monitoring and GIL-enabled live stack inspection",
)
def test_live_stack_survives_monitoring_registry_context(snapshot_thread, monkeypatch):
    from debugpy.server.tracing import monitoring_engine

    thread, _, _ = snapshot_thread
    engine = monitoring_engine.MonitoringEngine(global_tracer)
    entered = threading.Event()
    release = threading.Event()
    completed = threading.Event()
    finish = threading.Event()
    failures = []

    class RegistryLock:
        def __enter__(self):
            entered.set()
            assert release.wait(10)
            return _cvar.__enter__()

        def __exit__(self, *args):
            return _cvar.__exit__(*args)

    monkeypatch.setattr(monitoring_engine, "_cvar", RegistryLock())

    def user_worker():
        try:
            with engine._locked_codes() as registry:
                registry[id(user_worker.__code__)] = user_worker.__code__
            completed.set()
            assert finish.wait(10)
        except BaseException as exc:
            failures.append(exc)
        finally:
            completed.set()

    worker = threading.Thread(
        target=user_worker, name="monitoring-stack-snapshot", daemon=True
    )
    thread.python_thread = worker
    generation = thread._stack_generation

    def sample():
        assert not _cvar._is_owned()
        assert entered.wait(10)
        sampled = sys._current_frames()
        ident = worker.ident
        assert ident is not None
        python_frame = sampled[ident]
        while python_frame is not None:
            if python_frame.f_code is user_worker.__code__:
                break
            python_frame = python_frame.f_back
        assert python_frame is not None
        # Finish the registry context before the retained frame chain is copied.
        release.set()
        assert completed.wait(10)
        assert not failures
        assert worker.is_alive()
        assert thread._stack_generation is generation
        return sampled

    monkeypatch.setattr(frames.sys, "_current_frames", sample)
    worker.start()
    try:
        stack = thread.get_stack_trace()
        assert user_worker.__code__ in [frame.python_frame.f_code for frame in stack]
        assert thread.current_frame is None
        assert thread._cached_stack is None
        assert thread._stack_generation is generation
    finally:
        release.set()
        finish.set()
        worker.join(10)
        assert not worker.is_alive()
        assert not failures


@pytest.mark.parametrize("gil_enabled", [False, True])
def test_suspended_stack_stays_cached(snapshot_thread, monkeypatch, gil_enabled):
    thread, python_frame, snapshots = snapshot_thread
    monkeypatch.setattr(frames.sys, "_is_gil_enabled", lambda: gil_enabled)
    snapshots.clear()
    thread.current_frame = python_frame
    original = thread.get_stack_trace()
    original_state = original[0].__getstate__()
    python_frame.f_lineno = 2
    python_frame.f_lasti = 2
    assert thread.get_stack_trace() is original
    assert original[0].__getstate__() == original_state
    assert thread.current_frame is python_frame

    thread.current_frame = python_frame
    refreshed = thread.get_stack_trace()
    assert refreshed is not original
    assert refreshed[0].__getstate__()["line"] == 2


def test_live_stack_requires_gil(snapshot_thread, monkeypatch):
    thread, _, _ = snapshot_thread
    monkeypatch.setattr(frames.sys, "_is_gil_enabled", lambda: False)

    def unsafe_snapshot():
        pytest.fail("Must not inspect running threads without the GIL")

    monkeypatch.setattr(frames.sys, "_current_frames", unsafe_snapshot)
    with pytest.raises(ValueError, match="Thread is not suspended"):
        thread.get_stack_trace()
    assert thread.current_frame is None
    assert thread._cached_stack is None


@pytest.mark.parametrize("stage", ["gil-check", "sampling"])
def test_live_stack_retries_handoff_before_capture(snapshot_thread, monkeypatch, stage):
    thread, python_frame, _ = snapshot_thread

    def handed_off():
        assert not _cvar._is_owned()
        thread.current_frame = python_frame
        return False if stage == "gil-check" else {}

    monkeypatch.setattr(
        frames.sys,
        "_is_gil_enabled" if stage == "gil-check" else "_current_frames",
        handed_off,
    )
    (frame,) = thread.get_stack_trace()
    assert thread.current_frame is python_frame
    assert frame.python_frame is python_frame
    assert not frame._live_snapshot
    assert thread.get_stack_trace() is thread._cached_stack


def test_failed_live_stack_clears_snapshot(snapshot_thread, monkeypatch):
    thread, python_frame, _ = snapshot_thread

    def fail_stack(captured, **kwargs):
        raise RuntimeError("stack collection failed")

    with monkeypatch.context() as patch:
        patch.setattr(thread, "_generate_stack_trace", fail_stack)
        with pytest.raises(RuntimeError, match="stack collection failed"):
            thread.get_stack_trace()
    assert thread.current_frame is None
    assert thread._cached_stack is None
    assert thread.get_stack_trace()[0].python_frame is python_frame


def test_live_stack_preserves_remaining_frames_and_other_threads(snapshot_thread):
    thread, python_frame, snapshots = snapshot_thread
    caller = fake_frame(python_frame.f_code.co_filename)
    caller.f_code = python_frame.f_code
    caller.f_lasti = 0
    python_frame.f_back = caller
    top, outer = thread.get_stack_trace()
    top_scopes = [scope.id for scope in top.scopes()]
    outer_scopes = [scope.id for scope in outer.scopes()]
    other_thread = Thread(SimpleNamespace(ident=456, name="other-thread"))
    other = StackFrame.from_python_frame(other_thread, python_frame)
    other_scopes = [scope.id for scope in other.scopes()]

    snapshots[123] = caller
    (remaining,) = thread.get_stack_trace()
    assert remaining is outer
    assert [scope.id for scope in remaining.scopes()] == outer_scopes
    assert StackFrame.get(top.id) is None
    assert top.python_frame is None
    assert top._scopes is None
    assert all(VariableContainer.get(scope_id) is None for scope_id in top_scopes)
    assert StackFrame.get(other.id) is other
    assert all(
        VariableContainer.get(scope_id) is not None
        for scope_id in outer_scopes + other_scopes
    )


def test_live_snapshots_release_superseded_locals(snapshot_thread):
    thread, python_frame, snapshots = snapshot_thread
    references = []
    old_wrappers = []

    def sample():
        payload = ModuleType("payload")
        references.append(weakref.ref(payload))
        frame = fake_frame(
            python_frame.f_code.co_filename, f_locals={"payload": payload}
        )
        frame.f_code = python_frame.f_code
        frame.f_lasti = 0
        snapshots[123] = frame
        (wrapper,) = thread.get_stack_trace()
        wrapper.scopes()
        old_wrappers.append(wrapper)

    for _ in range(20):
        sample()
        gc.collect()
        assert sum(reference() is not None for reference in references) == 1
        assert len(StackFrame._all) == 1
        assert len(VariableContainer._all) == 2

    snapshots.clear()
    with pytest.raises(ValueError, match="Thread is not suspended"):
        thread.get_stack_trace()
    gc.collect()
    assert all(reference() is None for reference in references)
    assert not StackFrame._all
    assert not VariableContainer._all


@pytest.mark.parametrize("refresh", [False, True])
def test_live_retirement_releases_values_outside_tracing_lock(snapshot_thread, refresh):
    thread, python_frame, snapshots = snapshot_thread
    (previous,) = thread.get_stack_trace()
    finalized = []

    class Payload:
        def __del__(self):
            finalized.append(_cvar._is_owned())

    container = VariableContainer(previous)
    container.value = Payload()
    del container
    if refresh:
        replacement = fake_frame(python_frame.f_code.co_filename)
        replacement.f_code = python_frame.f_code
        replacement.f_lasti = 0
        snapshots[123] = replacement
        thread.get_stack_trace()
    else:
        snapshots.clear()
        with pytest.raises(ValueError, match="Thread is not suspended"):
            thread.get_stack_trace()
    gc.collect()
    assert previous.python_frame is None
    assert finalized == [False]


def test_failed_live_stack_retires_partial_and_previous_frames(
    snapshot_thread, monkeypatch
):
    thread, python_frame, _ = snapshot_thread
    (previous,) = thread.get_stack_trace()
    previous.scopes()
    partial = []

    def fail_stack(captured, **kwargs):
        partial.extend(captured)
        yield from captured
        raise RuntimeError("stack collection failed")

    monkeypatch.setattr(thread, "_generate_stack_trace", fail_stack)
    with pytest.raises(RuntimeError, match="stack collection failed"):
        thread.get_stack_trace()
    assert thread.current_frame is None
    assert thread._cached_stack is None
    assert not StackFrame._all
    assert not VariableContainer._all
    assert previous.python_frame is None
    assert partial[0].python_frame is python_frame
    assert partial[0].frame is None


@pytest.mark.parametrize("snapshot_first", [False, True])
def test_live_snapshots_do_not_share_active_tracer_wrappers(
    snapshot_thread, snapshot_first
):
    thread, python_frame, snapshots = snapshot_thread
    if snapshot_first:
        (snapshot,) = thread.get_stack_trace()
    active = StackFrame.from_python_frame(thread, python_frame)
    active_scopes = [scope.id for scope in active.scopes()]
    if not snapshot_first:
        (snapshot,) = thread.get_stack_trace()
    assert snapshot is not active

    snapshots.clear()
    with pytest.raises(ValueError, match="Thread is not suspended"):
        thread.get_stack_trace()
    assert snapshot.python_frame is None
    assert StackFrame.get(active.id) is active
    assert active.python_frame is python_frame
    assert all(VariableContainer.get(scope_id) is not None for scope_id in active_scopes)
    StackFrame.invalidate(thread)
    assert active.python_frame is None
    assert not StackFrame._all
    assert not VariableContainer._all


def test_live_cleanup_preserves_wrappers_published_during_collection(
    snapshot_thread, monkeypatch
):
    from debugpy.server.tracing.frames import SyntheticStackFrame

    thread, python_frame, _ = snapshot_thread
    generate = thread._generate_stack_trace
    published = []

    def collect(captured, **kwargs):
        yield from generate(captured, **kwargs)
        published.append(StackFrame.from_python_frame(thread, python_frame))
        published.append(SyntheticStackFrame(thread, "template.html", 1, "render"))

    monkeypatch.setattr(thread, "_generate_stack_trace", collect)
    thread.get_stack_trace()
    active, synthetic = published
    assert StackFrame.get(active.id) is active
    assert active.python_frame is python_frame
    assert StackFrame.get(synthetic.id) is synthetic


@pytest.fixture
def stack_handler(monkeypatch):
    stream = messaging.JsonIOStream(io.BytesIO(), io.BytesIO(), "snapshot-test")
    channel = messaging.JsonMessageChannel(stream)
    handler = _InspectionHandlers()
    handler._tracer = global_tracer
    handler.channel = channel
    handler._modules = ModuleRegistry()
    handler._reported_modules = set()
    handler._sources = None
    handler._source_maps = None
    handler._source_paths = None
    monkeypatch.setattr(server, "adapter", lambda: handler)
    try:
        yield handler
    finally:
        channel.close()


def test_stack_request_reuses_source_lookups_without_reusing_mapped_lines(
    snapshot_thread, stack_handler, monkeypatch, tmp_path
):
    thread, top, _ = snapshot_thread
    runtime = tmp_path / "snapshot.py"
    editor = tmp_path / "original.py"
    helper = tmp_path / "helper.py"
    for path in (runtime, editor, helper):
        path.write_text("value = 1\n", encoding="utf-8")

    def caller(path, line, back=None):
        filename = str(path)
        frame = fake_frame(filename, lineno=line, f_back=back)
        frame.f_code = compile("pass", filename, "exec")
        return frame

    top.f_back = caller(helper, 1, caller(runtime, 2, caller(runtime, 3)))
    thread.current_frame = top
    registry = stack_handler._sources = SourceRegistry()
    maps = stack_handler._source_maps = SourceMaps()
    runtime_source = Source(str(runtime))
    maps.replace(
        Source(str(editor)),
        [SourceMapEntry(10, 10, runtime_source, 1), SourceMapEntry(20, 20, runtime_source, 2)],
    )
    properties = DEFAULT_DEBUGGER_PROPERTIES.update({"dontTraceEndPatterns": ["hidden.py"]})
    monkeypatch.setattr(global_tracer, "_debugger_properties", properties)
    map_to_client = Source.map_to_client
    observe = registry._observe
    observations = []
    mapped_runtime = []
    events = []

    def map_location(source, line):
        assert not _cvar._is_owned()
        if source.runtime_path == str(runtime):
            mapped_runtime.append(source)
        return map_to_client(source, line)

    def observe_source(source, *, observed: bool):
        assert not _cvar._is_owned()
        if observed:
            observations.append(source.path)
        return observe(source, observed=observed)

    monkeypatch.setattr(Source, "map_to_client", map_location)
    monkeypatch.setattr(registry, "_observe", observe_source)
    monkeypatch.setattr(
        stack_handler.channel, "send_event", lambda name, body: events.append((name, body))
    )
    request = messaging.Request(
        stack_handler.channel,
        1,
        "stackTrace",
        messaging.MessageDict(None, {"threadId": thread.id}),
    )
    result = stack_handler.stackTrace_request(request)
    stack_frames = result["stackFrames"]
    assert result["totalFrames"] == 4
    editor_path, helper_path, runtime_path = (str(path.resolve()) for path in (editor, helper, runtime))
    assert [(frame["source"]["path"], frame["line"]) for frame in stack_frames] == [
        (editor_path, 10), (helper_path, 1), (editor_path, 20), (runtime_path, 3)
    ]
    assert len(mapped_runtime) == 3
    assert all(source is mapped_runtime[0] for source in mapped_runtime)
    expected_sources = [editor_path, helper_path, runtime_path]
    assert observations == expected_sources
    assert events == [
        ("loadedSource", {"reason": "new", "source": {"path": path}})
        for path in expected_sources
    ]

    editor.write_text("# updated original source\n", encoding="utf-8")
    observations.clear()
    events.clear()
    assert stack_handler.stackTrace_request(request) == result
    assert observations == expected_sources
    assert events == [("loadedSource", {"reason": "changed", "source": {"path": editor_path}})]


@pytest.fixture
def stack_handoff(stack_handler, monkeypatch):
    if not getattr(sys, "_is_gil_enabled", lambda: True)():
        pytest.skip("Running-thread sampling requires the GIL")
    monkeypatch.setattr(Thread, "_all", {})
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(VariableContainer, "_all", {})
    tracer = type(global_tracer)()
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    owner = Thread(threading.current_thread())
    tracer._begin_stop(owner, "pause", python_frame=sys._getframe())
    release = threading.Event()
    ready = threading.Event()
    parked = threading.Event()
    failures = []
    state = SimpleNamespace(handler=stack_handler, handed_off=False)

    def suspended():
        try:
            state.python_frame = sys._getframe()
            ready.set()
            assert release.wait(10)
            tracer._suspend_this_thread(state.python_frame)
        except BaseException as exc:
            failures.append(exc)
            parked.set()

    worker = threading.Thread(target=suspended, name="snapshot-handoff", daemon=True)
    thread = Thread(worker)
    state.thread = thread
    monkeypatch.setattr(tracer, "_this_thread", lambda: thread)
    wait = _cvar.wait

    def observed_wait(timeout=None):
        if threading.get_ident() == worker.ident:
            parked.set()
        return wait(timeout)

    monkeypatch.setattr(_cvar, "wait", observed_wait)

    def handoff():
        assert not _cvar._is_owned()
        assert not state.handed_off
        state.handed_off = True
        release.set()
        assert parked.wait(10)
        with _cvar:
            assert not failures
            assert thread.current_frame is state.python_frame
            assert tracer._suspended_thread_tokens[thread] is tracer._active_stop_token

    state.handoff = handoff
    worker.start()
    try:
        assert ready.wait(10)
        assert not failures
        yield state
    finally:
        release.set()
        tracer.resume()
        worker.join(10)
        assert not worker.is_alive()
        assert not failures


@pytest.mark.parametrize("stage", ["collection", "after-collection", "serialization"])
def test_stack_request_survives_real_suspension(stack_handoff, monkeypatch, stage):
    state = stack_handoff
    thread = state.thread
    previous = thread.get_stack_trace()[0]
    scope_ids = [scope.id for scope in previous.scopes()]
    thread.step_in_targets[123] = (previous, object())
    generate = thread._generate_stack_trace
    info = log.info
    map_to_client = Source.map_to_client
    for_frame = state.handler._modules.for_frame

    def collect(*args, **kwargs):
        yield from generate(*args, **kwargs)
        if stage == "collection" and not state.handed_off:
            state.handoff()

    def report(message, *args, **kwargs):
        if (
            stage == "after-collection"
            and message.startswith("stackTrace info ")
            and not state.handed_off
        ):
            state.handoff()
        return info(message, *args, **kwargs)

    def source_location(source, line):
        assert not _cvar._is_owned()
        if stage == "serialization" and not state.handed_off:
            state.handoff()
        return map_to_client(source, line)

    def module_for_frame(python_frame):
        assert not _cvar._is_owned()
        assert python_frame is not None
        return for_frame(python_frame)

    monkeypatch.setattr(thread, "_generate_stack_trace", collect)
    monkeypatch.setattr(log, "info", report)
    monkeypatch.setattr(Source, "map_to_client", source_location)
    monkeypatch.setattr(state.handler._modules, "for_frame", module_for_frame)
    request = messaging.Request(
        state.handler.channel,
        1,
        "stackTrace",
        messaging.MessageDict(
            None,
            {"threadId": thread.id, "levels": 1, "format": {"module": True, "line": True}},
        ),
    )
    result = state.handler.stackTrace_request(request)
    assert state.handed_off
    assert thread.current_frame is state.python_frame
    (frame_data,) = result["stackFrames"]
    assert frame_data["line"] == state.python_frame.f_lineno
    assert frame_data["name"] == f"{__name__}.suspended: {frame_data['line']}"
    assert frame_data["source"] == Source(
        state.python_frame.f_code.co_filename
    ).__getstate__()
    assert frame_data["moduleId"] == for_frame(state.python_frame)["id"]
    frame = StackFrame.get(frame_data["id"])
    assert frame.python_frame is state.python_frame
    assert not frame._live_snapshot
    assert thread.get_stack_trace() is thread._cached_stack
    assert previous.python_frame is None
    assert StackFrame.get(previous.id) is None
    assert all(VariableContainer.get(scope_id) is None for scope_id in scope_ids)
    assert not thread.step_in_targets


def test_retired_cached_snapshot_keeps_display_data(snapshot_thread, stack_handler):
    thread, python_frame, _ = snapshot_thread
    thread.current_frame = python_frame
    (frame,) = thread.get_stack_trace()
    snapshot = thread.snapshot_stack_trace()
    StackFrame.invalidate(thread)
    python_frame.f_lineno = 2
    state = snapshot.frames[0].to_dap({"line": True})
    assert state["line"] == 1
    assert state["name"] == "<module>: 1"
    assert state["source"].path == Source(python_frame.f_code.co_filename).path
    assert snapshot.publish() is None
    assert frame.python_frame is None
    assert not StackFrame._all
    assert thread._cached_stack is None


def test_stack_request_bounds_state_change_retries(
    snapshot_thread, stack_handler, monkeypatch
):
    thread, python_frame, _ = snapshot_thread
    previous = thread.get_stack_trace()[0]
    previous.scopes()
    map_to_client = Source.map_to_client
    calls = []

    def retire(source, line):
        assert not _cvar._is_owned()
        calls.append(source)
        StackFrame.invalidate(thread)
        thread.current_frame = python_frame
        return map_to_client(source, line)

    monkeypatch.setattr(Source, "map_to_client", retire)
    request = messaging.Request(
        stack_handler.channel,
        1,
        "stackTrace",
        messaging.MessageDict(None, {"threadId": thread.id}),
    )
    with pytest.raises(messaging.MessageHandlingError, match="changed state"):
        stack_handler.stackTrace_request(request)
    assert len(calls) == 2
    assert calls[0] is not calls[1]
    assert thread.current_frame is python_frame
    assert thread._cached_stack is None
    assert previous.python_frame is None
    assert not StackFrame._all
    assert not VariableContainer._all


def test_stack_trace_deduplicates_module_and_classification_lookups(
    stack_handler, monkeypatch, tmp_path
):
    from debugpy.server.tracing import frames as frames_module

    source_file = tmp_path / "recursive_mod.py"
    source_file.write_text(
        "import sys\n"
        "def rec(n):\n"
        "    if n > 0:\n"
        "        return rec(n - 1)\n"
        "    return sys._getframe()\n",
        encoding="utf-8",
    )
    ns = {"__name__": "__dedup_test_mod__", "__file__": str(source_file)}
    exec(compile(source_file.read_text(encoding="utf-8"), str(source_file), "exec"), ns)
    leaf_frame = ns["rec"](10)

    thread = Thread(threading.current_thread())
    thread.current_frame = leaf_frame
    monkeypatch.setattr(Thread, "_all", {thread.id: thread})

    module_calls = 0
    orig_for_frame = stack_handler._modules.for_frame

    def counting_for_frame(python_frame):
        nonlocal module_calls
        if python_frame.f_globals is ns:
            module_calls += 1
        return orig_for_frame(python_frame)

    lib_calls = 0
    orig_is_lib = frames_module.is_library_frame

    def counting_is_lib(python_frame):
        nonlocal lib_calls
        if python_frame.f_code.co_filename == str(source_file):
            lib_calls += 1
        return orig_is_lib(python_frame)

    monkeypatch.setattr(stack_handler._modules, "for_frame", counting_for_frame)
    monkeypatch.setattr(frames_module, "is_library_frame", counting_is_lib)

    request = messaging.Request(
        stack_handler.channel,
        1,
        "stackTrace",
        messaging.MessageDict(None, {"threadId": thread.id}),
    )
    result = stack_handler.stackTrace_request(request)
    rec_frames = [f for f in result["stackFrames"] if f["name"] == "rec"]
    assert len(rec_frames) == 11
    assert module_calls == 1
    assert lib_calls == 1


def test_stack_frame_and_variable_indices_survive_monkeypatch_and_discard(monkeypatch):
    from debugpy.server.tracing.frames import SyntheticStackFrame

    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(VariableContainer, "_all", {})

    def make_py_frame(val):
        return sys._getframe()

    py_frame_a = make_py_frame(1)
    py_frame_b = make_py_frame(2)
    t1 = SimpleNamespace(
        id=1, return_values={}, step_in_targets={},
        _stack_generation=object(), _cached_stack=None,
    )
    t2 = SimpleNamespace(
        id=2, return_values={}, step_in_targets={},
        _stack_generation=object(), _cached_stack=None,
    )

    fa = StackFrame.from_python_frame(t1, py_frame_a, line=10)
    assert StackFrame.from_python_frame(t1, py_frame_a, line=12) is fa
    assert fa.line == 12
    fb = StackFrame.from_python_frame(t2, py_frame_b, line=20)
    synth = SyntheticStackFrame(t1, "tpl.html", 5, "render")

    va = VariableContainer(fa)
    vb = VariableContainer(fb)

    assert StackFrame.discard(synth) is True
    assert StackFrame.get(synth.id) is None
    assert StackFrame.discard(synth) is False

    retired = StackFrame.invalidate(t1)
    assert fa in retired and va in retired
    assert StackFrame.get(fa.id) is None
    assert VariableContainer.get(va.id) is None
    assert StackFrame.get(fb.id) is fb
    assert VariableContainer.get(vb.id) is vb

    # Replacing _all directly via monkeypatch must rebuild indices cleanly.
    monkeypatch.setattr(StackFrame, "_all", {fb.id: fb})
    monkeypatch.setattr(VariableContainer, "_all", {vb.id: vb})
    assert StackFrame.from_python_frame(t2, py_frame_b, line=25) is fb
    retired_t2 = StackFrame.invalidate(t2)
    assert fb in retired_t2 and vb in retired_t2
    assert not StackFrame._all
    assert not VariableContainer._all


@pytest.mark.skipif(sys.version_info < (3, 14), reason="Requires PEP 649 __annotate__")
@pytest.mark.parametrize("with_module_rule", [False, True])
def test_annotate_frame_does_not_poison_per_filename_library_cache(
    stack_handler, monkeypatch, tmp_path, with_module_rule
):
    from debugpy.server import api, filtering

    source_file = tmp_path / "annotated_mod.py"
    source_file.write_text(
        "import sys\n"
        "def inner():\n"
        "    return sys._getframe()\n"
        "def helper():\n"
        "    return inner()\n"
        "def target(x: helper()):\n"
        "    return x\n"
        "def caller():\n"
        "    return target.__annotate__(1)\n",
        encoding="utf-8",
    )
    ns = {"__name__": "__annotate_cache_test__", "__file__": str(source_file)}
    exec(compile(source_file.read_text(encoding="utf-8"), str(source_file), "exec"), ns)
    inner_frame = ns["caller"]()["x"]
    helper_frame = inner_frame.f_back

    rules = [{"module": "unrelated_pkg", "include": False}] if with_module_rule else []
    ff = filtering.FilesFiltering()
    ff.set_exclude_filters(rules)
    monkeypatch.setattr(filtering, "_files_filtering", ff)
    monkeypatch.setitem(api._config, "justMyCode", True)

    thread = Thread(threading.current_thread())
    monkeypatch.setattr(Thread, "_all", {thread.id: thread})

    # Case 1: helper (top, force_include) -> __annotate__ -> caller.
    # __annotate__ is classified first on an empty cache and must not poison caller.
    thread.current_frame = helper_frame
    req = messaging.Request(
        stack_handler.channel,
        1,
        "stackTrace",
        messaging.MessageDict(None, {"threadId": thread.id}),
    )
    jmc_frames = [
        f
        for f in stack_handler.stackTrace_request(req)["stackFrames"]
        if Path(f["source"]["path"]) == source_file
    ]
    assert [f["name"] for f in jmc_frames] == ["helper", "caller"]
    assert all(f.get("presentationHint") is None for f in jmc_frames)
    assert thread._cached_library_by_filename.get(str(source_file)) is False

    # Case 2: inner (top) -> helper -> __annotate__ -> caller.
    # helper populates library_by_filename[source_file]=False before __annotate__,
    # and __annotate__ must still be excluded under justMyCode=True.
    thread.current_frame = inner_frame
    jmc_frames_2 = [
        f
        for f in stack_handler.stackTrace_request(req)["stackFrames"]
        if Path(f["source"]["path"]) == source_file
    ]
    assert [f["name"] for f in jmc_frames_2] == ["inner", "helper", "caller"]

    # Case 3: under justMyCode=False, helper populates library_by_filename=False
    # in to_dap first, yet __annotate__ must still receive presentationHint="subtle".
    StackFrame.invalidate(thread)
    monkeypatch.setitem(api._config, "justMyCode", False)
    no_jmc_frames = [
        f
        for f in stack_handler.stackTrace_request(req)["stackFrames"]
        if Path(f["source"]["path"]) == source_file
    ]
    assert [f["name"] for f in no_jmc_frames] == [
        "inner",
        "helper",
        "__annotate__",
        "caller",
    ]
    assert [f.get("presentationHint") for f in no_jmc_frames] == [
        None,
        None,
        "subtle",
        None,
    ]
    assert thread._cached_library_by_filename.get(str(source_file)) is False


def test_paged_stack_request_lazily_materializes_handles_and_caches_snapshots(
    snapshot_thread, stack_handler, monkeypatch, tmp_path
):
    thread, _, _ = snapshot_thread
    main_file = tmp_path / "deep.py"
    extra_file = tmp_path / "excluded_candidate.py"
    off_stack_file = tmp_path / "off_stack.py"
    for path in (main_file, extra_file, off_stack_file):
        path.write_text("x = 1\n", encoding="utf-8")

    shared_code = compile("x = 1\n", str(main_file), "exec")
    chain = None
    for lineno in range(4, 0, -1):
        frame = fake_frame(str(main_file), lineno=lineno, f_back=chain)
        frame.f_code = shared_code
        chain = frame
    extra_frame = fake_frame(str(extra_file), lineno=1, f_back=chain)
    extra_frame.f_code = compile("x = 1\n", str(extra_file), "exec")
    leaf_frame = fake_frame(str(main_file), lineno=5, f_back=extra_frame)
    leaf_frame.f_code = shared_code
    thread.current_frame = leaf_frame

    registry = stack_handler._sources = SourceRegistry()
    registry._observe(Source(str(off_stack_file)), observed=True)
    refresh_calls = 0
    orig_refresh = registry.refresh

    def counting_refresh(*args, **kwargs):
        nonlocal refresh_calls
        refresh_calls += 1
        return orig_refresh(*args, **kwargs)

    capture_calls = 0
    orig_capture = thread._capture_stack_trace

    def counting_capture(*args, **kwargs):
        nonlocal capture_calls
        capture_calls += 1
        return orig_capture(*args, **kwargs)

    monkeypatch.setattr(registry, "refresh", counting_refresh)
    monkeypatch.setattr(thread, "_capture_stack_trace", counting_capture)
    monkeypatch.setattr(stack_handler.channel, "send_event", lambda *_: None)

    page1 = stack_handler.stackTrace_request(
        messaging.Request(
            stack_handler.channel,
            1,
            "stackTrace",
            messaging.MessageDict(
                None, {"threadId": thread.id, "startFrame": 0, "levels": 2}
            ),
        )
    )
    assert page1["totalFrames"] == 6
    assert len(page1["stackFrames"]) == 2
    assert len(StackFrame._all) == 2
    assert thread._cached_stack is None
    assert thread._cached_stack_snapshots is not None
    assert capture_calls == 1
    assert refresh_calls == 0

    page1_ids = [f["id"] for f in page1["stackFrames"]]
    page2 = stack_handler.stackTrace_request(
        messaging.Request(
            stack_handler.channel,
            2,
            "stackTrace",
            messaging.MessageDict(
                None, {"threadId": thread.id, "startFrame": 2, "levels": 2}
            ),
        )
    )
    assert page2["totalFrames"] == 6
    assert len(page2["stackFrames"]) == 2
    assert capture_calls == 1
    assert len(StackFrame._all) == 4
    assert refresh_calls == 0

    # Re-requesting page 1 reuses the already-materialized handles.
    page1_again = stack_handler.stackTrace_request(
        messaging.Request(
            stack_handler.channel,
            3,
            "stackTrace",
            messaging.MessageDict(
                None, {"threadId": thread.id, "startFrame": 0, "levels": 2}
            ),
        )
    )
    assert [f["id"] for f in page1_again["stackFrames"]] == page1_ids
    assert capture_calls == 1

    # Unpaged stackTrace materializes remaining handles and refreshes sources.
    full = stack_handler.stackTrace_request(
        messaging.Request(
            stack_handler.channel,
            4,
            "stackTrace",
            messaging.MessageDict(None, {"threadId": thread.id}),
        )
    )
    assert full["totalFrames"] == 6
    assert len(StackFrame._all) == 6
    assert thread._cached_stack is not None
    assert refresh_calls == 1

    # Updating trace patterns mid-pause refilters without revoking existing handles,
    # and a partial slice clears stale _cached_stack.
    properties = DEFAULT_DEBUGGER_PROPERTIES.update(
        {
            "dontTraceStartPatterns": [],
            "dontTraceEndPatterns": [extra_file.name],
        }
    )
    monkeypatch.setattr(global_tracer, "_debugger_properties", properties)
    refiltered = stack_handler.stackTrace_request(
        messaging.Request(
            stack_handler.channel,
            5,
            "stackTrace",
            messaging.MessageDict(
                None, {"threadId": thread.id, "startFrame": 0, "levels": 1}
            ),
        )
    )
    assert refiltered["totalFrames"] == 5
    assert refiltered["stackFrames"][0]["id"] == page1_ids[0]
    assert StackFrame.get(page1_ids[1]) is not None
    assert thread._cached_stack is None
    assert capture_calls == 2

    StackFrame.invalidate(thread)
    assert not StackFrame._all
    assert thread._cached_stack is None
    assert thread._cached_stack_snapshots is None


def test_narrower_live_stack_page_preserves_handles_still_on_live_stack(
    snapshot_thread, stack_handler, monkeypatch, tmp_path
):
    thread, _, snapshots = snapshot_thread
    monkeypatch.setattr(stack_handler.channel, "send_event", lambda *_: None)
    path = tmp_path / "live_paged.py"
    path.write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    code = compile("a = 1\nb = 2\nc = 3\n", str(path), "exec")

    bottom = fake_frame(str(path), lineno=3)
    bottom.f_code = code
    middle = fake_frame(str(path), lineno=2, f_back=bottom)
    middle.f_code = code
    top = fake_frame(str(path), lineno=1, f_back=middle)
    top.f_code = code
    snapshots[123] = top

    wide = stack_handler.stackTrace_request(
        messaging.Request(
            stack_handler.channel,
            1,
            "stackTrace",
            messaging.MessageDict(
                None, {"threadId": thread.id, "startFrame": 0, "levels": 2}
            ),
        )
    )
    assert wide["totalFrames"] == 3
    top_id, mid_id = [f["id"] for f in wide["stackFrames"]]
    mid_frame = StackFrame.get(mid_id)
    mid_scope_ids = [scope.id for scope in mid_frame.scopes()]
    assert len(StackFrame._all) == 2

    # A narrower page while middle is still live must not invalidate middle.
    narrow = stack_handler.stackTrace_request(
        messaging.Request(
            stack_handler.channel,
            2,
            "stackTrace",
            messaging.MessageDict(
                None, {"threadId": thread.id, "startFrame": 0, "levels": 1}
            ),
        )
    )
    assert [f["id"] for f in narrow["stackFrames"]] == [top_id]
    assert StackFrame.get(mid_id) is mid_frame
    assert all(VariableContainer.get(sid) is not None for sid in mid_scope_ids)

    # Once top and middle unwind off the live stack, both are retired.
    snapshots[123] = bottom
    after_unwind = stack_handler.stackTrace_request(
        messaging.Request(
            stack_handler.channel,
            3,
            "stackTrace",
            messaging.MessageDict(
                None, {"threadId": thread.id, "startFrame": 0, "levels": 1}
            ),
        )
    )
    (bottom_id,) = [f["id"] for f in after_unwind["stackFrames"]]
    assert bottom_id not in (top_id, mid_id)
    assert StackFrame.get(top_id) is None
    assert StackFrame.get(mid_id) is None
    assert all(VariableContainer.get(sid) is None for sid in mid_scope_ids)
