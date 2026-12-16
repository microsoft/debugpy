# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""An implementation of the session and presentation layers as used in the Debug
Adapter Protocol (DAP): channels and their lifetime, JSON messages, requests,
responses, and events.

https://microsoft.github.io/debug-adapter-protocol/overview#base-protocol
"""

from __future__ import annotations

import contextlib
import errno
import functools
import io
import itertools
import math
import os
import selectors
import socket
import stat
import sys
import threading
import time
import weakref

if os.name == "nt":
    import _winapi
    import msvcrt

from debugpy.common import json, log, sockets, util
from debugpy.common._real_threading import (
    RealCondition,
    RealThread,
    _real_allocate_lock,
)
from debugpy.common.typing import override
from debugpy.common.util import hide_thread_from_debugger

_default_log_info = log.info


class JsonIOError(IOError):
    """Indicates that a read or write operation on JsonIOStream has failed."""

    def __init__(self, *args, **kwargs):
        stream = kwargs.pop("stream")
        cause = kwargs.pop("cause", None)
        if not len(args) and cause is not None:
            args = [str(cause)]
        super().__init__(*args, **kwargs)

        self.stream = stream
        """The stream that couldn't be read or written.

        Set by JsonIOStream.read_json() and JsonIOStream.write_json().

        JsonMessageChannel relies on this value to decide whether a NoMoreMessages
        instance that bubbles up to the message loop is related to that loop.
        """

        self.cause = cause
        """The underlying exception, if any."""


class NoMoreMessages(JsonIOError, EOFError):
    """Indicates that there are no more messages that can be read from or written
    to a stream.
    """

    def __init__(self, *args, **kwargs):
        args = args if len(args) else ["No more messages"]
        super().__init__(*args, **kwargs)


class _SocketIO:
    """Buffered reader and unbuffered writer over a blocking socket.

    Using a single object for both ``reader`` and ``writer`` preserves
    ``JsonIOStream._shared_reader_writer == True`` on socket streams while
    avoiding ``io.BufferedReader(sock.makefile("rb", 0))``:
    - On Windows, ``os.fstat(sock.fileno())`` raises ``WinError 6`` since Winsock
      handles are not CRT file descriptors.
    - ``io.BufferedReader`` holds an internal lock across blocking reads, which
      would block ``JsonIOStream.close()`` before ``sock.shutdown()`` can wake a
      blocked ``recv()``.
    """

    __slots__ = ("_sock", "_buffer_size", "_buf", "_pos", "_closed")

    def __init__(self, sock, buffer_size=65536):
        self._sock = sock
        self._buffer_size = buffer_size
        self._buf = bytearray()
        self._pos = 0
        self._closed = False

    @property
    def closed(self):
        return self._closed

    def readable(self):
        return True

    def writable(self):
        return True

    def _compact_if_needed(self):
        pos = self._pos
        if pos > 0:
            if pos >= len(self._buf):
                self._buf.clear()
                self._pos = 0
            elif pos >= (self._buffer_size >> 1):
                del self._buf[:pos]
                self._pos = 0

    def _fill(self):
        sock = self._sock
        if self._closed or sock is None:
            return False
        self._compact_if_needed()
        while True:
            try:
                chunk = sock.recv(self._buffer_size)
                break
            except InterruptedError:
                if self._closed:
                    return False
                continue
        if not chunk:
            return False
        self._buf.extend(chunk)
        return True

    def readline(self):
        if self._closed:
            return b""
        buf = self._buf
        search_pos = self._pos
        while True:
            nl = buf.find(b"\n", search_pos)
            if nl != -1:
                end = nl + 1
                line = bytes(buf[self._pos : end])
                if end >= len(buf):
                    buf.clear()
                    self._pos = 0
                else:
                    self._pos = end
                return line
            unsearched = len(buf) - self._pos
            if not self._fill():
                if self._pos < len(buf):
                    line = bytes(buf[self._pos :])
                    buf.clear()
                    self._pos = 0
                    return line
                return b""
            search_pos = self._pos + unsearched

    def read(self, size=-1):
        if self._closed or size == 0:
            return b""
        buf = self._buf
        pos = self._pos
        avail = len(buf) - pos
        if size is not None and size > 0:
            if avail >= size:
                end = pos + size
                data = bytes(buf[pos:end])
                if end >= len(buf):
                    buf.clear()
                    self._pos = 0
                else:
                    self._pos = end
                return data

            if avail > 0:
                chunks = [bytes(buf[pos:])]
                buf.clear()
                self._pos = 0
                remaining = size - avail
            else:
                chunks = []
                remaining = size

            while remaining > 0 and not self._closed:
                sock = self._sock
                if sock is None:
                    break
                read_size = max(remaining, self._buffer_size)
                try:
                    chunk = sock.recv(read_size)
                except InterruptedError:
                    continue
                if not chunk:
                    break
                if len(chunk) <= remaining:
                    chunks.append(chunk)
                    remaining -= len(chunk)
                else:
                    chunks.append(chunk[:remaining])
                    buf.extend(chunk[remaining:])
                    self._pos = 0
                    remaining = 0

            if not chunks:
                return b""
            return chunks[0] if len(chunks) == 1 else b"".join(chunks)

        chunks = [bytes(buf[pos:])] if avail > 0 else []
        buf.clear()
        self._pos = 0
        while not self._closed:
            sock = self._sock
            if sock is None:
                break
            try:
                chunk = sock.recv(self._buffer_size)
            except InterruptedError:
                continue
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)

    def write(self, data):
        sock = self._sock
        if self._closed or sock is None:
            raise ValueError("I/O operation on closed socket")
        while True:
            try:
                return sock.send(data)
            except InterruptedError:
                if self._closed:
                    raise ValueError("I/O operation on closed socket")
                continue

    def flush(self):
        if self._closed:
            raise ValueError("I/O operation on closed socket")

    def close(self):
        self._closed = True
        self._sock = None


class _CancellablePipeReader(io.RawIOBase):
    """Keeps a pipe descriptor alive until reads finish, including EINTR retries."""

    def __init__(self, reader):
        self._reader = None
        super().__init__()
        self._io_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._cancelled = False
        with contextlib.ExitStack() as resources:
            wake_read, self._wake_write = os.pipe()
            resources.callback(os.close, wake_read)
            resources.callback(os.close, self._wake_write)
            self._selector = resources.enter_context(selectors.DefaultSelector())
            self._selector.register(reader, selectors.EVENT_READ)
            self._selector.register(wake_read, selectors.EVENT_READ)
            os.set_blocking(reader.fileno(), False)
            self._resources = resources.pop_all()
            self._reader = reader

    def readable(self):
        return True

    def readinto(self, buffer):
        with self._io_lock:
            if self.closed:
                raise ValueError("I/O operation on closed file")
            if not len(buffer):
                return 0
            while True:
                with self._state_lock:
                    if self._cancelled:
                        return 0
                    chunk = self._reader.read(len(buffer))
                if chunk is not None:
                    buffer[: len(chunk)] = chunk
                    return len(chunk)
                self._selector.select()

    def cancel(self):
        with self._state_lock:
            if not self._cancelled:
                self._cancelled = True
                os.write(self._wake_write, b"\0")

    def close(self):
        if self.closed:
            return
        if self._reader is None:
            super().close()
            return
        self.cancel()
        with self._io_lock:
            if self.closed:
                return
            try:
                self._reader.close()
            finally:
                try:
                    self._resources.close()
                finally:
                    super().close()


@functools.cache
def _windows_pipe_canceller():
    import ctypes
    from ctypes import wintypes

    cancel_io = ctypes.WinDLL("kernel32", use_last_error=True).CancelIoEx
    cancel_io.argtypes = (wintypes.HANDLE, wintypes.LPVOID)
    cancel_io.restype = wintypes.BOOL

    def cancel_pending(handle):
        if cancel_io(handle, None):
            return True
        error = ctypes.get_last_error()
        if error == 1168:  # ERROR_NOT_FOUND (no pending I/O on this handle).
            return False
        raise ctypes.WinError(error)

    return cancel_pending


class _WindowsPipeReader(io.RawIOBase):
    """Issues blocking reads on an owned pipe handle until closed."""

    _CANCEL_TIMEOUT = 5.0
    _CANCEL_RETRY_INITIAL = 0.001
    _CANCEL_RETRY_MAX = 0.05
    _CANCEL_UNWIND_GRACE = 1.0

    def __init__(self, reader):
        self._state = RealCondition()
        self._reader = None
        super().__init__()
        self._reading = False
        self._closing = False
        self._cancel_requested = False
        self._close_on_read_exit = False
        self._cancel_pending = _windows_pipe_canceller()
        self._handle = msvcrt.get_osfhandle(reader.fileno())
        # SetNamedPipeHandleState also works on Python 3.10/3.11.
        _winapi.SetNamedPipeHandleState(self._handle, 0, None, None)  # PIPE_WAIT
        # Preserve any buffered bytes without waiting to fill the requested size.
        self._read_chunk = (
            reader.read1 if isinstance(reader, io.BufferedReader) else reader.read
        )
        self._reader = reader

    def readable(self):
        return True

    def readinto(self, buffer):
        with self._state:
            while self._reading and not self._closing:
                self._state.wait()
            if self.closed:
                raise ValueError("I/O operation on closed file")
            if self._closing or not len(buffer):
                return 0
            self._reading = True

        try:
            chunk = self._read_chunk(len(buffer))
            if chunk is None:
                raise BlockingIOError(errno.EWOULDBLOCK, "Expected a blocking pipe")
            buffer[: len(chunk)] = chunk
            return len(chunk)
        except BrokenPipeError:
            return 0
        except OSError as exc:
            with self._state:
                winerror = getattr(exc, "winerror", None)
                # FileIO can translate ERROR_OPERATION_ABORTED to CRT EINVAL.
                if self._cancel_requested and (
                    winerror == _winapi.ERROR_OPERATION_ABORTED
                    or (winerror is None and exc.errno == errno.EINVAL)
                ):
                    return 0
            raise
        finally:
            with self._state:
                try:
                    if self._close_on_read_exit:
                        # The close caller must not release the descriptor while
                        # ReadFile still owns it. The returning reader does so instead.
                        try:
                            self._close_reader()
                        except OSError:
                            log.swallow_exception(
                                "Error closing Windows pipe after its read"
                            )
                finally:
                    self._reading = False
                    self._state.notify_all()

    def cancel(self):
        with self._state:
            if not self._closing:
                self._closing = True
                self._state.notify_all()
            deadline = time.monotonic() + self._CANCEL_TIMEOUT
            retry_delay = self._CANCEL_RETRY_INITIAL
            try:
                while self._reading:
                    remaining = deadline - time.monotonic()
                    if not self._cancel_requested:
                        self._cancel_requested = self._cancel_pending(self._handle)
                        if self._cancel_requested:
                            # Cancellation was just accepted; ensure a bounded
                            # minimum window for the kernel read to unwind.
                            unwind_floor = min(
                                self._CANCEL_TIMEOUT, self._CANCEL_UNWIND_GRACE
                            )
                            if remaining < unwind_floor:
                                deadline = time.monotonic() + unwind_floor
                                remaining = unwind_floor
                    if remaining <= 0:
                        raise TimeoutError("Timed out cancelling a Windows pipe read")
                    # ERROR_NOT_FOUND can mean the read has not entered the kernel.
                    # Retry with backoff only during close; success still requires
                    # completion.
                    if self._cancel_requested:
                        self._state.wait(remaining)
                    else:
                        self._state.wait(min(remaining, retry_delay))
                        retry_delay = min(retry_delay * 2, self._CANCEL_RETRY_MAX)
            finally:
                if self._reading:
                    self._close_on_read_exit = True

    def close(self):
        with self._state:
            if self.closed or self._close_on_read_exit:
                return
            if self._reader is not None:
                self.cancel()
            self._close_reader()

    def _close_reader(self):
        if self.closed:
            return
        try:
            if self._reader is not None:
                self._reader.close()
        finally:
            super().close()


class JsonIOStream(object):
    """Implements a JSON value stream over two byte streams (input and output).

    Each value is encoded as a DAP packet, with metadata headers and a JSON payload.
    """

    MAX_BODY_SIZE = 0xFFFFFF

    json_decoder_factory = json.JsonDecoder
    """Used by read_json() when decoder is None."""

    json_encoder_factory = json.JsonEncoder
    """Used by write_json() when encoder is None."""

    @classmethod
    def from_stdio(cls, name="stdio"):
        """Creates a new instance that receives messages from sys.stdin, and sends
        them to sys.stdout.
        """
        return cls(sys.stdin.buffer, sys.stdout.buffer, name)

    @classmethod
    def from_process(cls, process, name="stdio"):
        """Creates a new instance that receives messages from process.stdin, and sends
        them to process.stdout.
        """
        return cls(process.stdout, process.stdin, name)

    @classmethod
    def from_socket(cls, sock, name=None):
        """Creates a new instance that sends and receives messages over a socket."""
        sock.settimeout(None)  # make socket blocking
        if (
            sock.family in (socket.AF_INET, socket.AF_INET6)
            and sock.type == socket.SOCK_STREAM
            and sock.proto in (0, socket.IPPROTO_TCP)
        ):
            # Avoid waiting for a delayed ACK between consecutive DAP messages.
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except (AttributeError, OSError) as exc:
                log.debug("Could not enable TCP_NODELAY for {0}: {1}", sock, exc)
        if name is None:
            name = repr(sock)

        socket_io = _SocketIO(sock)

        # _SocketIO.close() doesn't close the underlying socket.
        def cleanup():
            sockets.close_socket(sock)

        def shutdown_write():
            sock.shutdown(socket.SHUT_WR)

        return cls(socket_io, socket_io, name, cleanup, shutdown_write=shutdown_write)

    def __init__(
        self, reader, writer, name=None, cleanup=lambda: None, *, shutdown_write=None
    ):
        """Creates a new JsonIOStream.

        reader must be a BytesIO-like object, from which incoming messages will be
        read by read_json().

        writer must be a BytesIO-like object, into which outgoing messages will be
        written by write_json().

        cleanup must be a callable; it will be invoked without arguments when the
        stream is closed.

        shutdown_write, if supplied, must finish the write side without closing
        the reader. It is required when reader and writer are the same object.

        reader.readline() must treat "\n" as the line terminator, and must leave "\r"
        as is - it must not replace "\r\n" with "\n" automatically, as TextIO does.
        """

        if name is None:
            name = f"reader={reader!r}, writer={writer!r}"

        self.name = name
        self._shared_reader_writer = reader is writer
        self._pipe_reader = None
        if (
            os.name in ("posix", "nt")
            and isinstance(reader, (io.FileIO, io.BufferedReader))
            and stat.S_ISFIFO(os.fstat(reader.fileno()).st_mode)
        ):
            with contextlib.ExitStack() as on_error:
                reader_type = (
                    _WindowsPipeReader if os.name == "nt" else _CancellablePipeReader
                )
                pipe_reader = reader_type(reader)
                on_error.callback(pipe_reader.close)
                reader = io.BufferedReader(pipe_reader)
                on_error.pop_all()
            self._pipe_reader = pipe_reader
        self._reader = reader
        self._writer = writer
        self._cleanup = cleanup
        self._shutdown_write = shutdown_write
        self._cached_decoder_factory = None
        self._cached_decoder = None
        self._cached_encoder_factory = None
        self._cached_encoder = None
        self._close_lock = _real_allocate_lock()
        self._closed = False
        self._write_closed = False

    def close_write(self):
        """Finishes outgoing messages while leaving incoming messages readable."""

        with self._close_lock:
            if self._closed or self._write_closed:
                return
            if self._shutdown_write is None and self._shared_reader_writer:
                raise JsonIOError(
                    "Stream does not support write-side shutdown", stream=self
                )
            self._write_closed = True

        log.info("Closing write side of {0} message stream", self.name)
        try:
            if self._shutdown_write is not None:
                self._shutdown_write()
            else:
                self._writer.close()
        except OSError as exc:
            raise JsonIOError(stream=self, cause=exc) from exc

    def close(self):
        """Closes the stream, the reader, and the writer."""

        with self._close_lock:
            if self._closed:
                return
            self._closed = True

        log.info("Closing {0} message stream", self.name)
        try:
            with contextlib.ExitStack() as cleanup:
                cleanup.callback(self._cleanup)
                if isinstance(self._pipe_reader, _WindowsPipeReader):
                    # If a read could not be cancelled, it closes the raw reader on
                    # return. Do not wait on the outer BufferedReader's lock.
                    cleanup.callback(self._pipe_reader.close)
                else:
                    cleanup.callback(self._reader.close)
                if not self._shared_reader_writer:
                    cleanup.callback(self._writer.close)
                if self._pipe_reader is not None:
                    self._pipe_reader.cancel()
        except Exception:  # pragma: no cover
            log.reraise_exception("Error while closing {0} message stream", self.name)

    def _log_message(self, dir, data, logger=log.info):
        return logger("{0} {1} {2}", self.name, dir, data)

    def _read_line(self, reader):
        if self._closed:
            raise NoMoreMessages(stream=self)
        try:
            line = reader.readline()
        except Exception as exc:
            raise NoMoreMessages(str(exc), stream=self, cause=exc) from exc
        if not line:
            raise NoMoreMessages(stream=self)
        if line.endswith(b"\r\n"):
            return line[:-2]

        chunks = [line]
        while True:
            if self._closed:
                raise NoMoreMessages(stream=self)
            try:
                chunk = reader.readline()
            except Exception as exc:
                raise NoMoreMessages(str(exc), stream=self, cause=exc) from exc
            if not chunk:
                raise NoMoreMessages(stream=self)
            chunks.append(chunk)
            if chunk.endswith(b"\n"):
                joined = b"".join(chunks)
                if joined.endswith(b"\r\n"):
                    return joined[:-2]

    def read_json(self, decoder=None):
        """Read a single JSON value from reader.

        Returns JSON value as parsed by decoder.decode(), or raises NoMoreMessages
        if there are no more values to be read.
        """

        if self._closed:
            raise NoMoreMessages(stream=self)
        if decoder is None:
            factory = self.json_decoder_factory
            if self._cached_decoder_factory is not factory:
                self._cached_decoder = factory()
                self._cached_decoder_factory = factory
            decoder = self._cached_decoder
        reader = self._reader

        # If any error occurs while reading and parsing the message, log the original
        # raw message data as is, so that it's possible to diagnose missing or invalid
        # headers, encoding issues, JSON syntax errors etc.
        def log_message_and_reraise_exception(format_string="", *args, **kwargs):
            if format_string:
                format_string += "\n\n"
            format_string += "{name} -->\n{raw_lines}"

            raw_chunks = []
            for header_line in header_lines:
                raw_chunks.append(header_line)
                raw_chunks.append(b"\n")
            raw_chunks.extend(body_chunks)
            raw_lines = b"".join(raw_chunks).split(b"\n")
            raw_lines = "\n".join(repr(line) for line in raw_lines)

            log.reraise_exception(
                format_string, *args, name=self.name, raw_lines=raw_lines, **kwargs
            )

        header_lines = []
        body_chunks = []
        headers = {}

        while True:
            try:
                line = self._read_line(reader)
            except Exception:  # pragma: no cover
                # Only log it if we have already read some headers, and are looking
                # for a blank line terminating them. If this is the very first read,
                # there's no message data to log in any case, and the caller might
                # be anticipating the error - e.g. NoMoreMessages on disconnect.
                if headers:
                    log_message_and_reraise_exception(
                        "Error while reading message headers:"
                    )
                else:
                    raise

            header_lines.append(line)
            if line == b"":
                break

            key, _, value = line.partition(b":")
            headers[key] = value

        try:
            length = int(headers[b"Content-Length"])
            if not (0 <= length <= self.MAX_BODY_SIZE):
                raise ValueError
        except (KeyError, ValueError):  # pragma: no cover
            try:
                raise IOError("Content-Length is missing or invalid:")
            except Exception:
                log_message_and_reraise_exception()

        body_remaining = length
        while body_remaining > 0:
            try:
                chunk = reader.read(body_remaining)
                if not chunk:
                    raise EOFError
            except Exception as exc:
                # Not logged due to https://github.com/microsoft/ptvsd/issues/1699
                raise NoMoreMessages(str(exc), stream=self, cause=exc) from exc

            body_chunks.append(chunk)
            body_remaining -= len(chunk)
        assert body_remaining == 0

        if len(body_chunks) == 1:
            body = body_chunks[0]
        elif body_chunks:
            body = b"".join(body_chunks)
        else:
            body = b""
        try:
            body = body.decode("utf-8")
        except Exception:  # pragma: no cover
            log_message_and_reraise_exception()

        try:
            body = decoder.decode(body)
        except Exception:  # pragma: no cover
            log_message_and_reraise_exception()

        # If parsed successfully, log as JSON for readability.
        self._log_message("-->", body)
        return body

    def write_json(self, value, encoder=None):
        """Write a single JSON value into writer.

        Value is written as encoded by encoder.encode().
        """

        if self._closed or self._write_closed:
            # Don't log this - it's a common pattern to write to a stream while
            # anticipating EOFError from it in case it got closed concurrently.
            raise NoMoreMessages(stream=self)

        if encoder is None:
            factory = self.json_encoder_factory
            if self._cached_encoder_factory is not factory:
                self._cached_encoder = factory()
                self._cached_encoder_factory = factory
            encoder = self._cached_encoder
        writer = self._writer

        # Format the value as a message, and try to log any failures using as much
        # information as we already have at the point of the failure. For example,
        # if it fails after it is serialized to JSON, log that JSON.

        try:
            body = encoder.encode(value)
        except Exception:  # pragma: no cover
            self._log_message("<--", repr(value), logger=log.reraise_exception)
        body = body.encode("utf-8")

        header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
        data = header + body
        data_written = 0
        try:
            while data_written < len(data):
                written = writer.write(data[data_written:])
                data_written += written
            writer.flush()
        except Exception as exc:  # pragma: no cover
            try:
                self._log_message("<--", value, logger=log.swallow_exception)
            except Exception:
                pass
            raise JsonIOError(stream=self, cause=exc)

        try:
            self._log_message("<--", value)
        except Exception:
            # The message is already flushed on the wire; never report a
            # post-flush logging error (e.g., RecursionError) as a send failure.
            pass

    def write_json_batch(self, values, encoder=None):
        """Write multiple JSON values into writer in a single coalesced write."""
        if not values:
            return
        if self._closed or self._write_closed:
            raise NoMoreMessages(stream=self)

        if encoder is None:
            factory = self.json_encoder_factory
            if self._cached_encoder_factory is not factory:
                self._cached_encoder = factory()
                self._cached_encoder_factory = factory
            encoder = self._cached_encoder
        writer = self._writer

        chunks = []
        for value in values:
            try:
                body = encoder.encode(value)
            except Exception:  # pragma: no cover
                self._log_message("<--", repr(value), logger=log.reraise_exception)
            raw = body.encode("utf-8")
            chunks.append(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii"))
            chunks.append(raw)

        data = memoryview(b"".join(chunks))
        data_written = 0
        try:
            while data_written < len(data):
                written = writer.write(data[data_written:])
                data_written += written
            writer.flush()
        except Exception as exc:  # pragma: no cover
            for value in values:
                try:
                    self._log_message("<--", value, logger=log.swallow_exception)
                except Exception:
                    pass
            raise JsonIOError(stream=self, cause=exc)

        if (
            "info" in log._levels
            or log.info is not _default_log_info
            or type(self)._log_message is not JsonIOStream._log_message
            or "_log_message" in self.__dict__
        ):
            for value in values:
                try:
                    self._log_message("<--", value)
                except Exception:
                    pass

    def __repr__(self):
        return f"{type(self).__name__}({self.name!r})"


class MessageDict(dict):
    """A specialized dict that is used for JSON message payloads - Request.arguments,
    Response.body, and Event.body.

    For all members that normally throw KeyError when a requested key is missing, this
    dict raises InvalidMessageError instead. Thus, a message handler can skip checks
    for missing properties, and just work directly with the payload on the assumption
    that it is valid according to the protocol specification; if anything is missing,
    it will be reported automatically in the proper manner.

    Nested plain dicts and lists of dicts are lazily promoted to MessageDict instances
    sharing the owning Message reference on lookup, enabling chained access such as
    ``d["a"]["b"]["c"]`` without eagerly wrapping uninspected payloads during JSON
    deserialization.
    """

    __slots__ = ("_message_ref", "__weakref__")

    def __init__(self, message, items=None):
        if items is None:
            super().__init__()
        else:
            super().__init__(items)

        self._message_ref = None
        self.message = message

    @classmethod
    def _wrap(cls, items, message_ref):
        d = cls.__new__(cls)
        if items is None:
            dict.__init__(d)
        else:
            dict.__init__(d, items)
        d._message_ref = message_ref
        return d

    def _promote(self, value):
        t = type(value)
        if t is dict:
            return MessageDict._wrap(value, self._message_ref)
        if t is list:
            self._promote_list(value)
        return value

    def _promote_list(self, items):
        ref = self._message_ref
        for i, item in enumerate(items):
            t = type(item)
            if t is dict:
                items[i] = MessageDict._wrap(item, ref)
            elif t is list:
                self._promote_list(item)

    @property
    def message(self):
        """The Message object that owns this dict.

        For any instance exposed via a Message object corresponding to some incoming
        message, it is guaranteed to reference that Message object. There is no similar
        guarantee for outgoing messages.
        """
        ref = self._message_ref
        return None if ref is None else ref()

    @message.setter
    def message(self, value):
        assert value is None or isinstance(value, Message)
        self._message_ref = None if value is None else weakref.ref(value)

    @override
    def __repr__(self):
        try:
            return format(json.repr(self))
        except Exception:  # pragma: no cover
            return super().__repr__()

    def __call__(self, key, validate, optional=False):
        """Like get(), but with validation.

        The item is first retrieved as if with self.get(key, default=()) - the default
        value is () rather than None, so that JSON nulls are distinguishable from
        missing properties.

        If optional=True, and the value is (), it's returned as is. Otherwise, the
        item is validated by invoking validate(item) on it.

        If validate=False, it's treated as if it were (lambda x: x) - i.e. any value
        is considered valid, and is returned unchanged. If validate is a type or a
        tuple, it's treated as json.of_type(validate). Otherwise, if validate is not
        callable(), it's treated as json.default(validate).

        If validate() returns successfully, the item is substituted with the value
        it returns - thus, the validator can e.g. replace () with a suitable default
        value for the property.

        If validate() raises TypeError or ValueError, raises InvalidMessageError with
        the same text that applies_to(self.messages).

        See debugpy.common.json for reusable validators.
        """

        if validate is None:
            validate = lambda x: x
        elif isinstance(validate, type) or isinstance(validate, tuple):
            validate = json.of_type(validate, optional=optional)
        elif not callable(validate):
            validate = json.default(validate)

        value = self.get(key, ())
        try:
            value = validate(value)
        except (TypeError, ValueError) as exc:
            message = Message if self.message is None else self.message
            err = str(exc)
            if not err.startswith("["):
                err = " " + err
            raise message.isnt_valid("{0}{1}", json.repr(key), err)
        return self._promote(value)

    @override
    def __getitem__(self, key):
        try:
            value = dict.__getitem__(self, key)
        except KeyError:
            message = Message if self.message is None else self.message
            raise message.isnt_valid("missing property {0!r}", key)
        t = type(value)
        if t is dict:
            value = MessageDict._wrap(value, self._message_ref)
            dict.__setitem__(self, key, value)
        elif t is list:
            self._promote_list(value)
        return value

    @override
    def get(self, key, default=None):
        if key not in self:
            return default
        return self[key]

    @override
    def setdefault(self, key, default=None):
        if key not in self:
            dict.__setitem__(self, key, default)
        return self[key]

    @override
    def __delitem__(self, key):
        try:
            dict.__delitem__(self, key)
        except KeyError:
            message = Message if self.message is None else self.message
            raise message.isnt_valid("missing property {0!r}", key)

    @override
    def pop(self, key, *args):
        try:
            value = dict.pop(self, key, *args)
        except KeyError:
            message = Message if self.message is None else self.message
            raise message.isnt_valid("missing property {0!r}", key)
        return self._promote(value)


def _attach_message_ref(value, ref):
    if isinstance(value, MessageDict):
        if value._message_ref is None:
            value._message_ref = ref
        return value
    t = type(value)
    if t is dict:
        return MessageDict._wrap(value, ref)
    if t is list:
        for i, item in enumerate(value):
            if type(item) in (dict, list) or isinstance(item, MessageDict):
                value[i] = _attach_message_ref(item, ref)
    return value


def _payload(value):
    """JSON validator for message payload.

    If that value is missing or null, it is treated as if it were {}.
    """

    if value is not None and value != ():
        return value

    return MessageDict._wrap(None, None)


class Message(object):
    """Represents a fully parsed incoming or outgoing message.

    https://microsoft.github.io/debug-adapter-protocol/specification#protocolmessage
    """

    def __init__(self, channel, seq, json=None):
        self.channel = channel

        self.seq = seq
        """Sequence number of the message in its channel.

        This can be None for synthesized Responses.
        """

        self.json = json
        """For incoming messages, the MessageDict containing raw JSON from which
        this message was originally parsed.
        """
        if isinstance(json, MessageDict) and json._message_ref is None:
            json._message_ref = weakref.ref(self)

    def __str__(self):
        return json.repr(self.json) if self.json is not None else repr(self)

    @property
    def description(self):
        return self.describe()

    def describe(self):
        """A brief description of the message that is enough to identify it.

        Examples:
        '#1 request "launch" from IDE'
        '#2 response to #1 request "launch" from IDE'.
        """
        raise NotImplementedError

    @property
    def payload(self) -> MessageDict:
        """Payload of the message - self.body or self.arguments, depending on the
        message type.
        """
        raise NotImplementedError

    def __call__(self, *args, **kwargs):
        """Same as self.payload(...)."""
        return self.payload(*args, **kwargs)

    def __contains__(self, key):
        """Same as (key in self.payload)."""
        return key in self.payload

    def is_event(self, *event):
        """Returns True if this message is an Event of one of the specified types."""
        if not isinstance(self, Event):
            return False
        return event == () or self.event in event

    def is_request(self, *command):
        """Returns True if this message is a Request of one of the specified types."""
        if not isinstance(self, Request):
            return False
        return command == () or self.command in command

    def is_response(self, *command):
        """Returns True if this message is a Response to a request of one of the
        specified types.
        """
        if not isinstance(self, Response):
            return False
        return command == () or self.request.command in command

    def error(self, exc_type, format_string, *args, **kwargs):
        """Returns a new exception of the specified type from the point at which it is
        invoked, with the specified formatted message as the reason.

        The resulting exception will have its cause set to the Message object on which
        error() was called. Additionally, if that message is a Request, a failure
        response is immediately sent.
        """

        assert issubclass(exc_type, MessageHandlingError)

        silent = kwargs.pop("silent", False)
        reason = format_string.format(*args, **kwargs)
        exc = exc_type(reason, self, silent)  # will log it

        if isinstance(self, Request):
            self.respond(exc)
        return exc

    def isnt_valid(self, *args, **kwargs):
        """Same as self.error(InvalidMessageError, ...)."""
        return self.error(InvalidMessageError, *args, **kwargs)

    def cant_handle(self, *args, **kwargs):
        """Same as self.error(MessageHandlingError, ...)."""
        return self.error(MessageHandlingError, *args, **kwargs)


class Event(Message):
    """Represents an incoming event.

    https://microsoft.github.io/debug-adapter-protocol/specification#event

    It is guaranteed that body is a MessageDict associated with this Event, and so
    are all the nested dicts in it. If "body" was missing or null in JSON, body is
    an empty dict.

    To handle the event, JsonMessageChannel tries to find a handler for this event in
    JsonMessageChannel.handlers. Given event="X", if handlers.X_event exists, then it
    is the specific handler for this event. Otherwise, handlers.event must exist, and
    it is the generic handler for this event. A missing handler is a fatal error.

    No further incoming messages are processed until the handler returns, except for
    responses to requests that have wait_for_response() invoked on them.

    To report failure to handle the event, the handler must raise an instance of
    MessageHandlingError that applies_to() the Event object it was handling. Any such
    failure is logged, after which the message loop moves on to the next message.

    Helper methods Message.isnt_valid() and Message.cant_handle() can be used to raise
    the appropriate exception type that applies_to() the Event object.
    """

    def __init__(self, channel, seq, event, body, json=None):
        super().__init__(channel, seq, json)

        self.event = event

        if json is not None:
            ref = (
                json._message_ref
                if isinstance(json, MessageDict) and json._message_ref is not None
                else weakref.ref(self)
            )
            body = _attach_message_ref(body, ref)
        self.body = body

    @override
    def describe(self):
        return f"#{self.seq} event {json.repr(self.event)} from {self.channel}"

    @property
    @override
    def payload(self):
        return self.body

    @staticmethod
    def _parse(channel, message_dict):
        seq = message_dict("seq", int)
        event = message_dict("event", str)
        body = message_dict("body", _payload)
        message = Event(channel, seq, event, body, json=message_dict)
        channel._enqueue_handlers(message, message._handle)
        channel._notify_incoming(message)

    def _handle(self):
        channel = self.channel
        handler = channel._get_handler_for("event", self.event)
        try:
            try:
                result = handler(self)
                assert result is None, (
                    f"Handler {util.srcnameof(handler)} tried to respond to {self.describe()}."
                )
            except MessageHandlingError as exc:
                if not exc.applies_to(self):
                    raise
                log.error(
                    "Handler {0}\ncouldn't handle {1}:\n{2}",
                    util.srcnameof(handler),
                    self.describe(),
                    str(exc),
                )
        except Exception as exc:
            if channel._is_closing_error(exc):
                raise
            log.reraise_exception(
                "Handler {0}\ncouldn't handle {1}:",
                util.srcnameof(handler),
                self.describe(),
            )


NO_RESPONSE = object()
"""Can be returned from a request handler in lieu of the response body, to indicate
that no response is to be sent automatically.

