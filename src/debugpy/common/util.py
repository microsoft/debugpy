# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import dis
from functools import partial
import hmac
import inspect
import itertools
import os
import sys
from threading import _MainThread
from types import CodeType

from debugpy.common.typing import override


# Keep the original stdlib base even if gevent replaced threading.Thread.
_STDLIB_THREAD = _MainThread.__base__


def tokens_equal(expected, actual):
    """Constant-time comparison of two access tokens.

    Access tokens are bearer secrets, so they must be compared in constant time
    to avoid leaking their contents through timing side channels.

    Tolerates ``None`` on either side: returns ``True`` only if both are ``None``
    or both are equal strings (compared in constant time via
    :func:`hmac.compare_digest`). Any ``None``/non-``None`` mismatch, or a value
    that isn't a ``str`` (e.g. a missing optional DAP property), returns
    ``False``.
    """
    if expected is None or actual is None:
        return expected is actual
    if not isinstance(expected, str) or not isinstance(actual, str):
        return False
    return hmac.compare_digest(expected, actual)


def redact_argv_tokens(argv):
    """Return a copy of a command line with access-token values masked.

    Any element that immediately follows an argument whose name contains
    ``"token"`` (e.g. ``--server-access-token``) is replaced with
    ``"<redacted>"``, so command lines can be safely written to logs without
    leaking bearer secrets.
    """
    redacted = list(argv)
    for i in range(len(redacted) - 1):
        arg = redacted[i]
        if isinstance(arg, str) and arg.startswith("-") and "token" in arg.lower():
            redacted[i + 1] = "<redacted>"
    return redacted


def evaluate(code, path=__file__, mode="eval"):
    # Setting file path here to avoid breaking here if users have set
    # "break on exception raised" setting. This code can potentially run
    # in user process and is indistinguishable if the path is not set.
    # We use the path internally to skip exception inside the debugger.
    expr = compile(code, path, "eval")
    return eval(expr, {}, sys.modules)


class Observable(object):
    """An object with change notifications."""

    observers = ()  # used when attributes are set before __init__ is invoked

    def __init__(self):
        self.observers = []

    def __setattr__(self, name, value):
        try:
            return super().__setattr__(name, value)
        finally:
            for ob in self.observers:
                ob(self, name)


class Env(dict):
    """A dict for environment variables."""

    @staticmethod
    def snapshot():
        """Returns a snapshot of the current environment."""
        return Env(os.environ)

    @override
    def copy(self, updated_from=None):
        result = Env(self)
        if updated_from is not None:
            result.update(updated_from)
        return result

    def prepend_to(self, key, entry):
        """Prepends a new entry to a PATH-style environment variable, creating
        it if it doesn't exist already.
        """
        try:
            tail = os.path.pathsep + self[key]
        except KeyError:
            tail = ""
        self[key] = entry + tail


def force_str(s, encoding, errors="strict"):
    """Converts s to str, using the provided encoding. If s is already str,
    it is returned as is.
    """
    return s.decode(encoding, errors) if isinstance(s, bytes) else str(s)


def force_bytes(s, encoding, errors="strict"):
    """Converts s to bytes, using the provided encoding. If s is already bytes,
    it is returned as is.

    If errors="strict" and s is bytes, its encoding is verified by decoding it;
    UnicodeError is raised if it cannot be decoded.
    """
    if isinstance(s, str):
        return s.encode(encoding, errors)
    else:
        s = bytes(s)
        if errors == "strict":
            # Return value ignored - invoked solely for verification.
            s.decode(encoding, errors)
        return s


def force_ascii(s, errors="strict"):
    """Same as force_bytes(s, "ascii", errors)"""
    return force_bytes(s, "ascii", errors)


def force_utf8(s, errors="strict"):
    """Same as force_bytes(s, "utf8", errors)"""
    return force_bytes(s, "utf8", errors)


def nameof(obj, quote=False):
    """Returns the most descriptive name of a Python module, class, or function,
    as a Unicode string

    If quote=True, name is quoted with repr().

    Best-effort, but guaranteed to not fail - always returns something.
    """

    try:
        name = obj.__qualname__
    except Exception:
        try:
            name = obj.__name__
        except Exception:
            # Fall back to raw repr(), and skip quoting.
            try:
                name = repr(obj)
            except Exception:
                return "<unknown>"
            else:
                quote = False

    if quote:
        try:
            name = repr(name)
        except Exception:
            pass

    return force_str(name, "utf-8", "replace")


def srcnameof(obj):
    """Returns the most descriptive name of a Python module, class, or function,
    including source information (filename and linenumber), if available.

    Best-effort, but guaranteed to not fail - always returns something.
    """

    name = nameof(obj, quote=True)

    # Get the source information if possible.
    try:
        src_file = inspect.getsourcefile(obj)
    except Exception:
        pass
    else:
        name += f" (file {src_file!r}"
        try:
            _, src_lineno = inspect.getsourcelines(obj)
        except Exception:
            pass
        else:
            name += f", line {src_lineno}"
        name += ")"

    return name


def hide_debugpy_internals():
    """Returns whether debugger-owned threads should be hidden."""
    return "DEBUGPY_TRACE_DEBUGPY" not in os.environ


def hide_thread_from_debugger(thread):
    """Marks the thread as debugger-internal unless DEBUGPY_TRACE_DEBUGPY is set.

    This controls thread hiding, not the separate internal-frame classification.
    """
    if hide_debugpy_internals():
        thread.is_debugpy_thread = True


def is_debugpy_thread(thread) -> bool:
    """Check the debugger's thread marker without invoking ``__getattr__``."""
    if thread is None:
        return False
    try:
        thread_type = type(thread)
        if (
            thread_type is _STDLIB_THREAD
            or (
                thread_type is _MainThread
                and "is_debugpy_thread" not in thread_type.__dict__
            )
        ) and "is_debugpy_thread" not in _STDLIB_THREAD.__dict__:
            # A missing marker is normal on these hot paths, not an exception.
            return bool(
                object.__getattribute__(thread, "__dict__").get("is_debugpy_thread")
            )
        return bool(object.__getattribute__(thread, "is_debugpy_thread"))
    except BaseException:
        return False


class IDMap(object):

    def __init__(self, id_generator=partial(next, itertools.count(0))):
        self._value_to_key = {}
        self._key_to_value = {}
        self._next_id = id_generator

    def obtain_value(self, key):
        return self._key_to_value[key]

    def obtain_key(self, value):
        try:
            key = self._value_to_key[value]
        except KeyError:
            key = self._next_id()
            self._key_to_value[key] = value
            self._value_to_key[value] = key
        return key


def contains_line(code: CodeType, line: int) -> bool:
    # Use the interpreter's executable-line table.
    return any(
        (lineno == line for _, lineno in dis.findlinestarts(code))
    )
