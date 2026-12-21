# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Breakpoint domain types.

Breakpoint and FunctionBreakpoint plus the predicates that decorate them --
Condition, HitCondition, LogMessage. These own the global breakpoint registries
(guarded by the shared _cvar) and the hit/condition/logpoint evaluation logic.
Re-exported from debugpy.server.tracing.
"""

from __future__ import annotations

import ast
import os
import re
import threading
from collections import defaultdict
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import CodeType, FrameType
from typing import TYPE_CHECKING, Any, ClassVar

from debugpy import server
from debugpy.server import source_code
from debugpy.common import log
from debugpy.common.messaging import JsonIOError, NoMoreMessages
from debugpy.server.tracing._state import (
    _cvar,
    _invalidate_breakpoint_bindings,
    _on_breakpoints_changed,
    changing_breakpoint_bindings,
    defer_until_unlocked,
    drain_tracing_callbacks,
)
from debugpy.server.tracing.frame_classification import is_site_packages_filename
from debugpy.server.tracing.source_positions import column_offsets, resolve_column

if TYPE_CHECKING:
    from debugpy.common.messaging import JsonMessageChannel
    from debugpy.server.tracing.frames import Source, StackFrame


@dataclass(eq=False)
class ConditionError:
    """An evaluation decision; exception formatting is deferred until unlocked."""

    expression: str
    exception: BaseException
    should_print: bool
    should_suspend: bool
    _message: str | None = None

    def message(self) -> str:
        if self._message is None:
            try:
                text = str(self.exception)
            except BaseException:
                log.swallow_exception("Unable to format breakpoint condition exception")
                text = "<exception message unavailable>"
            name = type.__dict__["__qualname__"].__get__(type(self.exception))
            self._message = f"{name}: {text}"
        return self._message

    def description(self) -> str:
        return f"Condition:\n{self.expression}\n\nError:\n{self.message()}"

    def output(self) -> dict:
        return {
            "category": "important",
            "output": (
                f"Error evaluating breakpoint condition ({self.expression}): "
                f"{self.message()}\n"
            ),
        }

    def emit(self):
        if not self.should_print:
            return
        event = self.output()
        log.error("{0}", event["output"].rstrip("\n"))
        adapter = server.adapter()
        if adapter is not None and adapter.channel is not None:
            adapter.channel.send_event("output", event)


class Condition:
    """
    Expression that must be true for the breakpoint to be triggered.
    """

    id: int
    """Used to identify the condition in stack traces. Should match breakpoint ID."""

    expression: str
    """Python expression that must evaluate to True for the breakpoint to be triggered."""

    _code: CodeType

    def __init__(self, id: int, expression: str):
        self.id = id
        self.expression = expression
        self._code = compile(expression, f"<breakpoint-{id}-condition>", "eval")

    def test(
        self,
        frame: StackFrame | FrameType,
        pending_errors: list[ConditionError] | None = None,
        *,
        allow_suspend: bool = True,
    ) -> bool:
        """
        Returns True if the breakpoint should be triggered in the specified frame.

        Errors use independent session print/suspend policies. Logpoints pass
        allow_suspend=False. Callers publish collected decisions outside _cvar.
        """
        python_frame = (
            frame
            if isinstance(frame, FrameType)
            else getattr(frame, "python_frame", frame)
        )
        try:
            result = eval(self._code, python_frame.f_globals, python_frame.f_locals)
            return bool(result)
        except BaseException as exc:
            from debugpy.server.tracing import tracer

            properties = tracer.debugger_properties
            mro = type.__dict__["__mro__"].__get__(type(exc))

            def matches(classes):
                return any(base is cls for base in mro for cls in classes)

            error = ConditionError(
                self.expression,
                exc,
                not matches(properties.skip_print_breakpoint_exception),
                allow_suspend and not matches(properties.skip_suspend_on_breakpoint_exception),
            )
            if error.should_print or error.should_suspend:
                if pending_errors is not None:
                    pending_errors.append(error)
                else:
                    defer_until_unlocked(error.emit)
            return error.should_suspend


class HitCondition:
    """
    Hit count expression that must be True for the breakpoint to be triggered.

    Must have the format `[<operator>]<count>`, where <count> is a positive integer literal,
    and <operator> is one of `==` `>` `>=` `<` `<=` `%`, defaulting to `==` if unspecified.

    Examples:
        5: break on the 5th hit
        ==5: ditto
        >5: break on every hit after the 5th
        >=5: break on the 5th hit and thereafter
        %5: break on every 5th hit
    """

    _OPERATORS = {
        "==": lambda expected_count, count: count == expected_count,
        ">": lambda expected_count, count: count > expected_count,
        ">=": lambda expected_count, count: count >= expected_count,
        "<": lambda expected_count, count: count < expected_count,
        "<=": lambda expected_count, count: count <= expected_count,
        "%": lambda expected_count, count: count % expected_count == 0,
    }

    id: int
    """Used to identify the condition in stack traces. Should match breakpoint ID."""

    hit_condition: str
    """Hit count expression."""

    _count: int
    _operator: Callable[[int, int], bool]

    def __init__(self, id: int, hit_condition: str):
        self.id = id
        self.hit_condition = hit_condition
        m = re.match(r"^\s*(==|>=|<=|>|<|%)?\s*(\d+)\s*$", hit_condition)
        if not m:
            raise SyntaxError(f"Invalid hit condition: {hit_condition}")

        operator = m.group(1) or "=="
        count = int(m.group(2))
        if count <= 0:
            raise SyntaxError(f"Invalid hit condition: {hit_condition}")

        try:
            self._operator = self._OPERATORS[operator]
        except KeyError:
            raise SyntaxError(f"Invalid hit condition operator: {operator}")
        self._count = count

    def test(self, count: int) -> bool:
        """
        Returns True if the breakpoint should be triggered on the given hit count.
        """
        return self._operator(self._count, count)


def _f_string_source(message: str) -> str:
    """
    Returns the source of an f-string equivalent to the log message.

    Text between the replacement fields is escaped so that it is logged as is. The
    fields are source code, so they are copied verbatim: escaping them would alter
    or break expressions that contain quotes or backslashes.
    """
    parts = []
    text_start = pos = 0
    while (start := message.find("{", pos)) >= 0:
        if message.startswith("{{", start):
            pos = start + 2
            continue
        field, pos = _replacement_field(message, start)
        parts += ["f" + repr(message[text_start:start]), field]
        text_start = pos
    parts.append("f" + repr(message[text_start:]))
    return " ".join(parts)


def _replacement_field(message: str, start: int) -> tuple[str, int]:
    """
    Returns the f-string source for the field at start, and the field's end.
    """
    # A "}" can also be part of the expression or of the format spec, so the field
    # ends at the first one that makes it valid.
    end = start
    while (end := message.find("}", end) + 1) > 0:
        for quotes in ("'''", '"""'):
            source = f"f{quotes}{message[start:end]}{quotes}"
            try:
                ast.parse(source, mode="eval")
            except SyntaxError:
                continue
            return source, end
    # Leave it to the caller to report the error when compiling.
    return f"f'''{message[start:]}'''", len(message)


