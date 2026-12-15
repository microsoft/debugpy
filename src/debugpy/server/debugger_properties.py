# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Validated, session-owned policy for the debugger-property DAP extension."""

from __future__ import annotations

import builtins
import os
import sys
from dataclasses import dataclass
from types import ModuleType
from typing import TypeGuard

from debugpy.server.path_mapping import normalize_client_os


PROPERTY_NAMES = frozenset(
    (
        "ideOS",
        "dontTraceStartPatterns",
        "dontTraceEndPatterns",
        "skipSuspendOnBreakpointException",
        "skipPrintBreakpointException",
        "multiThreadsSingleNotification",
    )
)


def _strings(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be an array of strings.")
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise ValueError(f"{name}[{index}] must be a string.")
    return tuple(value)


def _is_class(value: object) -> TypeGuard[type]:
    return issubclass(type(value), type)


def _exception_class(name: str) -> type[BaseException]:
    parts = name.split(".")
    if not all(part.isidentifier() for part in parts):
        raise ValueError(f"Invalid exception class name: {name!r}.")
    if len(parts) == 1:
        descriptor = type.__getattribute__(ModuleType, "__dict__")["__dict__"]
        value = descriptor.__get__(builtins).get(name)
    else:
        value = None
        for index in range(len(parts) - 1, 0, -1):
            module = sys.modules.get(".".join(parts[:index]))
            if not issubclass(type(module), ModuleType):
                continue
            value = module
            for part in parts[index:]:
                if issubclass(type(value), ModuleType):
                    descriptor = type.__getattribute__(ModuleType, "__dict__")[
                        "__dict__"
                    ]
                    namespace = descriptor.__get__(value)
                elif _is_class(value):
                    namespace = type.__dict__["__dict__"].__get__(value)
                else:
                    value = None
                    break
                value = namespace.get(part)
            break
    if not _is_class(value) or not issubclass(value, BaseException):
        raise ValueError(
            f"Unknown exception class: {name!r}; use a builtin or an "
            "exception in an already-loaded module namespace."
        )
    return value


def _same_classes(
    left: tuple[type[BaseException], ...], right: tuple[type[BaseException], ...]
) -> bool:
    return len(left) == len(right) and all(a is b for a, b in zip(left, right))


@dataclass(frozen=True, eq=False)
class DebuggerProperties:
    client_os: str | None = None
    dont_trace_start_patterns: tuple[str, ...] = ()
    dont_trace_end_patterns: tuple[str, ...] = ()
    skip_suspend_on_breakpoint_exception: tuple[type[BaseException], ...] = (
        BaseException,
    )
    skip_print_breakpoint_exception: tuple[type[BaseException], ...] = (NameError,)
    multi_threads_single_notification: bool = True

    @property
    def has_trace_patterns(self) -> bool:
        return bool(self.dont_trace_start_patterns or self.dont_trace_end_patterns)

    @property
    def trace_patterns(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        return self.dont_trace_start_patterns, self.dont_trace_end_patterns

    def excludes_path(self, path: str) -> bool:
        if not self.has_trace_patterns or not os.path.isabs(path):
            return False
        path = os.path.normcase(os.path.normpath(path))
        return path.startswith(self.dont_trace_start_patterns) or path.endswith(
            self.dont_trace_end_patterns
        )

    def update(self, arguments: object) -> DebuggerProperties:
        if not isinstance(arguments, dict):
            raise ValueError("setDebuggerProperty arguments must be an object.")
        client_os = self.client_os
        value = arguments.get("ideOS")
        if value is not None:
            if not isinstance(value, str):
                raise ValueError("ideOS must be a string.")
            client_os = normalize_client_os(value)

        starts = arguments.get("dontTraceStartPatterns")
        ends = arguments.get("dontTraceEndPatterns")
        if starts is not None:
            starts = _strings(starts, "dontTraceStartPatterns")
        if ends is not None:
            ends = _strings(ends, "dontTraceEndPatterns")
        if starts is not None and ends is not None:
            starts = tuple(os.path.normcase(pattern) for pattern in starts)
            ends = tuple(os.path.normcase(pattern) for pattern in ends)
        else:
            starts, ends = self.dont_trace_start_patterns, self.dont_trace_end_patterns

        suspend = self.skip_suspend_on_breakpoint_exception
        value = arguments.get("skipSuspendOnBreakpointException")
        if value is not None:
            suspend = tuple(
                _exception_class(name)
                for name in _strings(value, "skipSuspendOnBreakpointException")
            )
        printing = self.skip_print_breakpoint_exception
        value = arguments.get("skipPrintBreakpointException")
        if value is not None:
            printing = tuple(
                _exception_class(name)
                for name in _strings(value, "skipPrintBreakpointException")
            )
        notification = self.multi_threads_single_notification
        value = arguments.get("multiThreadsSingleNotification")
        if value is not None:
            if type(value) is not bool:
                raise ValueError("multiThreadsSingleNotification must be a boolean.")
            notification = value
        if (
            client_os == self.client_os
            and starts == self.dont_trace_start_patterns
            and ends == self.dont_trace_end_patterns
            and _same_classes(suspend, self.skip_suspend_on_breakpoint_exception)
            and _same_classes(printing, self.skip_print_breakpoint_exception)
            and notification == self.multi_threads_single_notification
        ):
            return self
        return DebuggerProperties(
            client_os, starts, ends, suspend, printing, notification
        )


DEFAULT_DEBUGGER_PROPERTIES = DebuggerProperties()
