# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import gc
import os
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
import weakref

import pytest

import debugpy
from debugpy import server
from debugpy.common import _real_threading, log
from debugpy.common import messaging
from debugpy.common.messaging import NoMoreMessages
from debugpy.server.adapters._execution import _ExecutionControlHandlers
from debugpy.server.adapters._inspection import _InspectionHandlers
from debugpy.server import eval as evaluation
from debugpy.server.inspect import ValueFormat
from debugpy.server.tracing import (
    Breakpoint,
    StackFrame,
    StepIn,
    Thread,
    _cvar,
    tracer as global_tracer,
)
from debugpy.server.tracing.data_breakpoints import DataBreakpoint
from debugpy.server.tracing.frames import (
    SyntheticStackFrame,
    _ForeignThread,
    _current_python_thread,
)
from tests.tests._frames import fake_frame


class PythonThread(threading.Thread):
    def __init__(self, ident=12345, *, alive=True, name="worker"):
        super().__init__(name=name)
        self._ident = ident
        self.alive = alive
        self.on_check = lambda: None

    def is_alive(self):
        assert not _cvar._is_owned()
        self.on_check()
        return self.alive


@pytest.fixture
def registry(monkeypatch):
    ambient = set(threading.enumerate())
    original_enumerate = threading.enumerate
    monkeypatch.setattr(
        threading,
        "enumerate",
        lambda: [t for t in original_enumerate() if t not in ambient],
    )
    monkeypatch.setattr(Thread, "_all", {})
    state = SimpleNamespace(events=[], tracer=type(global_tracer)())

    class Channel:
        stream = object()
        closed = False

        def send_event(self, event, body):
            assert not _cvar._is_owned()
            state.events.append((event, body))

        def close(self):
            self.closed = True

    state.channel = Channel()
    state.adapter = SimpleNamespace(channel=state.channel)
    monkeypatch.setattr(server, "adapter", lambda: state.adapter)
    yield state
    reaper = state.tracer._thread_reaper
    state.tracer.stop_thread_reaper()
    if reaper is not None:
        reaper.join(5)
        assert not reaper.is_alive()


def exited_ids(state):
    return [
        body["threadId"]
        for event, body in state.events
        if event == "thread" and body["reason"] == "exited"
    ]


def test_registration_does_not_check_other_threads(registry):
    python_thread = PythonThread(alive=False)
    old = Thread.from_python_thread(python_thread)
    python_thread.on_check = lambda: pytest.fail("Liveness checked during registration")

    current = Thread.from_python_thread(PythonThread(54321))

    assert Thread.get(old.id) is old
    assert Thread.get(current.id) is current
    assert exited_ids(registry) == []


@pytest.mark.parametrize(
    "placeholder, internal",
    [
        pytest.param(False, False, id="user-new-placeholder"),
        pytest.param(True, False, id="user-existing-placeholder"),
        pytest.param(True, True, id="debugger-native-over-placeholder"),
    ],
)
def test_current_thread_preserves_native_debugger_identity(
    registry, monkeypatch, placeholder, internal
):
    native_thread = PythonThread(12345)
    native_thread.is_debugpy_thread = internal
    active = {native_thread.ident: native_thread}
    if placeholder:
        active[54321] = _ForeignThread(54321)
    monkeypatch.setattr(threading, "_active", active)
    monkeypatch.setattr(threading, "get_ident", lambda: 54321)
    monkeypatch.setattr("debugpy.server.tracing.frames._real_get_ident", lambda: 12345)

    current = _current_python_thread()
    if internal:
        assert current is native_thread
        assert Thread.from_python_thread(None) is None
        assert not registry.events
    else:
        if placeholder:
            assert current is active[54321]
        else:
            assert isinstance(current, _ForeignThread)
        assert current.ident == 54321
        assert Thread.from_python_thread(None).python_thread.ident == 54321


def test_retired_thread_releases_only_its_execution_state(registry, monkeypatch):
    monkeypatch.setattr("debugpy.server.tracing.tracer", registry.tracer)
    python_thread = PythonThread()
    retired = Thread.from_python_thread(python_thread)
    peer = Thread.from_python_thread(PythonThread(54321))
    for thread in (retired, peer):
        registry.tracer._begin_stop(
            thread, "pause", python_frame=fake_frame(), all_threads=False
        )
    registry.tracer._step_manager._set_step_locked(retired, StepIn())
    registry.tracer.resume_other_threads(retired.id)
    python_thread.alive = False

    registry.tracer.prune_threads()

    assert exited_ids(registry) == [retired.id]
    assert not registry.tracer._step_manager.has_step(retired)
    assert retired.current_frame is None
    assert retired not in registry.tracer._stop_coordinator.pending_cleanup
    assert not registry.tracer._stop_coordinator.temporary_permissions
    assert registry.tracer.is_thread_suspended(peer)


