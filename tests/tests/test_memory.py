# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import base64
from types import SimpleNamespace

import pytest

from debugpy import server
from debugpy.common import messaging
from debugpy.server import memory
from debugpy.server.adapters import Adapter
from debugpy.server.eval import Value, ValueFormat, VariableContainer
from debugpy.server.tracing import StackFrame, Thread, _cvar, tracer as global_tracer
from tests.tests._frames import fake_frame


@pytest.mark.parametrize(
    "payload,offset,count,expected,unreadable",
    [
        (b"ABCDE", 0, 4096, b"ABCDE", 4091),
        (b"A\0B", 1, 4, b"\0B", 2),
        (b"ABCDE", 1, 2, b"BC", 0),
        (b"", 0, 5, b"", 5),
        (b"ABCDE", 5, 5, b"", 5),
        (b"ABCDE", 100, 5, b"", 5),
        (b"ABCDE", 1, 0, b"", 0),
        (b"ABCDE", -2, 5, b"", 2),
        (b"ABCDE", -10, 5, b"", 5),
        (b"ABCDE", -10, 0, b"", 0),
        (b"ABCDE", 2**53 - 1, 1, b"", 1),
        (b"ABCDE", -(2**53 - 1), 1, b"", 1),
    ],
)
def test_finite_bytes_read(payload, offset, count, expected, unreadable):
    registry = memory.BytesRegistry()
    ref = registry.reference(1, 2, object(), payload)
    record = registry.get(ref)
    response = memory.read(record, offset, count)
    assert base64.b64decode(response["data"]) == expected
    assert response.get("unreadableBytes", 0) == unreadable
    assert int(response["address"], 0) == record.address + offset


def test_limits_deduplication_and_released_budget(monkeypatch):
    monkeypatch.setattr(memory, "MAX_RECORDS", 2)
    monkeypatch.setattr(memory, "MAX_RETAINED_BYTES", 5)
    registry = memory.BytesRegistry()
    token = object()
    payload = b"ABCDE"
    first = registry.reference(1, 2, token, payload)
    assert registry.reference(1, 2, token, payload) == first
    assert registry.reference(2, 3, token, b"X") is None
    assert registry.get(first).value is payload
    empty = registry.reference(2, 3, token, b"")
    assert empty != first
    assert registry.reference(3, 4, token, b"") is None
    assert registry.report_limit()
    assert not registry.report_limit()
    registry.revoke_frames((1,))
    second = registry.reference(3, 4, token, payload)
    assert second not in (first, empty)
    assert registry.get(second).address > registry.get(empty).address
    with pytest.raises(ValueError, match="expired"):
        registry.get(first)
    assert registry.get(empty).value == b""


def test_session_and_owner_isolation():
    registry = memory.BytesRegistry()
    token = object()
    first = registry.reference(1, 2, token, b"")
    other_owner = registry.reference(3, 4, token, b"")
    captured = registry.get(first)
    registry.revoke_thread(2)
    assert registry.get(other_owner).value == b""
    with pytest.raises(ValueError):
        registry.get(first)
    # A read captured before revocation can finish without a frame lookup.
    assert memory.read(captured, 0, 4)["unreadableBytes"] == 4
    registry.close()
    with pytest.raises(ValueError):
        registry.get(other_owner)
    new_session = memory.BytesRegistry()
    assert new_session.reference(1, 2, token, b"") not in (first, other_owner)
    with pytest.raises(ValueError):
        new_session.get(first)


@pytest.fixture
def stopped(monkeypatch):
    monkeypatch.setattr(Thread, "_all", {})
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(VariableContainer, "_all", {})
    tracer = type(global_tracer)()
    monkeypatch.setattr(tracer._engine, "on_execution_state_changed", lambda: None)
    adapter = object.__new__(Adapter)
    adapter._tracer = tracer
    adapter._memory = memory.BytesRegistry()
    adapter._capabilities = {"supportsMemoryReferences": True}
    adapter._source_paths = None
    adapter._source_maps = None
    adapter.channel = SimpleNamespace(send_event=lambda *args: None)
    monkeypatch.setattr(server, "adapter", lambda: adapter)
    frames = []
    for index in range(2):
        thread = Thread(SimpleNamespace(ident=index + 1, name=f"owner-{index}"))
        python_frame = fake_frame()
        token = tracer._begin_stop(
            thread, "breakpoint", python_frame=python_frame, all_threads=False
        )
        tracer._suspended_thread_tokens[thread] = token
        frames.append(StackFrame.from_python_frame(thread, python_frame))
    try:
        yield SimpleNamespace(adapter=adapter, tracer=tracer, frames=frames)
    finally:
        tracer.resume()
        adapter._memory.close()


