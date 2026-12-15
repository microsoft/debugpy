# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import gc
import io
import os
import weakref
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from debugpy.common import log, messaging
from debugpy.server import modules as module_registry
from debugpy.server.modules import ModuleRegistry


@pytest.fixture
def module_table(monkeypatch):
    table = {}
    monkeypatch.setattr(module_registry, "sys", SimpleNamespace(modules=table))
    return table


def _frame_for(namespace, filename="<module-registry-test>"):
    code = compile(
        "from inspect import currentframe\ncaptured_frame = currentframe()\n",
        filename,
        "exec",
    )
    exec(code, namespace)
    return namespace.pop("captured_frame")


@pytest.mark.parametrize("entries", [(), (("pending", None),)])
def test_no_completed_imports(module_table, entries):
    module_table.update(entries)
    assert ModuleRegistry().loaded_modules() == []


def test_stable_ids_after_reordering_removal_and_import(module_table):
    module_table.update(first=ModuleType("first"), second=ModuleType("second"))
    registry = ModuleRegistry()
    original = {item["name"]: item for item in registry.loaded_modules()}

    module_table["first"] = module_table.pop("first")
    assert registry.loaded_modules() == [original["second"], original["first"]]
    del module_table["first"]
    assert registry.loaded_modules() == [original["second"]]
    module_table["late"] = ModuleType("late")
    after_import = {item["name"]: item for item in registry.loaded_modules()}
    assert after_import["second"] == original["second"]
    assert after_import["late"]["id"] > max(item["id"] for item in original.values())
    assert registry.get(original["first"]["id"]) == original["first"]


def test_same_module_reinserted_after_removal(module_table):
    module = ModuleType("example")
    module_table["example"] = module
    registry = ModuleRegistry()
    (original,) = registry.loaded_modules()
    del module_table["example"]
    assert registry.loaded_modules() == []
    module_table["example"] = module
    assert registry.loaded_modules() == [original]
    assert registry.for_frame(_frame_for(vars(module))) == original


def test_registry_does_not_retain_unloaded_modules(module_table):
    module = ModuleType("example")
    module_table["example"] = module
    module_ref = weakref.ref(module)
    registry = ModuleRegistry()
    (description,) = registry.loaded_modules()
    del module_table["example"]
    del module
    gc.collect()
    assert module_ref() is None
    assert registry.loaded_modules() == []
    assert registry.get(description["id"]) == description


def test_replacement_with_same_name_and_path_gets_new_id(module_table):
    original = ModuleType("example")
    original.__file__ = "same.py"
    old_frame = _frame_for(vars(original))
    module_table["example"] = original
    registry = ModuleRegistry()
    (old_description,) = registry.loaded_modules()
    replacement = ModuleType("example")
    replacement.__file__ = original.__file__
    module_table["example"] = replacement
    (new_description,) = registry.loaded_modules()
    assert new_description["id"] > old_description["id"]
    assert new_description["name"] == old_description["name"]
    assert new_description["path"] == old_description["path"]
    assert registry.for_frame(old_frame) is None
    assert registry.for_frame(_frame_for(vars(replacement))) == new_description
    assert registry.get(old_description["id"]) == old_description
    assert registry.get(new_description["id"]) == new_description


def test_registries_are_independent(module_table):
    module_table.update(first=ModuleType("first"), second=ModuleType("second"))
    registry = ModuleRegistry()
    first, second = registry.loaded_modules()
    del module_table["first"]
    independent_registry = ModuleRegistry()
    (independent,) = independent_registry.loaded_modules()
    assert independent["name"] == second["name"]
    assert independent["id"] == first["id"]
    assert independent["id"] != second["id"]
    assert registry.get(second["id"]) == second
    assert independent_registry.get(independent["id"]) == independent


@pytest.mark.parametrize("attributes", [{}, {"__file__": "different.py"}])
def test_frame_association_uses_exact_globals_not_filename(module_table, attributes):
    module = ModuleType("example")
    vars(module).update(attributes)
    module_table["example"] = module
    frame = _frame_for(vars(module))
    registry = ModuleRegistry()
    description = registry.for_frame(frame)
    assert description["name"] == "example"
    assert type(description["id"]) is int
    assert description["id"] > 0
    assert registry.loaded_modules() == [description]
    assert registry.get(description["id"]) == description
    assert registry.for_frame(frame) == description


