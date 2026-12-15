# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from collections import defaultdict
import linecache
import os
from pathlib import Path
import sys
import threading
from types import ModuleType, SimpleNamespace

import pytest

from debugpy.common import messaging
from debugpy.common.util import IDMap
from debugpy.server import autoreload, new_dap_id, source_code
from debugpy.server.adapters import Adapter
from debugpy.server.adapters._breakpoints import _BreakpointsHandlers
from debugpy.server.autoreload import AutoReload, ReloadError, Settings, prepare_change
from debugpy.server.tracing import breakpoints
from debugpy.server.tracing.breakpoints import Breakpoint
from debugpy.server.tracing.engine import TracingEngine
from debugpy.server.tracing.frames import Source

BEFORE = b"""state = []
def value():
    return "before"

class Worker:
    def value(self):
        return "before"

    @staticmethod
    def static():
        return "before"

    @classmethod
    def class_value(cls):
        return "before"
"""


@pytest.fixture
def loaded(tmp_path, monkeypatch):
    def load(source=BEFORE, name="autoreload_unit_worker"):
        path = tmp_path / (name + ".py")
        path.write_bytes(source)
        module = ModuleType(name)
        module.__file__ = str(path)
        exec(source_code.compile_source(source, str(path)), vars(module))
        monkeypatch.setitem(sys.modules, name, module)
        return path, module

    return load


@pytest.fixture
def watcher(loaded):
    path, module = loaded()
    events = []
    changes = []

    def apply(change):
        change.apply()
        changes.append(change)

    tracer = SimpleNamespace(
        _engine=SimpleNamespace(suspend_current_thread_tracing=lambda: None)
    )
    owner = AutoReload(
        Settings(True, (path.parent,), interval=600),
        tracer,
        apply,
        lambda text, important: events.append((text, important)),
    )
    owner.start()
    yield owner, path, module, events, changes
    owner.close()


def test_settings_defaults_and_bounded_roots(tmp_path, monkeypatch):
    entry = tmp_path / "entry"
    entry.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", [str(entry / "main.py")])
    assert autoreload.parse_settings({}) == Settings()
    enabled = autoreload.parse_settings({"autoReload": {"enable": True}})
    assert enabled.roots == (tmp_path.resolve(),)
    assert enabled.interval == 1
    assert enabled.include == autoreload.DEFAULT_INCLUDE
    assert enabled.exclude == autoreload.DEFAULT_EXCLUDE
    assert enabled.accepts(entry / "worker.py")
    assert not enabled.accepts(entry / ".git" / "worker.py")
    assert not enabled.accepts(entry / "site-packages" / "worker.py")
    assert not enabled.accepts(tmp_path.parent / "outside.py")
    assert not enabled.accepts(entry / "worker.txt")


@pytest.mark.parametrize(
    "config",
    [
        None,
        True,
        [],
        {"enable": 1},
        {"pollingInterval": True},
        {"pollingInterval": 0},
        {"pollingInterval": -1},
        {"pollingInterval": "1"},
        {"pollingInterval": float("inf")},
        {"pollingInterval": float("nan")},
        {"pollingInterval": 10**400},
        {"include": "*.py"},
        {"include": [None]},
        {"exclude": [""]},
        {"watchDirectories": 42},
        {"watchDirectories": [""]},
    ],
)
def test_invalid_settings_are_explicit(config):
    with pytest.raises(ValueError, match="autoReload"):
        autoreload.parse_settings({"autoReload": config})


def test_explicit_settings_patterns_and_seconds(tmp_path):
    settings = autoreload.parse_settings(
        {
            "autoReload": {
                "enable": True,
                "watchDirectories": str(tmp_path),
                "pollingInterval": 0.125,
                "include": ["**/worker.*"],
                "exclude": ["**/ignored/**"],
            }
        }
    )
    assert settings.roots == (tmp_path.resolve(),)
    assert settings.interval == 0.125
    assert not settings.default_roots
    assert settings.accepts(tmp_path / "worker.pyw")
    assert not settings.accepts(tmp_path / "ignored" / "worker.py")
    assert not settings.accepts(tmp_path / "other.py")
    with pytest.raises(ValueError, match="does not exist"):
        autoreload.parse_settings(
            {
                "autoReload": {
                    "enable": True,
                    "watchDirectories": [str(tmp_path / "absent")],
                }
            }
        )


