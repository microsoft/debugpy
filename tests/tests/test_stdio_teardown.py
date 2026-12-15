# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import io
import os
import subprocess
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from debugpy.common import json, messaging
from tests.debug.session import Session
from tests.debug import session as session_module

pytestmark = pytest.mark.timeout(10)


def send_event(fd, name):
    body = json.dumps({"seq": 1, "type": "event", "event": name}).encode("utf-8")
    os.write(fd, f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body)


def join_channel(channel):
    # Cleanup must also be bounded when running these tests against the old API.
    for thread in (channel._parser_thread, channel._handler_thread):
        if thread is not None:
            thread.join(1)
            assert not thread.is_alive(), f"cleanup incomplete: {thread.name}"


def test_channel_close_does_not_hold_state_lock():
    entered = threading.Event()
    release = threading.Event()
    stream = Mock(name="transport")

    def close():
        entered.set()
        assert release.wait(2)

    stream.close.side_effect = close
    channel = messaging.JsonMessageChannel(stream)
    closer = threading.Thread(target=channel.close, daemon=True)
    closer.start()
    try:
        assert entered.wait(1)
        acquired = channel._lock.acquire(timeout=0.1)
        if acquired:
            channel._lock.release()
        assert acquired, "blocking transport closure retained the channel state lock"
    finally:
        release.set()
        closer.join(1)
        assert not closer.is_alive()
    channel.close()
    stream.close.assert_called_once_with()


def test_channel_close_rejects_sends_before_transport_cleanup_finishes():
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    errors = []
    stream = Mock()
    stream.close.side_effect = lambda: (entered.set(), release.wait(2))
    channel = messaging.JsonMessageChannel(stream, name="closing transport")

    def send():
        try:
            channel.send_request("too late")
        except messaging.NoMoreMessages as exc:
            errors.append(exc)
        finally:
            finished.set()

    closer = threading.Thread(target=channel.close, daemon=True)
    sender = threading.Thread(target=send, daemon=True)
    closer.start()
    try:
        assert entered.wait(1)
        sender.start()
        assert finished.wait(0.5), "transport cleanup blocked a new sender"
        assert len(errors) == 1, "a closed channel accepted a new request"
        assert not channel._sent_requests
        stream.write_json.assert_not_called()
    finally:
        release.set()
        closer.join(1)
        if sender.ident is not None:
            sender.join(1)
        assert not closer.is_alive()
        assert not sender.is_alive()


def test_eof_drains_already_queued_events():
    entered = threading.Event()
    release = threading.Event()
    events = []
    read_fd, write_fd = os.pipe()
    stream = messaging.JsonIOStream(
        os.fdopen(read_fd, "rb"), io.BytesIO(), "trailing events"
    )

    def event(message):
        events.append(message.event)
        if message.event == "first":
            entered.set()
            assert release.wait(2)

    channel = messaging.JsonMessageChannel(
        stream, messaging.MessageHandlers(event=event)
    )
    channel.start()
    try:
        send_event(write_fd, "first")
        assert entered.wait(1)
        send_event(write_fd, "trailing")
        os.close(write_fd)
        write_fd = None
        channel._parser_thread.join(1)
        assert not channel._parser_thread.is_alive()
        # The trailing event is queued, but cannot run until after parser EOF.
        release.set()
        join_channel(channel)
        assert events == ["first", "trailing"]
    finally:
        release.set()
        if write_fd is not None:
            os.close(write_fd)
        join_channel(channel)
        channel.close()


