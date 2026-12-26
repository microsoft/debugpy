# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

# TRACER_DEBUG_MARKER: 2025-01-01

from __future__ import annotations

import inspect
import os
import sys
import threading
import warnings
from _thread import get_ident
from collections.abc import Callable, Iterable, Iterator
from collections import deque
from contextlib import contextmanager
from heapq import heapify, heappop, heappush
from queue import Empty as QueueEmpty
from time import monotonic
from types import CodeType, FrameType
from typing import Literal, NamedTuple, TYPE_CHECKING
from weakref import ReferenceType, ref

from debugpy import server
from debugpy.common.console_script import invoke as invoke_console_script
from debugpy.common.messaging import NoMoreMessages
from debugpy.common.util import is_debugpy_thread
from debugpy.common._real_threading import (
    RealCondition,
    RealSimpleQueue,
    RealThread,
    is_hidden_thread_event,
)
from debugpy.server import frameworks
from debugpy.server.debugger_properties import (
    DebuggerProperties, DEFAULT_DEBUGGER_PROPERTIES,
)
from debugpy.server.execution import ExecutionError, StepInTargetInfo
from debugpy.server.tracing import (
    Breakpoint,
    ExceptionBreakMode,
    FunctionBreakpoint,
    is_internal_python_frame,
    is_stdlib_frame,
    Source,
    StackFrame,
    Step,
    StepInTarget,
    Thread,
    _cvar,
)
from debugpy.server.tracing.exception_handler import ExceptionHandler, SystemExitSelection
from debugpy.server.tracing._state import (
    changing_breakpoint_bindings,
    defer_until_unlocked,
    drain_tracing_callbacks,
)
from debugpy.server.tracing.step_manager import StepManager
from debugpy.server.tracing.breakpoints import ConditionError, notify_breakpoint_changed
from debugpy.server.tracing.data_breakpoints import (
    DataBreakpoint,
    DataBreakpointScope,
    DataBreakpoints,
    Discovery,
)
from debugpy.server.tracing.frame_classification import (
    is_debugpy_filename,
    is_internal_python_filename,
)
from debugpy.server.tracing.frames import (
    _current_python_thread,
    _registered_python_thread,
)
from debugpy.server.tracing import pycompat

if TYPE_CHECKING:
    from debugpy.server.gui import GuiSession
    from debugpy.server.tracing.breakpoints import Condition


class Log:
    """
    Safe logging for Tracer. Delegates to debugpy.common.log, but only when it is
    safe to do so (i.e. not during finalization).
    """

    def __init__(self):
        import atexit
        from debugpy.common import log

        def nop(*args, **kwargs):
            pass

        @atexit.register
        def disable():
            self.debug = self.info = self.warning = self.error = self.exception = nop
            self.is_enabled = lambda level: False

        self.is_enabled = log.is_enabled
        self.debug = lambda msg, *args: (
            log.debug(msg, *args) if args else log.debug("{0}", msg)
        )
        self.info = lambda msg, *args: log.info(msg, *args) if args else log.info("{0}", msg)
        self.warning = lambda *args, **kwargs: log.warning("{0}", *args, **kwargs)
        self.error = lambda *args, **kwargs: log.error("{0}", *args, **kwargs)
        self.exception = lambda *args, **kwargs: log.exception("{0}", *args, **kwargs)


log = Log()
del Log

_ANY_STOP = object()
_DEFAULT_IS_INTERNAL_PYTHON_FILENAME = is_internal_python_filename


class _CodeTracingInfo(NamedTuple):
    source: Source | None
    internal: bool
    excluded: bool
    line_breakpoints: bool
    function_breakpoints: tuple[FunctionBreakpoint, ...]
    stable_filename: bool
    volatile_breakpoint_path: bool
    skip_entry: bool


class _SuspendedThreadWork:
    def __init__(
        self,
        thread: Thread,
        stop_token: object,
        channel,
        callback: Callable[[], object],
        finish: Callable[[object, BaseException | None], None],
        frame: StackFrame | None,
        unblock_timeout: float,
        *,
        allow_breakpoints: bool = False,
        post_callback: Callable[[object], object] | None = None,
    ):
        self.thread = thread
        self.stop_token = stop_token
        self.channel = channel
        self.callback = callback
        self.finish = finish
        self.frame = frame
        self.unblock_timeout = unblock_timeout
        self.allow_breakpoints = allow_breakpoints
        self.post_callback = post_callback
        self.peer_stop_tokens: frozenset[object] = frozenset()
        self.lease: object | None = None


_TIMER_PENDING = 0
_TIMER_ARMED = 1
_TIMER_RUNNING = 2
_TIMER_DONE = 3


class _ScheduledInspectionTimer:
    __slots__ = ("_scheduler_provider", "_scheduler", "_timeout", "_callback", "_state")

    def __init__(
        self,
        scheduler_provider: Callable[[], _InspectionTimerScheduler],
        timeout: float,
        callback: Callable[[], None],
    ):
        self._scheduler_provider = scheduler_provider
        self._scheduler: _InspectionTimerScheduler | None = None
        self._timeout = timeout
        self._callback: Callable[[], None] | None = callback
        self._state = _TIMER_PENDING

    @property
    def ident(self) -> int | None:
        scheduler = self._scheduler
        if scheduler is None:
            return None
        ident = scheduler.ident
        return 0 if ident is None else ident

    def is_alive(self) -> bool:
        return self._state in (_TIMER_ARMED, _TIMER_RUNNING)

    def start(self) -> None:
        scheduler = self._scheduler_provider()
        self._scheduler = scheduler
        scheduler.schedule(self)

    def cancel(self) -> None:
        scheduler = self._scheduler
        if scheduler is None:
            self._state = _TIMER_DONE
            self._callback = None
            return
        scheduler.cancel(self)

    def join(self, timeout: float | None = None) -> None:
        scheduler = self._scheduler
        if scheduler is None:
            return
        scheduler.join_entry(self, timeout)


class _InspectionTimerScheduler(RealThread):
    is_debugpy_thread = True

    def __init__(self, tracer):
        super().__init__(name="debugpy inspection timeout", daemon=True)
        self.tracer = tracer
        self.condition = RealCondition()
        self.stopped = False
        self._heap: list[tuple[float, int, _ScheduledInspectionTimer]] = []
        self._seq = 0

    def _bootstrap(self):
        self.tracer._engine.suspend_current_thread_tracing()
        super()._bootstrap()

    def schedule(self, entry: _ScheduledInspectionTimer) -> None:
        deadline = monotonic() + max(0.0, entry._timeout)
        with self.condition:
            if self.stopped:
                entry._state = _TIMER_DONE
                entry._callback = None
                return
            if entry._state != _TIMER_PENDING:
                return
            while self._heap and self._heap[0][2]._state != _TIMER_ARMED:
                heappop(self._heap)
            if len(self._heap) >= 64:
                self._heap = [
                    item for item in self._heap if item[2]._state == _TIMER_ARMED
                ]
                heapify(self._heap)
            entry._state = _TIMER_ARMED
            was_earliest = not self._heap or deadline < self._heap[0][0]
            self._seq += 1
            heappush(self._heap, (deadline, self._seq, entry))
            if was_earliest:
                self.condition.notify_all()

    def cancel(self, entry: _ScheduledInspectionTimer) -> None:
        with self.condition:
            if entry._state in (_TIMER_PENDING, _TIMER_ARMED):
                entry._state = _TIMER_DONE
                entry._callback = None

    def join_entry(
        self, entry: _ScheduledInspectionTimer, timeout: float | None = None
    ) -> None:
        if threading.current_thread() is self:
            return
        with self.condition:
            self.condition.wait_for(
                lambda: entry._state == _TIMER_DONE or self.stopped,
                timeout,
            )

    def stop(self) -> None:
        with self.condition:
            self.stopped = True
            for _, _, entry in self._heap:
                if entry._state in (_TIMER_PENDING, _TIMER_ARMED):
                    entry._state = _TIMER_DONE
                    entry._callback = None
            self._heap.clear()
            self.condition.notify_all()

    def run(self, _heappop=heappop, _monotonic=monotonic):
        try:
            while True:
                callback = None
                entry = None
                with self.condition:
                    while True:
                        if self.stopped or self.tracer.sys.is_finalizing():
                            self.stopped = True
                            self._heap.clear()
                            self.condition.notify_all()
                            return
                        while self._heap and self._heap[0][2]._state != _TIMER_ARMED:
                            _heappop(self._heap)
                        if not self._heap:
                            self.condition.wait()
                            continue
                        remaining = self._heap[0][0] - _monotonic()
                        if remaining > 0:
                            self.condition.wait(remaining)
                            continue
                        _, _, entry = _heappop(self._heap)
                        if entry._state != _TIMER_ARMED:
                            continue
                        entry._state = _TIMER_RUNNING
                        callback = entry._callback
                        entry._callback = None
                        break
                try:
                    if callback is not None:
                        callback()
                except Exception:
                    if not self.tracer.sys.is_finalizing():
                        log.exception("Inspection timer callback failed:")
                finally:
                    with self.condition:
                        if entry is not None:
                            entry._state = _TIMER_DONE
                        self.condition.notify_all()
        except Exception:
            if not self.tracer.sys.is_finalizing():
                log.exception("Inspection timer scheduler failed:")


class _StopPublication:
    def __init__(
        self, token: object, thread: Thread, channel, all_threads=True, *,
        multi_threads_single_notification=True, notified_threads=None,
    ):
        self.token = token
        self.thread = thread
        self.channel = channel
        self.all_threads = all_threads
        self.published = False
        self.multi_threads_single_notification = multi_threads_single_notification
        self.notified_threads = set() if notified_threads is None else set(notified_threads)
        self.stop_body: dict[str, object] | None = None


class _EvaluationStopScope:
    """Saved outer stop state while a suspended thread runs breakpoint-enabled work."""

    def __init__(
        self,
        work: _SuspendedThreadWork,
        outer_publication: _StopPublication,
        outer_python_frame: FrameType,
        outer_synthetic_frames: list,
        outer_fine_grained_stop: bool,
        outer_exception,
        outer_exception_line: int | None,
        outer_exception_frame: FrameType | None,
        outer_return_values: dict[str, object],
        outer_step_in_targets: dict,
        outer_frames: tuple[StackFrame, ...],
        outer_pending_cleanup: object | None,
        outer_pending_work: deque[_SuspendedThreadWork] | None,
    ):
        self.work = work
        self.outer_stop_token = work.stop_token
        self.outer_publication = outer_publication
        self.outer_python_frame = outer_python_frame
        self.outer_synthetic_frames = outer_synthetic_frames
        self.outer_fine_grained_stop = outer_fine_grained_stop
        self.outer_exception = outer_exception
        self.outer_exception_line = outer_exception_line
        self.outer_exception_frame = outer_exception_frame
        self.outer_return_values = outer_return_values
        self.outer_step_in_targets = outer_step_in_targets
        self.outer_frames = outer_frames
        self.outer_pending_cleanup = outer_pending_cleanup
        self.outer_pending_work = outer_pending_work
        self.inner_publication: _StopPublication | None = None
        self.had_inner_stop = False
        self.cancelled = False


class _TemporaryPermission:
    __slots__ = ("owner_id", "stop_tokens", "revoked_threads")

    def __init__(self, owner_id: int, stop_tokens: frozenset[object]):
        self.owner_id = owner_id
        self.stop_tokens = stop_tokens
        self.revoked_threads: set[int] = set()


class _ExecutionEvent:
    def __init__(
        self,
        event: str,
        body: dict[str, object],
        channel,
        stop_token: object | None,
        publication: _StopPublication | None = None,
    ):
        self.event = event
        self.body = body
        self.notifications = [(event, body)]
        self.channel = channel
        self.stop_token = stop_token
        self.publication = publication
        self.completed = False
        self.error: Exception | None = None
        self.is_reentrant = False
        self.before_publish: Callable[[], None] | None = None
        self.on_completed: Callable[[Exception | None], None] | None = None