@pytest.mark.parametrize(
    "namespace",
    [
        {},
        {"__name__": None},
        {"__name__": 42},
        {"__name__": []},
        {"__name__": ""},
        {"__name__": "missing"},
        {"__name__": "pending"},
    ],
)
def test_unreliable_globals_have_no_module(module_table, namespace):
    module_table["pending"] = None
    registry = ModuleRegistry()
    assert registry.for_frame(_frame_for(dict(namespace))) is None
    assert registry.loaded_modules() == []


def test_copied_globals_with_matching_filename_have_no_module(module_table):
    module = ModuleType("example")
    module.__file__ = os.path.abspath("same.py")
    module_table["example"] = module
    frame = _frame_for(dict(vars(module)), filename=module.__file__)
    assert ModuleRegistry().for_frame(frame) is None


def test_frame_association_ignores_objects_without_globals(module_table):
    module_table["opaque"] = object()
    frame = _frame_for({"__name__": "opaque"})
    assert ModuleRegistry().for_frame(frame) is None


@pytest.mark.parametrize("globals_name", ["__main__", "__mp_main__"])
def test_multiprocessing_alias_uses_main_id(module_table, globals_name):
    main = ModuleType(globals_name)
    module_table.update({"__mp_main__": main, "__main__": main})
    registry = ModuleRegistry()
    from_frame = registry.for_frame(_frame_for(vars(main)))
    assert from_frame["name"] == "__main__"
    assert registry.loaded_modules() == [from_frame]
    assert registry.get(from_frame["id"]) == from_frame


def test_distinct_multiprocessing_module_is_not_an_alias(module_table):
    main = ModuleType("__main__")
    other = ModuleType("__mp_main__")
    module_table.update({"__main__": main, "__mp_main__": other})
    registry = ModuleRegistry()
    descriptions = {item["name"]: item for item in registry.loaded_modules()}
    assert set(descriptions) == {"__main__", "__mp_main__"}
    assert descriptions["__main__"]["id"] != descriptions["__mp_main__"]["id"]
    assert registry.for_frame(_frame_for(vars(other))) == descriptions["__mp_main__"]


def test_spawn_alias_does_not_inspect_custom_namespace(module_table):
    class CustomNamespace(dict):
        def values(self):
            pytest.fail("Module association must not invoke namespace hooks")

    class CustomMain:
        @property
        def __dict__(self):
            return CustomNamespace()

    main = CustomMain()
    module_table.update({"__main__": main, "__mp_main__": main})
    frame = _frame_for({"__name__": "__mp_main__"})
    assert ModuleRegistry().for_frame(frame) is None


