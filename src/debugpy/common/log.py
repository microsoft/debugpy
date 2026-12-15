# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import atexit
import contextlib
import functools
import inspect
import io
import os
import platform
import sys
import threading
import traceback

from debugpy.common import json, timestamp
from debugpy.common._package_version import VERSION


LEVELS = ("debug", "info", "warning", "error")
"""Logging levels, lowest to highest importance.
"""

log_dir = os.getenv("DEBUGPY_LOG_DIR")
"""If not None, debugger logs its activity to a file named debugpy.*-<pid>.log
in the specified directory, where <pid> is the return value of os.getpid().
"""

timestamp_format = "09.3f"
"""Format spec used for timestamps. Can be changed to dial precision up or down.
"""

_lock = threading.RLock()
_tls = threading.local()
_files = {}  # filename -> LogFile
_levels = set()  # combined for all log files


def _update_levels():
    global _levels
    _levels = frozenset(level for file in _files.values() for level in file.levels)


_WIN32_PROCESSOR_ARCHITECTURES = {
    0: "x86",
    5: "ARM",
    6: "IA64",
    9: "AMD64",
    12: "ARM64",
}


def _get_windows_machine():
    machine = (
        os.environ.get("PROCESSOR_ARCHITEW6432")
        or os.environ.get("PROCESSOR_ARCHITECTURE")
        or ""
    )
    if machine:
        return machine

    try:
        import ctypes

        class _SYSTEM_INFO(ctypes.Structure):
            _fields_ = [
                ("wProcessorArchitecture", ctypes.c_uint16),
                ("wReserved", ctypes.c_uint16),
                ("dwPageSize", ctypes.c_uint32),
                ("lpMinimumApplicationAddress", ctypes.c_void_p),
                ("lpMaximumApplicationAddress", ctypes.c_void_p),
                ("dwActiveProcessorMask", ctypes.c_size_t),
                ("dwNumberOfProcessors", ctypes.c_uint32),
                ("dwProcessorType", ctypes.c_uint32),
                ("dwAllocationGranularity", ctypes.c_uint32),
                ("wProcessorLevel", ctypes.c_uint16),
                ("wProcessorRevision", ctypes.c_uint16),
            ]

        system_info = _SYSTEM_INFO()
        get_native_system_info = ctypes.WinDLL("kernel32").GetNativeSystemInfo
        get_native_system_info.argtypes = [ctypes.POINTER(_SYSTEM_INFO)]
        get_native_system_info.restype = None
        get_native_system_info(ctypes.byref(system_info))
        return _WIN32_PROCESSOR_ARCHITECTURES.get(
            system_info.wProcessorArchitecture, ""
        )
    except Exception:
        return ""


def _get_windows_platform_info():
    # Avoid platform.platform() / platform.machine() on Windows: CPython's
    # win32_ver() and _get_machine_win32() make synchronous WMI RPC calls that
    # can stall process startup under contention.
    winver = sys.getwindowsversion()
    version = (winver.major, winver.minor, winver.build)
    platform_version = getattr(winver, "platform_version", None)
    if platform_version:
        version = max(version, tuple(platform_version[:3]))
    product = "Windows-Server" if getattr(winver, "product_type", 1) != 1 else "Windows"
    sp_major = getattr(winver, "service_pack_major", 0)
    sp_minor = getattr(winver, "service_pack_minor", 0)
    csd = f"SP{sp_major}.{sp_minor}" if sp_minor else f"SP{sp_major}"
    os_desc = f"{product}-{version[0]}.{version[1]}.{version[2]}-{csd}"
    return os_desc, _get_windows_machine()


def _get_platform_info():
    if sys.platform == "win32":
        return _get_windows_platform_info()
    return platform.platform(), platform.machine()


def _get_log_header():
    os_desc, machine = _get_platform_info()
    platform_line = f"{os_desc} {machine}".rstrip()
    return "{0}\n{1} {2} ({3}-bit)\ndebugpy {4}".format(
        platform_line,
        platform.python_implementation(),
        platform.python_version(),
        64 if sys.maxsize > 2**32 else 32,
        VERSION,
    )


class LogFile(object):
    def __init__(self, filename, file, levels=LEVELS, close_file=True):
        info("Also logging to {0}.", json.repr(filename))
        self.filename = filename
        self.file = file
        self.close_file = close_file
        self._levels = frozenset(levels)

        header = _get_log_header() if "info" in self._levels else None
        with _lock:
            _files[self.filename] = self
            _update_levels()
            if header is not None:
                info("{0}", header, _to_files=[self])

    @property
    def levels(self):
        return self._levels

    @levels.setter
    def levels(self, value):
        with _lock:
            self._levels = frozenset(LEVELS if value is all else value)
            _update_levels()

    def write(self, level, output):
        if level in self.levels:
            try:
                self.file.write(output)
                self.file.flush()
            except Exception:  # pragma: no cover
                pass

    def close(self):
        with _lock:
            del _files[self.filename]
            _update_levels()
        info("Not logging to {0} anymore.", json.repr(self.filename))

        if self.close_file:
            try:
                self.file.close()
            except Exception:  # pragma: no cover
                pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


