# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Opt-in pytest post-mortem stops: pytest -p debugpy.pytest_plugin."""

from __future__ import annotations

from types import TracebackType
from typing import TYPE_CHECKING

import debugpy

if TYPE_CHECKING:
    from pytest import CallInfo, CollectReport, TestReport


def pytest_exception_interact(
    call: CallInfo[object], report: CollectReport | TestReport
) -> None:
    excinfo = call.excinfo
    if not report.failed or excinfo is None or not debugpy.is_client_connected():
        return

    visible = excinfo.traceback.filter(lambda entry: not entry.ishidden(excinfo))
    traceback = None
    for entry in reversed(visible):
        # Preserve the original instruction offset without relinking pytest's traceback.
        original = entry._rawentry
        traceback = TracebackType(
            traceback, original.tb_frame, original.tb_lasti, original.tb_lineno
        )

    if traceback is not None:
        debugpy.trigger_exception_handler(
            (excinfo.type, excinfo.value, traceback), as_uncaught=False
        )
