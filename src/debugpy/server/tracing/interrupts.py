# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from debugpy.common import log
from debugpy.common._real_threading import (
    RealCondition,
    _real_rlock,
    reset_after_fork,
)

if TYPE_CHECKING:
    from debugpy.server.tracing.engine import TracingEngine


class MainThreadInterrupt:
    """Keep preparation, acknowledgement, delivery, and cancellation distinct."""

    def __init__(self, engine: TracingEngine, signum: int):
        self._engine = engine
        self._signum = signum
        self._lock = RealCondition()
        self._dispatch_lock = _real_rlock()
        self._cancelled = False
        self._armed = False
        self._retry_requested = False

    def is_pending(self) -> bool:
        if self._cancelled:
            return False
        with self._lock:
            return self._armed and not self._cancelled

    def arm(self) -> None:
        with self._lock:
            self._armed = True
        self.retry()

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True

    def cancel_after_fork(self) -> None:
        with reset_after_fork(self._dispatch_lock):
            self._lock._at_fork_reinit()
            self.cancel()

    def retry(self) -> None:
        with self._lock:
            if self._cancelled or not self._armed or not self._retry_requested:
                return
        with self._dispatch_lock:
            with self._lock:
                if self._cancelled or not self._armed or not self._retry_requested:
                    return
                self._retry_requested = False
            from debugpy.server.tracing import _interrupt

            try:
                _interrupt.queue(self)
            except RuntimeError as error:
                self._failed(error)

    def _defer(self) -> None:
        with self._lock:
            self._retry_requested = True
        tracer = getattr(self._engine, "_tracer", None)
        if tracer is not None:
            tracer.wake_thread_reaper()

    def _claim(self) -> int | Literal[False] | None:
        with self._lock:
            if self._cancelled:
                return None
            if not self._armed or self._engine.is_current_thread_tracing_suspended():
                return False
            self._cancelled = True
            return self._signum

    def _failed(self, error: BaseException) -> None:
        self.cancel()
        log.error("Could not deliver termination interruption: {0!r}", error)
