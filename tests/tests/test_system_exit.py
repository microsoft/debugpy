# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from unittest.mock import Mock

import pytest

from debugpy.common import log
from debugpy.server import api
from debugpy.server.tracing.exception_handler import (
    ExceptionHandler,
    SystemExitSelection,
    parse_break_on_system_exit,
)


@pytest.mark.parametrize(
    "value, expected, diagnostics",
    [
        (None, None, []),
        ([], SystemExitSelection(frozenset(), ()), []),
        ([None, 2, 2, 7], SystemExitSelection(frozenset({None, 2, 7}), ()), []),
        ((2, 7), SystemExitSelection(frozenset({2, 7}), ()), []),
        (
            [2, {"from": -10**30, "to": 10**30}],
            SystemExitSelection(frozenset({2}), ((-10**30, 10**30),)),
            [],
        ),
        (
            [{"to": 3}, {"from": -2}, {}],
            SystemExitSelection(frozenset(), ((0, 3), (-2, 0), (0, 0))),
            [],
        ),
        (
            [True, {"from": False, "to": True}],
            SystemExitSelection(frozenset({True}), ((False, True),)),
            [],
        ),
        (
            [{"from": 3, "to": 2}],
            SystemExitSelection(frozenset(), ((3, 2),)),
            ["breakOnSystemExit[0] range has 'from' > 'to' and matches nothing"],
        ),
        (
            [2, "bad", [], 1.5, {"from": None, "to": 3}, {"to": "2"}, 7],
            SystemExitSelection(frozenset({2, 7}), ()),
            [
                "Invalid breakOnSystemExit[1]:",
                "Invalid breakOnSystemExit[2]:",
                "Invalid breakOnSystemExit[3]:",
                "Invalid breakOnSystemExit[4] range:",
                "Invalid breakOnSystemExit[5] range:",
            ],
        ),
        (
            ["bad"],
            SystemExitSelection(frozenset(), ()),
            ["Invalid breakOnSystemExit[0]:"],
        ),
        (2, None, ["Invalid breakOnSystemExit: expected an array or null"]),
        ("2", None, ["Invalid breakOnSystemExit: expected an array or null"]),
        ({}, None, ["Invalid breakOnSystemExit: expected an array or null"]),
        (False, None, ["Invalid breakOnSystemExit: expected an array or null"]),
    ],
)
def test_parse_break_on_system_exit(monkeypatch, value, expected, diagnostics):
    messages = []
    monkeypatch.setattr(
        log, "warning", lambda template, *args: messages.append(template.format(*args))
    )

    assert parse_break_on_system_exit(value) == expected
    assert len(messages) == len(diagnostics)
    for message, diagnostic in zip(messages, diagnostics):
        assert diagnostic in message


@pytest.mark.parametrize(
    "selection, exit_code, ignored",
    [
        ([], None, True),
        ([], 0, True),
        ([], 2, True),
        ([], "error", False),
        ([], ["error"], False),
        ([], {"message": "error"}, False),
        ([], 2.0, False),
        ([None], None, False),
        ([None], 0, True),
        ([0], None, True),
        ([0], 0, False),
        ([0], 3, True),
        ([3], 3, False),
        ([2, 7], 2, False),
        ([2, 7], 7, False),
        ([2, 7], 3, True),
        ([-1, 256], -1, False),
        ([-1, 256], 256, False),
        ([-1, 256], 255, True),
        ([-1, 256], 0, True),
        ([{"from": -2, "to": 2}], -2, False),
        ([{"from": -2, "to": 2}], 2, False),
        ([{"from": -2, "to": 2}], -3, True),
        ([2, {"from": 10, "to": 20}], 2, False),
        ([2, {"from": 10, "to": 20}], 9, True),
        ([2, {"from": 10, "to": 20}], 10, False),
        ([2, {"from": 10, "to": 20}], 20, False),
        ([2, {"from": 10, "to": 20}], 21, True),
        ([True], 1, False),
        ([0], False, False),
        ([{"from": 3, "to": 2}], 2, True),
        ([{"from": -10**30, "to": 10**30}], 10**30, False),
    ],
)
def test_system_exit_selection_matches_original_code(
    monkeypatch, selection, exit_code, ignored
):
    monkeypatch.setitem(api._config, "breakOnSystemExitZero", False)
    monkeypatch.setitem(api._config, "django", True)
    handler = ExceptionHandler(Mock(), Mock())
    handler.break_on_system_exit = parse_break_on_system_exit(selection)
    exc = SystemExit(exit_code)

    assert handler._should_ignore_system_exit(exc) is ignored
    assert exc.code is exit_code


@pytest.mark.parametrize(
    "break_on_zero, django, exit_code, ignored",
    [
        (False, False, None, True),
        (False, False, 0, True),
        (False, False, 3, False),
        (False, True, 3, True),
        (True, True, None, False),
        (True, True, 0, False),
        (True, True, 3, False),
        (False, False, "error", False),
    ],
)
def test_system_exit_without_selection_preserves_legacy_filtering(
    monkeypatch, break_on_zero, django, exit_code, ignored
):
    monkeypatch.setitem(api._config, "breakOnSystemExitZero", break_on_zero)
    monkeypatch.setitem(api._config, "django", django)
    handler = ExceptionHandler(Mock(), Mock())

    assert handler._should_ignore_system_exit(SystemExit(exit_code)) is ignored