def test_channel_wait_uses_one_deadline_for_both_threads(monkeypatch):
    clock = SimpleNamespace(now=0.0)
    clock.monotonic = lambda: clock.now
    monkeypatch.setattr(messaging, "time", clock, raising=False)
    joins = []

    class Thread:
        def __init__(self, name, alive):
            self.name = name
            self.alive = alive

        def join(self, timeout=None):
            joins.append(timeout)
            clock.now += 0.2 if self.name == "parser" else timeout

        def is_alive(self):
            return self.alive

    channel = messaging.JsonMessageChannel(Mock())
    channel._parser_thread = Thread("parser", False)
    channel._handler_thread = Thread("handler", True)
    try:
        with pytest.raises(TimeoutError, match="handler"):
            channel.wait(timeout=0.5)
    except TypeError as exc:
        assert False, f"wait() must support a bounded deadline: {exc}"
    assert joins == pytest.approx([0.5, 0.3])
    assert clock.now == pytest.approx(0.5)


def test_close_write_delivers_eof_and_preserves_trailing_messages():
    read_fd, peer_write = os.pipe()
    peer_read, write_fd = os.pipe()
    stream = messaging.JsonIOStream(
        os.fdopen(read_fd, "rb"), os.fdopen(write_fd, "wb"), "duplex pipes"
    )
    eof = threading.Event()
    events = []
    channel = messaging.JsonMessageChannel(
        stream,
        messaging.MessageHandlers(event=lambda event: events.append(event.event)),
    )

    def read_eof():
        with os.fdopen(peer_read, "rb") as reader:
            if reader.read() == b"":
                eof.set()

    peer = threading.Thread(target=read_eof, daemon=True)
    peer.start()
    channel.start()
    try:
        assert hasattr(stream, "close_write"), "stdio needs independent write-side EOF"
        stream.close_write()
        stream.close_write()
        assert eof.wait(1), "peer did not receive write-side EOF"
        assert not stream._reader.closed
        send_event(peer_write, "trailing")
        os.close(peer_write)
        peer_write = None
        channel.wait(timeout=1)
        assert events == ["trailing"]
    finally:
        if peer_write is not None:
            os.close(peer_write)
        join_channel(channel)
        channel.close()
        peer.join(1)
        assert not peer.is_alive()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows pipe semantics")
def test_windows_pipe_preserves_buffered_bytes_and_distinguishes_empty_from_eof():
    entered = threading.Event()
    finished = threading.Event()

    class Reader(io.FileIO):
        def readinto(self, buffer):
            entered.set()
            return super().readinto(buffer)

    read_fd, write_fd = os.pipe()
    reader = io.BufferedReader(Reader(read_fd, "rb"))
    os.write(write_fd, b"cached")
    assert reader.peek(1) == b"cached"
    entered.clear()
    stream = messaging.JsonIOStream(reader, io.BytesIO(), "cached pipe")
    results = []
    errors = []

    def read():
        try:
            results.append(stream._pipe_reader.read(1))
        except Exception as exc:
            errors.append(exc)
        finally:
            finished.set()

    thread = threading.Thread(target=read, daemon=True)
    try:
        assert stream._pipe_reader is not None, "Windows pipes need cancellable reads"
        assert stream._pipe_reader.read(6) == b"cached"
        thread.start()
        assert entered.wait(1)
        assert not finished.wait(0.05), "an empty open pipe was mistaken for EOF"
        os.write(write_fd, b"x")
        assert finished.wait(1)
        assert not errors
        assert results == [b"x"]
        os.close(write_fd)
        write_fd = None
        assert stream._pipe_reader.read(1) == b""
    finally:
        if write_fd is not None:
            os.close(write_fd)
        if thread.ident is not None:
            thread.join(1)
            assert not thread.is_alive()
        stream.close()


@pytest.fixture
def session(tmpdir):
    session = Session.__new__(Session)
    session.id = 164
    session.channel = None
    session.timeline = Mock(is_frozen=False)
    session.adapter = None
    session.debuggee = None
    session._adapter_tracker = None
    session.adapter_endpoints = None
    session.expected_exit_code = None
    session.log_dir = tmpdir / "logs"
    session.backchannel = Mock()
    session.wait_for_exit = Mock()
    session.wait_for_terminated = Mock()
    session.request = Mock()
    session.CHANNEL_CLOSE_TIMEOUT = 1
    return session


