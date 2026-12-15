# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Tests for JSON message streams and channels."""

import collections
import errno
import functools
import io
import os
from pathlib import Path
import pytest
import random
import re
import signal
import socket
import sys
import threading
import time
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

from debugpy.common import json, log, messaging, sockets
from tests.patterns import some


# Default timeout for tests in this file.
pytestmark = pytest.mark.timeout(5)


class JsonMemoryStream(object):
    """Like JsonIOStream, but working directly with values stored in memory.
    Values are round-tripped through JSON serialization.

    For input, values are read from the supplied sequence or iterator.
    For output, values are appended to the supplied collection.
    """

    json_decoder_factory = messaging.JsonIOStream.json_decoder_factory
    json_encoder_factory = messaging.JsonIOStream.json_encoder_factory

    def __init__(self, input, output, name="memory"):
        self.name = name
        self.input = iter(input)
        self.output = output

    def close(self):
        pass

    def _log_message(self, dir, data):
        format_string = "{0} {1} " + (
            "{2:indent=None}" if isinstance(data, list) else "{2}"
        )
        return log.debug(format_string, self.name, dir, json.repr(data))

    def read_json(self, decoder=None):
        decoder = decoder if decoder is not None else self.json_decoder_factory()
        try:
            value = next(self.input)
        except StopIteration:
            raise messaging.NoMoreMessages(stream=self)
        value = decoder.decode(json.dumps(value))
        self._log_message("-->", value)
        return value

    def write_json(self, value, encoder=None):
        encoder = encoder if encoder is not None else self.json_encoder_factory()
        value = json.loads(encoder.encode(value))
        self._log_message("<--", value)
        self.output.append(value)


@pytest.fixture
def tcp_pair(host):
    if host == "::1" and not sockets.can_bind_ipv6_localhost():
        pytest.skip("IPv6 loopback not available")
    family = socket.AF_INET6 if host == "::1" else socket.AF_INET
    with (
        socket.socket(family, socket.SOCK_STREAM) as listener,
        socket.socket(family, socket.SOCK_STREAM) as client,
    ):
        listener.bind((host, 0))
        listener.listen(1)
        client.connect(listener.getsockname())
        accepted, _ = listener.accept()
        with accepted:
            yield client, accepted


@pytest.mark.parametrize("host", ["127.0.0.1", "::1"])
def test_tcp_stream_enables_nodelay_on_both_ends(tcp_pair):
    for sock in tcp_pair:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 0)
        with closing(messaging.JsonIOStream.from_socket(sock)):
            # Darwin returns the flag bitmask, not a normalized boolean.
            assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)


@pytest.mark.parametrize("failure", ["missing_option", "rejected_option"])
@pytest.mark.parametrize("host", ["127.0.0.1"])
def test_tcp_nodelay_unavailable_keeps_stream_usable(tcp_pair, monkeypatch, failure):
    sock, peer = tcp_pair
    peer_stream = closing(messaging.JsonIOStream.from_socket(peer))
    peer.settimeout(1)
    if failure == "missing_option":
        monkeypatch.delattr(socket, "TCP_NODELAY")
    else:
        setsockopt = socket.socket.setsockopt

        def reject_nodelay(self, level, option, value):
            if self is sock and (level, option) == (
                socket.IPPROTO_TCP,
                socket.TCP_NODELAY,
            ):
                raise OSError(errno.ENOPROTOOPT, "TCP_NODELAY is not supported")
            return setsockopt(self, level, option, value)

        monkeypatch.setattr(socket.socket, "setsockopt", reject_nodelay)

    debug_log = Mock()
    monkeypatch.setattr(log, "debug", debug_log)
    with (
        peer_stream as other,
        closing(messaging.JsonIOStream.from_socket(sock)) as stream,
    ):
        debug_log.assert_called_once()
        assert "TCP_NODELAY" in debug_log.call_args.args[0]
        stream.write_json({"ok": True})
        assert other.read_json() == {"ok": True}


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Requires Unix sockets")
def test_non_tcp_stream_does_not_set_nodelay(monkeypatch):
    sock, peer = socket.socketpair(socket.AF_UNIX)
    with sock, peer:
        setsockopt = Mock(side_effect=AssertionError("Not a TCP socket"))
        monkeypatch.setattr(socket.socket, "setsockopt", setsockopt)
        with closing(messaging.JsonIOStream.from_socket(sock)):
            setsockopt.assert_not_called()


def test_socket_write_shutdown_keeps_reader_open():
    sock, peer_sock = socket.socketpair()
    stream = messaging.JsonIOStream.from_socket(sock)
    peer = messaging.JsonIOStream.from_socket(peer_sock)
    sock.settimeout(1)
    peer_sock.settimeout(1)
    try:
        stream.write_json({"finished": True})
        stream.close_write()
        stream.close_write()
        assert peer.read_json() == {"finished": True}
        with pytest.raises(messaging.NoMoreMessages) as eof:
            peer.read_json()
        assert eof.value.cause is None
        with pytest.raises(messaging.NoMoreMessages) as closed:
            stream.write_json({"late": True})
        assert closed.value.stream is stream

        peer.write_json({"still_readable": True})
        assert stream.read_json() == {"still_readable": True}
    finally:
        stream.close()
        peer.close()


def test_final_event_finishes_write_side():
    sock, peer_sock = socket.socketpair()
    channel = messaging.JsonMessageChannel(messaging.JsonIOStream.from_socket(sock))
    peer = messaging.JsonIOStream.from_socket(peer_sock)
    peer_sock.settimeout(1)
    try:
        channel.send_event("exited", {"exitCode": 23}, close_write=True)
        assert peer.read_json() == {
            "seq": 1,
            "type": "event",
            "event": "exited",
            "body": {"exitCode": 23},
        }
        with pytest.raises(messaging.NoMoreMessages) as eof:
            peer.read_json()
        assert eof.value.cause is None
        with pytest.raises(messaging.NoMoreMessages) as closed:
            channel.send_event("late")
        assert closed.value.stream is channel.stream
    finally:
        channel.close()
        peer.close()


def test_channel_wait_shares_one_timeout_budget(monkeypatch):
    channel = messaging.JsonMessageChannel(JsonMemoryStream([], []))
    channel._parser_thread = Mock()
    channel._handler_thread = Mock()
    channel._parser_thread.is_alive.return_value = False
    channel._handler_thread.is_alive.return_value = False
    clock = Mock()
    clock.monotonic.side_effect = [10, 10, 10.04]
    monkeypatch.setattr(messaging, "time", clock)

    channel.wait(timeout=0.05)

    assert channel._parser_thread.join.call_args.args == (pytest.approx(0.05),)
    assert channel._handler_thread.join.call_args.args == (pytest.approx(0.01),)


def test_channel_wait_can_skip_handlers(monkeypatch):
    channel = messaging.JsonMessageChannel(JsonMemoryStream([], []))
    channel._parser_thread = Mock()
    channel._handler_thread = Mock()
    channel._parser_thread.is_alive.return_value = False
    clock = Mock()
    clock.monotonic.side_effect = [10, 10]
    monkeypatch.setattr(messaging, "time", clock)

    channel.wait(timeout=0.05, wait_for_handlers=False)

    assert channel._parser_thread.join.call_args.args == (pytest.approx(0.05),)
    channel._handler_thread.join.assert_not_called()


def test_write_shutdown_rejects_request_before_send_callback(monkeypatch):
    sock, peer_sock = socket.socketpair()
    channel = messaging.JsonMessageChannel(messaging.JsonIOStream.from_socket(sock))
    entered = threading.Event()
    release = threading.Event()
    errors = []
    on_before_send = Mock()
    prettify = channel._prettify

    def pause_before_send(message):
        prettify(message)
        entered.set()
        if not release.wait(1):
            raise TimeoutError("Sender was not released")

    monkeypatch.setattr(channel, "_prettify", pause_before_send)

    def send():
        try:
            channel.send_request("late", on_before_send=on_before_send)
        except Exception as exc:
            errors.append(exc)

    sender = threading.Thread(target=send, daemon=True)
    try:
        sender.start()
        assert entered.wait(1)
        channel.close_write()
        release.set()
        sender.join(1)
        assert not sender.is_alive()
        assert len(errors) == 1
        assert isinstance(errors[0], messaging.NoMoreMessages)
        assert errors[0].stream is channel.stream
        on_before_send.assert_not_called()
        assert not channel._sent_requests
    finally:
        release.set()
        sender.join(1)
        channel.close()
        peer_sock.close()