def test_pruning_thread_removes_data_breakpoint_events(registry, monkeypatch):
    tracer = registry.tracer
    if not tracer.supports_data_breakpoints:
        pytest.skip("Requires data breakpoint support")
    monkeypatch.setattr("debugpy.server.tracing.tracer", tracer)
    monkeypatch.setattr(Breakpoint, "_all", {})
    tracer._started = True
    thread = Thread.from_python_thread(PythonThread(alive=False))
    assert thread is not None
    frame = sys._getframe()
    monitoring = sys.monitoring
    events = monitoring.events
    global_mask = local_mask = 0
    restarts = []

    def set_events(tool, mask):
        nonlocal global_mask
        assert not _cvar._is_owned()
        global_mask = mask

    def set_local_events(tool, code, mask):
        nonlocal local_mask
        assert not _cvar._is_owned()
        assert code is frame.f_code
        local_mask = mask

    monkeypatch.setattr(monitoring, "get_events", lambda tool: global_mask)
    monkeypatch.setattr(monitoring, "set_events", set_events)
    monkeypatch.setattr(monitoring, "get_local_events", lambda tool, code: local_mask)
    monkeypatch.setattr(monitoring, "set_local_events", set_local_events)
    monkeypatch.setattr(monitoring, "restart_events", lambda: restarts.append(True))
    tracer._engine.on_execution_state_changed()
    restarts.clear()

    with _cvar:
        watches = tracer._data_breakpoints
        data_id = watches.discover(frame, 1, thread.id, object(), "thread")
        _, codes = watches.replace(
            [DataBreakpoint.prepare(data_id, "", "")], lambda _: frame
        )
    tracer._engine.on_data_breakpoints_changed(codes)
    required = events.INSTRUCTION | events.PY_RETURN
    assert local_mask & required == required
    if sys.version_info >= (3, 15):
        assert local_mask & events.PY_UNWIND
    else:
        assert global_mask & events.PY_UNWIND

    tracer.prune_threads()

    assert Thread.get(thread.id) is None
    assert not local_mask
    assert not global_mask & events.PY_UNWIND
    assert not restarts


@pytest.mark.parametrize(
    "state",
    [
        "current_frame",
        "stack_frame",
        "variable",
        "step",
        "exception",
        "synthetic_frame",
    ],
)
def test_retirement_releases_user_values_outside_debugger_locks(
    registry, monkeypatch, state
):
    monkeypatch.setattr("debugpy.server.tracing.tracer", registry.tracer)
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(evaluation.VariableContainer, "_all", {})
    retired = Thread.from_python_thread(PythonThread(alive=False))
    destroyed = []

    class Finalizer:
        def __del__(self):
            destroyed.append(
                (
                    _cvar._is_owned(),
                    evaluation._lock._is_owned(),
                    Thread.get(retired.id),
                    registry.tracer._step_manager.has_step(retired),
                )
            )

    if state == "current_frame":
        retired.current_frame = fake_frame(f_locals={"value": Finalizer()})
    elif state == "stack_frame":
        StackFrame(retired, fake_frame(f_locals={"value": Finalizer()}))
    elif state == "variable":
        frame = StackFrame(retired, fake_frame())
        evaluation.Variable(frame, "value", Finalizer(), ValueFormat())
    elif state == "step":
        registry.tracer._step_manager._set_step_locked(
            retired, StepIn(origin=fake_frame(f_locals={"value": Finalizer()}))
        )
    elif state == "exception":
        retired.current_exception = SimpleNamespace(exception=Finalizer())
    else:
        retired.synthetic_frames.append(
            SyntheticStackFrame(
                retired, "template.html", 1, "template", {"value": Finalizer()}
            )
        )

    registry.tracer.prune_threads()

    assert destroyed == [(False, False, None, False)]
    assert StackFrame._all == {}
    assert evaluation.VariableContainer._all == {}


