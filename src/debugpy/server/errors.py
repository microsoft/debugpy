# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Base exception type for the debugpy debug server domain.

All errors raised intentionally by server-side code (tracing, evaluation,
inspection, attach) should derive from :class:`DebugpyServerError` so that
callers can distinguish debugpy's own failures from arbitrary user-code or
stdlib exceptions, and catch them as a group at process boundaries.
"""

from __future__ import annotations


class DebugpyServerError(Exception):
    """Base class for errors raised by the debugpy debug server."""