def test_write_shutdown_suppresses_warning_for_inflight_returned_response(monkeypatch):
    sock, peer_sock = socket.socketpair()
    entered = threading.Event()
    release = threading.Event()

    class Handlers:
        def probe_request(self, request):
            entered.set()
            assert release.wait(2)
            return {"ok": True}

    channel = messaging.JsonMessageChannel(
        messaging.JsonIOStream.from_socket(sock), Handlers()
    )
    peer = messaging.JsonIOStream.from_socket(peer_sock)
    warning = Mock()
    monkeypatch.setattr(messaging.log, "warning", warning)
    channel.start()
    try:
        peer.write_json({"seq": 1, "type": "request", "command": "probe"})
        assert entered.wait(2)
        channel.close_write()
        release.set()
        peer.close()
        channel.wait(timeout=2)
        warning.assert_not_called()
    finally:
        release.set()
        channel.close()
        peer.close()


class TestJsonIOStream(object):
    MESSAGE_BODY_TEMPLATE = '{"arguments": {"threadId": 3}, "command": "next", "seq": %d, "type": "request"}'
    MESSAGES = []
    SERIALIZED_MESSAGES = b""

    @classmethod
    def setup_class(cls):
        for seq in range(0, 3):
            message_body = cls.MESSAGE_BODY_TEMPLATE % seq
            message = json.loads(
                message_body, object_pairs_hook=collections.OrderedDict
            )
            message_body = message_body.encode("utf-8")
            cls.MESSAGES.append(message)
            message_header = "Content-Length: %d\r\n\r\n" % len(message_body)
            cls.SERIALIZED_MESSAGES += message_header.encode("ascii") + message_body

    def test_read(self):
        data = io.BytesIO(self.SERIALIZED_MESSAGES)
        stream = messaging.JsonIOStream(data, data, "data")
        for expected_message in self.MESSAGES:
            message = stream.read_json()
            assert message == expected_message
        with pytest.raises(messaging.NoMoreMessages) as exc_info:
            stream.read_json()
        assert exc_info.value.stream is stream

    def test_write(self):
        data = io.BytesIO()
        stream = messaging.JsonIOStream(data, data, "data")
        for message in self.MESSAGES:
            stream.write_json(message)
        data = data.getvalue()
        assert data == self.SERIALIZED_MESSAGES

    @pytest.mark.parametrize("partial_header", [b"Cont", b"Content-Length: 2\r\n\r"])
    def test_partial_header_eof(self, partial_header):
        lines = partial_header.splitlines(keepends=True)
        reader = Mock()
        reader.readline.side_effect = [*lines, b""]
        stream = messaging.JsonIOStream(reader, io.BytesIO(), "incomplete header")
        with pytest.raises(messaging.NoMoreMessages):
            stream.read_json()
        assert reader.readline.call_count == len(lines) + 1
        stream.close()

    @pytest.mark.skipif(os.name != "posix", reason="POSIX pipe cancellation")
    @pytest.mark.parametrize("shared_writer", [False, True], ids=["separate", "shared"])
    @pytest.mark.parametrize("buffered", [False, True])
    def test_close_wakes_pipe_reader(self, buffered, shared_writer):
        entered = threading.Event()
        disconnected = threading.Event()
        closed = threading.Event()
        errors = []

        class PipeReader(io.FileIO):
            def read(self, size):
                entered.set()
                return super().read(size)

            def readinto(self, buffer):
                entered.set()
                return super().readinto(buffer)

        read_fd, write_fd = os.pipe()
        reader = PipeReader(read_fd, "rb")
        if buffered:
            reader = io.BufferedReader(reader)
        stream = messaging.JsonIOStream(
            reader, reader if shared_writer else io.BytesIO(), "pipe"
        )
        channel = messaging.JsonMessageChannel(
            stream, messaging.MessageHandlers(disconnect=disconnected.set)
        )

        def close():
            try:
                channel.close()
            except Exception as exc:
                errors.append(exc)
            finally:
                closed.set()

        closer = threading.Thread(target=close, daemon=True)
        channel.start()
        try:
            assert entered.wait(1)
            closer.start()
            assert closed.wait(1), "close() blocked with the peer still open"
            assert disconnected.wait(1)
            channel._parser_thread.join(1)
            assert not channel._parser_thread.is_alive()
            assert not errors
        finally:
            os.close(write_fd)
            if closer.ident is not None:
                closer.join(1)
            channel.close()
            channel.wait()

    @pytest.mark.timeout(15)
    @pytest.mark.skipif(sys.platform != "win32", reason="Windows pipe cancellation")
    @pytest.mark.parametrize("shared_writer", [False, True], ids=["separate", "shared"])
    @pytest.mark.parametrize("buffered", [False, True])
    @pytest.mark.parametrize("arrival", ["pending-read", "late-read", "input-at-close"])
    def test_windows_close_wakes_pipe_reader(self, buffered, shared_writer, arrival):
        entered = threading.Event()
        release_read = threading.Event()
        cancellation_missed = threading.Event()
        cancellation_requested = threading.Event()
        closed = threading.Event()
        disconnected = threading.Event()
        errors = []

        class PipeReader(io.FileIO):
            def read(self, size):
                enter_read()
                return super().read(size)

            def readinto(self, buffer):
                enter_read()
                return super().readinto(buffer)

        def enter_read():
            entered.set()
            if arrival != "pending-read":
                assert release_read.wait(2), "test did not release the read"

        read_fd, write_fd = os.pipe()
        reader = PipeReader(read_fd, "rb")
        if buffered:
            reader = io.BufferedReader(reader)
        stream = messaging.JsonIOStream(
            reader, reader if shared_writer else io.BytesIO(), "windows pipe"
        )
        channel = messaging.JsonMessageChannel(
            stream, messaging.MessageHandlers(disconnect=disconnected.set)
        )
        pipe_reader = stream._pipe_reader
        assert isinstance(pipe_reader, messaging._WindowsPipeReader)
        cancel_pending = pipe_reader._cancel_pending

        def observe_cancel(handle):
            cancelled = cancel_pending(handle)
            event = cancellation_requested if cancelled else cancellation_missed
            if not event.is_set():
                event.set()
            return cancelled

        pipe_reader._cancel_pending = observe_cancel

        def close():
            try:
                channel.close()
            except Exception as exc:
                errors.append(exc)
            finally:
                closed.set()

        closer = threading.Thread(target=close, daemon=True)
        channel.start()
        try:
            assert entered.wait(2), "parser did not enter the pipe read"
            closer.start()
            if arrival != "pending-read":
                assert cancellation_missed.wait(2), "read has not entered the kernel"
                if arrival == "input-at-close":
                    os.write(write_fd, b"Content-L")
                release_read.set()
            assert closed.wait(
                pipe_reader._CANCEL_TIMEOUT + pipe_reader._CANCEL_UNWIND_GRACE + 1
            ), "close() blocked with the peer still open"
            assert not errors
            assert disconnected.wait(2)
            if arrival != "input-at-close":
                assert cancellation_requested.is_set(), (
                    "no pending pipe read was cancelled"
                )
        finally:
            release_read.set()
            os.close(write_fd)
            if closer.ident is not None:
                closer.join(2)
            channel._parser_thread.join(2)
            handler_thread = channel._handler_thread
            if handler_thread is not None:
                handler_thread.join(2)
            assert not closer.is_alive(), "closer cleanup incomplete"
            assert not channel._parser_thread.is_alive(), "parser cleanup incomplete"
            assert handler_thread is None or not handler_thread.is_alive()
            channel.close()
            assert reader.closed

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows pipe cancellation")
    def test_windows_cancel_backs_off_before_read_enters_kernel(self, monkeypatch):
        entered = threading.Event()
        release_read = threading.Event()
        disconnected = threading.Event()
        wait_timeouts = []
        misses = 0

        class PipeReader(io.FileIO):
            def read(self, size):
                entered.set()
                assert release_read.wait(2), "test did not release the read"
                return super().read(size)

        read_fd, write_fd = os.pipe()
        reader = PipeReader(read_fd, "rb")
        stream = messaging.JsonIOStream(reader, io.BytesIO(), "backoff pipe")
        channel = messaging.JsonMessageChannel(
            stream, messaging.MessageHandlers(disconnect=disconnected.set)
        )
        pipe_reader = stream._pipe_reader
        assert isinstance(pipe_reader, messaging._WindowsPipeReader)
        cancel_pending = pipe_reader._cancel_pending
        real_wait = pipe_reader._state.wait

        def observe_cancel(handle):
            nonlocal misses
            cancelled = cancel_pending(handle)
            if not cancelled:
                misses += 1
                if misses == 7:
                    release_read.set()
            return cancelled

        def observe_wait(timeout=None):
            if not pipe_reader._cancel_requested:
                wait_timeouts.append(timeout)
                return real_wait(0.001)
            return real_wait(timeout)

        monkeypatch.setattr(pipe_reader, "_cancel_pending", observe_cancel)
        monkeypatch.setattr(pipe_reader._state, "wait", observe_wait)
        channel.start()
        try:
            assert entered.wait(2), "parser did not enter the pipe read"
            channel.close()
            assert disconnected.wait(2)
            assert wait_timeouts[:7] == pytest.approx(
                [0.001, 0.002, 0.004, 0.008, 0.016, 0.032, 0.05]
            )
            assert max(wait_timeouts) <= pipe_reader._CANCEL_RETRY_MAX
        finally:
            release_read.set()
            os.close(write_fd)
            channel.wait(timeout=2)
            channel.close()
            assert reader.closed

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows pipe cancellation")
    @pytest.mark.parametrize(
        "release_during_stall", [True, False], ids=["enters-kernel", "still-blocked"]
    )
    def test_windows_cancel_retries_at_deadline_after_stall(
        self, monkeypatch, release_during_stall
    ):
        entered = threading.Event()
        release_read = threading.Event()
        disconnected = threading.Event()
        stalled = False
        cancel_calls = 0
        clock_offset = 0.0
        real_monotonic = time.monotonic
        real_perf_counter = time.perf_counter

        class PipeReader(io.FileIO):
            def read(self, size):
                entered.set()
                assert release_read.wait(2), "test did not release the read"
                return super().read(size)

        read_fd, write_fd = os.pipe()
        reader = PipeReader(read_fd, "rb")
        writer = io.BytesIO()
        stream = messaging.JsonIOStream(reader, writer, "stalled pipe")
        channel = messaging.JsonMessageChannel(
            stream, messaging.MessageHandlers(disconnect=disconnected.set)
        )
        pipe_reader = stream._pipe_reader
        assert isinstance(pipe_reader, messaging._WindowsPipeReader)
        monkeypatch.setattr(pipe_reader, "_CANCEL_TIMEOUT", 0.5)
        monkeypatch.setattr(
            messaging,
            "time",
            SimpleNamespace(
                monotonic=lambda: real_monotonic() + clock_offset,
                perf_counter=real_perf_counter,
            ),
        )
        cancel_pending = pipe_reader._cancel_pending
        real_wait = pipe_reader._state.wait

        def observe_cancel(handle):
            nonlocal cancel_calls
            cancel_calls += 1
            if release_during_stall and stalled:
                wait_until = real_monotonic() + 2
                while real_monotonic() < wait_until:
                    if cancel_pending(handle):
                        return True
                    time.sleep(0.005)
                return False
            return cancel_pending(handle)

        def stall_first_wait(timeout=None):
            nonlocal stalled, clock_offset
            if not stalled:
                stalled = True
                if release_during_stall:
                    release_read.set()
                clock_offset += 1.0
                return False
            return real_wait(timeout)

        monkeypatch.setattr(pipe_reader, "_cancel_pending", observe_cancel)
        monkeypatch.setattr(pipe_reader._state, "wait", stall_first_wait)
        channel.start()
        try:
            assert entered.wait(2), "parser did not enter the pipe read"
            if release_during_stall:
                channel.close()
                assert cancel_calls >= 2
                assert disconnected.wait(2)
                assert reader.closed
            else:
                with pytest.raises(
                    TimeoutError, match="cancelling a Windows pipe read"
                ):
                    channel.close()
                assert cancel_calls >= 2
                assert not reader.closed
                assert writer.closed
        finally:
            release_read.set()
            os.close(write_fd)
            channel.wait(timeout=2)
            channel.close()
        assert reader.closed

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows pipe cancellation")
    def test_windows_cancel_before_first_read(self):
        class Reader(io.FileIO):
            def read(self, size):
                pytest.fail("read started after cancellation")

        read_fd, write_fd = os.pipe()
        with (
            Reader(read_fd, "rb") as reader,
            messaging._WindowsPipeReader(reader) as pipe,
        ):
            try:
                pipe.cancel()
                assert pipe.read(1) == b""
            finally:
                os.close(write_fd)

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows pipe semantics")
    def test_windows_uncancelled_read_error_is_not_eof(self):
        class Reader(io.FileIO):
            def read(self, size):
                raise OSError(errno.EINVAL, "unrelated read error")

        read_fd, write_fd = os.pipe()
        with (
            Reader(read_fd, "rb") as reader,
            messaging._WindowsPipeReader(reader) as pipe,
        ):
            try:
                with pytest.raises(OSError, match="unrelated read error"):
                    pipe.read(1)
            finally:
                os.close(write_fd)

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows pipe cancellation")
    def test_windows_close_times_out_if_read_does_not_unwind(self, monkeypatch):
        entered = threading.Event()
        read_fd, write_fd = os.pipe()

        class Reader(io.FileIO):
            def readinto(self, buffer):
                entered.set()
                return super().readinto(buffer)

        reader = io.BufferedReader(Reader(read_fd, "rb"))
        writer = io.BytesIO()
        stream = messaging.JsonIOStream(reader, writer, "stuck pipe")
        channel = messaging.JsonMessageChannel(stream)
        pipe_reader = stream._pipe_reader
        assert isinstance(pipe_reader, messaging._WindowsPipeReader)
        monkeypatch.setattr(pipe_reader, "_CANCEL_TIMEOUT", 0.05)
        # Windows accepted the request, but the read has not completed yet.
        monkeypatch.setattr(pipe_reader, "_cancel_pending", lambda handle: True)
        channel.start()
        try:
            assert entered.wait(1)
            with pytest.raises(TimeoutError, match="cancelling a Windows pipe read"):
                channel.close()
            assert not reader.closed
            assert writer.closed
        finally:
            os.close(write_fd)
            channel.wait(timeout=1)
            channel.close()
        assert reader.closed

    @pytest.mark.skipif(os.name != "posix", reason="POSIX pipe cancellation")
    @pytest.mark.parametrize(
        "failure", ["pipe", "selector", "reader", "wakeup", "nonblocking"]
    )
    def test_pipe_reader_initialization_failure(self, monkeypatch, failure):
        read_fd, write_fd = os.pipe()
        owned_fds = []
        real_pipe = os.pipe
        real_selector = messaging.selectors.DefaultSelector
        real_set_blocking = os.set_blocking

        def fail():
            raise OSError("pipe reader initialization failed")

        def pipe():
            if failure == "pipe":
                fail()
            fds = real_pipe()
            owned_fds.extend(fds)
            return fds

        def selector():
            if failure == "selector":
                fail()
            result = real_selector()
            if hasattr(result, "fileno"):
                owned_fds.append(result.fileno())
            register = result.register
            calls = []

            def register_or_fail(fileobj, events):
                calls.append(fileobj)
                if (failure == "reader" and len(calls) == 1) or (
                    failure == "wakeup" and len(calls) == 2
                ):
                    fail()
                return register(fileobj, events)

            monkeypatch.setattr(result, "register", register_or_fail)
            return result

        def set_blocking(fd, blocking):
            if failure == "nonblocking":
                fail()
            real_set_blocking(fd, blocking)

        with os.fdopen(read_fd, "rb", buffering=0) as reader:
            pipe_reader = messaging._CancellablePipeReader.__new__(
                messaging._CancellablePipeReader
            )
            try:
                with monkeypatch.context() as patch:
                    patch.setattr(messaging.os, "pipe", pipe)
                    patch.setattr(messaging.selectors, "DefaultSelector", selector)
                    patch.setattr(messaging.os, "set_blocking", set_blocking)
                    with pytest.raises(OSError, match="initialization failed"):
                        pipe_reader.__init__(reader)
                for fd in owned_fds:
                    with pytest.raises(OSError) as exc_info:
                        os.fstat(fd)
                    assert exc_info.value.errno == errno.EBADF
                pipe_reader.close()
                assert not reader.closed
                assert os.get_blocking(reader.fileno())
            finally:
                os.close(write_fd)

    @pytest.mark.skipif(os.name != "posix", reason="POSIX pipe cancellation")
    def test_buffer_initialization_failure(self, monkeypatch):
        read_fd, write_fd = os.pipe()
        reader = os.fdopen(read_fd, "rb", buffering=0)
        owned_fds = []
        real_pipe = os.pipe
        real_selector = messaging.selectors.DefaultSelector

        def pipe():
            fds = real_pipe()
            owned_fds.extend(fds)
            return fds

        def selector():
            result = real_selector()
            if hasattr(result, "fileno"):
                owned_fds.append(result.fileno())
            return result

        class FailingBuffer(io.BufferedReader):
            def __init__(self, raw):
                super().__init__(raw)
                raise OSError("buffer initialization failed")

        try:
            with monkeypatch.context() as patch:
                patch.setattr(messaging.os, "pipe", pipe)
                patch.setattr(messaging.selectors, "DefaultSelector", selector)
                patch.setattr(messaging.io, "BufferedReader", FailingBuffer)
                with pytest.raises(OSError, match="buffer initialization failed"):
                    messaging.JsonIOStream(reader, io.BytesIO(), "pipe")
            assert reader.closed
            for fd in owned_fds:
                with pytest.raises(OSError) as exc_info:
                    os.fstat(fd)
                assert exc_info.value.errno == errno.EBADF
        finally:
            reader.close()
            os.close(write_fd)

    @pytest.mark.skipif(os.name != "posix", reason="POSIX pipe cancellation")
    def test_pipe_reader_close_failure(self):
        class FailingReader(io.FileIO):
            def close(self):
                super().close()
                raise OSError("reader close failed")

        read_fd, write_fd = os.pipe()
        reader = FailingReader(read_fd, "rb")
        pipe_reader = messaging._CancellablePipeReader(reader)
        owned_fds = [key.fd for key in pipe_reader._selector.get_map().values()] + [
            pipe_reader._wake_write
        ]
        if hasattr(pipe_reader._selector, "fileno"):
            owned_fds.append(pipe_reader._selector.fileno())
        try:
            with pytest.raises(OSError, match="reader close failed"):
                pipe_reader.close()
            assert pipe_reader.closed
            for fd in owned_fds:
                with pytest.raises(OSError) as exc_info:
                    os.fstat(fd)
                assert exc_info.value.errno == errno.EBADF
            pipe_reader.close()
        finally:
            io.FileIO.close(reader)
            os.close(write_fd)

    @staticmethod
    def _wait_for_pipe_read(thread, pipe_fd):
        syscall = Path(f"/proc/self/task/{thread.native_id}/syscall")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            state = syscall.read_text().split()
            if not state or state[0] == "running":
                continue
            number = int(state[0])
            if number == 0 and int(state[1], 16) == pipe_fd:
                return
            if number in (232, 281, 441):  # epoll_wait, epoll_pwait, epoll_pwait2
                epoll_fd = int(state[1], 16)
                info = Path(f"/proc/self/fdinfo/{epoll_fd}").read_text().splitlines()
                if any(
                    line.startswith("tfd:") and int(line.split()[1]) == pipe_fd
                    for line in info
                ):
                    return
        pytest.fail("Reader did not enter a pipe read or its cancellable wait")

    @pytest.mark.skipif(
        sys.platform != "linux" or os.uname().machine != "x86_64",
        reason="Inspects Linux x86-64 syscall numbers in /proc",
    )
    @pytest.mark.timeout(15)
    @pytest.mark.parametrize("shared_writer", [False, True], ids=["separate", "shared"])
    @pytest.mark.parametrize("buffered", [False, True])
    @pytest.mark.parametrize("phase", ["empty", "partial-header", "partial-body"])
    def test_interrupted_read_after_descriptor_reuse(
        self, buffered, phase, shared_writer
    ):
        old_fd, old_writer = os.pipe()
        reader = os.fdopen(old_fd, "rb", buffering=-1 if buffered else 0)
        stream = messaging.JsonIOStream(
            reader,
            reader if shared_writer else io.BytesIO(),
            "retired adapter",
        )
        finished = threading.Event()
        release_reader = threading.Event()
        close_finished = threading.Event()
        errors = []
        close_errors = []
        signals = []
        replacement = None
        replacement_writer = None
        body = b'{"seq":1,"type":"event","event":"output","body":{}}'
        packet = f"Content-Length: {len(body)}\r\n\r\n".encode() + body
        initial = {
            "empty": b"",
            "partial-header": b"Cont",
            "partial-body": packet[: -len(body)] + body[:7],
        }[phase]
        if initial:
            os.write(old_writer, initial)

        def parse():
            try:
                stream.read_json()
            except Exception as exc:
                errors.append(exc)
            finally:
                finished.set()
                release_reader.wait()

        def close():
            try:
                stream.close()
            except Exception as exc:
                close_errors.append(exc)
            finally:
                close_finished.set()

        def interrupt():
            count = len(signals)
            signal.pthread_kill(parser.ident, signal.SIGUSR1)
            deadline = time.monotonic() + 3
            while len(signals) == count and time.monotonic() < deadline:
                pass
            assert len(signals) > count

        previous_handler = signal.signal(
            signal.SIGUSR1, lambda *_: signals.append(True)
        )
        parser = threading.Thread(target=parse, daemon=True)
        closer = threading.Thread(target=close, daemon=True)
        parser.start()
        try:
            self._wait_for_pipe_read(parser, old_fd)
            interrupt()
            self._wait_for_pipe_read(parser, old_fd)

            closer.start()
            assert close_finished.wait(2), "close() blocked with the peer still open"
            closer.join(1)
            assert not closer.is_alive()
            assert not close_errors

            replacement_fd, replacement_writer = os.pipe()
            replacement = os.fdopen(replacement_fd, "rb", buffering=0)
            assert replacement_fd == old_fd, "Pipe descriptor was not reused"
            os.write(replacement_writer, packet)

            # Keep the thread alive until the final signal has been delivered.
            interrupt()
            assert finished.wait(2), "Retired parser did not shut down"
            os.set_blocking(replacement_fd, False)
            received = replacement.read(len(packet))
            assert received == packet
            assert messaging.JsonIOStream(
                io.BytesIO(received), io.BytesIO()
            ).read_json() == json.loads(body)
            assert len(errors) == 1
            assert isinstance(errors[0], messaging.NoMoreMessages)
        finally:
            os.close(old_writer)
            release_reader.set()
            parser.join(2)
            if closer.ident is not None:
                closer.join(2)
            stream.close()
            if replacement is not None:
                replacement.close()
            if replacement_writer is not None:
                os.close(replacement_writer)
            signal.signal(signal.SIGUSR1, previous_handler)


