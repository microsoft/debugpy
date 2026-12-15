# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Windows DLL injection for attaching debugpy to running Python processes.

This module uses the classic CreateRemoteThread + LoadLibrary technique to
inject a native DLL into the target process. The DLL reads Python code from
named shared memory and executes it on its worker with a Python thread state.

No external dependencies — uses only ctypes and kernel32.dll.

Based on the approach from pydevd's add_code_to_python_process.py,
simplified for Python 3.10+ (threading always initialized).
"""

import ctypes
import ctypes.wintypes
import os
import struct
import time
from contextlib import contextmanager

from debugpy.common import log
from debugpy.common import _pid_attach_gate
from debugpy.server.parent_process import _has_python_dll

# Buffer size for shared memory — must match attach.c BUFSIZE
BUFSIZE = 4096
_PENDING_RESULT = 0x7FFFFFFF
_RESULT_SIZE = BUFSIZE
_SHARED_MEMORY_SIZE = BUFSIZE + _RESULT_SIZE

# Win32 constants
PROCESS_ALL_ACCESS = 0x001FFFFF
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_CREATE_THREAD = 0x0002
PROCESS_QUERY_INFORMATION = 0x0400

MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04
PAGE_EXECUTE_READWRITE = 0x40

WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF
INFINITE = 0xFFFFFFFF

INVALID_HANDLE_VALUE = ctypes.wintypes.HANDLE(-1).value
FILE_MAP_READ = 0x0004
FILE_MAP_WRITE = 0x0002
FILE_MAP_ALL_ACCESS = 0x001F

ERROR_ALREADY_EXISTS = 183
ERROR_INVALID_PARAMETER = 87
SYNCHRONIZE = 0x00100000

# kernel32 function prototypes
kernel32 = ctypes.windll.kernel32

OpenProcess = kernel32.OpenProcess
OpenProcess.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.BOOL, ctypes.wintypes.DWORD]
OpenProcess.restype = ctypes.wintypes.HANDLE

OpenThread = kernel32.OpenThread
OpenThread.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.BOOL, ctypes.wintypes.DWORD]
OpenThread.restype = ctypes.wintypes.HANDLE

CloseHandle = kernel32.CloseHandle
CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
CloseHandle.restype = ctypes.wintypes.BOOL

VirtualAllocEx = kernel32.VirtualAllocEx
VirtualAllocEx.argtypes = [
    ctypes.wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
    ctypes.wintypes.DWORD, ctypes.wintypes.DWORD,
]
VirtualAllocEx.restype = ctypes.c_void_p

VirtualFreeEx = kernel32.VirtualFreeEx
VirtualFreeEx.argtypes = [
    ctypes.wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
    ctypes.wintypes.DWORD,
]
VirtualFreeEx.restype = ctypes.wintypes.BOOL

WriteProcessMemory = kernel32.WriteProcessMemory
WriteProcessMemory.argtypes = [
    ctypes.wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
]
WriteProcessMemory.restype = ctypes.wintypes.BOOL

GetModuleHandleA = kernel32.GetModuleHandleA
GetModuleHandleA.argtypes = [ctypes.c_char_p]
GetModuleHandleA.restype = ctypes.wintypes.HMODULE

GetProcAddress = kernel32.GetProcAddress
GetProcAddress.argtypes = [ctypes.wintypes.HMODULE, ctypes.c_char_p]
GetProcAddress.restype = ctypes.c_void_p

CreateRemoteThread = kernel32.CreateRemoteThread
CreateRemoteThread.argtypes = [
    ctypes.wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
    ctypes.c_void_p, ctypes.c_void_p, ctypes.wintypes.DWORD,
    ctypes.POINTER(ctypes.wintypes.DWORD),
]
CreateRemoteThread.restype = ctypes.wintypes.HANDLE

WaitForSingleObject = kernel32.WaitForSingleObject
WaitForSingleObject.argtypes = [ctypes.wintypes.HANDLE, ctypes.wintypes.DWORD]
WaitForSingleObject.restype = ctypes.wintypes.DWORD

GetProcessTimes = kernel32.GetProcessTimes
GetProcessTimes.argtypes = [
    ctypes.wintypes.HANDLE,
    ctypes.POINTER(ctypes.wintypes.FILETIME),
    ctypes.POINTER(ctypes.wintypes.FILETIME),
    ctypes.POINTER(ctypes.wintypes.FILETIME),
    ctypes.POINTER(ctypes.wintypes.FILETIME),
]
GetProcessTimes.restype = ctypes.wintypes.BOOL

CreateFileMappingA = kernel32.CreateFileMappingA
CreateFileMappingA.argtypes = [
    ctypes.wintypes.HANDLE, ctypes.c_void_p, ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD, ctypes.wintypes.DWORD, ctypes.c_char_p,
]
CreateFileMappingA.restype = ctypes.wintypes.HANDLE

MapViewOfFile = kernel32.MapViewOfFile
MapViewOfFile.argtypes = [
    ctypes.wintypes.HANDLE, ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD, ctypes.wintypes.DWORD, ctypes.c_size_t,
]
MapViewOfFile.restype = ctypes.c_void_p

UnmapViewOfFile = kernel32.UnmapViewOfFile
UnmapViewOfFile.argtypes = [ctypes.c_void_p]
UnmapViewOfFile.restype = ctypes.wintypes.BOOL

CreateMutexA = kernel32.CreateMutexA
CreateMutexA.argtypes = [ctypes.c_void_p, ctypes.wintypes.BOOL, ctypes.c_char_p]
CreateMutexA.restype = ctypes.wintypes.HANDLE

ReleaseMutex = kernel32.ReleaseMutex
ReleaseMutex.argtypes = [ctypes.wintypes.HANDLE]
ReleaseMutex.restype = ctypes.wintypes.BOOL

CreateEventA = kernel32.CreateEventA
CreateEventA.argtypes = [
    ctypes.c_void_p, ctypes.wintypes.BOOL, ctypes.wintypes.BOOL,
    ctypes.c_char_p,
]
CreateEventA.restype = ctypes.wintypes.HANDLE

GetLastError = kernel32.GetLastError
GetLastError.argtypes = []
GetLastError.restype = ctypes.wintypes.DWORD

IsWow64Process = kernel32.IsWow64Process
IsWow64Process.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(ctypes.wintypes.BOOL)]
IsWow64Process.restype = ctypes.wintypes.BOOL


def is_python_64bit():
    return struct.calcsize("P") == 8


def _get_target_process_bits(pid):
    """Determine if target process is 32-bit or 64-bit."""
    h_process = OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
    if not h_process:
        raise RuntimeError(f"Cannot open process {pid}: error {GetLastError()}")
    try:
        is_wow64 = ctypes.wintypes.BOOL()
        if IsWow64Process(h_process, ctypes.byref(is_wow64)):
            if is_wow64.value:
                return 32  # 32-bit process on 64-bit Windows
            else:
                # Native process — matches OS bitness
                return 64 if struct.calcsize("P") == 8 else 32
        return 64 if struct.calcsize("P") == 8 else 32
    finally:
        CloseHandle(h_process)


def _get_attach_dll(is_64bit):
    """Get the path to the appropriate attach DLL."""
    binaries_dir = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "binaries"
    )

    import platform
    machine = platform.machine()

    if is_64bit:
        if machine == "ARM64":
            filename = "attach_arm64.dll"
        else:
            filename = "attach_amd64.dll"
    else:
        filename = "attach_x86.dll"

    filepath = os.path.join(binaries_dir, filename)
    if not os.path.exists(filepath):
        available = (
            os.listdir(binaries_dir) if os.path.isdir(binaries_dir) else "(missing)"
        )
        raise RuntimeError(
            f"Native DLL not found: {filepath}\n"
            f"Available in {binaries_dir}: {available}"
        )
    return filepath


@contextmanager
def _shared_memory(python_code, pid, deadline=None, cancel_event=None):
    """Write Python code to named shared memory accessible by the target process."""
    if isinstance(python_code, str):
        python_code = python_code.encode("utf-8")

    if len(python_code) >= BUFSIZE:
        raise ValueError(
            f"Injected code too large: {len(python_code)} bytes (max {BUFSIZE - 1})"
        )

    # Pad with null bytes
    padded = (
        python_code
        + b"\0" * (BUFSIZE - len(python_code))
        + struct.pack("<i", _PENDING_RESULT)
        + b"\0" * (_RESULT_SIZE - 4)
    )

    name = f"__debugpy_pid_code_to_run__{pid}".encode("ascii")
    filemap = CreateFileMappingA(
        ctypes.wintypes.HANDLE(INVALID_HANDLE_VALUE),
        None,
        PAGE_READWRITE,
        0,
        _SHARED_MEMORY_SIZE,
        name,
    )
    if not filemap:
        raise RuntimeError(f"CreateFileMapping failed: error {GetLastError()}")

    # The object name is derived from the target PID and is therefore
    # predictable. If a mapping with this name already exists, another (same
    # user) process has squatted it; we must not write the payload - which can
    # contain an access token - into a mapping we did not create, since the
    # squatter could read it or feed code to the target. Refuse instead.
    if GetLastError() == ERROR_ALREADY_EXISTS:
        CloseHandle(filemap)
        raise RuntimeError(
            f"Shared memory object {name!r} already exists; refusing to inject to "
            f"avoid disclosing the injected payload to another process."
        )

    try:
        view = MapViewOfFile(filemap, FILE_MAP_WRITE, 0, 0, 0)
        if not view:
            raise RuntimeError(f"MapViewOfFile failed: error {GetLastError()}")
        try:
            ctypes.memmove(view, padded, _SHARED_MEMORY_SIZE)

            def check_result():
                result = ctypes.string_at(view + BUFSIZE, _RESULT_SIZE)
                status = struct.unpack_from("<i", result)[0]
                if status == _PENDING_RESULT:
                    raise RuntimeError(
                        f"PID {pid} signaled completion without an execution result. "
                        "Rebuild the Windows attach DLLs to match this debugpy."
                    )
                thread_id = struct.unpack_from("<I", result, _RESULT_SIZE - 4)[0]
                if thread_id:
                    if deadline is None and cancel_event is None:
                        _wait_for_attach_thread(thread_id)
                    else:
                        _wait_for_attach_thread(thread_id, deadline, cancel_event)
                if status != 0:
                    diagnostic = (
                        result[4:-4]
                        .split(b"\0", 1)[0]
                        .decode("utf-8", errors="replace")
                    )
                    raise RuntimeError(
                        f"Injected Python bootstrap failed in PID {pid} "
                        f"(status {status}): {diagnostic}"
                    )

            yield check_result
        finally:
            UnmapViewOfFile(view)
    finally:
        CloseHandle(filemap)


def _wait_handle(handle, timeout, deadline=None, cancel_event=None):
    left = _pid_attach_gate.remaining(deadline)
    if cancel_event is None:
        return WaitForSingleObject(
            handle, int((timeout if left is None else min(timeout, left)) * 1000)
        )
    end = time.monotonic() + timeout
    if deadline is not None:
        end = min(end, deadline)
    while True:
        if cancel_event.is_set():
            raise TimeoutError(
                "Native PID attach was cancelled; admitted target work may still "
                "be running. No retry is safe."
            )
        left = end - time.monotonic()
        if left <= 0:
            return WAIT_TIMEOUT
        result = WaitForSingleObject(handle, max(1, int(min(0.1, left) * 1000)))
        if result != WAIT_TIMEOUT:
            return result


def _wait_for_attach_thread(thread_id, deadline=None, cancel_event=None):
    thread = OpenThread(SYNCHRONIZE, False, thread_id)
    if not thread:
        error = GetLastError()
        if error == ERROR_INVALID_PARAMETER:
            log.debug("Attach worker thread {0} has already exited.", thread_id)
            return
        raise RuntimeError(f"Cannot open attach worker {thread_id}: error {error}")
    try:
        result = _wait_handle(thread, 10, deadline, cancel_event)
        if result == WAIT_TIMEOUT:
            raise TimeoutError(
                f"Timed out waiting for attach worker {thread_id} to exit"
            )
        if result != WAIT_OBJECT_0:
            raise RuntimeError(f"Wait for attach worker failed: error {GetLastError()}")
    finally:
        CloseHandle(thread)


@contextmanager
def _mutex(pid, timeout=10, cancel_event=None):
    """Acquire a system mutex to serialize attach operations to the same PID."""
    name = f"__debugpy_pid_attach_mutex_{pid}".encode("ascii")
    start = time.monotonic()

    while True:
        if cancel_event is not None and cancel_event.is_set():
            raise TimeoutError("Native PID attach was cancelled before DLL injection")
        mutex = CreateMutexA(None, True, name)
        if GetLastError() != ERROR_ALREADY_EXISTS:
            break
        CloseHandle(mutex)
        if time.monotonic() - start > timeout:
            raise TimeoutError(f"Timed out waiting for attach mutex for PID {pid}")
        time.sleep(0.2)

    try:
        yield
    finally:
        ReleaseMutex(mutex)
        CloseHandle(mutex)


@contextmanager
def _completion_event(pid, timeout=15, deadline=None, cancel_event=None):
    """Create a named event the DLL signals when code execution completes."""
    name = f"__debugpy_pid_event__{pid}".encode("ascii")
    event = CreateEventA(None, False, False, name)
    if not event:
        raise RuntimeError(f"CreateEvent failed: error {GetLastError()}")

    class _Event:
        def wait(self):
            result = _wait_handle(event, timeout, deadline, cancel_event)
            if result == WAIT_OBJECT_0:
                return True
            elif result == WAIT_TIMEOUT:
                return False
            else:
                raise RuntimeError(f"WaitForSingleObject failed: error {GetLastError()}")

    try:
        yield _Event()
    finally:
        CloseHandle(event)


def _inject_dll(
    pid, dll_path, expected_identity=None, deadline=None, cancel_event=None
):
    """Inject a DLL into the target process using CreateRemoteThread + LoadLibrary."""
    dll_path_bytes = dll_path.encode("ascii")
    path_len = len(dll_path_bytes) + 1  # include null terminator

    # Open the target process
    access = (
        PROCESS_VM_OPERATION
        | PROCESS_CREATE_THREAD
        | PROCESS_VM_READ
        | PROCESS_VM_WRITE
        | PROCESS_QUERY_INFORMATION
        | SYNCHRONIZE
    )
    h_process = OpenProcess(access, False, pid)
    if not h_process:
        err = GetLastError()
        raise RuntimeError(
            f"Cannot open process {pid} (error {err}). "
            "Check that the process exists and you have sufficient privileges."
        )

    try:
        # This is the actual handle used for memory and DLL operations. A prior
        # numeric-PID preflight does not close the process-reuse race.
        if expected_identity is not None and (
            _pid_attach_gate.windows_identity(kernel32, h_process) != expected_identity
        ):
            raise ProcessLookupError(
                "PID attach target identity changed before DLL injection"
            )
        left = _pid_attach_gate.remaining(deadline)
        if left is not None and left <= 0:
            raise TimeoutError(
                "Original PID attach deadline expired before DLL injection"
            )
        if cancel_event is not None and cancel_event.is_set():
            raise TimeoutError("Native PID attach was cancelled before DLL injection")
        # Allocate memory in the target process for the DLL path
        remote_mem = VirtualAllocEx(
            h_process, None, path_len,
            MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE,
        )
        if not remote_mem:
            raise RuntimeError(
                f"VirtualAllocEx failed for PID {pid}: error {GetLastError()}"
            )

        can_free = True
        try:
            # Write the DLL path to the allocated memory
            written = ctypes.c_size_t(0)
            buf = ctypes.create_string_buffer(dll_path_bytes)
            if not WriteProcessMemory(
                h_process, remote_mem, buf, path_len, ctypes.byref(written)
            ):
                raise RuntimeError(
                    f"WriteProcessMemory failed for PID {pid}: error {GetLastError()}"
                )

            # Get address of LoadLibraryA in kernel32.dll
            k32 = GetModuleHandleA(b"kernel32.dll")
            load_library_addr = GetProcAddress(k32, b"LoadLibraryA")
            if not load_library_addr:
                raise RuntimeError("Cannot find LoadLibraryA in kernel32.dll")

            # Create a remote thread that calls LoadLibraryA(dll_path)
            if cancel_event is not None and cancel_event.is_set():
                raise TimeoutError("Native PID attach was cancelled before LoadLibrary")
            thread_id = ctypes.wintypes.DWORD(0)
            h_thread = CreateRemoteThread(
                h_process, None, 0,
                load_library_addr, remote_mem,
                0, ctypes.byref(thread_id),
            )
            if not h_thread:
                raise RuntimeError(
                    f"CreateRemoteThread failed for PID {pid}: error {GetLastError()}"
                )

            try:
                result = _wait_handle(h_thread, 10, deadline, cancel_event)
                if result == WAIT_TIMEOUT:
                    can_free = False
                    raise RuntimeError(
                        f"DLL injection timed out for PID {pid}; its LoadLibrary "
                        "thread may still be running. No retry is safe."
                    )
                elif result == WAIT_FAILED:
                    can_free = False
                    raise RuntimeError(
                        f"WaitForSingleObject failed: error {GetLastError()}"
                    )
            except TimeoutError:
                can_free = False
                raise
            finally:
                CloseHandle(h_thread)

        finally:
            if can_free:
                VirtualFreeEx(h_process, remote_mem, 0, MEM_RELEASE)

    finally:
        CloseHandle(h_process)


def _resolve_python_pid(pid):
    """Resolve the actual Python interpreter PID.

    On Windows, the venv's python.exe may be a launcher stub that immediately
    spawns the real Python interpreter as a child process. If we detect a stub
    (process has no Python DLL), we look for a child Python process and use
    that PID instead.

    Returns the PID of the actual Python interpreter process.
    """
    import ctypes
    import ctypes.wintypes

    # Use TH32CS_SNAPPROCESS to list all processes and find children
    TH32CS_SNAPPROCESS = 0x2
    INVALID_HANDLE_VALUE = ctypes.wintypes.HANDLE(-1).value

    class PROCESSENTRY32(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.wintypes.DWORD),
            ("cntUsage", ctypes.wintypes.DWORD),
            ("th32ProcessID", ctypes.wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", ctypes.wintypes.DWORD),
            ("cntThreads", ctypes.wintypes.DWORD),
            ("th32ParentProcessID", ctypes.wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.wintypes.DWORD),
            ("szExeFile", ctypes.c_char * 260),
        ]

    CreateToolhelp32Snapshot = kernel32.CreateToolhelp32Snapshot
    CreateToolhelp32Snapshot.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.DWORD]
    CreateToolhelp32Snapshot.restype = ctypes.wintypes.HANDLE

    Process32First = kernel32.Process32First
    Process32First.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
    Process32First.restype = ctypes.wintypes.BOOL

    Process32Next = kernel32.Process32Next
    Process32Next.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
    Process32Next.restype = ctypes.wintypes.BOOL

    snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == INVALID_HANDLE_VALUE:
        return pid  # Can't enumerate, use as-is

    try:
        entry = PROCESSENTRY32()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32)

        children = []
        if Process32First(snapshot, ctypes.byref(entry)):
            while True:
                if entry.th32ParentProcessID == pid:
                    child_name = entry.szExeFile.decode("ascii", errors="replace").lower()
                    if "python" in child_name:
                        children.append(entry.th32ProcessID)
                if not Process32Next(snapshot, ctypes.byref(entry)):
                    break
    finally:
        CloseHandle(snapshot)

    if len(children) == 1:
        child_pid = children[0]
        log.info(
            "PID {0} appears to be a Python launcher stub; "
            "using child Python process PID {1} instead.",
            pid, child_pid,
        )
        return child_pid
    elif len(children) > 1:
        log.warning(
            "PID {0} has multiple Python child processes: {1}; "
            "using the first one.",
            pid, children,
        )
        return children[0]

    return pid


def inject_windows(
    pid,
    python_code,
    show_debug_info=0,
    *,
    expected_identity=None,
    deadline=None,
    cancel_event=None,
):
    """Inject and execute Python code in a Windows process.

    Uses the classic DLL injection technique:
    1. Write Python code to named shared memory
    2. Inject attach DLL via CreateRemoteThread + LoadLibrary
    3. DLL executes code on its worker, allowing interrupted imports to finish
    4. Wait for completion, verify its result, and wait for DLL worker exit

    Args:
        pid: Process ID of the target Python process
        python_code: Python code string to execute in the target
        show_debug_info: Debug verbosity level
    """
    # Resolve the actual Python interpreter PID. On Windows, the venv's
    # python.exe may be a launcher stub that spawns the real Python as a child.
    if expected_identity is None and not _has_python_dll(pid):
        pid = _resolve_python_pid(pid)

    target_bits = _get_target_process_bits(pid)
    dll_path = _get_attach_dll(target_bits == 64)

    log.info(
        "Windows DLL injection: pid={0}, bits={1}, dll={2}",
        pid,
        target_bits,
        dll_path,
    )

    left = _pid_attach_gate.remaining(deadline)
    if left is not None and left <= 0:
        raise TimeoutError("Original PID attach deadline expired")
    mutex = (
        _mutex(pid)
        if deadline is None and cancel_event is None
        else _mutex(
            pid, timeout=10 if left is None else left, cancel_event=cancel_event
        )
    )
    memory = (
        _shared_memory(python_code, pid)
        if deadline is None and cancel_event is None
        else _shared_memory(python_code, pid, deadline, cancel_event)
    )
    with mutex:
        with memory as check_result:
            left = _pid_attach_gate.remaining(deadline)
            completion = (
                _completion_event(pid)
                if deadline is None and cancel_event is None
                else _completion_event(
                    pid,
                    timeout=15 if left is None else left,
                    deadline=deadline,
                    cancel_event=cancel_event,
                )
            )
            with completion as event:
                log.info("Injecting DLL into PID {0}...", pid)
                if (
                    expected_identity is None
                    and deadline is None
                    and cancel_event is None
                ):
                    _inject_dll(pid, dll_path)
                else:
                    _inject_dll(
                        pid, dll_path, expected_identity, deadline, cancel_event
                    )

                log.info("Waiting for injected code to complete...")
                if not event.wait():
                    raise TimeoutError(
                        f"Timeout waiting for attach completion in PID {pid}. "
                        "The bootstrap may still be running in the target."
                    )
                check_result()
                log.info("Injected Python bootstrap completed for PID {0}.", pid)

    return pid