def test_reference_eligibility_and_retired_frames(stopped):
    adapter = stopped.adapter
    first, _ = stopped.frames

    class BytesSubclass(bytes):
        def __bytes__(self):
            pytest.fail("Memory eligibility must not convert subclasses")

    assert adapter.memory_reference(first, BytesSubclass(b"X")) is None
    assert adapter.memory_reference(first, bytearray(b"X")) is None
    assert adapter.memory_reference(None, b"X") is None
    ref = Value(first, b"", ValueFormat()).__getstate__()["memoryReference"]
    assert adapter._memory.get(ref).value == b""
    adapter._capabilities = {}
    assert adapter.memory_reference(first, b"X") is None
    adapter._capabilities = {"supportsMemoryReferences": False}
    assert adapter.memory_reference(first, b"X") is None
    adapter._capabilities["supportsMemoryReferences"] = True
    first._live_snapshot = True
    assert adapter.memory_reference(first, b"X") is None
    first._live_snapshot = False
    StackFrame.invalidate(first.thread)
    assert adapter.memory_reference(first, b"X") is None
    with pytest.raises(ValueError):
        adapter._memory.get(ref)


def test_selective_frame_invalidation_keeps_retained_frame(stopped):
    adapter = stopped.adapter
    first = stopped.frames[0]
    kept = StackFrame.from_python_frame(first.thread, fake_frame())
    old_ref = adapter.memory_reference(first, b"old frame")
    kept_ref = adapter.memory_reference(kept, b"kept frame")
    StackFrame.invalidate(first.thread, keep=(kept,))
    with pytest.raises(ValueError):
        adapter._memory.get(old_ref)
    assert adapter._memory.get(kept_ref).value == b"kept frame"


@pytest.mark.parametrize("transition", ["resume", "temporary", "manual"])
def test_only_resumed_owner_is_revoked_before_permission(stopped, transition):
    adapter, tracer = stopped.adapter, stopped.tracer
    first, peer = stopped.frames
    ref = adapter.memory_reference(first, b"first")
    peer_ref = adapter.memory_reference(peer, b"peer")
    if transition == "resume":
        tracer.resume(first.thread)
    elif transition == "temporary":
        lease = tracer.resume_other_threads(peer.thread.id)
        tracer.re_suspend_other_threads(lease)
    else:
        tracer.allow_thread_to_run(first.thread.id)
        tracer.disallow_thread_to_run(first.thread.id)
    with pytest.raises(ValueError):
        adapter._memory.get(ref)
    assert adapter._memory.get(peer_ref).value == b"peer"
    if transition != "resume":
        assert adapter.memory_reference(first, b"first") != ref


@pytest.mark.parametrize(
    "changes",
    [
        {"count": True}, {"count": -1}, {"count": 1.0}, {"count": 65537},
        {"offset": False}, {"offset": 1.0}, {"offset": 2**53},
        {"offset": -(2**53)}, {"memoryReference": "0x10000"},
        {"memoryReference": "expired", "count": 0},
        {"memoryReference": None}, {"memoryReference": False}, {"count": None},
    ],
)
def test_invalid_read_has_one_associated_failure(stopped, changes):
    adapter = stopped.adapter
    reference = adapter.memory_reference(stopped.frames[0], b"ABCDE")
    arguments = {"memoryReference": reference, "count": 5, **changes}
    messages = []
    stream = SimpleNamespace(
        name="memory", write_json=messages.append, close=lambda: None
    )
    channel = messaging.JsonMessageChannel(stream, adapter)
    payload = messaging.MessageDict(None, arguments)
    request = messaging.Request(channel, 37, "readMemory", payload)
    payload.message = request
    try:
        request._handle()
        assert len(messages) == 1
        assert messages[0]["request_seq"] == 37
        assert messages[0]["success"] is False
    finally:
        channel.close()


def test_pre_resume_reference_lookup_does_not_hold_lock_during_encoding(
    stopped, monkeypatch
):
    adapter, tracer = stopped.adapter, stopped.tracer
    frame = stopped.frames[0]
    reference = adapter.memory_reference(frame, b"ABCDE")
    original = memory.read

    def read(record, offset, count):
        assert not _cvar._is_owned()
        tracer.resume(frame.thread)
        return original(record, offset, count)

    monkeypatch.setattr(memory, "read", read)
    messages = []
    stream = SimpleNamespace(
        name="memory", write_json=messages.append, close=lambda: None
    )
    channel = messaging.JsonMessageChannel(stream, adapter)
    payload = messaging.MessageDict(
        None, {"memoryReference": reference, "count": 4096}
    )
    request = messaging.Request(channel, 41, "readMemory", payload)
    payload.message = request
    try:
        response = adapter.readMemory_request(request)
        assert response["data"] == "QUJDREU="
        assert response["unreadableBytes"] == 4091
    finally:
        channel.close()