class NoLog(object):
    file = filename = None

    __bool__ = __nonzero__ = lambda self: False

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        pass


# Used to inject a newline into stderr if logging there, to clean up the output
# when it's intermixed with regular prints from other sources.
def newline(level="info"):
    with _lock:
        stderr.write(level, "\n")


@contextlib.contextmanager
def forking():
    """Keep debugger log streams idle across fork."""
    with _lock:
        yield _lock


@contextlib.contextmanager
def nonblocking():
    """Skip writing log entries on this thread if another thread holds _lock."""
    old = getattr(_tls, "nonblocking", False)
    _tls.nonblocking = True
    try:
        yield
    finally:
        _tls.nonblocking = old


def write(level, text, _to_files=all):
    assert level in LEVELS

    t = timestamp.current()
    format_string = "{0}+{1:" + timestamp_format + "}: "
    prefix = format_string.format(level[0].upper(), t)

    tls_prefix = getattr(_tls, "prefix", "")
    if tls_prefix:
        text = str(tls_prefix) + text
    indent = "\n" + (" " * len(prefix))
    output = indent.join(text.split("\n"))
    output = prefix + output + "\n\n"

    if getattr(_tls, "nonblocking", False):
        if not _lock.acquire(blocking=False):
            return text
        try:
            if _to_files is all:
                _to_files = _files.values()
            for file in _to_files:
                file.write(level, output)
        finally:
            _lock.release()
    else:
        with _lock:
            if _to_files is all:
                _to_files = _files.values()
            for file in _to_files:
                file.write(level, output)

    return text


def is_enabled(level: str) -> bool:
    return level in _levels


def write_format(level, format_string, *args, **kwargs):
    # Don't spend cycles doing expensive formatting if we don't have to. Errors are
    # always formatted, so that error() can return the text even if it's not logged.
    if level != "error" and level not in _levels:
        return

    try:
        text = format_string.format(*args, **kwargs)
    except Exception:  # pragma: no cover
        reraise_exception()

    return write(level, text, kwargs.pop("_to_files", all))


debug = functools.partial(write_format, "debug")
info = functools.partial(write_format, "info")
warning = functools.partial(write_format, "warning")


def error(*args, **kwargs):
    """Logs an error.

    Returns the output wrapped in AssertionError. Thus, the following::

        raise log.error(s, ...)

    has the same effect as::

        log.error(...)
        assert False, (s.format(...))
    """
    return AssertionError(write_format("error", *args, **kwargs))


def _exception(format_string="", *args, **kwargs):
    level = kwargs.pop("level", "error")
    if level != "error" and level not in _levels:
        return
    exc_info = kwargs.pop("exc_info", sys.exc_info())

    if format_string:
        format_string += "\n\n"
    format_string += "{exception}\nStack where logged:\n{stack}"

    exception = "".join(traceback.format_exception(*exc_info))

    f = inspect.currentframe()
    f = f.f_back if f else f  # don't log this frame
    try:
        stack = "".join(traceback.format_stack(f))
    finally:
        del f  # avoid cycles

    write_format(
        level, format_string, *args, exception=exception, stack=stack, **kwargs
    )


def swallow_exception(format_string="", *args, **kwargs):
    """Logs an exception with full traceback.

    If format_string is specified, it is formatted with format(*args, **kwargs), and
    prepended to the exception traceback on a separate line.

    If exc_info is specified, the exception it describes will be logged. Otherwise,
    sys.exc_info() - i.e. the exception being handled currently - will be logged.

    If level is specified, the exception will be logged as a message of that level.
    The default is "error".
    """

    _exception(format_string, *args, **kwargs)


def reraise_exception(format_string="", *args, **kwargs):
    """Like swallow_exception(), but re-raises the current exception after logging it."""

    assert "exc_info" not in kwargs
    _exception(format_string, *args, **kwargs)
    raise


def to_file(filename=None, prefix=None, levels=("error", "warning", "info")):
    """Starts logging all messages at the specified levels to the designated file.

    Either filename or prefix must be specified, but not both.

    If filename is specified, it designates the log file directly.

    If prefix is specified, the log file is automatically created in options.log_dir,
    with filename computed as prefix + os.getpid(). If log_dir is None, no log file
    is created, and the function returns immediately.

    If the file with the specified or computed name is already being used as a log
    file, it is not overwritten, but its levels are updated as specified.

    The function returns an object with a close() method. When the object is closed,
    logs are not written into that file anymore. Alternatively, the returned object
    can be used in a with-statement:

        with log.to_file("some.log"):
            # now also logging to some.log
        # not logging to some.log anymore
    """

    assert (filename is not None) ^ (prefix is not None)

    if filename is None:
        if log_dir is None:
            return NoLog()
        try:
            os.makedirs(log_dir)
        except OSError:  # pragma: no cover
            pass
        filename = f"{log_dir}/{prefix}-{os.getpid()}.log"

    file = _files.get(filename)
    if file is None:
        file = LogFile(filename, io.open(filename, "w", encoding="utf-8"), levels)
    else:
        file.levels = levels
    return file