class TestJsonMemoryStream(object):
    MESSAGES = [
        {"seq": 1, "type": "request", "command": "next", "arguments": {"threadId": 3}},
        {"seq": 2, "type": "request", "command": "next", "arguments": {"threadId": 5}},
    ]

    def test_read(self):
        stream = JsonMemoryStream(self.MESSAGES, [])
        for expected_message in self.MESSAGES:
            message = stream.read_json()
            assert message == expected_message
        with pytest.raises(messaging.NoMoreMessages) as exc_info:
            stream.read_json()
        assert exc_info.value.stream is stream

    def test_write(self):
        messages = []
        stream = JsonMemoryStream([], messages)
        for message in self.MESSAGES:
            stream.write_json(message)
        assert messages == self.MESSAGES


class MessageHandlerRecorder(list):
    def __call__(self, handler):
        @functools.wraps(handler)
        def record_and_handle(instance, message):
            name = handler.__name__
            if isinstance(name, bytes):
                name = name.decode("utf-8")
            record = {"channel": message.channel, "handler": name}

            if isinstance(message, messaging.Event):
                record.update(
                    {"type": "event", "event": message.event, "body": message.body}
                )
            elif isinstance(message, messaging.Request):
                record.update(
                    {
                        "type": "request",
                        "command": message.command,
                        "arguments": message.arguments,
                    }
                )

            self.append(record)
            return handler(instance, message)

        return record_and_handle

    def expect(self, channel, inputs, handlers):
        expected_records = []
        for input, handler in zip(inputs, handlers):
            expected_record = {"channel": channel, "handler": handler}
            expected_record.update(
                {
                    key: value
                    for key, value in input.items()
                    if key in ("type", "event", "command", "body", "arguments")
                }
            )
            expected_records.append(expected_record)
        assert expected_records == self