@pytest.mark.parametrize("by_name", [False, True])
@pytest.mark.parametrize(
    "definition, invocation",
    [
        ("def target():\n    return currentframe()\n", "target()"),
        (
            "from functools import lru_cache\n"
            "@lru_cache()\n"
            "def target():\n    return currentframe()\n",
            "target()",
        ),
        (
            "from functools import cache\n"
            "@cache\n"
            "def target():\n    return currentframe()\n",
            "target()",
        ),
        (
            "from functools import cache, lru_cache\n"
            "@lru_cache()\n@cache\n"
            "def target():\n    return currentframe()\n",
            "target()",
        ),
        (
            "decorator_globals = {}\n"
            "exec('from functools import wraps\\n"
            "def decorate(func):\\n"
            "    @wraps(func)\\n"
            "    def wrapper():\\n"
            "        return func()\\n"
            "    return wrapper\\n', decorator_globals)\n"
            "@decorator_globals['decorate']\n"
            "def target():\n    return currentframe()\n",
            "target()",
        ),
        (
            "class Worker:\n    def target(self):\n        return currentframe()\n",
            "Worker().target()",
        ),
        (
            "from functools import cache\n"
            "class Worker:\n    @classmethod\n    @cache\n"
            "    def target(cls):\n        return currentframe()\n",
            "Worker.target()",
        ),
        (
            "class Worker:\n    @staticmethod\n"
            "    def target():\n        return currentframe()\n",
            "Worker.target()",
        ),
        (
            "class Worker:\n    @classmethod\n"
            "    def target(cls):\n        return currentframe()\n",
            "Worker.target()",
        ),
        (
            "class Worker:\n    @property\n"
            "    def target(self):\n        return currentframe()\n",
            "Worker().target",
        ),
        (
            "class Worker:\n    class Nested:\n"
            "        def target(self):\n            return currentframe()\n"
            "Worker.cycle = Worker\n",
            "Worker.Nested().target()",
        ),
        (
            "class Meta(type):\n"
            "    def __getattribute__(self, name):\n"
            "        if name == '__dict__':\n"
            "            raise AssertionError('Do not invoke metaclass hooks')\n"
            "        return super().__getattribute__(name)\n"
            "class Worker(metaclass=Meta):\n"
            "    def target(self):\n        return currentframe()\n",
            "Worker().target()",
        ),
    ],
    ids=[
        "function", "lru-cache", "cache", "stacked-cache", "wraps", "method",
        "cached-classmethod", "staticmethod", "classmethod", "property", "nested",
        "metaclass",
    ],
)
def test_spawned_main_module_events(
    module_event_handler, module_table, tmp_path, monkeypatch, by_name,
    definition, invocation,
):
    import multiprocessing.spawn as spawn

    path = tmp_path / "spawn_metadata_probe.py"
    path.write_text("from inspect import currentframe\n" + definition, encoding="utf-8")
    module_table["__main__"] = ModuleType("__main__")
    monkeypatch.setattr(spawn, "sys", SimpleNamespace(modules=module_table))
    monkeypatch.setattr(spawn, "old_main_modules", [])
    monkeypatch.syspath_prepend(str(tmp_path))
    if by_name:
        spawn._fixup_main_from_name(path.stem)
    else:
        spawn._fixup_main_from_path(str(path))
    main = module_table["__main__"]
    assert module_table["__mp_main__"] is main
    frame = eval(invocation, vars(main))
    assert frame.f_globals is not vars(main)

    handler = module_event_handler
    registry = handler._modules
    description = registry.for_frame(frame)
    assert description is not None
    assert description["name"] == "__main__"
    listed = {item["name"]: item for item in registry.loaded_modules()}
    assert "__mp_main__" not in listed
    assert listed["__main__"] == description
    events = []
    monkeypatch.setattr(
        handler.channel, "send_event", lambda name, body: events.append((name, body))
    )
    frames = [{"moduleId": description["id"]}]
    handler._send_new_module_events(frames)
    handler._send_new_module_events(frames)
    assert events == [("module", {"reason": "new", "module": description})]
    assert registry.for_frame(frame) == description

    # Neither another namespace copy nor a replacement main owns these functions.
    copied_frame = _frame_for(dict(frame.f_globals), filename=str(path))
    assert registry.for_frame(copied_frame) is None
    replacement = ModuleType("__mp_main__")
    replacement.__file__ = str(path)
    module_table.update({"__main__": replacement, "__mp_main__": replacement})
    assert registry.for_frame(frame) is None


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("cycle_length", [1, 2])
def test_spawn_wrapper_cycles_do_not_prove_ownership(module_table, cached, cycle_length):
    from functools import lru_cache

    namespace = {"__name__": "__mp_main__"}
    frame = _frame_for(namespace)
    main = ModuleType("__mp_main__")
    vars(main).update(namespace)
    wrappers = []
    for _ in range(cycle_length):
        def wrapper():
            pass

        wrappers.append(lru_cache()(wrapper) if cached else wrapper)
    for index, wrapper in enumerate(wrappers):
        wrapper.__wrapped__ = wrappers[(index + 1) % cycle_length]
    main.target = wrappers[0]
    module_table.update({"__main__": main, "__mp_main__": main})
    assert ModuleRegistry().for_frame(frame) is None


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("has_wrapped", [False, True])
def test_spawn_wrapped_function_ignores_dict_hooks(module_table, cached, has_wrapped):
    from functools import lru_cache

    class CustomDict(dict):
        def get(self, *args):
            pytest.fail("Wrapper inspection must not invoke dictionary overrides")

        def items(self):
            pytest.fail("Wrapper inspection must not invoke dictionary overrides")

    class CustomKey:
        def __hash__(self):
            return hash("__wrapped__")

        def __eq__(self, other):
            pytest.fail("Wrapper inspection must not compare custom dictionary keys")

    namespace = {"__name__": "__mp_main__"}
    exec("def target():\n    pass\n", namespace)
    frame = _frame_for(namespace)
    main = ModuleType("__mp_main__")

    def wrapper():
        pass

    if cached:
        wrapper = lru_cache()(wrapper)
    wrapper.__dict__ = CustomDict(
        {"__wrapped__": namespace["target"]} if has_wrapped else {CustomKey(): None}
    )
    main.target = wrapper
    module_table.update({"__main__": main, "__mp_main__": main})
    description = ModuleRegistry().for_frame(frame)
    if has_wrapped:
        assert description["name"] == "__main__"
    else:
        assert description is None