def test_disconnect_response_callback_only_records_response(session):
    channel = session.channel = Mock()
    request = SimpleNamespace(command="disconnect")
    response = object()
    session._process_response(request, response)
    session.timeline.record_response.assert_called_once_with(
        request, response, block=False
    )
    channel.close.assert_not_called()
    channel.wait.assert_not_called()


@pytest.mark.parametrize("shared_reader_writer", [False, True], ids=["stdio", "socket"])
def test_disconnect_half_closes_only_separate_writer(session, shared_reader_writer):
    stream = SimpleNamespace(
        _shared_reader_writer=shared_reader_writer, close_write=Mock()
    )
    session.channel = Mock(stream=stream)

    session.disconnect()

    if shared_reader_writer:
        stream.close_write.assert_not_called()
    else:
        stream.close_write.assert_called_once_with()


@pytest.mark.parametrize("shared_reader_writer", [False, True], ids=["stdio", "socket"])
def test_completed_disconnect_retirement_is_not_repeated_by_teardown(
    session, shared_reader_writer
):
    stream = SimpleNamespace(
        _shared_reader_writer=shared_reader_writer, close_write=Mock()
    )
    channel = session.channel = Mock(stream=stream)
    debuggee = session.debuggee = Mock()

    session.request("disconnect", {"terminateDebuggee": False})
    session.wait_for_terminated()
    session.disconnect(force=True)
    assert session.channel is None
    session.__exit__(None, None, None)

    session.request.assert_called_once_with("disconnect", {"terminateDebuggee": False})
    session.wait_for_terminated.assert_called_once_with()
    channel.wait.assert_called_once_with(timeout=session.CHANNEL_CLOSE_TIMEOUT)
    channel.close.assert_called_once_with()
    stream.close_write.assert_not_called()
    debuggee.kill.assert_not_called()
    session.timeline.close.assert_called_once_with()


def test_disconnect_retains_channel_until_threads_are_joined(session):
    channel = session.channel = Mock()
    channel.wait.side_effect = TimeoutError("handler still alive")
    with pytest.raises(TimeoutError, match="handler"):
        session.disconnect(force=True)
    assert session.channel is channel

    channel.wait.side_effect = None
    session.disconnect(force=True)
    assert session.channel is None


def test_teardown_preserves_unreaped_adapter_identity(session, monkeypatch):
    adapter = session.adapter = Mock(pid=1234, returncode=None)
    adapter.poll.return_value = None
    adapter.wait.side_effect = subprocess.TimeoutExpired("owned adapter", 5)
    unregister = Mock()
    monkeypatch.setattr(session_module.watchdog, "unregister_spawn", unregister)

    with pytest.raises(RuntimeError, match="Timed out"):
        session.__exit__(None, None, None)

    assert session.adapter is adapter
    assert adapter.returncode is None, "unreaped adapter was reported as exited"
    assert adapter.wait.call_args_list[0].kwargs == {"timeout": 30}
    assert adapter.wait.call_args_list[1].kwargs == {"timeout": 5}
    adapter.kill.assert_called_once_with()
    unregister.assert_not_called()
    assert session.backchannel is None


def test_session_stdio_shutdown_drains_after_peer_eof(session):
    session.CHANNEL_SHUTDOWN_TIMEOUT = 3
    events = []
    read_fd, peer_write = os.pipe()
    peer_read, write_fd = os.pipe()
    stream = messaging.JsonIOStream(
        os.fdopen(read_fd, "rb"), os.fdopen(write_fd, "wb"), "test-owned stdio"
    )
    channel = session.channel = messaging.JsonMessageChannel(
        stream,
        messaging.MessageHandlers(event=lambda event: events.append(event.event)),
    )

    def send_trailing_event():
        with (
            os.fdopen(peer_read, "rb") as reader,
            os.fdopen(peer_write, "wb") as writer,
        ):
            assert reader.read() == b""
            send_event(writer.fileno(), "trailing")

    debuggee = session.debuggee = Mock(pid=5678, returncode=None)
    peer = threading.Thread(target=send_trailing_event, daemon=True)
    channel.start()
    peer.start()
    try:
        with session:
            pass
        session.request.assert_called_once_with("disconnect")
        assert events == ["trailing"]
        assert not channel._parser_thread.is_alive()
        debuggee.kill.assert_not_called()
        session.wait_for_exit.assert_not_called()
        assert session.channel is None
        assert session.backchannel is None
    finally:
        channel.close()
        peer.join(1)
        assert not peer.is_alive()
        join_channel(channel)