class TestJsonMessageChannel(object):
    @staticmethod
    def iter_with_event(collection):
        """Like iter(), but also exposes a threading.Event that is set
        when the returned iterator is exhausted.
        """
        exhausted = threading.Event()

        def iterate():
            for x in collection:
                yield x
            exhausted.set()

        return iterate(), exhausted

    def test_events(self):
        EVENTS = [
            {
                "seq": 1,
                "type": "event",
                "event": "stopped",
                "body": {"reason": "pause"},
            },
            {
                "seq": 2,
                "type": "event",
                "event": "unknown",
                "body": {"something": "else"},
            },
        ]

        recorder = MessageHandlerRecorder()

        class Handlers(object):
            @recorder
            def stopped_event(self, event):
                assert event.event == "stopped"

            @recorder
            def event(self, event):
                assert event.event == "unknown"

        stream = JsonMemoryStream(EVENTS, [])
        channel = messaging.JsonMessageChannel(stream, Handlers())
        channel.start()
        channel.wait()

        recorder.expect(channel, EVENTS, ["stopped_event", "event"])

    @pytest.mark.parametrize(
        "packet",
        [
            b"ontent-Length: 2\r\n\r\n{}",
            b"Content-Length: 1\r\n\r\n\xff",
            b"Content-Length: 1\r\n\r\n{",
        ],
    )
    def test_invalid_framing_disconnects_pending_request(self, packet):
        disconnected = threading.Event()
        stream = messaging.JsonIOStream(io.BytesIO(packet), io.BytesIO(), "bad peer")
        channel = messaging.JsonMessageChannel(
            stream, messaging.MessageHandlers(disconnect=disconnected.set)
        )
        request = channel.send_request("initialize")
        channel.start()
        try:
            assert disconnected.wait(1)
            channel._parser_thread.join(1)
            assert not channel._parser_thread.is_alive()
            with pytest.raises(messaging.NoMoreMessages) as exc_info:
                request.wait_for_response()
            assert exc_info.value.cause is request
            assert isinstance(channel.disconnect_reason, (OSError, ValueError))
            assert exc_info.value.__cause__ is channel.disconnect_reason
        finally:
            channel.close()
            channel.wait()

    def test_pending_message_callbacks_snapshot(self):
        first_started = threading.Event()
        release_first = threading.Event()
        send_second = threading.Event()
        second_started = threading.Event()
        release_second = threading.Event()
        disconnect_started = threading.Event()
        release_disconnect = threading.Event()
        handled = threading.Event()
        received = []

        def messages():
            yield {"seq": 1, "type": "event", "event": "first"}
            send_second.wait()
            yield {"seq": 2, "type": "event", "event": "second"}

        class Handlers:
            def first_event(self, event):
                first_started.set()
                release_first.wait()
                received.append("first")

            def second_event(self, event):
                second_started.set()
                release_second.wait()
                received.append("second")

            def disconnect(self):
                disconnect_started.set()
                release_disconnect.wait()

        stream = JsonMemoryStream(messages(), [])
        channel = messaging.JsonMessageChannel(stream, Handlers())
        channel.start()
        try:
            assert first_started.wait(1)

            def on_handled():
                received.append("handled")
                handled.set()

            channel.on_pending_messages_handled(on_handled)
            assert not handled.is_set()
            send_second.set()
            channel._parser_thread.join(1)
            assert not channel._parser_thread.is_alive()

            release_first.set()
            assert second_started.wait(1)
            assert handled.is_set()
            assert received == ["first", "handled"]

            handled.clear()
            channel.on_pending_messages_handled(handled.set)
            assert not handled.is_set()
            release_second.set()
            assert disconnect_started.wait(1)
            assert handled.is_set()
            assert received == ["first", "handled", "second"]
        finally:
            send_second.set()
            release_first.set()
            release_second.set()
            release_disconnect.set()
            channel.wait()

        completed = []
        channel.on_pending_messages_handled(lambda: completed.append(True))
        assert completed == [True]

    def test_pending_response_callback_after_explicit_close(self):
        response_started = threading.Event()
        release_response = threading.Event()
        handled = threading.Event()
        responses = []
        stream = messaging.JsonIOStream(io.BytesIO(), io.BytesIO(), "memory")
        channel = messaging.JsonMessageChannel(stream)
        request = channel.send_request("continue")
        channel.close()
        channel.start()
        channel.wait()
        assert isinstance(request.response.body, messaging.NoMoreMessages)

        def on_response(response):
            response_started.set()
            release_response.wait()
            responses.append(response)

        request.on_response(on_response)
        try:
            assert response_started.wait(1)
            channel.on_pending_messages_handled(handled.set)
            assert not handled.is_set()
        finally:
            release_response.set()
            channel.wait()

        assert handled.is_set()
        assert responses == [request.response]

    def test_requests(self):
        REQUESTS = [
            {
                "seq": 1,
                "type": "request",
                "command": "next",
                "arguments": {"threadId": 3},
            },
            {
                "seq": 2,
                "type": "request",
                "command": "launch",
                "arguments": {"program": "main.py"},
            },
            {
                "seq": 3,
                "type": "request",
                "command": "unknown",
                "arguments": {"answer": 42},
            },
            {
                "seq": 4,
                "type": "request",
                "command": "pause",
                "arguments": {"threadId": 5},
            },
        ]

        recorder = MessageHandlerRecorder()

        class Handlers(object):
            @recorder
            def next_request(self, request):
                assert request.command == "next"
                return {"threadId": 7}

            @recorder
            def launch_request(self, request):
                assert request.command == "launch"
                self._launch = request
                return messaging.NO_RESPONSE

            @recorder
            def request(self, request):
                request.respond({})

            @recorder
            def pause_request(self, request):
                assert request.command == "pause"
                self._launch.respond({"processId": 9})
                raise request.cant_handle("pause error")

        stream = JsonMemoryStream(REQUESTS, [])
        channel = messaging.JsonMessageChannel(stream, Handlers())
        channel.start()
        channel.wait()

        recorder.expect(
            channel,
            REQUESTS,
            ["next_request", "launch_request", "request", "pause_request"],
        )

        assert stream.output == [
            {
                "seq": 1,
                "type": "response",
                "request_seq": 1,
                "command": "next",
                "success": True,
                "body": {"threadId": 7},
            },
            {
                "seq": 2,
                "type": "response",
                "request_seq": 3,
                "command": "unknown",
                "success": True,
            },
            {
                "seq": 3,
                "type": "response",
                "request_seq": 2,
                "command": "launch",
                "success": True,
                "body": {"processId": 9},
            },
            {
                "seq": 4,
                "type": "response",
                "request_seq": 4,
                "command": "pause",
                "success": False,
                "message": "pause error",
            },
        ]

    @pytest.mark.parametrize("response_timing", ["before_return", "after_return"])
    def test_async_request_response(self, response_timing):
        response_ready = threading.Event()
        response_completed = threading.Event()
        continue_completed = threading.Event()
        response_body = {"variablesReference": 0, "type": "int", "result": "10"}

        def iter_responses():
            response_ready.wait()
            yield {
                "seq": 1,
                "type": "response",
                "request_seq": 1,
                "command": "evaluate",
                "success": True,
                "body": response_body,
            }
            response_completed.wait()

        server_stream = JsonMemoryStream(iter_responses(), [], "server")
        server_channel = messaging.JsonMessageChannel(server_stream)

        class Handlers(object):
            def evaluate_request(self, request):
                propagated_request = server_channel.propagate(request)

                def handle_response(response):
                    request.respond(response.body)
                    response_completed.set()

                propagated_request.on_response(handle_response)
                if response_timing == "before_return":
                    response_ready.set()
                    assert response_completed.wait(2)
                return messaging.NO_RESPONSE

            def continue_request(self, request):
                request.respond({"allThreadsContinued": True})
                continue_completed.set()

        def iter_requests():
            yield {"seq": 2, "type": "request", "command": "continue"}
            continue_completed.wait()

        stream = JsonMemoryStream(iter_requests(), [], "client")
        channel = messaging.JsonMessageChannel(stream, Handlers())
        channel._on_request_handled = handled = Mock()
        request = messaging.Request(channel, 1, "evaluate", {})
        server_channel.start()
        try:
            # Dispatch directly so contract failures reach pytest rather than os._exit().
            request._handle()
            if response_timing == "after_return":
                assert request.response is None
                response_ready.set()
            assert response_completed.wait(2)
            assert request.response.success
            assert request.response.body == response_body
            assert handled.call_count == 1
            assert handled.call_args.args[0] == "evaluate"

            with pytest.raises(AssertionError):
                request.respond(response_body)

            channel.start()
            assert continue_completed.wait(2)
            channel.wait()

            assert stream.output == [
                {
                    "seq": 1,
                    "type": "response",
                    "request_seq": 1,
                    "command": "evaluate",
                    "success": True,
                    "body": response_body,
                },
                {
                    "seq": 2,
                    "type": "response",
                    "request_seq": 2,
                    "command": "continue",
                    "success": True,
                    "body": {"allThreadsContinued": True},
                },
            ]
        finally:
            response_ready.set()
            response_completed.set()
            continue_completed.set()
            server_channel.close()
            channel.close()
            server_channel.wait()
            channel.wait()

    @pytest.mark.parametrize("fail", [False, True])
    @pytest.mark.parametrize("respond_before_return", [False, True])
    def test_request_timing_includes_deferred_response(
        self, monkeypatch, respond_before_return, fail
    ):
        now = [10.0]
        clock = Mock()
        clock.perf_counter.side_effect = lambda: now[0]
        monkeypatch.setattr(messaging, "time", clock)

        def respond(request):
            now[0] = 10.25
            if fail:
                request.cant_handle("failure")
            else:
                request.respond({})

        def handle(request):
            if respond_before_return:
                respond(request)
                now[0] = 10.5
            return messaging.NO_RESPONSE

        stream = JsonMemoryStream([], [])
        channel = messaging.JsonMessageChannel(
            stream, messaging.MessageHandlers(evaluate_request=handle)
        )
        channel._on_request_handled = handled = Mock()
        request = messaging.Request(channel, 1, "evaluate", {})

        request._handle()
        if not respond_before_return:
            handled.assert_not_called()
            respond(request)

        assert request.response.success == (not fail)
        handled.assert_called_once_with("evaluate", pytest.approx(250))

    def test_request_timing_reports_once_when_response_races_handler(self):
        for _ in range(10):
            barrier = threading.Barrier(2)
            errors = []
            threads = []

            def handle(request):
                def respond():
                    try:
                        barrier.wait(2)
                        request.respond({})
                    except Exception as exc:
                        errors.append(exc)

                thread = threading.Thread(target=respond, daemon=True)
                threads.append(thread)
                thread.start()
                barrier.wait(2)
                return messaging.NO_RESPONSE

            stream = JsonMemoryStream([], [])
            channel = messaging.JsonMessageChannel(
                stream, messaging.MessageHandlers(evaluate_request=handle)
            )
            channel._on_request_handled = handled = Mock()
            request = messaging.Request(channel, 1, "evaluate", {})

            request._handle()
            threads[0].join(2)

            assert not threads[0].is_alive()
            assert not errors
            assert request.response.success
            assert handled.call_count == 1
            assert handled.call_args.args[0] == "evaluate"

    @pytest.mark.parametrize("fail", [False, True])
    def test_request_timing_includes_synchronous_response(self, monkeypatch, fail):
        clock = Mock()
        clock.perf_counter.side_effect = [10.0, 10.25]
        monkeypatch.setattr(messaging, "time", clock)

        def handle(request):
            if fail:
                raise request.cant_handle("failure")
            return {}

        stream = JsonMemoryStream([], [])
        channel = messaging.JsonMessageChannel(
            stream, messaging.MessageHandlers(evaluate_request=handle)
        )
        channel._on_request_handled = handled = Mock()
        request = messaging.Request(channel, 1, "evaluate", {})

        request._handle()

        assert request.response.success == (not fail)
        handled.assert_called_once_with("evaluate", pytest.approx(250))

    def test_request_timing_callback_failure_does_not_break_response(self):
        stream = JsonMemoryStream([], [])
        channel = messaging.JsonMessageChannel(
            stream, messaging.MessageHandlers(evaluate_request=lambda request: {})
        )
        channel._on_request_handled = Mock(side_effect=RuntimeError("timing failure"))
        request = messaging.Request(channel, 1, "evaluate", {})
        output = io.StringIO()

        with log.LogFile("request-timing", output, close_file=False):
            request._handle()

        assert request.response.success
        assert "Request timing callback failed for evaluate" in output.getvalue()
        assert "timing failure" in output.getvalue()

    def test_responses(self):
        request1_sent = threading.Event()
        request2_sent = threading.Event()
        request3_sent = threading.Event()
        request4_sent = threading.Event()

        def iter_responses():
            request1_sent.wait()
            yield {
                "seq": 1,
                "type": "response",
                "request_seq": 1,
                "command": "next",
                "success": True,
                "body": {"threadId": 3},
            }

            request2_sent.wait()
            yield {
                "seq": 2,
                "type": "response",
                "request_seq": 2,
                "command": "pause",
                "success": False,
                "message": "Invalid message: pause not supported",
            }

            request3_sent.wait()
            yield {
                "seq": 3,
                "type": "response",
                "request_seq": 3,
                "command": "next",
                "success": True,
                "body": {"threadId": 5},
            }

            request4_sent.wait()

        stream = JsonMemoryStream(iter_responses(), [])
        channel = messaging.JsonMessageChannel(stream, None)
        channel.start()

        # Blocking wait.
        request1 = channel.send_request("next")
        request1_sent.set()
        log.info("Waiting for response...")
        response1_body = request1.wait_for_response()
        response1 = request1.response

        assert response1.success
        assert response1.request is request1
        assert response1.body == response1_body
        assert response1.body == {"threadId": 3}

        # Async callback, registered before response is received.
        request2 = channel.send_request("pause")
        response2 = []
        response2_received = threading.Event()

        def response2_handler(resp):
            response2.append(resp)
            response2_received.set()

        log.info("Registering callback")
        request2.on_response(response2_handler)
        request2_sent.set()

        log.info("Waiting for callback...")
        response2_received.wait()
        (response2,) = response2

        assert not response2.success
        assert response2.request is request2
        assert response2 is request2.response
        assert response2.body == messaging.InvalidMessageError(
            "pause not supported", request2
        )

        # Async callback, registered after response is received.
        request3 = channel.send_request("next")
        request3_sent.set()
        request3.wait_for_response()
        response3 = []
        response3_received = threading.Event()

        def response3_handler(resp):
            response3.append(resp)
            response3_received.set()

        log.info("Registering callback")
        request3.on_response(response3_handler)

        log.info("Waiting for callback...")
        response3_received.wait()
        (response3,) = response3

        assert response3.success
        assert response3.request is request3
        assert response3 is request3.response
        assert response3.body == {"threadId": 5}

        # Async callback, registered after channel is closed.
        request4 = channel.send_request("next")
        request4_sent.set()
        channel.wait()
        response4 = []
        response4_received = threading.Event()

        def response4_handler(resp):
            response4.append(resp)
            response4_received.set()

        log.info("Registering callback")
        request4.on_response(response4_handler)

        log.info("Waiting for callback...")
        response4_received.wait()
        (response4,) = response4

        assert not response4.success
        assert response4.request is request4
        assert response4 is request4.response
        assert isinstance(response4.body, messaging.NoMoreMessages)

    def test_invalid_request_handling(self):
        REQUESTS = [
            {
                "seq": 1,
                "type": "request",
                "command": "stackTrace",
                "arguments": {"AAA": {}},
            },
            {"seq": 2, "type": "request", "command": "stackTrace", "arguments": {}},
            {"seq": 3, "type": "request", "command": "unknown", "arguments": None},
            {"seq": 4, "type": "request", "command": "pause"},
        ]

        class Handlers(object):
            def stackTrace_request(self, request):
                request.arguments["AAA"]
                request.arguments["AAA"]["BBB"]

            def request(self, request):
                request.arguments["CCC"]

            def pause_request(self, request):
                request.arguments["DDD"]

        output = []
        stream = JsonMemoryStream(REQUESTS, output)
        channel = messaging.JsonMessageChannel(stream, Handlers())
        channel.start()
        channel.wait()

        def missing_property(name):
            return some.str.matching("Invalid message:.*" + re.escape(name) + ".*")

        assert output == [
            {
                "seq": 1,
                "type": "response",
                "request_seq": 1,
                "command": "stackTrace",
                "success": False,
                "message": missing_property("BBB"),
            },
            {
                "seq": 2,
                "type": "response",
                "request_seq": 2,
                "command": "stackTrace",
                "success": False,
                "message": missing_property("AAA"),
            },
            {
                "seq": 3,
                "type": "response",
                "request_seq": 3,
                "command": "unknown",
                "success": False,
                "message": missing_property("CCC"),
            },
            {
                "seq": 4,
                "type": "response",
                "request_seq": 4,
                "command": "pause",
                "success": False,
                "message": missing_property("DDD"),
            },
        ]

    def test_fuzz(self):
        # Set up two channels over the same stream that send messages to each other
        # asynchronously, and record everything that they send and receive.
        # All records should match at the end.

        class Fuzzer(object):
            def __init__(self, name):
                self.name = name
                self.lock = threading.Lock()
                self.sent = []
                self.received = []
                self.responses_sent = []
                self.responses_received = []
                self.done = False

            def start(self, channel):
                self._worker = threading.Thread(
                    name=self.name,
                    target=lambda: self._send_requests_and_events(channel),
                )
                self._worker.daemon = True
                self._worker.start()

            def wait(self):
                self._worker.join()

            def done_event(self, event):
                with self.lock:
                    self.done = True

            def fizz_event(self, event):
                assert event.event == "fizz"
                with self.lock:
                    self.received.append(("event", "fizz", event.body))

            def buzz_event(self, event):
                assert event.event == "buzz"
                with self.lock:
                    self.received.append(("event", "buzz", event.body))

            def event(self, event):
                with self.lock:
                    self.received.append(("event", event.event, event.body))

            def make_and_log_response(self, request):
                x = random.randint(-100, 100)
                if x < 0:
                    exc_type = (
                        messaging.InvalidMessageError
                        if x % 2
                        else messaging.MessageHandlingError
                    )
                    x = exc_type(str(x), request)
                with self.lock:
                    self.responses_sent.append((request.seq, x))
                return x

            def fizz_request(self, request):
                assert request.command == "fizz"
                with self.lock:
                    self.received.append(("request", "fizz", request.arguments))
                return self.make_and_log_response(request)

            def buzz_request(self, request):
                assert request.command == "buzz"
                with self.lock:
                    self.received.append(("request", "buzz", request.arguments))
                return self.make_and_log_response(request)

            def request(self, request):
                with self.lock:
                    self.received.append(
                        ("request", request.command, request.arguments)
                    )
                return self.make_and_log_response(request)

            def _got_response(self, response):
                with self.lock:
                    self.responses_received.append(
                        (response.request.seq, response.body)
                    )

            def _send_requests_and_events(self, channel):
                types = [random.choice(("event", "request")) for _ in range(0, 100)]

                for typ in types:
                    name = random.choice(("fizz", "buzz", "fizzbuzz"))
                    body = random.randint(0, 100)

                    with self.lock:
                        self.sent.append((typ, name, body))

                    if typ == "event":
                        channel.send_event(name, body)
                    elif typ == "request":
                        req = channel.send_request(name, body)
                        req.on_response(self._got_response)

                channel.send_event("done")

                # Spin until we receive "done", and also get responses to all requests.
                requests_sent = types.count("request")
                log.info("{0} waiting for {1} responses...", self.name, requests_sent)
                while True:
                    with self.lock:
                        if self.done:
                            if requests_sent == len(self.responses_received):
                                break
                    time.sleep(0.1)

        fuzzer1 = Fuzzer("fuzzer1")
        fuzzer2 = Fuzzer("fuzzer2")

        server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_socket.bind(("localhost", 0))
        _, port = server_socket.getsockname()
        server_socket.listen(0)

        socket1 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        socket1_thread = threading.Thread(
            target=lambda: socket1.connect(("localhost", port))
        )
        socket1_thread.start()
        socket2, _ = server_socket.accept()
        socket1_thread.join()

        try:
            io1 = socket1.makefile("rwb", 0)
            io2 = socket2.makefile("rwb", 0)

            stream1 = messaging.JsonIOStream(io1, io1, "socket1")
            channel1 = messaging.JsonMessageChannel(stream1, fuzzer1)
            channel1.start()
            fuzzer1.start(channel1)

            stream2 = messaging.JsonIOStream(io2, io2, "socket2")
            channel2 = messaging.JsonMessageChannel(stream2, fuzzer2)
            channel2.start()
            fuzzer2.start(channel2)

            fuzzer1.wait()
            fuzzer2.wait()

        finally:
            socket1.close()
            socket2.close()

        assert fuzzer1.sent == fuzzer2.received
        assert fuzzer2.sent == fuzzer1.received
        assert fuzzer1.responses_sent == fuzzer2.responses_received
        assert fuzzer2.responses_sent == fuzzer1.responses_received