class LogMessage:
    """
    A message with spliced expressions, to be logged when a breakpoint is triggered.
    """

    id: int
    """Used to identify the condition in stack traces. Should match breakpoint ID."""

    message: str
    """The message to be logged. May contain expressions in curly braces."""

    _code: CodeType
    """Compiled code object for the f-string corresponding to the message."""

    _literal: str | None

    def __init__(self, id: int, message: str):
        self.id = id
        self.message = message
        f_string = _f_string_source(message)
        self._code = compile(f_string, f"<breakpoint-{id}-logMessage>", "eval")
        body = ast.parse(f_string, mode="eval").body
        if isinstance(body, ast.JoinedStr) and not any(
            isinstance(node, ast.FormattedValue) for node in body.values
        ):
            self._literal = eval(self._code)
        else:
            self._literal = None

    def format(self, frame: StackFrame | FrameType) -> str:
        """
        Formats the message using the specified frame's locals and globals.
        """
        if self._literal is not None:
            return self._literal
        python_frame = (
            frame
            if isinstance(frame, FrameType)
            else getattr(frame, "python_frame", frame)
        )
        try:
            return eval(self._code, python_frame.f_globals, python_frame.f_locals)
        except BaseException:
            log.swallow_exception(
                "Exception while formatting breakpoint log message f{0!r}",
                self.message,
            )
            return self.message


