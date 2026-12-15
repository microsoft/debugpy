# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

import io
from collections.abc import Callable
from typing import IO, cast

from debugpy.common import log
from debugpy.server.inspect import ValueFormat
from debugpy.server.inspect.repr import ReprBuilder, ReprTooLongError


ReplFormatter = Callable[[object, ValueFormat], str | None]


class _Capture(io.TextIOBase):
    def __init__(self, value_format: ValueFormat):
        super().__init__()
        self._text = ReprBuilder(value_format)

    def writable(self) -> bool:
        return True

    def write(self, text: str, /) -> int:
        try:
            self._text.append_text(text)
        except ReprTooLongError:
            pass
        return len(text)

    def getvalue(self) -> str:
        return str(self._text)


def load_rich_formatter() -> ReplFormatter | None:
    try:
        from rich.console import Console
        from rich.pretty import Pretty
    except Exception:
        log.swallow_exception(
            "Cannot load Rich for debugConsoleFormatter; install or repair Rich in "
            "the debuggee's Python environment. Using default formatting."
        )
        return None

    def render(value: object, value_format: ValueFormat) -> str | None:
        if value_format.max_length <= 0:
            return ""
        with _Capture(value_format) as output:
            try:
                # Bound traversal of built-in containers as well as captured text.
                if any(type(value) is t for t in (dict, list, tuple, set, frozenset)):
                    value = Pretty(
                        value,
                        max_length=16,
                        max_depth=3,
                        max_string=value_format.max_length,
                    )
                console = Console(
                    file=cast(
                        IO[str], output
                    ),  # Rich only needs a writable text stream.
                    width=80,
                    force_terminal=False,
                    force_jupyter=False,
                    color_system=None,
                    markup=False,
                    emoji=False,
                    highlight=False,
                )
                console.print(value, end="")
            except BaseException:
                log.swallow_exception(
                    "Rich Debug Console rendering failed; using default formatting."
                )
                return None
            return output.getvalue()

    return render