def test_no_watcher_work_when_disabled(monkeypatch):
    owner = AutoReload(
        Settings(), None, None, lambda *args: pytest.fail("disabled diagnostics")
    )
    monkeypatch.setattr(owner, "_paths", lambda: pytest.fail("disabled observation"))
    owner.start()
    assert owner._thread is None
    assert owner._sources == {}
    owner.close()


@pytest.mark.parametrize("command", ["launch", "attach"])
def test_invalid_settings_fail_the_start_request_without_starting_observation(command):
    adapter = Adapter.__new__(Adapter)
    adapter._is_initialized = True
    adapter._start_request = None
    responses = []
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=responses.append)
    )
    request = messaging.Request(
        channel,
        1,
        command,
        messaging.MessageDict(
            None, {"autoReload": {"enable": True, "pollingInterval": 0}}
        ),
    )
    request.arguments.message = request
    with pytest.raises(
        messaging.MessageHandlingError, match="autoReload.pollingInterval"
    ):
        getattr(adapter, command + "_request")(request)
    assert adapter._start_request is None
    assert adapter._auto_reload is None
    assert responses[0]["success"] is False


def test_invalid_disconnect_does_not_disable_a_running_observer():
    adapter = Adapter.__new__(Adapter)
    watcher = SimpleNamespace(
        close=lambda: pytest.fail("invalid disconnect stopped reload")
    )
    adapter._auto_reload = watcher
    responses = []
    channel = messaging.JsonMessageChannel(
        SimpleNamespace(name="test", write_json=responses.append)
    )
    request = messaging.Request(
        channel,
        1,
        "disconnect",
        messaging.MessageDict(None, {"terminateDebuggee": None}),
    )
    request.arguments.message = request
    with pytest.raises(messaging.MessageHandlingError):
        adapter.disconnect_request(request)
    assert adapter._auto_reload is watcher
    assert responses[0]["success"] is False


def test_in_place_functions_methods_and_state(loaded):
    path, module = loaded()
    retained = module.value
    instance = module.Worker()
    bound = instance.value
    static = instance.static
    class_method = instance.class_value
    state = module.state
    state.append("application state")
    change = prepare_change(
        str(path), BEFORE, BEFORE.replace(b"before", b"after"), [module]
    )
    assert retained() == bound() == static() == class_method() == "before"
    change.apply()
    assert module.value is retained
    assert retained() == bound() == static() == class_method() == "after"
    assert module.state is state
    assert state == ["application state"]
    assert len(change.updates) == 4


def test_poll_observes_truncate_write_and_recovers(loaded):
    path, module = loaded()
    retained = module.value
    bound = module.Worker().value
    state = module.state
    state.append("kept")
    events = []
    owner = AutoReload(
        Settings(True, (path.parent,), default_roots=False),
        None,
        lambda change: change.apply(),
        lambda text, important: events.append((text, important)),
    )
    try:
        # No worker thread or timing assumptions: poll each actual save state.
        owner.poll()
        with path.open("wb") as stream:
            owner.poll()
            assert len(events) == 1
            assert "ReloadError" in events[0][0]
            assert "module statements" in events[0][0]
            assert events[0][1] is True
            assert retained() == bound() == "before"
            stream.write(b"def value(:\n")
            stream.flush()
            owner.poll()
        assert len(events) == 2
        assert "SyntaxError" in events[1][0]
        assert events[1][1] is True
        assert retained() == bound() == "before"
        assert module.value is retained
        assert module.state is state and state == ["kept"]

        path.write_bytes(BEFORE.replace(b"before", b"after"))
        owner.poll()
        assert len(events) == 3
        assert "autoReload: reloaded" in events[2][0]
        assert events[2][1] is False
        assert retained() == bound() == "after"
        assert module.value is retained
        assert module.state is state and state == ["kept"]
        owner.poll()
        assert len(events) == 3
    finally:
        owner.close()