def test_spawn_wrapper_lookup_does_not_invoke_user_attributes(module_table):
    class CustomWrapper:
        def __getattribute__(self, name):
            pytest.fail("Wrapper inspection must not invoke user attribute hooks")

        @property
        def __wrapped__(self):
            pytest.fail("Wrapper inspection must not invoke user descriptors")

    main = ModuleType("__mp_main__")
    main.target = CustomWrapper()
    module_table.update({"__main__": main, "__mp_main__": main})
    frame = _frame_for({"__name__": "__mp_main__"})
    assert ModuleRegistry().for_frame(frame) is None


@pytest.mark.parametrize(
    "attributes, expected",
    [
        ({}, {}),
        ({"__file__": None, "__version__": None}, {}),
        ({"__file__": 42}, {}),
        ({"__version__": ""}, {}),
        ({"__version__": 7}, {"version": "7"}),
        (
            {"__file__": os.path.join("pkg", "caf\u00e9.py"), "__version__": "1.2"},
            {
                "path": os.path.abspath(os.path.join("pkg", "caf\u00e9.py")),
                "version": "1.2",
            },
        ),
        (
            {"__file__": Path("pkg") / "module.py"},
            {"path": os.path.abspath(os.path.join("pkg", "module.py"))},
        ),
        ({"__file__": b"module.py"}, {"path": os.path.abspath("module.py")}),
    ],
)
def test_module_metadata(module_table, attributes, expected):
    module = ModuleType("example")
    vars(module).update(attributes)
    module_table["example"] = module
    registry = ModuleRegistry()
    (description,) = registry.loaded_modules()
    assert type(description["id"]) is int
    assert description["id"] > 0
    assert description == dict(expected, id=description["id"], name="example")
    assert registry.get(description["id"]) == description


def test_metadata_refresh_preserves_identity(module_table):
    module = ModuleType("example")
    module.__file__ = "old.py"
    module.__version__ = "1.0"
    module_table["example"] = module
    registry = ModuleRegistry()
    (original,) = registry.loaded_modules()
    del module.__file__
    module.__version__ = "2.0"
    (refreshed,) = registry.loaded_modules()
    assert refreshed == {"id": original["id"], "name": "example", "version": "2.0"}
    assert registry.get(original["id"]) == refreshed


@pytest.mark.parametrize("base", [object, str, int])
def test_module_versions_do_not_invoke_user_code(module_table, base):
    class UnsafeType(type):
        def __eq__(self, other):
            pytest.fail("Module metadata must not call metaclass comparisons")

    class UnsafeVersion(base, metaclass=UnsafeType):
        def __bool__(self):
            pytest.fail("Module metadata must not call user-defined __bool__")

        def __str__(self):
            pytest.fail("Module metadata must not call user-defined __str__")

    module = ModuleType("example")
    module.__version__ = "1.0"
    module_table["example"] = module
    frame = _frame_for(vars(module))
    registry = ModuleRegistry()
    original = registry.for_frame(frame)
    module.__version__ = UnsafeVersion()
    output = io.StringIO()
    with log.LogFile("module-version", output, close_file=False):
        description = registry.for_frame(frame)
        assert registry.loaded_modules() == [description]
    assert description == {"id": original["id"], "name": "example"}
    assert registry.get(original["id"]) == description
    assert "Skipping non-scalar version" in output.getvalue()


def test_unrepresentable_integer_version_is_omitted(module_table):
    import sys

    limit = getattr(sys, "get_int_max_str_digits", lambda: 0)()
    if not limit:
        pytest.skip("Integer conversion limit is not enabled")
    module = ModuleType("example")
    module.__version__ = 10 ** limit
    module_table["example"] = module
    output = io.StringIO()
    with log.LogFile("module-version", output, close_file=False):
        (description,) = ModuleRegistry().loaded_modules()
    assert "version" not in description
    assert "Skipping unrepresentable version" in output.getvalue()


