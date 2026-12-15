# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Shared synthetic-frame builders for the fast unit band.

The server's domain predicates (frame classification, file filtering,
step-completion, breakpoint conditions/log messages) only read a handful of
attributes off a frame, so the unit tests duck-type them instead of standing up
a live interpreter frame via a debug session.

Two builders are provided:

``fake_frame``
    A Python-frame-like object exposing ``f_code`` (``co_filename``,
    ``co_flags``, ``co_name``), ``f_lineno``, ``f_globals``, ``f_locals`` and
    ``f_back``. Sufficient for classification, filtering and stepping, including
    ``traceback.walk_stack`` which follows ``f_back``.

``fake_stack_frame``
    A ``StackFrame``-like wrapper exposing ``.python_frame`` (a ``fake_frame``),
    as consumed by ``Condition.test`` and ``LogMessage.format``.
"""

from __future__ import annotations

import types


def fake_frame(
    filename: str = "/app/mod.py",
    *,
    lineno: int = 1,
    co_flags: int = 0,
    co_name: str = "<module>",
    f_globals: dict | None = None,
    f_locals: dict | None = None,
    f_back=None,
):
    """Build a synthetic Python frame carrying only the read attributes."""
    return types.SimpleNamespace(
        f_code=types.SimpleNamespace(
            co_filename=filename,
            co_flags=co_flags,
            co_name=co_name,
        ),
        f_lineno=lineno,
        f_globals={} if f_globals is None else f_globals,
        f_locals={} if f_locals is None else f_locals,
        f_back=f_back,
    )


def fake_stack_frame(
    *,
    f_globals: dict | None = None,
    f_locals: dict | None = None,
    **frame_kwargs,
):
    """Build a synthetic StackFrame whose ``.python_frame`` is a fake_frame."""
    return types.SimpleNamespace(
        python_frame=fake_frame(
            f_globals=f_globals,
            f_locals=f_locals,
            **frame_kwargs,
        )
    )
