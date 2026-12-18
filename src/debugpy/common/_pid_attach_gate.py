# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""The stdlib-only part of PID attach, also executed by absolute path in targets.

Do not import debugpy (or threading) here: native bootstraps must claim before
importing debugpy, including its Windows main-thread preparation.
"""

import hmac
import json
import os
import sys
import time


VERSION = 1
MAX_CONTROL = 4096
MAX_DIAGNOSTIC = 64 * 1024


def remaining(deadline):
    return None if deadline is None else max(0.0, deadline - time.monotonic())


def receive(connection, limit=MAX_CONTROL, deadline=None):
    end = time.monotonic() + 1 if deadline is None else deadline

    def read(size):
        data = bytearray()
        while len(data) < size:
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError("PID attach control transfer timed out")
            connection.settimeout(left)
            part = connection.recv(size - len(data))
            if not part:
                raise ValueError("Incomplete PID attach control frame")
            data.extend(part)
        return data

    size = int.from_bytes(read(4), "big")
    if not 0 < size <= limit:
        raise ValueError("Invalid PID attach control frame size")
    value = json.loads(read(size))
    if not isinstance(value, dict):
        raise ValueError("Invalid PID attach control frame")
    if value.get("op") != "failure" and size > MAX_CONTROL:
        raise ValueError("Oversized PID attach control frame")
    return value


def send(connection, value, limit=MAX_CONTROL, deadline=None):
    data = json.dumps(value, ensure_ascii=True).encode("ascii")
    if len(data) > limit:
        raise ValueError("Oversized PID attach control frame")
    if deadline is not None:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("PID attach control transfer timed out")
        connection.settimeout(left)
    connection.sendall(len(data).to_bytes(4, "big") + data)


def proof(token, label, value):
    """Role credentials never cross the socket; only request-bound MACs do."""
    data = json.dumps(value, sort_keys=True, ensure_ascii=True).encode("ascii")
    return hmac.new(token.encode("ascii"), label + b"\0" + data, "sha256").hexdigest()


def sign_request(token, message):
    message = dict(message)
    message.pop("proof", None)
    message["nonce"] = os.urandom(16).hex()
    message["proof"] = proof(token, b"request", message)
    return message


def verify_request(token, message):
    claimed = message.get("proof")
    if not isinstance(claimed, str) or not claimed.isascii():
        return False
    nonce = message.get("nonce")
    if not isinstance(nonce, str) or len(nonce) != 32:
        return False
    unsigned = dict(message)
    del unsigned["proof"]
    return hmac.compare_digest(claimed, proof(token, b"request", unsigned))


def response_proof(token, request, ok):
    return proof(
        token, b"response", {"request": request["proof"], "ok": ok, "version": VERSION}
    )


def ack_proof(token, request):
    return proof(token, b"receipt_ack", {"request": request["proof"]})


def request(descriptor, op, role, **values):
    message = dict(descriptor["candidate"], op=op, role=role)
    message.update(values)
    return sign_request(descriptor[role + "_token"], message)


def exchange(descriptor, op, role, **values):
    # Identity evaluation also loads this module in restricted guard
    # contexts where _socket may be unavailable; only transport needs it.
    import socket

    left = remaining(descriptor["deadline"])
    if left is not None and left <= 0:
        raise TimeoutError("PID attach deadline expired")
    token = descriptor[role + "_token"]
    message = request(descriptor, op, role, **values)
    host, port = descriptor["address"]
    if host not in ("127.0.0.1", "::1"):
        raise ValueError("PID attach control address must be loopback")
    transfer_deadline = time.monotonic() + (1 if left is None else min(1, left))
    with socket.socket(
        socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM
    ) as connection:
        connection.settimeout(1 if left is None else min(1, left))
        connection.connect((host, port))
        send(
            connection,
            message,
            MAX_DIAGNOSTIC if op == "failure" else MAX_CONTROL,
            deadline=transfer_deadline,
        )
        response = receive(connection, deadline=transfer_deadline)
        # Only the current owner holds this role key, so a positive reply is
        # bound to this exact request; anything else is a denial.
        authentic = (
            type(response.get("version")) is int
            and response.get("version") == VERSION
            and response.get("ok") is True
            and isinstance(response.get("proof"), str)
            and response["proof"].isascii()
            and hmac.compare_digest(
                response["proof"], response_proof(token, message, True)
            )
        )
        if op == "accepted" and authentic:
            # The owner must not retire the socket before the target received
            # its receipt reply. A lost acknowledgement is not CLI success.
            send(
                connection,
                {
                    "version": VERSION,
                    "op": "receipt_ack",
                    "attempt": message["attempt"],
                    "proof": ack_proof(token, message),
                },
                deadline=transfer_deadline,
            )
    if not authentic:
        raise RuntimeError("PID attach coordination denied or no longer available")
    return response


def cleanup(path):
    # Keep expected file-removal races in debugger code, not in a generated
    # <string> frame that a "raised" exception breakpoint can mistake for user code.
    try:
        os.unlink(path)
    except OSError:
        pass


def _windows_process(pid):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    handle = kernel.OpenProcess(0x1000 | 0x100000, False, pid)
    if not handle:
        raise OSError(ctypes.get_last_error(), "Cannot retain PID attach target")
    return kernel, handle


def windows_identity(kernel, handle):
    import ctypes
    from ctypes import wintypes

    creation, exit_time, kernel_time, user_time = (
        wintypes.FILETIME() for _ in range(4)
    )
    if not kernel.GetProcessTimes(
        handle,
        ctypes.byref(creation),
        ctypes.byref(exit_time),
        ctypes.byref(kernel_time),
        ctypes.byref(user_time),
    ):
        raise OSError(ctypes.get_last_error(), "Cannot identify PID attach target")
    if kernel.WaitForSingleObject(handle, 0) != 0x102:
        raise ProcessLookupError("PID attach target has exited")
    return ["win32", str((creation.dwHighDateTime << 32) | creation.dwLowDateTime)]


def _linux_identity(directory):
    fd = os.open("stat", os.O_RDONLY, dir_fd=directory)
    with os.fdopen(fd, encoding="ascii") as stream:
        fields = stream.read().rsplit(")", 1)[1].split()
    if fields[0] in ("Z", "X"):
        raise ProcessLookupError("PID attach target has exited")
    return ["linux", "{}:{}".format(fields[19], os.fstat(directory).st_ino)]


DARWIN_PROC_FLAG_TRACED = 2
DARWIN_SSTOP = 4


def darwin_bsd_status(pid):
    """Return ``(pbi_flags, pbi_status, identity)`` for a Darwin process."""
    import ctypes

    class BsdInfo(ctypes.Structure):
        _fields_ = [
            ("ids", ctypes.c_uint32 * 12),
            ("comm", ctypes.c_char * 16),
            ("name", ctypes.c_char * 32),
            ("files", ctypes.c_uint32 * 6),
            ("start_sec", ctypes.c_uint64),
            ("start_usec", ctypes.c_uint64),
        ]

    library = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    info = BsdInfo()
    size = library.proc_pidinfo(pid, 3, 0, ctypes.byref(info), ctypes.sizeof(info))
    if size != ctypes.sizeof(info):
        raise OSError(ctypes.get_errno(), "Cannot identify PID attach target")
    identity = ["darwin", "{}:{}".format(info.start_sec, info.start_usec)]
    return int(info.ids[0]), int(info.ids[1]), identity


def resume_darwin_stopped_process(
    pid, expected_identity, *, pre_stopped=False, timeout=0.15
):
    """Send SIGCONT if XNU/debugserver detach left *pid* untraced in SSTOP.

    XNU ignores SIGCONT while P_LTRACED is still set, and a waking thread can
    enter stop() right after PT_DETACH clears P_LTRACED, so wait for tracing to
    clear and check a short settle window while verifying process identity.
    """
    if sys.platform != "darwin" or pre_stopped or expected_identity is None or pid <= 0:
        return False
    import signal

    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        try:
            flags, status, identity = darwin_bsd_status(pid)
        except OSError:
            return False
        if identity != expected_identity:
            return False
        if (flags & DARWIN_PROC_FLAG_TRACED) == 0:
            break
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.005)

    resumed = False
    if status == DARWIN_SSTOP:
        try:
            os.kill(pid, getattr(signal, "SIGCONT", 19))
            resumed = True
        except OSError:
            return resumed
    for delay in (0.005, 0.01, 0.01):
        time.sleep(delay)
        try:
            flags, status, identity = darwin_bsd_status(pid)
        except OSError:
            return resumed
        if identity != expected_identity or (flags & DARWIN_PROC_FLAG_TRACED) != 0:
            return resumed
        if status == DARWIN_SSTOP:
            try:
                os.kill(pid, getattr(signal, "SIGCONT", 19))
                resumed = True
            except OSError:
                return resumed
    return resumed


def process_identity(pid):
    if sys.platform == "win32":
        kernel, handle = _windows_process(pid)
        try:
            return windows_identity(kernel, handle)
        finally:
            kernel.CloseHandle(handle)
    if sys.platform.startswith("linux"):
        directory = os.open("/proc/{}".format(pid), os.O_RDONLY | os.O_DIRECTORY)
        try:
            return _linux_identity(directory)
        finally:
            os.close(directory)
    if sys.platform == "darwin":
        return darwin_bsd_status(pid)[2]
    raise RuntimeError("Stable PID attach identity is unavailable on " + sys.platform)


class Target:
    """Retain the original Windows process object, not just its recyclable PID."""

    def __init__(self, pid):
        self.pid = pid
        self.kernel = self.handle = None
        self.directory = None
        try:
            if sys.platform == "win32":
                self.kernel, self.handle = _windows_process(pid)
                self.identity = windows_identity(self.kernel, self.handle)
            elif sys.platform.startswith("linux"):
                self.directory = os.open(
                    "/proc/{}".format(pid), os.O_RDONLY | os.O_DIRECTORY
                )
                self.identity = _linux_identity(self.directory)
            else:
                self.identity = process_identity(pid)
        except BaseException:
            self.close()
            raise

    def alive(self):
        return self.liveness_failure() is None

    def liveness_failure(self):
        try:
            identity = (
                windows_identity(self.kernel, self.handle)
                if self.handle is not None
                else (
                    _linux_identity(self.directory)
                    if self.directory is not None
                    else process_identity(self.pid)
                )
            )
        except (OSError, ValueError) as exc:
            return "{}: {}".format(type(exc).__name__, exc)
        if identity != self.identity:
            return "process identity changed"
        return None

    def close(self):
        if self.handle is not None:
            self.kernel.CloseHandle(self.handle)
            self.handle = None
        if self.directory is not None:
            os.close(self.directory)
            self.directory = None


def bootstrap(descriptor, setup):
    """The common authorization preamble for remote and encoded native payloads."""
    candidate = descriptor["candidate"]
    # Windows claims are bound to the owner's retained process handle. Importing
    # ctypes here would import threading on 3.14 before native thread preparation.
    if (
        candidate["version"] != VERSION
        or os.getpid() != candidate["pid"]
        or (
            sys.platform != "win32"
            and process_identity(os.getpid()) != candidate["identity"]
        )
    ):
        raise RuntimeError("PID attach target identity changed")
    exchange(descriptor, "claim", "claim")

    # Everything below this point is potentially partial and never retryable.
    try:
        server_dir = setup["server_dir"]

        class PathEntry(str):
            pass

        entry = PathEntry(server_dir)
        sys.path.insert(0, entry)
        try:
            import attach_pid_injected

            attach_pid_injected  # Resolve lazy imports before removing the path.
            if os.path.realpath(attach_pid_injected.__file__) != os.path.realpath(
                os.path.join(server_dir, "attach_pid_injected.py")
            ):
                raise RuntimeError(
                    "An incompatible native attach module is already loaded"
                )
        finally:
            for index, value in enumerate(sys.path):
                if value is entry:
                    del sys.path[index]
                    break
        attach_pid_injected.attach(setup, descriptor)
    except BaseException:
        import traceback

        details = traceback.format_exc()
        for key in ("claim_token", "report_token", "receipt_token"):
            details = details.replace(descriptor[key], "<redacted>")
        token = setup.get("adapter_access_token")
        if token:
            details = details.replace(token, "<redacted>")
        try:
            encoded = details.encode("utf-8", "replace")
            report = encoded[-12000:].decode("utf-8", "replace")
            if len(encoded) > 12000:
                report = "[bootstrap traceback truncated]\n" + report
            exchange(
                descriptor,
                "failure",
                "report",
                details=report,
            )
        except Exception:
            pass
        try:
            if sys.stderr is not None:
                sys.stderr.write(details)
        except Exception:
            pass
        raise