@pytest.mark.parametrize("retire_owner", [False, True])
@pytest.mark.parametrize("keep_peer_held", [False, True])
def test_pruning_retires_global_stop_only_after_last_held_thread(
    registry, monkeypatch, retire_owner, keep_peer_held
):
    monkeypatch.setattr("debugpy.server.tracing.tracer", registry.tracer)
    owner = Thread.from_python_thread(PythonThread())
    peer = Thread.from_python_thread(PythonThread(54321))
    held_peer = (
        Thread.from_python_thread(PythonThread(67890)) if keep_peer_held else None
    )
    retired, resumed = (owner, peer) if retire_owner else (peer, owner)
    registry.tracer._begin_stop(owner, "pause", python_frame=fake_frame())
    registry.tracer.resume(resumed)
    lease = registry.tracer.resume_other_threads(resumed.id)
    retired.python_thread.alive = False

    registry.tracer.prune_threads()
    registry.tracer.re_suspend_other_threads(lease)

    new_thread = Thread.from_python_thread(PythonThread(98765))
    coordinator = registry.tracer._stop_coordinator
    assert exited_ids(registry) == [retired.id]
    assert not coordinator.should_suspend_locked(resumed)
    assert coordinator.should_suspend_locked(new_thread) is keep_peer_held
    if keep_peer_held:
        assert coordinator.should_suspend_locked(held_peer)
    else:
        assert registry.tracer._stopped_by is None


@pytest.mark.parametrize("retire_owner", [False, True])
def test_registration_after_registry_removal_sees_retired_execution_state(
    registry, monkeypatch, retire_owner
):
    tracer = registry.tracer
    monkeypatch.setattr("debugpy.server.tracing.tracer", tracer)
    owner = Thread.from_python_thread(PythonThread())
    peer = Thread.from_python_thread(PythonThread(54321))
    retired, resumed = (owner, peer) if retire_owner else (peer, owner)
    tracer._begin_stop(owner, "pause", python_frame=fake_frame())
    tracer.resume(resumed)
    retired.python_thread.alive = False
    children = []
    registered = False

    class RegisterOnUnlock:
        def __getattr__(self, name):
            return getattr(_cvar, name)

        def __enter__(self):
            return _cvar.__enter__()

        def __exit__(self, *args):
            nonlocal registered
            result = _cvar.__exit__(*args)
            # Register at the first unlocked point after registry removal.
            if not _cvar._is_owned() and not registered:
                with _cvar:
                    register = retired.id not in Thread._all
                    registered = register
                if register:
                    children.append(Thread.from_python_thread(PythonThread(98765)))
            return result

    monkeypatch.setattr("debugpy.server.tracing.frames._cvar", RegisterOnUnlock())

    tracer.prune_threads()

    assert len(children) == 1
    assert not tracer._stop_coordinator.should_suspend_locked(children[0])
    assert tracer._stopped_by is None
    assert exited_ids(registry) == [retired.id]


@pytest.mark.parametrize("keep_peer_held", [False, True])
def test_continue_response_and_event_use_same_transition(registry, keep_peer_held):
    tracer = registry.tracer
    target = Thread.from_python_thread(PythonThread())
    runner = Thread.from_python_thread(PythonThread(54321))
    if keep_peer_held:
        Thread.from_python_thread(PythonThread(67890))
    origin = fake_frame()
    tracer._begin_stop(target, "pause", python_frame=origin)
    tracer.resume(runner)
    children = []

    class Stream:
        name = "continue registration"

        def write_json(self, message):
            assert not _cvar._is_owned()
            if message["type"] == "response":
                assert target.current_frame is origin
                children.append(Thread.from_python_thread(PythonThread(98765)))

    handler = _ExecutionControlHandlers()
    handler._execution = tracer
    request = messaging.Request(
        messaging.JsonMessageChannel(Stream(), handler),
        1,
        "continue",
        messaging.MessageDict(None, {"threadId": target.id, "singleThread": True}),
    )

    request._handle()

    continued = [body for event, body in registry.events if event == "continued"][-1]
    assert request.response.success
    assert request.response.body["allThreadsContinued"] is (not keep_peer_held)
    assert continued["allThreadsContinued"] is (not keep_peer_held)
    assert tracer._stop_coordinator.should_suspend_locked(children[0]) is keep_peer_held


