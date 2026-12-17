# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License.

"""Windows-only local DAP byte transport."""

import _winapi
import ctypes
import errno
import io
import re
from ctypes import wintypes

from debugpy.common import messaging
from debugpy.common._real_threading import RealCondition

_LOCAL_PIPE = re.compile(
    r"\\\\\.\\pipe\\[a-zA-Z0-9._-]{1,247}", re.IGNORECASE | re.ASCII
)
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_TOKEN_INTEGRITY_LEVEL = 25
_SDDL_REVISION_1 = 1
_FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
_FILE_FLAG_OVERLAPPED = 0x40000000
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
_ERROR_INSUFFICIENT_BUFFER = 122
_ERROR_PIPE_NOT_CONNECTED = 233
_ERROR_NOT_FOUND = 1168
_PEER_DISCONNECTED = (
    _winapi.ERROR_BROKEN_PIPE,
    _winapi.ERROR_NO_DATA,
    _ERROR_PIPE_NOT_CONNECTED,
)
_PIPE_EOF = (*_PEER_DISCONNECTED, _winapi.ERROR_OPERATION_ABORTED)


class _SecurityAttributes(ctypes.Structure):
    _fields_ = (
        ("length", wintypes.DWORD),
        ("descriptor", wintypes.LPVOID),
        ("inherit", wintypes.BOOL),
    )


def _bind(dll, name, result, *args):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = args
    return function


_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_security = ctypes.WinDLL("advapi32", use_last_error=True)
_open_process_token = _bind(
    _security,
    "OpenProcessToken",
    wintypes.BOOL,
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
)
_get_token_information = _bind(
    _security,
    "GetTokenInformation",
    wintypes.BOOL,
    wintypes.HANDLE,
    ctypes.c_int,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
)
_sid_to_string = _bind(
    _security,
    "ConvertSidToStringSidW",
    wintypes.BOOL,
    wintypes.LPVOID,
    ctypes.POINTER(wintypes.LPVOID),
)
_security_descriptor = _bind(
    _security,
    "ConvertStringSecurityDescriptorToSecurityDescriptorW",
    wintypes.BOOL,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.LPVOID),
    ctypes.POINTER(wintypes.DWORD),
)
_local_free = _bind(_kernel, "LocalFree", wintypes.HANDLE, wintypes.HANDLE)
_create_named_pipe = _bind(
    _kernel,
    "CreateNamedPipeW",
    wintypes.HANDLE,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.POINTER(_SecurityAttributes),
)
_cancel_io = _bind(
    _kernel, "CancelIoEx", wintypes.BOOL, wintypes.HANDLE, wintypes.LPVOID
)