class Breakpoint:
    """
    Represents a DAP Breakpoint.
    """

    id: int
    source: Source
    line: int
    verified: bool
    message: str | None
    is_enabled: bool

    condition: Condition | None

    hit_condition: HitCondition | None

    log_message: LogMessage | None

    hit_count: int
    """Number of times this breakpoint has been hit."""

    _all: ClassVar[dict[int, "Breakpoint"]] = {}

    _change_lock = threading.RLock()
    _binding_token = object()
    _code_only_bindings = True

    _at: ClassVar[dict[Source, dict[int, list["Breakpoint"]]]] = defaultdict(
        lambda: defaultdict(lambda: [])
    )

    # True iff at least one breakpoint is in a site-packages / dist-packages file.
    # Used by settrace_engine._handle_call to fast-path skip third-party frames.
    # Read without a lock (GIL guarantees boolean reads are atomic); updated under _cvar.
    _any_site_packages_bps: ClassVar[bool] = False
    _any_column_bps: ClassVar[bool] = False

    # ID must be explicitly specified so that conditions and log message can
    # use the same ID - this makes for better call stacks and error messages.
    def __init__(
        self,
        id: int,
        source: Source,
        line: int,
        *,
        condition: Condition | None = None,
        hit_condition: HitCondition | None = None,
        log_message: LogMessage | None = None,
        is_template: bool = False,
        channel: JsonMessageChannel | None = None,
        exclusion_reason: str | None = None,
        template_lines: frozenset[int] | None = None,
        client_path: str | None = None,
        requested_source: Source | None = None,
        requested_line: int | None = None,
        column: int | None = None,
        client_line_offset: int = 0,
        client_column_offset: int = 0,
        register: bool = True,
        mapped: bool = False,
        adjust_line: bool = True,
        file_analysis: source_code.FileSourceAnalysis | None = None,
    ):
        self.id = id
        self.source = source
        self._client_path = client_path
        self._client_line_offset = client_line_offset
        self._client_column_offset = client_column_offset
        self.line = line
        self.requested_source = source if requested_source is None else requested_source
        self.requested_line = line if requested_line is None else requested_line
        self.is_enabled = True
        self.condition = condition
        self.hit_condition = hit_condition
        self.log_message = log_message
        self.hit_count = 0
        self.is_template = is_template
        self._mapped = mapped
        self._adjust_line = adjust_line
        self._line_executable = True
        self.requested_column = column
        self._channel = channel
        self._verified_archive_source: Source | None = None
        self._cached_output_location: tuple[tuple[object, ...], dict, int] | None = None
        self._validate_location(
            exclusion_reason, template_lines, file_analysis=file_analysis
        )

        if register:
            with self.changing(), changing_breakpoint_bindings():
                self._register()
                self._invalidate_bindings()
                _cvar.notify_all()
            _on_breakpoints_changed()

    def _register(self):
        self._all[self.id] = self
        self._at[self.source][self.line].append(self)
        if self.column is not None and self.verified:
            Breakpoint._any_column_bps = True
        if is_site_packages_filename(self.source.path):
            Breakpoint._any_site_packages_bps = True

    @classmethod
    def _invalidate_bindings(cls):
        cls._binding_token = object()
        cls._code_only_bindings = all(
            not bp.is_template
            and not bp._mapped
            and bp.verified
            and bp.source.has_canonical_filename
            for bp in cls._all.values()
        )
        _invalidate_breakpoint_bindings()

    def __getstate__(self) -> dict:
        with _cvar:
            source, line, mapped = self.source.map_to_client(self.line)
            client_path = self._client_path
            if mapped:
                if source != self.requested_source:
                    client_path = None
                adapter = server.adapter()
                if (
                    client_path is None
                    and adapter is not None
                    and getattr(adapter, "_source_paths", None) is None
                ):
                    mapper = getattr(adapter, "_path_mapper", None)
                    if mapper is not None:
                        client_path = mapper.remote_to_local(source.path)
            result: dict[str, Any] = {
                "id": self.id,
                "line": line - self._client_line_offset,
                "verified": self.verified,
                "source": (
                    source
                    if client_path is None
                    else {"path": client_path}
                ),
            }
            if self.message is not None:
                result["message"] = self.message
            if self.column is not None:
                result["column"] = self.column - self._client_column_offset
                if self._column_location is not None:
                    result["endColumn"] = self.end_column - self._client_column_offset
            return result

    def _validate_location(
        self,
        exclusion_reason,
        template_lines,
        *,
        file_analysis: source_code.FileSourceAnalysis | None = None,
        code: CodeType | None = None,
    ):
        reusable_analysis = (
            file_analysis
            if (
                file_analysis is not None
                and not self.is_template
                and not self._mapped
                and file_analysis.filename == self.source.path
            )
            else None
        )
        self._line_executable = True
        if self.is_template:
            self.verified, self.message = self._template_validation(
                self.line, template_lines
            )
        else:
            path = self.source.path
            if reusable_analysis is not None:
                # FileSourceAnalysis.for_file already confirmed this on-disk file exists.
                self.verified = True
            else:
                self.verified = (
                    (path.startswith("<") and path.endswith(">"))
                    or Path(path).exists()
                    or source_code.memory_source(
                        path, cache_key=self.source.runtime_path
                    )
                    is not None
                )
            if not self.verified:
                # Locked source-map and reload rebinds must not decompress archives.
                if not _cvar._is_owned():
                    self._verified_archive_source = (
                        self.source
                        if source_code.archive_source_exists(
                            path, cache_key=self.source.runtime_path
                        )
                        else None
                    )
                self.verified = self.source == self._verified_archive_source
            self.message = (
                None if self.verified else "Breakpoint in file that does not exist."
            )
            if not self.verified and not self._adjust_line:
                self._line_executable = False
            if self.verified and exclusion_reason is not None:
                self.verified = False
                self.message = exclusion_reason

        # Reconstruct from the request on every bind, not the previously resolved
        # range: its start can be before the requested column.
        self.column = self.requested_column
        self._column_location = None
        self._column_source = None
        self._column_line_offset = 0
        if self.column is None:
            if not self.is_template and not self._adjust_line and self.verified:
                path, line = self.source.path, self.line
                cache_key = self.source.runtime_path
                exact_code = code
                if (
                    self._mapped
                    and path.startswith("<")
                    and path.endswith(">")
                    and source_code.memory_source(path, cache_key=cache_key) is None
                ):
                    path, line = self.requested_source.path, self.requested_line
                    cache_key = self.requested_source.runtime_path
                    exact_code = None
                try:
                    executable = source_code.is_executable_line(
                        path,
                        line,
                        exact_code,
                        cache_key=cache_key,
                        allow_archive=not _cvar._is_owned(),
                        analysis=reusable_analysis,
                    )
                except (OSError, UnicodeError, SyntaxError, ValueError) as exc:
                    self.verified = False
                    self.message = f"Cannot validate breakpoint line: {exc}"
                    self._line_executable = False
                else:
                    if not executable:
                        self.verified = False
                        self.message = "No executable code at this line."
                        self._line_executable = False
            return
        if self.is_template:
            self.verified = False
            self.message = "Column breakpoints are not supported in templates."
        elif self.verified:
            path, line = self.source.path, self.line
            cache_key = self.source.runtime_path
            if path.startswith("<") and path.endswith(">"):
                # Generated sources need not have files or linecache entries.
                # Source maps translate lines only, so use the editor's
                # executable columns and translate their line back to runtime.
                path, line = self.requested_source.path, self.requested_line
                cache_key = self.requested_source.runtime_path
                self._column_source = path
                self._column_line_offset = line - self.line
            try:
                location = resolve_column(
                    path,
                    line,
                    self.requested_column,
                    cache_key=cache_key,
                    allow_archive=not _cvar._is_owned(),
                    analysis=reusable_analysis,
                )
            except (OSError, UnicodeError, SyntaxError, ValueError) as exc:
                self.verified = False
                self.message = f"Cannot resolve column breakpoint: {exc}"
            else:
                self.column, self.end_column = location[1:]
                self._column_location = (self.line, self.column, self.end_column)

    def _remove_location(self):
        lines = self._at[self.source]
        at_line = lines[self.line]
        at_line.remove(self)
        if not at_line:
            del lines[self.line]
        if not lines:
            del self._at[self.source]

    def _rebind(
        self,
        source,
        line,
        is_template,
        exclusion_reason,
        template_lines,
        mapped,
        *,
        code: CodeType | None = None,
    ):
        """Move under changing() and _cvar; the caller publishes after unlocking."""
        previous = (
            self.source,
            self.line,
            self.verified,
            self.message,
            self._column_location,
        )
        self._remove_location()
        self.source, self.line, self.is_template = source, line, is_template
        self._mapped = mapped
        self._cached_output_location = None
        self._validate_location(exclusion_reason, template_lines, code=code)
        self._at[source][line].append(self)
        Breakpoint._any_site_packages_bps = any(
            is_site_packages_filename(src.path) for src in self._at
        )
        Breakpoint._any_column_bps = any(
            bp.column is not None and bp.verified for bp in self._all.values()
        )
        if previous != (
            source,
            line,
            self.verified,
            self.message,
            self._column_location,
        ):
            return self.__getstate__()
        return None

    def matches_event(self, frame, instruction: bool) -> bool:
        if self.column is None:
            return not instruction and self._line_executable
        return (
            instruction
            and self.verified
            and self._column_location is not None
            and frame.f_lasti in column_offsets(
                frame.f_code, self._column_location,
                self._column_source, self._column_line_offset,
            )
        )

    @classmethod
    def has_column_breakpoints_in(cls, source: Source) -> bool:
        with _cvar:
            return any(
                bp.column is not None and bp.verified and bp.is_enabled
                for bps in cls._at.get(source, {}).values()
                for bp in bps
            )

    @classmethod
    def reset_for_fork(cls):
        """Replace synchronization owned by vanished threads in the fork child."""
        cls._change_lock = threading.RLock()

    @classmethod
    @contextmanager
    def changing(cls):
        """Order registration, removal, responses and validation notifications.

        Acquire before _cvar, never from inside it. Channel I/O can hold this
        lock, but must not hold _cvar, which tracing and serialization also use.
        """
        with cls._change_lock:
            yield

    def update_validation(
        self,
        channel: JsonMessageChannel,
        *,
        verified: bool,
        message: str | None = None,
        line: int | None = None,
    ) -> None:
        """Publish a changed result only while this breakpoint is registered."""
        with self.changing():
            with _cvar:
                if self._all.get(self.id) is not self:
                    return
                # Framework wrappers from a previous attach can still run.
                if self._channel is not None and self._channel is not channel:
                    return
                if line is None:
                    line = self.line
                if verified:
                    message = None
                if (self.verified, self.message, self.line) == (verified, message, line):
                    return
                moved = self.line != line
                column_changed = self.column is not None and verified != self.verified
                rebind = (
                    moved
                    or column_changed
                    or (self.is_template and verified and not self.verified)
                )
            with changing_breakpoint_bindings(needs_lines=rebind):
                if moved:
                    lines = self._at[self.source]
                    previous = lines[self.line]
                    previous.remove(self)
                    if not previous:
                        del lines[self.line]
                    lines[line].append(self)
                    self._cached_output_location = None
                self.line = line
                self.verified = verified
                self.message = message
                state = self.__getstate__()
                if rebind:
                    Breakpoint._any_column_bps = any(
                        bp.column is not None and bp.verified
                        for bp in self._all.values()
                    )
                    self._invalidate_bindings()
                _cvar.notify_all()

            # Validation can activate bindings that were not previously armed.
            if rebind:
                _on_breakpoints_changed()
            self.notify_changed(channel, state)

    def notify_changed(self, channel: JsonMessageChannel, state: dict) -> None:
        notify_breakpoint_changed(channel, state)

    @classmethod
    def verify_templates(
        cls,
        source: Source,
        channel: JsonMessageChannel,
        executable_lines: frozenset[int] | None = None,
    ) -> None:
        """Validate observed locations, or apply the legacy load-only rule."""
        with _cvar:
            breakpoints = [
                bp
                for bps in cls._at.get(source, {}).values()
                for bp in bps
                if bp.is_template and bp.column is None
            ]
        for bp in breakpoints:
            verified, message = (
                (True, None)
                if executable_lines is None
                else cls._template_validation(bp.line, executable_lines)
            )
            bp.update_validation(channel, verified=verified, message=message)

    @staticmethod
    def _template_validation(
        line: int, executable_lines: frozenset[int] | None
    ) -> tuple[bool, str | None]:
        if executable_lines is None:
            return False, "Waiting for template to be loaded to verify breakpoint."
        if line not in executable_lines:
            if not getattr(executable_lines, "complete", True):
                return False, "Waiting for template to be loaded to verify breakpoint."
            return False, "No executable code at this template line."
        return True, None

    @classmethod
    def at(self, source: Source, line: int) -> list["Breakpoint"]:
        """
        Returns a list of all breakpoints at the specified location.
        """
        with _cvar:
            lines = self._at.get(source)
            return [] if lines is None else lines.get(line, [])

    @classmethod
    def has_breakpoints_in(self, source: Source) -> bool:
        """
        Returns True if there are any breakpoints in the specified source file.
        """
        with _cvar:
            return source in self._at and len(self._at[source]) > 0

    @classmethod
    def breakpoint_source_normcases(cls) -> frozenset[str]:
        with _cvar:
            return frozenset(
                os.path.normcase(source.path)
                for source, lines in cls._at.items()
                if lines
            )

    @classmethod
    def has_breakpoints_in_code(cls, source: Source, code: CodeType) -> bool:
        # A breakpoint in another function in the same file does not need
        # instrumentation in this code object's instructions.
        with _cvar:
            locations = cls._at.get(source)
            return bool(locations) and any(line in locations for _, _, line in code.co_lines())

    @classmethod
    def clear(self, sources: Iterable[Source] = None, *, requested: bool = False):
        """
        Removes all breakpoints in the specified files, or all files if None.
        """
        with self.changing(), changing_breakpoint_bindings(needs_lines=False):
            self._clear(None if sources is None else set(sources), requested=requested)
            self._invalidate_bindings()
            _cvar.notify_all()
        _on_breakpoints_changed()

    @classmethod
    def replace(cls, source: Source, breakpoints: list[Breakpoint]) -> None:
        """Publish one complete setBreakpoints replacement before refreshing tracing."""
        with (
            cls.changing(),
            changing_breakpoint_bindings(needs_lines=bool(breakpoints)),
        ):
            cls._clear({source}, requested=True)
            for bp in breakpoints:
                bp._register()
            cls._invalidate_bindings()
            _cvar.notify_all()
        _on_breakpoints_changed()

    @classmethod
    def _clear(cls, selected: set[Source] | None, *, requested: bool) -> None:
        for bp in tuple(cls._all.values()):
            source = bp.requested_source if requested else bp.source
            if selected is None or source in selected:
                bp._remove_location()
                del cls._all[bp.id]
        if selected is None:
            cls._at.clear()
        cls._any_site_packages_bps = any(
            is_site_packages_filename(source.path) for source in cls._at
        )
        cls._any_column_bps = any(
            bp.column is not None and bp.verified for bp in cls._all.values()
        )

    def enable(self, is_enabled: bool):
        """
        Enables or disables this breakpoint.
        """
        with self.changing():
            if self.is_enabled == is_enabled:
                return
            with changing_breakpoint_bindings(needs_lines=is_enabled):
                self.is_enabled = is_enabled
                self._invalidate_bindings()
                _cvar.notify_all()
        _on_breakpoints_changed()

    @staticmethod
    def _output_location_key(
        adapter: Any, runtime_source: Source, runtime_line: int
    ) -> tuple[object, ...]:
        sources = getattr(adapter, "_sources", None)
        maps = getattr(adapter, "_source_maps", None)
        source_paths = getattr(adapter, "_source_paths", None)
        return (
            adapter,
            sources,
            None if sources is None else sources.cache_token,
            source_paths,
            None if source_paths is None else source_paths.version,
            maps,
            None if maps is None else maps.version,
            runtime_source.path,
            runtime_source.runtime_path,
            runtime_source.logical_path,
            runtime_source.template_id,
            runtime_line,
        )

    def resolve_output_location(
        self, adapter: Any, runtime_source: Source, runtime_line: int
    ) -> tuple[dict | Source, int]:
        if (
            getattr(adapter, "_sources", None) is None
            and getattr(adapter, "_source_paths", None) is None
        ):
            mapped_source, client_line, _ = runtime_source.map_to_client(runtime_line)
            return mapped_source, client_line

        key = self._output_location_key(adapter, runtime_source, runtime_line)
        cached = self._cached_output_location
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]

        mapped_source, client_line, _ = runtime_source.map_to_client(runtime_line)
        client_source = mapped_source.__getstate__()
        key = self._output_location_key(adapter, runtime_source, runtime_line)
        self._cached_output_location = (key, client_source, client_line)
        return client_source, client_line

    def _evaluate_predicates_locked(
        self,
        frame: StackFrame | FrameType,
        pending_errors: list[ConditionError] | None = None,
    ) -> bool | str:
        # Hit count must be updated even if conditions are false and execution
        # isn't stopped.
        self.hit_count += 1

        # Check hit_condition first since it is faster than checking condition.
        if self.hit_condition is not None and not self.hit_condition.test(
            self.hit_count
        ):
            return False
        if self.condition is not None and not self.condition.test(
            frame,
            pending_errors,
            allow_suspend=self.log_message is None,
        ):
            return False

        # If this is a logpoint, return the formatted message instead of True.
        if self.log_message is not None:
            return self.log_message.format(frame)

        return True

    def check_hit_locked(
        self,
        python_frame: FrameType,
        source: Source,
        line: int,
        pending_errors: list[ConditionError] | None = None,
    ) -> bool | str:
        """Evaluate this breakpoint at a resolved (source, line) under _cvar."""
        if not self.is_enabled or line != self.line or source != self.source:
            return False
        return self._evaluate_predicates_locked(python_frame, pending_errors)

    @staticmethod
    def evaluate_hits_locked(
        bps: Iterable["Breakpoint"],
        python_frame: FrameType,
        source: Source,
        frame_line: int,
        breakpoint_line: int,
        pending_logpoints: list[tuple["Breakpoint", str, int, Source]],
        pending_errors: list[ConditionError],
    ) -> list["Breakpoint"]:
        """Evaluate candidate line breakpoints under _cvar without a StackFrame."""
        stop_bps: list[Breakpoint] = []
        for bp in bps:
            triggered = bp.check_hit_locked(
                python_frame, source, frame_line, pending_errors
            )
            if isinstance(triggered, str):
                # Triggered, has logMessage - collect for deferred send outside _cvar.
                if not triggered.endswith("\n") and not triggered.endswith("\r\n"):
                    triggered += "\n"
                pending_logpoints.append((bp, triggered, breakpoint_line, source))
            elif triggered:
                stop_bps.append(bp)
        return stop_bps

    def is_triggered(
        self,
        frame: StackFrame | FrameType,
        pending_errors: list[ConditionError] | None = None,
        *,
        line: int | None = None,
        source: Source | None = None,
    ) -> bool | str:
        """
        Determines whether this breakpoint is triggered by the current line in the
        specified stack frame, and updates its hit count.

        If the breakpoint is triggered, returns a truthy value; if the breakpoint has
        a log message, it is formatted and returned, otherwise True is returned.

        `pending_errors` is forwarded to Condition.test() so that condition-evaluation
        errors are collected for deferred sending outside _cvar (avoiding deadlock).
        """
        with drain_tracing_callbacks(), _cvar:
            if not self.is_enabled:
                return False

            frame_line = (
                (frame.f_lineno if isinstance(frame, FrameType) else frame.line)
                if line is None
                else line
            )
            if frame_line != self.line:
                return False

            if source is None:
                from debugpy.server.tracing.frames import Source as RuntimeSource

                frame_source = (
                    RuntimeSource(frame.f_code.co_filename)
                    if isinstance(frame, FrameType)
                    else frame.source()
                )
            else:
                frame_source = source
            if frame_source != self.source:
                return False

            return self._evaluate_predicates_locked(frame, pending_errors)