def test_active_generator_and_retained_nested_closure_keep_old_code(loaded):
    before = b"""def outer():
    def inner():
        return "before"
    return inner

def values():
    yield "ready"
    yield "before"
"""
    path, module = loaded(before)
    closure = module.outer()
    active = module.values()
    assert next(active) == "ready"
    change = prepare_change(
        str(path), before, before.replace(b"before", b"after"), [module]
    )
    change.apply()
    assert next(active) == "before"
    assert list(module.values()) == ["ready", "after"]
    assert closure() == "before"
    assert module.outer()() == "after"


@pytest.mark.parametrize(
    "before,after,message",
    [
        (
            b"def value(a=1):\n    return a\n",
            b"def value(a=2):\n    return a + 1\n",
            "only function/method body",
        ),
        (
            b"STATE = 1\ndef value():\n    return 1\n",
            b"STATE = 2\ndef value():\n    return 2\n",
            "only function/method body",
        ),
        (
            b"def value():\n    return 1\n",
            b"def value():\n    yield 2\n",
            "function kind",
        ),
        (
            b"def value():\n    'before doc'\n    return 1\n",
            b"def value():\n    'after doc'\n    return 2\n",
            "docstring metadata",
        ),
        (
            b"def decorate(f):\n    return f\n@decorate\ndef value():\n    return 1\n",
            b"def decorate(f):\n    return f\n@decorate\ndef value():\n    return 2\n",
            "decorated",
        ),
        (
            b"class Worker:\n    @property\n    def value(self):\n        return 1\n",
            b"class Worker:\n    @property\n    def value(self):\n        return 2\n",
            "decorated",
        ),
        (
            b"def __xreload_after_reload_update__(namespace):\n    pass\ndef value():\n    return 1\n",
            b"def __xreload_after_reload_update__(namespace):\n    pass\ndef value():\n    return 2\n",
            "hooks",
        ),
        (
            b"__xreload_old_new__ = lambda *args: None\ndef value():\n    return 1\n",
            b"__xreload_old_new__ = lambda *args: None\ndef value():\n    return 2\n",
            "hooks",
        ),
        (
            b"class Worker:\n    def value(self):\n        return 1\n",
            b"class Worker:\n    def value(self):\n        return __class__\n",
            "closure layout",
        ),
        (
            b"if True:\n    def value():\n        return 1\n",
            b"if True:\n    def value():\n        return 2\n",
            "only function/method body",
        ),
    ],
)
def test_unsupported_changes_do_not_apply_partial_updates(
    loaded, before, after, message
):
    path, module = loaded(before)
    namespace = dict(vars(module))
    with pytest.raises(ReloadError, match=message):
        prepare_change(str(path), before, after, [module])
    assert vars(module) == namespace


def test_runtime_rebinding_and_stale_preparation_are_rejected(loaded):
    path, module = loaded()
    change = prepare_change(
        str(path), BEFORE, BEFORE.replace(b"before", b"after"), [module]
    )
    original = module.value.__code__
    module.Worker.value.__code__ = module.value.__code__
    with pytest.raises(ReloadError, match="during reload preparation"):
        change.apply()
    assert module.value.__code__ is original
    with pytest.raises(ReloadError, match="runtime binding"):
        prepare_change(str(path), BEFORE, BEFORE.replace(b"before", b"after"), [module])


def test_source_encoding_private_methods_and_super_cell(loaded):
    before = b"""# coding: latin-1
class Base:
    def value(self):
        return "caf\xe9"
class Worker(Base):
    def __private(self):
        return "before"
    def value(self):
        return super().value() + self.__private()
"""
    path, module = loaded(before)
    instance = module.Worker()
    retained = instance._Worker__private
    prepare_change(
        str(path), before, before.replace(b"before", b"after"), [module]
    ).apply()
    assert retained() == "after"
    assert instance.value() == "caf\u00e9after"