def _token_sid(token, information_class):
    size = wintypes.DWORD()
    # TOKEN_USER and TOKEN_MANDATORY_LABEL each begin with a SID pointer.
    if not _get_token_information(
        token, information_class, None, 0, ctypes.byref(size)
    ):
        if ctypes.get_last_error() != _ERROR_INSUFFICIENT_BUFFER:
            raise ctypes.WinError(ctypes.get_last_error())
    information = ctypes.create_string_buffer(size.value)
    if not _get_token_information(
        token, information_class, information, size, ctypes.byref(size)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    sid = ctypes.cast(information, ctypes.POINTER(wintypes.LPVOID))[0]
    text = wintypes.LPVOID()
    if not _sid_to_string(sid, ctypes.byref(text)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.wstring_at(text)
    finally:
        _local_free(text)


def _pipe_sddl():
    token = wintypes.HANDLE()
    if not _open_process_token(
        _winapi.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        user = _token_sid(token, _TOKEN_USER)
        integrity = _token_sid(token, _TOKEN_INTEGRITY_LEVEL)
    finally:
        _winapi.CloseHandle(token.value)
    # Lower-integrity clients must not send commands or read debugger data, even
    # when they have the same account SID. Do not rely on the kernel's default label.
    return f"O:{user}D:P(A;;GRGW;;;{user})S:(ML;;NWNR;;;{integrity})"


def _create_pipe(path, *, first):
    descriptor = wintypes.LPVOID()
    # Protected DACL, one allow ACE and no inherited/default access. Generic
    # read/write is required by clients such as Node opening the duplex pipe.
    if not _security_descriptor(
        _pipe_sddl(), _SDDL_REVISION_1, ctypes.byref(descriptor), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attributes = _SecurityAttributes(
            ctypes.sizeof(_SecurityAttributes), descriptor, False
        )
        mode = _winapi.PIPE_ACCESS_DUPLEX | _FILE_FLAG_OVERLAPPED
        if first:
            mode |= _FILE_FLAG_FIRST_PIPE_INSTANCE
        handle = _create_named_pipe(
            path,
            mode,
            _PIPE_REJECT_REMOTE_CLIENTS,  # PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT
            2,
            65536,
            65536,
            0,
            ctypes.byref(attributes),
        )
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        return handle
    finally:
        _local_free(descriptor)


def _wait(overlapped):
    try:
        count, error = overlapped.GetOverlappedResult(True)
    except BaseException:
        # Even if the waiting thread was interrupted, do not release or recycle
        # the handle until this request's buffer and OVERLAPPED are unpinned.
        try:
            overlapped.cancel()
        finally:
            try:
                overlapped.GetOverlappedResult(True)
            except OSError:
                pass
        raise
    if error:
        raise ctypes.WinError(error)
    return count


class _PipeReader(io.RawIOBase):
    def __init__(self, listener, connection):
        self._listener = listener
        self._connection = connection

    def readable(self):
        return True

    def readinto(self, buffer):
        if not buffer:
            return 0
        chunk = self._listener._transfer(
            self._connection, _winapi.ReadFile, len(buffer)
        )
        buffer[: len(chunk)] = chunk
        return len(chunk)


class _PipeIO:
    def __init__(self, listener, connection):
        self._listener = listener
        self._connection = connection
        self._reader = io.BufferedReader(_PipeReader(listener, connection))

    def readline(self):
        return self._reader.readline()

    def read(self, size):
        return self._reader.read(size)

    def write(self, data):
        return self._listener._transfer(self._connection, _winapi.WriteFile, data)

    def flush(self):
        # Writes are unbuffered here. FlushFileBuffers would wait for the peer.
        pass

    def close(self):
        # A concurrent read can hold the BufferedReader lock indefinitely.
        self._listener._disconnect(self._connection)


class WindowsLocalListener:
    """Keeps the pipe name owned while serving one DAP session at a time."""

    def __init__(self, path: str):
        if not _LOCAL_PIPE.fullmatch(path):
            raise ValueError(f"Invalid local Windows named pipe: {path!r}")
        self._path = path
        self._state = RealCondition()
        self._closed = False
        self._accepting = False
        self._connection = None
        self._disconnecting = False
        self._operations = 0
        self._handle, self._pending_connect = self._new_instance(first=True)

    def _new_instance(self, *, first=False):
        handle = _create_pipe(self._path, first=first)
        try:
            return handle, self._begin_connect(handle)
        except BaseException:
            _winapi.CloseHandle(handle)
            raise

    @staticmethod
    def _begin_connect(handle):
        try:
            return _winapi.ConnectNamedPipe(handle, overlapped=True)
        except OSError as exc:
            if exc.winerror not in (
                _winapi.ERROR_PIPE_CONNECTED,
                _winapi.ERROR_NO_DATA,
            ):
                raise
            # A client may have opened (and written to) the pipe before the
            # initial ConnectNamedPipe call.
            return None

    @property
    def closed(self) -> bool:
        with self._state:
            return self._closed

    def accept(self) -> messaging.JsonIOStream:
        accepting = False
        try:
            with self._state:
                self._state.wait_for(
                    lambda: (
                        self._closed
                        or (not self._accepting and self._connection is None)
                    )
                )
                if self._closed:
                    raise OSError(errno.EBADF, "Named-pipe listener is closed")
                connection = object()
                pipe = _PipeIO(self, connection)
                # Named pipes cannot send write EOF without disconnecting both
                # directions. JsonIOStream still retires its outgoing side.
                stream = messaging.JsonIOStream(
                    pipe, pipe, self._path, shutdown_write=lambda: None
                )
                self._accepting = accepting = True
                pending, self._pending_connect = self._pending_connect, None
            while pending is not None:
                try:
                    _wait(pending)
                except OSError as exc:
                    if exc.winerror in _PEER_DISCONNECTED:
                        break
                    with self._state:
                        if (
                            self._closed
                            or exc.winerror != _winapi.ERROR_OPERATION_ABORTED
                        ):
                            raise
                        # Windows may cancel I/O when the thread that re-armed
                        # the instance exits. Retry from the accepting thread.
                        pending = self._begin_connect(self._handle)
                else:
                    break
            with self._state:
                if self._closed:
                    raise OSError(errno.EBADF, "Named-pipe listener is closed")
                self._connection = connection
                return stream
        finally:
            if accepting:
                with self._state:
                    self._accepting = False
                    self._state.notify_all()

    def _transfer(self, connection, operation, data):
        reading = operation is _winapi.ReadFile
        start = False
        try:
            with self._state:
                if (
                    self._closed
                    or self._disconnecting
                    or self._connection is not connection
                ):
                    if reading:
                        return b""
                    raise BrokenPipeError(errno.EPIPE, "Named pipe is closed")
                pending, _ = operation(self._handle, data, overlapped=True)
                self._operations += 1
                start = True
            count = _wait(pending)
            return pending.getbuffer()[:count] if reading else count
        except OSError as exc:
            if reading and getattr(exc, "winerror", None) in _PIPE_EOF:
                return b""
            raise
        finally:
            if start:
                with self._state:
                    self._operations -= 1
                    self._state.notify_all()

    def _cancel_pending(self):
        if not _cancel_io(self._handle, None):
            error = ctypes.get_last_error()
            if error != _ERROR_NOT_FOUND:
                raise ctypes.WinError(error)

    def _disconnect(self, connection):
        with self._state:
            if (
                self._closed
                or self._connection is not connection
                or self._disconnecting
            ):
                return
            self._disconnecting = True
            try:
                self._cancel_pending()
                self._state.wait_for(lambda: not self._operations)
                if not self._closed:
                    try:
                        replacement, pending = self._new_instance()
                    except BaseException:
                        self.close()
                        raise
                    # Keep the name reserved across handoff. Closing the old
                    # handle (unlike DisconnectNamedPipe) preserves unread output.
                    old = self._handle
                    self._handle, self._pending_connect = replacement, pending
                    _winapi.CloseHandle(old)
                self._connection = None
            finally:
                self._disconnecting = False
                self._state.notify_all()

    def close(self):
        with self._state:
            if self._closed:
                return
            self._closed = True
            self._state.notify_all()
            self._cancel_pending()
            self._state.wait_for(lambda: not self._accepting and not self._operations)
            pending, self._pending_connect = self._pending_connect, None
            try:
                if pending is not None:
                    try:
                        _wait(pending)
                    except OSError as exc:
                        if exc.winerror not in _PIPE_EOF:
                            raise
            finally:
                _winapi.CloseHandle(self._handle)
                self._connection = None
