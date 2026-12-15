# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import linecache
import os
import sys
from types import ModuleType, SimpleNamespace

import pytest

from debugpy.common import messaging
from debugpy.server.adapters import Adapter
from debugpy.server.debugger_properties import DEFAULT_DEBUGGER_PROPERTIES
from debugpy.server.path_mapping import PathMapper
from debugpy.server.source_paths import SourcePaths
from debugpy.server.sources import SourceRegistry
from debugpy.server.tracing import Source, _cvar, tracer as global_tracer


@pytest.fixture
def adapter(monkeypatch):
    adapter = Adapter.__new__(Adapter)
    adapter._tracer = type(global_tracer)()
    adapter._debugger_properties = DEFAULT_DEBUGGER_PROPERTIES
    adapter._path_mapper = None
    adapter._source_paths = None
    adapter._sources = SourceRegistry()
    adapter._is_initialized = True
    adapter._start_request = None
    events = []
    refreshes = []

    def send(event, body=None):
        assert not _cvar._is_owned()
        events.append((event, body))

    def refresh():
        assert not _cvar._is_owned()
        refreshes.append(adapter._tracer.debugger_properties)

    adapter.channel = SimpleNamespace(send_event=send, stream=object())
    monkeypatch.setattr(adapter._tracer._engine, "on_trace_patterns_changed", refresh)
    adapter.events = events
    adapter.refreshes = refreshes
    return adapter


def request(adapter, command, arguments):
    if isinstance(arguments, dict):
        arguments = messaging.MessageDict(None, arguments)
    message = messaging.Request(adapter.channel, 1, command, arguments)
    message.respond = lambda body: setattr(message, "response", body)
    if isinstance(arguments, messaging.MessageDict):
        arguments.message = message
    return message


def update(adapter, arguments):
    return adapter.setDebuggerProperty_request(
        request(adapter, "setDebuggerProperty", arguments)
    )


@pytest.mark.parametrize("arguments", [False, 0, "", [], ["property"]])
def test_nonobject_arguments_fail_without_changing_session(adapter, arguments):
    with pytest.raises(messaging.MessageHandlingError):
        update(adapter, arguments)
    assert adapter._debugger_properties is DEFAULT_DEBUGGER_PROPERTIES
    assert update(adapter, {}) == {}


@pytest.mark.parametrize(
    "arguments",
    [
        {"ideOS": 1},
        {"ideOS": "invalid"},
        {"dontTraceStartPatterns": "not a list"},
        {"dontTraceEndPatterns": [1]},
        {"skipSuspendOnBreakpointException": ["not_loaded.Exception"]},
        {"skipPrintBreakpointException": ["len"]},
        {"multiThreadsSingleNotification": 1},
    ],
)
def test_malformed_supported_updates_are_atomic(adapter, arguments):
    arguments = dict(arguments, NatvisOption={"ignored": True})
    with pytest.raises(messaging.MessageHandlingError):
        update(adapter, arguments)
    assert adapter._debugger_properties is DEFAULT_DEBUGGER_PROPERTIES
    assert adapter._tracer.debugger_properties is DEFAULT_DEBUGGER_PROPERTIES
    assert adapter.refreshes == []


def test_paired_patterns_nulls_clearing_and_idempotence(adapter):
    assert update(adapter, {"dontTraceStartPatterns": ["prefix"]}) == {}
    assert adapter._debugger_properties is DEFAULT_DEBUGGER_PROPERTIES
    arguments = {
        "dontTraceStartPatterns": ["prefix"],
        "dontTraceEndPatterns": ["suffix"],
        "multiThreadsSingleNotification": False,
        "ExtraHostOption": {"anything": 1},
    }
    assert update(adapter, arguments) == {}
    properties = adapter._debugger_properties
    assert properties.dont_trace_start_patterns == (os.path.normcase("prefix"),)
    assert properties.dont_trace_end_patterns == (os.path.normcase("suffix"),)
    assert not adapter._tracer.stop_all_threads_on_suspend
    assert len(adapter.refreshes) == 1
    assert update(adapter, arguments) == {}
    assert update(adapter, {name: None for name in arguments}) == {}
    assert adapter._debugger_properties is properties
    assert len(adapter.refreshes) == 1
    assert (
        update(
            adapter,
            {
                "dontTraceStartPatterns": [],
                "dontTraceEndPatterns": [],
            },
        )
        == {}
    )
    assert not adapter._debugger_properties.has_trace_patterns
    assert len(adapter.refreshes) == 2


def test_invalid_partial_pattern_is_not_silently_ignored(adapter):
    with pytest.raises(messaging.MessageHandlingError):
        update(adapter, {"dontTraceStartPatterns": [False]})
    assert adapter.refreshes == []


