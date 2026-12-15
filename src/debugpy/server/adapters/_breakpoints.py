# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.


from __future__ import annotations

from contextlib import nullcontext
from types import CodeType

from debugpy.common import json, log, messaging
from debugpy.common.messaging import MessageDict, Request
from debugpy.common.util import IDMap
from debugpy.server import eval as server_eval, new_dap_id, source_code
from debugpy.server.execution import DebugExecution
from debugpy.server.source_mapping import SourceMapEntry, source_map_path
from debugpy.server.tracing import Breakpoint, Condition, ExceptionBreakMode, FunctionBreakpoint, HitCondition, LogMessage, Source
from debugpy.server.tracing._state import _cvar, changing_breakpoint_bindings
from debugpy.server.tracing.data_breakpoints import (
    DataBreakpoint,
    DataBreakpointScope,
    UNAVAILABLE,
    unverified,
)
from debugpy.server.tracing.source_positions import breakpoint_starts


"""DAP breakpoint requests."""


def _adjust_breakpoint_line(
    source: Source,
    requested_line: int,
    code: CodeType | None = None,
    *,
    file_analysis: source_code.FileSourceAnalysis | None = None,
) -> int:
    """
    Adjust a breakpoint line to the nearest valid executable line.

    If the requested line has no bytecode (e.g., blank line, comment, or closing
    bracket of a multi-line statement), returns a nearby line with executable code.

    Strategy:
    1. If requested line has bytecode, use it
    2. Otherwise, try the previous line (for closing brackets, etc.)
    3. If that doesn't work, try the next line
    4. If all else fails, return the requested line unchanged

    The shared source owner also accepts the exact compiled reload snapshot.
    """
    try:
        if (
            code is None
            and file_analysis is not None
            and file_analysis.filename == source.path
        ):
            return file_analysis.adjust_line(requested_line)
        return source_code.adjust_breakpoint_line(
            source.path,
            requested_line,
            code,
            cache_key=source.runtime_path,
            allow_archive=not _cvar._is_owned(),
        )
    except (OSError, SyntaxError, UnicodeError, ValueError):
        # If we can't analyze the file, return requested line unchanged
        log.debug("Executable source unavailable for breakpoint: {0}", source.path)
        return requested_line


def _source_from_client(adapter, path: str) -> tuple[Source, str | None]:
    source_paths = getattr(adapter, "_source_paths", None)
    if source_paths is not None:
        return source_paths.from_client(path), None
    if adapter._path_mapper is not None:
        remote_path = adapter._path_mapper.local_to_remote(path)
        if remote_path is not None:
            return Source(remote_path), path
    return Source(path), None


def _breakpoint_source(
    adapter, request: Request
) -> tuple[Source, str | None, str | None]:
    requested_source = request.arguments["source"]
    if not isinstance(requested_source, MessageDict):
        raise request.isnt_valid('"source" must be an object')
    reference = requested_source("sourceReference", 0)
    if type(reference) is not int or reference < 0:
        raise request.isnt_valid("sourceReference must be a non-negative integer")
    if reference > 0:
        return adapter._source_by_reference(request, reference), None, None
    path = requested_source["path"]
    if not isinstance(path, str):
        raise request.isnt_valid('"source.path" must be a string')
    source, client_path = _source_from_client(adapter, path)
    return source, path, client_path


def _breakpoint_bases(adapter) -> tuple[int, int]:
    expectations = getattr(adapter, "_expectations", None)
    if expectations is None:
        return 1, 1
    return int(expectations["linesStartAt1"]), int(expectations["columnsStartAt1"])


def _breakpoint_location(
    adapter,
    source: Source,
    requested_line: int,
    code: CodeType | None = None,
    *,
    adjust_line: bool = True,
    file_analysis: source_code.FileSourceAnalysis | None = None,
):
    maps = getattr(adapter, "_source_maps", None)
    runtime_source, line, mapped = (
        (source, requested_line, False)
        if maps is None
        else maps.to_runtime(source, requested_line)
    )
    is_template = (
        not mapped
        and not source.path.lower().endswith((".py", ".pyw"))
        and not (source.path.startswith("<") and source.path.endswith(">"))
        and source_code.memory_lines(source.path, cache_key=source.runtime_path) is None
    )
    if not mapped and not is_template and adjust_line:
        line = _adjust_breakpoint_line(
            source,
            line,
            code,
            file_analysis=file_analysis if runtime_source == source else None,
        )
    exclusion_reason = (
        None
        if is_template
        else adapter._execution.breakpoint_exclusion_reason(runtime_source)
    )
    template_lines = (
        adapter._template_locations.get(runtime_source) if is_template else None
    )
    return runtime_source, line, is_template, exclusion_reason, template_lines, mapped


