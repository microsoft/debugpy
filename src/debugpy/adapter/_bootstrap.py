# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import secrets
import socket
import threading
import time

from debugpy.common import log, sockets
from debugpy.common.util import tokens_equal


_LISTENER_TIMEOUT = 0.25
_TRANSFER_TIMEOUT = 1.0
_HEADER_SIZE = 4
_MAX_MESSAGE_SIZE = 64 * 1024


class FailureReceiver:
    """Private, one-shot exception feedback for an adapter PID-attach attempt.

    A four-byte big-endian payload length frames the bounded message without EOF.
    """

    def __init__(self, pid, access_token, on_failure):
        self._access_token = access_token
        self._on_failure = on_failure
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._connection = None
        self.token = secrets.token_hex(32)
        self._listener = sockets.create_server(
            sockets.get_default_localhost(), backlog=1, timeout=_LISTENER_TIMEOUT
        )
        try:
            self.address = sockets.get_address(self._listener)
            self.thread = threading.Thread(
                target=self._run,
                name=f"PID attach {pid} bootstrap failure feedback",
                daemon=True,
            )
            self.thread.start()
        except Exception:
            sockets.close_socket(self._listener)
            raise

    def close(self):
        with self._lock:
            if self._closed.is_set():
                return
            self._closed.set()
            connection = self._connection
        sockets.close_socket(self._listener)
        if connection is not None:
            sockets.close_socket(connection)
        # The owner may hold its session lock; never join a reporting worker here.

    def _read_failure(self, connection):
        deadline = time.monotonic() + _TRANSFER_TIMEOUT

        def read(size):
            data = bytearray()
            while len(data) < size:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Bootstrap failure feedback was incomplete")
                connection.settimeout(remaining)
                chunk = connection.recv(min(4096, size - len(data)))
                if not chunk:
                    raise ValueError("Bootstrap failure feedback was incomplete")
                data.extend(chunk)
            return bytes(data)

        size = int.from_bytes(read(_HEADER_SIZE), "big")
        if not 0 < size <= _MAX_MESSAGE_SIZE:
            raise ValueError("Bootstrap failure feedback has an invalid message size")
        token, summary, details = read(size).split(b"\n", 2)
        if not tokens_equal(self.token, token.decode("ascii")):
            raise ValueError("Unrecognized bootstrap failure feedback")
        if not summary or not details:
            raise ValueError("Bootstrap failure feedback contained no exception")

        def redact(value):
            text = value.decode("utf-8", "replace")
            for secret in (self._access_token, self.token):
                if secret:
                    text = text.replace(secret, "<redacted>")
            return text

        return redact(summary), redact(details)

    def _run(self):
        try:
            while not self._closed.is_set():
                try:
                    connection, _ = self._listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    if not self._closed.is_set():
                        log.swallow_exception(
                            "Bootstrap failure feedback listener became unavailable",
                            level="warning",
                        )
                    return

                with connection:
                    with self._lock:
                        if self._closed.is_set():
                            return
                        self._connection = connection
                    try:
                        failure = self._read_failure(connection)
                    except (OSError, ValueError):
                        if not self._closed.is_set():
                            log.swallow_exception(
                                "Invalid or incomplete bootstrap failure feedback",
                                level="warning",
                            )
                        continue
                    finally:
                        with self._lock:
                            self._connection = None

                if not self._closed.is_set():
                    self._on_failure(*failure)
                return
        finally:
            self.close()

    def reporter_code(self):
        # This runs only after an initialization exception, before debugpy need
        # have imported successfully. Keep it independent of debugpy modules.
        host, port = self.address
        return f"""\
try:
    import socket as _feedback_socket
    _feedback_details = traceback.format_exc()
    _feedback_summary = " ".join(
        "".join(traceback.format_exception_only(*sys.exc_info()[:2])).splitlines()
    )
    _feedback_secret = _SETUP.get("adapter_access_token")
    if _feedback_secret:
        _feedback_summary = _feedback_summary.replace(_feedback_secret, "<redacted>")
        _feedback_details = _feedback_details.replace(_feedback_secret, "<redacted>")
    _feedback_summary = _feedback_summary[:1024]
    _feedback_data = (
        {self.token!r} + "\\n" + _feedback_summary + "\\n" + _feedback_details
    ).encode("utf-8", "replace")
    if len(_feedback_data) > {_MAX_MESSAGE_SIZE}:
        _feedback_marker = b"\\n[bootstrap traceback truncated]\\n"
        _feedback_data = (
            _feedback_data[:{_MAX_MESSAGE_SIZE} - len(_feedback_marker)]
            + _feedback_marker
        )
    _feedback_family = (
        _feedback_socket.AF_INET6 if ":" in {host!r} else _feedback_socket.AF_INET
    )
    with _feedback_socket.socket(
        _feedback_family, _feedback_socket.SOCK_STREAM
    ) as _feedback_connection:
        _feedback_connection.settimeout({_TRANSFER_TIMEOUT})
        _feedback_connection.connect(({host!r}, {port!r}))
        _feedback_connection.sendall(
            len(_feedback_data).to_bytes({_HEADER_SIZE}, "big") + _feedback_data
        )
except Exception:
    try:
        if sys.stderr is not None:
            sys.stderr.write(
                "debugpy: could not report bootstrap failure to the adapter.\\n"
            )
    except Exception:
        # A broken stderr must not interrupt cleanup after the original error.
        pass
"""
