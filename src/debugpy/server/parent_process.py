# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Identify the process that launched this interpreter, ignoring a venv stub."""

import os
import sys

from debugpy.common import log

if sys.platform == "win32":
    # Finish native imports before metadata requests run on a daemon thread.
    import _winapi
    import ctypes
    from ctypes import wintypes


def _has_python_dll(pid: int) -> bool:
    """Check for a Python DLL, conservatively returning True on inspection failure."""
    TH32CS_SNAPMODULE = 0x8
    TH32CS_SNAPMODULE32 = 0x10
    ERROR_NO_MORE_FILES = 18
    INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class MODULEENTRY32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("th32ModuleID", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("GlblcntUsage", wintypes.DWORD),
            ("ProccntUsage", wintypes.DWORD),
            ("modBaseAddr", ctypes.POINTER(ctypes.c_byte)),
            ("modBaseSize", wintypes.DWORD),
            ("hModule", wintypes.HMODULE),
            ("szModule", ctypes.c_char * 256),
            ("szExePath", ctypes.c_char * 260),
        ]

    CreateToolhelp32Snapshot = kernel32.CreateToolhelp32Snapshot
    CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    CreateToolhelp32Snapshot.restype = wintypes.HANDLE

    Module32First = kernel32.Module32First
    Module32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32)]
    Module32First.restype = wintypes.BOOL

    Module32Next = kernel32.Module32Next
    Module32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32)]
    Module32Next.restype = wintypes.BOOL

    snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if snapshot == INVALID_HANDLE_VALUE:
        log.warning(
            "Cannot snapshot modules of PID {0} (Windows error {1}); "
            "treating it as a Python interpreter.",
            pid,
            ctypes.get_last_error(),
        )
        return True

    try:
        entry = MODULEENTRY32()
        entry.dwSize = ctypes.sizeof(MODULEENTRY32)
        if not Module32First(snapshot, ctypes.byref(entry)):
            log.warning(
                "Cannot read modules of PID {0} (Windows error {1}); "
                "treating it as a Python interpreter.",
                pid,
                ctypes.get_last_error(),
            )
            return True
        while True:
            name = entry.szModule.decode("ascii", errors="replace").lower()
            # Match python3XX.dll or python3.dll
            if name.startswith("python3") and name.endswith(".dll"):
                return True
            if not Module32Next(snapshot, ctypes.byref(entry)):
                error = ctypes.get_last_error()
                if error != ERROR_NO_MORE_FILES:
                    log.warning(
                        "Cannot finish reading modules of PID {0} (Windows error {1}); "
                        "treating it as a Python interpreter.",
                        pid,
                        error,
                    )
                    return True
                return False
    finally:
        _winapi.CloseHandle(snapshot)


def get_parent_pid() -> int:
    """Return the OS parent, or the parent of a confirmed Windows venv launcher.

    A Windows venv launcher runs the base interpreter with ``sys.executable``
    pointing back to the launcher. Skip only that immediate parent when its
    image matches ``sys.executable``, differs from this process's image, and
    has no Python DLL loaded. A copied interpreter is not a launcher.
    If process inspection is unavailable, retain the OS parent and log why.
    """
    ppid = os.getppid()
    if sys.platform != "win32":
        return ppid
    try:
        return _get_windows_parent_pid(ppid)
    except OSError:
        log.swallow_exception(
            "Unable to inspect Windows venv launcher; using OS parent PID {0}.",
            ppid,
            level="warning",
        )
        return ppid


def _get_windows_parent_pid(ppid: int) -> int:
    if os.path.samefile(sys.executable, _winapi.GetModuleFileName(0)):
        return ppid

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    query_image = kernel32.QueryFullProcessImageNameW
    query_image.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    query_image.restype = wintypes.BOOL

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    parent = _winapi.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, ppid)
    try:
        image = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(image))
        if not query_image(parent, 0, image, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not os.path.samefile(sys.executable, image.value):
            return ppid
    finally:
        _winapi.CloseHandle(parent)

    if _has_python_dll(ppid):
        return ppid

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    snapshot_processes = kernel32.CreateToolhelp32Snapshot
    snapshot_processes.argtypes = [wintypes.DWORD, wintypes.DWORD]
    snapshot_processes.restype = wintypes.HANDLE
    first_process = kernel32.Process32FirstW
    next_process = kernel32.Process32NextW
    for function in (first_process, next_process):
        function.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        function.restype = wintypes.BOOL

    TH32CS_SNAPPROCESS = 0x2
    ERROR_NO_MORE_FILES = 18
    snapshot = snapshot_processes(TH32CS_SNAPPROCESS, 0)
    if snapshot == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        if not first_process(snapshot, ctypes.byref(entry)):
            raise ctypes.WinError(ctypes.get_last_error())
        while True:
            if entry.th32ProcessID == ppid:
                log.debug(
                    "Skipping Windows venv launcher PID {0}; parent PID is {1}.",
                    ppid,
                    entry.th32ParentProcessID,
                )
                return entry.th32ParentProcessID
            if not next_process(snapshot, ctypes.byref(entry)):
                error = ctypes.get_last_error()
                if error != ERROR_NO_MORE_FILES:
                    raise ctypes.WinError(error)
                raise ProcessLookupError(f"Windows venv launcher PID {ppid} exited")
    finally:
        _winapi.CloseHandle(snapshot)
