# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""sys.monitoring-based tracing engine for Python 3.12+.

Encapsulates all sys.monitoring API calls so that the Tracer class
contains only shared debugger logic.  A future SettraceEngine will
provide the same interface for Python 3.10-3.11.
"""

from __future__ import annotations

import os
import stat
import sys
import sysconfig
import threading
from _thread import _count as _raw_thread_count, get_ident as _real_get_ident
from collections.abc import Callable, Iterable
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from sys import monitoring
from types import CodeType, FrameType, TracebackType
from typing import TYPE_CHECKING, NamedTuple, TypeVar
from weakref import WeakValueDictionary

from debugpy.common import log
from debugpy.common.typing import override
from debugpy.common.util import is_debugpy_thread
from debugpy.server import frameworks
from debugpy.server.tracing import pycompat
from debugpy.server.tracing._state import _cvar, _monitoring_lock, defer_until_unlocked
from debugpy.server.tracing.breakpoints import Breakpoint, FunctionBreakpoint
from debugpy.server.tracing.engine import TracingEngine
from debugpy.server.tracing.frame_classification import is_internal_python_filename
from debugpy.server.tracing.frames import Source

if TYPE_CHECKING:
    from debugpy.server.tracing.tracer import _CodeTracingInfo

_T = TypeVar("_T")


class _CodeRegistryLock:
    """Avoid a generator frame that can detach callers from live stack samples."""

    def __init__(self, engine: MonitoringEngine):
        self._engine = engine
        self._previous_state: object = None

    def __enter__(self) -> WeakValueDictionary[int, CodeType]:
        # Weak registry operations must not re-enter tracing.
        self._previous_state = self._engine.suspend_current_thread_tracing()
        try:
            _cvar.__enter__()
        except BaseException:
            self._engine.resume_current_thread_tracing(self._previous_state)
            raise
        return self._engine._codes

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            _cvar.__exit__(exc_type, exc_value, traceback)
        finally:
            self._engine.resume_current_thread_tracing(self._previous_state)


class _EventDemand(NamedTuple):
    global_events: int
    step_events: int
    activation: object | None
    entry_lines: bool
    gil_enabled: bool
    global_data_names: frozenset[str]
    stop_entry_lines: bool


class _BreakpointCoverage(NamedTuple):
    installation: object
    bindings: object
    options: object
    framework: object


class _DataCoverage(NamedTuple):
    installation: object
    token: object
    names: frozenset[str]
    options: object


class _DiscoveryResult(NamedTuple):
    codes: list[CodeType]
    complete: bool


class _PeerSample(NamedTuple):
    active_idents: tuple[int, ...]
    non_main_active_idents: frozenset[int]
    main_ident: int | None
    raw_thread_count: int


class _CreatedFileInfo(NamedTuple):
    source: Source | None
    internal: bool
    excluded: bool
    has_file_breakpoints: bool
    volatile_breakpoint_path: bool


_LIVE_CODE_SUPPORTED = (
    sys.implementation.name == "cpython"
    and sys.version_info[:2] in {(3, 14), (3, 15)}
    # Older 3.14 patches skip frozen objects in PyUnstable_GC_VisitObjects.
    and sys.version_info[:3] >= (3, 14, 8)
    and bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
    and sys.platform in {"win32", "linux", "darwin"}
)
_GIL_PINNED_ON = getattr(sys.flags, "gil", None) == 1


def _snapshot_live_code() -> list[CodeType]:
    from debugpy.server.tracing import _live_code

    return _live_code.snapshot_codes()


def _set_code_watcher(
    callback: Callable[[CodeType], object] | None,
) -> bool:
    try:
        from debugpy.server.tracing import _live_code
    except ImportError:
        return False
    setter = getattr(_live_code, "set_code_watcher", None)
    if setter is None:
        return False
    try:
        return bool(setter(callback))
    except RuntimeError:
        return False


_DEFAULT_SNAPSHOT_LIVE_CODE = _snapshot_live_code
_DEFAULT_SOURCE = Source


def _snapshot_live_code_by_filename() -> dict[str, list[CodeType]]:
    if _snapshot_live_code is _DEFAULT_SNAPSHOT_LIVE_CODE:
        from debugpy.server.tracing import _live_code

        snapshot_by_filename = getattr(_live_code, "snapshot_codes_by_filename", None)
        if snapshot_by_filename is not None:
            return snapshot_by_filename()
    grouped: dict[str, list[CodeType]] = {}
    for code in _snapshot_live_code():
        grouped.setdefault(code.co_filename, []).append(code)
    return grouped


def _is_fixed_non_breakpoint_windows_path(
    filename: str,
    bp_normcases: frozenset[str],
    resolved_dirs: dict[str, bool],
) -> bool:
    """Verify a Windows path is canonical, regular, non-reparse, and breakpoint-free.

    Results are scoped strictly to a single discovery snapshot. Any symlink,
    junction, subst drive, 8.3 short name, UNC/extended path, relative or
    non-normalized spelling, missing file, or active breakpoint path returns
    False so the caller falls back to full Source(filename) resolution.
    """
    if (
        type(filename) is not str
        or filename.startswith("\\\\")
        or os.path.normcase(filename) in bp_normcases
    ):
        return False
    drive, _ = os.path.splitdrive(filename)
    if not drive or not os.path.isabs(filename):
        return False
    try:
        if os.path.normpath(filename) != filename:
            return False
    except ValueError:
        return False
    parent, name = os.path.split(filename)
    if not name or "~" in name or ":" in name or name.endswith((" ", ".")):
        return False
    canonical_parent = resolved_dirs.get(parent)
    if canonical_parent is None:
        try:
            resolved_parent = str(Path(parent).resolve())
        except (OSError, RuntimeError, ValueError):
            canonical_parent = False
        else:
            canonical_parent = os.path.normcase(resolved_parent) == os.path.normcase(
                parent
            )
        resolved_dirs[parent] = canonical_parent
    if not canonical_parent:
        return False
    try:
        info = os.lstat(filename)
    except (OSError, ValueError):
        return False
    return (
        stat.S_ISREG(info.st_mode)
        and not stat.S_ISLNK(info.st_mode)
        and getattr(info, "st_reparse_tag", 0) == 0
    )


class MonitoringEngine(TracingEngine):
    """sys.monitoring-based tracing engine for Python 3.12+."""

    _STEP_LOCAL_EVENTS = monitoring.events.PY_RETURN | monitoring.events.PY_YIELD
    _LOCAL_UNWIND = sys.version_info >= (3, 15)
    supports_data_breakpoints = (
        sys.implementation.name == "cpython"
        and sys.version_info[:2] in {(3, 12), (3, 13), (3, 14), (3, 15)}
        and (
            not sysconfig.get_config_var("Py_GIL_DISABLED")
            or sys.version_info[:2] in {(3, 14), (3, 15)}
        )
    )

    def __init__(self, tracer):
        self._tracer = tracer
        self._thread_state = threading.local()
        # Equal-but-distinct code objects have independent monitoring masks.
        self._codes: WeakValueDictionary[int, CodeType] = WeakValueDictionary()
        self._applied_demand: tuple[object, _EventDemand] | None = None
        self._refresh_request = object()
        # A GIL that can be enabled temporarily (during extension imports)
        # cannot make returning DISABLE safe for the lifetime of this tool.
        self._live_code_supported = _LIVE_CODE_SUPPORTED and not _GIL_PINNED_ON
        self._installed = False
        self._code_watcher_active = False
        self._installation = object()
        self._coverage: tuple[_BreakpointCoverage, bool] | None = None
        self._data_coverage: tuple[_DataCoverage, bool] | None = None
        self._created_file_cache: (
            tuple[
                tuple[object, object, object],
                dict[str, _CreatedFileInfo],
                dict[str, bool],
            ]
            | None
        ) = None
        self._volatile_code = False
        self._stop_entry_lines = False
        self._stop_entry_code_ids: set[int] = set()
        self._step_code_ids: set[int] = set()

    @override
    def uses_stop_entry_lines(self) -> bool:
        return self._stop_entry_lines

    def _locked_codes(self) -> _CodeRegistryLock:
        return _CodeRegistryLock(self)

    @override
    def install(self) -> None:
        self._installation = object()
        self._coverage = None
        self._data_coverage = None
        self._created_file_cache = None
        self._volatile_code = False
        try:
            monitoring.use_tool_id(monitoring.DEBUGGER_ID, "debugpy")
        except ValueError:
            # The tool id is already registered for this process. This happens
            # after os.fork(), where the child inherits the parent's tool id
            # registration. Reuse it rather than failing to install.
            pass
        trace_line = self._tracer._trace_line
        trace_start = self._tracer._trace_py_start
        trace_resume = self._tracer._trace_py_resume
        trace_throw = self._tracer._trace_py_throw
        if sysconfig.get_config_var("Py_GIL_DISABLED"):
            trace_line = partial(
                trace_line,
                activate_breakpoint_code=self._activate_breakpoint_code,
                allow_disable=not self._live_code_supported,
            )
        if self._live_code_supported:
            trace_start, trace_resume, trace_throw = (
                self._tracer._make_selective_entry_callbacks(self._arm_code_on_entry)
            )
        trace_funcs = {
            monitoring.events.LINE: trace_line,
            monitoring.events.INSTRUCTION: self._tracer._trace_instruction,
            monitoring.events.PY_START: trace_start,
            monitoring.events.PY_RESUME: trace_resume,
            monitoring.events.PY_RETURN: self._tracer._trace_py_return,
            monitoring.events.PY_YIELD: self._tracer._trace_py_yield,
            monitoring.events.PY_THROW: trace_throw,
            monitoring.events.PY_UNWIND: self._tracer._exception_handler.handle_py_unwind,
            monitoring.events.RAISE: self._tracer._exception_handler.handle_raise,
            monitoring.events.RERAISE: self._tracer._exception_handler.handle_reraise,
        }
        for event, func in trace_funcs.items():
            monitoring.register_callback(monitoring.DEBUGGER_ID, event, func)
        self._installed = True
        self._code_watcher_active = self._live_code_supported and _set_code_watcher(
            self._on_code_created
        )

    @override
    def shutdown(self) -> None:
        with self.suppress_current_thread_tracing():
            gate = (
                _monitoring_lock
                if self._live_code_supported and self._installed
                else nullcontext()
            )
            with gate:
                if self._code_watcher_active:
                    _set_code_watcher(None)
                    self._code_watcher_active = False
                self._created_file_cache = None
                self._coverage = None
                self._data_coverage = None
                self._installed = False
                self._installation = object()
                self._refresh_request = object()
                self._shutdown_events()

    def _shutdown_events(self) -> None:
        monitoring.set_events(monitoring.DEBUGGER_ID, 0)
        with self._locked_codes() as registry:
            codes = list(registry.values())
            registry.clear()
            self._applied_demand = None
            self._stop_entry_lines = False
            self._stop_entry_code_ids.clear()
            self._step_code_ids.clear()
            self._tracer._sync_active_skip_codes()
        for code in codes:
            monitoring.set_local_events(monitoring.DEBUGGER_ID, code, 0)

    @override
    def disable_inherited_tracing(self) -> None:
        sys.settrace(None)
        if self._code_watcher_active:
            _set_code_watcher(None)
            self._code_watcher_active = False
        self._created_file_cache = None
        try:
            monitoring.set_events(monitoring.DEBUGGER_ID, 0)
        except ValueError:
            # The tool may not have been allocated before the fork.
            pass
        self._installed = False
        self._installation = object()

    @override
    def on_execution_state_changed(self) -> None:
        self.enable_breakpointed_code_tracing()

    @override
    def on_data_breakpoints_changed(
        self, codes: Iterable[CodeType], *, globals_changed: bool = False
    ) -> None:
        previous = self.suspend_current_thread_tracing()
        try:
            for code in codes:
                self._enable_non_step_code_tracing(code)
            if globals_changed or not self._LOCAL_UNWIND:
                self.on_execution_state_changed()
        finally:
            self.resume_current_thread_tracing(previous)

    @override
    def on_trace_patterns_changed(self) -> None:
        self.on_breakpoints_changed()

    @override
    def prepare_breakpoint_change(self) -> bool:
        if not (
            self._live_code_supported and self._installed and self._tracer._started
        ):
            return False
        events = monitoring.events
        return self._add_global_events(
            events.LINE | events.PY_START | events.PY_RESUME | events.PY_THROW
        )

    @override
    def on_breakpoints_changed(self) -> None:
        if not (self._live_code_supported and self._installed):
            super().on_breakpoints_changed()
            return
        self._tracer._invalidate_code_info()
        self._refresh_breakpoint_tracing(None, refresh_bindings=True)

    def _snapshot_live_discovery(
        self,
        *,
        discover_bp: bool,
        check_paths: bool,
        data_names: frozenset[str],
    ) -> tuple[_DiscoveryResult | None, _DiscoveryResult | None]:
        try:
            codes_by_filename = _snapshot_live_code_by_filename()
        except (ImportError, MemoryError, OverflowError) as exc:
            log.warning(
                "Keeping global tracing fallback: live code discovery failed: {0}",
                exc,
            )
            return (
                _DiscoveryResult([], False) if discover_bp else None,
                _DiscoveryResult([], False) if data_names else None,
            )

        bp_result: _DiscoveryResult | None = None
        if discover_bp:
            # A relative filename may acquire a different meaning after chdir,
            # even if no breakpoint is bound to it at the time of the snapshot.
            complete = check_paths
            matching = []
            use_windows_fast_path = os.name == "nt" and Source is _DEFAULT_SOURCE
            bp_normcases = (
                Breakpoint.breakpoint_source_normcases()
                if use_windows_fast_path
                else frozenset()
            )
            resolved_dirs: dict[str, bool] = {}
            for filename, file_codes in codes_by_filename.items():
                if use_windows_fast_path and _is_fixed_non_breakpoint_windows_path(
                    filename, bp_normcases, resolved_dirs
                ):
                    continue
                try:
                    source = Source(filename)
                except ValueError:
                    # Code can use a filename the host filesystem cannot decode.
                    log.debug(
                        "Keeping global breakpoint tracing for invalid filename: {0!r}",
                        filename,
                    )
                    complete = False
                    continue
                if (
                    complete
                    and not source.has_fixed_breakpoint_path()
                    and not (
                        is_internal_python_filename(
                            filename, unresolved_is_internal=False
                        )
                        and source.has_fixed_breakpoint_path(internal=True)
                    )
                ):
                    log.debug(
                        "Keeping global breakpoint tracing for ambiguous filename: {0}",
                        filename,
                    )
                    complete = False
                if Breakpoint.has_breakpoints_in(source):
                    for code in file_codes:
                        if Breakpoint.has_breakpoints_in_code(source, code):
                            matching.append(code)
            bp_result = _DiscoveryResult(matching, complete)

        data_result: _DiscoveryResult | None = None
        if data_names:
            watches = self._tracer._data_breakpoints
            data_matching = [
                code
                for filename, file_codes in codes_by_filename.items()
                if not is_internal_python_filename(
                    filename, unresolved_is_internal=False
                )
                for code in file_codes
                if watches.watches_global_names(code, data_names)
            ]
            data_result = _DiscoveryResult(data_matching, True)

        return bp_result, data_result

    def _mark_volatile_code(self, filename: str) -> None:
        if self._volatile_code or not Breakpoint._all:
            return
        if defer_until_unlocked(self._mark_volatile_code, filename):
            return
        with self.suppress_current_thread_tracing(), _monitoring_lock:
            # Code created after the initial snapshot can introduce a
            # relative or aliased path. Before it runs, retain LINE and
            # entry fallback events for the rest of the session.
            if self._installed and self._tracer._started and Breakpoint._all:
                self._volatile_code = True
                with _cvar:
                    self._refresh_request = object()
                events = monitoring.events
                self._add_global_events(
                    events.LINE | events.PY_START | events.PY_RESUME | events.PY_THROW
                )
                log.debug(
                    "Keeping global breakpoint tracing for ambiguous filename: {0}",
                    filename,
                )

    def _classify_created_filename(self, filename: str) -> _CreatedFileInfo:
        tracer = self._tracer
        cache_key = (
            self._installation,
            Breakpoint._binding_token,
            tracer._breakpoint_path_token,
        )
        cached_state = self._created_file_cache
        if cached_state is None or cached_state[0] != cache_key:
            by_filename: dict[str, _CreatedFileInfo] = {}
            resolved_dirs: dict[str, bool] = {}
            self._created_file_cache = (cache_key, by_filename, resolved_dirs)
        else:
            by_filename, resolved_dirs = cached_state[1], cached_state[2]
            existing = by_filename.get(filename)
            if existing is not None:
                return existing
            if len(by_filename) >= 8192:
                by_filename = {}
                resolved_dirs = {}
                self._created_file_cache = (cache_key, by_filename, resolved_dirs)

        internal = is_internal_python_filename(filename, unresolved_is_internal=False)
        properties = tracer._debugger_properties
        if (
            os.name == "nt"
            and Source is _DEFAULT_SOURCE
            and not properties.has_trace_patterns
            and _is_fixed_non_breakpoint_windows_path(
                filename, Breakpoint.breakpoint_source_normcases(), resolved_dirs
            )
        ):
            info = _CreatedFileInfo(None, internal, False, False, False)
            by_filename[filename] = info
            return info

        try:
            source = Source(filename)
        except ValueError:
            return _CreatedFileInfo(None, internal, False, False, True)

        volatile = not source.has_fixed_breakpoint_path(internal=internal)
        excluded = not internal and properties.excludes_path(source.path)
        has_file_bps = (
            not internal and not excluded and Breakpoint.has_breakpoints_in(source)
        )
        info = _CreatedFileInfo(source, internal, excluded, has_file_bps, volatile)
        if not volatile:
            by_filename[filename] = info
        return info

    def _on_code_created(self, code: CodeType) -> None:
        tracer = self._tracer
        if not self._installed or not tracer._started or sys.is_finalizing():
            return
        watches = tracer._data_breakpoints
        global_names = watches.active_global_names()
        if not Breakpoint._all and not global_names:
            return
        previous = self.suspend_current_thread_tracing()
        try:
            file_info = self._classify_created_filename(code.co_filename)
            if file_info.volatile_breakpoint_path:
                self._mark_volatile_code(code.co_filename)
            if file_info.internal or file_info.excluded:
                return
            needs_bp = (
                file_info.has_file_breakpoints
                and file_info.source is not None
                and Breakpoint.has_breakpoints_in_code(file_info.source, code)
            )
            needs_data = bool(global_names) and watches.watches_global_names(
                code, global_names
            )
            if needs_bp or needs_data:
                self._enable_non_step_code_tracing(code)
        finally:
            self.resume_current_thread_tracing(previous)

    def _arm_code_on_entry(self, code: CodeType, info: _CodeTracingInfo) -> None:
        if info.volatile_breakpoint_path:
            self._mark_volatile_code(code.co_filename)

        self._tracer._arm_code_on_entry(code, info)

    def _coverage_key_locked(self) -> _BreakpointCoverage:
        return _BreakpointCoverage(
            self._installation,
            Breakpoint._binding_token,
            self._tracer._breakpoint_path_token,
            frameworks.get_active_framework(),
        )

    def _data_coverage_key_locked(self) -> _DataCoverage:
        watches = self._tracer._data_breakpoints
        return _DataCoverage(
            self._installation,
            watches.global_watch_token,
            watches.active_global_names(),
            self._tracer._breakpoint_path_token,
        )

    def _refresh_selective_events(
        self, frame: FrameType | None, *, refresh_bindings: bool
    ) -> None:
        with _monitoring_lock:
            if not self._installed:
                return
            with _cvar:
                demand = self._requested_event_demand_locked()
                if demand is None:
                    return
                bp_key = self._coverage_key_locked()
                discover_bp = (
                    refresh_bindings
                    and bool(Breakpoint._all)
                    and (self._coverage is None or self._coverage[0] != bp_key)
                )
                check_paths = Breakpoint._code_only_bindings and not self._volatile_code
                data_key = self._data_coverage_key_locked()
                discover_data = bool(data_key.names) and (
                    self._data_coverage is None or self._data_coverage[0] != data_key
                )
            if not discover_bp and not discover_data:
                self._refresh_events(frame, selective=True)
                return
            # Keep entry/resume/throw and fallback LINE/INSTRUCTION live during discovery.
            self._add_global_events(demand.global_events)

        bp_discovery, data_discovery = self._snapshot_live_discovery(
            discover_bp=discover_bp,
            check_paths=check_paths,
            data_names=data_key.names if discover_data else frozenset(),
        )

        with _monitoring_lock:
            with _cvar:
                if not self._tracer._started:
                    return
                bp_valid = discover_bp and self._coverage_key_locked() == bp_key
                data_valid = (
                    discover_data and self._data_coverage_key_locked() == data_key
                )
                if not bp_valid and not data_valid:
                    return
                apply_bp = bp_valid and (
                    self._coverage is None or self._coverage[0] != bp_key
                )
                apply_data = data_valid and (
                    self._data_coverage is None or self._data_coverage[0] != data_key
                )
            if apply_bp and bp_discovery is not None:
                for code in bp_discovery.codes:
                    self._enable_code_tracing(code)
                with _cvar:
                    self._coverage = (bp_key, bp_discovery.complete)
            if apply_data and data_discovery is not None:
                for code in data_discovery.codes:
                    self._enable_code_tracing(code)
                with _cvar:
                    self._data_coverage = (data_key, data_discovery.complete)
            del bp_discovery, data_discovery
            self._refresh_events(frame, selective=True)

    @staticmethod
    def _add_global_events(events: int) -> bool:
        current = monitoring.get_events(monitoring.DEBUGGER_ID)
        if events & ~current:
            monitoring.set_events(monitoring.DEBUGGER_ID, current | events)
            return True
        return False

    @staticmethod
    def _set_global_events(events: int) -> None:
        if monitoring.get_events(monitoring.DEBUGGER_ID) != events:
            monitoring.set_events(monitoring.DEBUGGER_ID, events)

    def _sample_active_thread_idents(
        self,
    ) -> tuple[int, ...] | _PeerSample | None:
        # Must be called outside _cvar: sys._current_frames() fires a sys.audit event.
        tracer = self._tracer
        if (
            not tracer._started
            or tracer._pause_requested
            or tracer._breakpoint_requested
            or not tracer._has_active_stop()
        ):
            return None
        if pycompat.is_gil_enabled():
            return tuple(sys._current_frames())
        active_map = getattr(threading, "_active")
        limbo = getattr(threading, "_limbo", None)
        raw_before = _raw_thread_count()
        try:
            active_snapshot = (
                dict.copy(active_map) if type(active_map) is dict else dict(active_map)
            )
            limbo_busy = bool(limbo)
        except RuntimeError:
            return None
        raw_after = _raw_thread_count()
        if limbo_busy or raw_before != raw_after:
            return None
        active_idents = tuple(active_snapshot)
        main_ident = getattr(threading.main_thread(), "ident", None)
        non_main = frozenset(ident for ident in active_idents if ident != main_ident)
        return _PeerSample(active_idents, non_main, main_ident, raw_after)

    def _has_unsuspended_peer_locked(
        self, active_sample: tuple[int, ...] | _PeerSample | None
    ) -> bool:
        if active_sample is None:
            return True
        tracer = self._tracer
        if (
            tracer._threads_allowed_to_run_while_stopped
            or tracer._stop_coordinator.temporary_permissions
            or threading.get_ident is not _real_get_ident
        ):
            return True
        suspended_idents = {
            ident
            for thread in tracer._suspended_thread_tokens
            if (ident := getattr(getattr(thread, "python_thread", None), "ident", None))
            is not None
        }
        active_idents = (
            active_sample.active_idents
            if isinstance(active_sample, _PeerSample)
            else active_sample
        )
        active = getattr(threading, "_active")
        for ident in active_idents:
            if ident in suspended_idents:
                continue
            python_thread = active.get(ident)
            if is_debugpy_thread(python_thread):
                continue
            return True
        if isinstance(active_sample, _PeerSample):
            non_main_suspended = (
                suspended_idents - {active_sample.main_ident}
                if active_sample.main_ident is not None
                else suspended_idents
            )
            accounted_non_main = len(
                active_sample.non_main_active_idents | non_main_suspended
            )
            if active_sample.raw_thread_count > accounted_non_main:
                return True
        return False

    def _refresh_events(
        self, frame: FrameType | None, *, selective: bool = False
    ) -> None:
        tracer = self._tracer
        repair = False
        while True:
            active_idents = self._sample_active_thread_idents()
            with _cvar:
                if not repair:
                    self._refresh_request = object()
                request = self._refresh_request
                cache = tracer._code_info_cache
                demand = self._requested_event_demand_locked(active_idents)
                if demand is None:
                    return
                previous_cache, previous = self._applied_demand or (None, demand)
                if self._stop_entry_lines != demand.stop_entry_lines:
                    self._stop_entry_lines = demand.stop_entry_lines
                    tracer._sync_active_skip_codes()
                clear_stop_lines = not demand.stop_entry_lines and bool(
                    self._stop_entry_code_ids
                )
                retired_stop_ids: set[int] = set()
                if clear_stop_lines:
                    retired_stop_ids = set(self._stop_entry_code_ids)
                    self._stop_entry_code_ids.clear()
                step_changed = demand.step_events != previous.step_events
                retired_step_ids: set[int] = set()
                if not demand.step_events and self._step_code_ids:
                    retired_step_ids = set(self._step_code_ids)
                    self._step_code_ids.clear()
                elif step_changed and self._step_code_ids:
                    retired_step_ids = set(self._step_code_ids)
                bindings_changed = cache is not previous_cache
                data_globals_changed = (
                    demand.global_data_names != previous.global_data_names
                )
                gained_global_data = bool(
                    demand.global_data_names - previous.global_data_names
                )
                if selective:
                    # Only scan the calling thread on a free-threaded build.
                    scan_frames = (
                        frame is not None and self._needs_breakpoint_fallback_locked()
                    )
                    scan_data_frames = False
                else:
                    scan_frames = (
                        bindings_changed
                        or frame is not None
                        or repair
                        or demand.gil_enabled != previous.gil_enabled
                    )
                    scan_data_frames = bool(demand.global_data_names) and (
                        data_globals_changed
                        or bindings_changed
                        or frame is not None
                        or repair
                        or demand.gil_enabled != previous.gil_enabled
                    )
                line_event = monitoring.events.LINE
                gained_global_lines = (
                    demand.global_events & ~previous.global_events & line_event
                )
                lost_global_lines = (
                    previous.global_events & ~demand.global_events & line_event
                )
                can_have_disabled_locations = demand.gil_enabled or not (
                    self._live_code_supported and self._installed
                )
                restart = (
                    not selective
                    and can_have_disabled_locations
                    and (
                        scan_frames
                        or scan_data_frames
                        or gained_global_data
                        or demand.step_events & ~previous.step_events
                        or (
                            demand.activation is not None
                            and demand.activation is not previous.activation
                        )
                        or (demand.entry_lines and not previous.entry_lines)
                        or (demand.stop_entry_lines and not previous.stop_entry_lines)
                        or gained_global_lines
                    )
                )
                if restart:
                    # In-flight entry callbacks must not disable events after we re-arm.
                    tracer._event_refresh_token = object()

            self._set_global_events(demand.global_events)
            if bindings_changed or data_globals_changed or repair:
                with self._locked_codes() as registry:
                    codes = list(registry.values())
                for code in codes:
                    self._enable_code_tracing(code)
            elif retired_step_ids or retired_stop_ids:
                target_ids = retired_step_ids | retired_stop_ids
                with self._locked_codes() as registry:
                    codes = [
                        code
                        for code_id in target_ids
                        if (code := registry.get(code_id)) is not None
                    ]
                for code in codes:
                    self._enable_code_tracing(code)
            if scan_frames or (not selective and lost_global_lines):
                self._arm_active_breakpoints(frame, volatile_only=not scan_frames)
            if scan_data_frames:
                self._arm_active_data_watches(frame)
            if restart:
                monitoring.restart_events()

            verify_idents = self._sample_active_thread_idents()
            with _cvar:
                if (
                    request is self._refresh_request
                    and cache is tracer._code_info_cache
                    and demand == self._requested_event_demand_locked(verify_idents)
                ):
                    # Selective coverage is published separately from execution demand.
                    if selective or frame is None:
                        self._applied_demand = (cache, demand)
                    return
            # An out-of-order writer may have changed instrumentation without
            # publishing its demand. Restore it even if the snapshot now agrees.
            repair = True

    def _arm_active_breakpoints(
        self, frame: FrameType | None, *, volatile_only: bool
    ) -> None:
        if not Breakpoint._all or (frame is None and not pycompat.is_gil_enabled()):
            return
        roots: list[FrameType] = []
        active: FrameType | None = None
        seen: set[int] = set()
        try:
            roots = list(sys._current_frames().values()) if frame is None else [frame]
            for active in roots:
                while active is not None:
                    code = active.f_code
                    code_id = id(code)
                    if code_id not in seen:
                        seen.add(code_id)
                        # When global LINE coverage drops, an already-running relative
                        # or generated source may have become bound since its entry.
                        if (
                            not volatile_only
                            or not self._tracer._is_stable_code_filename(
                                code.co_filename
                            )
                        ) and self._tracer._code_tracing_info(code).line_breakpoints:
                            self._enable_non_step_code_tracing(code)
                    active = active.f_back
        finally:
            roots.clear()
            active = None

    def _arm_active_data_watches(self, frame: FrameType | None) -> None:
        watches = self._tracer._data_breakpoints
        if not watches.has_active_globals() or (
            frame is None and not pycompat.is_gil_enabled()
        ):
            return
        roots: list[FrameType] = []
        active: FrameType | None = None
        seen: set[int] = set()
        try:
            roots = list(sys._current_frames().values()) if frame is None else [frame]
            for active in roots:
                while active is not None:
                    code = active.f_code
                    code_id = id(code)
                    if code_id not in seen:
                        seen.add(code_id)
                        if watches.watches(code):
                            self._enable_non_step_code_tracing(code)
                    active = active.f_back
        finally:
            roots.clear()
            active = None

    def _needs_global_data_fallback_locked(
        self, names: frozenset[str], gil_enabled: bool
    ) -> bool:
        if not names:
            return False
        if self._live_code_supported and self._installed:
            covered = self._data_coverage
            return (
                covered is None
                or not covered[1]
                or covered[0] != self._data_coverage_key_locked()
            )
        return not gil_enabled

    def _requested_event_demand_locked(
        self, active_idents: tuple[int, ...] | _PeerSample | None = None
    ) -> _EventDemand | None:
        tracer = self._tracer
        if not tracer._started:
            return None
        events = step_events = 0
        stepping = bool(tracer._steps)
        global_data_names = tracer._data_breakpoints.active_global_names()
        gil_enabled = pycompat.is_gil_enabled()
        selective_code_watcher = (
            self._live_code_supported and self._installed and self._code_watcher_active
        )
        bp_needs_entry = bool(Breakpoint._all) and (
            not selective_code_watcher or self._needs_breakpoint_fallback_locked()
        )
        data_needs_entry = bool(global_data_names) and (
            not selective_code_watcher
            or self._needs_global_data_fallback_locked(global_data_names, gil_enabled)
        )
        if stepping:
            step_events = self._STEP_LOCAL_EVENTS | monitoring.events.LINE
            if tracer._has_instruction_step():
                step_events |= monitoring.events.INSTRUCTION
        if stepping or FunctionBreakpoint._all or bp_needs_entry or data_needs_entry:
            events |= monitoring.events.PY_START
        if stepping or bp_needs_entry or data_needs_entry:
            events |= monitoring.events.PY_RESUME | monitoring.events.PY_THROW
        if tracer._exception_handler.needs_raise_events:
            events |= monitoring.events.RAISE | monitoring.events.RERAISE
        if (
            stepping
            or tracer._exception_handler.needs_uncaught_events
            or (not self._LOCAL_UNWIND and tracer._data_breakpoints.has_live_targets())
        ):
            events |= monitoring.events.PY_UNWIND
        explicit_suspension = tracer._pause_requested or tracer._breakpoint_requested
        active_stop = tracer._has_active_stop()
        suspension_lines = explicit_suspension or (
            active_stop and self._has_unsuspended_peer_locked(active_idents)
        )
        entry_lines = tracer._entry_requested()
        framework = frameworks.get_active_framework()
        needs_fallback = (
            (self._live_code_supported and self._installed) or not gil_enabled
        ) and self._needs_breakpoint_fallback_locked()
        if (
            suspension_lines
            or entry_lines
            or needs_fallback
            # Jinja bindings can depend on the frame's namespace, not just its code.
            or (
                hasattr(framework, "breakpoint_location")
                and any(bp.is_template for bp in Breakpoint._all.values())
            )
        ):
            events |= monitoring.events.LINE
        stop_entry_lines = active_stop and not (events & monitoring.events.LINE)
        if stop_entry_lines:
            events |= (
                monitoring.events.PY_START
                | monitoring.events.PY_RESUME
                | monitoring.events.PY_THROW
            )
        if self._needs_global_data_fallback_locked(global_data_names, gil_enabled):
            events |= monitoring.events.INSTRUCTION
        activation = (
            tracer._event_rearm_token
            if stepping or suspension_lines or stop_entry_lines
            else None
        )
        return _EventDemand(
            events,
            step_events,
            activation,
            entry_lines,
            gil_enabled,
            global_data_names,
            stop_entry_lines,
        )

    def _needs_breakpoint_fallback_locked(self) -> bool:
        covered = self._coverage
        return bool(Breakpoint._all) and (
            self._volatile_code
            or not Breakpoint._code_only_bindings
            or covered is None
            or not covered[1]
            or covered[0] != self._coverage_key_locked()
        )

    def _activate_breakpoint_code(self, code: CodeType) -> None:
        events = monitoring.get_local_events(monitoring.DEBUGGER_ID, code)
        if not events & monitoring.events.LINE or (
            not events & monitoring.events.INSTRUCTION
            and self._tracer._needs_instruction_events(code)
        ):
            self.enable_code_tracing(code)

    def _requested_local_events(self, code: CodeType) -> int:
        tracer = self._tracer
        info = tracer._code_tracing_info(code)
        if info.internal:
            return 0
        stepping = bool(tracer._steps) and id(code) in self._step_code_ids
        events = self._STEP_LOCAL_EVENTS if stepping else 0
        if tracer._data_breakpoints.tracks(code):
            events |= monitoring.events.PY_RETURN
            if self._LOCAL_UNWIND:
                events |= monitoring.events.PY_UNWIND
        if not info.excluded:
            if stepping or info.line_breakpoints:
                events |= monitoring.events.LINE
            needs_instruction = (
                tracer._needs_instruction_events(code)
                if "_needs_instruction_events" in tracer.__dict__
                else tracer._needs_instruction_events(code, stepping=stepping)
            )
            if needs_instruction or tracer._data_breakpoints.watches(code):
                events |= monitoring.events.INSTRUCTION
        if (
            not (events & monitoring.events.LINE)
            and self._stop_entry_lines
            and id(code) in self._stop_entry_code_ids
        ):
            events |= monitoring.events.LINE
        return events

    @override
    def enable_stop_entry_code_tracing(self, code: CodeType) -> None:
        if not self._stop_entry_lines:
            return
        if self._live_code_supported and self._installed:
            if defer_until_unlocked(self.enable_stop_entry_code_tracing, code):
                return
            with self.suppress_current_thread_tracing(), _monitoring_lock:
                with _cvar:
                    if not self._stop_entry_lines:
                        return
                    self._stop_entry_code_ids.add(id(code))
                self._enable_code_tracing(code)
        else:
            with _cvar:
                if not self._stop_entry_lines:
                    return
                self._stop_entry_code_ids.add(id(code))
            self._enable_code_tracing(code)

    def _enable_non_step_code_tracing(self, code: CodeType) -> None:
        if (
            type(self).enable_code_tracing is not MonitoringEngine.enable_code_tracing
            or "enable_code_tracing" in self.__dict__
        ):
            self.enable_code_tracing(code)
            return
        if self._live_code_supported and self._installed:
            if defer_until_unlocked(self._enable_non_step_code_tracing, code):
                return
            with self.suppress_current_thread_tracing(), _monitoring_lock:
                self._enable_code_tracing(code)
        else:
            self._enable_code_tracing(code)

    @override
    def enable_code_tracing(self, code: CodeType) -> None:
        for_step = bool(self._tracer._steps)
        if self._live_code_supported and self._installed:
            if defer_until_unlocked(self.enable_code_tracing, code):
                return
            with self.suppress_current_thread_tracing(), _monitoring_lock:
                self._enable_code_tracing(code, for_step=for_step)
        else:
            self._enable_code_tracing(code, for_step=for_step)

    @override
    def enable_frames_tracing(self, frames: Iterable[FrameType]) -> None:
        if (
            type(self).enable_frame_tracing is not TracingEngine.enable_frame_tracing
            or "enable_frame_tracing" in self.__dict__
            or type(self).enable_code_tracing
            is not MonitoringEngine.enable_code_tracing
            or "enable_code_tracing" in self.__dict__
        ):
            super().enable_frames_tracing(frames)
            return
        seen: set[int] = set()
        codes: list[CodeType] = []
        for frame in frames:
            code = frame.f_code
            code_id = id(code)
            if code_id not in seen:
                seen.add(code_id)
                codes.append(code)
        if not codes:
            return
        self._enable_codes_tracing(tuple(codes))

    def _enable_codes_tracing(self, codes: tuple[CodeType, ...]) -> None:
        for_step = bool(self._tracer._steps)
        if self._live_code_supported and self._installed:
            if defer_until_unlocked(self._enable_codes_tracing, codes):
                return
            with self.suppress_current_thread_tracing(), _monitoring_lock:
                for code in codes:
                    self._enable_code_tracing(code, for_step=for_step)
        else:
            for code in codes:
                self._enable_code_tracing(code, for_step=for_step)

    def _enable_code_tracing(self, code: CodeType, *, for_step: bool = False) -> None:
        code_id = id(code)
        if (
            for_step
            and self._tracer._steps
            and not self._tracer._code_tracing_info(code).internal
        ):
            with _cvar:
                if self._tracer._steps:
                    self._step_code_ids.add(code_id)
        while True:
            if not self._tracer._started:
                return
            events = self._requested_local_events(code)
            # Unchanged mask writes still stop the world on free-threaded Python.
            if monitoring.get_local_events(monitoring.DEBUGGER_ID, code) != events:
                if events:
                    with self._locked_codes() as registry:
                        registry[code_id] = code
                monitoring.set_local_events(monitoring.DEBUGGER_ID, code, events)
            elif events and code_id not in self._codes:
                with self._locked_codes() as registry:
                    registry[code_id] = code
            if not events:
                with self._locked_codes() as registry:
                    registry.pop(code_id, None)
                    self._step_code_ids.discard(code_id)
            elif not self._tracer._steps and code_id in self._step_code_ids:
                with self._locked_codes():
                    self._step_code_ids.discard(code_id)
            if events == self._requested_local_events(code):
                return

    @override
    def enable_all_code_tracing(self) -> None:
        # The pause request follows this hook with on_execution_state_changed().
        # Global LINE events reach existing frames without walking their stacks.
        pass

    @override
    def enable_caller_code_tracing(self, frame: FrameType) -> None:
        # A manual breakpoint, like a pause, enables global LINE events.
        pass

    @override
    def enable_breakpointed_code_tracing(self, frame: FrameType | None = None) -> None:
        self._refresh_breakpoint_tracing(frame)

    def _refresh_breakpoint_tracing(
        self, frame: FrameType | None, *, refresh_bindings: bool = False
    ) -> None:
        selective = self._live_code_supported and self._installed
        if selective:
            if defer_until_unlocked(
                partial(
                    self._refresh_breakpoint_tracing, refresh_bindings=refresh_bindings
                ),
                frame,
            ):
                return
        previous = self.suspend_current_thread_tracing()
        applied = False
        try:
            if selective:
                self._refresh_selective_events(frame, refresh_bindings=refresh_bindings)
            else:
                self._refresh_events(frame)
            applied = True
        finally:
            try:
                if not applied:
                    # Some masks may have been written before the refresh failed.
                    with _cvar:
                        self._applied_demand = None
            finally:
                self.resume_current_thread_tracing(previous)

    @override
    def suspend_current_thread_tracing(self) -> object:
        previous_state = getattr(self._thread_state, "suspended", False)
        self._thread_state.suspended = True
        return previous_state

    @override
    def resume_current_thread_tracing(self, previous_state: object) -> None:
        self._thread_state.suspended = bool(previous_state)

    @override
    def is_current_thread_tracing_suspended(self) -> bool:
        return getattr(self._thread_state, "suspended", False)

    @override
    def run_with_tracing(self, callback: Callable[[], _T]) -> _T:
        previous_state = getattr(self._thread_state, "suspended", False)
        self._thread_state.suspended = False
        try:
            return sys.call_tracing(callback, ())
        finally:
            self._thread_state.suspended = previous_state

    @property
    @override
    def disable_value(self) -> object:
        return monitoring.DISABLE