def notify_breakpoint_changed(channel: JsonMessageChannel, state: dict) -> None:
    try:
        channel.send_event("breakpoint", {"reason": "changed", "breakpoint": state})
    except JsonIOError as exc:
        if exc.stream is not channel.stream or (
            not isinstance(exc, NoMoreMessages) and not isinstance(exc.cause, OSError)
        ):
            raise
        log.warning(
            "Closing channel after failure to send breakpoint event for {0}: {1}",
            state["id"],
            exc,
        )
        try:
            channel.close()
        except OSError as close_error:
            log.warning(
                "I/O error closing channel after breakpoint event failure: {0}",
                close_error,
            )


class FunctionBreakpoint:
    """
    Represents a DAP FunctionBreakpoint - breaks when a function with
    the specified name starts executing.
    """

    id: int
    name: str
    is_enabled: bool

    condition: Condition | None

    hit_condition: HitCondition | None

    hit_count: int
    """Number of times this breakpoint has been hit."""

    _all: ClassVar[dict[int, "FunctionBreakpoint"]] = {}

    # Lookup by function name - allows multiple breakpoints for same name
    _by_name: ClassVar[dict[str, list["FunctionBreakpoint"]]] = defaultdict(lambda: [])

    def __init__(
        self,
        id: int,
        name: str,
        *,
        condition: Condition | None = None,
        hit_condition: HitCondition | None = None,
    ):
        self.id = id
        self.name = name
        self.is_enabled = True
        self.condition = condition
        self.hit_condition = hit_condition
        self.hit_count = 0

        with _cvar:
            self._all[self.id] = self
            self._by_name[self.name].append(self)
            _invalidate_breakpoint_bindings()
            _cvar.notify_all()
        _on_breakpoints_changed()

    def __getstate__(self) -> dict:
        return {
            "id": self.id,
            "verified": True,  # We can't verify until the function is called
        }

    @classmethod
    def for_name(cls, name: str) -> list["FunctionBreakpoint"]:
        """
        Returns a list of all function breakpoints for the specified function name.
        """
        with _cvar:
            return list(cls._by_name.get(name, ()))

    @classmethod
    def has_any(cls) -> bool:
        """
        Returns True if there are any function breakpoints set.
        """
        with _cvar:
            return len(cls._by_name) > 0

    @classmethod
    def clear(cls):
        """
        Removes all function breakpoints.
        """
        with _cvar:
            for bps in cls._by_name.values():
                for bp in bps:
                    del cls._all[bp.id]
            cls._by_name.clear()
            _invalidate_breakpoint_bindings()
            _cvar.notify_all()
        _on_breakpoints_changed()

    def enable(self, is_enabled: bool):
        """
        Enables or disables this breakpoint.
        """
        with _cvar:
            self.is_enabled = is_enabled
            _cvar.notify_all()

    def check_hit_locked(
        self,
        frame: StackFrame | FrameType,
        pending_errors: list[ConditionError] | None = None,
    ) -> bool:
        """Evaluate this function breakpoint on frame under _cvar."""
        if not self.is_enabled:
            return False

        python_frame = frame if isinstance(frame, FrameType) else frame.python_frame
        if python_frame.f_code.co_name != self.name:
            return False

        # Hit count must be updated even if conditions are false
        self.hit_count += 1

        # Check hit_condition first since it is faster than checking condition.
        if self.hit_condition is not None and not self.hit_condition.test(
            self.hit_count
        ):
            return False
        if self.condition is not None and not self.condition.test(
            frame, pending_errors
        ):
            return False

        return True

    def is_triggered(
        self,
        frame: StackFrame | FrameType,
        pending_errors: list[ConditionError] | None = None,
    ) -> bool:
        """
        Determines whether this function breakpoint is triggered at the current
        frame, and updates its hit count.

        Returns True if the breakpoint should cause execution to stop.

        `pending_errors` is forwarded to Condition.test() so that condition-evaluation
        errors are collected for deferred sending outside _cvar (avoiding deadlock).
        """
        with drain_tracing_callbacks(), _cvar:
            return self.check_hit_locked(frame, pending_errors)