Request.respond() must be invoked explicitly to provide a response, possibly from
an asynchronous callback that completes before the handler returns.
"""


class Request(Message):
    """Represents an incoming or an outgoing request.

    Incoming requests are represented directly by instances of this class.

    Outgoing requests are represented by instances of OutgoingRequest, which provides
    additional functionality to handle responses.

    For incoming requests, it is guaranteed that arguments is a MessageDict associated
    with this Request, and so are all the nested dicts in it. If "arguments" was missing
    or null in JSON, arguments is an empty dict.

    To handle the request, JsonMessageChannel tries to find a handler for this request
    in JsonMessageChannel.handlers. Given command="X", if handlers.X_request exists,
    then it is the specific handler for this request. Otherwise, handlers.request must
    exist, and it is the generic handler for this request. A missing handler is a fatal
    error.

    The handler is then invoked with the Request object as its sole argument.

    If the handler returns NO_RESPONSE, no automatic response to the request is sent.
    It must be sent manually via respond(), which may occur before or after the handler
    returns.

    Otherwise, if the handler itself invokes respond() on the Request, then it must
    not return any value.

    Otherwise, a response to the request is sent with the returned value as the body.

    To fail the request, the handler can return an instance of MessageHandlingError,
    or respond() with one, or raise one such that it applies_to() the Request object
    being handled.

    Helper methods Message.isnt_valid() and Message.cant_handle() can be used to raise
    the appropriate exception type that applies_to() the Request object.
    """

    def __init__(self, channel, seq, command, arguments, json=None):
        super().__init__(channel, seq, json)

        self.command = command

        if json is not None:
            ref = (
                json._message_ref
                if isinstance(json, MessageDict) and json._message_ref is not None
                else weakref.ref(self)
            )
            arguments = _attach_message_ref(arguments, ref)
        self.arguments = arguments

        self.response = None
        """Response to this request.

        For incoming requests, it is set when respond() sends the response, which may
        occur before or after the request handler returns.

        For outgoing requests, it is set as soon as the response is received, and
        before self._handle_response is invoked.
        """

        self._handling_started = None
        self._handling_finished = False
        self._response_sent_at = None

    @override
    def describe(self):
        return f"#{self.seq} request {json.repr(self.command)} from {self.channel}"

    @property
    @override
    def payload(self):
        return self.arguments

    def respond(self, body):
        if isinstance(body, Exception):
            d = {
                "type": "response",
                "request_seq": self.seq,
                "success": False,
                "command": self.command,
                "message": str(body),
            }
        else:
            d = {
                "type": "response",
                "request_seq": self.seq,
                "success": True,
                "command": self.command,
            }
            if body is not None and body != {}:
                d["body"] = body

        with self.channel:
            assert self.response is None
            with self.channel._send_message(d, already_ordered=True) as seq:
                pass
            self.response = Response(self.channel, seq, self, body)
            if self._handling_started is not None:
                self._response_sent_at = time.perf_counter()
            report_handled = self._handling_finished

        if report_handled:
            self._report_handled()

    def _report_handled(self):
        with self.channel:
            start_time = self._handling_started
            if start_time is None:
                return
            self._handling_started = None
            end_time = self._response_sent_at
            if end_time is None:
                end_time = time.perf_counter()

        cb = getattr(self.channel, "_on_request_handled", None)
        if cb is not None:
            try:
                cb(self.command, (end_time - start_time) * 1000)
            except Exception:
                log.swallow_exception(
                    "Request timing callback failed for {0}:", self.command
                )

    @staticmethod
    def _parse(channel, message_dict):
        seq = message_dict("seq", int)
        command = message_dict("command", str)
        arguments = message_dict("arguments", _payload)
        message = Request(channel, seq, command, arguments, json=message_dict)
        channel._enqueue_handlers(message, message._handle)
        channel._notify_incoming(message)

    def _handle(self):
        channel = self.channel
        handler = channel._get_handler_for("request", self.command)
        self._handling_started = time.perf_counter()
        deferred = False
        try:
            try:
                result = handler(self)
            except MessageHandlingError as exc:
                if not exc.applies_to(self):
                    raise
                result = exc
                log.error(
                    "Handler {0}\ncouldn't handle {1}:\n{2}",
                    util.srcnameof(handler),
                    self.describe(),
                    str(exc),
                )

            if result is NO_RESPONSE:
                deferred = True
                return
            if self.response is not None:
                assert result is None or result is self.response.body, (
                    "Handler {0} for {1} must not return a response body if it has "
                    "already invoked request.respond().".format(
                        util.srcnameof(handler), self.describe()
                    )
                )
            else:
                assert result is not None, (
                    "Handler {0} for {1} must either call request.respond() before it "
                    "returns, or return the response body, or return NO_RESPONSE.".format(
                        util.srcnameof(handler), self.describe()
                    )
                )
                try:
                    self.respond(result)
                except NoMoreMessages as exc:
                    if channel._is_closing_error(exc):
                        raise
                    log.warning(
                        "Channel was closed before the response from handler {0} to {1} could be sent",
                        util.srcnameof(handler),
                        self.describe(),
                    )

        except Exception as exc:
            if channel._is_closing_error(exc):
                raise
            log.reraise_exception(
                "Handler {0}\ncouldn't handle {1}:",
                util.srcnameof(handler),
                self.describe(),
            )
        finally:
            # A deferred response may be sent before or after the handler returns.
            with channel:
                self._handling_finished = True
                report_handled = not deferred or self.response is not None
            if report_handled:
                self._report_handled()


class OutgoingRequest(Request):
    """Represents an outgoing request, for which it is possible to wait for a
    response to be received, and register a response handler.
    """

    _parse = _handle = None

    def __init__(self, channel, seq, command, arguments):
        super().__init__(channel, seq, command, arguments)
        self._response_handlers = []

    @override
    def describe(self):
        return f"{self.seq} request {json.repr(self.command)} to {self.channel}"

    def wait_for_response(self, raise_if_failed=True):
        """Waits until a response is received for this request, records the Response
        object for it in self.response, and returns response.body.

        If no response was received from the other party before the channel closed,
        self.response is a synthesized Response with body=NoMoreMessages().

        If raise_if_failed=True and response.success is False, raises response.body
        instead of returning.
        """

        with self.channel:
            while self.response is None:
                self.channel._handlers_enqueued.wait()

        if raise_if_failed and not self.response.success:
            raise self.response.body
        return self.response.body

    def on_response(self, response_handler):
        """Registers a handler to invoke when a response is received for this request.
        The handler is invoked with Response as its sole argument.

        If response has already been received, invokes the handler immediately.

        It is guaranteed that self.response is set before the handler is invoked.
        If no response was received from the other party before the channel closed,
        self.response is a dummy Response with body=NoMoreMessages().

        The handler is always invoked asynchronously on an unspecified background
        thread - thus, the caller of on_response() can never be blocked or deadlocked
        by the handler.

        No further incoming messages are processed until the handler returns, except for
        responses to requests that have wait_for_response() invoked on them.
        """

        with self.channel:
            self._response_handlers.append(response_handler)
            self._enqueue_response_handlers()

    def _enqueue_response_handlers(self):
        response = self.response
        if response is None:
            # Response._parse() will submit the handlers when response is received.
            return

        def run_handlers():
            for handler in handlers:
                try:
                    try:
                        handler(response)
                    except MessageHandlingError as exc:
                        if not exc.applies_to(response):
                            raise
                        log.error(
                            "Handler {0}\ncouldn't handle {1}:\n{2}",
                            util.srcnameof(handler),
                            response.describe(),
                            str(exc),
                        )
                except Exception as exc:
                    if self.channel._is_closing_error(exc):
                        log.info("Channel closed before response callback could write.")
                    else:
                        log.reraise_exception(
                            "Handler {0}\ncouldn't handle {1}:",
                            util.srcnameof(handler),
                            response.describe(),
                        )

        handlers = self._response_handlers[:]
        self.channel._enqueue_handlers(response, run_handlers)
        del self._response_handlers[:]


class Response(Message):
    """Represents an incoming or an outgoing response to a Request.

    https://microsoft.github.io/debug-adapter-protocol/specification#response

    error_message corresponds to "message" in JSON, and is renamed for clarity.

    If success is False, body is None. Otherwise, it is a MessageDict associated
    with this Response, and so are all the nested dicts in it. If "body" was missing
    or null in JSON, body is an empty dict.

    If this is a response to an outgoing request, it will be handled by the handler
    registered via self.request.on_response(), if any.

    Regardless of whether there is such a handler, OutgoingRequest.wait_for_response()
    can also be used to retrieve and handle the response. If there is a handler, it is
    executed before wait_for_response() returns.

    No further incoming messages are processed until the handler returns, except for
    responses to requests that have wait_for_response() invoked on them.

    To report failure to handle the event, the handler must raise an instance of
    MessageHandlingError that applies_to() the Response object it was handling. Any
    such failure is logged, after which the message loop moves on to the next message.

    Helper methods Message.isnt_valid() and Message.cant_handle() can be used to raise
    the appropriate exception type that applies_to() the Response object.
    """

    def __init__(self, channel, seq, request, body, json=None):
        super().__init__(channel, seq, json)

        if request is None or isinstance(request, OutgoingRequest):
            self._request = request
            self._request_ref = None
        else:
            self._request = None
            self._request_ref = weakref.ref(request)

        if json is not None and not isinstance(body, Exception):
            ref = (
                json._message_ref
                if isinstance(json, MessageDict) and json._message_ref is not None
                else weakref.ref(self)
            )
            body = _attach_message_ref(body, ref)
        self.body = body
        """Body of the response if the request was successful, or an instance
        of some class derived from Exception it it was not.

        If a response was received from the other side, but request failed, it is an
        instance of MessageHandlingError containing the received error message. If the
        error message starts with InvalidMessageError.PREFIX, then it's an instance of
        the InvalidMessageError specifically, and that prefix is stripped.

        If no response was received from the other party before the channel closed,
        it is an instance of NoMoreMessages.
        """

    @property
    def request(self):
        """The request to which this is the response."""
        if self._request is not None:
            return self._request
        ref = self._request_ref
        return None if ref is None else ref()

    @override
    def describe(self):
        return f"#{self.seq} response to {self.request.describe()}"

    @property
    @override
    def payload(self):
        return self.body

    @property
    def success(self):
        """Whether the request succeeded or not."""
        return not isinstance(self.body, Exception)

    @property
    def result(self):
        """Result of the request. Returns the value of response.body, unless it
        is an exception, in which case it is raised instead.
        """
        if self.success:
            return self.body
        else:
            raise self.body

    @staticmethod
    def _parse(channel, message_dict, body=None):
        synthesized = body is not None
        seq = message_dict("seq", int) if not synthesized else None
        request_seq = message_dict("request_seq", int)
        command = message_dict("command", str)
        success = message_dict("success", bool)
        if not synthesized:
            if success:
                body = message_dict("body", _payload)
            else:
                error_message = message_dict("message", str)
                exc_type = MessageHandlingError
                if error_message.startswith(InvalidMessageError.PREFIX):
                    error_message = error_message[len(InvalidMessageError.PREFIX) :]
                    exc_type = InvalidMessageError
                body = exc_type(error_message, silent=True)

        try:
            with channel:
                request = channel._sent_requests.pop(request_seq)
                known_request = True
        except KeyError:
            # Synthetic Request that only has seq and command as specified in response
            # JSON, for error reporting purposes.
            request = OutgoingRequest(channel, request_seq, command, "<unknown>")
            known_request = False

        if not success:
            body.cause = request

        response = Response(channel, seq, request, body, json=message_dict)

        with channel:
            request.response = response
            request._enqueue_response_handlers()

        if not synthesized and known_request:
            channel._notify_incoming(response)

        if known_request:
            return response
        else:
            raise response.isnt_valid(
                "request_seq={0} does not match any known request", request_seq
            )


class Disconnect(Message):
    """A dummy message used to represent disconnect. It's always the last message
    received from any channel.
    """

    def __init__(self, channel):
        super().__init__(channel, None)

    @override
    def describe(self):
        return f"disconnect from {self.channel}"


class MessageHandlingError(Exception):
    """Indicates that a message couldn't be handled for some reason.

    If the reason is a contract violation - i.e. the message that was handled did not
    conform to the protocol specification - InvalidMessageError, which is a subclass,
    should be used instead.

    If any message handler raises an exception not derived from this class, it will
    escape the message loop unhandled, and terminate the process.

    If any message handler raises this exception, but applies_to(message) is False, it
    is treated as if it was a generic exception, as desribed above. Thus, if a request
    handler issues another request of its own, and that one fails, the failure is not
    silently propagated. However, a request that is delegated via Request.delegate()
    will also propagate failures back automatically. For manual propagation, catch the
    exception, and call exc.propagate().

    If any event handler raises this exception, and applies_to(event) is True, the
    exception is silently swallowed by the message loop.

    If any request handler raises this exception, and applies_to(request) is True, the
    exception is silently swallowed by the message loop, and a failure response is sent
    with "message" set to str(reason).

    Note that, while errors are not logged when they're swallowed by the message loop,
    by that time they have already been logged by their __init__ (when instantiated).
    """

    def __init__(self, reason, cause=None, silent=False):
        """Creates a new instance of this class, and immediately logs the exception.

        Message handling errors are logged immediately unless silent=True, so that the
        precise context in which they occured can be determined from the surrounding
        log entries.
        """

        self.reason = reason
        """Why it couldn't be handled. This can be any object, but usually it's either
        str or Exception.
        """

        assert cause is None or isinstance(cause, Message)
        self.cause = cause
        """The Message object for the message that couldn't be handled. For responses
        to unknown requests, this is a synthetic Request.
        """

        if not silent:
            try:
                raise self
            except MessageHandlingError:
                log.swallow_exception()

    def __hash__(self):
        return hash((self.reason, id(self.cause)))

    def __eq__(self, other):
        if not isinstance(other, MessageHandlingError):
            return NotImplemented
        if type(self) is not type(other):
            return NotImplemented
        if self.reason != other.reason:
            return False
        if self.cause is not None and other.cause is not None:
            if self.cause.seq != other.cause.seq:
                return False
        return True

    def __ne__(self, other):
        return not self == other

    def __str__(self):
        return str(self.reason)

    def __repr__(self):
        s = type(self).__name__
        if self.cause is None:
            s += f"reason={self.reason!r})"
        else:
            s += f"channel={self.cause.channel.name!r}, cause={self.cause.seq!r}, reason={self.reason!r})"
        return s

    def applies_to(self, message):
        """Whether this MessageHandlingError can be treated as a reason why the
        handling of message failed.

        If self.cause is None, this is always true.

        If self.cause is not None, this is only true if cause is message.
        """
        return self.cause is None or self.cause is message

    def propagate(self, new_cause):
        """Propagates this error, raising a new instance of the same class with the
        same reason, but a different cause.
        """
        raise type(self)(self.reason, new_cause, silent=True)


class InvalidMessageError(MessageHandlingError):
    """Indicates that an incoming message did not follow the protocol specification -
    for example, it was missing properties that are required, or the message itself
    is not allowed in the current state.

    Raised by MessageDict in lieu of KeyError for missing keys.
    """

    PREFIX = "Invalid message: "
    """Automatically prepended to the "message" property in JSON responses, when the
    handler raises InvalidMessageError.

    If a failed response has "message" property that starts with this prefix, it is
    reported as InvalidMessageError rather than MessageHandlingError.
    """

    def __str__(self):
        return InvalidMessageError.PREFIX + str(self.reason)


class JsonMessageChannel(object):
    """Implements a JSON message channel on top of a raw JSON message stream, with
    support for DAP requests, responses, and events.

    The channel can be locked for exclusive use via the with-statement::

        with channel:
            channel.send_request(...)
            # No interleaving messages can be sent here from other threads.
            channel.send_event(...)
    """

    def __init__(self, stream, handlers=None, name=None):
        self.stream = stream
        self.handlers = handlers
        self.name = name if name is not None else stream.name
        self.started = False
        self._lock = threading.RLock()
        self._closed = False
        self._closing = False
        self.disconnect_reason = None
        self._seq_iter = itertools.count(1)
        self._sent_requests = {}  # {seq: Request}
        self._handler_queue = []  # [(what, handler)]
        self._message_handlers_enqueued = 0
        self._message_handlers_completed = 0
        self._pending_message_callbacks = []
        self._incoming_observers = []

        self._handlers_enqueued = RealCondition(self._lock)
        self._handler_thread = None
        self._parser_thread = None

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"{type(self).__name__}({self.name!r})"

    def __enter__(self):
        self._lock.acquire()
        return self

    def __exit__(self, exc_type, exc_value, exc_tb):
        self._lock.release()

    @property
    def is_closed(self):
        with self:
            return self._closed

    @contextlib.contextmanager
    def watch_incoming(self, callback):
        """Observes parsed incoming messages (and Disconnect on EOF) without
        waiting for handler dispatch.

        Yields a snapshot of any messages already queued for handler execution
        when watching starts. Callbacks are invoked outside the channel lock.
        """
        with self:
            self._incoming_observers.append(callback)
            queued = [what for what, _ in self._handler_queue]
        try:
            yield queued
        finally:
            with self:
                try:
                    self._incoming_observers.remove(callback)
                except ValueError:
                    pass

    def _notify_incoming(self, message):
        with self:
            observers = list(self._incoming_observers)
        for observer in observers:
            try:
                observer(message)
            except Exception:
                log.swallow_exception(
                    "Incoming message observer failed for {0}:", message.describe()
                )

    def close(self):
        """Closes the underlying stream.

        This does not immediately terminate any handlers that are already executing,
        but they will be unable to respond. No new request or event handlers will
        execute after this method is called, even for messages that have already been
        received. However, response handlers will continue to executed for any request
        that is still pending, as will any handlers registered via on_response().
        """
        with self:
            if self._closed:
                return
            self._closed = True
        # Transport cleanup must not prevent other threads inspecting state or
        # reaching their process cleanup while it waits on I/O.
        self.stream.close()
        self._notify_incoming(Disconnect(self))

    def close_write(self):
        """Stops outgoing messages and new request/event handlers, but keeps reading.

        Hold the channel lock while sending the final message and calling this
        method to prevent another sender from interleaving with write-side shutdown.
        """
        with self:
            if self._closed or self._closing:
                return
            self._closing = True
            self.stream.close_write()

    def _is_closing_error(self, exc):
        if not isinstance(exc, NoMoreMessages) or exc.stream is not self.stream:
            return False
        with self:
            return self._closing

    def start(self):
        """Starts a message loop which parses incoming messages and invokes handlers
        for them on a background thread, until the channel is closed.

        Incoming messages, including responses to requests, will not be processed at
        all until this is invoked.
        """

        assert not self.started
        self.started = True

        self._parser_thread = RealThread(
            target=self._parse_incoming_messages, name=f"{self} message parser"
        )

        hide_thread_from_debugger(self._parser_thread)
        self._parser_thread.daemon = True
        self._parser_thread.start()

    def wait(self, timeout=None, *, wait_for_handlers=True):
        """Waits for the message loop to terminate, and optionally for all enqueued
        Response and disconnect message handlers to finish executing.

        A finite timeout bounds the entire wait, not each thread separately. Raises
        TimeoutError if a waited thread is still alive at the deadline.
        """
        if timeout is not None and (timeout < 0 or not math.isfinite(timeout)):
            raise ValueError("timeout must be finite and nonnegative")
        deadline = None if timeout is None else time.monotonic() + timeout

        def join(thread, kind):
            if thread is None:
                return
            remaining = (
                None if deadline is None else max(0, deadline - time.monotonic())
            )
            try:
                thread.join(remaining)
            except AssertionError:
                log.info("Handled error joining {0} thread.", kind)
            if deadline is not None and thread.is_alive():
                raise TimeoutError(
                    f"Timed out waiting for {kind} thread on channel {self.name!r}."
                )

        join(self._parser_thread, "parser")
        if wait_for_handlers:
            # The parser can start a handler while it is exiting.
            join(self._handler_thread, "handler")

    def on_pending_messages_handled(self, callback):
        """Invokes callback after the message handlers already queued or running finish.

        Does not wait for future messages or for the disconnect handler. If there
        are no pending handlers, invokes callback immediately. Otherwise, invokes
        it on the handler thread, without holding the channel lock.
        """
        with self:
            target = self._message_handlers_enqueued
            if self._message_handlers_completed < target:
                self._pending_message_callbacks.append((target, callback))
                return
        callback()

    # Order of keys for _prettify() - follows the order of properties in
    # https://microsoft.github.io/debug-adapter-protocol/specification
    _prettify_order = (
        "seq",
        "type",
        "request_seq",
        "success",
        "command",
        "event",
        "message",
        "arguments",
        "body",
        "error",
    )

    def _prettify(self, message_dict):
        """Reorders items in a MessageDict such that it is more readable."""
        for key in self._prettify_order:
            if key not in message_dict:
                continue
            value = message_dict[key]
            del message_dict[key]
            message_dict[key] = value

    @contextlib.contextmanager
    def _send_message(self, message, *, close_write=False, already_ordered=False):
        """Sends a new message to the other party.

        Generates a new sequence number for the message, and provides it to the
        caller before the message is sent, using the context manager protocol::

            with send_message(...) as seq:
                # The message hasn't been sent yet.
                ...
            # Now the message has been sent.

        Safe to call concurrently for the same channel from different threads.
        """

        assert "seq" not in message
        with self:
            if self._closing:
                raise NoMoreMessages(stream=self.stream)
            seq = next(self._seq_iter)

        if already_ordered:
            message = {"seq": seq, **message}
        else:
            message = MessageDict(None, message)
            message["seq"] = seq
            self._prettify(message)

        with self:
            if self._closing:
                raise NoMoreMessages(stream=self.stream)
            yield seq
            self.stream.write_json(message)
            if close_write:
                self.close_write()

    def send_request(self, command, arguments=None, on_before_send=None):
        """Sends a new request, and returns the OutgoingRequest object for it.

        If arguments is None or {}, "arguments" will be omitted in JSON.

        If on_before_send is not None, invokes on_before_send() with the request
        object as the sole argument, before the request actually gets sent.

        Does not wait for response - use OutgoingRequest.wait_for_response().

        Safe to call concurrently for the same channel from different threads.
        """

        d = {"type": "request", "command": command}
        if arguments is not None and arguments != {}:
            d["arguments"] = arguments

        with self._send_message(d) as seq:
            # Do not add a new outstanding request after EOF's final response
            # snapshot. Existing request handlers must still be able to respond.
            if self._closed:
                raise NoMoreMessages(stream=self.stream)
            request = OutgoingRequest(self, seq, command, arguments)
            if on_before_send is not None:
                on_before_send(request)
            self._sent_requests[seq] = request
        return request

    def send_event(self, event, body=None, *, close_write=False):
        """Sends a new event.

        If body is None or {}, "body" will be omitted in JSON.

        If close_write is True, finishes outgoing messages immediately after this
        event, without allowing another sender to interleave.

        Safe to call concurrently for the same channel from different threads.
        """

        d = {"type": "event", "event": event}
        if body is not None and body != {}:
            d["body"] = body

        with self._send_message(d, close_write=close_write, already_ordered=True):
            pass

    def send_events(self, event, bodies):
        """Sends multiple events of the same type in a single locked, coalesced write."""
        if not bodies:
            return
        with self:
            if self._closing:
                raise NoMoreMessages(stream=self.stream)
            messages = []
            for body in bodies:
                message = {
                    "seq": next(self._seq_iter),
                    "type": "event",
                    "event": event,
                }
                if body is not None and body != {}:
                    message["body"] = body
                messages.append(message)
            self.stream.write_json_batch(messages)

    def request(self, *args, **kwargs):
        """Same as send_request(...).wait_for_response()"""
        return self.send_request(*args, **kwargs).wait_for_response()

    def propagate(self, message):
        """Sends a new message with the same type and payload.

        If it was a request, returns the new OutgoingRequest object for it.
        """
        assert message.is_request() or message.is_event()
        if message.is_request():
            return self.send_request(message.command, message.arguments)
        else:
            self.send_event(message.event, message.body)

    def delegate(self, message):
        """Like propagate(message).wait_for_response(), but will also propagate
        any resulting MessageHandlingError back.
        """
        try:
            result = self.propagate(message)
            if result.is_request():
                result = result.wait_for_response()
            return result
        except MessageHandlingError as exc:
            exc.propagate(message)

    def _parse_incoming_messages(self):
        log.info("Starting message loop for channel {0}", self)
        try:
            while True:
                self._parse_incoming_message()

        except NoMoreMessages as exc:
            log.info("Exiting message loop for channel {0}: {1}", self, exc)
            synthesized_responses = []
            disconnect = Disconnect(self)
            with self:
                self.disconnect_reason = (
                    exc.__cause__ if exc.__cause__ is not None else exc
                )
                # Generate dummy responses for all outstanding requests.
                err_message = str(exc)

                # Response._parse() will remove items from _sent_requests, so
                # make a snapshot before iterating.
                sent_requests = list(self._sent_requests.values())

                for request in sent_requests:
                    response_json = MessageDict(
                        None,
                        {
                            "seq": -1,
                            "request_seq": request.seq,
                            "command": request.command,
                            "success": False,
                            "message": err_message,
                        },
                    )
                    synthesized_responses.append(
                        Response._parse(self, response_json, body=exc)
                    )
                assert not len(self._sent_requests)

                self._enqueue_handlers(disconnect, self._handle_disconnect)
                # Mark closure atomically with the final responses so that a new
                # sender cannot add an outstanding request after this snapshot.
                close_stream = not self._closed
                self._closed = True
            if close_stream:
                self.stream.close()
            for response in synthesized_responses:
                self._notify_incoming(response)
            self._notify_incoming(disconnect)

    _message_parsers = {
        "event": Event._parse,
        "request": Request._parse,
        "response": Response._parse,
    }

    def _parse_incoming_message(self):
        """Reads incoming messages, parses them, and puts handlers into the queue
        for _run_handlers() to invoke, until the channel is closed.
        """

        try:
            message_dict = self.stream.read_json()
        except NoMoreMessages:
            raise
        except (OSError, ValueError) as exc:
            log.swallow_exception("Unable to read message in channel {0}:", self)
            raise NoMoreMessages(str(exc), stream=self.stream, cause=exc) from exc

        if type(message_dict) is dict:
            if log.is_enabled("info"):
                self._prettify(message_dict)
            message_dict = MessageDict._wrap(message_dict, None)
        else:
            assert isinstance(message_dict, MessageDict)

        msg_type = message_dict("type", json.enum("event", "request", "response"))
        parser = self._message_parsers[msg_type]
        try:
            parser(self, message_dict)
        except InvalidMessageError as exc:
            log.error(
                "Failed to parse message in channel {0}: {1} in:\n{2}",
                self,
                str(exc),
                json.repr(message_dict),
            )
        except Exception as exc:
            if isinstance(exc, NoMoreMessages) and exc.stream is self.stream:
                raise
            log.swallow_exception(
                "Fatal error in channel {0} while parsing:\n{1}",
                self,
                json.repr(message_dict),
            )
            os._exit(1)

    def _enqueue_handlers(self, what, *handlers):
        """Enqueues handlers for _run_handlers() to run.

        `what` is the Message being handled, and is used for logging purposes.

        If the background thread with _run_handlers() isn't running yet, starts it.
        """
        start_thread = None

        with self:
            self._handler_queue.extend((what, handler) for handler in handlers)
            if not isinstance(what, Disconnect):
                self._message_handlers_enqueued += len(handlers)
            self._handlers_enqueued.notify_all()

            # After os.fork(), the handler thread reference may point to a dead
            # thread from the parent process. Detect this and treat it as None.
            ht = self._handler_thread
            if ht is not None and not ht.is_alive():
                self._handler_thread = None

            if len(self._handler_queue) and self._handler_thread is None:
                self._handler_thread = RealThread(
                    target=self._run_handlers,
                    name=f"{self} message handler",
                )
                hide_thread_from_debugger(self._handler_thread)
                start_thread = self._handler_thread

        # Start the thread outside the lock to avoid potential deadlocks
        # after os.fork() where thread creation may interact with
        # inherited lock state.
        if start_thread is not None:
            start_thread.start()

    def _run_handlers(self):
        """Runs enqueued handlers until the channel is closed, or until the handler
        queue is empty once the channel is closed.
        """

        while True:
            with self:
                closed = self._closed
            if closed:
                # Wait for the parser thread to wrap up and enqueue any remaining
                # handlers, if it is still running.
                self._parser_thread.join()
                # From this point on, _enqueue_handlers() can only get called
                # from Request.on_response().

            with self:
                if not closed and not len(self._handler_queue):
                    # Wait for something to process.
                    self._handlers_enqueued.wait()

                # Make a snapshot before releasing the lock.
                handlers = self._handler_queue[:]
                del self._handler_queue[:]

                if closed and not len(handlers):
                    # Nothing to process, channel is closed, and parser thread is
                    # not running anymore - time to quit! If Request.on_response()
                    # needs to call _enqueue_handlers() later, it will spin up
                    # a new handler thread.
                    self._handler_thread = None
                    return

            for what, handler in handlers:
                # If the channel is closed, we don't want to process any more events
                # or requests - only responses and the final disconnect handler. This
                # is to guarantee that if a handler calls close() on its own channel,
                # the corresponding request or event is the last thing to be processed.
                with log.prefixed("/handling {0.description}/\n", what):
                    try:
                        with self:
                            skip = self._closing and getattr(
                                handler, "__func__", None
                            ) in (Event._handle, Request._handle)
                        try:
                            if not skip and not (
                                closed and handler in (Event._handle, Request._handle)
                            ):
                                handler()
                        except NoMoreMessages as exc:
                            if not self._is_closing_error(exc):
                                raise
                            log.info("Channel closed before handler could write.")
                        if not isinstance(what, Disconnect):
                            self._message_handler_completed()
                    except Exception:
                        # It's already logged by the handler, so just fail fast.
                        self.close()
                        os._exit(1)

    def _message_handler_completed(self):
        with self:
            self._message_handlers_completed += 1
            callbacks = [
                callback
                for target, callback in self._pending_message_callbacks
                if target <= self._message_handlers_completed
            ]
            self._pending_message_callbacks[:] = [
                (target, callback)
                for target, callback in self._pending_message_callbacks
                if target > self._message_handlers_completed
            ]
        for callback in callbacks:
            try:
                callback()
            except Exception as exc:
                if self._is_closing_error(exc):
                    log.info(
                        "Channel closed before pending-message callback could write."
                    )
                else:
                    log.reraise_exception(
                        "Pending-message callback failed for channel {0}:", self
                    )

    def _get_handler_for(self, type, name):
        """Returns the handler for a message of a given type."""

        with self:
            handlers = self.handlers

        for handler_name in (name + "_" + type, type):
            try:
                return getattr(handlers, handler_name)
            except AttributeError:
                continue

        try:
            raise AttributeError(
                "handler object {0} for channel {1} has no handler for {2} {3!r}".format(
                    util.srcnameof(handlers),
                    self,
                    type,
                    name,
                )
            )
        except Exception:
            log.reraise_exception()

    def _handle_disconnect(self):
        handler = getattr(self.handlers, "disconnect", lambda: None)
        try:
            handler()
        except Exception as exc:
            if self._is_closing_error(exc):
                raise
            log.reraise_exception(
                "Handler {0}\ncouldn't handle disconnect from {1}:",
                util.srcnameof(handler),
                self,
            )


class MessageHandlers(object):
    """A simple delegating message handlers object for use with JsonMessageChannel.
    For every argument provided, the object gets an attribute with the corresponding
    name and value.
    """

    def __init__(self, **kwargs):
        for name, func in kwargs.items():
            setattr(self, name, func)