@pytest.fixture
def module_event_handler(module_table):
    from debugpy.server.adapters._inspection import _InspectionHandlers
    from debugpy.server.tracing import tracer

    module_table.update(
        first=ModuleType("first"),
        second=ModuleType("second"),
        third=ModuleType("third"),
    )
    handler = _InspectionHandlers()
    handler._tracer = tracer
    handler._modules = ModuleRegistry()
    handler._reported_modules = set()
    stream = messaging.JsonIOStream(io.BytesIO(), io.BytesIO(), "module-events")
    handler.channel = messaging.JsonMessageChannel(stream)
    try:
        yield handler
    finally:
        handler.channel.close()


@pytest.mark.parametrize("sent_before_disconnect", [0, 1])
def test_module_event_disconnect_does_not_escape_request(
    module_event_handler, monkeypatch, sent_before_disconnect
):
    handler = module_event_handler
    module_ids = [module["id"] for module in handler._modules.loaded_modules()]
    frames = [{"moduleId": module_id} for module_id in module_ids]
    attempted = []
    send_event = handler.channel.send_event

    def disconnect_during_send(event, body):
        module_id = body["module"]["id"]
        assert module_id not in handler._reported_modules
        attempted.append(module_id)
        if len(attempted) == sent_before_disconnect + 1:
            handler.channel.close()
        send_event(event, body)

    monkeypatch.setattr(handler.channel, "send_event", disconnect_during_send)

    def stack_trace_request(request):
        handler._send_new_module_events(frames)
        return {"stackFrames": frames, "totalFrames": len(frames)}

    handler.channel.handlers = SimpleNamespace(stackTrace_request=stack_trace_request)
    request = messaging.Request(handler.channel, 1, "stackTrace", {})
    output = io.StringIO()
    with log.LogFile("module-events", output, close_file=False):
        request._handle()

    assert attempted == module_ids[: sent_before_disconnect + 1]
    assert handler._reported_modules == set(module_ids[:sent_before_disconnect])
    assert "Closing channel after failure to send module event" in output.getvalue()


@pytest.mark.parametrize("error_type", [ConnectionResetError, BrokenPipeError])
@pytest.mark.parametrize("operation", ["write", "flush"])
@pytest.mark.parametrize("sent_before_disconnect", [0, 1])
@pytest.mark.parametrize("close_fails", [False, True])
def test_module_event_writer_failure_does_not_escape_request(
    module_event_handler, monkeypatch, error_type, operation, sent_before_disconnect,
    close_fails,
):
    class FailingWriter(io.BytesIO):
        sent = 0
        failures = 0

        def write(self, data):
            if operation == "write" and self.sent == sent_before_disconnect:
                self.failures += 1
                raise error_type("adapter disconnected during write")
            return super().write(data)

        def flush(self):
            if operation == "flush" and self.sent == sent_before_disconnect:
                self.failures += 1
                raise error_type("adapter disconnected during flush")
            super().flush()
            self.sent += 1

        def close(self):
            if self.closed:
                return
            super().close()
            if close_fails:
                raise error_type("adapter disconnected during close")

    handler = module_event_handler
    writer = FailingWriter()
    monkeypatch.setattr(handler.channel.stream, "_writer", writer)
    module_ids = [module["id"] for module in handler._modules.loaded_modules()]
    frames = [{"moduleId": module_id} for module_id in module_ids]

    def stack_trace_request(request):
        handler._send_new_module_events(frames)
        return {"stackFrames": frames, "totalFrames": len(frames)}

    handler.channel.handlers = SimpleNamespace(stackTrace_request=stack_trace_request)
    request = messaging.Request(handler.channel, 1, "stackTrace", {})
    output = io.StringIO()
    with log.LogFile("module-events", output, close_file=False):
        request._handle()
    assert writer.closed
    assert writer.failures == 1
    assert handler._reported_modules == set(module_ids[:sent_before_disconnect])
    assert "Closing channel after failure to send module event" in output.getvalue()
    if close_fails:
        assert "I/O error closing channel after module event failure" in output.getvalue()