class TestTypeConversion(object):
    def test_str_to_num(self):

        # test conversion that are expected to work
        correct_trials = [("1.0", float), ("1", int), ("1", bool)]
        for val_trial, type_trial in correct_trials:
            assert isinstance(json.of_type(type_trial)(val_trial), type_trial), (
                "Wrong type coversion"
            )

        # test conversion that are not expected to work
        try:
            json.of_type(int)("1.0")
            raise ValueError("This test should have failed")
        except TypeError:
            pass


def test_incoming_request_response_reclaims_without_gc():
    import gc
    import weakref

    refs = []

    class Handlers:
        def evaluate_request(self, request):
            refs.append(weakref.ref(request))
            refs.append(weakref.ref(request.arguments))
            refs.append(weakref.ref(request.arguments["format"]))
            request.respond({"result": "42", "variablesReference": 0})
            refs.append(weakref.ref(request.response))
            assert request.response.request is request

    messages = [
        {
            "seq": 1,
            "type": "request",
            "command": "evaluate",
            "arguments": {"expression": "6 * 7", "format": {"hex": False}},
        }
    ]
    gc_was_enabled = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        stream = JsonMemoryStream(messages, [])
        channel = messaging.JsonMessageChannel(stream, Handlers())
        channel.start()
        channel.wait()
        channel.close()
        del channel, stream
        assert len(refs) == 4
        assert all(r() is None for r in refs)
    finally:
        if gc_was_enabled:
            gc.enable()


