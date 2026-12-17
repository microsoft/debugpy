# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""DAP domain types for sources, threads, and stack frames.

Source, Thread, StackFrame, SyntheticStackFrame and the exception value types
(ExceptionBreakMode, ExceptionInfo) -- the runtime objects that back the DAP
Source/Thread/StackFrame and exception-reporting models. Re-exported from
debugpy.server.tracing.
"""

from __future__ import annotations

from _thread import get_ident as _real_get_ident
import os
import sys
import threading
import traceback as tb_mod
from enum import Enum
from functools import cache
from itertools import islice
from pathlib import Path
from types import CodeType, FrameType, FunctionType, TracebackType
from typing import TYPE_CHECKING, ClassVar, Generator, Iterable, Union

from debugpy import server
from debugpy.common import log
from debugpy.common.messaging import (
    JsonIOStream,
    JsonMessageChannel,
    NoMoreMessages,
)
from debugpy.common.typing import override
from debugpy.common.util import is_debugpy_thread
from debugpy.server import evaluation, new_dap_id
from debugpy.server.eval import Scope, VariableContainer
from debugpy.server.tracing._state import _cvar
from debugpy.server.tracing import pycompat
from debugpy.server.tracing.source_positions import frame_location
from debugpy.server.tracing.frame_classification import (
    is_annotate_code,
    is_internal_python_frame,
    is_library_frame,
)

if TYPE_CHECKING:
    from debugpy.server.tracing.stepping import StepInTarget, TemplateLocation

_default_log_info = log.info
_default_channel_send_event = JsonMessageChannel.send_event
_default_stream_write_json = JsonIOStream.write_json


class Source:
    """
    Represents a DAP Source object.
    """

    path: str
    """
    Path to the source file; immutable. Note that this needs not be an actual valid
    path on the filesystem; values such as <string> or <stdin> are also allowed.
    """

    runtime_path: str
    """Original spelling used by the runtime and as a possible linecache key."""

    logical_path: str
    """Original spelling, made absolute only when a filesystem path is known."""

    template_id: int | None
    """Anonymous template identity; for these sources, path is only a display name."""

    def __init__(self, path: str, *, template_id: int | None = None):
        # Resolve and normalize the path so that it can be unambiguously compared
        # to paths from breakpoints or other sources.
        if isinstance(path, str):
            # str() can preserve subclasses that older POSIX pathlib cannot intern.
            path = str.__str__(path)
        self.runtime_path = path
        self.logical_path = path
        self.template_id = template_id
        if template_id is not None:
            self.path = path
            return
        try:
            p = Path(path)
            if p.is_absolute():
                self.logical_path = str(p)
                path = str(p.resolve())
            elif not (path.startswith("<") and path.endswith(">")):
                # Resolve relative paths to absolute so that breakpoints set
                # with absolute paths can match code objects that have relative
                # co_filename values.  Only resolve if the file actually exists
                # to avoid fabricating paths for nonexistent files.
                resolved = p.resolve()
                if resolved.exists():
                    self.logical_path = str(p.absolute())
                    path = str(resolved)
        except (OSError, RuntimeError):
            # Something like <string> or <stdin>
            pass
        self.path = path

    @property
    def has_canonical_filename(self) -> bool:
        return os.path.isabs(self.runtime_path) and (
            self.path == self.runtime_path
            or os.path.normcase(self.path) == os.path.normcase(self.runtime_path)
        )

    def has_fixed_breakpoint_path(self, *, internal: bool = False) -> bool:
        name = self.runtime_path
        # Synthetic origins cannot alias ordinary filesystem breakpoints.
        if name.startswith("<") and name.endswith(">"):
            return True
        # The launcher can import debugpy through a path containing "..".
        # Exempt that spelling, not a relative path or an alias into debugpy.
        if internal and os.path.isabs(name):
            return os.path.normcase(self.path) == os.path.normcase(
                os.path.normpath(name)
            )
        return self.has_canonical_filename

    def __getstate__(self) -> dict:
        adapter = server.adapter()
        sources = getattr(adapter, "_sources", None)
        if sources is not None:
            return sources.source(self)
        if self.template_id is not None:
            return {"name": self.path}
        source_paths = None if adapter is None else adapter._source_paths
        if source_paths is not None:
            return source_paths.source(self)
        return {"path": self.path}

    def map_to_client(self, line: int) -> tuple[Source, int, bool]:
        adapter = server.adapter()
        maps = getattr(adapter, "_source_maps", None)
        if maps is not None and self.template_id is None:
            return maps.to_editor(self, line)
        return self, line, False

    def __repr__(self) -> str:
        return f"Source({self.path!r})"

    def __str__(self) -> str:
        return self.path

    def __eq__(self, other) -> bool:
        if not isinstance(other, Source):
            return False
        return self.template_id == other.template_id and self.path == other.path

    def __hash__(self) -> int:
        return hash(self.path if self.template_id is None else self.template_id)


def _known_stack_source(filename: str) -> Source | None:
    adapter = server.adapter()
    sources = getattr(adapter, "_sources", None)
    if sources is None:
        return None
    return sources.known_source(filename)


def _resolve_stack_source(
    filename: str, sources_by_filename: dict[str, Source] | None
) -> Source:
    if sources_by_filename is None:
        source = _known_stack_source(filename)
        return Source(filename) if source is None else source
    source = sources_by_filename.get(filename)
    if source is None:
        source = _known_stack_source(filename)
        if source is None:
            source = Source(filename)
        sources_by_filename[filename] = source
    return source


class ExceptionBreakMode(Enum):
    NEVER = "never"
    ALWAYS = "always"
    UNHANDLED = "unhandled"
    USER_UNHANDLED = "userUnhandled"


@cache
def _plain_stack_summary() -> type[tb_mod.StackSummary] | None:
    if sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 15):
        return None

    formatter = tb_mod.StackSummary.format_frame_summary
    empty_theme = getattr(tb_mod, "_shutdown_theme", None)
    if (
        empty_theme is None
        or not isinstance(formatter, FunctionType)
        or formatter.__globals__ is not vars(tb_mod)
        or formatter.__closure__ is not None
        or "_safe_get_theme" not in formatter.__code__.co_names
    ):
        return None

    # CPython 3.15 looks up a theme even for plain text, lazily importing
    # _colorize. Keep its rendering (including carets) but use its empty theme
    # in a private copy of the formatter, without changing stdlib globals.
    def get_empty_theme(*, force_no_color):
        return empty_theme

    class PlainStackSummary(tb_mod.StackSummary):
        format_frame_summary = FunctionType(
            formatter.__code__,
            dict(formatter.__globals__, _safe_get_theme=get_empty_theme),
        )

    return PlainStackSummary


def _format_exception_stack(tb: TracebackType, limit: int | None) -> str:
    summary = None if "_colorize" in sys.modules else _plain_stack_summary()
    if summary is None:
        return "".join(tb_mod.format_tb(tb, limit=limit))
    return "".join(summary(tb_mod.extract_tb(tb, limit=limit)).format())


def _exception_message(exc: BaseException) -> str:
    try:
        return str(exc)
    except BaseException:
        try:
            return repr(exc)
        except BaseException:
            return ""


class ExceptionInfo:
    """
    Information about exception that is reported to the DAP client.
    """

    exception: BaseException
    """The exception that is being reported."""

    break_mode: ExceptionBreakMode
    """The break mode that triggered the reporting."""

    source_path: str | None
    """The source file path where the exception was raised."""

    traceback: TracebackType | None
    """The traceback supplied for this exception stop."""

    is_post_mortem: bool
    """Whether the stop was explicitly requested after the exception was caught."""

    force_post_mortem: bool
    """Whether post-mortem stack filtering should include library frames."""

    def __init__(
        self,
        exception: BaseException,
        break_mode: ExceptionBreakMode,
        source_path: str | Source | None = None,
        traceback: TracebackType | None = None,
        *,
        is_post_mortem: bool = False,
        force_post_mortem: bool = False,
    ):
        self.exception = exception
        self.break_mode = break_mode
        self._source: Source | None = None
        if isinstance(source_path, Source):
            self._source = source_path
            source_path = source_path.path
        self.source_path = source_path
        self.traceback = traceback if traceback is not None else exception.__traceback__
        self.is_post_mortem = is_post_mortem
        self.force_post_mortem = force_post_mortem

    def __getstate__(self, *, details_traceback: TracebackType | None = None) -> dict:
        from debugpy.server.tracing import tracer as the_tracer

        exc_type = type(self.exception)
        message = _exception_message(self.exception)

        # Map break mode to DAP breakMode string
        break_mode_str = "never"
        if self.break_mode == ExceptionBreakMode.ALWAYS:
            break_mode_str = "always"
        elif self.break_mode == ExceptionBreakMode.UNHANDLED:
            break_mode_str = "unhandled"
        elif self.break_mode == ExceptionBreakMode.USER_UNHANDLED:
            break_mode_str = "userUnhandled"

        # Build details dict
        details: dict = {
            "typeName": exc_type.__qualname__,
            "message": message,
        }
        if self.source_path:
            source_path = self.source_path
            adapter = server.adapter()
            source_paths = None if adapter is None else adapter._source_paths
            if source_paths is not None:
                source_path = source_paths.client_path(
                    self._source or Source(source_path)
                )
            details["source"] = source_path

        limit = the_tracer.max_exception_stack_frames or None
        tb = details_traceback if details_traceback is not None else self.traceback
        if tb is not None:
            details["stackTrace"] = _format_exception_stack(tb, limit)

        parent = details
        seen = {id(self.exception)}
        cause = self.exception.__cause__
        # Bound nesting so even a very deep chain can be encoded as DAP JSON.
        for _ in range(64):
            if cause is None or id(cause) in seen:
                break
            seen.add(id(cause))
            inner: dict = {
                "typeName": type(cause).__qualname__,
                "message": _exception_message(cause),
            }
            if (tb := cause.__traceback__) is not None:
                inner["stackTrace"] = _format_exception_stack(tb, limit)
            parent["innerException"] = [inner]
            parent = inner
            cause = cause.__cause__

        result = {
            "exceptionId": exc_type.__qualname__,
            "description": message,  # Just the message, breakMode already indicates unhandled
            "breakMode": break_mode_str,
            "details": details,
        }
        return result


class _ForeignThread:
    """Lightweight stand-in for a thread not managed by the threading module.

    Such threads (created by C extensions or _thread.start_new_thread) are not
    registered in threading._active. We avoid threading.current_thread() for
    them because it materializes a _DummyThread whose _DeleteDummyThreadOnDel
    finalizer emits a benign TypeError at interpreter shutdown on Python 3.13+
    (microsoft/debugpy#2016). Thread only needs .ident and .name.
    """

    is_debugpy_thread: ClassVar[bool] = False

    def __init__(self, ident: int):
        self.ident = ident
        self.name = "Thread-%d" % ident


def _registered_python_thread(ident: int) -> threading.Thread | None:
    active: dict[int, threading.Thread] | None = (
        None if threading is None else getattr(threading, "_active", None)
    )
    if active is None:
        return None
    if threading.get_ident is not _real_get_ident:
        # A monkey-patched get_ident() can hide native debugger threads.
        real_thread = active.get(_real_get_ident())
        if is_debugpy_thread(real_thread):
            return real_thread
    return active.get(ident)


def _current_python_thread():
    """Return the current Python thread without materializing a _DummyThread.

    For threading-managed threads this matches threading.current_thread(). For
    foreign threads (not in threading._active) it returns a _ForeignThread
    stand-in rather than forcing creation of a _DummyThread, which avoids the
    benign _DeleteDummyThreadOnDel shutdown noise on Python 3.13+
    (microsoft/debugpy#2016).
    """
    ident = threading.get_ident()
    thread = _registered_python_thread(ident)
    if thread is not None:
        return thread
    return _ForeignThread(ident)


def _is_placeholder_thread(python_thread):
    return isinstance(python_thread, (_ForeignThread, threading._DummyThread))


class _ThreadAnnouncement:
    def __init__(self, channel):
        self.channel = channel
        self.start_pending = True
        self.exited = False


class Thread:
    """
    Represents a DAP Thread object. Instances must never be created directly;
    use Thread.from_python_thread() instead.
    """

    id: int
    """DAP ID of this thread. Distinct from thread.ident."""

    python_thread: threading.Thread | _ForeignThread
    """The Python thread object this DAP Thread represents."""

    current_exception: ExceptionInfo | None
    """
    The exception currently being propagated on this thread, if any.
    """

    current_exception_line: int | None
    """
    For exceptions, the line number where the exception was raised.
    Captured at exception time to avoid issues with f_lineno changing
    as execution continues (e.g., for SystemExit that doesn't suspend).
    """

    current_exception_frame: "FrameType | None"
    """
    For exceptions, the Python frame where the exception was raised.
    Captured at exception time for use when generating the stack trace,
    especially for exceptions like SystemExit that propagate without suspending.
    """

    is_known_to_adapter: bool
    """
    Whether this thread has been reported to the adapter via the
    DAP "thread" event with "reason":"started".
    """

    is_traced: bool
    """
    Whether this thread is traced. Threads are normally traced, but API clients
    can exclude a specific thread from tracing.
    """

    _all: ClassVar[dict[int, "Thread"]] = {}
    _index_owner: ClassVar[dict[int, "Thread"] | None] = None
    _by_python_thread: ClassVar[dict[int, int]] = {}
    _by_ident: ClassVar[dict[int, int]] = {}
    _placeholder_by_ident: ClassVar[dict[int, int]] = {}
    _collided_idents: ClassVar[dict[int, list[int]]] = {}
    _indexed_count: ClassVar[int] = 0
    _current: ClassVar[threading.local] = threading.local()
    _python_thread_key: int | None = None
    _indexed_ident: int | None = None
    _current_frame: FrameType | None = None
    _cached_stack: list["StackFrame"] | None = None
    _cached_stack_snapshots: list["_StackFrameSnapshot"] | None = None
    _cached_sources_by_filename: dict[str, Source] | None = None
    _cached_library_by_filename: dict[str, bool] | None = None
    _cached_trace_patterns: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())
    _stack_generation: object
    fine_grained_stop: bool = False

    def __init__(
        self,
        python_thread: threading.Thread | _ForeignThread,
        *,
        _locked: bool = False,
    ):
        """
        Create a new Thread object for the given thread. Do not invoke directly;
        use Thread.get() instead.
        """

        self.python_thread = python_thread
        self._current_frame = None
        self._stack_generation = object()
        self.current_exception = None
        self.current_exception_line = None
        self.current_exception_frame = None
        self.is_known_to_adapter = False
        self._announcement: _ThreadAnnouncement | None = None
        self.is_traced = True
        self.return_values: dict[
            str, object
        ] = {}  # Stores return values by function name
        self.step_in_targets: dict[int, tuple[StackFrame, StepInTarget]] = {}
        self.synthetic_frames: list["SyntheticStackFrame"] = []

        # OS identifiers can be reused before an old thread's exit is published.
        # Give each incarnation its own DAP ID so delayed exits cannot alias it.
        self.id = new_dap_id()
        if _locked:
            self._all[self.id] = self
            Thread._index_add(self)
        else:
            with _cvar:
                Thread._sync_index()
                self._all[self.id] = self
                Thread._index_add(self)

    @classmethod
    def _record_ident_index(cls, ident: int, thread_id: int) -> None:
        prev_id = cls._by_ident.get(ident)
        if prev_id is not None and prev_id != thread_id and prev_id in cls._all:
            owners = cls._collided_idents.get(ident)
            if owners is None:
                cls._collided_idents[ident] = [prev_id, thread_id]
            else:
                if thread_id in owners:
                    owners.remove(thread_id)
                owners.append(thread_id)
        cls._by_ident[ident] = thread_id

    @classmethod
    def _remove_ident_index(cls, ident: int, thread_id: int) -> None:
        owners = cls._collided_idents.get(ident)
        if owners is not None:
            owners = [tid for tid in owners if tid != thread_id and tid in cls._all]
            if owners:
                cls._by_ident[ident] = owners[-1]
                if len(owners) > 1:
                    cls._collided_idents[ident] = owners
                else:
                    del cls._collided_idents[ident]
            else:
                del cls._collided_idents[ident]
                if cls._by_ident.get(ident) == thread_id:
                    del cls._by_ident[ident]
        elif cls._by_ident.get(ident) == thread_id:
            del cls._by_ident[ident]
        if cls._placeholder_by_ident.get(ident) == thread_id:
            del cls._placeholder_by_ident[ident]

    @classmethod
    def _index_add(cls, thread: "Thread") -> None:
        pythread = getattr(thread, "python_thread", None)
        old_key = getattr(thread, "_python_thread_key", None)
        old_ident = getattr(thread, "_indexed_ident", None)
        if pythread is None:
            if old_key is not None and cls._by_python_thread.get(old_key) == thread.id:
                del cls._by_python_thread[old_key]
            if old_ident is not None:
                cls._remove_ident_index(old_ident, thread.id)
            thread._python_thread_key = None
            thread._indexed_ident = None
            cls._indexed_count = len(cls._all)
            return
        key = id(pythread)
        ident = pythread.ident
        if (
            old_key is not None
            and old_key != key
            and cls._by_python_thread.get(old_key) == thread.id
        ):
            del cls._by_python_thread[old_key]
        if old_ident is not None and old_ident != ident:
            cls._remove_ident_index(old_ident, thread.id)
        thread._python_thread_key = key
        thread._indexed_ident = ident
        cls._by_python_thread[key] = thread.id
        if ident is not None:
            cls._record_ident_index(ident, thread.id)
            if _is_placeholder_thread(pythread):
                cls._placeholder_by_ident[ident] = thread.id
            elif cls._placeholder_by_ident.get(ident) == thread.id:
                del cls._placeholder_by_ident[ident]
        cls._indexed_count = len(cls._all)

    @classmethod
    def _index_remove(cls, thread: "Thread") -> None:
        old_key = getattr(thread, "_python_thread_key", None)
        if old_key is not None and cls._by_python_thread.get(old_key) == thread.id:
            del cls._by_python_thread[old_key]
        old_ident = getattr(thread, "_indexed_ident", None)
        if old_ident is not None:
            cls._remove_ident_index(old_ident, thread.id)
        if hasattr(thread, "_python_thread_key"):
            thread._python_thread_key = None
        if hasattr(thread, "_indexed_ident"):
            thread._indexed_ident = None
        cls._indexed_count = len(cls._all)

    @classmethod
    def _sync_index(cls) -> None:
        if cls._index_owner is cls._all and len(cls._all) == cls._indexed_count:
            return
        cls._index_owner = cls._all
        cls._by_python_thread = {}
        cls._by_ident = {}
        cls._placeholder_by_ident = {}
        cls._collided_idents = {}
        for thread in cls._all.values():
            pythread = getattr(thread, "python_thread", None)
            if pythread is None:
                thread._python_thread_key = None
                thread._indexed_ident = None
                continue
            key = id(pythread)
            ident = pythread.ident
            thread._python_thread_key = key
            thread._indexed_ident = ident
            cls._by_python_thread[key] = thread.id
            if ident is not None:
                cls._record_ident_index(ident, thread.id)
                if _is_placeholder_thread(pythread):
                    cls._placeholder_by_ident[ident] = thread.id
        cls._indexed_count = len(cls._all)

    def __repr__(self) -> str:
        return f"Thread({self.id})"

    def __getstate__(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
        }

    @property
    def name(self) -> str:
        return self.python_thread.name

    @property
    def current_frame(self) -> FrameType | None:
        """
        The Python frame object corresponding to the topmost stack frame on this thread
        if it is suspended, or None if it is running.
        """
        return self._current_frame

    @current_frame.setter
    def current_frame(self, val: FrameType | None):
        with _cvar:
            self._stack_generation = object()
            self._cached_stack = None
            self._cached_stack_snapshots = None
            self._cached_sources_by_filename = None
            self._cached_library_by_filename = None
            self._current_frame = val

    @classmethod
    def _cached_current(
        cls, python_thread: threading.Thread | _ForeignThread
    ) -> Thread | None:
        cached = getattr(cls._current, "thread", None)
        if (
            cached is not None
            and cached.python_thread is python_thread
            and cls._all.get(cached.id) is cached
        ):
            return cached
        return None

    @classmethod
    def _register_or_update_locked(
        cls,
        python_thread: threading.Thread | _ForeignThread,
        *,
        log_creation: bool = True,
    ) -> tuple["Thread", str | None]:
        cls._sync_index()
        existing_id = cls._by_python_thread.get(id(python_thread))
        if existing_id is not None:
            existing = cls._all.get(existing_id)
            if existing is not None and existing.python_thread is python_thread:
                return existing, None
        placeholder = _is_placeholder_thread(python_thread)
        ident = python_thread.ident
        candidate = None
        if ident is not None:
            cand_id = (
                cls._by_ident.get(ident)
                if placeholder
                else cls._placeholder_by_ident.get(ident)
            )
            if cand_id is not None:
                cand = cls._all.get(cand_id)
                if cand is not None:
                    entry_pythread = getattr(cand, "python_thread", None)
                    if (
                        entry_pythread is not None
                        and entry_pythread.ident == ident
                        and (placeholder or _is_placeholder_thread(entry_pythread))
                    ):
                        candidate = cand
        if candidate is None:
            thread = Thread(python_thread, _locked=True)
            msg = (
                f"DAP {thread} created for Python Thread(ident={ident})"
                if log_creation
                else None
            )
            return thread, msg
        if not placeholder and candidate.python_thread is not python_thread:
            candidate.python_thread = python_thread
            cls._index_add(candidate)
        return candidate, None

    @classmethod
    def from_python_thread(
        self, python_thread: threading.Thread | _ForeignThread | None
    ) -> Thread | None:
        """
        Returns the DAP Thread object corresponding to the given Python thread, or for
        the current Python thread if None, creating it and reporting it to adapter if
        necessary. If the current thread is internal debugpy thread, returns None.
        """
        current = python_thread is None
        if current:
            python_thread = _current_python_thread()
        if python_thread.ident is None:
            return None
        if is_debugpy_thread(python_thread):
            return None
        if current:
            cached = self._cached_current(python_thread)
            if cached is not None:
                cached._announce_if_needed()
                return cached
        log_creation = "info" in log._levels or log.info is not _default_log_info
        with _cvar:
            thread, creation_message = self._register_or_update_locked(
                python_thread, log_creation=log_creation
            )
        # Logging can trigger tracing while holding log._lock, so don't invert
        # that lock order by logging under _cvar.
        if creation_message is not None:
            log.info(creation_message)
        # Call make_known_to_adapter() outside _cvar to avoid deadlocks:
        # send_event acquires channel._lock; other code may hold channel._lock
        # while trying to acquire _cvar, causing ABBA deadlock.
        if current:
            self._current.thread = thread
        thread._announce_if_needed()
        return thread

    @classmethod
    def from_thread_ident(cls, ident: int) -> Thread | None:
        """Resolve a DAP Thread for a parked thread by its ident."""
        active: dict[int, threading.Thread] = getattr(threading, "_active")
        python_thread: threading.Thread | _ForeignThread | None = active.get(ident)
        if python_thread is None:
            python_thread = _ForeignThread(ident)
        return cls.from_python_thread(python_thread)

    def _needs_announcement(self) -> bool:
        adapter = server.adapter()
        announcement = self._announcement
        return (
            self.is_traced
            and adapter is not None
            and (announcement is None or announcement.channel is not adapter.channel)
        )

    def _announce_if_needed(self) -> None:
        if self._needs_announcement():
            self.make_known_to_adapter()

    @classmethod
    def _sync_live_threads_locked(
        cls,
        python_threads: Iterable[threading.Thread],
        *,
        log_creation: bool,
    ) -> tuple[bool, list[str], list[tuple["Thread", _ThreadAnnouncement]]]:
        has_starting = False
        creation_messages: list[str] = []
        to_announce: list[tuple[Thread, _ThreadAnnouncement]] = []
        adapter = server.adapter()
        channel = None if adapter is None else adapter.channel
        for python_thread in python_threads:
            if is_debugpy_thread(python_thread):
                continue
            if python_thread.ident is None:
                has_starting = True
                continue
            thread, msg = cls._register_or_update_locked(
                python_thread, log_creation=log_creation
            )
            if msg is not None:
                creation_messages.append(msg)
            if (
                channel is not None
                and thread.is_traced
                and (
                    thread._announcement is None
                    or thread._announcement.channel is not channel
                )
            ):
                announcement = _ThreadAnnouncement(channel)
                thread._announcement = announcement
                thread.is_known_to_adapter = True
                to_announce.append((thread, announcement))
        return has_starting, creation_messages, to_announce

    @classmethod
    def _can_batch_send_events(cls, channel) -> bool:
        if (
            type(channel) is not JsonMessageChannel
            or "send_event" in channel.__dict__
            or JsonMessageChannel.send_event is not _default_channel_send_event
            or cls._send_thread_event is not _default_send_thread_event
        ):
            return False
        stream = channel.stream
        return (
            type(stream) is JsonIOStream
            and "write_json" not in stream.__dict__
            and JsonIOStream.write_json is _default_stream_write_json
        )

    @classmethod
    def _announce_batch(
        cls, to_announce: list[tuple["Thread", _ThreadAnnouncement]]
    ) -> None:
        if not to_announce:
            return
        channel = to_announce[0][1].channel
        sent_count = 0
        try:
            if len(to_announce) > 1 and cls._can_batch_send_events(channel):
                bodies = [
                    {
                        "reason": "started",
                        "threadId": thread.id,
                        "name": thread.name,
                    }
                    for thread, _ in to_announce
                ]
                try:
                    channel.send_events("thread", bodies)
                    sent_count = len(to_announce)
                except NoMoreMessages as exc:
                    if exc.stream is not channel.stream:
                        raise
                    log.debug(
                        "Thread event discarded after channel {0} closed", channel
                    )
                    channel.close()
            else:
                for thread, announcement in to_announce:
                    if not cls._send_thread_event(
                        announcement.channel,
                        {
                            "reason": "started",
                            "threadId": thread.id,
                            "name": thread.name,
                        },
                    ):
                        break
                    sent_count += 1
        finally:
            exited_after_start: list[tuple[Thread, object]] = []
            with _cvar:
                for idx, (thread, announcement) in enumerate(to_announce):
                    announcement.start_pending = False
                    if idx < sent_count:
                        if announcement.exited:
                            exited_after_start.append((thread, announcement.channel))
                    elif thread._announcement is announcement:
                        thread._announcement = None
                        thread.is_known_to_adapter = False
        for thread, exit_channel in exited_after_start:
            thread._report_exited_to_adapter(exit_channel)

    @classmethod
    def sync_live_threads(
        cls, python_threads: Iterable[threading.Thread] | None = None
    ) -> bool:
        """Register live, traceable Python threads outside _cvar.

        Returns True when at least one non-debugpy thread in threading.enumerate()
        is still starting (ident is None) and cannot be registered yet.
        """
        if _cvar._is_owned():
            raise RuntimeError("Thread sync requires the tracing lock to be released")
        if python_threads is None:
            python_threads = threading.enumerate()
        log_creation = "info" in log._levels or log.info is not _default_log_info
        with _cvar:
            has_starting, creation_messages, to_announce = (
                cls._sync_live_threads_locked(python_threads, log_creation=log_creation)
            )
        for msg in creation_messages:
            log.info(msg)
        if to_announce:
            cls._announce_batch(to_announce)
        return has_starting

    @classmethod
    def has_unregistered_live_threads(cls) -> bool:
        """Return True if any live, traceable Python thread is not in Thread._all."""
        if _cvar._is_owned():
            raise RuntimeError(
                "Thread inspection requires the tracing lock to be released"
            )
        python_threads = threading.enumerate()
        with _cvar:
            cls._sync_index()
            by_py = cls._by_python_thread
            by_ident = cls._by_ident
            ph_by_ident = cls._placeholder_by_ident
            all_threads = cls._all
            for python_thread in python_threads:
                if is_debugpy_thread(python_thread):
                    continue
                ident = python_thread.ident
                if ident is None:
                    return True
                if _is_placeholder_thread(python_thread):
                    tid = by_ident.get(ident)
                    if tid is None:
                        return True
                    entry = all_threads.get(tid)
                    entry_py = (
                        None if entry is None else getattr(entry, "python_thread", None)
                    )
                    if entry_py is None or entry_py.ident != ident:
                        return True
                else:
                    tid = by_py.get(id(python_thread))
                    if tid is not None:
                        entry = all_threads.get(tid)
                        if (
                            entry is not None
                            and getattr(entry, "python_thread", None) is python_thread
                        ):
                            continue
                    ph_tid = ph_by_ident.get(ident)
                    if ph_tid is None:
                        return True
                    ph_entry = all_threads.get(ph_tid)
                    ph_py = (
                        None
                        if ph_entry is None
                        else getattr(ph_entry, "python_thread", None)
                    )
                    if (
                        ph_py is None
                        or ph_py.ident != ident
                        or not _is_placeholder_thread(ph_py)
                    ):
                        return True
        return False

    @classmethod
    def sync_and_prune(cls) -> list["Thread"]:
        """Sync live Python threads, prune exited ones, and return traced DAP threads."""
        if _cvar._is_owned():
            raise RuntimeError(
                "Thread pruning requires the tracing lock to be released"
            )
        python_threads = list(threading.enumerate())
        active_objects = {id(thread) for thread in python_threads}
        internal_idents = {
            thread.ident
            for thread in python_threads
            if is_debugpy_thread(thread)
        }
        log_creation = "info" in log._levels or log.info is not _default_log_info
        dead_placeholders: list[
            tuple[int, Thread, threading.Thread | _ForeignThread]
        ] = []
        probe_candidates: list[tuple[int, Thread, threading.Thread]] = []
        with _cvar:
            has_starting, creation_messages, to_announce = (
                cls._sync_live_threads_locked(python_threads, log_creation=log_creation)
            )
            for thread_id, thread in cls._all.items():
                pythread = getattr(thread, "python_thread", None)
                if pythread is None:
                    continue
                if _is_placeholder_thread(pythread):
                    if pythread.ident in internal_idents:
                        dead_placeholders.append((thread_id, thread, pythread))
                elif (
                    isinstance(pythread, threading.Thread)
                    and id(pythread) not in active_objects
                ):
                    probe_candidates.append((thread_id, thread, pythread))
            steady_traced = (
                [thread for thread in cls._all.values() if thread.is_traced]
                if not to_announce and not dead_placeholders and not probe_candidates
                else None
            )
        for msg in creation_messages:
            log.info(msg)
        if steady_traced is not None:
            return steady_traced
        if to_announce:
            cls._announce_batch(to_announce)
        if dead_placeholders or probe_candidates:
            dead = dead_placeholders + [
                (thread_id, thread, pythread)
                for thread_id, thread, pythread in probe_candidates
                if not pythread.is_alive()
            ]
            if dead:
                cls._retire_dead_threads(
                    dead,
                    python_threads=python_threads,
                    has_starting=has_starting,
                )
        return cls.enumerate()

    @classmethod
    def _retire_dead_threads(
        self,
        dead: list[tuple[int, "Thread", threading.Thread | _ForeignThread]],
        *,
        python_threads: Iterable[threading.Thread],
        has_starting: bool | None,
    ) -> None:
        exited = []
        retired = []
        retired_state = []
        from debugpy.server.tracing import tracer

        has_starting_peers = bool(has_starting)
        if has_starting is None:
            with _cvar:
                has_global_stop = (
                    tracer._stop_coordinator.global_publication is not None
                )
            if has_global_stop:
                has_starting_peers = self.sync_live_threads(python_threads)

        with _cvar:
            self._sync_index()
            for thread_id, thread, python_thread in dead:
                if (
                    self._all.get(thread_id) is not thread
                    or thread.python_thread is not python_thread
                ):
                    continue
                del self._all[thread_id]
                self._index_remove(thread)
                retired.append(thread)
                announcement = thread._announcement
                if announcement is not None:
                    announcement.exited = True
                    if not announcement.start_pending:
                        exited.append((thread, announcement.channel))
            for thread in retired:
                retired_state.append(
                    tracer.forget_thread_locked(
                        thread, has_unregistered_peers=has_starting_peers
                    )
                )
        # User finalizers may need traced peers or acquire debugger locks.
        watch_codes: dict[int, CodeType] = {}
        for references, codes in retired_state:
            references.clear()
            watch_codes.update((id(code), code) for code in codes)
        if retired:
            tracer.on_threads_retired(tuple(watch_codes.values()))
        for thread, channel in exited:
            thread._report_exited_to_adapter(channel)

    @classmethod
    def prune(
        self,
        *,
        python_threads: list[threading.Thread] | None = None,
        has_starting: bool | None = None,
    ):
        """Prune from an untraced debugger thread, never a debuggee callback.

        On Python 3.12, is_alive() can acquire threading's shutdown lock. Even
        outside _cvar it is unsafe in a callback that interrupted its owner.
        """
        if _cvar._is_owned():
            raise RuntimeError(
                "Thread pruning requires the tracing lock to be released"
            )
        with _cvar:
            candidates = [
                (thread.id, thread, pythread)
                for thread in self._all.values()
                if (pythread := getattr(thread, "python_thread", None)) is not None
            ]
        if not candidates:
            return
        # Monitoring can observe a hidden thread before threading publishes its
        # real object. Retire that provisional entry without probing a placeholder.
        if python_threads is None:
            python_threads = threading.enumerate()
        active_objects = {id(thread) for thread in python_threads}
        internal_idents = {
            thread.ident
            for thread in python_threads
            if is_debugpy_thread(thread)
        }
        dead = [
            (thread_id, thread, python_thread)
            for thread_id, thread, python_thread in candidates
            if (
                python_thread.ident in internal_idents
                if _is_placeholder_thread(python_thread)
                # A starting thread can already have an ident while is_alive()
                # still returns False. enumerate() also includes limbo threads.
                else isinstance(python_thread, threading.Thread)
                and id(python_thread) not in active_objects
                and not python_thread.is_alive()
            )
        ]
        if not dead:
            return
        self._retire_dead_threads(
            dead, python_threads=python_threads, has_starting=has_starting
        )

    @classmethod
    def get(self, id: int) -> Union["Thread", None]:
        """
        Finds a thread by its DAP ID. Returns None if ID is unknown.
        """
        with _cvar:
            return self._all.get(id, None)

    @classmethod
    def clear_all(self):
        """
        Forget all known DAP threads.

        Used after os.fork() in the child process: the child inherits the
        parent's thread registry, but its main thread reuses the parent's thread
        ident, so the stale parent Thread objects (with stale frames and step
        state) would otherwise be matched instead of fresh ones being created.
        """
        with _cvar:
            self._all.clear()
            self._by_python_thread.clear()
            self._by_ident.clear()
            self._placeholder_by_ident.clear()
            self._collided_idents.clear()
            self._indexed_count = 0
            self._current = threading.local()

    @classmethod
    def enumerate(self) -> list["Thread"]:
        """
        Returns all running threads in this process.
        """
        with _cvar:
            return [thread for thread in self._all.values() if thread.is_traced]

    def make_known_to_adapter(self):
        """
        If adapter is connected to this process, reports this thread to it via DAP
        "thread" event with "reason":"started" if it hasn't been reported already.
        Returns True if thread is now known to the adapter, and False if there was
        no adapter to report it to.
        """
        # Determine whether we need to report under the lock, but send the event
        # OUTSIDE the lock to avoid deadlocks with adapter channel writes.
        with _cvar:
            if not self.is_traced or self._all.get(self.id) is not self:
                return False
            adapter = server.adapter()
            if adapter is None:
                return False
            if (
                self._announcement is not None
                and self._announcement.channel is adapter.channel
            ):
                return True
            announcement = _ThreadAnnouncement(adapter.channel)
            self._announcement = announcement
            # Mark as known before releasing the lock so no duplicate events are sent
            # even if another thread calls make_known_to_adapter() concurrently.
            self.is_known_to_adapter = True
        # Send the event outside _cvar to avoid deadlocks with adapter channel writes
        # (e.g. send_event acquiring channel._lock while another thread holds
        # channel._lock and tries to acquire _cvar).
        sent = False
        try:
            sent = self._send_thread_event(
                announcement.channel,
                {"reason": "started", "threadId": self.id, "name": self.name},
            )
        finally:
            with _cvar:
                announcement.start_pending = False
                if not sent and self._announcement is announcement:
                    self._announcement = None
                    self.is_known_to_adapter = False
                exited = sent and announcement.exited
        if exited:
            self._report_exited_to_adapter(announcement.channel)
        return sent

    @staticmethod
    def _send_thread_event(channel, body):
        try:
            channel.send_event("thread", body)
        except NoMoreMessages as exc:
            if exc.stream is not channel.stream:
                raise
            log.debug("Thread event discarded after channel {0} closed", channel)
            channel.close()
            return False
        return True

    def _report_exited_to_adapter(self, channel):
        """
        If an adapter is connected, report that this thread has terminated via a
        DAP "thread" event with "reason":"exited". Only meaningful for threads
        that were previously reported as started.
        """
        self._send_thread_event(channel, {"reason": "exited", "threadId": self.id})

    def get_exception_info(self) -> dict | None:
        from debugpy.server.tracing import tracer

        callers: list[_StackFrameSnapshot] = []
        with _cvar:
            exception = self.current_exception
            if exception is None:
                return None

            frame = self._current_frame
            traceback = exception.traceback
            if (
                frame is not None
                and frame is self.current_exception_frame
                and exception.break_mode is ExceptionBreakMode.ALWAYS
                and not exception.is_post_mortem
                and not self.synthetic_frames
                and traceback is not None
            ):
                caller = frame.f_back
                while caller is not None:
                    callers.append(
                        _StackFrameSnapshot(caller, caller.f_lineno, caller.f_lasti)
                    )
                    caller = caller.f_back
            properties = tracer.debugger_properties

        # Reading tb_frame can invoke audit hooks. Ignore historical tracebacks.
        if not callers or traceback is None or traceback.tb_frame is not frame:
            return exception.__getstate__()
        traceback_ids = set()
        tb: TracebackType | None = traceback
        while tb is not None:
            traceback_ids.add(id(tb.tb_frame))
            tb = tb.tb_next
        callers = [
            caller for caller in callers if id(caller.python_frame) not in traceback_ids
        ]

        # A presentation-only prefix keeps the original traceback and its signed
        # formatting limits intact. Prepend callers in outermost-first traceback order.
        details_tb = traceback
        for caller_snapshot in self._generate_stack_trace(
            callers, properties=properties
        ):
            python_frame = caller_snapshot.python_frame
            if python_frame is None or caller_snapshot.source is not None:
                continue
            assert caller_snapshot.lasti is not None
            details_tb = TracebackType(
                details_tb, python_frame, caller_snapshot.lasti, caller_snapshot.line
            )
        return exception.__getstate__(details_traceback=details_tb)

    def get_stack_trace(self) -> list["StackFrame"]:
        """
        Returns a list of StackFrame objects for the current stack of this thread,
        starting with the topmost frame.
        """
        for _ in range(2):
            snapshot = self.snapshot_stack_trace()
            if snapshot is not None:
                stack = snapshot.publish()
                if stack is not None:
                    return stack
        raise ValueError("Thread changed state while collecting its stack")

    def snapshot_stack_trace(self) -> _StackTraceSnapshot | None:
        """Capture request-owned data without publishing frame handles."""
        from debugpy.server.tracing import tracer

        with _cvar:
            properties = tracer.debugger_properties
            generation = self._stack_generation
            python_frame = self._current_frame
            live_snapshot = python_frame is None
            if (
                not live_snapshot
                and getattr(self, "_cached_trace_patterns", ((), ()))
                == properties.trace_patterns
            ):
                if self._cached_stack_snapshots is not None:
                    return _StackTraceSnapshot(
                        self,
                        generation,
                        self._cached_stack_snapshots,
                        live_snapshot=False,
                        cached_stack=self._cached_stack,
                        trace_patterns=properties.trace_patterns,
                        sources_by_filename=self._cached_sources_by_filename,
                        library_by_filename=self._cached_library_by_filename,
                    )
                if self._cached_stack is not None:
                    return _StackTraceSnapshot(
                        self,
                        generation,
                        [frame._snapshot() for frame in self._cached_stack],
                        live_snapshot=False,
                        cached_stack=self._cached_stack,
                        trace_patterns=properties.trace_patterns,
                    )

        if live_snapshot:
            # On a free-threaded build with the GIL genuinely disabled, walking
            # another thread's *live* frame stack (its f_back chain) is a data
            # race: that thread is concurrently pushing/popping/freeing frames,
            # so the walk can read a half-torn or freed frame and crash the whole
            # process (use-after-free). Under the GIL this is safe because the
            # walk holds the GIL and the target thread cannot run meanwhile.
            # There is currently no safe way to snapshot a running thread's stack
            # without the GIL, so refuse rather than risk crashing the debuggee.
            gil_enabled = getattr(sys, "_is_gil_enabled", lambda: True)()
            if not gil_enabled:
                with _cvar:
                    if generation is not self._stack_generation:
                        return None
                raise ValueError("Thread is not suspended")

        snapshot = None
        try:
            if live_snapshot:
                # Sampling can invoke audit hooks, so do it outside the tracing lock.
                # Do not bind the _current_frames() dict to a local (avoids 3.10
                # f_locals cycles without mutating the returned mapping).
                ident = self.python_thread.ident
                python_frame = (
                    None if ident is None else sys._current_frames().get(ident)
                )
            with _cvar:
                if generation is not self._stack_generation:
                    return None
                if python_frame is None:
                    raise ValueError("Thread is not suspended")
                captured = self._capture_stack_trace(python_frame)
            sources_by_filename: dict[str, Source] = {}
            library_by_filename: dict[str, bool] = {}
            snapshot = _StackTraceSnapshot(
                self,
                generation,
                list(
                    self._generate_stack_trace(
                        captured,
                        properties=properties,
                        sources_by_filename=sources_by_filename,
                        library_by_filename=library_by_filename,
                    )
                ),
                live_snapshot=live_snapshot,
                trace_patterns=properties.trace_patterns,
                sources_by_filename=sources_by_filename,
                library_by_filename=library_by_filename,
            )
            return snapshot
        finally:
            if live_snapshot and snapshot is None:
                with _cvar:
                    if generation is self._stack_generation:
                        _retired = StackFrame.invalidate(self, snapshots_only=True)

    def _capture_stack_trace(
        self, python_frame: FrameType | None
    ) -> list[_StackFrameSnapshot]:
        # Only copy frame links and locations here. Filtering and presentation can
        # invoke filesystem, logging, or user code and must run outside _cvar.
        captured = [frame._snapshot() for frame in self.synthetic_frames]
        exception = self.current_exception
        fine_grained = self.fine_grained_stop
        if (
            exception is not None
            and exception.exception is not None
            and exception.break_mode
            in (ExceptionBreakMode.UNHANDLED, ExceptionBreakMode.USER_UNHANDLED)
            and exception.traceback is not None
        ):
            entries = []
            tb = exception.traceback
            while tb is not None:
                entries.append(tb)
                tb = tb.tb_next
            occurrences: dict[int, int] = {}
            for entry in reversed(entries):
                frame_id = id(entry.tb_frame)
                occurrence = occurrences.get(frame_id, 0)
                occurrences[frame_id] = occurrence + 1
                captured.append(
                    _StackFrameSnapshot(
                        entry.tb_frame,
                        entry.tb_lineno,
                        entry.tb_lasti,
                        occurrence=occurrence,
                        force_include=exception.force_post_mortem,
                    )
                )
            if exception.is_post_mortem:
                return captured
            traceback_ids = {id(entry.tb_frame) for entry in entries}
            python_frame = entries[-1].tb_frame.f_back
            while python_frame is not None:
                if id(python_frame) not in traceback_ids:
                    captured.append(
                        _StackFrameSnapshot(
                            python_frame,
                            python_frame.f_lineno,
                            python_frame.f_lasti if fine_grained else None,
                        )
                    )
                python_frame = python_frame.f_back
            return captured

        selected_frame = python_frame
        while python_frame is not None:
            line = python_frame.f_lineno
            lasti = None
            if exception is not None and python_frame is selected_frame:
                if self.current_exception_line is not None:
                    line = self.current_exception_line
                tb = exception.traceback
                while tb is not None:
                    if tb.tb_frame is python_frame and tb.tb_lineno == line:
                        lasti = tb.tb_lasti
                        break
                    tb = tb.tb_next
            if lasti is None and fine_grained:
                lasti = python_frame.f_lasti
            captured.append(_StackFrameSnapshot(python_frame, line, lasti))
            python_frame = python_frame.f_back
        return captured

    def _generate_stack_trace(
        self,
        captured: list[_StackFrameSnapshot],
        *,
        properties=None,
        sources_by_filename: dict[str, Source] | None = None,
        library_by_filename: dict[str, bool] | None = None,
    ) -> Generator[_StackFrameSnapshot, None, None]:
        from debugpy.server import api
        from debugpy.server.filtering import get_files_filtering
        from debugpy.server.frameworks import source_for_code
        from debugpy.server.tracing import tracer
        from debugpy.server.tracing.decisions import is_frame_filtered_out

        if properties is None:
            properties = tracer.debugger_properties
        just_my_code = api._config.get("justMyCode", True)
        filtering = get_files_filtering()
        has_trace_patterns = properties.has_trace_patterns
        has_filters = filtering.has_filters
        has_module_filters = filtering.has_module_filters
        show_console_entry = just_my_code and api._config.get("stopOnEntry", False)
        log_info = "info" in log._levels or log.info is not _default_log_info
        internal_by_filename: dict[str, bool] = {}
        if library_by_filename is None:
            library_by_filename = {}
        # Key by id(code): CodeType.__eq__ ignores co_filename, and captured
        # keeps every python_frame.f_code alive for the duration of this pass.
        by_code: dict[int, tuple[bool, Source | None, bool | None]] = {}
        for frame in captured:
            python_frame = frame.python_frame
            if python_frame is None:
                if frame.source is None or not properties.excludes_path(
                    frame.source.path
                ):
                    yield frame
                continue
            code = python_frame.f_code
            filename = code.co_filename
            if frame.force_include or (
                show_console_entry
                and tracer._matches_console_script_entry(self, python_frame)
                and (
                    not has_filters
                    or filtering.frame_exclude_by_rule(python_frame) is not True
                )
            ):
                if has_trace_patterns and properties.excludes_path(
                    _resolve_stack_source(filename, sources_by_filename).path
                ):
                    continue
                template_source = source_for_code(code)
                if template_source is not None:
                    if properties.excludes_path(template_source.path):
                        continue
                    frame.source = template_source
                    frame.lasti = None
                else:
                    is_internal = internal_by_filename.get(filename)
                    if is_internal is None:
                        is_internal = internal_by_filename[filename] = (
                            is_internal_python_frame(python_frame)
                        )
                    if is_internal:
                        continue
                if log_info:
                    log.info(
                        "{0}: stack frame in {1}:{2}",
                        self,
                        filename,
                        frame.line,
                    )
                yield frame
                continue

            code_id = id(code)
            code_info = by_code.get(code_id)
            if code_info is None:
                excluded = False
                template_source = None
                cached_is_lib: bool | None = None
                if has_trace_patterns and properties.excludes_path(
                    _resolve_stack_source(filename, sources_by_filename).path
                ):
                    excluded = True
                else:
                    template_source = source_for_code(code)
                    if template_source is not None:
                        if properties.excludes_path(template_source.path):
                            excluded = True
                        elif (
                            has_filters
                            and not has_module_filters
                            and filtering.exclude_by_rule(filename) is True
                        ):
                            excluded = True
                    else:
                        is_internal = internal_by_filename.get(filename)
                        if is_internal is None:
                            is_internal = internal_by_filename[filename] = (
                                is_internal_python_frame(python_frame)
                            )
                        if is_internal:
                            excluded = True
                        elif not has_module_filters:
                            path_rule = (
                                filtering.exclude_by_rule(filename)
                                if has_filters
                                else None
                            )
                            if path_rule is None and just_my_code:
                                if is_annotate_code(code):
                                    cached_is_lib = True
                                else:
                                    cached_is_lib = library_by_filename.get(filename)
                                    if cached_is_lib is None:
                                        cached_is_lib = library_by_filename[
                                            filename
                                        ] = is_library_frame(python_frame)
                            excluded = is_frame_filtered_out(
                                is_internal_frame=False,
                                is_library_frame=bool(cached_is_lib),
                                just_my_code=just_my_code,
                                rule_excluded=path_rule,
                            )
                code_info = by_code[code_id] = (
                    excluded,
                    template_source,
                    cached_is_lib,
                )
            else:
                excluded, template_source, cached_is_lib = code_info

            if excluded:
                continue
            if template_source is not None:
                frame.source = template_source
                frame.lasti = None
                if (
                    has_module_filters
                    and filtering.frame_exclude_by_rule(python_frame) is True
                ):
                    continue
            elif has_module_filters:
                rule_excluded = filtering.frame_exclude_by_rule(python_frame)
                is_lib = False
                if rule_excluded is None and just_my_code:
                    if is_annotate_code(code):
                        is_lib = True
                    else:
                        is_lib = library_by_filename.get(filename)
                        if is_lib is None:
                            is_lib = library_by_filename[filename] = (
                                is_library_frame(python_frame)
                            )
                    frame.is_library = is_lib
                if is_frame_filtered_out(
                    is_internal_frame=False,
                    is_library_frame=is_lib,
                    just_my_code=just_my_code,
                    rule_excluded=rule_excluded,
                ):
                    continue
            elif cached_is_lib is not None:
                frame.is_library = cached_is_lib
            if log_info:
                log.info(
                    "{0}: stack frame in {1}:{2}",
                    self,
                    filename,
                    frame.line,
                )
            yield frame
        if log_info:
            log.info("{0}: End stack trace.", self)


_default_send_thread_event = Thread._send_thread_event


class _StackFrameSnapshot:
    """Request-owned display data that survives handle invalidation."""

    def __init__(
        self,
        python_frame: FrameType | None,
        line: int,
        lasti: int | None = None,
        *,
        occurrence: int = 0,
        force_include: bool = False,
        frame: StackFrame | None = None,
        source: Source | None = None,
        name: str | None = None,
        is_library: bool | None = None,
    ):
        self.python_frame = python_frame
        self.line = line
        self.lasti = lasti
        self.occurrence = occurrence
        self.force_include = force_include
        self.frame = frame
        self.source = source
        self.name = name
        self.is_library = is_library

    def to_dap(
        self,
        format_options: dict,
        *,
        sources_by_filename: dict[str, Source] | None = None,
        library_by_filename: dict[str, bool] | None = None,
    ) -> dict:
        python_frame = self.python_frame
        if python_frame is None:
            return {
                "name": self.name,
                "source": self.source,
                "line": self.line,
                "column": 1,
            }

        if self.source is None:
            self.source = _resolve_stack_source(
                python_frame.f_code.co_filename, sources_by_filename
            )
        source, display_line, mapped = self.source.map_to_client(self.line)
        location = {"line": self.line, "column": 1}
        if mapped:
            location["line"] = display_line
        elif self.lasti is not None:
            location = frame_location(python_frame.f_code, self.lasti, self.line)
        name = python_frame.f_code.co_name
        if format_options.get("module"):
            module_name = python_frame.f_globals.get("__name__", "")
            if module_name:
                name = f"{module_name}.{name}"
        if format_options.get("line"):
            name = f"{name}: {display_line}"

        # Instruction references require a separately defined lifetime and protocol.
        state = {"name": name, "source": source, **location}
        if self.source.template_id is None:
            is_lib = self.is_library
            if is_lib is None:
                if is_annotate_code(python_frame.f_code):
                    is_lib = True
                elif library_by_filename is not None:
                    filename = python_frame.f_code.co_filename
                    is_lib = library_by_filename.get(filename)
                    if is_lib is None:
                        is_lib = library_by_filename[filename] = is_library_frame(
                            python_frame
                        )
                else:
                    is_lib = is_library_frame(python_frame)
                self.is_library = is_lib
            if is_lib:
                state["presentationHint"] = "subtle"
        return state


class _StackTraceSnapshot:
    def __init__(
        self,
        thread: Thread,
        generation: object,
        frames: list[_StackFrameSnapshot],
        *,
        live_snapshot: bool,
        cached_stack: list[StackFrame] | None = None,
        trace_patterns: tuple[tuple[str, ...], tuple[str, ...]] = ((), ()),
        sources_by_filename: dict[str, Source] | None = None,
        library_by_filename: dict[str, bool] | None = None,
    ):
        self.thread = thread
        self.generation = generation
        self.frames = frames
        self.live_snapshot = live_snapshot
        self.cached_stack = cached_stack
        self.trace_patterns = trace_patterns
        self.sources_by_filename = (
            {} if sources_by_filename is None else sources_by_filename
        )
        self.library_by_filename = (
            {} if library_by_filename is None else library_by_filename
        )

    def publish_slice(
        self, start_frame: int, stop_frame: int
    ) -> list[StackFrame] | None:
        retired: list[object] = []
        with _cvar:
            if self.generation is not self.thread._stack_generation:
                return None
            total = len(self.frames)
            start = max(0, min(start_frame, total))
            stop = max(start, min(stop_frame, total))
            if (
                not self.live_snapshot
                and self.cached_stack is not None
                and len(self.cached_stack) == total
            ):
                stack_slice = self.cached_stack[start:stop]
                for frame, snapshot in zip(
                    stack_slice, islice(self.frames, start, stop)
                ):
                    if frame._source is None and snapshot.source is not None:
                        frame._source = snapshot.source
                if self.thread._cached_stack_snapshots is None:
                    self.thread._cached_stack_snapshots = self.frames
                    self.thread._cached_sources_by_filename = self.sources_by_filename
                    self.thread._cached_library_by_filename = self.library_by_filename
                    self.thread._cached_trace_patterns = self.trace_patterns
                return stack_slice

            StackFrame._sync_index()
            stack_slice: list[StackFrame] = []
            for snapshot in islice(self.frames, start, stop):
                frame = snapshot.frame
                if frame is None or (
                    snapshot.python_frame is not None
                    and (
                        StackFrame._all.get(frame.id) is not frame
                        or frame.python_frame is None
                    )
                ):
                    assert snapshot.python_frame is not None
                    frame = StackFrame._from_python_frame_locked(
                        self.thread,
                        snapshot.python_frame,
                        line=snapshot.line,
                        lasti=snapshot.lasti,
                        occurrence=snapshot.occurrence,
                        live_snapshot=self.live_snapshot,
                    )
                if not self.live_snapshot:
                    snapshot.frame = frame
                if frame._source is None and snapshot.source is not None:
                    frame._source = snapshot.source
                stack_slice.append(frame)

            if self.live_snapshot:
                keep: list[StackFrame] = list(stack_slice)
                thread_ids = StackFrame._by_thread.get(id(self.thread))
                if thread_ids:
                    slice_ids = {frame.id for frame in stack_slice}
                    extra_live: list[StackFrame] = []
                    for fid in thread_ids:
                        if fid in slice_ids:
                            continue
                        existing = StackFrame._all.get(fid)
                        if (
                            existing is not None
                            and existing.thread is self.thread
                            and existing._live_snapshot
                            and existing.python_frame is not None
                        ):
                            extra_live.append(existing)
                    if extra_live:
                        active_keys = {
                            (id(entry.python_frame), entry.occurrence)
                            for entry in self.frames
                            if entry.python_frame is not None
                        }
                        for existing in extra_live:
                            if (
                                id(existing.python_frame),
                                existing._occurrence,
                            ) in active_keys:
                                keep.append(existing)
                # Retired values can run user finalizers; keep them alive until
                # this function has released the tracing lock.
                retired.extend(
                    StackFrame.invalidate(self.thread, keep=keep, snapshots_only=True)
                )
            else:
                if self.thread._cached_stack_snapshots is not self.frames:
                    retired.append(self.thread._cached_stack_snapshots)
                    self.thread._cached_stack_snapshots = self.frames
                self.thread._cached_sources_by_filename = self.sources_by_filename
                self.thread._cached_library_by_filename = self.library_by_filename
                self.thread._cached_trace_patterns = self.trace_patterns
                if start == 0 and stop == total:
                    if self.thread._cached_stack is not stack_slice:
                        retired.append(self.thread._cached_stack)
                        self.thread._cached_stack = stack_slice
                elif self.thread._cached_stack is not None and (
                    len(self.thread._cached_stack) != total
                    or any(entry.frame is None for entry in self.frames)
                ):
                    retired.append(self.thread._cached_stack)
                    self.thread._cached_stack = None
            return stack_slice

    def publish(self) -> list[StackFrame] | None:
        if (
            not self.live_snapshot
            and self.cached_stack is not None
            and len(self.cached_stack) == len(self.frames)
        ):
            with _cvar:
                if self.generation is not self.thread._stack_generation:
                    return None
                for frame, snapshot in zip(self.cached_stack, self.frames):
                    if frame._source is None and snapshot.source is not None:
                        frame._source = snapshot.source
                self.thread._cached_stack = self.cached_stack
                if self.thread._cached_stack_snapshots is None:
                    self.thread._cached_stack_snapshots = self.frames
                    self.thread._cached_sources_by_filename = self.sources_by_filename
                    self.thread._cached_library_by_filename = self.library_by_filename
                self.thread._cached_trace_patterns = self.trace_patterns
                return self.cached_stack
        return self.publish_slice(0, len(self.frames))


class StackFrame:
    """
    Represents a DAP StackFrame object. Instances must never be created directly;
    use StackFrame.from_python_frame() instead.
    """

    id: int

    thread: Thread
    python_frame: FrameType

    _source: Source | None
    _scopes: list[Scope]
    _live_snapshot: bool = False
    _thread_key: int | None = None
    _lookup_key: tuple[int, int, int, bool] | None = None

    _all: ClassVar[dict[int, "StackFrame"]] = {}
    _index_owner: ClassVar[dict[int, "StackFrame"] | None] = None
    _by_key: ClassVar[dict[tuple[int, int, int, bool], int]] = {}
    _by_thread: ClassVar[dict[int, set[int]]] = {}
    _indexed_count: ClassVar[int] = 0

    # Defaults for direct serialization. stackTrace uses request-local options.
    _format_options: ClassVar[dict] = {}

    def __init__(
        self,
        thread: Thread,
        python_frame: FrameType,
        line: int | None = None,
        lasti: int | None = None,
        *,
        occurrence: int = 0,
        live_snapshot: bool = False,
        _register: bool = True,
    ):
        """
        Create a new StackFrame object for the given thread and frame object. Do not
        invoke directly; use StackFrame.from_python_frame() instead.
        """
        self.id = new_dap_id()
        self.thread = thread
        self.python_frame = python_frame
        self._occurrence = occurrence
        self._live_snapshot = live_snapshot
        self._line = line
        self._lasti = lasti
        self._source = None
        self._scopes = None
        self.step_in_targets: list[StepInTarget] | None = None
        self.step_in_target_offset: int | None = None
        if _register:
            self._register()

    @classmethod
    def _frame_key(cls, frame: "StackFrame") -> tuple[int, int, int, bool] | None:
        if frame.python_frame is None:
            return None
        return (
            id(frame.thread),
            id(frame.python_frame),
            frame._occurrence,
            frame._live_snapshot,
        )

    @classmethod
    def _index_add(cls, frame: "StackFrame") -> None:
        registry = StackFrame
        thread_key = id(frame.thread)
        lookup_key = registry._frame_key(frame)
        frame._thread_key = thread_key
        frame._lookup_key = lookup_key
        thread_ids = registry._by_thread.get(thread_key)
        if thread_ids is None:
            thread_ids = set()
            registry._by_thread[thread_key] = thread_ids
        if frame.id not in thread_ids:
            thread_ids.add(frame.id)
            registry._indexed_count += 1
        if lookup_key is not None:
            registry._by_key[lookup_key] = frame.id

    @classmethod
    def _index_remove(cls, frame: "StackFrame") -> None:
        registry = StackFrame
        thread_key = getattr(frame, "_thread_key", id(frame.thread))
        thread_ids = registry._by_thread.get(thread_key)
        if thread_ids is not None and frame.id in thread_ids:
            thread_ids.remove(frame.id)
            registry._indexed_count -= 1
            if not thread_ids:
                del registry._by_thread[thread_key]
        lookup_key = getattr(frame, "_lookup_key", None)
        if lookup_key is not None and registry._by_key.get(lookup_key) == frame.id:
            del registry._by_key[lookup_key]

    @classmethod
    def _sync_index(cls) -> None:
        registry = StackFrame
        if (
            registry._index_owner is registry._all
            and len(registry._all) == registry._indexed_count
        ):
            return
        registry._index_owner = registry._all
        registry._by_key = {}
        registry._by_thread = {}
        registry._indexed_count = 0
        for frame in registry._all.values():
            registry._index_add(frame)

    def _register(self) -> None:
        with _cvar:
            registry = StackFrame
            registry._sync_index()
            registry._all[self.id] = self
            registry._index_add(self)

    @classmethod
    def discard(cls, frame: "StackFrame") -> bool:
        with _cvar:
            registry = StackFrame
            registry._sync_index()
            if registry._all.get(frame.id) is not frame:
                return False
            del registry._all[frame.id]
            registry._index_remove(frame)
            return True

    def __getstate__(self) -> dict:
        snapshot = self._snapshot()
        state = snapshot.to_dap(self._format_options)
        if self._source is None:
            self._source = snapshot.source
        return {"id": self.id, **state}

    def _snapshot(self) -> _StackFrameSnapshot:
        with _cvar:
            python_frame = self.python_frame
            if python_frame is None:
                raise ValueError("Stack frame is no longer available")
            lasti = self._lasti
            if lasti is None and getattr(self.thread, "fine_grained_stop", False):
                lasti = python_frame.f_lasti
            return _StackFrameSnapshot(
                python_frame,
                python_frame.f_lineno if self._line is None else self._line,
                lasti,
                occurrence=self._occurrence,
                frame=self,
                source=self._source,
            )

    def __repr__(self) -> str:
        result = f"StackFrame({self.id}, {self.python_frame}"
        if is_internal_python_frame(self.python_frame):
            result += ", internal=True"
        result += ")"
        return result

    @property
    def line(self) -> int:
        return self.python_frame.f_lineno if self._line is None else self._line

    def source(self) -> Source:
        if self._source is None:
            # No need to sync this since all instances created from the same path
            # are equivalent for all purposes.
            self._source = Source(self.python_frame.f_code.co_filename)
        return self._source

    @classmethod
    def _from_python_frame_locked(
        cls,
        thread: Thread,
        python_frame: FrameType,
        line: int | None = None,
        lasti: int | None = None,
        *,
        occurrence: int = 0,
        live_snapshot: bool = False,
    ) -> "StackFrame":
        registry = StackFrame
        key = (id(thread), id(python_frame), occurrence, live_snapshot)
        frame_id = registry._by_key.get(key)
        if frame_id is not None:
            frame = registry._all.get(frame_id)
            if (
                frame is not None
                and frame.thread is thread
                and frame.python_frame is python_frame
                and frame._occurrence == occurrence
                and frame._live_snapshot == live_snapshot
            ):
                frame._line = line
                frame._lasti = lasti
                return frame
        frame = StackFrame(
            thread,
            python_frame,
            line=line,
            lasti=lasti,
            occurrence=occurrence,
            live_snapshot=live_snapshot,
            _register=False,
        )
        registry._all[frame.id] = frame
        registry._index_add(frame)
        return frame

    @classmethod
    def from_python_frame(
        cls,
        thread: Thread,
        python_frame: FrameType,
        line: int | None = None,
        lasti: int | None = None,
        *,
        occurrence: int = 0,
        live_snapshot: bool = False,
    ) -> "StackFrame":
        with _cvar:
            StackFrame._sync_index()
            return cls._from_python_frame_locked(
                thread,
                python_frame,
                line=line,
                lasti=lasti,
                occurrence=occurrence,
                live_snapshot=live_snapshot,
            )

    @classmethod
    def get(self, id: int) -> "StackFrame":
        return self._all.get(id, None)

    def scopes(self) -> list[Scope]:
        if self._scopes is None:
            # Merge return values into locals if showReturnValue is enabled (default True)
            from debugpy.server import api

            show_return_value = api._config.get("showReturnValue", True)

            # In Python 3.13+, f_locals is a FrameLocalsProxy that provides live
            # read/write access to local variables (PEP 667). We use it directly.
            locals_storage = self.python_frame.f_locals

            # Return values need special handling - they can't be added to the
            # FrameLocalsProxy (which only accepts valid local variable names).
            # We pass them separately to the Scope.
            return_values = {}
            if show_return_value and self.thread.return_values:
                return_values = {
                    f"(return) {name}": value
                    for name, value in self.thread.return_values.items()
                }

            self._scopes = [
                Scope(self, "local", locals_storage, return_values),
                Scope(self, "global", self.python_frame.f_globals),
            ]
        return self._scopes

    def evaluate(self, source: str, mode: evaluation.EvaluationMode = "eval") -> object:
        globals_dict = self.python_frame.f_globals
        locals_dict = self.python_frame.f_locals
        # Nested scopes created by the evaluated code - list/set/dict
        # comprehensions, generator expressions and lambdas - resolve free
        # variables through the global namespace, not the enclosing locals.
        # When globals and locals are distinct (as they are inside a function
        # frame), an expression like `[t for t in xs if local_var]` would raise
        # NameError for `local_var`. Merging locals into a copy of globals makes
        # those names visible to nested scopes while still letting the top-level
        # code (and exec write-back) use the real f_locals.
        # See https://github.com/microsoft/debugpy/issues/1236.
        if locals_dict is globals_dict:
            eval_globals = globals_dict
        else:
            eval_globals = dict(globals_dict)
            eval_globals.update(locals_dict)
        try:
            return evaluation.evaluate(
                source, eval_globals, locals_dict, mode, frame=self.python_frame
            )
        finally:
            # Keep the original f_locals reference, including partial assignments
            # made before an evaluation error, and flush it back to fast locals.
            pycompat.sync_locals_to_frame(self.python_frame)

    @classmethod
    def for_thread(cls, thread: Thread) -> tuple["StackFrame", ...]:
        with _cvar:
            cls._sync_index()
            thread_ids = cls._by_thread.get(id(thread))
            if not thread_ids:
                return ()
            return tuple(
                frame
                for frame_id in tuple(thread_ids)
                if (frame := cls._all.get(frame_id)) is not None
                and frame.thread is thread
                and not frame._live_snapshot
            )

    @classmethod
    def invalidate(
        cls,
        thread: Thread,
        *,
        keep: Iterable["StackFrame"] = (),
        snapshots_only: bool = False,
        preserve_payload: "StackFrame | None" = None,
    ) -> list[object]:
        retired: list[object] = []
        with _cvar:
            registry = StackFrame
            registry._sync_index()
            if not snapshots_only:
                thread._stack_generation = object()
                retired.append(getattr(thread, "_cached_stack", None))
                retired.append(getattr(thread, "_cached_stack_snapshots", None))
                thread._cached_stack = None
                thread._cached_stack_snapshots = None
                thread._cached_sources_by_filename = None
                thread._cached_library_by_filename = None
            keep_ids = {frame.id for frame in keep}
            thread_ids = registry._by_thread.get(id(thread))
            frames = []
            if thread_ids is not None:
                for frame_id in tuple(thread_ids):
                    if frame_id in keep_ids:
                        continue
                    frame = registry._all.get(frame_id)
                    if (
                        frame is not None
                        and frame.thread is thread
                        and (not snapshots_only or frame._live_snapshot)
                    ):
                        frames.append(frame)
            if not keep_ids and not snapshots_only:
                retired.extend(thread.step_in_targets.values())
                thread.step_in_targets.clear()
            else:
                invalid_ids = {frame.id for frame in frames}
                for target_id, target in tuple(thread.step_in_targets.items()):
                    if target[0].id in invalid_ids:
                        retired.append(target)
                        del thread.step_in_targets[target_id]
            retired.extend(VariableContainer.invalidate(*frames))
            adapter = server.adapter()
            memory = getattr(adapter, "_memory", None)
            if memory is not None:
                memory.revoke_frames(frame.id for frame in frames)
            for frame in frames:
                retired.append(frame)
                del registry._all[frame.id]
                registry._index_remove(frame)
                retired.append(getattr(frame, "step_in_targets", None))
                frame.step_in_targets = None
                frame.step_in_target_offset = None
                # Work already on the application thread may still use the
                # wrapper, but no client can look up its retired handle.
                if frame is not preserve_payload:
                    retired.extend(frame._release_payload())
        return retired

    def _release_payload(self) -> list[object]:
        retired = [self.python_frame, self._scopes]
        self.python_frame = None
        self._scopes = None
        return retired

    def finish_retired_work(self) -> list[object]:
        # Serialization may have allocated result containers after the resume.
        return [*VariableContainer.invalidate(self), *self._release_payload()]


class SyntheticStackFrame(StackFrame):
    """A stack frame for non-Python code (e.g., Django/Jinja2 templates).

    Unlike StackFrame, this does not require a real Python frame object.
    It is used to present template files in the call stack with their
    own source location, name, and variable context.
    """

    def __init__(
        self,
        thread: Thread,
        source_path: str | Source,
        line: int,
        name: str,
        variables: dict[str, object] | None = None,
        *,
        template_location: TemplateLocation | None = None,
    ):
        self.id = new_dap_id()
        self.thread = thread
        self.python_frame = None
        self._source = (
            source_path if isinstance(source_path, Source) else Source(source_path)
        )
        self._scopes = None
        self._line = line
        self._name = name
        self._variables = variables or {}
        self._template_location = template_location
        self._register()

    @property
    def template_location(self) -> TemplateLocation | None:
        """Optional execution origin captured before resume invalidates this frame."""
        return self._template_location

    @override
    def __getstate__(self) -> dict:
        return {
            "id": self.id,
            "name": self._name,
            "source": self._source,
            "line": self._line,
            "column": 1,
        }

    @override
    def _snapshot(self) -> _StackFrameSnapshot:
        return _StackFrameSnapshot(
            None, self._line, frame=self, source=self._source, name=self._name
        )

    @override
    def __repr__(self) -> str:
        return f"SyntheticStackFrame({self.id}, {self._source}:{self._line}, {self._name!r})"

    @property
    @override
    def line(self) -> int:
        return self._line

    @override
    def source(self) -> Source:
        return self._source

    @override
    def scopes(self) -> list:
        if self._scopes is None:
            self._scopes = [Scope(self, "local", self._variables)]
        return self._scopes

    @override
    def evaluate(self, source: str, mode: evaluation.EvaluationMode = "eval") -> object:
        return evaluation.evaluate(source, {}, self._variables, mode)