@pytest.mark.parametrize(
    "same_stream, error_type",
    [(False, ConnectionResetError), (False, None), (True, RuntimeError)],
)
def test_module_event_unrelated_stream_errors_propagate(
    module_event_handler, monkeypatch, same_stream, error_type
):
    handler = module_event_handler
    stream = handler.channel.stream if same_stream else object()
    error = (
        messaging.NoMoreMessages(stream=stream)
        if error_type is None else
        messaging.JsonIOError(stream=stream, cause=error_type("unrelated error"))
    )

    def send_event(event, body):
        raise error

    monkeypatch.setattr(handler.channel, "send_event", send_event)
    module = handler._modules.loaded_modules()[0]
    with pytest.raises(type(error)) as exc_info:
        handler._send_new_module_events([{"moduleId": module["id"]}])
    assert exc_info.value is error
    assert not handler.channel.stream._closed
    assert not handler._reported_modules


def test_module_events_deduplicated_and_reported_after_send(
    module_event_handler, monkeypatch
):
    handler = module_event_handler
    modules = handler._modules.loaded_modules()
    sent = []

    def send_event(event, body):
        assert body["module"]["id"] not in handler._reported_modules
        sent.append((event, body))

    monkeypatch.setattr(handler.channel, "send_event", send_event)
    frames = [{}, {"moduleId": None}] + [
        {"moduleId": module["id"]} for module in modules for _ in range(2)
    ]
    handler._send_new_module_events(frames)
    handler._send_new_module_events(frames)

    assert sent == [("module", {"reason": "new", "module": module}) for module in modules]
    assert handler._reported_modules == {module["id"] for module in modules}


@pytest.mark.parametrize("error", [RuntimeError("invalid event"), OSError("write failed")])
def test_module_event_unexpected_errors_propagate(
    module_event_handler, monkeypatch, error
):
    handler = module_event_handler
    modules = handler._modules.loaded_modules()
    attempted = []

    def send_event(event, body):
        attempted.append(body["module"]["id"])
        raise error

    monkeypatch.setattr(handler.channel, "send_event", send_event)
    with pytest.raises(type(error)) as exc_info:
        handler._send_new_module_events(
            [{"moduleId": module["id"]} for module in modules]
        )

    assert exc_info.value is error
    assert attempted == [modules[0]["id"]]
    assert handler._reported_modules == set()


def test_non_weakref_module_does_not_break_inspection(
    module_event_handler, module_table, monkeypatch
):
    from debugpy.server.tracing.frames import StackFrame, Thread

    handler = module_event_handler
    expected_modules = handler._modules.loaded_modules()
    module = SimpleNamespace(__name__="namespace", __file__="namespace.py")
    module_table["namespace"] = module
    python_frame = _frame_for(vars(module))
    original_globals = vars(module).copy()
    monkeypatch.setattr(Thread, "_all", {})
    monkeypatch.setattr(StackFrame, "_all", {})
    thread = Thread(SimpleNamespace(ident=None, name="module-inspection"))
    thread.current_frame = python_frame
    frame = StackFrame.from_python_frame(thread, python_frame)
    thread._cached_stack = [frame]
    monkeypatch.setattr(Thread, "get", lambda thread_id: thread)
    handler._path_mapper = None
    handler.channel.handlers = handler

    modules_request = messaging.Request(
        handler.channel, 1, "modules", messaging.MessageDict(None, {})
    )
    modules_request._handle()
    assert modules_request.response.body == {
        "modules": expected_modules,
        "totalModules": len(expected_modules),
    }

    stack_request = messaging.Request(
        handler.channel, 2, "stackTrace", messaging.MessageDict(None, {"threadId": 1})
    )
    stack_request._handle()
    (frame_data,) = stack_request.response.body["stackFrames"]
    assert frame_data["line"] == python_frame.f_lineno
    assert "moduleId" not in frame_data
    assert handler._reported_modules == set()
    assert vars(module) == original_globals
    assert handler._modules.loaded_modules() == expected_modules


def test_non_weakref_module_is_not_retained(module_table):
    payload = ModuleType("payload")
    payload_ref = weakref.ref(payload)
    module_table["namespace"] = SimpleNamespace(__name__="namespace", payload=payload)
    registry = ModuleRegistry()
    assert registry.loaded_modules() == []
    del module_table["namespace"]
    del payload
    gc.collect()
    assert payload_ref() is None