def test_socket_reader_coalesces_pipelined_and_multibyte_chunks():
    recv_sizes = []

    class FakeSocket:
        def __init__(self, chunks):
            self._chunks = list(chunks)

        def recv(self, size):
            recv_sizes.append(size)
            if not self._chunks:
                return b""
            return self._chunks.pop(0)

    def frame(obj):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        return f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw

    pipelined = [
        {"seq": i, "type": "event", "event": "output", "body": {"output": f"line {i}"}}
        for i in range(1, 6)
    ]
    coalesced_bytes = b"".join(frame(msg) for msg in pipelined)
    fake = FakeSocket([coalesced_bytes])
    reader = messaging._SocketIO(fake, buffer_size=65536)
    stream = messaging.JsonIOStream(reader, io.BytesIO(), "coalesced")
    assert [stream.read_json() for _ in pipelined] == pipelined
    assert len(recv_sizes) == 1

    # Split headers and multi-byte UTF-8 payload across small recv chunks and >64 KiB socketpair transfer.
    large_text = "é🐍✓" * 12000
    large_msg = {"seq": 10, "type": "response", "body": {"text": large_text}}
    tail_msg = {"seq": 11, "type": "event", "event": "continued"}
    first_frame = frame(large_msg)
    wire = first_frame + frame(tail_msg)
    tail_header_mid = len(first_frame) + 7
    split_chunks = [
        wire[:5],
        wire[5:19],
        wire[19:23],
        wire[23:101],
        wire[101:40000],
        wire[40000:tail_header_mid],
        wire[tail_header_mid:],
    ]
    split_stream = messaging.JsonIOStream(
        messaging._SocketIO(FakeSocket(split_chunks), buffer_size=64),
        io.BytesIO(),
        "split",
    )
    assert split_stream.read_json() == large_msg
    assert split_stream.read_json() == tail_msg

    sock, peer_sock = socket.socketpair()
    sock_stream = messaging.JsonIOStream.from_socket(sock)
    peer_stream = messaging.JsonIOStream.from_socket(peer_sock)
    assert sock_stream._shared_reader_writer is True
    assert sock_stream._reader is sock_stream._writer
    try:
        sender = threading.Thread(
            target=lambda: (
                peer_stream.write_json(large_msg),
                peer_stream.write_json(tail_msg),
            ),
            daemon=True,
        )
        sender.start()
        assert sock_stream.read_json() == large_msg
        assert sock_stream.read_json() == tail_msg
        sender.join(2)

        # Half-closing write side delivers EOF to peer while keeping incoming reads open.
        sock_stream.close_write()
        with pytest.raises(messaging.NoMoreMessages):
            sock_stream.write_json({"seq": 99, "type": "event", "event": "late"})
        with pytest.raises(messaging.NoMoreMessages):
            peer_stream.read_json()
        trailing_msg = {"seq": 12, "type": "event", "event": "terminated"}
        peer_stream.write_json(trailing_msg)
        assert sock_stream.read_json() == trailing_msg
    finally:
        sock_stream.close()
        peer_stream.close()