@pytest.mark.parametrize(
    "shutdown",
    [
        "withheld-eof",
        pytest.param(
            "cancel-error",
            marks=pytest.mark.skipif(
                sys.platform != "win32", reason="Windows pipe cancellation"
            ),
        ),
    ],
)
def test_session_stdio_shutdown_recovers_when_peer_withholds_eof(
    session, monkeypatch, shutdown
):
    session.CHANNEL_SHUTDOWN_TIMEOUT = 0.05
    entered = threading.Event()
    errors = []

    class Reader(io.FileIO):
        def read(self, size):
            entered.set()
            return super().read(size)

        def readinto(self, buffer):
            entered.set()
            return super().readinto(buffer)

    cancel_failure = PermissionError("cannot cancel pipe read")
    read_fd, write_fd = os.pipe()
    peer_writer = os.fdopen(write_fd, "wb")
    reader = io.BufferedReader(Reader(read_fd, "rb"))
    stream = messaging.JsonIOStream(reader, io.BytesIO(), "test-owned stdio")
    if shutdown == "cancel-error":
        pipe_reader = stream._pipe_reader
        assert isinstance(pipe_reader, messaging._WindowsPipeReader)

        def fail_cancel(handle):
            raise cancel_failure

        monkeypatch.setattr(pipe_reader, "_cancel_pending", fail_cancel)
    channel = session.channel = messaging.JsonMessageChannel(stream)

    def request(command):
        session._process_response(SimpleNamespace(command=command), {})

    session.request.side_effect = request
    unregister = Mock()
    monkeypatch.setattr(session_module.watchdog, "unregister_spawn", unregister)
    # Recovery may terminate the owned adapter, not the detached debuggee.
    debuggee = session.debuggee = Mock(pid=5678, returncode=None)
    debuggee.poll.return_value = None
    adapter = session.adapter = Mock(pid=1234)
    adapter.poll.return_value = None

    def kill():
        peer_writer.close()
        adapter.poll.return_value = 0

    def wait(timeout):
        if adapter.poll() is None:
            raise subprocess.TimeoutExpired("owned adapter", timeout)
        return 0

    adapter.kill.side_effect = kill
    adapter.wait.side_effect = wait

    def teardown():
        try:
            session.__exit__(None, None, None)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=teardown, daemon=True)
    channel.start()
    try:
        assert entered.wait(1)
        thread.start()
        thread.join(2)
        assert not thread.is_alive(), (
            "disconnect prevented bounded owned-process cleanup"
        )
        assert len(errors) == 1
        error = errors[0]
        assert isinstance(error, RuntimeError)
        if shutdown == "cancel-error":
            assert str(cancel_failure) in str(error)
            assert error.__cause__ is cancel_failure
            assert session.channel is channel
        else:
            assert "Timed out waiting for parser thread" in str(error)
            assert session.channel is None
        assert str(session.log_dir) in str(error)
        adapter.kill.assert_called_once_with()
        assert adapter.wait.call_count >= 1
        assert adapter.poll() == 0
        unregister.assert_called_once_with(1234, session.adapter_id)
        debuggee.kill.assert_not_called()
        session.wait_for_exit.assert_not_called()
        assert session.adapter is None
        assert session.backchannel is None
    finally:
        peer_writer.close()
        if thread.ident is not None:
            thread.join(1)
            assert not thread.is_alive(), "teardown cleanup incomplete"
        join_channel(channel)
        channel.close()
        assert reader.closed