def test_failed_continue_does_not_restore_retired_target(registry, monkeypatch):
    tracer = registry.tracer
    monkeypatch.setattr("debugpy.server.tracing.tracer", tracer)
    owner = Thread.from_python_thread(PythonThread())
    target = Thread.from_python_thread(PythonThread(54321))
    tracer._begin_stop(owner, "pause", python_frame=fake_frame())
    tracer.resume(owner)

    def respond(all_continued):
        assert all_continued
        target.python_thread.alive = False
        tracer.prune_threads()
        raise RuntimeError("Response write failed")

    with pytest.raises(RuntimeError, match="Response write failed"):
        tracer.resume(target, before_resume=respond)

    assert Thread.get(target.id) is None
    assert tracer._stopped_by is None
    assert not tracer._stop_coordinator.pending_resumes


def test_inspection_timer_does_not_retain_global_stop(registry, monkeypatch):
    fired = threading.Event()
    observed = []
    timer_factory = registry.tracer.inspection_timer

    def create_timer(timeout, callback):
        def on_timeout():
            observed.append(Thread.from_python_thread(threading.current_thread()))
            callback()
            fired.set()

        return timer_factory(timeout, on_timeout)

    monkeypatch.setattr(registry.tracer, "inspection_timer", create_timer)
    monkeypatch.setattr(StackFrame, "_all", {})
    owner = Thread.from_python_thread(PythonThread())
    registry.tracer._begin_stop(owner, "pause", python_frame=fake_frame())
    frame = StackFrame(owner, owner.current_frame)
    handler = _InspectionHandlers()
    handler._tracer = registry.tracer
    with handler._unblock_other_threads(frame, 0):
        assert fired.wait(5)

    assert observed == [None]
    assert registry.tracer.all_threads_continued_after_resume(owner)
    registry.tracer.resume(owner)
    new_thread = Thread.from_python_thread(PythonThread(98765))
    assert not registry.tracer._stop_coordinator.should_suspend_locked(new_thread)


def test_registration_logs_outside_state_lock(registry, monkeypatch):
    messages = []

    def record(message):
        assert not _cvar._is_owned()
        messages.append(message)

    monkeypatch.setattr(log, "info", record)
    python_thread = PythonThread()

    thread = Thread.from_python_thread(python_thread)
    assert Thread.from_python_thread(python_thread) is thread

    assert messages == [
        f"DAP {thread} created for Python Thread(ident={python_thread.ident})"
    ]


@pytest.mark.parametrize("replace_entry", [False, True])
def test_pruning_revalidates_both_snapshot_identities(registry, replace_entry):
    python_thread = PythonThread(alive=False)
    old = Thread.from_python_thread(python_thread)
    live = PythonThread()
    replacement = None

    def replace():
        nonlocal replacement
        if replace_entry:
            replacement = Thread.from_python_thread(live)
            with _cvar:
                Thread._all[old.id] = replacement
        else:
            with _cvar:
                old.python_thread = live

    python_thread.on_check = replace
    registry.tracer.prune_threads()

    assert Thread.get(old.id) is (replacement if replace_entry else old)
    assert exited_ids(registry) == []


def test_identifier_reuse_during_cleanup_keeps_new_incarnation(registry):
    python_thread = PythonThread(alive=False, name="old")
    old = Thread.from_python_thread(python_thread)
    replacements = []
    python_thread.on_check = lambda: replacements.append(
        Thread.from_python_thread(PythonThread(name="replacement"))
    )

    registry.tracer.prune_threads()

    replacement = replacements[0]
    assert replacement.id != old.id
    assert Thread.get(old.id) is None
    assert Thread.get(replacement.id) is replacement
    assert replacement.name == "replacement"
    assert exited_ids(registry) == [old.id]


@pytest.mark.parametrize("kind", ["foreign", "dummy"])
def test_placeholders_are_not_probed_and_upgrade_without_new_id(registry, kind):
    if kind == "foreign":
        placeholder = _ForeignThread(12345)
    else:
        placeholder = threading._DummyThread.__new__(threading._DummyThread)
        threading.Thread.__init__(placeholder, name="placeholder", daemon=True)
        placeholder._ident = 12345
        placeholder.is_alive = lambda: pytest.fail("Dummy thread liveness checked")
    thread = Thread.from_python_thread(placeholder)
    registry.tracer.prune_threads()
    assert Thread.get(thread.id) is thread

    real = PythonThread(name="real worker")
    assert Thread.from_python_thread(real) is thread
    assert thread.python_thread is real
    assert thread.name == "real worker"
    assert len(registry.events) == 1
    real.alive = False
    registry.tracer.prune_threads()
    assert exited_ids(registry) == [thread.id]