class _BreakpointsHandlers:
    _execution: DebugExecution
    _start_request: Request | None

    def dataBreakpointInfo_request(self, request: Request) -> dict[str, object]:
        name = request.arguments.get("name")
        if not isinstance(name, str):
            raise request.isnt_valid('"name" must be a string')
        if not self._execution.supports_data_breakpoints:
            return {"dataId": None, "description": UNAVAILABLE}
        if (
            request("asAddress", False)
            or request("bytes", int, optional=True) != ()
            or request("mode", str, optional=True) != ()
        ):
            return {
                "dataId": None,
                "description": "Only local and module-global variable writes can be watched.",
            }
        reference = request("variablesReference", int, optional=True)
        scope_kind: DataBreakpointScope | None = None
        if isinstance(reference, int) and reference != 0:
            scope = server_eval.VariableContainer.get(reference)
            if not isinstance(scope, server_eval.Scope) or scope.name not in (
                "local",
                "global",
            ):
                return {
                    "dataId": None,
                    "description": "A live Locals or Globals scope is required.",
                }
            scope_kind = scope.name
            frame_id = scope.frame.id
        else:
            frame_id = request("frameId", int, optional=True)
        if not isinstance(frame_id, int):
            return {"dataId": None, "description": "A live, suspended Python frame is required."}
        try:
            data_id, kind = self._execution.discover_data_breakpoint(
                frame_id, name, scope=scope_kind
            )
        except ValueError as exc:
            return {"dataId": None, "description": str(exc)}
        return {
            "dataId": data_id,
            "description": f"Assignment to {kind} {name!r}",
            "accessTypes": ["write"],
            "canPersist": False,
        }

    def setDataBreakpoints_request(self, request: Request) -> dict[str, object]:
        if "breakpoints" not in request.arguments:
            raise request.isnt_valid('missing property "breakpoints"')
        breakpoints = request("breakpoints", json.array(json.object()))
        assert isinstance(breakpoints, list)
        fields = [
            (bp("dataId", str), bp("accessType", "write"), bp("condition", ""), bp("hitCondition", ""))
            for bp in breakpoints
        ]
        if not self._execution.supports_data_breakpoints:
            return {"breakpoints": [unverified(UNAVAILABLE) for _ in fields]}

        entries: list[DataBreakpoint | str] = []
        for data_id, access_type, condition, hit_condition in fields:
            if access_type != "write":
                entries.append("Only write data breakpoints are supported.")
                continue
            try:
                entries.append(DataBreakpoint.prepare(data_id, condition, hit_condition))
            except SyntaxError as exc:
                entries.append(f"Invalid breakpoint condition: {exc}")
        return {"breakpoints": self._execution.replace_data_breakpoints(entries)}

    def _on_source_changed(self, change):
        source = Source(change.filename)
        changed = []
        with Breakpoint.changing():
            with changing_breakpoint_bindings(needs_lines=bool(Breakpoint._all)):
                change.apply()
                source_code.invalidate(change.filenames)
                for bp in tuple(Breakpoint._all.values()):
                    if bp.source == source or bp.requested_source == source:
                        location = _breakpoint_location(
                            self,
                            bp.requested_source,
                            bp.requested_line,
                            change.code if bp.requested_source == source else None,
                            adjust_line=bp._adjust_line and bp.column is None,
                        )
                        state = bp._rebind(
                            *location,
                            code=change.code if location[0] == source else None,
                        )
                        if state is not None:
                            changed.append((bp, state))
                self._goto_targets_map = IDMap(new_dap_id)
                Breakpoint._invalidate_bindings()
                _cvar.notify_all()
            self._execution.source_changed(
                tuple(update.after for update in change.updates)
            )
            for bp, state in changed:
                bp.notify_changed(self.channel, state)
        if getattr(self, "_sources", None) is not None:
            self._sources.refresh()
            self._send_source_events()

    def setSourceMap_request(self, request: Request):
        if self._start_request is None:
            raise request.cant_handle("setSourceMap requires a launch or attach session")
        path = request("source", json.object())("path", source_map_path)
        if "sourceMaps" not in request.arguments:
            raise request.isnt_valid('missing property "sourceMaps"')
        mappings = request("sourceMaps", json.array(json.object()))
        source, _ = _source_from_client(self, path)
        try:
            entries = [
                SourceMapEntry(
                    entry("line", int),
                    entry("endLine", int),
                    Source(entry("runtimeSource", json.object())("path", source_map_path)),
                    entry("runtimeLine", int),
                )
                for entry in mappings
            ]
        except ValueError as exc:
            raise request.isnt_valid("{0}", str(exc))
        changed = []
        with Breakpoint.changing():
            with changing_breakpoint_bindings(needs_lines=bool(Breakpoint._all)):
                before = {
                    bp.id: bp.__getstate__() for bp in Breakpoint._all.values()
                }
                try:
                    self._source_maps.replace(source, entries)
                except ValueError as exc:
                    raise request.isnt_valid("{0}", str(exc))
                for bp in tuple(Breakpoint._all.values()):
                    if bp.requested_source == source:
                        state = bp._rebind(
                            *_breakpoint_location(
                                self,
                                source,
                                bp.requested_line,
                                adjust_line=bp._adjust_line and bp.column is None,
                            )
                        )
                    else:
                        state = None
                    current = bp.__getstate__()
                    if state is not None or current != before[bp.id]:
                        changed.append((bp, current))
                Breakpoint._invalidate_bindings()
                _cvar.notify_all()
            source_paths = getattr(self, "_source_paths", None)
            if source_paths is not None:
                source_paths.register_client(source, path)
            self._execution.source_mappings_changed()
            for bp, state in changed:
                bp.notify_changed(self.channel, state)
        return {}

    def setFunctionBreakpoints_request(self, request: Request):
        # Get the list of function breakpoint requests
        func_bps = list(request("breakpoints", json.array(json.object())))

        # Validate all breakpoints before changing the active set.
        bps_info = []
        for bp in func_bps:
            id = new_dap_id()
            name = bp("name", str)

            # Validate condition if present
            condition = bp("condition", str, optional=True)
            if condition:
                try:
                    condition = Condition(id, condition)
                except SyntaxError as exc:
                    raise request.isnt_valid(
                        f"Syntax error in condition ({condition}): {exc}"
                    )
            else:
                condition = None

            # Validate hit condition if present
            hit_condition = bp("hitCondition", str, optional=True)
            if hit_condition:
                try:
                    hit_condition = HitCondition(id, hit_condition)
                except SyntaxError as exc:
                    raise request.isnt_valid(
                        f"Syntax error in hit condition ({hit_condition}): {exc}"
                    )
            else:
                hit_condition = None

            bps_info.append((id, name, condition, hit_condition))

        FunctionBreakpoint.clear()
        bps_set = [
            FunctionBreakpoint(
                id,
                name,
                condition=condition,
                hit_condition=hit_condition,
            )
            for id, name, condition, hit_condition in bps_info
        ]
        return {"breakpoints": bps_set}

    def setExceptionBreakpoints_request(self, request: Request):
        requested_filters = request("filters", json.array(str))
        filters = set(requested_filters)
        unsupported = filters - {"raised", "uncaught", "userUnhandled"}
        if unsupported:
            raise request.isnt_valid(
                f"Unsupported exception breakpoint filter: {sorted(unsupported)!r}"
            )

        modes = {
            mode for name, mode in (
                ("raised", ExceptionBreakMode.ALWAYS),
                ("uncaught", ExceptionBreakMode.UNHANDLED),
                ("userUnhandled", ExceptionBreakMode.USER_UNHANDLED),
            ) if name in filters
        }

        # Handle exceptionOptions (per-exception-type break modes)
        # Each option has:
        #   - path: array of ExceptionPathSegment (optional)
        #   - breakMode: "never", "always", "unhandled", "userUnhandled"
        exception_options = request(
            "exceptionOptions", json.array(json.object()), optional=True
        )
        filter_options = request(
            "filterOptions", json.array(json.object()), optional=True
        )
        raised_diagnostic = self._execution.exception_breakpoint_diagnostic(
            ExceptionBreakMode.ALWAYS, None
        )
        breakpoints = []
        for filter_id in requested_filters:
            if exception_options:
                message = (
                    f"Exception filter {filter_id!r} is ignored because "
                    "exceptionOptions take precedence."
                )
            else:
                message = f"Exception filter {filter_id!r} enabled."
                if filter_id == "raised" and raised_diagnostic:
                    message = f"{message} {raised_diagnostic}"
            breakpoints.append(
                {
                    "verified": not bool(exception_options),
                    "message": message,
                }
            )
        raised_conditions = []
        for opt in filter_options:
            filter_id = opt("filterId", str)
            entry = f"Exception filterOptions entry {filter_id!r}"
            if filter_id != "raised":
                breakpoints.append(
                    {
                        "verified": False,
                        "message": f"{entry} is not supported.",
                    }
                )
                continue
            condition = opt("condition", str, optional=True)
            if exception_options:
                breakpoints.append(
                    {
                        "verified": False,
                        "message": f"{entry} is ignored because exceptionOptions take precedence.",
                    }
                )
                continue
            if condition:
                try:
                    raised_conditions.append(Condition(new_dap_id(), condition))
                except SyntaxError as exc:
                    breakpoints.append(
                        {
                            "verified": False,
                            "message": f"{entry} has a syntax error in its condition: {exc.msg}.",
                        }
                    )
                    continue
            else:
                modes.add(ExceptionBreakMode.ALWAYS)
            message = f"{entry} enabled."
            if raised_diagnostic:
                message = f"{message} {raised_diagnostic}"
            breakpoints.append({"verified": True, "message": message})
        configured_options = []
        options = {}

        if exception_options:
            # When exceptionOptions are provided, they take precedence.
            modes.clear()
            for opt in exception_options:
                break_mode_str = opt("breakMode", str)
                try:
                    break_mode = ExceptionBreakMode(break_mode_str)
                except ValueError:
                    raise request.isnt_valid(f"Invalid breakMode: {break_mode_str!r}")

                # Parse the path to extract exception names
                # Path structure: [{"names": ["Python Exceptions"]}, {"names": ["RuntimeError"]}]
                # First segment is category, subsequent segments are exception names
                path = opt("path", json.array(json.object()), optional=True)
                problems = []
                if path and path[0]("negate", bool, optional=True):
                    problems.append(
                        "Exception category negation is not supported; "
                        "the category is ignored."
                    )
                if len(path) > 2:
                    problems.append(
                        "Hierarchical exception paths are not supported; "
                        "non-negated names are matched independently."
                    )

                exception_names = None
                if not path or len(path) < 2:
                    target = "all exceptions"
                    if break_mode != ExceptionBreakMode.NEVER:
                        modes.add(break_mode)
                else:
                    # Extract exception names from path segments after the category
                    exception_names = []
                    has_negated_names = False
                    for segment in path[1:]:
                        names = segment("names", json.array(str), optional=True) or []
                        negate = segment("negate", bool, optional=True) or False
                        if negate:
                            has_negated_names = True
                        else:
                            exception_names.extend(names)
                            for name in names:
                                options[name] = break_mode
                    target = f"exception names {exception_names!r}"
                    if has_negated_names:
                        problems.append(
                            "Exception path negation is not supported; "
                            "negated segments are skipped."
                        )
                    if not exception_names:
                        problems.append("No exception names were configured.")
                result = {
                    "verified": not problems,
                    "message": (
                        f"Exception option {break_mode_str!r} for {target}: "
                        + " ".join(problems)
                        if problems
                        else f"Break mode {break_mode_str!r} configured for {target}."
                    ),
                }
                breakpoints.append(result)
                configured_options.append((result, break_mode, exception_names))

        # The runtime checks global flags before consulting per-type options.
        # At excepthook, uncaught also takes precedence over user-unhandled.
        global_modes = []
        if ExceptionBreakMode.ALWAYS in modes:
            global_modes.append(ExceptionBreakMode.ALWAYS)
        if ExceptionBreakMode.UNHANDLED in modes:
            global_modes.append(ExceptionBreakMode.UNHANDLED)
        elif ExceptionBreakMode.USER_UNHANDLED in modes:
            global_modes.append(ExceptionBreakMode.USER_UNHANDLED)

        for result, break_mode, exception_names in configured_options:
            global_override = False
            if exception_names is not None:
                global_override = bool(exception_names) and any(
                    mode != break_mode for mode in global_modes
                )
                overridden = global_override or any(
                    options[name] != break_mode
                    for name in exception_names
                )
            else:
                overridden = break_mode == ExceptionBreakMode.NEVER and bool(modes)
            if overridden:
                result["verified"] = False
                explanation = (
                    "Global exception options take precedence over this "
                    "type-specific break mode."
                    if global_override
                    else "This setting was overridden by another exception option."
                )
                result["message"] = f"{result['message']} {explanation}"
            elif result["verified"]:
                diagnostic = self._execution.exception_breakpoint_diagnostic(
                    break_mode, exception_names
                )
                if diagnostic:
                    result["message"] = f"{result['message']} {diagnostic}"

        self._execution.configure_exception_breakpoints(
            modes,
            options,
            raised_conditions=tuple(raised_conditions),
        )
        return {"breakpoints": breakpoints}

    def breakpointLocations_request(self, request: Request):
        if self._start_request is None:
            raise request.cant_handle(
                "breakpointLocations requires a launch or attach session"
            )

        line_base, column_base = _breakpoint_bases(self)
        start_line = request("line", int)
        end_line = request("endLine", start_line)
        start_column = request("column", column_base)
        end_column = request("endColumn", int, optional=True)
        if end_column == ():
            end_column = None
        if (
            type(start_line) is not int
            or type(end_line) is not int
            or start_line < line_base
            or end_line < line_base
        ):
            raise request.isnt_valid(
                "Breakpoint location lines must be at least {0}", line_base
            )
        if (
            type(start_column) is not int
            or start_column < column_base
            or (
                end_column is not None
                and (type(end_column) is not int or end_column < column_base)
            )
        ):
            raise request.isnt_valid(
                "Breakpoint location columns must be at least {0}", column_base
            )

        source, _, _ = _breakpoint_source(self, request)
        if source.template_id is not None or not source.path.lower().endswith(
            (".py", ".pyw")
        ):
            raise request.cant_handle(
                "breakpointLocations requires a file-backed Python source"
            )
        try:
            text = source_code.read_source(source.path, cache_key=source.runtime_path)
            code = compile(text, source.path, "exec", dont_inherit=True)
        except (OSError, UnicodeError, SyntaxError, ValueError) as exc:
            raise request.isnt_valid(
                "Cannot analyze breakpoint locations for {0!r}: {1}", source.path, exc
            )

        line_offset = 1 - line_base
        column_offset = 1 - column_base
        locations = []
        for line, column in breakpoint_starts(
            code, text, start_line + line_offset, end_line + line_offset
        ):
            line -= line_offset
            start = column_base if column is None else column - column_offset
            if (line, start) < (start_line, start_column) or (
                end_column is not None and (line, start) > (end_line, end_column)
            ):
                continue
            location = {"line": line}
            if column is not None:
                location["column"] = start
            locations.append(location)
        return {"breakpoints": locations}

    def setBreakpoints_request(self, request: Request):
        source, path, client_path = _breakpoint_source(self, request)
        source_paths = getattr(self, "_source_paths", None)
        sources = getattr(self, "_sources", None)
        line_base, column_base = _breakpoint_bases(self)
        line_offset = 1 - line_base
        column_offset = 1 - column_base

        if "breakpoints" in request.arguments:
            bps = list(request("breakpoints", json.array(json.object())))
        else:
            lines = request("lines", json.array(int))
            bps = [MessageDict(request, {"line": line}) for line in lines]

        # Do the first pass validating conditions and log messages for syntax errors; if
        # any breakpoint fails validation, we want to respond with an error right away
        # so that user gets immediate feedback, but this also means that we shouldn't
        # actually set any breakpoints until we've validated all of them.
        bps_info = []
        for bp in bps:
            id = new_dap_id()
            requested_line = bp("line", int)
            if type(requested_line) is not int or requested_line < line_base:
                raise request.isnt_valid(
                    "Breakpoint lines must be at least {0}.", line_base
                )
            column = bp("column", int, optional=True)
            if column == ():
                column = None
            if column is not None:
                if type(column) is not int or column < column_base:
                    raise request.isnt_valid(
                        "Breakpoint columns must be at least {0}.", column_base
                    )
                column += column_offset

            # A missing condition or log message can be represented as the corresponding
            # property missing, or as the property being present but set to empty string.

            condition = bp("condition", str, optional=True)
            if condition:
                try:
                    condition = Condition(id, condition)
                except SyntaxError as exc:
                    raise request.isnt_valid(
                        f"Syntax error in condition ({condition}): {exc}"
                    )
            else:
                condition = None

            hit_condition = bp("hitCondition", str, optional=True)
            if hit_condition:
                try:
                    hit_condition = HitCondition(id, hit_condition)
                except SyntaxError as exc:
                    raise request.isnt_valid(
                        f"Syntax error in hit condition ({hit_condition}): {exc}"
                    )
            else:
                hit_condition = None

            log_message = bp("logMessage", str, optional=True)
            if log_message:
                try:
                    log_message = LogMessage(id, log_message)
                except SyntaxError as exc:
                    raise request.isnt_valid(
                        f"Syntax error in log message f{log_message!r}: {exc}"
                    )
            else:
                log_message = None

            if "adjustLine" in bp:
                adjust_line = bp["adjustLine"]
                if not isinstance(adjust_line, bool):
                    raise request.isnt_valid(
                        "'adjustLine' must be a boolean (got {0!r})", adjust_line
                    )
            else:
                adjust_line = getattr(self, "_adjust_breakpoint_lines", True)

            bps_info.append(
                (
                    id,
                    requested_line + line_offset,
                    condition,
                    hit_condition,
                    log_message,
                    column,
                    adjust_line,
                )
            )

        if source.template_id is not None:
            return {
                "breakpoints": [
                    {
                        "id": id,
                        "line": line - line_offset,
                        "verified": False,
                        "message": "Breakpoints in anonymous templates are not supported.",
                    }
                    for id, line, *_ in bps_info
                ]
            }

        if source_paths is not None and path is not None:
            source_paths.register_client(source, path)
        observing = sources.observing() if sources is not None else nullcontext()
        with observing:
            if sources is not None:
                state = sources.source(source)
                source_reference = state.get("sourceReference", 0)
                if source_reference > 0:
                    source = sources.resolve(source_reference)

            file_analysis = (
                source_code.FileSourceAnalysis.for_file(
                    source.path, cache_key=source.runtime_path
                )
                if bps_info
                else None
            )

            # Now that we know all breakpoints are syntactically valid, we can set them.
            # Publish the initial snapshots before a template callback can notify the
            # client of a change. Do not hold the tracing lock while sending.
            with Breakpoint.changing():
                bps_set = []
                for (
                    id,
                    requested_line,
                    condition,
                    hit_condition,
                    log_message,
                    column,
                    adjust_line,
                ) in bps_info:
                    (
                        runtime_source,
                        line,
                        is_template,
                        exclusion_reason,
                        template_lines,
                        mapped,
                    ) = _breakpoint_location(
                        self,
                        source,
                        requested_line,
                        adjust_line=adjust_line and column is None,
                        file_analysis=file_analysis,
                    )
                    bp_file_analysis = (
                        file_analysis
                        if (
                            file_analysis is not None
                            and not mapped
                            and not is_template
                            and runtime_source == source
                        )
                        else None
                    )
                    bps_set.append(
                        Breakpoint(
                            id,
                            runtime_source,
                            line,
                            condition=condition,
                            hit_condition=hit_condition,
                            log_message=log_message,
                            is_template=is_template,
                            channel=self.channel,
                            exclusion_reason=exclusion_reason,
                            template_lines=template_lines,
                            client_path=client_path,
                            requested_source=source,
                            requested_line=requested_line,
                            column=column,
                            client_line_offset=line_offset,
                            client_column_offset=column_offset,
                            register=False,
                            mapped=mapped,
                            adjust_line=adjust_line,
                            file_analysis=bp_file_analysis,
                        )
                    )
                file_analysis = None
                Breakpoint.replace(source, bps_set)
                response_body = {"breakpoints": [bp.__getstate__() for bp in bps_set]}
                try:
                    request.respond(response_body)
                except messaging.NoMoreMessages as exc:
                    if exc.stream is not request.channel.stream:
                        raise
                    log.warning(
                        "Channel was closed before the response to {0} could be sent",
                        request.describe(),
                    )
                    return messaging.NO_RESPONSE
        if sources is not None:
            self._send_source_events()