def test_runtime_code_constants_do_not_invoke_user_equality(loaded):
    path, module = loaded()

    class Hostile:
        def __eq__(self, other):
            pytest.fail("reload invoked an application equality hook")

    module.value.__code__ = module.value.__code__.replace(co_consts=(None, Hostile()))
    with pytest.raises(ReloadError, match="runtime binding"):
        prepare_change(str(path), BEFORE, BEFORE.replace(b"before", b"after"), [module])


def test_default_scans_prune_virtual_environments(loaded):
    path, module = loaded()
    environment = path.parent / ".venv"
    environment.mkdir()
    (environment / "pyvenv.cfg").write_text("home = test\n", encoding="utf-8")
    nested = environment / "worker.py"
    nested.write_bytes(BEFORE)
    owner = AutoReload(Settings(True, (path.parent,)), None, None, None)
    assert set(owner._paths()) == {path}
    owner.settings = Settings(True, (environment,), default_roots=False)
    assert set(owner._paths()) == {nested}


def test_invalid_then_valid_edit_and_identical_timestamp(watcher):
    owner, path, module, events, changes = watcher
    original = path.stat()
    path.write_bytes(b"def value(:\n")
    owner.poll()
    owner.poll()
    assert module.value() == "before"
    errors = [text for text, important in events if important]
    assert len(errors) == 1
    assert "SyntaxError" in errors[0]
    after = BEFORE.replace(b"before", b"after!")
    assert len(after) == len(BEFORE)
    path.write_bytes(after)
    os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
    owner.poll()
    assert module.value() == "after!"
    assert len(changes) == 1
    assert owner._sources[path] == after


def test_unreadable_then_valid_edit_retries_without_losing_baseline(
    watcher, monkeypatch
):
    owner, path, module, events, changes = watcher
    read_bytes = Path.read_bytes

    def unreadable(self):
        if self == path:
            raise PermissionError("test file is temporarily unreadable")
        return read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", unreadable)
    owner.poll()
    owner.poll()
    assert len([event for event in events if event[1]]) == 1
    assert module.value() == "before"
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    path.write_bytes(BEFORE.replace(b"before", b"after"))
    owner.poll()
    assert module.value() == "after"
    assert len(changes) == 1


def test_close_joins_owned_worker_and_clears_state(watcher):
    owner, path, module, events, changes = watcher
    thread = owner._thread
    assert thread.is_alive()
    owner.close()
    assert not thread.is_alive()
    assert owner._thread is None
    assert owner._sources == owner._attempted == owner._read_errors == {}
    owner.close()


def test_close_does_not_join_inherited_worker(watcher, monkeypatch):
    owner, path, module, events, changes = watcher
    thread = owner._thread
    with thread.condition:
        thread.stopped = True
        thread.condition.notify_all()
    thread.join()
    monkeypatch.setattr(thread, "join", lambda: pytest.fail("inherited thread join"))
    owner._pid = -1
    owner.close()
    assert owner._thread is None


def test_close_waits_for_inflight_reload_before_retiring_state(loaded):
    path, module = loaded()
    entered = threading.Event()
    release = threading.Event()
    closed = threading.Event()

    def apply(change):
        entered.set()
        assert release.wait(10)
        change.apply()

    owner = AutoReload(
        Settings(True, (path.parent,), interval=0.01),
        SimpleNamespace(
            _engine=SimpleNamespace(suspend_current_thread_tracing=lambda: None)
        ),
        apply,
        lambda *args: None,
    )
    owner.start()
    worker = owner._thread
    closer = None
    try:
        path.write_bytes(BEFORE.replace(b"before", b"after"))
        assert entered.wait(10)

        def close():
            owner.close()
            closed.set()

        closer = threading.Thread(target=close, daemon=True)
        closer.start()
        assert not closed.wait(0.05)
        release.set()
        assert closed.wait(10)
        assert not worker.is_alive()
        assert module.value() == "after"
        assert owner._sources == {}
    finally:
        release.set()
        if closer is not None:
            closer.join()
        owner.close()