def test_close_wakes_socket_reader():
    sock, peer_sock = socket.socketpair()
    disconnected = threading.Event()
    closed = threading.Event()
    errors = []
    stream = messaging.JsonIOStream.from_socket(sock)
    channel = messaging.JsonMessageChannel(
        stream, messaging.MessageHandlers(disconnect=disconnected.set)
    )

    def close_channel():
        try:
            channel.close()
        except Exception as exc:
            errors.append(exc)
        finally:
            closed.set()

    closer = threading.Thread(target=close_channel, daemon=True)
    channel.start()
    try:
        # Give parser thread a moment to enter blocking recv() with peer still open.
        time.sleep(0.05)
        closer.start()
        assert closed.wait(2), "channel.close() blocked while socket reader was waiting"
        assert disconnected.wait(2)
        channel.wait(timeout=2)
        assert not errors
    finally:
        closer.join(2)
        channel.close()
        peer_sock.close()


def test_lazy_slotted_message_dict_promotion_and_passthrough():
    import gc
    import weakref

    proxy_out = []
    proxy_stream = JsonMemoryStream([], proxy_out, "proxy")
    proxy_channel = messaging.JsonMessageChannel(proxy_stream)
    results = {}
    gc_refs = []

    class Handlers:
        def setBreakpoints_request(self, request):
            results["has_dict"] = hasattr(request.arguments, "__dict__")
            results["raw_passthrough_type"] = type(
                dict.__getitem__(request.arguments, "passthrough")
            )
            # Propagating to another channel must not eagerly promote untouched nested dicts.
            proxy_channel.send_event("forwarded", request.arguments)
            results["post_forward_passthrough_type"] = type(
                dict.__getitem__(request.arguments, "passthrough")
            )

            source = request("source", json.object())
            breakpoints = request("breakpoints", json.array(json.object()))
            defaulted = request("missingObject", json.object())
            gc_refs.extend(
                (
                    weakref.ref(request),
                    weakref.ref(request.arguments),
                    weakref.ref(source),
                    weakref.ref(breakpoints[0]),
                    weakref.ref(defaulted),
                )
            )
            results["promoted_types"] = (
                type(source),
                type(breakpoints[0]),
                type(defaulted),
            )
            results["owners"] = (
                source.message is request,
                breakpoints[0].message is request,
                defaulted.message is request,
            )
            return {"breakpoints": [{"verified": True, "line": breakpoints[0]["line"]}]}

        def checkMissing_request(self, request):
            kind = request("kind", str)
            if kind == "nested":
                _ = request("source", json.object())["nonexistent"]
            elif kind == "array":
                _ = request("breakpoints", json.array(json.object()))[0]["nonexistent"]
            else:
                _ = request("missingObject", json.object())["nonexistent"]

    incoming = [
        {
            "seq": 1,
            "type": "request",
            "command": "setBreakpoints",
            "arguments": {
                "source": {"path": "sample.py"},
                "breakpoints": [{"line": 12}],
                "passthrough": {"nested": [{"k": "v"}]},
            },
        },
        {
            "seq": 2,
            "type": "request",
            "command": "checkMissing",
            "arguments": {"kind": "nested", "source": {"path": "sample.py"}},
        },
        {
            "seq": 3,
            "type": "request",
            "command": "checkMissing",
            "arguments": {"kind": "array", "breakpoints": [{"line": 12}]},
        },
        {
            "seq": 4,
            "type": "request",
            "command": "checkMissing",
            "arguments": {"kind": "defaulted"},
        },
    ]
    out = []
    gc_was_enabled = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        stream = JsonMemoryStream(incoming, out)
        channel = messaging.JsonMessageChannel(stream, Handlers())
        try:
            channel.start()
            channel.wait(timeout=2)
        finally:
            channel.close()
            proxy_channel.close()
        del channel, stream
        assert len(gc_refs) == 5
        assert all(ref() is None for ref in gc_refs)
    finally:
        if gc_was_enabled:
            gc.enable()

    assert results["has_dict"] is False
    assert results["raw_passthrough_type"] is dict
    assert results["post_forward_passthrough_type"] is dict
    assert results["promoted_types"] == (
        messaging.MessageDict,
        messaging.MessageDict,
        messaging.MessageDict,
    )
    assert results["owners"] == (True, True, True)
    assert proxy_out[0]["body"]["passthrough"] == {"nested": [{"k": "v"}]}
    assert out[0] == {
        "seq": 1,
        "type": "response",
        "request_seq": 1,
        "success": True,
        "command": "setBreakpoints",
        "body": {"breakpoints": [{"verified": True, "line": 12}]},
    }
    for idx, req_seq in enumerate((2, 3, 4), start=1):
        assert out[idx]["request_seq"] == req_seq
        assert out[idx]["success"] is False
        assert "Invalid message: missing property 'nonexistent'" in out[idx]["message"]