class _StopCoordinator:
    """Own stop generations and their thread-suspension state."""

    def __init__(self):
        self.stopped_by: Thread | None = None
        self.active_publication: _StopPublication | None = None
        self.global_publication: _StopPublication | None = None
        self.thread_publications: dict[int, _StopPublication] = {}
        self.threads_allowed_to_run: set[int] = set()
        self.temporary_permissions: dict[object, _TemporaryPermission] = {}
        self.manual_permissions: set[int] = set()
        self.pending_cleanup: dict[Thread, object] = {}
        self.pending_resumes: dict[Thread, set[object]] = {}
        self.pending_releases: dict[Thread, set[object]] = {}
        self.global_release_barriers: dict[object, frozenset[int]] = {}
        self._release_barrier_threads: dict[object, tuple[Thread, ...]] = {}
        self.running_work: dict[Thread, _SuspendedThreadWork] = {}
        self.evaluation_scopes: dict[Thread, list[_EvaluationStopScope]] = {}

    def active_evaluation_scope_locked(
        self, thread: Thread
    ) -> _EvaluationStopScope | None:
        scopes = self.evaluation_scopes.get(thread)
        return scopes[-1] if scopes else None

    def push_evaluation_scope_locked(
        self, thread: Thread, scope: _EvaluationStopScope
    ) -> None:
        self.evaluation_scopes.setdefault(thread, []).append(scope)
        self.pending_cleanup.pop(thread, None)
        self._refresh_publication_locked()

    def pop_evaluation_scope_locked(
        self, thread: Thread, scope: _EvaluationStopScope
    ) -> bool:
        scopes = self.evaluation_scopes.get(thread)
        if not scopes or scopes[-1] is not scope:
            return False
        scopes.pop()
        if not scopes:
            del self.evaluation_scopes[thread]
        self._refresh_publication_locked()
        return True

    def preserved_eval_frames_locked(self, thread: Thread) -> tuple[StackFrame, ...]:
        scopes = self.evaluation_scopes.get(thread)
        if not scopes:
            return ()
        frames: list[StackFrame] = []
        seen: set[int] = set()
        for scope in scopes:
            for frame in scope.outer_frames:
                if frame.id not in seen:
                    seen.add(frame.id)
                    frames.append(frame)
        return tuple(frames)

    def inner_stop_threads_locked(self) -> list[Thread]:
        return [
            thread
            for thread, scopes in self.evaluation_scopes.items()
            if scopes
            and not scopes[-1].cancelled
            and scopes[-1].inner_publication is not None
        ]

    def has_running_evaluation_scope_locked(self) -> bool:
        return any(
            scopes[-1].inner_publication is None
            for scopes in self.evaluation_scopes.values()
            if scopes
        )

    def outer_publication_for_scope_locked(
        self, thread: Thread, scope: _EvaluationStopScope
    ) -> _StopPublication | None:
        scopes = self.evaluation_scopes.get(thread)
        if scopes:
            try:
                index = scopes.index(scope)
            except ValueError:
                index = -1
            if index > 0:
                return scopes[index - 1].inner_publication
        return self._base_thread_publication_locked(thread)

    def _base_thread_publication_locked(
        self, thread: Thread
    ) -> _StopPublication | None:
        publication = self.thread_publications.get(thread.id)
        if publication is None and thread.id not in self.threads_allowed_to_run:
            publication = self.global_publication
        return publication

    @property
    def active_token(self) -> object | None:
        publication = self.active_publication
        return None if publication is None else publication.token

    def begin_stop_locked(
        self, thread: Thread, channel, all_threads: bool = True, *,
        multi_threads_single_notification: bool = True,
    ) -> _StopPublication:
        scope = self.active_evaluation_scope_locked(thread)
        if scope is not None:
            publication = _StopPublication(
                object(),
                thread,
                channel,
                all_threads=False,
                multi_threads_single_notification=multi_threads_single_notification,
            )
            scope.inner_publication = publication
            scope.had_inner_stop = True
            if scope.work.lease is not None:
                self.temporary_permissions.pop(scope.work.lease, None)
                scope.work.lease = None
            self.stopped_by = thread
            self.active_publication = publication
            self.pending_cleanup[thread] = publication.token
            return publication
        publication = _StopPublication(
            object(), thread, channel, all_threads,
            multi_threads_single_notification=multi_threads_single_notification,
        )
        if all_threads:
            self.global_publication = publication
            self.thread_publications.clear()
            self.threads_allowed_to_run.clear()
            self.temporary_permissions.clear()
            self.manual_permissions.clear()
        else:
            self.thread_publications[thread.id] = publication
            self.threads_allowed_to_run.discard(thread.id)
            self.revoke_temporary_permissions_locked(thread.id)
        self.stopped_by = thread
        self.active_publication = publication
        self.pending_cleanup[thread] = publication.token
        return publication

    def end_stop_locked(
        self, expected_stop_token: object | None, *, release_all: bool = False
    ) -> _StopPublication | None:
        publication = self.active_publication
        if publication is None:
            if release_all:
                for scopes in self.evaluation_scopes.values():
                    for scope in scopes:
                        scope.cancelled = True
                        scope.inner_publication = None
            self.temporary_permissions.clear()
            self.manual_permissions.clear()
            return None
        if (
            expected_stop_token is not _ANY_STOP
            and publication.token is not expected_stop_token
        ):
            return None

        for scopes in self.evaluation_scopes.values():
            for scope in scopes:
                scope.cancelled = True
                scope.inner_publication = None
        self.active_publication = None
        self.global_publication = None
        self.thread_publications.clear()
        self.stopped_by = None
        self.threads_allowed_to_run.clear()
        self.temporary_permissions.clear()
        self.manual_permissions.clear()
        return publication

    def resume_inner_stop_locked(self, thread: Thread) -> _StopPublication | None:
        scope = self.active_evaluation_scope_locked(thread)
        if scope is None or scope.inner_publication is None:
            return None
        publication = scope.inner_publication
        scope.inner_publication = None
        self.revoke_temporary_permissions_locked(thread.id)
        self._refresh_publication_locked()
        return publication

    def resume_thread_locked(
        self, thread: Thread, *, has_unregistered_peers: bool = False
    ) -> _StopPublication | None:
        inner = self.resume_inner_stop_locked(thread)
        if inner is not None:
            return inner
        continues_all = self.all_threads_continued_after_locked(
            thread, has_unregistered_peers=has_unregistered_peers
        )
        publication = self.thread_publications.pop(thread.id, self.global_publication)
        if self.global_publication is not None:
            self.threads_allowed_to_run.add(thread.id)
            if continues_all:
                self.global_publication = None
                self.threads_allowed_to_run.clear()
        self.revoke_temporary_permissions_locked(thread.id)
        self._refresh_publication_locked()
        return publication

    def _refresh_publication_locked(self):
        inner_publication = None
        for scopes in self.evaluation_scopes.values():
            if scopes and scopes[-1].inner_publication is not None:
                inner_publication = scopes[-1].inner_publication
        if inner_publication is not None:
            self.active_publication = inner_publication
        else:
            self.active_publication = next(
                reversed(self.thread_publications.values()), self.global_publication
            )
        self.stopped_by = (
            None if self.active_publication is None else self.active_publication.thread
        )
        if self.active_publication is None and not self.evaluation_scopes:
            self.threads_allowed_to_run.clear()
            self.temporary_permissions.clear()
            self.manual_permissions.clear()

    def add_release_barrier_locked(
        self,
        token: object,
        *,
        threads: Iterable[Thread] = (),
        global_excluded: frozenset[int] | None = None,
    ) -> None:
        if global_excluded is not None:
            self.global_release_barriers[token] = global_excluded
        thread_tuple = tuple(threads)
        if thread_tuple:
            self._release_barrier_threads[token] = thread_tuple
            for thread in thread_tuple:
                self.pending_releases.setdefault(thread, set()).add(token)

    def remove_release_barrier_locked(self, token: object) -> bool:
        removed = self.global_release_barriers.pop(token, None) is not None
        threads = self._release_barrier_threads.pop(token, None)
        if threads is not None:
            for thread in threads:
                tokens = self.pending_releases.get(thread)
                if tokens is not None:
                    tokens.discard(token)
                    if not tokens:
                        del self.pending_releases[thread]
            removed = True
        return removed

    def has_release_barrier_locked(self, thread: Thread) -> bool:
        if thread in self.pending_releases:
            return True
        if self.global_release_barriers:
            thread_id = thread.id
            return any(
                thread_id not in excluded
                for excluded in self.global_release_barriers.values()
            )
        return False

    def has_release_barrier_token_locked(self, token: object) -> bool:
        return (
            token in self.global_release_barriers
            or token in self._release_barrier_threads
        )

    def has_any_release_barrier_locked(self) -> bool:
        return bool(self.pending_releases or self.global_release_barriers)

    def has_pending_wait(self) -> bool:
        return bool(
            self.pending_resumes
            or self.pending_releases
            or self.global_release_barriers
        )

    def should_suspend_locked(self, thread: Thread, *, temporary=True) -> bool:
        return self.thread_publication_locked(thread) is not None and (
            not temporary or not self.temporarily_allowed_locked(thread)
        )

    def should_wait_locked(self, thread: Thread) -> bool:
        # A committed resume stays parked until its response, event refresh,
        # and continued notification have completed.
        return (
            thread in self.pending_resumes
            or self.has_release_barrier_locked(thread)
            or self.should_suspend_locked(thread)
        )

    def _lease_allows_thread_locked(
        self, permission: _TemporaryPermission, thread: Thread
    ) -> bool:
        if (
            thread.id == permission.owner_id
            or thread.id in permission.revoked_threads
        ):
            return False
        token = self.thread_stop_token_locked(thread)
        return token is not None and token in permission.stop_tokens

    def has_temporary_global_permission_locked(self) -> bool:
        publication = self.global_publication
        if publication is None:
            return False
        token = publication.token
        return any(
            token in permission.stop_tokens
            for permission in self.temporary_permissions.values()
        )

    def allowed_threads_locked(self) -> set[int]:
        allowed = self.threads_allowed_to_run | self.manual_permissions
        if self.temporary_permissions:
            for thread in Thread.enumerate():
                if thread not in self.running_work and any(
                    self._lease_allows_thread_locked(permission, thread)
                    for permission in self.temporary_permissions.values()
                ):
                    allowed.add(thread.id)
        return allowed

    def temporarily_allowed_locked(self, thread: Thread) -> bool:
        return thread.id in self.manual_permissions or (
            bool(self.temporary_permissions)
            and thread not in self.running_work
            and any(
                self._lease_allows_thread_locked(permission, thread)
                for permission in self.temporary_permissions.values()
            )
        )

    def revoke_temporary_permissions_locked(self, thread_id: int):
        self.manual_permissions.discard(thread_id)
        for token, permission in tuple(self.temporary_permissions.items()):
            if permission.owner_id == thread_id:
                del self.temporary_permissions[token]
            else:
                permission.revoked_threads.add(thread_id)

    def all_threads_stopped_locked(self) -> bool:
        return (
            self.global_publication is not None
            and not self.allowed_threads_locked()
            and not self.has_temporary_global_permission_locked()
            and not self.has_running_evaluation_scope_locked()
        )

    def all_threads_continued_after_locked(
        self, thread: Thread | None, *, has_unregistered_peers: bool = False
    ) -> bool:
        if thread is None:
            return True
        suspended = set(self.thread_publications)
        for scoped_thread, scopes in self.evaluation_scopes.items():
            if scopes and scopes[-1].inner_publication is not None:
                suspended.add(scoped_thread.id)
        if self.global_publication is not None:
            if has_unregistered_peers:
                return False
            suspended.update(t.id for t in Thread.enumerate())
            suspended.add(self.global_publication.thread.id)
            suspended.difference_update(self.threads_allowed_to_run)
            for scoped_thread, scopes in self.evaluation_scopes.items():
                if scopes and scopes[-1].inner_publication is None:
                    suspended.discard(scoped_thread.id)
        return not (suspended - {thread.id})

    def thread_publication_locked(self, thread: Thread) -> _StopPublication | None:
        scope = self.active_evaluation_scope_locked(thread)
        if scope is not None:
            return scope.inner_publication
        return self._base_thread_publication_locked(thread)

    def thread_stop_token_locked(self, thread: Thread) -> object | None:
        publication = self.thread_publication_locked(thread)
        return None if publication is None else publication.token

    def stop_tokens_locked(self) -> frozenset[object]:
        tokens = {publication.token for publication in self.thread_publications.values()}
        if self.global_publication is not None:
            tokens.add(self.global_publication.token)
        for scopes in self.evaluation_scopes.values():
            if scopes and scopes[-1].inner_publication is not None:
                tokens.add(scopes[-1].inner_publication.token)
        return frozenset(tokens)

    def forget_thread_locked(
        self, thread: Thread, *, has_unregistered_peers: bool = False
    ):
        self.pending_cleanup.pop(thread, None)
        self.pending_resumes.pop(thread, None)
        self.pending_releases.pop(thread, None)
        self.evaluation_scopes.pop(thread, None)
        self.thread_publications.pop(thread.id, None)
        self.threads_allowed_to_run.discard(thread.id)
        self.revoke_temporary_permissions_locked(thread.id)
        publication = self.global_publication
        if publication is not None:
            remaining = [
                t for t in Thread.enumerate() if t.id not in self.threads_allowed_to_run
            ]
            if not remaining and not has_unregistered_peers:
                self.global_publication = None
                self.threads_allowed_to_run.clear()
            elif remaining and publication.thread is thread:
                self.global_publication = _StopPublication(
                    publication.token, remaining[0], publication.channel,
                    all_threads=publication.all_threads,
                    multi_threads_single_notification=publication.multi_threads_single_notification,
                    notified_threads=publication.notified_threads - {thread.id},
                )
                self.global_publication.published = publication.published
        self._refresh_publication_locked()

    def pending_cleanup_token_locked(self, thread: Thread) -> object | None:
        return self.pending_cleanup.get(thread)

    def complete_cleanup_locked(self, thread: Thread, token: object | None) -> bool:
        if token is None or self.pending_cleanup.get(thread) is not token:
            return False
        del self.pending_cleanup[thread]
        return True

    def rollback_failed_stop_locked(
        self, publication: _StopPublication
    ) -> tuple[bool, bool]:
        active = self.active_publication
        owns_active_stop = (
            active is not None
            and active.token is publication.token
            and active.channel is publication.channel
        )
        scope = self.active_evaluation_scope_locked(publication.thread)
        if scope is not None and scope.inner_publication is publication:
            scope.inner_publication = None
        else:
            global_stop = self.global_publication
            if (
                global_stop is not None
                and global_stop.token is publication.token
                and global_stop.channel is publication.channel
            ):
                self.global_publication = None
                self.threads_allowed_to_run.clear()
                if not self.thread_publications:
                    self.temporary_permissions.clear()
                    self.manual_permissions.clear()
            elif self.thread_publications.get(publication.thread.id) is publication:
                del self.thread_publications[publication.thread.id]
                if self.global_publication is not None:
                    self.threads_allowed_to_run.add(publication.thread.id)
        self._refresh_publication_locked()

        owns_cleanup = self.complete_cleanup_locked(
            publication.thread, publication.token
        )
        return owns_active_stop, owns_cleanup

    def reset_locked(self):
        self.stopped_by = None
        self.active_publication = None
        self.global_publication = None
        self.thread_publications.clear()
        self.threads_allowed_to_run.clear()
        self.temporary_permissions.clear()
        self.manual_permissions.clear()
        self.pending_cleanup.clear()
        self.pending_resumes.clear()
        self.pending_releases.clear()
        self.global_release_barriers.clear()
        self.evaluation_scopes.clear()
        self._release_barrier_threads.clear()
        self.running_work.clear()


class _ExecutionEventPublisher:
    """Serialize execution events without publishing while holding `_cvar`."""

    def __init__(self, on_stop_failed):
        self._on_stop_failed = on_stop_failed
        self._events: deque[_ExecutionEvent] = deque()
        self._publishing = False
        self._publisher_ident: int | None = None
        self.current_stop_publication: _StopPublication | None = None

    def enqueue_locked(
        self,
        event: str,
        body: dict[str, object],
        channel,
        stop_token: object | None,
        publication: _StopPublication | None = None,
    ) -> _ExecutionEvent:
        queued = _ExecutionEvent(
            event,
            body,
            channel,
            stop_token,
            publication,
        )
        self._events.append(queued)
        return queued

    def discard_stop_locked(self, token: object) -> list[_ExecutionEvent]:
        retained: deque[_ExecutionEvent] = deque()
        discarded = []
        for event in self._events:
            if event.stop_token is token:
                discarded.append(event)
            else:
                retained.append(event)
        self._events = retained
        return discarded

    def reset_locked(self):
        self._events.clear()
        self._publishing = False
        self._publisher_ident = None
        self.current_stop_publication = None

    def is_current_thread_publisher_locked(self) -> bool:
        return self._publisher_ident == threading.get_ident()

    def publish(self, target: _ExecutionEvent | None):
        """Publish through the ordered queue.

        Reentrant producers cannot wait for their own queued event without
        deadlocking the active publisher. Their events complete asynchronously;
        failures are logged against that event and still trigger stop rollback.
        """
        if target is None:
            return

        current_ident = threading.get_ident()
        should_drain = False
        with _cvar:
            if target.completed:
                error = target.error
            elif not self._publishing:
                self._publishing = True
                self._publisher_ident = current_ident
                should_drain = True
                error = None
            elif self._publisher_ident == current_ident:
                # Reentrant transitions are already queued behind the event being
                # written. Waiting here would deadlock the active publisher.
                target.is_reentrant = True
                return
            else:
                while not target.completed:
                    if not self._publishing:
                        self._publishing = True
                        self._publisher_ident = current_ident
                        should_drain = True
                        break
                    _cvar.wait()
                error = target.error

        if should_drain:
            self._drain(current_ident)
            with _cvar:
                error = target.error

        if error is not None:
            raise error

    def _drain(self, publisher_ident: int):
        try:
            while True:
                with _cvar:
                    if not self._events:
                        self._publishing = False
                        self._publisher_ident = None
                        _cvar.notify_all()
                        return
                    event = self._events.popleft()
                    publication = event.publication
                    if publication is not None:
                        self.current_stop_publication = publication

                error: Exception | None = None
                publishing_event = False
                try:
                    if event.before_publish is not None:
                        event.before_publish()
                    for name, body in event.notifications:
                        if name == "stopped":
                            log.info("Sending 'stopped' event: {0}", body)
                        publishing_event = True
                        event.channel.send_event(name, body)
                except NoMoreMessages as exc:
                    if (
                        event.event == "stopped"
                        or not publishing_event
                        or exc.stream is not event.channel.stream
                    ):
                        error = exc
                except Exception as exc:
                    error = exc
                    if event.is_reentrant:
                        log.error(
                            f"Reentrant execution event {event.event!r} failed "
                            f"asynchronously: {exc!r}"
                        )
                    else:
                        log.error(
                            f"Failed to publish execution event "
                            f"{event.event!r}: {exc!r}"
                        )

                try:
                    if error is not None and publication is not None:
                        self._on_stop_failed(publication, error)
                except Exception as exc:
                    log.error(
                        f"Failed to roll back stop generation after publication "
                        f"error: {exc!r}"
                    )
                finally:
                    self._complete(event, error)
        finally:
            with _cvar:
                if self._publisher_ident == publisher_ident:
                    self._publishing = False
                    self._publisher_ident = None
                    _cvar.notify_all()

    def _complete(self, event: _ExecutionEvent, error: Exception | None):
        try:
            if event.on_completed is not None:
                event.on_completed(error)
        except Exception as exc:
            log.error(f"Failed to complete execution event {event.event!r}: {exc!r}")
            if error is None:
                error = exc
        finally:
            with _cvar:
                if event.publication is not None and error is None:
                    event.publication.published = True
                if self.current_stop_publication is event.publication:
                    self.current_stop_publication = None
                event.error = error
                event.completed = True
                _cvar.notify_all()


class _ThreadReaper(RealThread):
    is_debugpy_thread = True

    def __init__(self, tracer):
        super().__init__(name="debugpy thread housekeeping", daemon=True)
        self.tracer = tracer
        self.condition = RealCondition()
        self.stopped = False
        self._wake_requested = False

    def _bootstrap(self):
        # Before registration, monitoring sees an ordinary foreign thread.
        # Keep suppression through threading's teardown as well.
        self.tracer._engine.suspend_current_thread_tracing()
        super()._bootstrap()

    def stop(self):
        with self.condition:
            self.stopped = True
            self.condition.notify_all()

    def wake(self):
        with self.condition:
            self._wake_requested = True
            self.condition.notify_all()

    def run(self):
        try:
            while True:
                with self.condition:
                    self.condition.wait_for(
                        lambda: self.stopped or self._wake_requested, timeout=0.5
                    )
                    if self.stopped:
                        return
                    self._wake_requested = False
                if self.tracer.sys.is_finalizing():
                    return
                self.tracer._engine.retry_main_thread_interrupt()
                self.tracer.prune_threads()
        except Exception:
            log.exception("Thread registry housekeeping failed.")
            raise


class _LowHeadroomStopWorker(RealThread):
    """Handles one low-headroom tracing callback on a fresh Python stack."""

    is_debugpy_thread = True

    def __init__(self, tracer, item):
        super().__init__(name="debugpy low-headroom stop worker", daemon=True)
        self.tracer = tracer
        self._item = item

    def _bootstrap(self):
        self.tracer._engine.suspend_current_thread_tracing()
        super()._bootstrap()

    def run(self):
        item = self._item
        self._item = None
        done_lock = item[-1]
        try:
            op = item[0]
            if op == "exception":
                _, tid, frame, exc, origin, code, event_tb, _ = item
                self.tracer._exception_handler._handle_offloaded_exception(
                    tid, frame, exc, origin, code, event_tb
                )
            elif op == "py_unwind":
                _, tid, frame, exc, code, _ = item
                self.tracer._exception_handler._handle_offloaded_py_unwind(
                    tid, frame, exc, code
                )
        except Exception:
            log.exception("Low-headroom stop handling failed.")
        finally:
            item = None
            try:
                done_lock.release()
            except RuntimeError:
                pass


class _LowHeadroomStopDispatcher(RealThread):
    """Receives zero-headroom stop requests via C-only SimpleQueue.put()."""

    is_debugpy_thread = True

    def __init__(self, tracer):
        super().__init__(name="debugpy low-headroom stop dispatcher", daemon=True)
        self.tracer = tracer
        self.queue = RealSimpleQueue()
        self.stopped = False

    def _bootstrap(self):
        self.tracer._engine.suspend_current_thread_tracing()
        super()._bootstrap()

    def stop(self):
        self.stopped = True
        self.queue.put(None)

    def _release_queued_items(self):
        while True:
            try:
                pending = self.queue.get_nowait()
            except QueueEmpty:
                return
            if pending is not None:
                try:
                    pending[-1].release()
                except RuntimeError:
                    pass

    def run(self):
        try:
            while True:
                item = self.queue.get()
                if item is None or self.stopped or self.tracer.sys.is_finalizing():
                    if item is not None:
                        try:
                            item[-1].release()
                        except RuntimeError:
                            pass
                    self._release_queued_items()
                    return
                try:
                    worker = _LowHeadroomStopWorker(self.tracer, item)
                    worker.start()
                except BaseException:
                    try:
                        item[-1].release()
                    except RuntimeError:
                        pass
                    log.exception("Failed to start low-headroom stop worker.")
        except Exception:
            self._release_queued_items()
            log.exception("Low-headroom stop dispatcher failed.")
            raise


_EMPTY_ENTRY_SKIP: dict[int, ReferenceType[CodeType]] = {}