def test_large_interval_is_interruptible_without_overflow(loaded, monkeypatch):
    path, module = loaded()
    waiting = threading.Event()
    owner = AutoReload(
        Settings(True, (path.parent,), interval=1e300),
        SimpleNamespace(
            _engine=SimpleNamespace(suspend_current_thread_tracing=lambda: None)
        ),
        lambda *args: pytest.fail("early poll"),
        lambda *args: None,
    )
    worker = autoreload._ReloadThread(owner)
    owner._thread = worker
    original_wait = worker.condition.wait

    def wait(timeout):
        assert timeout <= threading.TIMEOUT_MAX
        waiting.set()
        return original_wait(timeout)

    monkeypatch.setattr(worker.condition, "wait", wait)
    worker.start()
    try:
        assert waiting.wait(10)
    finally:
        owner.close()
    assert not worker.is_alive()


def test_executable_locations_ignore_artificial_line_entries(monkeypatch):
    code = source_code.compile_source(b"pass\n", "worker.py")
    monkeypatch.setattr(
        source_code.dis, "findlinestarts", lambda code: [(0, None), (2, 0), (4, 3)]
    )
    assert source_code.executable_lines(code) == {3}
    assert source_code.adjust_breakpoint_line("worker.py", 1, code) == 3


def test_unexpected_worker_failure_is_logged_reported_and_raised(monkeypatch):
    events = []
    owner = AutoReload(
        Settings(True, interval=0.001),
        None,
        lambda *args: None,
        lambda *args: events.append(args),
    )
    failure = RuntimeError("unexpected test failure")

    def poll():
        raise failure

    monkeypatch.setattr(owner, "poll", poll)
    logged = []
    monkeypatch.setattr(autoreload.log, "swallow_exception", logged.append)
    worker = autoreload._ReloadThread(owner)
    with pytest.raises(RuntimeError) as caught:
        worker.run()
    assert caught.value is failure
    assert logged == ["autoReload observation failed unexpectedly."]
    assert events == [
        ("autoReload: watcher stopped unexpectedly; see debugger log.\n", True)
    ]


def test_source_rebinding_preserves_breakpoint_identity_and_hit_state(
    loaded, monkeypatch
):
    before = b"def value():\n    return 1\n\n\n"
    after = b"def value():\n    x = 2\n\n    return x\n"
    path, module = loaded(before)
    source = Source(str(path))
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(Breakpoint, "_any_site_packages_bps", False)
    monkeypatch.setattr(breakpoints, "_on_breakpoints_changed", lambda: None)
    bp = Breakpoint(123, source, 2, requested_line=4)
    bp.hit_count = 7
    events = []
    enabled = []
    adapter = _BreakpointsHandlers()
    adapter._path_mapper = adapter._source_maps = None
    adapter._goto_targets_map = IDMap(new_dap_id)
    adapter._execution = SimpleNamespace(
        breakpoint_exclusion_reason=lambda source: None,
        source_changed=lambda codes: enabled.extend(codes),
    )
    adapter.channel = SimpleNamespace(send_event=lambda *args: events.append(args))
    linecache.cache[str(path)] = (
        len(before),
        None,
        before.decode().splitlines(True),
        str(path),
    )
    path.write_bytes(after)
    change = prepare_change(str(path), before, after, [module])
    adapter._on_source_changed(change)
    assert module.value() == 2
    assert bp.id == 123 and bp.line == bp.requested_line == 4 and bp.hit_count == 7
    assert bp.verified
    assert [event[0] for event in events] == ["breakpoint"]
    assert events[0][1]["reason"] == "changed"
    assert str(path) not in linecache.cache
    assert enabled == [module.value.__code__]
    assert source_code.adjust_breakpoint_line(str(path), 4) == 4


def test_engine_source_change_rearms_new_and_active_code():
    code = source_code.compile_source(b"def value():\n    return 1\n", "worker.py")
    calls = []
    engine = SimpleNamespace(
        _tracer=SimpleNamespace(
            _trace_paths={}, _invalidate_code_info=lambda: calls.append("invalidate")
        ),
        enable_code_tracing=calls.append,
        on_breakpoints_changed=lambda: calls.append("refresh bindings"),
    )
    TracingEngine.on_source_changed(engine, [code])
    assert calls == ["invalidate", code, code.co_consts[0], "refresh bindings"]