def test_hidden_thread_startup_placeholder_is_removed(registry, monkeypatch):
    provisional = Thread.from_python_thread(_ForeignThread(12345))
    internal = PythonThread()
    internal.is_debugpy_thread = True
    internal.on_check = lambda: pytest.fail("Internal thread liveness checked")
    monkeypatch.setattr(threading, "enumerate", lambda: [internal])

    registry.tracer.prune_threads()

    assert Thread.get(provisional.id) is None
    assert exited_ids(registry) == [provisional.id]


def test_starting_python_thread_is_not_pruned(registry, monkeypatch):
    starting = PythonThread(alive=False)
    thread = Thread.from_python_thread(starting)
    starting.on_check = lambda: pytest.fail("Starting thread liveness checked")
    monkeypatch.setattr(threading, "enumerate", lambda: [starting])

    registry.tracer.prune_threads()

    assert Thread.get(thread.id) is thread
    assert exited_ids(registry) == []


def test_housekeeping_restarts_after_disconnect_without_reinstalling_engine(
    registry, monkeypatch
):
    registry.tracer._started = True
    # The tracer is only pretending to be started; don't install a live trace
    # callback when start() refreshes the engine's execution state.
    monkeypatch.setattr(
        registry.tracer._engine, "on_execution_state_changed", lambda: None
    )
    monkeypatch.setattr(
        registry.tracer._engine,
        "install",
        lambda: pytest.fail("Tracing engine reinstalled"),
    )
    registry.tracer.start()
    first = registry.tracer._thread_reaper
    registry.tracer.stop_thread_reaper()
    first.join(5)
    assert not first.is_alive()

    registry.tracer.start()

    assert registry.tracer._thread_reaper is not first
    assert registry.tracer._thread_reaper.is_alive()


def test_housekeeping_ignores_patched_thread_start_and_lock(registry, monkeypatch):
    def patched(*args, **kwargs):
        pytest.fail("Housekeeping used a monkey-patched thread primitive")

    monkeypatch.setattr(threading, "RLock", patched)
    for name in ("_start_new_thread", "_start_joinable_thread"):
        if hasattr(threading, name):
            monkeypatch.setattr(threading, name, patched)

    registry.tracer._start_thread_reaper()

    reaper = registry.tracer._thread_reaper
    assert reaper is not None
    assert reaper.is_alive()
    assert reaper.native_id != threading.get_native_id()


def test_housekeeping_start_failure_cleans_up_and_allows_retry(registry, monkeypatch):
    failed_threads = []

    def fail(bootstrap, *args, **kwargs):
        failed_threads.append(bootstrap.__self__)
        raise RuntimeError("Native thread creation failed")

    start = (
        "_real_start_new_thread"
        if _real_threading._real_start_joinable_thread is None
        else "_real_start_joinable_thread"
    )
    with monkeypatch.context() as patch:
        patch.setattr(_real_threading, start, fail)
        with pytest.raises(RuntimeError, match="Native thread creation failed"):
            registry.tracer._start_thread_reaper()

    assert registry.tracer._thread_reaper is None
    with getattr(threading, "_active_limbo_lock"):
        assert failed_threads[0] not in getattr(threading, "_limbo")

    registry.tracer._start_thread_reaper()
    assert registry.tracer._thread_reaper is not None
    assert registry.tracer._thread_reaper.is_alive()


