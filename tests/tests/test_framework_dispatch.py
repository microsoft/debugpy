# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import dis
import sys
from types import SimpleNamespace

import pytest

from debugpy.server import frameworks


@pytest.mark.parametrize("callback_name", ["on_exception", "on_breakpoint_hit"])
@pytest.mark.parametrize("replace", [False, True])
def test_dispatch_keeps_its_framework_during_retirement(
    monkeypatch, callback_name, replace
):
    adapter = object()
    retired_calls, replacement_calls = [], []

    def retired_callback(*args):
        retired_calls.append(args)
        return False

    def replacement_callback(*args):
        replacement_calls.append(args)
        return True

    framework = SimpleNamespace(
        _adapter=adapter, deactivate=lambda: None,
        on_exception=retired_callback, on_breakpoint_hit=retired_callback,
    )
    replacement = SimpleNamespace(
        on_exception=replacement_callback, on_breakpoint_hit=replacement_callback,
    )
    monkeypatch.setattr(frameworks, "_active_framework", framework)
    dispatch = getattr(frameworks, callback_name)
    if callback_name == "on_exception":
        args = (object(), object(), object(), object())
    else:
        args = (object(), object(), [])
    dispatch_line = None
    line_starts = dict(dis.findlinestarts(dispatch.__code__))
    for instruction in dis.get_instructions(dispatch):
        if instruction.offset in line_starts:
            dispatch_line = line_starts[instruction.offset]
        if (
            instruction.opname in ("LOAD_ATTR", "LOAD_METHOD")
            and instruction.argval == callback_name
        ):
            break
    else:
        pytest.fail("Dispatch must read its framework callback")
    retired = False

    def trace(frame, event, arg):
        nonlocal retired
        if frame.f_code is not dispatch.__code__:
            return None
        if event == "line" and frame.f_lineno == dispatch_line:
            # Retire after the availability check, before evaluating the callback.
            frameworks.deactivate(adapter)
            if replace:
                frameworks._active_framework = replacement
            retired = True
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        assert dispatch(*args) is False
    finally:
        sys.settrace(previous)
    assert retired
    assert frameworks.get_active_framework() is (replacement if replace else None)
    assert retired_calls == [args]
    assert replacement_calls == []
