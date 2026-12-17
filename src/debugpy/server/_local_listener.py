# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import errno
import os
from pathlib import Path
import socket
import stat
import struct
import sys
from typing import Protocol

from debugpy.common import messaging


class LocalListener(Protocol):
    @property
    def closed(self) -> bool: ...

    def accept(self) -> messaging.JsonIOStream: ...

    def close(self) -> None: ...


def create(path: str) -> LocalListener:
    if os.name == "nt":
        from debugpy.server._local_pipe import WindowsLocalListener

        return WindowsLocalListener(path)
    if sys.platform in ("linux", "darwin") and hasattr(socket, "AF_UNIX"):
        return _UnixListener(path)
    raise NotImplementedError("local debugger sockets are not supported on this OS")


def _validate_unix_path(path: str) -> None:
    if (
        not path.startswith("/")
        or path.startswith("//")
        or os.path.normpath(path) != path
        or path == "/"
        or "\0" in path
    ):
        raise ValueError("expected an absolute, normalized Unix socket path")
    uid = os.geteuid()
    parent, *ancestors = Path(path).parents
    for directory in (*reversed(ancestors), parent):
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(
                f"Unix socket directory is not a real directory: {directory}"
            )
        if directory == parent:
            if info.st_uid != uid or info.st_mode & 0o077:
                raise PermissionError(
                    f"Unix socket directory must be private: {directory}"
                )
        elif info.st_uid not in (0, uid) or (
            info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX
        ):
            raise PermissionError(f"Unix socket has an untrusted ancestor: {directory}")
        if sys.platform == "darwin":
            _check_macos_acl(directory)


def _check_macos_acl(directory: Path) -> None:
    import ctypes as c

    ACL_TYPE_EXTENDED = 0x100
    ACL_FIRST_ENTRY, ACL_NEXT_ENTRY = 0, -1
    ACL_EXTENDED_DENY = 2
    libc = c.CDLL(None, use_errno=True)
    libc.acl_get_link_np.argtypes = (c.c_char_p, c.c_int)
    libc.acl_get_link_np.restype = c.c_void_p
    libc.acl_get_entry.argtypes = (c.c_void_p, c.c_int, c.POINTER(c.c_void_p))
    libc.acl_get_tag_type.argtypes = (c.c_void_p, c.POINTER(c.c_int))
    libc.acl_free.argtypes = (c.c_void_p,)
    acl = libc.acl_get_link_np(os.fsencode(directory), ACL_TYPE_EXTENDED)
    if not acl:
        code = c.get_errno()
        if code == errno.ENOENT:
            return  # Darwin reports ENOENT when no extended ACL exists.
        raise OSError(code, os.strerror(code), directory)
    try:
        entry = c.c_void_p()
        mode = ACL_FIRST_ENTRY
        while libc.acl_get_entry(acl, mode, c.byref(entry)) == 0:
            tag = c.c_int()
            if libc.acl_get_tag_type(entry, c.byref(tag)) != 0:
                code = c.get_errno()
                raise OSError(code, os.strerror(code), directory)
            if tag.value != ACL_EXTENDED_DENY:
                raise PermissionError(
                    f"Unix socket directory has an allow ACL: {directory}"
                )
            mode = ACL_NEXT_ENTRY
        code = c.get_errno()
        if code != errno.EINVAL:
            raise OSError(code, os.strerror(code), directory)
    finally:
        libc.acl_free(acl)


def _same_user(connection: socket.socket) -> bool:
    if sys.platform == "linux":
        layout = struct.Struct("iII")
        credentials = connection.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, layout.size
        )
        _, uid, _ = layout.unpack(credentials)
    else:
        import ctypes as c

        libc = c.CDLL(None, use_errno=True)
        peer_uid, peer_gid = c.c_uint(), c.c_uint()
        if libc.getpeereid(connection.fileno(), c.byref(peer_uid), c.byref(peer_gid)):
            code = c.get_errno()
            raise OSError(code, os.strerror(code))
        uid = peer_uid.value
    return uid == os.geteuid()


class _UnixListener:
    def __init__(self, path: str):
        _validate_unix_path(path)
        self._path = path
        self._pid = os.getpid()
        self._identity: tuple[int, int, int] | None = None
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._socket.bind(path)
            info = os.lstat(path)
            self._identity = info.st_dev, info.st_ino, info.st_ctime_ns
            os.chmod(path, 0o600)
            info = os.lstat(path)
            self._identity = info.st_dev, info.st_ino, info.st_ctime_ns
            self._socket.listen()
        except BaseException:
            self.close()
            raise

    @property
    def closed(self) -> bool:
        return self._socket.fileno() == -1

    def accept(self) -> messaging.JsonIOStream:
        while True:
            connection, _ = self._socket.accept()
            try:
                if _same_user(connection):
                    return messaging.JsonIOStream.from_socket(connection, "Client")
            except BaseException:
                connection.close()
                raise
            connection.close()

    def close(self) -> None:
        self._socket.close()
        if os.getpid() != self._pid or self._identity is None:
            return
        try:
            info = os.lstat(self._path)
            if stat.S_ISSOCK(info.st_mode) and self._identity == (
                info.st_dev,
                info.st_ino,
                info.st_ctime_ns,
            ):
                os.unlink(self._path)
        except FileNotFoundError:
            pass
        self._identity = None