def test_exception_names_resolve_only_loaded_namespace_without_user_hooks(
    adapter, monkeypatch
):
    class Metadata(type):
        def __getattribute__(self, name):
            raise AssertionError("Do not invoke user metaclass attribute hooks")

    class Error(Exception, metaclass=Metadata):
        pass

    class Namespace(metaclass=Metadata):
        Raised = Error

    class LoadedModule(ModuleType):
        @property
        def __dict__(self):
            raise AssertionError("Do not invoke user module descriptors")

    module = LoadedModule("debugger_property_test_module")
    module.Namespace = Namespace
    monkeypatch.setitem(sys.modules, module.__name__, module)
    assert (
        update(
            adapter,
            {
                "skipSuspendOnBreakpointException": [
                    "debugger_property_test_module.Namespace.Raised",
                    "builtins.NameError",
                ],
                "skipPrintBreakpointException": [],
            },
        )
        == {}
    )
    properties = adapter._debugger_properties
    assert properties.skip_suspend_on_breakpoint_exception[0] is Error
    assert properties.skip_suspend_on_breakpoint_exception[1] is NameError
    assert properties.skip_print_breakpoint_exception == ()
    assert adapter.refreshes == []


@pytest.mark.parametrize("explicit", [True, False])
def test_explicit_suspension_scope_wins_over_notification_default(adapter, explicit):
    adapter._tracer.stop_all_threads_on_suspend = explicit
    assert update(adapter, {"multiThreadsSingleNotification": not explicit}) == {}
    assert adapter._tracer.stop_all_threads_on_suspend is explicit


def test_unknown_request_is_a_controlled_error(adapter):
    message = request(adapter, "futureUnsupportedCommand", {})
    with pytest.raises(messaging.MessageHandlingError) as raised:
        adapter.request(message)
    assert raised.value.applies_to(message)
    assert update(adapter, {"UnknownHostOption": False}) == {}


@pytest.mark.parametrize("logical", [False, True])
def test_ide_os_preserves_source_references_aliases_and_canonical_identity(
    adapter, tmp_path, monkeypatch, logical
):
    filename = str(tmp_path / "generated.py")
    monkeypatch.setitem(
        linecache.cache, filename, (10, None, ["value = 1\n"], filename)
    )
    mapper = PathMapper(
        [
            {"localRoot": "/client", "remoteRoot": str(tmp_path)},
        ],
        client_os="WINDOWS",
    )
    paths = SourcePaths(mapper) if logical else None
    source = Source(filename)
    if paths is not None:
        paths.register_client(source, "/client/generated.py")
    registry = SourceRegistry(mapper, paths)
    original = registry.source(source)
    registry.drain_events()
    reference = original["sourceReference"]
    adapter._path_mapper, adapter._source_paths, adapter._sources = (
        mapper,
        paths,
        registry,
    )
    assert update(adapter, {"ideOS": "UNIX"}) == {}
    assert adapter._sources is registry
    assert registry.resolve(reference) == source
    assert registry.source(source)["sourceReference"] == reference
    assert registry.source(source)["path"] == "/client/generated.py"
    assert registry.content(reference)[0] == "value = 1\n"
    assert adapter._source_paths is paths
    assert adapter.refreshes == []


@pytest.mark.parametrize("client_os", [None, "UNIX"])
def test_later_explicit_client_os_wins_but_inference_does_not(
    adapter, tmp_path, client_os
):
    assert update(adapter, {"ideOS": "WINDOWS"}) == {}
    arguments = {
        "pathMappings": [{"localRoot": "/client", "remoteRoot": str(tmp_path)}]
    }
    if client_os is not None:
        arguments["clientOS"] = client_os
    assert adapter.attach_request(request(adapter, "attach", arguments)) == {}
    assert adapter._path_mapper.client_os == (client_os or "WINDOWS")
    assert update(adapter, {"ideOS": "WINDOWS"}) == {}
    assert adapter._path_mapper.client_os == "WINDOWS"


def test_path_convention_change_does_not_reresolve_relative_remote_roots(
    tmp_path, monkeypatch
):
    original = tmp_path / "original"
    later = tmp_path / "later"
    original.mkdir()
    later.mkdir()
    monkeypatch.chdir(original)
    mapper = PathMapper([{"localRoot": "/client", "remoteRoot": "."}], "WINDOWS")
    monkeypatch.chdir(later)
    mapper = mapper.with_client_os("UNIX")
    assert mapper.local_to_remote("/client/app.py") == str(original / "app.py")
