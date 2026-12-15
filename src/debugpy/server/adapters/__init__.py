# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Debug-adapter request handling for the resident debug server.

The :class:`Adapter` God-object was split by concern into handler mixins
(`_breakpoints`, `_execution`, `_inspection`); `_core` holds the session
lifecycle, shared state, and DAP dispatch wiring. Only ``Adapter`` is public.
"""

from debugpy.server.adapters._core import Adapter

__all__ = ["Adapter"]
