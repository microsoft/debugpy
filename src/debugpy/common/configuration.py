# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

from collections.abc import Mapping
import os
from typing import TYPE_CHECKING, Literal

from debugpy.common import json

if TYPE_CHECKING:
    from debugpy.common.messaging import Request

GUI_OPTIONS = {
    "qt": ("none", "auto", "pyside6", "pyqt6"),
    "guiEventLoop": ("none", "qt", "qt6", "tk", "matplotlib"),
}

DictKeyOrder = Literal["insertion", "sorted"]
DICT_KEY_ORDER_OPTIONS: tuple[DictKeyOrder, ...] = ("insertion", "sorted")
NUMPY_ARRAY_SUMMARY_OPTIONS = ("off", "metadata", "statistics")


def parse_on_terminate(request: Request) -> str:
    policy = request(
        "onTerminate", json.enum("kill", "KeyboardInterrupt", "SIGTERM", optional=True)
    )
    if policy == "SIGTERM":
        if request.command != "launch" or request("noDebug", json.default(False)):
            raise request.isnt_valid(
                'onTerminate: "SIGTERM" is only supported for debug launches'
            )
        if os.name != "posix":
            raise request.isnt_valid(
                'onTerminate: "SIGTERM" is only supported on POSIX'
            )
    return policy


def validate_gui_option(name: str, value: object) -> str:
    if not isinstance(value, str) or value not in GUI_OPTIONS[name]:
        supported = ", ".join(GUI_OPTIONS[name])
        raise ValueError(f"{name!r} must be one of: {supported} (got {value!r})")
    return value


def validate_dict_key_order(value: object) -> DictKeyOrder:
    if not isinstance(value, str) or value not in DICT_KEY_ORDER_OPTIONS:
        supported = ", ".join(DICT_KEY_ORDER_OPTIONS)
        raise ValueError(f"'dictKeyOrder' must be one of: {supported} (got {value!r})")
    return value


def validate_adjust_breakpoint_lines(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"'adjustBreakpointLines' must be a boolean (got {value!r})")
    return value


def validate_prioritize_tensor_metadata(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError(
            f"'prioritizeTensorMetadata' must be a boolean (got {value!r})"
        )
    return value


def validate_variable_presentation(value: object) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"'variablePresentation' must be an object (got {value!r})")
    for key in ("showLength", "showObjectAddress"):
        if key in value and not isinstance(value[key], bool):
            raise ValueError(
                f"'variablePresentation.{key}' must be a boolean (got {value[key]!r})"
            )
    summary = value.get("numpyArraySummary", "off")
    if not isinstance(summary, str) or summary not in NUMPY_ARRAY_SUMMARY_OPTIONS:
        supported = ", ".join(NUMPY_ARRAY_SUMMARY_OPTIONS)
        raise ValueError(
            "'variablePresentation.numpyArraySummary' must be one of: "
            f"{supported} (got {summary!r})"
        )
    return value


def validate_integration_options(options: Mapping[str, object]) -> None:
    for name in GUI_OPTIONS:
        if name in options:
            validate_gui_option(name, options[name])
    if "dictKeyOrder" in options:
        validate_dict_key_order(options["dictKeyOrder"])
    if "adjustBreakpointLines" in options:
        validate_adjust_breakpoint_lines(options["adjustBreakpointLines"])
    if "prioritizeTensorMetadata" in options:
        validate_prioritize_tensor_metadata(options["prioritizeTensorMetadata"])
    if "variablePresentation" in options:
        validate_variable_presentation(options["variablePresentation"])
    formatter = options.get("debugConsoleFormatter", "default")
    if not isinstance(formatter, str) or formatter not in ("default", "rich"):
        raise ValueError(
            f"'debugConsoleFormatter' must be one of: default, rich (got {formatter!r})"
        )
    if "debugConsoleBreakpoints" in options and not isinstance(
        options["debugConsoleBreakpoints"], bool
    ):
        raise ValueError(
            "'debugConsoleBreakpoints' must be a boolean "
            f"(got {options['debugConsoleBreakpoints']!r})"
        )
    if "gevent" in options and options["gevent"] is not False:
        raise ValueError(
            "'gevent' must be omitted or false; debugpy has no gevent enable switch. "
            "Remove the option and initialize debugpy with listen()/connect() before "
            "gevent.monkey.patch_all(). See README.md#gevent-compatibility."
        )