def test_concurrent_pruners_publish_one_exit_outside_state_lock(registry):
    python_thread = PythonThread(alive=False)
    thread = Thread.from_python_thread(python_thread)
    checks = threading.Barrier(2)
    failures = []

    def check():
        assert registry.tracer._engine.is_current_thread_tracing_suspended()
        checks.wait(5)

    python_thread.on_check = check

    def prune():
        try:
            registry.tracer.prune_threads()
        except BaseException as exc:
            failures.append(exc)

    workers = [threading.Thread(target=prune) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(10)
    assert not any(worker.is_alive() for worker in workers)
    assert failures == []
    assert Thread.get(thread.id) is None
    assert exited_ids(registry) == [thread.id]


def test_exit_waits_for_inflight_started_event(registry, monkeypatch):
    started = threading.Event()
    publish = threading.Event()
    send = registry.channel.send_event
    python_thread = PythonThread(alive=False)
    failures = []

    def delayed_start(event, body):
        if body["reason"] == "started":
            started.set()
            assert publish.wait(5)
        send(event, body)

    monkeypatch.setattr(registry.channel, "send_event", delayed_start)

    def register():
        try:
            Thread.from_python_thread(python_thread)
        except BaseException as exc:
            failures.append(exc)

    worker = threading.Thread(target=register)
    worker.start()
    try:
        assert started.wait(5)
        registry.tracer.prune_threads()
        assert registry.events == []
    finally:
        publish.set()
        worker.join(5)
    assert not worker.is_alive()
    assert failures == []
    assert [body["reason"] for _, body in registry.events] == ["started", "exited"]


def test_exit_uses_original_channel_after_adapter_changes(registry):
    python_thread = PythonThread(alive=False)
    thread = Thread.from_python_thread(python_thread)
    new_events = []
    registry.adapter = SimpleNamespace(
        channel=SimpleNamespace(send_event=lambda *args: new_events.append(args))
    )

    registry.tracer.prune_threads()

    assert exited_ids(registry) == [thread.id]
    assert new_events == []


@pytest.mark.parametrize("own_stream", [False, True])
def test_exit_transport_failure_is_scoped_to_its_channel(
    registry, monkeypatch, own_stream
):
    Thread.from_python_thread(PythonThread(alive=False))
    error = NoMoreMessages(stream=registry.channel.stream if own_stream else object())

    def fail(event, body):
        raise error

    monkeypatch.setattr(registry.channel, "send_event", fail)
    if own_stream:
        registry.tracer.prune_threads()
        assert registry.channel.closed
    else:
        with pytest.raises(NoMoreMessages) as exc:
            registry.tracer.prune_threads()
        assert exc.value is error
        assert not registry.channel.closed


def test_housekeeping_removes_last_worker_without_callbacks_or_requests(registry):
    python_thread = PythonThread(alive=False)
    thread = Thread.from_python_thread(python_thread)
    reference = weakref.ref(thread)
    id = thread.id
    del thread
    removed = threading.Event()
    send = registry.channel.send_event

    def record(event, body):
        send(event, body)
        if body["reason"] == "exited":
            removed.set()

    registry.channel.send_event = record
    registry.tracer._start_thread_reaper()
    reaper = registry.tracer._thread_reaper
    registry.tracer._start_thread_reaper()
    assert registry.tracer._thread_reaper is reaper
    assert removed.wait(5)
    assert Thread.get(id) is None
    registry.tracer.stop_thread_reaper()
    reaper.join(5)
    assert not reaper.is_alive()
    gc.collect()
    assert reference() is None
    assert exited_ids(registry) == [id]


def test_threads_request_explicitly_prunes_after_churn(registry, monkeypatch):
    old = Thread.from_python_thread(PythonThread(alive=False))
    current = PythonThread(54321, name="main")
    monkeypatch.setattr(threading, "enumerate", lambda: [current])
    handler = _InspectionHandlers()
    handler._tracer = registry.tracer

    first = handler.threads_request(None)["threads"]
    second = handler.threads_request(None)["threads"]

    assert first == second
    assert len(first) == 1
    assert type(first[0]) is dict
    assert [thread["name"] for thread in first] == ["main"]
    assert exited_ids(registry) == [old.id]


@pytest.mark.skipif(sys.version_info < (3, 12), reason="Requires sys.monitoring")
def test_monitoring_hidden_thread_teardown_while_logging_lock_is_owned():
    code = """
import faulthandler
import io
import sys
import threading

sys.path.insert(0, sys.argv[1])
from debugpy.common import log
from debugpy.common.util import hide_thread_from_debugger
from debugpy.server.tracing import Thread, tracer

log.log_dir = None
stream = io.StringIO()
log.LogFile("<memory>", stream, levels=("info",), close_file=False)
Thread.from_python_thread(None)
tracer.start()

def registration_site():
    pass

exit_worker = threading.Event()
worker = threading.Thread(target=exit_worker.wait, daemon=True)
delete = worker._delete

def monitored_delete():
    delete()
    pass

worker._delete = monitored_delete
monitoring = sys.monitoring
for fn in (registration_site, monitored_delete):
    monitoring.set_local_events(monitoring.DEBUGGER_ID, fn.__code__, monitoring.events.LINE)
hide_thread_from_debugger(worker)
worker.start()
# Retire any provisional entry created before the hidden thread was published.
tracer.prune_threads()
logger_entered = threading.Event()
write = log.write

def observe_write(level, text, _to_files=all):
    if threading.get_ident() == worker.ident:
        logger_entered.set()
    return write(level, text, _to_files)

log.write = observe_write
faulthandler.dump_traceback_later(15, exit=True)
with log._lock:
    exit_worker.set()
    assert logger_entered.wait(5), "Worker did not reach logging during teardown"
    registration_site()

worker.join(5)
assert not worker.is_alive(), "Worker did not finish"
faulthandler.cancel_dump_traceback_later()
with log._lock:
    logged = stream.getvalue()
assert f"Python Thread(ident={worker.ident})" in logged
"""
    env = {k: v for k, v in os.environ.items() if k != "DEBUGPY_LOG_DIR"}
    env["DEBUGPY_USE_SETTRACE"] = "0"
    result = subprocess.run(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-c",
            code,
            str(Path(debugpy.__file__).resolve().parents[1]),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(
    sys.version_info[:2] != (3, 12), reason="CPython 3.12 shutdown lock"
)
def test_monitoring_registration_while_shutdown_lock_is_owned():
    code = """
import faulthandler
import sys
import threading
import time

sys.path.insert(0, sys.argv[1])
from debugpy.server.tracing import Thread, tracer

faulthandler.dump_traceback_later(5, exit=True)
worker = threading.Thread(target=lambda: None)
worker.start()
lock = worker._tstate_lock
deadline = time.monotonic() + 2
while lock.locked():
    assert time.monotonic() < deadline, "Worker did not finish"
    time.sleep(0.001)
old = Thread.from_python_thread(worker)

def registration_site():
    pass

seen = []
def callback(code, offset):
    if code is registration_site.__code__:
        seen.append(tracer._this_thread())

tool = 4
sys.monitoring.use_tool_id(tool, "thread-registry-regression")
sys.monitoring.register_callback(tool, sys.monitoring.events.PY_START, callback)
sys.monitoring.set_events(tool, sys.monitoring.events.PY_START)
try:
    with threading._shutdown_locks_lock:
        registration_site()
finally:
    sys.monitoring.set_events(tool, 0)
    sys.monitoring.register_callback(tool, sys.monitoring.events.PY_START, None)
    sys.monitoring.free_tool_id(tool)
assert len(seen) == 1
assert seen[0].python_thread is threading.current_thread()
tracer.prune_threads()
assert Thread.get(old.id) is None
faulthandler.cancel_dump_traceback_later()
"""
    result = subprocess.run(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-c",
            code,
            str(Path(__file__).resolve().parents[2] / "src"),
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_sync_and_prune_enumerates_once_and_keeps_index_in_sync(registry, monkeypatch):
    dead_py = PythonThread(11111, alive=False)
    dead = Thread.from_python_thread(dead_py)
    live_py = PythonThread(22222, name="worker")
    enumerate_calls = 0

    def single_enumerate():
        nonlocal enumerate_calls
        enumerate_calls += 1
        return [live_py]

    monkeypatch.setattr(threading, "enumerate", single_enumerate)
    threads = registry.tracer.sync_and_prune_threads()

    assert enumerate_calls == 1
    assert [t.name for t in threads] == ["worker"]
    assert exited_ids(registry) == [dead.id]
    assert id(dead_py) not in Thread._by_python_thread
    assert Thread._by_python_thread.get(id(live_py)) == threads[0].id
    assert Thread.from_python_thread(live_py) is threads[0]


@pytest.mark.parametrize("peer_kind", ["live", "starting"])
def test_pruning_preserves_global_stop_when_unregistered_live_peer_exists(
    registry, monkeypatch, peer_kind
):
    monkeypatch.setattr("debugpy.server.tracing.tracer", registry.tracer)
    owner_pythread = PythonThread(12345, name="owner")
    owner = Thread.from_python_thread(owner_pythread)
    peer_pythread = PythonThread(
        54321 if peer_kind == "live" else None,
        alive=peer_kind == "live",
        name="unregistered-peer",
    )
    registry.tracer._begin_stop(owner, "pause", python_frame=fake_frame())
    owner_pythread.alive = False
    monkeypatch.setattr(threading, "enumerate", lambda: [peer_pythread])

    registry.tracer.prune_threads()

    coordinator = registry.tracer._stop_coordinator
    assert exited_ids(registry) == [owner.id]
    assert coordinator.global_publication is not None
    if peer_kind == "live":
        peers = [
            thread
            for thread in Thread.enumerate()
            if thread.python_thread is peer_pythread
        ]
        assert len(peers) == 1
        assert coordinator.global_publication.thread is peers[0]
        assert coordinator.should_suspend_locked(peers[0])
    else:
        assert all(
            thread.python_thread is not peer_pythread
            for thread in Thread._all.values()
        )


def test_ident_indexes_cover_placeholder_upgrade_and_collided_reuse(
    registry, monkeypatch
):
    placeholder = _ForeignThread(7777)
    first = Thread.from_python_thread(placeholder)
    assert Thread._by_ident[7777] == first.id
    assert Thread._placeholder_by_ident[7777] == first.id

    real_first = PythonThread(7777, name="upgraded")
    upgraded = Thread.from_python_thread(real_first)
    assert upgraded is first
    assert first.python_thread is real_first
    assert 7777 not in Thread._placeholder_by_ident
    assert Thread._by_ident[7777] == first.id

    # Before prune runs, OS ident reuse by a new Thread object must allocate a
    # fresh DAP Thread while preserving fallback ownership in _by_ident.
    real_first.alive = False
    real_second = PythonThread(7777, name="reincarnated")
    second = Thread.from_python_thread(real_second)
    assert second is not first
    assert Thread._by_ident[7777] == second.id
    assert Thread._collided_idents[7777] == [first.id, second.id]

    # Removing the newer owner restores the remaining owner in _by_ident.
    real_first.alive = True
    real_second.alive = False
    monkeypatch.setattr(threading, "enumerate", lambda: [real_first])
    registry.tracer.prune_threads()
    assert Thread.get(second.id) is None
    assert Thread._by_ident[7777] == first.id
    assert 7777 not in Thread._collided_idents

    Thread.clear_all()
    assert not Thread._all
    assert not Thread._by_python_thread
    assert not Thread._by_ident
    assert not Thread._placeholder_by_ident
    assert not Thread._collided_idents


def test_sync_live_threads_coalesces_started_events_on_json_channel(
    registry, monkeypatch
):
    import io

    class CountingBytesIO(io.BytesIO):
        def __init__(self):
            super().__init__()
            self.write_calls = 0
            self.flush_calls = 0

        def write(self, data):
            self.write_calls += 1
            return super().write(data)

        def flush(self):
            self.flush_calls += 1
            return super().flush()

    writer = CountingBytesIO()
    out_stream = messaging.JsonIOStream(io.BytesIO(), writer, "batch-out")
    json_channel = messaging.JsonMessageChannel(out_stream)
    monkeypatch.setattr(
        server, "adapter", lambda: SimpleNamespace(channel=json_channel)
    )

    workers = [PythonThread(8000 + i, name=f"w-{i}") for i in range(8)]
    assert Thread.sync_live_threads(workers) is False
    assert writer.write_calls == 1
    assert writer.flush_calls == 1

    reader_stream = messaging.JsonIOStream(
        io.BytesIO(writer.getvalue()), io.BytesIO(), "batch-in"
    )
    messages = [reader_stream.read_json() for _ in range(len(workers))]
    assert [m["seq"] for m in messages] == list(range(1, len(workers) + 1))
    assert [m["body"]["name"] for m in messages] == [w.name for w in workers]
    assert all(
        m["type"] == "event"
        and m["event"] == "thread"
        and m["body"]["reason"] == "started"
        for m in messages
    )


def test_announce_batch_partial_close_rolls_back_unsent_and_orders_exit(
    registry, monkeypatch
):
    workers = [PythonThread(9100 + i, name=f"p-{i}") for i in range(3)]
    first_ref = []
    sent = []

    def send_event(event, body):
        if body["reason"] == "started" and len(sent) == 0:
            sent.append((event, body))
            # Simulate concurrent prune marking the first thread exited while its
            # started event is in flight, followed by channel close on the second.
            first_ref[0]._announcement.exited = True
            return
        if body["reason"] == "started":
            raise NoMoreMessages(stream=registry.channel.stream)
        sent.append((event, body))

    monkeypatch.setattr(registry.channel, "send_event", send_event)
    with _cvar:
        _, _, to_announce = Thread._sync_live_threads_locked(
            workers, log_creation=False
        )
        first_ref.append(to_announce[0][0])

    Thread._announce_batch(to_announce)

    t0, t1, t2 = [item[0] for item in to_announce]
    assert t0.is_known_to_adapter is True
    assert t0._announcement is not None and not t0._announcement.start_pending
    assert t1.is_known_to_adapter is False and t1._announcement is None
    assert t2.is_known_to_adapter is False and t2._announcement is None
    assert [b["reason"] for _, b in sent] == ["started", "exited"]
    assert sent[0][1]["threadId"] == t0.id and sent[1][1]["threadId"] == t0.id