def test_send_events_coalesces_writes_and_preserves_seq_order():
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
    stream = messaging.JsonIOStream(io.BytesIO(), writer, "coalesced")
    channel = messaging.JsonMessageChannel(stream)

    channel.send_event("initialized", {})
    writer.write_calls = 0
    writer.flush_calls = 0

    channel.send_events(
        "thread",
        [
            {"reason": "started", "threadId": 10, "name": "t-10"},
            {"reason": "started", "threadId": 11, "name": "t-11"},
            {},
        ],
    )
    assert writer.write_calls == 1
    assert writer.flush_calls == 1

    channel.send_event("continued", {"allThreadsContinued": True})

    reader = messaging.JsonIOStream(io.BytesIO(writer.getvalue()), io.BytesIO(), "in")
    decoded = [reader.read_json() for _ in range(5)]
    assert [m["seq"] for m in decoded] == [1, 2, 3, 4, 5]
    assert decoded[1] == {
        "seq": 2,
        "type": "event",
        "event": "thread",
        "body": {"reason": "started", "threadId": 10, "name": "t-10"},
    }
    assert decoded[3] == {"seq": 4, "type": "event", "event": "thread"}

    channel.close()
    with pytest.raises(messaging.NoMoreMessages):
        channel.send_events("thread", [{"reason": "started", "threadId": 12}])

    # Also verify write_json_batch memoryview writes round-trip over _SocketIO.
    left_sock, right_sock = socket.socketpair()
    out_channel = messaging.JsonMessageChannel(
        messaging.JsonIOStream.from_socket(left_sock, "out-sock")
    )
    in_stream = messaging.JsonIOStream.from_socket(right_sock, "in-sock")
    try:
        out_channel.send_events(
            "thread",
            [
                {"reason": "started", "threadId": 20, "name": "t-20"},
                {"reason": "started", "threadId": 21, "name": "t-21"},
            ],
        )
        assert [in_stream.read_json(), in_stream.read_json()] == [
            {
                "seq": 1,
                "type": "event",
                "event": "thread",
                "body": {"reason": "started", "threadId": 20, "name": "t-20"},
            },
            {
                "seq": 2,
                "type": "event",
                "event": "thread",
                "body": {"reason": "started", "threadId": 21, "name": "t-21"},
            },
        ]
    finally:
        out_channel.close()
        in_stream.close()
        left_sock.close()
        right_sock.close()