class Tracer:
    """
    Singleton that manages tracing callbacks for this process.
    """

    _pause_requested: bool

    _breakpoint_requested: bool
    """True if debugpy.breakpoint() has been requested but not yet realized."""

    def __init__(self):
        self.log = log

        self._stop_coordinator = _StopCoordinator()
        self._execution_event_publisher = _ExecutionEventPublisher(
            self._rollback_failed_stop
        )
        self._pending_thread_work: dict[Thread, deque[_SuspendedThreadWork]] = {}
        self._running_thread_work = self._stop_coordinator.running_work
        self._suspended_thread_tokens: dict[Thread, object] = {}
        self._waiting_threads: dict[Thread, int] = {}
        self._pending_retired: dict[Thread, list[object]] = {}
        self._gui_session: GuiSession | None = None
        self._gui_dispatch = threading.local()

        # Exception handling is delegated to ExceptionHandler
        self._exception_handler = ExceptionHandler(self, log)

        # Stepping logic is delegated to StepManager
        self._step_manager = StepManager(self, log)
        self._data_breakpoints = DataBreakpoints(
            on_index_changed=self._sync_active_skip_codes
        )
        self._debugger_properties = DEFAULT_DEBUGGER_PROPERTIES
        self._trace_paths: dict[str, str] = {}
        self._code_info_cache: dict[
            int, tuple[ReferenceType[CodeType], _CodeTracingInfo]
        ] = {}
        skip_codes: dict[int, ReferenceType[CodeType]] = {}
        self._skip_lock = threading.RLock()
        self._entry_skip: tuple[
            dict[int, tuple[ReferenceType[CodeType], _CodeTracingInfo]],
            object,
            dict[int, ReferenceType[CodeType]],
        ] = (self._code_info_cache, self._data_breakpoints._index, skip_codes)
        self._prev_entry_skip_codes: dict[int, ReferenceType[CodeType]] = {}
        self._active_skip_codes: dict[int, ReferenceType[CodeType]] = skip_codes
        self._breakpoint_path_token = object()
        # New execution demand can matter even if a refresh never saw the old demand end.
        self._event_rearm_token = object()
        self._event_refresh_token = object()
        self._stop_all_threads_on_suspend: bool | None = None

        self._pause_requested = False
        self._breakpoint_requested = False
        self._started = False
        self._thread_reaper: _ThreadReaper | None = None
        self._low_headroom_dispatcher: _LowHeadroomStopDispatcher | None = None
        self._inspection_timers: _InspectionTimerScheduler | None = None
        self._stop_on_entry_realized = False
        self._console_script_entry: tuple[int, str] | None = None
        self._server_api = None
        self._logged_breakpoint_locations: set[tuple[Source, int]] = set()
        self._logged_code_to_debug_lines: dict[str, set[int]] = {}

        # sys.monitoring callbacks may be invoked during finalization, in which case
        # they need access to these identifiers to detect that and abort early. However,
        # module globals are removed during finalization, so we need to preload these
        # into member variables to ensure they are still accessible.
        self.sys = sys
        use_settrace = os.environ.get("DEBUGPY_USE_SETTRACE", "").strip() == "1"
        if pycompat.MONITORING_AVAILABLE and not use_settrace:
            from .monitoring_engine import MonitoringEngine

            self._engine = MonitoringEngine(self)
        else:
            from .settrace_engine import SettraceEngine

            self._engine = SettraceEngine(self)
        self.DISABLE = self._engine.disable_value

    @property
    def debugger_properties(self) -> DebuggerProperties:
        return self._debugger_properties

    @property
    def stop_all_threads_on_suspend(self) -> bool:
        explicit = self._stop_all_threads_on_suspend
        return (
            self._debugger_properties.multi_threads_single_notification
            if explicit is None
            else explicit
        )

    @stop_all_threads_on_suspend.setter
    def stop_all_threads_on_suspend(self, value: bool | None) -> None:
        self._stop_all_threads_on_suspend = value

    def _set_debugger_properties_locked(self, properties: DebuggerProperties) -> bool:
        previous = self._debugger_properties
        self._debugger_properties = properties
        changed = previous.trace_patterns != properties.trace_patterns
        if changed:
            self._trace_paths.clear()
            self._breakpoint_path_token = object()
            self._invalidate_code_info()
        return changed

    def configure_debugger_properties(self, properties: DebuggerProperties) -> None:
        with changing_breakpoint_bindings(
            needs_lines=properties.trace_patterns
            != self._debugger_properties.trace_patterns
            and bool(Breakpoint._all),
        ):
            changed = self._set_debugger_properties_locked(properties)
        if changed:
            self._engine.on_trace_patterns_changed()

    def _trace_path(self, filename: str) -> str:
        if not os.path.isabs(filename):
            return Source(filename).path
        path = self._trace_paths.get(filename)
        if path is None:
            path = Source(filename).path
            self._trace_paths.setdefault(filename, path)
        return path

    def is_trace_excluded(self, filename: str) -> bool:
        properties = self._debugger_properties
        return properties.has_trace_patterns and properties.excludes_path(
            self._trace_path(filename)
        )

    def _sync_active_skip_codes(self) -> None:
        with self._skip_lock:
            engine = getattr(self, "_engine", None)
            stop_entry = engine is not None and engine.uses_stop_entry_lines()
            cache = self._code_info_cache
            data_index = self._data_breakpoints._index
            entry = self._entry_skip
            if entry[0] is not cache or entry[1] is not data_index:
                skip_codes: dict[int, ReferenceType[CodeType]] = {}
                self._entry_skip = (cache, data_index, skip_codes)
                self._prev_entry_skip_codes = {}
            else:
                skip_codes = entry[2]
            self._active_skip_codes = _EMPTY_ENTRY_SKIP if stop_entry else skip_codes

    def _invalidate_code_info(self) -> None:
        # A concurrent cache miss can only publish into the old dictionary.
        cache: dict[int, tuple[ReferenceType[CodeType], _CodeTracingInfo]] = {}
        self._code_info_cache = cache
        self._sync_active_skip_codes()

    @staticmethod
    def _is_stable_code_filename(filename: str) -> bool:
        return os.path.isabs(filename) or filename in ("<string>", "<stdin>")

    def _code_tracing_info(self, code: CodeType) -> _CodeTracingInfo:
        cache = self._code_info_cache
        key = id(code)
        cached = cache.get(key)
        if cached is not None and cached[0]() is code:
            return cached[1]

        filename = code.co_filename
        properties = self._debugger_properties
        source = (
            Source(filename)
            if Breakpoint._all or properties.has_trace_patterns
            else None
        )
        stable_filename = self._is_stable_code_filename(filename)
        internal = is_internal_python_filename(filename, unresolved_is_internal=False)
        volatile_breakpoint_path = (
            source is not None
            and not source.has_fixed_breakpoint_path(internal=internal)
        )
        # Internal code is never armed for breakpoints. Debugger threads run it
        # while holding locks such as the log lock; taking _cvar here would
        # invert the order used by traced threads that log under _cvar.
        excluded = source is not None and properties.excludes_path(source.path)
        line_breakpoints = (
            not internal
            and source is not None
            and Breakpoint.has_breakpoints_in_code(source, code)
        )
        function_breakpoints = (
            tuple(FunctionBreakpoint.for_name(code.co_name))
            if FunctionBreakpoint._all and not internal
            else ()
        )
        is_stable = stable_filename and not volatile_breakpoint_path
        skip_entry = is_stable and (
            internal or excluded or (not line_breakpoints and not function_breakpoints)
        )
        info = _CodeTracingInfo(
            source,
            internal,
            excluded,
            line_breakpoints,
            function_breakpoints,
            is_stable,
            volatile_breakpoint_path,
            skip_entry,
        )
        # Relative paths depend on cwd; synthetic sources can be registered
        # after their code was compiled. Never freeze those classifications.
        if info.stable_filename:
            if len(cache) >= 8192:
                cache.clear()
            cache[key] = (ref(code), info)
        return info

    def _entry_requested(self) -> bool:
        if self._stop_on_entry_realized:
            return False
        api = self._server_api
        if api is None:
            from debugpy.server import api

            self._server_api = api
        return bool(api._config.get("stopOnEntry"))

    @contextmanager
    def console_script_entry(self, module: str) -> Iterator[None]:
        previous = self._console_script_entry
        self._console_script_entry = (get_ident(), module)
        try:
            yield
        finally:
            self._console_script_entry = previous

    def _matches_console_script_entry(self, thread: Thread, frame: FrameType) -> bool:
        target = self._console_script_entry
        if target is None or thread.python_thread.ident != target[0]:
            return False
        if frame.f_globals.get("__name__") == target[1]:
            return True
        # A preloaded entry module can re-export a callable from another module.
        caller = frame.f_back
        return caller is not None and caller.f_code is invoke_console_script.__code__

    def _is_entry_frame(
        self, thread: Thread, frame: FrameType, *, exclude_stdlib: bool = True
    ) -> bool:
        if is_internal_python_frame(frame):
            return False
        if self._console_script_entry is not None:
            return self._matches_console_script_entry(thread, frame)
        return frame.f_globals.get("__name__") == "__main__" and (
            not exclude_stdlib or not is_stdlib_frame(frame)
        )

    def _has_active_stop(self) -> bool:
        return bool(
            self._stopped_by is not None
            or self._stop_coordinator.pending_resumes
        )

    def _has_suspension_line_work(self) -> bool:
        return bool(
            self._pause_requested
            or self._breakpoint_requested
            or self._has_active_stop()
        )

    def _has_control_line_work(self) -> bool:
        return self._has_suspension_line_work() or self._entry_requested()

    def _trace_control_line(self, python_frame: FrameType) -> None:
        thread = self._this_thread()
        if thread is None or not thread.is_traced:
            return
        with _cvar:
            should_wait = self._stop_coordinator.should_wait_locked(thread)
        if should_wait:
            self._suspend_this_thread(python_frame)
        with _cvar:
            pause = (
                self._pause_requested
                and not is_internal_python_frame(python_frame)
                and not is_stdlib_frame(python_frame)
            )
            if pause:
                self._pause_requested = False
            breakpoint = (
                self._breakpoint_requested
                and not is_internal_python_frame(python_frame)
                and not is_stdlib_frame(python_frame)
            )
            if breakpoint:
                self._breakpoint_requested = False
        if pause or breakpoint:
            token = self._begin_stop(
                thread, "pause" if pause else "breakpoint", python_frame=python_frame,
                all_threads=True if pause else None, allow_excluded=True,
            )
            self._suspend_this_thread(python_frame, token)

    @property
    def _stopped_by(self) -> Thread | None:
        return self._stop_coordinator.stopped_by

    @property
    def _active_stop_token(self) -> object | None:
        return self._stop_coordinator.active_token

    @property
    def _stop_publication(self) -> _StopPublication | None:
        return self._execution_event_publisher.current_stop_publication

    @property
    def _threads_allowed_to_run_while_stopped(self) -> set[int]:
        return self._stop_coordinator.allowed_threads_locked()

    def is_thread_suspended(self, thread: Thread) -> bool:
        with _cvar:
            return (
                thread.current_frame is not None
                and thread not in self._stop_coordinator.pending_resumes
                and self._stop_coordinator.should_suspend_locked(thread)
            )

    def _execution_thread(self, thread_id: int) -> Thread:
        thread = Thread.get(thread_id)
        if thread is None:
            raise ExecutionError(
                f'Unknown thread with "threadId":{thread_id}', invalid=True
            )
        return thread

    def validate_thread_id(self, thread_id: int) -> None:
        """Check identity before handlers parse operation-specific arguments."""
        self._execution_thread(thread_id)

    def resume_thread(
        self, thread_id: int, *, before_resume: Callable[[bool], None]
    ) -> None:
        self.resume(self._execution_thread(thread_id), before_resume=before_resume)

    def step(
        self,
        thread_id: int,
        kind: Literal["in", "out", "over"],
        *,
        target_id: int | None = None,
        granularity: str = "line",
        single_thread: bool | None = None,
        before_resume: Callable[[], None],
    ) -> None:
        thread = self._execution_thread(thread_id)
        target = origin = None
        if kind == "in" and target_id is not None:
            target, origin = self._step_manager.resolve_step_in_target(thread, target_id)
        elif not self.is_thread_suspended(thread):
            raise ExecutionError("Thread is not suspended")

        before_resume()
        if kind == "in":
            self.step_in(
                thread, target=target, origin=origin, granularity=granularity,
                single_thread=single_thread,
            )
        elif kind == "out":
            self.step_out(thread, granularity=granularity, single_thread=single_thread)
        else:
            self.step_over(thread, granularity=granularity, single_thread=single_thread)

    def step_in_targets(self, frame_id: int) -> tuple[StepInTargetInfo, ...]:
        return self._step_manager.step_in_targets(frame_id)

    def goto_location(
        self,
        thread_id: int,
        source: Source,
        line: int,
        finished: Callable[[Exception | None], None],
    ) -> None:
        thread = self._execution_thread(thread_id)
        frame = thread.current_frame
        if frame is None:
            raise ExecutionError("Thread is not suspended")
        if Source(frame.f_code.co_filename) != source:
            raise ExecutionError(
                f"{source} is not in the same code block as the current frame",
                silent=True,
            )
        self.goto(thread, source, line, finished)

    def breakpoint_exclusion_reason(self, source: Source) -> str | None:
        return self._engine.breakpoint_exclusion_reason(source.path)

    def exception_breakpoint_diagnostic(
        self,
        break_mode: ExceptionBreakMode,
        exception_names: Iterable[str] | None,
    ) -> str | None:
        return self._engine.exception_breakpoint_diagnostic(
            break_mode, exception_names
        )

    def source_changed(self, codes: Iterable[CodeType]) -> None:
        self._engine.on_source_changed(codes)

    def source_mappings_changed(self) -> None:
        self._engine.on_breakpoints_changed()

    def inspection_stop_tokens(
        self, frame: StackFrame,
    ) -> tuple[object | None, frozenset[object]]:
        with _cvar:
            thread = frame.thread
            coordinator = self._stop_coordinator
            token = coordinator.thread_stop_token_locked(thread)
            if (
                token is None
                or StackFrame.get(frame.id) is not frame
                or frame._live_snapshot
                or self._suspended_thread_tokens.get(thread) is not token
                or thread in coordinator.pending_resumes
            ):
                return None, frozenset()
            return token, coordinator.stop_tokens_locked()

    def _ensure_inspection_timer_scheduler(self) -> _InspectionTimerScheduler:
        scheduler = self._inspection_timers
        if scheduler is not None and not scheduler.stopped:
            return scheduler
        candidate = _InspectionTimerScheduler(self)
        with _cvar:
            scheduler = self._inspection_timers
            if scheduler is not None and not scheduler.stopped:
                return scheduler
            self._inspection_timers = candidate
        # Starting a thread under _cvar can deadlock its startup callbacks.
        try:
            candidate.start()
        except BaseException:
            with _cvar:
                if self._inspection_timers is candidate:
                    self._inspection_timers = None
            raise
        return candidate

    def inspection_timer(
        self, timeout: float, callback: Callable[[], None]
    ) -> _ScheduledInspectionTimer:
        return _ScheduledInspectionTimer(
            self._ensure_inspection_timer_scheduler, timeout, callback
        )

    def _live_data_frame_locked(self, frame: StackFrame) -> tuple[FrameType, object]:
        python_frame = frame.python_frame
        token, _ = self.inspection_stop_tokens(frame)
        thread = frame.thread
        if (
            python_frame is None or token is None or not thread.is_traced
            or not self.is_thread_suspended(thread)
            or (thread.current_exception is not None and thread.current_exception.is_post_mortem)
        ):
            raise ValueError("A live, suspended Python frame is required.")
        active = thread.current_frame
        while active is not None and active is not python_frame:
            active = active.f_back
        if active is None:
            raise ValueError("A live, suspended Python frame is required.")
        info = self._code_tracing_info(python_frame.f_code)
        if info.internal or info.excluded:
            raise ValueError("This frame is excluded from tracing.")
        return python_frame, token

    @property
    def supports_data_breakpoints(self) -> bool:
        return self._engine.supports_data_breakpoints

    def discover_data_breakpoint(
        self,
        frame_id: int,
        name: str,
        *,
        scope: DataBreakpointScope | None = None,
    ) -> tuple[str, DataBreakpointScope]:
        with _cvar:
            frame = StackFrame.get(frame_id)
            if frame is None:
                raise ValueError("A live, suspended Python frame is required.")
            python_frame, token = self._live_data_frame_locked(frame)
            data_id = self._data_breakpoints.discover(
                python_frame,
                frame.id,
                frame.thread.id,
                token,
                name,
                scope=scope,
            )
            return data_id, self._data_breakpoints.target_kind(data_id)

    def _resolve_data_breakpoint_locked(self, discovery: Discovery) -> FrameType | None:
        frame = StackFrame.get(discovery.frame_id)
        if frame is None or frame.thread.id != discovery.thread_id:
            return None
        try:
            python_frame, token = self._live_data_frame_locked(frame)
        except ValueError:
            return None
        return python_frame if token is discovery.stop_token else None

    def replace_data_breakpoints(
        self, requests: Iterable[DataBreakpoint | str],
    ) -> list[dict[str, object]]:
        with _cvar:
            previous_globals = self._data_breakpoints.active_global_names()
            results, codes = self._data_breakpoints.replace(
                requests, self._resolve_data_breakpoint_locked,
            )
            globals_changed = (
                self._data_breakpoints.active_global_names() != previous_globals
            )
            if globals_changed:
                # Prevent in-flight PY_START/PY_RESUME callbacks from disabling
                # a code object against the pre-change global watch set.
                self._event_refresh_token = object()
        if codes or globals_changed:
            self._engine.on_data_breakpoints_changed(
                codes, globals_changed=globals_changed
            )
        return results

    def _retire_data_frame(self, frame: FrameType) -> None:
        if not self._data_breakpoints.tracks_frame(frame):
            return
        with _cvar:
            retired, expired = self._data_breakpoints.retire_frame(frame)
            adapter = self.adapter if expired else None
        if not retired:
            return
        self._engine.on_data_breakpoints_changed((frame.f_code,))
        if adapter is not None and adapter.channel is not None:
            for bp in expired:
                notify_breakpoint_changed(adapter.channel, {
                    "id": bp.id,
                    "verified": False,
                    "message": "The watched function call has ended.",
                })

    def forget_thread_locked(
        self, thread: Thread, *, has_unregistered_peers: bool = False
    ) -> tuple[list[object], tuple[CodeType, ...]]:
        self._stop_coordinator.forget_thread_locked(
            thread, has_unregistered_peers=has_unregistered_peers
        )
        self._waiting_threads.pop(thread, None)
        retired: list[object] = [self._step_manager.remove_step(thread)]
        pending_retired = self._pending_retired.pop(thread, None)
        if pending_retired:
            retired.extend(pending_retired)
        watch_targets = self._data_breakpoints.retire_thread(thread.id)
        retired.extend(watch_targets)
        retired.extend(self._clear_resumed_thread_locked(thread))
        _cvar.notify_all()
        return retired, tuple(target.frame.f_code for target in watch_targets)

    def has_active_evaluation_scope(self, thread: Thread) -> bool:
        with _cvar:
            return (
                self._stop_coordinator.active_evaluation_scope_locked(thread)
                is not None
            )

    def on_threads_retired(self, watch_codes: tuple[CodeType, ...]) -> None:
        with _cvar:
            stale = self._take_stale_thread_work_locked()
        self._finish_stale_thread_work(stale)
        if self._started:
            if watch_codes:
                self._engine.on_data_breakpoints_changed(watch_codes)
            self._engine.on_execution_state_changed()

    # Exception-related properties delegated to ExceptionHandler
    @property
    def exception_break_mode(self) -> ExceptionBreakMode:
        return self._exception_handler.exception_break_mode

    @exception_break_mode.setter
    def exception_break_mode(self, mode: ExceptionBreakMode):
        self._exception_handler.exception_break_mode = mode

    @property
    def break_on_raised_exceptions(self) -> bool:
        return self._exception_handler.break_on_raised_exceptions

    @break_on_raised_exceptions.setter
    def break_on_raised_exceptions(self, value: bool):
        self._exception_handler.break_on_raised_exceptions = value

    @property
    def break_on_uncaught_exceptions(self) -> bool:
        return self._exception_handler.break_on_uncaught_exceptions

    @break_on_uncaught_exceptions.setter
    def break_on_uncaught_exceptions(self, value: bool):
        self._exception_handler.break_on_uncaught_exceptions = value

    @property
    def break_on_user_uncaught_exceptions(self) -> bool:
        return self._exception_handler.break_on_user_uncaught_exceptions

    @break_on_user_uncaught_exceptions.setter
    def break_on_user_uncaught_exceptions(self, value: bool):
        self._exception_handler.break_on_user_uncaught_exceptions = value

    @property
    def max_exception_stack_frames(self) -> int | None:
        return self._exception_handler.max_exception_stack_frames

    @max_exception_stack_frames.setter
    def max_exception_stack_frames(self, value: int | None):
        self._exception_handler.max_exception_stack_frames = value

    @property
    def break_on_system_exit(self) -> SystemExitSelection | None:
        return self._exception_handler.break_on_system_exit

    @break_on_system_exit.setter
    def break_on_system_exit(self, value: SystemExitSelection | None):
        self._exception_handler.break_on_system_exit = value

    @property
    def _exception_break_mode(self) -> ExceptionBreakMode:
        return self._exception_handler._exception_break_mode

    @_exception_break_mode.setter
    def _exception_break_mode(self, mode: ExceptionBreakMode):
        self._exception_handler._exception_break_mode = mode

    @property
    def _exception_options(self) -> dict[str, ExceptionBreakMode]:
        return self._exception_handler._exception_options

    def configure_exception_breakpoints(
        self,
        modes: set[ExceptionBreakMode],
        options: dict[str, ExceptionBreakMode],
        *,
        raised_conditions: tuple[Condition, ...] = (),
    ) -> None:
        handler = self._exception_handler
        with _cvar:
            handler.break_on_raised_exceptions = ExceptionBreakMode.ALWAYS in modes
            handler.break_on_uncaught_exceptions = ExceptionBreakMode.UNHANDLED in modes
            handler.break_on_user_uncaught_exceptions = ExceptionBreakMode.USER_UNHANDLED in modes
            handler._exception_break_mode = next((mode for mode in (
                ExceptionBreakMode.ALWAYS, ExceptionBreakMode.UNHANDLED,
                ExceptionBreakMode.USER_UNHANDLED,
            ) if mode in modes), ExceptionBreakMode.NEVER)
            handler.set_exception_options(options)
            handler.raised_conditions = raised_conditions
        if self._started:
            self._engine.on_execution_state_changed()

    def reset_session_events(self) -> None:
        with _cvar:
            retired = self._data_breakpoints.clear()
            self._pause_requested = False
            self._breakpoint_requested = False
            self._stop_on_entry_realized = False
            for scopes in self._stop_coordinator.evaluation_scopes.values():
                for scope in scopes:
                    scope.cancelled = True
            self._invalidate_code_info()
        self.configure_exception_breakpoints(set(), {})
        self._exception_handler.clear_stopped_exceptions()
        retired.clear()

    # Stepping-related properties delegated to StepManager
    @property
    def stepping_resumes_all_threads(self) -> bool:
        return self._step_manager.stepping_resumes_all_threads

    @stepping_resumes_all_threads.setter
    def stepping_resumes_all_threads(self, value: bool):
        self._step_manager.stepping_resumes_all_threads = value

    @property
    def _steps(self) -> dict[Thread, Step]:
        """For backwards compatibility - prefer using _step_manager directly."""
        return self._step_manager._steps

    @property
    def adapter(self):
        return server.adapter()

    def start(self):
        """
        Register tracing callbacks.
        """

        if getattr(self, "_started", False):
            log.info("Tracing callbacks already registered.")
            self._engine.on_breakpoints_changed()
            self._start_thread_reaper()
            self._start_low_headroom_dispatcher()
            return

        # Initialize tracer-specific logging
        from debugpy.common import log as common_log

        if common_log.log_dir is not None:
            common_log.to_file(prefix="debugpy.tracer")

        log.info("Registering tracing callbacks...")

        # Delegate callback registration to the engine
        self._engine.install()

        # Install exception hooks via the handler
        self._exception_handler.install_excepthooks()

        # Set up sys.breakpointhook to call debugpy.breakpoint()
        self._old_sys_breakpointhook = sys.breakpointhook

        def debugpy_breakpointhook(*args, **kwargs):
            import debugpy

            debugpy.breakpoint()

        sys.breakpointhook = debugpy_breakpointhook

        log.info("Tracing callbacks registered.")
        self._started = True

        # Enable local events for code already on the stack that has breakpoints.
        # This is critical for attach mode where breakpoints may have been set before
        # the tracer was started, and PY_START won't fire for code already on stack.
        self._engine.on_breakpoints_changed()
        self._start_thread_reaper()
        self._start_low_headroom_dispatcher()

    def _start_thread_reaper(self):
        candidate = _ThreadReaper(self)
        with _cvar:
            if self._thread_reaper is not None:
                return
            self._thread_reaper = candidate
        # Starting a thread under _cvar can deadlock its startup callbacks.
        try:
            candidate.start()
        except BaseException:
            with _cvar:
                if self._thread_reaper is candidate:
                    self._thread_reaper = None
            raise

    def _start_low_headroom_dispatcher(self):
        candidate = _LowHeadroomStopDispatcher(self)
        with _cvar:
            if self._low_headroom_dispatcher is not None:
                return
            self._low_headroom_dispatcher = candidate
        try:
            candidate.start()
        except BaseException:
            with _cvar:
                if self._low_headroom_dispatcher is candidate:
                    self._low_headroom_dispatcher = None
            raise
        with _cvar:
            if self._low_headroom_dispatcher is candidate:
                self._exception_handler._offload_queue = candidate.queue

    def stop_thread_reaper(self):
        with _cvar:
            reaper = self._thread_reaper
            self._thread_reaper = None
            dispatcher = self._low_headroom_dispatcher
            self._low_headroom_dispatcher = None
            self._exception_handler._offload_queue = None
            timers = self._inspection_timers
            self._inspection_timers = None
        if reaper is not None:
            reaper.stop()
        if dispatcher is not None:
            dispatcher.stop()
        if timers is not None:
            timers.stop()

    def wake_thread_reaper(self):
        reaper = self._thread_reaper
        if reaper is not None:
            reaper.wake()

    def prune_threads(self):
        previous = self._engine.suspend_current_thread_tracing()
        try:
            Thread.prune()
        finally:
            self._engine.resume_current_thread_tracing(previous)

    def sync_and_prune_threads(self) -> list[Thread]:
        previous = self._engine.suspend_current_thread_tracing()
        try:
            return Thread.sync_and_prune()
        finally:
            self._engine.resume_current_thread_tracing(previous)

    def set_gui_session(self, session: GuiSession):
        with _cvar:
            assert self._gui_session is None
            self._gui_session = session
            _cvar.notify_all()

    def close_gui_session(self, channel=None, *, after_fork=False):
        with _cvar:
            session = self._gui_session
            if session is None or (channel is not None and session.channel is not channel):
                return
            session.retire()
            self._gui_session = None
            _cvar.notify_all()
        session.close(after_fork=after_fork)

    def is_dispatching_gui_events(self):
        return getattr(self._gui_dispatch, "active", False)

    def _pump_gui_events(self, session: GuiSession, stop: _StopPublication, thread: Thread):
        with self._engine.suppress_current_thread_tracing():
            with _cvar:
                # Resume, disconnect, or evaluation may have won the race to
                # this stop while we were releasing the suspension lock.
                if (
                    self._gui_session is not session
                    or self._stop_coordinator.thread_publication_locked(thread) is not stop
                    or not stop.published
                    or stop.channel is not session.channel
                    or self._threads_allowed_to_run_while_stopped
                    or self._stop_coordinator.has_temporary_global_permission_locked()
                    or self._thread_can_run_while_stopped(thread)
                    or self._pending_thread_work.get(thread)
                    or not session.can_pump_on()
                ):
                    return
                self._gui_dispatch.active = True
            try:
                session.pump()
            finally:
                self._gui_dispatch.active = False

    def pause(self):
        """
        Pause all threads.
        """
        log.info("Pausing all threads.")
        # We can only produce a useful stop once some traced thread reaches a
        # sys.monitoring callback (so we have a real Python frame to suspend on).
        # Record the request here, and realize it in _trace_line.
        # enumerate() takes threading._active_limbo_lock. A monitoring callback
        # can hold that lock while acquiring _cvar, so enumerate outside _cvar.
        if not threading.enumerate():
            raise ValueError("No threads to pause.")
        with _cvar:
            if self._stop_coordinator.all_threads_stopped_locked():
                return
            if not self._pause_requested:
                self._event_rearm_token = object()
            self._pause_requested = True
            _cvar.notify_all()

        # Ensure LINE events reach frames already running when pause is requested.
        self._engine.enable_all_code_tracing()

        self._engine.on_execution_state_changed()

    def breakpoint(self):
        """
        Pause all threads and simulate a breakpoint being hit at the next traced
        user-code line.

        This is used to implement debugpy.breakpoint() (and builtins.breakpoint).
        """
        if self.is_dispatching_gui_events():
            return
        log.info("API breakpoint requested.")

        # Keep the thread-registry lock outside _cvar, as in pause().
        if not threading.enumerate():
            raise ValueError("No threads to pause.")
        with _cvar:
            if not self._breakpoint_requested:
                self._event_rearm_token = object()
            self._breakpoint_requested = True
            _cvar.notify_all()

        self._engine.enable_caller_code_tracing(sys._getframe(1))

        self._engine.on_execution_state_changed()

    def resume(
        self,
        thread: Thread | None = None,
        *,
        before_resume: Callable[[bool], None] | None = None,
    ):
        """Resume one thread, active inner evaluation stops, or all threads."""
        if thread is not None:
            self._resume_thread(thread, before_resume)
            return
        with _cvar:
            inner_threads = self._stop_coordinator.inner_stop_threads_locked()
        if inner_threads:
            for inner_thread in inner_threads[:-1]:
                self._resume_thread(inner_thread, None)
            self._resume_thread(inner_threads[-1], before_resume)
            return
        if before_resume is not None:
            before_resume(True)
        log.info("Resuming all threads.")
        with _cvar:
            self._pause_requested = False
            retired_steps = self._step_manager.reset()
        self._end_stop(release_all=True)
        retired_steps.clear()

    def _sync_live_threads(self) -> bool:
        previous = self._engine.suspend_current_thread_tracing()
        try:
            return Thread.sync_live_threads()
        finally:
            self._engine.resume_current_thread_tracing(previous)

    def _has_unregistered_live_threads(self) -> bool:
        previous = self._engine.suspend_current_thread_tracing()
        try:
            return Thread.has_unregistered_live_threads()
        finally:
            self._engine.resume_current_thread_tracing(previous)

    def all_threads_continued_after_resume(self, thread: Thread | None) -> bool:
        if thread is None:
            return True
        coordinator = self._stop_coordinator
        checked = False
        has_unregistered = False
        while True:
            with _cvar:
                if coordinator.global_publication is None or checked:
                    return coordinator.all_threads_continued_after_locked(
                        thread, has_unregistered_peers=has_unregistered
                    )
            has_unregistered = self._has_unregistered_live_threads()
            checked = True

    def _invalidate_thread_frames_locked(self, thread: Thread) -> list[object]:
        self._data_breakpoints.forget_discoveries(thread.id)
        keep = self._stop_coordinator.preserved_eval_frames_locked(thread)
        work = self._running_thread_work.get(thread)
        if work is not None and work.frame is not None:
            if keep:
                return StackFrame.invalidate(
                    thread, keep=keep, preserve_payload=work.frame
                )
            return StackFrame.invalidate(thread, preserve_payload=work.frame)
        if keep:
            return StackFrame.invalidate(thread, keep=keep)
        return StackFrame.invalidate(thread)

    def _clear_resumed_thread_locked(self, thread: Thread) -> list[object]:
        # Peers may still be stopped, so do not reenter tracing from cleanup.
        previous = self._engine.suspend_current_thread_tracing()
        try:
            retired: list[object] = [
                thread.current_frame,
                getattr(thread, "_cached_stack", None),
                getattr(thread, "_cached_stack_snapshots", None),
                tuple(thread.synthetic_frames),
                thread.current_exception,
                thread.current_exception_frame,
            ]
            if thread.current_frame is not None:
                self._step_manager.initialize_step_origin(thread, thread.current_frame)
            thread.current_frame = None
            thread.synthetic_frames.clear()
            thread.fine_grained_stop = False
            self._clear_thread_exception(thread)
            retired.extend(self._invalidate_thread_frames_locked(thread))
            self._suspended_thread_tokens.pop(thread, None)
            coordinator = self._stop_coordinator
            coordinator.complete_cleanup_locked(
                thread, coordinator.pending_cleanup_token_locked(thread)
            )
            if thread in self._waiting_threads:
                self._pending_retired.setdefault(thread, []).extend(retired)
                return []
            return retired
        finally:
            self._engine.resume_current_thread_tracing(previous)

    def _begin_release_barriers_locked(
        self,
        *,
        threads: Iterable[Thread] = (),
        global_excluded: frozenset[int] | None = None,
        event: _ExecutionEvent | None = None,
    ) -> tuple[object, object | None]:
        coordinator = self._stop_coordinator
        refresh_token = object()
        coordinator.add_release_barrier_locked(
            refresh_token,
            threads=threads,
            global_excluded=global_excluded,
        )
        publish_token: object | None = None
        if event is not None:
            publish_token = object()
            coordinator.add_release_barrier_locked(
                publish_token,
                threads=threads,
                global_excluded=global_excluded,
            )
            previous_on_completed = event.on_completed

            def on_completed(error):
                try:
                    if previous_on_completed is not None:
                        previous_on_completed(error)
                finally:
                    with _cvar:
                        if coordinator.remove_release_barrier_locked(publish_token):
                            _cvar.notify_all()

            event.on_completed = on_completed
        return refresh_token, publish_token

    def _finish_release_transition(
        self,
        refresh_token: object | None,
        publish_token: object | None,
        event: _ExecutionEvent | None,
        stale: list[_SuspendedThreadWork],
        retired: list[object],
        *,
        always_notify: bool = False,
    ) -> None:
        coordinator = self._stop_coordinator
        try:
            try:
                self._engine.on_execution_state_changed()
            finally:
                if refresh_token is not None:
                    with _cvar:
                        removed = coordinator.remove_release_barrier_locked(
                            refresh_token
                        )
                        if removed and (
                            publish_token is None
                            or not coordinator.has_release_barrier_token_locked(
                                publish_token
                            )
                        ):
                            _cvar.notify_all()
            if event is not None:
                self._execution_event_publisher.publish(event)
        finally:
            with _cvar:
                removed = (
                    refresh_token is not None
                    and coordinator.remove_release_barrier_locked(refresh_token)
                )
                if publish_token is not None and (
                    event is None or not event.is_reentrant
                ):
                    removed = (
                        coordinator.remove_release_barrier_locked(publish_token)
                        or removed
                    )
                if removed or always_notify:
                    _cvar.notify_all()
            self._finish_stale_thread_work(stale)
            retired.clear()

    def _resume_thread(
        self, thread: Thread, before_resume: Callable[[bool], None] | None
    ):
        log.info("Resuming {0}.", thread)
        coordinator = self._stop_coordinator
        retired: list[object] = []
        stale: list[_SuspendedThreadWork] = []
        event = None
        refresh_token = None
        publish_token = None
        synced = False
        has_starting_peer = False
        while True:
            if synced:
                has_starting_peer = self._sync_live_threads()
            with _cvar:
                if coordinator.global_publication is not None and not synced:
                    synced = True
                    continue
                publication = coordinator.thread_publication_locked(thread)
                if publication is None:
                    all_continued = coordinator.all_threads_continued_after_locked(
                        thread, has_unregistered_peers=has_starting_peer
                    )
                else:
                    cleanup_token = coordinator.pending_cleanup_token_locked(thread)
                    scope = coordinator.active_evaluation_scope_locked(thread)
                    is_inner_stop = (
                        scope is not None and scope.inner_publication is publication
                    )
                    all_continued = coordinator.all_threads_continued_after_locked(
                        thread, has_unregistered_peers=has_starting_peer
                    )
                    coordinator.resume_thread_locked(
                        thread, has_unregistered_peers=has_starting_peer
                    )
                    retired.append(self._step_manager.remove_step(thread))
                    if not is_inner_stop:
                        all_continued = self._stopped_by is None
                    event = self._execution_event_publisher.enqueue_locked(
                        "continued",
                        {
                            "threadId": thread.id,
                            "allThreadsContinued": all_continued,
                        },
                        publication.channel,
                        publication.token,
                    )
                    if before_resume is None:
                        retired.extend(self._clear_resumed_thread_locked(thread))
                        refresh_token, publish_token = (
                            self._begin_release_barriers_locked(
                                threads=(thread,),
                                event=event,
                            )
                        )
                        stale = self._take_stale_thread_work_locked()
                    else:
                        resume_token = object()
                        coordinator.pending_resumes.setdefault(thread, set()).add(
                            resume_token
                        )
                        response_started = responded = False

                        def respond():
                            nonlocal response_started, responded
                            response_started = True
                            before_resume(all_continued)
                            responded = True

                        def complete(_error):
                            complete_retired: list[object] = []
                            with _cvar:
                                pending = coordinator.pending_resumes.get(thread)
                                if pending is None or resume_token not in pending:
                                    return
                                owns_cleanup = (
                                    coordinator.pending_cleanup_token_locked(thread)
                                    is cleanup_token
                                )
                                adapter = self.adapter
                                if owns_cleanup and not coordinator.should_suspend_locked(
                                    thread, temporary=False
                                ):
                                    if responded:
                                        complete_retired.extend(
                                            self._clear_resumed_thread_locked(thread)
                                        )
                                    elif response_started and (
                                        adapter is not None
                                        and adapter.channel is publication.channel
                                    ):
                                        # Do not release the target on a failed response,
                                        # or overwrite a newer stop.
                                        restored = _StopPublication(
                                            publication.token,
                                            thread,
                                            publication.channel,
                                            all_threads=False,
                                            multi_threads_single_notification=(
                                                publication.multi_threads_single_notification
                                            ),
                                            notified_threads={thread.id},
                                        )
                                        restored.published = publication.published
                                        restored.stop_body = publication.stop_body
                                        active_scope = (
                                            coordinator.active_evaluation_scope_locked(
                                                thread
                                            )
                                        )
                                        if (
                                            is_inner_stop
                                            and scope is not None
                                            and not scope.cancelled
                                            and active_scope is scope
                                        ):
                                            scope.inner_publication = restored
                                        else:
                                            coordinator.thread_publications[
                                                thread.id
                                            ] = restored
                                            coordinator.threads_allowed_to_run.discard(
                                                thread.id
                                            )
                                        coordinator._refresh_publication_locked()
                                pending.discard(resume_token)
                                if not pending:
                                    del coordinator.pending_resumes[thread]
                                complete_refresh_token, _ = (
                                    self._begin_release_barriers_locked(
                                        threads=(thread,),
                                    )
                                )
                                stale_work = self._take_stale_thread_work_locked()
                                if thread in self._running_thread_work:
                                    _cvar.notify_all()
                            self._finish_release_transition(
                                complete_refresh_token,
                                None,
                                None,
                                stale_work,
                                complete_retired,
                            )

                        event.before_publish = respond
                        event.on_completed = complete
                break
        if event is None:
            if before_resume is not None:
                before_resume(all_continued)
            return
        if before_resume is None:
            self._finish_release_transition(
                refresh_token,
                publish_token,
                event,
                stale,
                retired,
            )
            return
        self._finish_stale_thread_work(stale)
        try:
            self._execution_event_publisher.publish(event)
        finally:
            with _cvar:
                _cvar.notify_all()

    def check_main_thread_interrupt_support(self, policy: str):
        self._engine.check_main_thread_interrupt_support(policy)

    def interrupt_main_thread(self, acknowledge: Callable[[], None], signum: int):
        interrupt = self._engine.prepare_main_thread_interrupt(signum)
        try:
            # Acknowledgement can let the client create a new stop immediately.
            with _cvar:
                stop_token = self._active_stop_token
            acknowledge()
            self.abandon_step()
            with _cvar:
                self._breakpoint_requested = False
                self._pause_requested = False
            interrupt.arm()
            self._end_stop(stop_token)
        except BaseException:
            self.cancel_main_thread_interrupt()
            raise

    def cancel_main_thread_interrupt(self):
        self._engine.cancel_main_thread_interrupt()

    def reset_for_fork(self):
        """
        Reset inherited synchronization and per-thread state in the fork child.

        A forked child inherits the parent's Thread registry and stepping state.
        Because the child's main thread reuses the parent's thread ident, stale
        Thread objects (with stale frames and step state) would otherwise be
        matched, leaving the child unable to suspend or step correctly. Clearing
        this state forces fresh Thread objects to be created in the child.
        """
        from debugpy.server.tracing import _state

        # Releasing inherited callbacks can run user finalizers. Monitoring's
        # per-code events can remain enabled after its global events are cleared.
        previous_tracing = self._engine.suspend_current_thread_tracing()
        try:
            self._engine.cancel_main_thread_interrupt(after_fork=True)
            # An application thread can fork while a handler holds the change
            # lock during channel I/O, even though _cvar is free.
            Breakpoint.reset_for_fork()
            self._skip_lock = threading.RLock()
            frameworks.reset_for_fork(server.adapter())
            self.close_gui_session(after_fork=True)
            _state.reset_for_fork()

            log.info("Resetting tracer state after fork.")
            current_ident = _current_python_thread().ident
            with _cvar:
                self._trace_paths.clear()
                memory = getattr(self.adapter, "_memory", None)
                if memory is not None:
                    memory.close()
                self._invalidate_code_info()
                # Only the forking thread can return from an inherited callback.
                retired: list[object] = list(self._data_breakpoints.clear())
                self._waiting_threads.clear()
                for pending_retired in self._pending_retired.values():
                    retired.extend(pending_retired)
                self._pending_retired.clear()
                running = self._running_thread_work.copy()
                for thread in self._stopped_threads_locked(
                    self._stop_coordinator.active_publication
                ):
                    work = running.get(thread)
                    if work is not None and thread.python_thread.ident != current_ident:
                        del self._running_thread_work[thread]
                    retired.extend(self._clear_resumed_thread_locked(thread))
                retired.extend(self._pending_thread_work.values())
                retired.extend(self._step_manager.reset())
                self._stop_coordinator.reset_locked()
                self._execution_event_publisher.reset_locked()
                self._pending_thread_work.clear()
                self._suspended_thread_tokens.clear()
                self._gui_dispatch = threading.local()
                self._pause_requested = False
                self._breakpoint_requested = False
                Thread.clear_all()
                # Force the engine to be reinstalled in the child: tracing callbacks
                # were disabled after fork, and the inherited _started flag would
                # otherwise cause start() to skip reinstalling them.
                self._started = False
                # The parent's worker and its condition cannot be used in the child.
                self._thread_reaper = None
                self._low_headroom_dispatcher = None
                self._exception_handler._offload_queue = None
                self._inspection_timers = None
            retired.clear()
        finally:
            self._engine.resume_current_thread_tracing(previous_tracing)

    def _thread_can_run_while_stopped(self, thread: Thread) -> bool:
        return not self._stop_coordinator.should_wait_locked(thread)

    def _thread_work_is_valid_locked(self, work: _SuspendedThreadWork) -> bool:
        publication = self._stop_coordinator.thread_publication_locked(work.thread)
        adapter = self.adapter
        return (
            publication is not None
            and publication.token is work.stop_token
            and publication.channel is work.channel
            and adapter is not None
            and adapter.channel is work.channel
            and Thread.get(work.thread.id) is work.thread
            and self._suspended_thread_tokens.get(work.thread) is work.stop_token
            and work.thread.current_frame is not None
            and not self._stop_coordinator.temporarily_allowed_locked(work.thread)
            and (
                work.frame is None
                or StackFrame.get(work.frame.id) is work.frame
                and not work.frame._live_snapshot
            )
        )

    def execute_on_suspended_thread(
        self,
        thread: Thread,
        callback: Callable[[], object],
        finish: Callable[[object, BaseException | None], None],
        *,
        channel,
        frame: StackFrame | None = None,
        unblock_timeout: float = -1,
        allow_breakpoints: bool = False,
        post_callback: Callable[[object], object] | None = None,
    ):
        """Queue stop-owned work without blocking the debugger message handler."""
        with _cvar:
            stop_token = self._stop_coordinator.thread_stop_token_locked(thread)
            if stop_token is None or thread in self._stop_coordinator.pending_resumes:
                raise ValueError("Thread or frame is not suspended in this debug session")
            work = _SuspendedThreadWork(
                thread,
                stop_token,
                channel,
                callback,
                finish,
                frame,
                unblock_timeout,
                allow_breakpoints=allow_breakpoints,
                post_callback=post_callback,
            )
            if not self._thread_work_is_valid_locked(work):
                raise ValueError(
                    "Thread or frame is not suspended in this debug session"
                )
            if unblock_timeout >= 0:
                work.peer_stop_tokens = self._stop_coordinator.stop_tokens_locked()
            self._pending_thread_work.setdefault(thread, deque()).append(work)
            _cvar.notify_all()

    def _take_stale_thread_work_locked(self) -> list[_SuspendedThreadWork]:
        stale = []
        for thread, queue in tuple(self._pending_thread_work.items()):
            if thread in self._stop_coordinator.pending_resumes:
                continue
            retained = deque()
            for work in queue:
                if self._thread_work_is_valid_locked(work):
                    retained.append(work)
                else:
                    stale.append(work)
            if retained:
                self._pending_thread_work[thread] = retained
            else:
                del self._pending_thread_work[thread]
        return stale

    @staticmethod
    def _finish_thread_work(
        work: _SuspendedThreadWork, result=None, error: BaseException | None = None
    ):
        try:
            work.finish(result, error)
        except NoMoreMessages as exc:
            if exc.stream is not work.channel.stream:
                raise
            log.warning("Suspended-thread response discarded after its channel closed")

    def _finish_stale_thread_work(self, stale: Iterable[_SuspendedThreadWork]):
        for work in stale:
            self._finish_thread_work(
                work, error=ValueError("Suspended-thread work is no longer valid")
            )

    def _run_suspended_thread_work(self, work: _SuspendedThreadWork):
        if work.allow_breakpoints:
            self._run_traced_suspended_thread_work(work)
            return
        previous_tracing = self._engine.suspend_current_thread_tracing()
        timer = None
        result = None
        error = None
        try:
            try:
                if work.unblock_timeout >= 0:
                    timer = self.inspection_timer(
                        work.unblock_timeout, lambda: self._unblock_for_work(work)
                    )
                    timer.start()
                result = work.callback()
                if work.post_callback is not None:
                    result = work.post_callback(result)
            except BaseException as exc:
                error = exc
            finally:
                if timer is not None and timer.ident is not None:
                    timer.cancel()
                    timer.join()

            with _cvar:
                if work.lease is not None:
                    self._stop_coordinator.temporary_permissions.pop(work.lease, None)
                # The response barrier might roll back. Don't reject completed
                # work until the Continue transition actually takes effect.
                _cvar.wait_for(
                    lambda: work.thread not in self._stop_coordinator.pending_resumes
                )
                valid = self._thread_work_is_valid_locked(work)
                # Fork cleanup can discard the inherited running registration.
                if self._running_thread_work.get(work.thread) is work:
                    del self._running_thread_work[work.thread]
                frame = work.frame
                retired = (
                    frame.finish_retired_work()
                    if frame is not None and StackFrame.get(frame.id) is not frame
                    else []
                )
                _cvar.notify_all()
            if not valid:
                error = ValueError("Suspended-thread work is no longer valid")
            self._finish_thread_work(work, result, error)
            retired.clear()
        finally:
            self._engine.resume_current_thread_tracing(previous_tracing)

    def _run_traced_suspended_thread_work(self, work: _SuspendedThreadWork):
        thread = work.thread
        coordinator = self._stop_coordinator
        scope: _EvaluationStopScope | None = None
        timer = None
        eval_result = None
        eval_error: BaseException | None = None

        with _cvar:
            outer_publication = coordinator.thread_publication_locked(thread)
            if (
                outer_publication is None
                or not self._thread_work_is_valid_locked(work)
                or thread.current_frame is None
            ):
                if self._running_thread_work.get(thread) is work:
                    del self._running_thread_work[thread]
                _cvar.notify_all()
            else:
                scope = _EvaluationStopScope(
                    work=work,
                    outer_publication=outer_publication,
                    outer_python_frame=thread.current_frame,
                    outer_synthetic_frames=list(thread.synthetic_frames),
                    outer_fine_grained_stop=thread.fine_grained_stop,
                    outer_exception=thread.current_exception,
                    outer_exception_line=thread.current_exception_line,
                    outer_exception_frame=thread.current_exception_frame,
                    outer_return_values=dict(thread.return_values),
                    outer_step_in_targets=dict(thread.step_in_targets),
                    outer_frames=StackFrame.for_thread(thread),
                    outer_pending_cleanup=coordinator.pending_cleanup.get(thread),
                    outer_pending_work=self._pending_thread_work.pop(thread, None),
                )
                coordinator.push_evaluation_scope_locked(thread, scope)
                if self._running_thread_work.get(thread) is work:
                    del self._running_thread_work[thread]
                self._suspended_thread_tokens.pop(thread, None)
                thread.current_frame = None
                thread.synthetic_frames.clear()
                thread.fine_grained_stop = False
                self._clear_thread_exception(thread)
                thread.return_values.clear()
                thread.step_in_targets.clear()
                thread._cached_stack = None
                thread._cached_stack_snapshots = None
                _cvar.notify_all()

        if scope is None:
            self._finish_thread_work(
                work, error=ValueError("Suspended-thread work is no longer valid")
            )
            return

        # Keep tracing suspended while refreshing demand and restoring outer
        # stop state; run_with_tracing re-enables tracing only for work.callback.
        previous_tracing = self._engine.suspend_current_thread_tracing()
        try:
            self._engine.on_execution_state_changed()
            try:
                if work.unblock_timeout >= 0:
                    timer = self.inspection_timer(
                        work.unblock_timeout, lambda: self._unblock_for_work(work)
                    )
                    timer.start()
                eval_result = self._engine.run_with_tracing(work.callback)
            except BaseException as exc:
                eval_error = exc
            finally:
                if timer is not None and timer.ident is not None:
                    timer.cancel()
                    timer.join()

            restored = False
            restore_event: _ExecutionEvent | None = None
            retired: list[object] = []
            stale_outer: list[_SuspendedThreadWork] = []
            with _cvar:
                if work.lease is not None:
                    coordinator.temporary_permissions.pop(work.lease, None)
                    work.lease = None
                _cvar.wait_for(lambda: thread not in coordinator.pending_resumes)
                retired.append(self._step_manager.remove_step(thread))
                scope.inner_publication = None
                # Invalidate any residual frames from inner stops while outer
                # frames are still preserved by this scope.
                retired.extend(self._invalidate_thread_frames_locked(thread))
                coordinator.pop_evaluation_scope_locked(thread, scope)

                outer_pub = coordinator.thread_publication_locked(thread)
                adapter = self.adapter
                outer_valid = (
                    not scope.cancelled
                    and outer_pub is not None
                    and outer_pub.token is scope.outer_stop_token
                    and outer_pub.channel is work.channel
                    and adapter is not None
                    and adapter.channel is work.channel
                    and Thread.get(thread.id) is thread
                    and (
                        work.frame is None
                        or (
                            StackFrame.get(work.frame.id) is work.frame
                            and not work.frame._live_snapshot
                        )
                    )
                )
                if outer_valid:
                    thread.current_frame = scope.outer_python_frame
                    thread.synthetic_frames[:] = scope.outer_synthetic_frames
                    thread.fine_grained_stop = scope.outer_fine_grained_stop
                    thread.current_exception = scope.outer_exception
                    thread.current_exception_line = scope.outer_exception_line
                    thread.current_exception_frame = scope.outer_exception_frame
                    thread.return_values = scope.outer_return_values
                    thread.step_in_targets = scope.outer_step_in_targets
                    thread._cached_stack = None
                    thread._cached_stack_snapshots = None
                    thread._stack_generation = object()
                    self._suspended_thread_tokens[thread] = scope.outer_stop_token
                    if scope.outer_pending_cleanup is not None:
                        coordinator.pending_cleanup[thread] = (
                            scope.outer_pending_cleanup
                        )
                    if scope.outer_pending_work:
                        current_queue = self._pending_thread_work.get(thread)
                        if current_queue:
                            scope.outer_pending_work.extend(current_queue)
                        self._pending_thread_work[thread] = scope.outer_pending_work
                    self._running_thread_work[thread] = work
                    restored = True
                else:
                    if scope.outer_pending_work:
                        stale_outer.extend(scope.outer_pending_work)
                    retired.extend(self._invalidate_thread_frames_locked(thread))
                    if (
                        work.frame is not None
                        and StackFrame.get(work.frame.id) is not work.frame
                    ):
                        retired.extend(work.frame.finish_retired_work())
                _cvar.notify_all()

            self._engine.on_execution_state_changed()

            if not restored:
                self._finish_stale_thread_work(stale_outer)
                self._finish_thread_work(
                    work, error=ValueError("Suspended-thread work is no longer valid")
                )
                retired.clear()
                return

            result = eval_result
            error = eval_error
            if error is None and work.post_callback is not None:
                try:
                    result = work.post_callback(eval_result)
                except BaseException as exc:
                    error = exc

            with _cvar:
                _cvar.wait_for(lambda: thread not in coordinator.pending_resumes)
                valid = self._thread_work_is_valid_locked(work)
                if self._running_thread_work.get(thread) is work:
                    del self._running_thread_work[thread]
                frame = work.frame
                if frame is not None and StackFrame.get(frame.id) is not frame:
                    retired.extend(frame.finish_retired_work())
                if valid and scope.had_inner_stop:
                    outer_pub = coordinator.thread_publication_locked(thread)
                    if outer_pub is not None:
                        if (
                            outer_pub.thread is thread
                            and outer_pub.stop_body is not None
                        ):
                            body = dict(outer_pub.stop_body)
                        else:
                            body = {
                                "reason": "pause",
                                "threadId": thread.id,
                                "hitBreakpointIds": [],
                                "preserveFocusHint": True,
                            }
                        body["allThreadsStopped"] = (
                            coordinator.all_threads_stopped_locked()
                        )
                        restore_event = (
                            self._execution_event_publisher.enqueue_locked(
                                "stopped",
                                body,
                                outer_pub.channel,
                                outer_pub.token,
                                outer_pub,
                            )
                        )
                        restore_event.before_publish = (
                            lambda: self._finish_thread_work(work, result, error)
                        )
                _cvar.notify_all()

            if not valid:
                self._finish_thread_work(
                    work, error=ValueError("Suspended-thread work is no longer valid")
                )
            elif restore_event is not None:
                try:
                    self._execution_event_publisher.publish(restore_event)
                except NoMoreMessages as exc:
                    if exc.stream is not work.channel.stream:
                        raise
                    log.warning(
                        "Restored stopped event discarded after its channel closed"
                    )
            else:
                self._finish_thread_work(work, result, error)
            retired.clear()
        finally:
            self._engine.resume_current_thread_tracing(previous_tracing)

    def _unblock_for_work(self, work: _SuspendedThreadWork) -> None:
        with _cvar:
            coordinator = self._stop_coordinator
            if work.thread in coordinator.pending_resumes:
                return
            if (
                self._running_thread_work.get(work.thread) is work
                and self._thread_work_is_valid_locked(work)
            ):
                work.lease = self._resume_other_threads_locked(
                    work.thread.id, work.stop_token, work.peer_stop_tokens
                )
                return
            scope = coordinator.active_evaluation_scope_locked(work.thread)
            if (
                scope is not None
                and scope.work is work
                and scope.inner_publication is None
                and not scope.cancelled
            ):
                outer_pub = coordinator.outer_publication_for_scope_locked(
                    work.thread, scope
                )
                adapter = self.adapter
                if (
                    outer_pub is not None
                    and outer_pub.token is work.stop_token
                    and outer_pub.channel is work.channel
                    and adapter is not None
                    and adapter.channel is work.channel
                ):
                    work.lease = self._resume_other_threads_locked(
                        work.thread.id, work.stop_token, work.peer_stop_tokens
                    )

    def resume_other_threads(
        self,
        except_thread_id: int,
        expected_stop_token: object | None = _ANY_STOP,
        expected_peer_stop_tokens: frozenset[object] | None = None,
    ) -> object | None:
        with _cvar:
            return self._resume_other_threads_locked(
                except_thread_id, expected_stop_token, expected_peer_stop_tokens
            )

    def _resume_other_threads_locked(
        self,
        except_thread_id: int,
        expected_stop_token: object | None,
        expected_peer_stop_tokens: frozenset[object] | None,
    ) -> object | None:
        coordinator = self._stop_coordinator
        owner = Thread.get(except_thread_id)
        if owner is None or owner in coordinator.pending_resumes:
            return None
        owner_token = coordinator.thread_stop_token_locked(owner)
        if owner_token is None:
            scope = coordinator.active_evaluation_scope_locked(owner)
            if (
                scope is not None
                and scope.inner_publication is None
                and not scope.cancelled
            ):
                outer_pub = coordinator.outer_publication_for_scope_locked(owner, scope)
                if outer_pub is not None:
                    owner_token = outer_pub.token
        if owner_token is None or (
            expected_stop_token is not _ANY_STOP and owner_token is not expected_stop_token
        ):
            return None
        active_tokens = coordinator.stop_tokens_locked()
        allowed_tokens = (
            active_tokens
            if expected_peer_stop_tokens is None
            else active_tokens & expected_peer_stop_tokens
        )
        permission = _TemporaryPermission(except_thread_id, allowed_tokens)
        lease = object()
        memory = getattr(self.adapter, "_memory", None)
        if memory is not None:
            for peer in Thread.enumerate():
                if (
                    peer not in self._running_thread_work
                    and coordinator._lease_allows_thread_locked(permission, peer)
                ):
                    memory.revoke_thread(peer.id)
        coordinator.temporary_permissions[lease] = permission
        _cvar.notify_all()
        return lease

    def re_suspend_other_threads(self, lease: object | None):
        with _cvar:
            self._stop_coordinator.temporary_permissions.pop(lease, None)

    def allow_thread_to_run(self, thread_id: int):
        """
        Allow a specific thread to run while stopped.

        This is used to allow timer threads to execute their callbacks during
        evaluation timeouts.
        """
        log.info(f"Allowing thread {thread_id} to run while stopped.")
        with _cvar:
            memory = getattr(self.adapter, "_memory", None)
            if memory is not None:
                memory.revoke_thread(thread_id)
            self._stop_coordinator.manual_permissions.add(thread_id)
            _cvar.notify_all()

    def disallow_thread_to_run(self, thread_id: int):
        """
        Remove a specific thread from the allowed set.
        """
        with _cvar:
            self._stop_coordinator.manual_permissions.discard(thread_id)

    def abandon_step(self, threads: Iterable[int] | None = None):
        """
        Abandon any ongoing steps that are in progress on the specified threads
        (all threads if argument is None).
        """
        self._step_manager.abandon(threads)

    def step_in(
        self,
        thread: Thread,
        target: StepInTarget | None = None,
        origin: FrameType | None = None,
        granularity: str = "line",
        *,
        single_thread: bool | None = None,
    ):
        """Step into the next statement, or the selected call in origin."""
        self._step_manager.step_in(
            thread, target=target, origin=origin, granularity=granularity,
            single_thread=single_thread,
        )

    def step_out(
        self, thread: Thread, granularity: str = "line", *,
        single_thread: bool | None = None,
    ):
        """
        Step out of the current function executed by the specified thread.
        """
        self._step_manager.step_out(thread, granularity=granularity, single_thread=single_thread)

    def step_over(
        self, thread: Thread, granularity: str = "line", *,
        single_thread: bool | None = None,
    ):
        """
        Step over the next statement executed by the specified thread.
        """
        self._step_manager.step_over(thread, granularity=granularity, single_thread=single_thread)

    def _resume_for_step(
        self,
        thread: Thread,
        step: Step,
        resume_all_threads: bool,
        *,
        single_thread: bool | None = None,
    ):
        """Install a step and publish its continuation as one state transition."""
        coordinator = self._stop_coordinator
        retired: list[object] = []
        with _cvar:
            publication = coordinator.thread_publication_locked(thread)
            if publication is None or not coordinator.should_suspend_locked(thread):
                return
            scope = coordinator.active_evaluation_scope_locked(thread)
            is_inner_stop = scope is not None and scope.inner_publication is publication
            if is_inner_stop:
                resume_all_threads = False
            needs_sync = (
                not resume_all_threads
                and coordinator.global_publication is not None
            )
            # Capture only the parked thread's stack, before it can move.
            frames: list[FrameType] = []
            frame = thread.current_frame
            while frame is not None:
                frames.append(frame)
                frame = frame.f_back
            step.single_thread = single_thread is True
            retired.append(self._step_manager.get_step(thread))
            self._step_manager._set_step_locked(thread, step)
            if thread.current_frame is not None:
                self._step_manager.initialize_step_origin(thread, thread.current_frame)
            step.skip_origin_instruction = not getattr(thread, "fine_grained_stop", False)
            barrier = object()
            self._event_rearm_token = barrier
            coordinator.pending_resumes.setdefault(thread, set()).add(barrier)

        armed = False
        has_starting_peer = False
        try:
            # The stop is still in effect while local tracing is armed. Do not
            # keep the target parked while publishing its continued event.
            # Apply step demand first so a failed frame arm can still retire it.
            self._engine.on_execution_state_changed()
            if step.template is not None:
                frames.append(step.template.origin.invocation)
            self._engine.enable_frames_tracing(frames)
            if needs_sync:
                has_starting_peer = self._sync_live_threads()
            armed = True
        finally:
            frames.clear()
            with _cvar:
                pending = coordinator.pending_resumes.get(thread)
                if pending is not None:
                    pending.discard(barrier)
                    if not pending:
                        del coordinator.pending_resumes[thread]
                owns_step = self._step_manager.get_step(thread) is step
                can_resume = (
                    armed
                    and owns_step
                    and coordinator.thread_publication_locked(thread) is publication
                )
                if can_resume:
                    if resume_all_threads:
                        had_global_stop = coordinator.global_publication is not None
                        allowed_threads = (
                            frozenset(coordinator.allowed_threads_locked())
                            if had_global_stop
                            else frozenset()
                        )
                        partial_threads = {
                            pub.thread
                            for pub in coordinator.thread_publications.values()
                        }
                        resumed_stop = coordinator.end_stop_locked(_ANY_STOP)
                        assert resumed_stop is not None
                        resumed_threads = (
                            self._stopped_threads_locked(resumed_stop) | partial_threads
                        )
                        publication_thread = resumed_stop.thread
                        event_publication = resumed_stop
                        global_excluded = (
                            allowed_threads - {t.id for t in resumed_threads}
                            if had_global_stop and coordinator.global_publication is None
                            else None
                        )
                    else:
                        all_continued = (
                            coordinator.all_threads_continued_after_locked(
                                thread, has_unregistered_peers=has_starting_peer
                            )
                            if is_inner_stop
                            else None
                        )
                        coordinator.resume_thread_locked(
                            thread, has_unregistered_peers=has_starting_peer
                        )
                        if all_continued is None:
                            all_continued = self._stopped_by is None
                        resumed_threads = (thread,)
                        publication_thread = thread
                        event_publication = publication
                        global_excluded = None
                    if resume_all_threads:
                        all_continued = self._stopped_by is None
                    for resumed in resumed_threads:
                        retired.extend(self._clear_resumed_thread_locked(resumed))
                    event = self._execution_event_publisher.enqueue_locked(
                        "continued",
                        {
                            "threadId": publication_thread.id,
                            "allThreadsContinued": all_continued,
                        },
                        event_publication.channel,
                        event_publication.token,
                    )
                    refresh_token, publish_token = self._begin_release_barriers_locked(
                        threads=resumed_threads,
                        global_excluded=global_excluded,
                        event=event,
                    )
                else:
                    event = None
                    if owns_step:
                        self._step_manager.remove_step(thread)
                    refresh_token, publish_token = self._begin_release_barriers_locked(
                        threads=(thread,),
                    )
                stale = self._take_stale_thread_work_locked()
                if thread in self._running_thread_work:
                    _cvar.notify_all()
            self._finish_release_transition(
                refresh_token,
                publish_token,
                event,
                stale,
                retired,
                always_notify=not can_resume,
            )

    def goto(
        self, thread: Thread, source: Source, line: int,
        finish_callback: Callable[[Exception | None], None],
    ):
        log.info(f"Goto {source}:{line} on {thread}")
        """
        Change the instruction pointer of the current thread to point to
        the new line/source file.
        """

        def goto_handler():
            # Filter out runtime warnings that come from doing a goto
            retired = []
            with warnings.catch_warnings(), _cvar:
                warnings.simplefilter("ignore")
                work = self._running_thread_work[thread]
                if not self._thread_work_is_valid_locked(work):
                    raise ValueError("Thread is no longer suspended")
                thread.current_frame.f_lineno = line
                retired.extend(
                    (
                        thread.current_exception,
                        thread.current_exception_frame,
                        getattr(thread, "_cached_stack", None),
                        getattr(thread, "_cached_stack_snapshots", None),
                    )
                )
                self._clear_thread_exception(thread)
                # Rebuild captured locations after moving the instruction.
                thread.current_frame = thread.current_frame
            retired.clear()

        def finish(result, error):
            finish_callback(error)
            if error is None:
                self._begin_stop(thread, "goto", expected_stop_token=stop_token)

        adapter = self.adapter
        with _cvar:
            stop_token = self._stop_coordinator.thread_stop_token_locked(thread)
            self.execute_on_suspended_thread(
                thread,
                goto_handler,
                finish,
                channel=None if adapter is None else adapter.channel,
            )

    def _discard_prepared_frames(self, thread: Thread, frames: Iterable[StackFrame]):
        frames = tuple(frames)
        retired: list[object] = list(frames)
        frame_ids = {frame.id for frame in frames}
        with _cvar:
            thread.synthetic_frames[:] = [
                frame for frame in thread.synthetic_frames if frame.id not in frame_ids
            ]
            for frame in frames:
                StackFrame.discard(frame)
                retired.extend(frame.finish_retired_work())
        retired.clear()

    def _begin_stop(
        self,
        thread: Thread,
        reason: str,
        hit_breakpoints: Iterable[Breakpoint | FunctionBreakpoint] = (),
        python_frame: FrameType | None = None,
        *,
        all_threads: bool | None = None,
        instruction: bool = False,
        description: str | None = None,
        allow_excluded: bool = False,
        trace_path: str | None = None,
        expected_step: Step | None = None,
        expected_stop_token: object | None = _ANY_STOP,
        expected_data_breakpoints: tuple[DataBreakpoint, ...] = (),
        expected_breakpoint_location: tuple[Source, int] | None = None,
    ) -> object | None:
        """
        Publish a stop and park threads within its requested scope at trace points.
        """
        if self.is_dispatching_gui_events():
            return None
        stop_path = None
        if python_frame is not None and not allow_excluded and reason not in {"pause", "goto"}:
            stop_path = (
                trace_path if trace_path is not None
                else Source(python_frame.f_code.co_filename).path
            )
        # Build the event body before acquiring _cvar. Exception formatting can
        # execute user code, and the stop must not become visible until the event
        # is ready to publish.
        if expected_breakpoint_location is not None:
            hit_breakpoints = tuple(hit_breakpoints)
        body = {
            "reason": reason,
            "threadId": thread.id,
            "hitBreakpointIds": [bp.id for bp in hit_breakpoints],
        }
        if description is not None:
            body["description"] = description

        if reason == "exception" and thread.current_exception is not None:
            exc = thread.current_exception.exception
            body["text"] = f"{type(exc).__module__}.{type(exc).__qualname__}"
            try:
                body["description"] = str(exc)
            except Exception:
                body["description"] = repr(exc)

        # Keep VS Code focus stable for user-initiated/unspecified stop reasons.
        # (The tests also expect this for reasons like "pause".)
        if reason not in {"step", "exception", "breakpoint", "data breakpoint", "entry", "goto"}:
            body["preserveFocusHint"] = True

        adapter = self.adapter
        if adapter is None:
            # No adapter connected (e.g. between disconnect and reattach).
            # Silently skip the stop — the thread will continue running
            # and hit the next breakpoint once a new session is established.
            return

        # Capture current_frame and enqueue the event in the same state
        # transition so a concurrent continue is ordered after this stop.
        with _cvar:
            if (
                reason in {"breakpoint", "data breakpoint", "function breakpoint"}
                and expected_stop_token is _ANY_STOP
                and self._engine.is_current_thread_interrupt_pending()
            ):
                return None
            if stop_path is not None and self.debugger_properties.excludes_path(stop_path):
                return None
            if expected_breakpoint_location is not None:
                source, line = expected_breakpoint_location
                assert python_frame is not None
                registered = Breakpoint.at(source, line)
                hits = [
                    bp.id
                    for bp in registered
                    if bp in hit_breakpoints
                    and bp.is_enabled
                    and (not bp.is_template or bp.verified)
                    and bp.matches_event(python_frame, instruction)
                ]
                if not hits or not thread.is_traced or self.adapter is not adapter:
                    return None
                body["hitBreakpointIds"] = hits
            if expected_data_breakpoints:
                hits = [
                    bp.id for bp in expected_data_breakpoints
                    if self._data_breakpoints.is_active(bp)
                ]
                if not hits or not thread.is_traced or self.adapter is not adapter:
                    return None
                body["hitBreakpointIds"] = hits
            if expected_step is not None and self._step_manager.get_step(thread) is not expected_step:
                return None
            coordinator = self._stop_coordinator
            if expected_stop_token is not _ANY_STOP:
                previous = coordinator.thread_publication_locked(thread)
                if (
                    previous is None
                    or previous.token is not expected_stop_token
                    or previous.channel is not adapter.channel
                ):
                    return None
            retired = []
            # Retire a step that completed at this stop even when a satisfied
            # breakpoint took precedence for the reported reason; otherwise
            # the stale step would stop again on the next line after resume.
            if reason == "step" or expected_step is not None:
                retired.append(self._step_manager.complete_step(thread))
            completed_single_thread = thread in self._step_manager.completed_single_thread_steps
            self._step_manager.completed_single_thread_steps.discard(thread)
            if all_threads is None:
                all_threads = reason == "pause" or (
                    self.stop_all_threads_on_suspend
                    and not (reason == "step" and completed_single_thread)
                )
            if thread in self._suspended_thread_tokens:
                retired.extend(self._invalidate_thread_frames_locked(thread))
            if (
                reason == "breakpoint"
                and python_frame is not None
                and not self._stop_on_entry_realized
            ):
                from debugpy.server import api

                if (
                    api._config.get("stopOnEntry", False)
                    and self._stopped_by is None
                    and self._is_entry_frame(thread, python_frame)
                ):
                    self._stop_on_entry_realized = True
            if reason != "step":
                retired.append(self._step_manager.interrupt_targeted_step(thread))
            eval_scope = coordinator.active_evaluation_scope_locked(thread)
            if eval_scope is not None and eval_scope.cancelled:
                return None
            is_inner_stop = eval_scope is not None
            publication = coordinator.begin_stop_locked(
                thread, adapter.channel, all_threads,
                multi_threads_single_notification=self.debugger_properties.multi_threads_single_notification,
            )
            self._event_rearm_token = publication.token
            body["allThreadsStopped"] = coordinator.all_threads_stopped_locked()
            publication.stop_body = dict(body)
            if all_threads and not is_inner_stop:
                for peer in self._suspended_thread_tokens:
                    if peer is not thread:
                        retired.extend(self._invalidate_thread_frames_locked(peer))
                        if peer not in self._running_thread_work:
                            self._suspended_thread_tokens[peer] = publication.token
            thread.fine_grained_stop = instruction
            if thread not in self._running_thread_work and (
                python_frame is not None or thread.current_frame is not None
            ):
                self._suspended_thread_tokens[thread] = publication.token
            if python_frame is not None:
                retired.extend(
                    (
                        thread.current_frame,
                        getattr(thread, "_cached_stack", None),
                        getattr(thread, "_cached_stack_snapshots", None),
                    )
                )
                thread.current_frame = python_frame
            event = self._execution_event_publisher.enqueue_locked(
                "stopped",
                body,
                adapter.channel,
                publication.token,
                publication,
            )
            publication.notified_threads.add(thread.id)
            if all_threads and not is_inner_stop:
                for peer in self._suspended_thread_tokens:
                    if peer.current_frame is not None and peer not in self._running_thread_work:
                        notification = self._parked_thread_notification_locked(peer, publication)
                        if notification is not None:
                            event.notifications.append(("stopped", notification))
            stale = self._take_stale_thread_work_locked()
            _cvar.notify_all()

        self._engine.on_execution_state_changed()
        self._execution_event_publisher.publish(event)
        self._finish_stale_thread_work(stale)
        retired.clear()
        return publication.token

    def _parked_thread_notification_locked(
        self, thread: Thread, publication: _StopPublication,
    ) -> dict[str, object] | None:
        if (
            publication.multi_threads_single_notification
            or thread.id in publication.notified_threads
            or not self._stop_coordinator.should_suspend_locked(thread)
        ):
            return None
        publication.notified_threads.add(thread.id)
        return {
            "reason": "pause",
            "threadId": thread.id,
            "hitBreakpointIds": [],
            "allThreadsStopped": self._stop_coordinator.all_threads_stopped_locked(),
            "preserveFocusHint": True,
        }

    def _all_continued_notifications_locked(self, publication: _StopPublication) -> list[dict[str, object]]:
        coordinator = self._stop_coordinator
        publications = list(coordinator.thread_publications.values())
        if coordinator.global_publication is not None:
            publications.append(coordinator.global_publication)
        threads = {thread.id: thread for thread in Thread.enumerate()}
        individual = {
            ident for stop in publications
            if not stop.multi_threads_single_notification
            for ident in stop.notified_threads
            if ident in threads and coordinator.thread_publication_locked(threads[ident]) is stop
        }
        primary = publication.thread.id
        if (
            individual
            and primary not in individual
            and not any(stop.multi_threads_single_notification for stop in publications)
        ):
            primary = min(individual)
        return [
            {"threadId": ident, "allThreadsContinued": True}
            for ident in [primary, *sorted(individual - {primary})]
        ]

    def _stopped_threads_locked(self, publication: _StopPublication | None) -> set[Thread]:
        stopped = set(self._suspended_thread_tokens)
        if publication is not None:
            stopped.add(publication.thread)
        stopped.update(
            thread for thread in Thread.enumerate() if thread.current_frame is not None
        )
        return stopped

    def _end_stop(
        self,
        expected_stop_token: object | None = _ANY_STOP,
        *,
        release_all: bool = False,
    ):
        """
        Tell all threads to resume themselves.
        """
        with _cvar:
            coordinator = self._stop_coordinator
            if (
                expected_stop_token is not _ANY_STOP
                and coordinator.active_token is not expected_stop_token
            ):
                return
            active = coordinator.active_publication
            had_global_stop = coordinator.global_publication is not None
            allowed_threads = (
                frozenset(coordinator.allowed_threads_locked())
                if had_global_stop
                else frozenset()
            )
            partial_threads = {
                pub.thread for pub in coordinator.thread_publications.values()
            }
            notifications = (
                []
                if active is None
                else self._all_continued_notifications_locked(active)
            )
            publication = coordinator.end_stop_locked(
                expected_stop_token, release_all=release_all
            )
            retired = []
            threads: set[Thread] = set()
            if publication is not None or coordinator.pending_resumes:
                threads = self._stopped_threads_locked(publication)
                if publication is not None:
                    threads.update(partial_threads)
                threads.update(coordinator.pending_resumes)
                coordinator.pending_resumes.clear()
                for thread in threads:
                    retired.extend(self._clear_resumed_thread_locked(thread))

            event = None
            if publication is not None:
                event = self._execution_event_publisher.enqueue_locked(
                    "continued",
                    {
                        "threadId": publication.thread.id,
                        "allThreadsContinued": True,
                    },
                    publication.channel,
                    publication.token,
                )
                event.notifications = [("continued", body) for body in notifications]

            refresh_token = None
            publish_token = None
            ended_global_stop = (
                had_global_stop and coordinator.global_publication is None
            )
            if threads or ended_global_stop or event is not None:
                global_excluded = (
                    allowed_threads - {t.id for t in threads}
                    if ended_global_stop
                    else None
                )
                refresh_token, publish_token = self._begin_release_barriers_locked(
                    threads=threads,
                    global_excluded=global_excluded,
                    event=event,
                )
            stale = self._take_stale_thread_work_locked()

        self._finish_release_transition(
            refresh_token,
            publish_token,
            event,
            stale,
            retired,
            always_notify=refresh_token is None and publish_token is None,
        )

    @staticmethod
    def _clear_thread_exception(thread: Thread):
        thread.current_exception = None
        thread.current_exception_line = None
        thread.current_exception_frame = None

    def _rollback_failed_stop(
        self,
        publication: _StopPublication,
        error: Exception,
    ):
        with _cvar:
            coordinator = self._stop_coordinator
            had_global_stop = coordinator.global_publication is not None
            allowed_threads = (
                frozenset(coordinator.allowed_threads_locked())
                if had_global_stop
                else frozenset()
            )
            resumed_threads = self._stopped_threads_locked(publication)
            owns_active_stop, owns_cleanup = (
                coordinator.rollback_failed_stop_locked(publication)
            )
            retired = []
            current = coordinator.thread_stop_token_locked(publication.thread)
            if owns_cleanup and (current is None or current is publication.token):
                retired = self._clear_resumed_thread_locked(publication.thread)
            refresh_token = None
            if owns_active_stop or owns_cleanup:
                ended_global_stop = (
                    had_global_stop and coordinator.global_publication is None
                )
                barrier_threads = (
                    resumed_threads if owns_active_stop else (publication.thread,)
                )
                global_excluded = (
                    allowed_threads - {t.id for t in barrier_threads}
                    if ended_global_stop
                    else None
                )
                refresh_token, _ = self._begin_release_barriers_locked(
                    threads=barrier_threads,
                    global_excluded=global_excluded,
                )

            discarded = self._execution_event_publisher.discard_stop_locked(
                publication.token
            )
            stale = self._take_stale_thread_work_locked()
        try:
            for event in discarded:
                self._execution_event_publisher._complete(event, error)
            self._engine.on_execution_state_changed()
        finally:
            if refresh_token is not None:
                with _cvar:
                    if coordinator.remove_release_barrier_locked(refresh_token):
                        _cvar.notify_all()
            self._finish_stale_thread_work(stale)
            retired.clear()

    def _this_thread(self) -> Thread | None:
        """
        Returns the DAP Thread object for the current thread, or None if interpreter
        is shutting down.
        """
        return (
            None
            if self.sys.is_finalizing()
            # Pass None so Thread.from_python_thread() resolves the current thread
            # without materializing a _DummyThread for foreign threads (#2016).
            else Thread.from_python_thread(None)
        )

    def _suspend_this_thread(
        self,
        python_frame: FrameType,
        stop_token: object | None = None,
        *,
        thread: Thread | None = None,
    ) -> bool:
        """Suspends execution of this thread until the current stop ends.

        Returns True if this function actually suspended the thread (i.e. blocked),
        and False otherwise.
        """
        if self.is_dispatching_gui_events():
            return False

        offloaded = thread is not None
        if thread is None:
            thread = self._this_thread()
        if thread is None:
            return False

        with _cvar:
            if self._execution_event_publisher.is_current_thread_publisher_locked():
                log.info(f"{thread} publishing execution events, not suspending.")
                return False

            coordinator = self._stop_coordinator
            current_cleanup_token = coordinator.pending_cleanup_token_locked(thread)
            if stop_token is not None and current_cleanup_token is not stop_token:
                while coordinator.has_release_barrier_locked(thread):
                    _cvar.wait()
                log.info(f"{thread} ignoring stale stop generation.")
                return False
            waited = False
            retired = []
            next_gui_pass = 0.0
            self._waiting_threads[thread] = self._waiting_threads.get(thread, 0) + 1
            try:
                while coordinator.should_wait_locked(thread):
                    pending_retired = self._pending_retired.pop(thread, None)
                    if pending_retired:
                        retired.extend(pending_retired)
                    if (
                        thread in coordinator.pending_resumes
                        or coordinator.has_release_barrier_locked(thread)
                    ):
                        if thread in coordinator.pending_resumes:
                            waited = True
                        _cvar.wait()
                        continue
                    waited = True
                    token = coordinator.thread_stop_token_locked(thread)
                    if self._suspended_thread_tokens.get(thread) is not token:
                        retired.extend(self._invalidate_thread_frames_locked(thread))
                        self._suspended_thread_tokens[thread] = token
                    if thread.current_frame is not python_frame:
                        retired.extend(
                            (
                                thread.current_frame,
                                getattr(thread, "_cached_stack", None),
                                getattr(thread, "_cached_stack_snapshots", None),
                            )
                        )
                        thread.current_frame = python_frame
                    publication = coordinator.thread_publication_locked(thread)
                    event = None
                    if publication is not None:
                        notification = self._parked_thread_notification_locked(
                            thread, publication
                        )
                        if notification is not None:
                            event = self._execution_event_publisher.enqueue_locked(
                                "stopped", notification, publication.channel,
                                publication.token, publication,
                            )
                    queue = self._pending_thread_work.get(thread)
                    if queue:
                        work = queue.popleft()
                        if not queue:
                            del self._pending_thread_work[thread]
                        valid = self._thread_work_is_valid_locked(work)
                        if valid:
                            self._running_thread_work[thread] = work
                    else:
                        work = None
                        valid = False
                    if retired or work is not None or event is not None:
                        saved_state = _cvar._release_save()
                        try:
                            self._execution_event_publisher.publish(event)
                            if work is not None:
                                if valid:
                                    self._run_suspended_thread_work(work)
                                else:
                                    self._finish_stale_thread_work([work])
                        finally:
                            work = None
                            retired.clear()
                            _cvar._acquire_restore(saved_state)
                    else:
                        gui = self._gui_session
                        stop = coordinator.thread_publication_locked(thread)
                        if (
                            offloaded
                            or gui is None
                            or stop is None
                            or not stop.published
                            or stop.channel is not gui.channel
                            or self._threads_allowed_to_run_while_stopped
                            or coordinator.has_temporary_global_permission_locked()
                            or not gui.can_pump_on()
                        ):
                            _cvar.wait()
                            continue
                        wait = next_gui_pass - monotonic()
                        if wait > 0:
                            _cvar.wait(wait)
                            continue
                        saved_state = _cvar._release_save()
                        try:
                            self._pump_gui_events(gui, stop, thread)
                        finally:
                            _cvar._acquire_restore(saved_state)
                        next_gui_pass = monotonic() + gui.interval
            finally:
                depth = self._waiting_threads.get(thread, 0) - 1
                if depth > 0:
                    self._waiting_threads[thread] = depth
                else:
                    self._waiting_threads.pop(thread, None)
                pending_retired = self._pending_retired.pop(thread, None)
                if pending_retired:
                    retired.extend(pending_retired)

            # An explicit resume may already have retired the stopped frames.
            if thread in self._suspended_thread_tokens or (
                current_cleanup_token is not None
                and coordinator.pending_cleanup_token_locked(thread) is current_cleanup_token
            ):
                retired.extend(self._clear_resumed_thread_locked(thread))
            stale = self._take_stale_thread_work_locked()

        previous = self._engine.suspend_current_thread_tracing()
        try:
            self._finish_stale_thread_work(stale)
            retired.clear()
        finally:
            self._engine.resume_current_thread_tracing(previous)
        return waited

    def _has_instruction_work(self) -> bool:
        return Breakpoint._any_column_bps or self._has_instruction_step()

    def _has_instruction_step(self) -> bool:
        if not self._steps:
            return False
        with _cvar:
            return any(
                step.granularity == "instruction" for step in self._steps.values()
            )

    def _needs_instruction_events(
        self, code: CodeType, *, stepping: bool | None = None
    ) -> bool:
        instruction_step = (
            self._has_instruction_step() if stepping is not False else False
        )
        if not Breakpoint._any_column_bps and not instruction_step:
            return False
        if sys.is_finalizing():
            return False
        info = self._code_tracing_info(code)
        if info.internal or info.excluded:
            return False
        return instruction_step or (
            info.line_breakpoints
            and info.source is not None
            and Breakpoint.has_column_breakpoints_in(info.source)
        )

    def _skip_monitoring_event(self, code: CodeType) -> bool:
        # A thread-specific skip must return None, not disable the location.
        return self._monitoring_event_thread(code) is False

    def _monitoring_event_thread(
        self, code: CodeType
    ) -> threading.Thread | None | Literal[False]:
        if (
            self._engine.is_current_thread_tracing_suspended()
            or self.sys.is_finalizing()
            or is_hidden_thread_event(code)
        ):
            return False
        # None is an eligible foreign thread, not a skipped event.
        python_thread = _registered_python_thread(threading.get_ident())
        if is_debugpy_thread(python_thread):
            return False
        return python_thread

    def _trace_instruction(self, code: CodeType, offset: int):
        if (
            self._engine.is_current_thread_interrupt_pending()
            or self._skip_monitoring_event(code)
        ):
            return
        data_store = self._data_breakpoints.is_store(code, offset)
        other_work = self._has_instruction_work()
        if not data_store and not other_work:
            return
        frame = sys._getframe(1)
        try:
            checked: set[str] | None = set() if data_store else None
            data_stopped = checked is not None and self._trace_data_store(
                frame, offset, checked,
            )
            result = None
            if not data_stopped:
                if not other_work:
                    return
                result = self._trace_line(
                    code, frame.f_lineno, python_frame=frame, instruction=True,
                )
            # A request can install a watch while this instruction is parked.
            while frame.f_lasti == offset and self._data_breakpoints.is_store(code, offset):
                if checked is None:
                    checked = set()
                if not self._trace_data_store(frame, offset, checked):
                    break
            return result
        finally:
            del frame

    def _trace_data_store(self, frame: FrameType, offset: int, checked: set[str]) -> bool:
        if (
            not self._data_breakpoints.may_match(frame, offset)
            or frame.f_lasti != offset
            or self._skip_monitoring_event(frame.f_code)
        ):
            return False
        thread = self._this_thread()
        if (
            thread is None
            or not thread.is_traced
            or is_internal_python_frame(frame)
            or self.is_trace_excluded(frame.f_code.co_filename)
        ):
            return False
        with _cvar:
            should_wait = self._stop_coordinator.should_wait_locked(thread)
        if should_wait:
            self._suspend_this_thread(frame)
            if frame.f_lasti != offset:
                return False
        candidates = []
        with _cvar:
            for bp in self._data_breakpoints.matching(frame, offset):
                if bp.data_id in checked:
                    continue
                checked.add(bp.data_id)
                if bp.count_hit():
                    candidates.append(bp)
        errors: list[ConditionError] = []
        hits = tuple(
            bp for bp in candidates
            if bp.condition is None or bp.condition.test(frame, errors)
        )
        description = self._publish_condition_errors(errors) if errors else None
        if not hits:
            return False
        stop_token = self._begin_stop(
            thread, "data breakpoint", python_frame=frame, instruction=True,
            description=description, expected_data_breakpoints=hits,
        )
        if stop_token is None:
            return False
        self._suspend_this_thread(frame, stop_token)
        return True

    def _trace_line(
        self,
        code: CodeType,
        line_number: int,
        *,
        python_frame: FrameType | None = None,
        instruction: bool = False,
        activate_breakpoint_code: Callable[[CodeType], None] | None = None,
        allow_disable: bool = True,
    ):
        # Keep the location armed, but leave the callback before a retry is
        # consumed by breakpoint work inside the trace.
        if (
            self._engine.is_current_thread_interrupt_pending()
            or self._engine.is_current_thread_tracing_suspended()
            or self.sys.is_finalizing()
        ):
            return
        if self._is_debugpy_internal_code(code):
            if allow_disable and not instruction and pycompat.is_gil_enabled():
                return self.DISABLE
            return
        python_thread = self._monitoring_event_thread(code)
        if python_thread is False:
            return

        if activate_breakpoint_code is not None and (
            not allow_disable or not pycompat.is_gil_enabled()
        ):
            cache = self._code_info_cache
            cached = cache.get(id(code))
            if (
                cached is not None
                and cached[0]() is code
                and not cached[1].line_breakpoints
                and python_thread is not None
                and (known := Thread._cached_current(python_thread)) is not None
                and not known._needs_announcement()
                and not self._steps
                and not self._has_control_line_work()
                and not hasattr(
                    frameworks.get_active_framework(), "breakpoint_location"
                )
                and cache is self._code_info_cache
            ):
                # Keep LINE armed for breakpoint changes in already-running code.
                return

        if "debugpy" in code.co_filename and is_internal_python_filename(code.co_filename):
            return
        thread = self._this_thread()
        if thread is None or not thread.is_traced:
            # Returning monitoring.DISABLE here would permanently suppress events
            # for this code object even if the thread becomes traced later.
            return

        # Path resolution can itself run instrumented code on untraced DAP threads.
        if self.is_trace_excluded(code.co_filename):
            if not instruction:
                if python_frame is None:
                    callback_frame = inspect.currentframe()
                    python_frame = None if callback_frame is None else callback_frame.f_back
                    del callback_frame
                try:
                    if python_frame is None:
                        log.warning("No Python caller frame available for tracing control.")
                    else:
                        self._trace_control_line(python_frame)
                finally:
                    del python_frame
            return

        if instruction and not self._needs_instruction_events(code):
            return

        if not getattr(self, "_seen_first_line_event", False):
            self._seen_first_line_event = True  # benign race: worst case logs twice
            log.info(
                f"sys.monitoring first LINE event at {code.co_filename}:{line_number} on {thread}"  # noqa: G004
            )

        # Diagnostic: log a handful of LINE callbacks for generated test programs.
        filename = code.co_filename
        if filename.endswith("/code_to_debug.py"):
            seen = self._logged_code_to_debug_lines.setdefault(filename, set())
            if line_number not in seen and len(seen) < 10:
                seen.add(line_number)
                log.info(
                    "sys.monitoring LINE in %s: %s (thread=%s)",
                    filename,
                    line_number,
                    thread,
                )

        log.debug("sys.monitoring event: LINE({0}, {1})", line_number, code)

        # Hold a direct reference to the frame object on the stack of the
        # current thread, and clean it up on exit to avoid expensive GC cycles.
        if python_frame is None:
            python_frame = inspect.currentframe().f_back
        try:
            pending_stop_reason = None
            pending_stop_breakpoints = ()
            pending_stop_frame = None
            pending_stop_all_threads = None
            pending_manual_breakpoint = False
            pending_completed_step = None
            pending_logpoint_messages = []
            pending_condition_errors: list[ConditionError] = []
            # The suspended-thread queue can respond and release user values.
            # Enter it without an outer tracing lock.
            with _cvar:
                should_wait = self._stop_coordinator.should_wait_locked(thread)
            if should_wait and not (
                is_internal_python_frame(python_frame) or is_stdlib_frame(python_frame)
            ):
                if self._suspend_this_thread(python_frame):
                    return

            template_location = frameworks.breakpoint_location(python_frame, line_number)
            breakpoint_line = (
                line_number if template_location is None else template_location[1]
            )
            with drain_tracing_callbacks(), _cvar:
                # Realize a pending pause request on the first safe user-code line.
                if (
                    not instruction
                    and self._pause_requested
                    and not is_internal_python_frame(python_frame)
                    and not is_stdlib_frame(python_frame)
                ):
                    self._pause_requested = False
                    if pending_stop_reason is None:
                        pending_stop_reason = "pause"
                        pending_stop_frame = python_frame
                        pending_stop_all_threads = True

                # Realize a pending API breakpoint request on the first non-internal, non-stdlib LINE event.
                # This ensures breakpoint() stops at the next user code line after the call returns,
                # not in stdlib code like threading.py that was called from within breakpoint().
                if (
                    not instruction
                    and self._breakpoint_requested
                    and not is_internal_python_frame(python_frame)
                    and not is_stdlib_frame(python_frame)
                ):
                    log.info(
                        "API breakpoint realized at %s:%s (function=%s)",
                        code.co_filename,
                        line_number,
                        code.co_name,
                    )
                    self._breakpoint_requested = False
                    if pending_stop_reason is None:
                        pending_stop_reason = "breakpoint"
                        pending_stop_frame = python_frame
                        pending_manual_breakpoint = True

                # Check if a step is complete
                is_stepping = self._step_manager.has_step(thread) and self._step_manager.get_step(thread).origin is not None
                if not is_stepping:
                    log.debug("No step in progress on {0}.", thread)
                else:
                    candidate_step = self._step_manager.get_step(thread)
                    if self._step_manager.check_step_completion(
                        thread,
                        python_frame,
                        template_location,
                        instruction=instruction,
                        consume=False,
                    ):
                        if pending_stop_reason is None:
                            pending_stop_reason = "step"
                            pending_stop_frame = python_frame
                            pending_completed_step = candidate_step

                source = (
                    (self._code_tracing_info(code).source or Source(code.co_filename))
                    if template_location is None else template_location[0]
                )

                bps = (
                    Breakpoint.at(source, breakpoint_line)
                    if breakpoint_line is not None else []
                )
                has_registered_breakpoints = bool(bps)
                if has_registered_breakpoints and activate_breakpoint_code is not None:
                    # A global LINE event may be the first event for this code.
                    # Arm local events before executing any column on this line.
                    defer_until_unlocked(activate_breakpoint_code, code)
                bps = [bp for bp in bps if bp.matches_event(python_frame, instruction)]
                if template_location is not None:
                    bps = [bp for bp in bps if bp.verified]
                if not bps and not is_stepping and pending_stop_reason is None:
                    log.debug("No breakpoints at {0}:{1}.", source, line_number)
                    # A breakpoint on the entry line takes precedence.
                    from debugpy.server import api

                    if (
                        not instruction
                        and not self._stop_on_entry_realized
                        and api._config.get("stopOnEntry", False)
                        and self._stopped_by is None
                        and not self._stop_coordinator.pending_resumes
                        and not self._stop_coordinator.has_release_barrier_locked(
                            thread
                        )
                        and self._is_entry_frame(thread, python_frame)
                    ):
                        self._stop_on_entry_realized = True
                        pending_stop_reason = "entry"
                        pending_stop_frame = python_frame

                    if pending_stop_reason is None:
                        # Optimization: if there are no breakpoints at this line AND we're not stepping
                        # AND there are no pending pause/breakpoint requests, we can tell sys.monitoring
                        # to disable this line's events entirely (until restart_events() is called).
                        # This significantly reduces overhead in hot loops and frequently executed code.
                        #
                        # Note: We must NOT disable if pause/breakpoint requests are pending, as they
                        # need to observe future line events to realize the stop. When such requests
                        # are made, restart_events() will be called to re-enable disabled events.
                        # Validation can activate a template breakpoint before this
                        # callback returns, after its restart has already happened.
                        # Do not disable locations with unverified registrations,
                        # or on threads that can race a concurrent restart.
                        if (
                            allow_disable
                            and not instruction
                            and not has_registered_breakpoints
                            and not self._steps
                            and self._stopped_by is None
                            and not self._stop_coordinator.pending_resumes
                            and not self._stop_coordinator.has_any_release_barrier_locked()
                            and not self._pause_requested
                            and not self._breakpoint_requested
                            and pycompat.is_gil_enabled()
                        ):
                            return self.DISABLE
                        # Keep observing registered locations and pending requests.
                        return
                # Keep observing intermediate step events, but do not allocate
                # a pause-scoped frame for every library/generated line. Long
                # template loads otherwise leave thousands to invalidate.
                if not bps and pending_stop_reason is None:
                    return

                stop_bps: list[Breakpoint] = []
                if bps:
                    frame_line = (
                        breakpoint_line
                        if template_location is not None
                        else python_frame.f_lineno
                    )

                    key = (source, line_number)
                    if key not in self._logged_breakpoint_locations:
                        self._logged_breakpoint_locations.add(key)
                        if log.is_enabled("info"):
                            log.info(
                                "Observing breakpoints at {0}:{1}; bps={2}",
                                source,
                                line_number,
                                [
                                    {
                                        **bp.__getstate__(),
                                        "hasCondition": bp.condition is not None,
                                        "hasHitCondition": bp.hit_condition is not None,
                                    }
                                    for bp in bps
                                ],
                            )

                    stop_bps = Breakpoint.evaluate_hits_locked(
                        bps,
                        python_frame,
                        source,
                        frame_line,
                        breakpoint_line,
                        pending_logpoint_messages,
                        pending_condition_errors,
                    )

                if stop_bps:
                    if log.is_enabled("info"):
                        log.info(
                            "Frame {0}:{1} stopping at breakpoints {2}.",
                            source,
                            frame_line,
                            [bp.__getstate__() for bp in stop_bps],
                        )

                    # A satisfied stopping breakpoint takes precedence over a
                    # step that completed on the same line, so the stop is
                    # reported as a breakpoint hit (with hitBreakpointIds)
                    # rather than a step. Pause and manual breakpoint()
                    # stops keep their higher priority.
                    if pending_stop_reason in (None, "step"):
                        pending_stop_reason = "breakpoint"
                        pending_stop_breakpoints = tuple(stop_bps)
                        pending_stop_frame = python_frame

            condition_description = self._publish_condition_errors(pending_condition_errors)
            # Send logpoint output OUTSIDE the lock to avoid
            # deadlock with the message channel's locks.
            if pending_logpoint_messages:
                adapter = self.adapter
                channel = None if adapter is None else adapter.channel
                if channel is not None:
                    for bp, message, bp_line, bp_source in pending_logpoint_messages:
                        client_source, client_line = bp.resolve_output_location(
                            adapter, bp_source, bp_line
                        )
                        channel.send_event(
                            "output",
                            {
                                "category": "stdout",
                                "output": message,
                                "line": client_line,
                                "source": client_source,
                            },
                        )

            if pending_stop_reason is not None:
                # Let active framework create synthetic frames (e.g., for
                # template breakpoints where the frame name should be
                # "template" instead of the generated function name).
                previous_frames = len(thread.synthetic_frames)
                if pending_stop_reason == "breakpoint" and pending_stop_frame is not None:
                    from debugpy.server.frameworks import on_breakpoint_hit
                    on_breakpoint_hit(thread, pending_stop_frame, pending_stop_breakpoints)
                elif pending_stop_reason == "step" and template_location is not None:
                    frameworks.on_step_hit(thread, pending_stop_frame, template_location)
                prepared_frames = thread.synthetic_frames[previous_frames:]

                # Do not call restart_events() while holding _cvar (directly or
                # indirectly via nested tracer calls). If restart_events() triggers
                # callbacks synchronously, that can re-enter the tracer and deadlock.
                stop_token = self._begin_stop(
                    thread,
                    pending_stop_reason,
                    pending_stop_breakpoints,
                    python_frame=pending_stop_frame,
                    all_threads=pending_stop_all_threads,
                    instruction=instruction,
                    description=(
                        condition_description
                        if pending_stop_reason == "breakpoint"
                        else None
                    ),
                    allow_excluded=pending_manual_breakpoint,
                    expected_step=pending_completed_step,
                    expected_breakpoint_location=(source, breakpoint_line)
                    if pending_stop_breakpoints and breakpoint_line is not None
                    else None,
                )
                if stop_token is None and prepared_frames:
                    self._discard_prepared_frames(thread, prepared_frames)
                if pending_stop_frame is not None:
                    self._suspend_this_thread(pending_stop_frame, stop_token)
                return
        finally:
            del python_frame

    def _publish_condition_errors(self, errors: list[ConditionError]) -> str | None:
        description = None
        adapter = self.adapter
        for error in errors:
            if error.should_print:
                event = error.output()
                log.error(event["output"].rstrip("\n"))
                if adapter is not None and adapter.channel is not None:
                    adapter.channel.send_event("output", event)
            if error.should_suspend and description is None:
                description = error.description()
        errors.clear()
        return description

    def _check_function_breakpoints(
        self, python_frame: FrameType, breakpoints: tuple[FunctionBreakpoint, ...]
    ) -> None:
        if self._engine.is_current_thread_interrupt_pending():
            return
        thread = self._this_thread()
        if thread is None or not thread.is_traced:
            return
        errors: list[ConditionError] = []
        triggered_bp: FunctionBreakpoint | None = None
        with drain_tracing_callbacks(), _cvar:
            for bp in breakpoints:
                if bp.check_hit_locked(python_frame, errors):
                    triggered_bp = bp
                    break
        description = self._publish_condition_errors(errors)
        if triggered_bp is not None:
            stop_token = self._begin_stop(
                thread,
                "function breakpoint",
                (triggered_bp,),
                python_frame=python_frame,
                description=description,
            )
            self._suspend_this_thread(python_frame, stop_token)

    def _arm_code_on_entry(self, code: CodeType, info: _CodeTracingInfo) -> None:
        if info.internal:
            return
        if self._step_manager._steps or (
            not info.excluded
            and (info.line_breakpoints or self._data_breakpoints.watches(code))
        ):
            self._engine.enable_code_tracing(code)
        elif self._engine.uses_stop_entry_lines():
            self._engine.enable_stop_entry_code_tracing(code)

    def _arm_monitoring_entry(
        self,
        code: CodeType,
        info: _CodeTracingInfo,
        cache: dict[int, tuple[ReferenceType[CodeType], _CodeTracingInfo]],
        data_index: object,
        arm_code: Callable[[CodeType, _CodeTracingInfo], None],
    ) -> tuple[
        _CodeTracingInfo,
        dict[int, tuple[ReferenceType[CodeType], _CodeTracingInfo]],
        object,
    ]:
        while True:
            arm_code(code, info)
            current_cache = self._code_info_cache
            current_data = self._data_breakpoints._index
            if cache is current_cache and data_index is current_data:
                return info, cache, data_index
            cache = current_cache
            data_index = current_data
            info = self._code_tracing_info(code)

    def _can_fast_skip_entry(self, code: CodeType) -> bool:
        return (
            not self._step_manager._steps
            and (code_ref := self._active_skip_codes.get(id(code))) is not None
            and code_ref() is code
        )

    def _try_promote_prev_skip(self, code: CodeType) -> bool:
        if self._step_manager._steps or self._active_skip_codes is _EMPTY_ENTRY_SKIP:
            return False
        prev_ref = self._prev_entry_skip_codes.get(id(code))
        if prev_ref is None or prev_ref() is not code:
            return False
        with self._skip_lock:
            if self._engine.uses_stop_entry_lines() or self._step_manager._steps:
                return False
            prev_ref = self._prev_entry_skip_codes.get(id(code))
            if prev_ref is None or prev_ref() is not code:
                return False
            cache = self._code_info_cache
            data_index = self._data_breakpoints._index
            entry = self._entry_skip
            if entry[0] is not cache or entry[1] is not data_index:
                return False
            skip_codes = entry[2]
            if len(skip_codes) >= 8192:
                self._prev_entry_skip_codes = skip_codes
                skip_codes = {}
                self._entry_skip = (cache, data_index, skip_codes)
            skip_codes[id(code)] = prev_ref
            self._active_skip_codes = skip_codes
            return True

    @staticmethod
    def _is_debugpy_internal_code(code: CodeType) -> bool:
        return (
            is_internal_python_filename is _DEFAULT_IS_INTERNAL_PYTHON_FILENAME
            and is_debugpy_filename(code.co_filename)
        )

    def _store_entry_skip(
        self,
        code: CodeType,
        cache: dict[int, tuple[ReferenceType[CodeType], _CodeTracingInfo]],
        data_index: object,
    ) -> None:
        code_ref = ref(code)
        with self._skip_lock:
            if (
                self._engine.uses_stop_entry_lines()
                or self._step_manager._steps
                or cache is not self._code_info_cache
                or data_index is not self._data_breakpoints._index
            ):
                return
            entry = self._entry_skip
            if entry[0] is not cache or entry[1] is not data_index:
                skip_codes: dict[int, ReferenceType[CodeType]] = {}
                self._entry_skip = (cache, data_index, skip_codes)
                self._prev_entry_skip_codes = {}
            else:
                skip_codes = entry[2]
                if len(skip_codes) >= 8192:
                    # Rotate rather than clearing in place so concurrent lock-free
                    # readers never race with clear() and hot codes promote in O(1).
                    self._prev_entry_skip_codes = skip_codes
                    skip_codes = {}
                    self._entry_skip = (cache, data_index, skip_codes)
            skip_codes[id(code)] = code_ref
            self._active_skip_codes = skip_codes

    def _record_internal_entry_skip(self, code: CodeType) -> None:
        if self._step_manager._steps or self._engine.uses_stop_entry_lines():
            return
        self._store_entry_skip(
            code, self._code_info_cache, self._data_breakpoints._index
        )

    def _record_entry_skip(
        self,
        code: CodeType,
        info: _CodeTracingInfo,
        cache: dict[int, tuple[ReferenceType[CodeType], _CodeTracingInfo]],
        data_index: object,
    ) -> None:
        if (
            not info.skip_entry
            or self._step_manager._steps
            or self._engine.uses_stop_entry_lines()
        ):
            return
        if (
            not info.internal
            and not info.excluded
            and self._data_breakpoints.watches_in_index(code, data_index)
        ):
            return
        self._store_entry_skip(code, cache, data_index)

    def _make_selective_entry_callbacks(
        self, arm_code: Callable[[CodeType, _CodeTracingInfo], None]
    ) -> tuple[
        Callable[[CodeType, int], object],
        Callable[[CodeType, int], object],
        Callable[[CodeType, int, BaseException], object],
    ]:
        steps = self._step_manager._steps
        _id = id

        def trace_start(code: CodeType, ip: int):
            if (
                not steps
                and (code_ref := self._active_skip_codes.get(_id(code))) is not None
                and code_ref() is code
            ):
                return None
            try:
                return self._trace_py_start_miss(code, arm_code, 2)
            except RecursionError:
                return None

        def trace_resume(code: CodeType, ip: int):
            if (
                not steps
                and (code_ref := self._active_skip_codes.get(_id(code))) is not None
                and code_ref() is code
            ):
                return None
            try:
                return self._trace_py_resume_miss(code, arm_code)
            except RecursionError:
                return None

        def trace_throw(code: CodeType, ip: int, exc: BaseException):
            if (
                not steps
                and (code_ref := self._active_skip_codes.get(_id(code))) is not None
                and code_ref() is code
            ):
                return None
            try:
                return self._trace_py_throw_miss(code, arm_code)
            except RecursionError:
                return None

        return trace_start, trace_resume, trace_throw

    def _trace_py_start_miss(
        self,
        code: CodeType,
        arm_code: Callable[[CodeType, _CodeTracingInfo], None] | None,
        frame_depth: int,
    ):
        if (
            self.sys.is_finalizing()
            or self._engine.is_current_thread_tracing_suspended()
        ):
            return
        if arm_code is not None and self._try_promote_prev_skip(code):
            return
        if self._is_debugpy_internal_code(code):
            if arm_code is None and pycompat.is_gil_enabled():
                if not self._engine.uses_stop_entry_lines():
                    return self.DISABLE
                return
            self._record_internal_entry_skip(code)
            return
        if self._skip_monitoring_event(code):
            return
        cache = self._code_info_cache
        data_index = self._data_breakpoints._index
        refresh = self._event_refresh_token
        info = self._code_tracing_info(code)
        if info.function_breakpoints and not (info.internal or info.excluded):
            frame = sys._getframe(frame_depth)
            try:
                self._check_function_breakpoints(frame, info.function_breakpoints)
            finally:
                del frame
        if arm_code is not None:
            info, cache, data_index = self._arm_monitoring_entry(
                code, info, cache, data_index, arm_code
            )
            self._record_entry_skip(code, info, cache, data_index)
            return
        self._arm_code_on_entry(code, info)
        # Without the GIL, CPython can apply DISABLE after a concurrent restart.
        if pycompat.is_gil_enabled():
            if (
                not info.function_breakpoints
                and info.stable_filename
                and not self._engine.uses_stop_entry_lines()
                and self._code_info_cache is cache
                and self._event_refresh_token is refresh
            ):
                return self.DISABLE
            return
        self._record_entry_skip(code, info, cache, data_index)

    def _trace_py_start(
        self,
        code: CodeType,
        ip: int,
        *,
        arm_code: Callable[[CodeType, _CodeTracingInfo], None] | None = None,
    ):
        if self.sys.is_finalizing():
            return
        if self._can_fast_skip_entry(code) and (
            arm_code is not None or not pycompat.is_gil_enabled()
        ):
            return
        return self._trace_py_start_miss(code, arm_code, 2)

    def _trace_py_resume_miss(
        self,
        code: CodeType,
        arm_code: Callable[[CodeType, _CodeTracingInfo], None] | None,
    ):
        if (
            self.sys.is_finalizing()
            or self._engine.is_current_thread_tracing_suspended()
        ):
            return
        if arm_code is not None and self._try_promote_prev_skip(code):
            return
        if self._is_debugpy_internal_code(code):
            if arm_code is None and pycompat.is_gil_enabled():
                if not self._engine.uses_stop_entry_lines():
                    return self.DISABLE
                return
            self._record_internal_entry_skip(code)
            return
        if self._skip_monitoring_event(code):
            return
        cache = self._code_info_cache
        data_index = self._data_breakpoints._index
        refresh = self._event_refresh_token
        info = self._code_tracing_info(code)
        if arm_code is not None:
            info, cache, data_index = self._arm_monitoring_entry(
                code, info, cache, data_index, arm_code
            )
            self._record_entry_skip(code, info, cache, data_index)
            return
        self._arm_code_on_entry(code, info)
        if pycompat.is_gil_enabled():
            if (
                info.stable_filename
                and not self._engine.uses_stop_entry_lines()
                and self._code_info_cache is cache
                and self._event_refresh_token is refresh
            ):
                return self.DISABLE
            return
        self._record_entry_skip(code, info, cache, data_index)

    def _trace_py_resume(
        self,
        code: CodeType,
        ip: int,
        *,
        arm_code: Callable[[CodeType, _CodeTracingInfo], None] | None = None,
    ):
        if self.sys.is_finalizing():
            return
        if self._can_fast_skip_entry(code) and (
            arm_code is not None or not pycompat.is_gil_enabled()
        ):
            return
        return self._trace_py_resume_miss(code, arm_code)

    def _trace_py_return(self, code: CodeType, ip: int, retval: object):
        tracks_data = self._data_breakpoints.tracks(code)
        if (not self._steps and not tracks_data) or self._skip_monitoring_event(code):
            return
        python_frame = sys._getframe(1)
        if tracks_data:
            self._retire_data_frame(python_frame)
        if not self._steps:
            return
        thread = self._this_thread()
        if thread is None or not thread.is_traced:
            return
        if not self._step_manager.has_step(thread):
            return

        # Capture return value for display in variables, but only for user code
        # Get the frame to check if it's internal
        self._step_manager.frame_returned(thread, python_frame)
        if self.is_trace_excluded(code.co_filename):
            return
        if is_internal_python_frame(python_frame):
            return

        # Store with qualified name if it's a method, otherwise just the function name
        func_name = code.co_name
        if func_name and func_name != "<module>" and func_name != "<lambda>":
            # Try to get qualified name for methods
            qualname = pycompat.code_qualname(code)
            if qualname and qualname != func_name:
                # It's a method or nested function, use qualname
                func_name = qualname
            thread.return_values[func_name] = retval
            # Even lazy formatting can execute arbitrary __repr__ with logging
            # enabled. Returned objects (e.g. Path.__new__) may be uninitialized.
            log.debug("Captured return value for {0}", func_name)

    def _trace_py_yield(self, code: CodeType, ip: int, retval: object):
        if not self._steps or self._skip_monitoring_event(code):
            return
        thread = self._this_thread()
        if thread is None or not thread.is_traced:
            return
        if not self._step_manager.has_step(thread) or self.is_trace_excluded(
            code.co_filename
        ):
            return
        func_name = code.co_name
        if func_name and func_name != "<module>":
            qualname = pycompat.code_qualname(code)
            if qualname and qualname != func_name:
                func_name = qualname
            thread.return_values[func_name] = retval
            log.debug("Captured yield value for {0}", func_name)

    def _trace_py_throw_miss(
        self,
        code: CodeType,
        arm_code: Callable[[CodeType, _CodeTracingInfo], None] | None,
    ):
        if (
            self.sys.is_finalizing()
            or self._engine.is_current_thread_tracing_suspended()
        ):
            return
        if arm_code is not None and self._try_promote_prev_skip(code):
            return
        if self._is_debugpy_internal_code(code):
            if arm_code is not None or not pycompat.is_gil_enabled():
                self._record_internal_entry_skip(code)
            return
        if self._skip_monitoring_event(code):
            return
        # Older monitoring APIs cannot disable PY_THROW by location.
        cache = self._code_info_cache
        data_index = self._data_breakpoints._index
        info = self._code_tracing_info(code)
        if arm_code is None:
            self._arm_code_on_entry(code, info)
        else:
            info, cache, data_index = self._arm_monitoring_entry(
                code, info, cache, data_index, arm_code
            )
        self._record_entry_skip(code, info, cache, data_index)

    def _trace_py_throw(
        self,
        code: CodeType,
        ip: int,
        exc: BaseException,
        *,
        arm_code: Callable[[CodeType, _CodeTracingInfo], None] | None = None,
    ):
        if self.sys.is_finalizing():
            return
        if self._can_fast_skip_entry(code):
            return
        self._trace_py_throw_miss(code, arm_code)


tracer = Tracer()
del Tracer