class _Prefixed:
    __slots__ = ("_format_string", "_args", "_kwargs", "_old_prefix", "_cached")

    def __init__(self, format_string, args, kwargs):
        self._format_string = format_string
        self._args = args
        self._kwargs = kwargs
        self._old_prefix = ""
        self._cached = None

    def __enter__(self):
        self._old_prefix = getattr(_tls, "prefix", "")
        _tls.prefix = self
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        _tls.prefix = self._old_prefix
        return False

    def __str__(self):
        cached = self._cached
        if cached is None:
            prefix = self._format_string.format(*self._args, **self._kwargs)
            old = self._old_prefix
            cached = prefix + str(old) if old else prefix
            self._cached = cached
        return cached


def prefixed(format_string, *args, **kwargs):
    """Adds a prefix to all messages logged from the current thread for the duration
    of the context manager.
    """
    return _Prefixed(format_string, args, kwargs)


def get_environment_description(header, *, package_description=None):
    import sysconfig
    import site

    result = [header, "\n\n"]
    missing = object()

    def report(s, *args, **kwargs):
        result.append(s.format(*args, **kwargs))

    def call_attr(obj, name):
        fn = getattr(obj, name, missing)
        return missing if fn is missing else fn()

    def report_paths(get_paths, label):
        prefix = f"    {label}: "

        try:
            paths = get_paths()
        except AttributeError:
            report("{0}<missing>\n", prefix)
            return
        except Exception:  # pragma: no cover
            swallow_exception(
                "Error evaluating {0}",
                repr(label),
                level="info",
            )
            return

        if paths is missing:
            report("{0}<missing>\n", prefix)
            return

        if not isinstance(paths, (list, tuple)):
            paths = [paths]

        for p in sorted(paths):
            report("{0}{1}", prefix, p)
            if p is not None:
                rp = os.path.realpath(p)
                if p != rp:
                    report("({0})", rp)
            report("\n")

            prefix = " " * len(prefix)

    report("System paths:\n")
    report_paths(lambda: getattr(sys, "executable", missing), "sys.executable")
    report_paths(lambda: getattr(sys, "prefix", missing), "sys.prefix")
    report_paths(lambda: getattr(sys, "base_prefix", missing), "sys.base_prefix")
    report_paths(lambda: getattr(sys, "real_prefix", missing), "sys.real_prefix")
    report_paths(lambda: call_attr(site, "getsitepackages"), "site.getsitepackages()")
    report_paths(
        lambda: call_attr(site, "getusersitepackages"), "site.getusersitepackages()"
    )

    site_packages = [
        p
        for p in sys.path
        if os.path.exists(p) and os.path.basename(p) == "site-packages"
    ]
    report_paths(lambda: site_packages, "sys.path (site-packages)")

    for name in sysconfig.get_path_names():
        report_paths(
            lambda name=name: sysconfig.get_path(name),
            f"sysconfig.get_path({name!r})",
        )

    report_paths(lambda: getattr(os, "__file__", missing), "os.__file__")
    report_paths(lambda: getattr(threading, "__file__", missing), "threading.__file__")
    report_paths(
        lambda: getattr(sys.modules.get("debugpy"), "__file__", missing),
        "debugpy.__file__",
    )
    report("\n")

    result.append(
        get_package_description()
        if package_description is None
        else package_description
    )
    return "".join(result).rstrip("\n")


def get_package_description(header="Installed packages:"):
    """Describe installed packages; callers may explicitly reuse a labeled snapshot."""
    from importlib import metadata

    result = [header + "\n"]
    try:
        for pkg in metadata.distributions():
            result.append("    {0}=={1}\n".format(pkg.name, pkg.version))
    except Exception:  # pragma: no cover
        swallow_exception("Error while enumerating installed packages.", level="info")

    return "".join(result).rstrip("\n")


def describe_environment(header, *, package_description=None):
    if "info" not in _levels:
        return
    info(
        "{0}",
        get_environment_description(header, package_description=package_description),
    )


stderr = LogFile(
    "<stderr>",
    sys.stderr,
    levels=os.getenv("DEBUGPY_LOG_STDERR", "warning error").split(),
    close_file=False,
)


def redirect_stderr(stream):
    """Retarget the stderr log without changing its levels."""
    with _lock:
        stderr.file = stream


@atexit.register
def _close_files():
    for file in tuple(_files.values()):
        file.close()


# The following are helper shortcuts for printf debugging. They must never be used
# in production code.


def _repr(value):  # pragma: no cover
    warning("$REPR {0!r}", value)


def _vars(*names):  # pragma: no cover
    locals = inspect.currentframe().f_back.f_locals
    if names:
        locals = {name: locals[name] for name in names if name in locals}
    warning("$VARS {0!r}", locals)


def _stack():  # pragma: no cover
    stack = "\n".join(traceback.format_stack())
    warning("$STACK:\n\n{0}", stack)


def _threads():  # pragma: no cover
    output = "\n".join([str(t) for t in threading.enumerate()])
    warning("$THREADS:\n\n{0}", output)
