# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.


from __future__ import annotations

from contextlib import contextmanager
from typing import Literal

from debugpy.common import json, log, messaging
from debugpy.common.messaging import Request
from debugpy.common.util import IDMap
from debugpy.server.adapters._breakpoints import _source_from_client
from debugpy.server.execution import DebugExecution, ExecutionError


"""DAP execution-control requests (pause, continue, stepping, goto)."""


@contextmanager
def _execution_errors(request: Request):
    try:
        yield
    except ExecutionError as exc:
        if exc.invalid:
            raise request.isnt_valid(str(exc))
        if exc.silent:
            raise request.cant_handle(str(exc), silent=True)
        raise request.cant_handle(str(exc))


class _ExecutionControlHandlers:
    _execution: DebugExecution
    _goto_targets_map: IDMap

    def _stepping_granularity(self, request: Request) -> str:
        granularity = request("granularity", str, optional=True)
        if granularity == ():
            granularity = "line"
        if granularity not in ("line", "statement", "instruction"):
            raise request.isnt_valid(f"Unsupported stepping granularity: {granularity!r}")
        assert isinstance(granularity, str)
        return granularity

    def _single_thread_argument(self, request: Request) -> bool | None:
        single_thread = request("singleThread", bool, optional=True)
        if single_thread == ():
            return None
        assert isinstance(single_thread, bool)
        return single_thread

    def pause_request(self, request: Request):
        # Pause remains cooperative and process-wide, regardless of threadId.
        try:
            self._execution.pause()
        except ValueError:
            raise request.cant_handle("No threads to pause")
        return {}

    def _respond_before_resume(self, request: Request, body: dict):
        try:
            request.respond(body)
        except messaging.NoMoreMessages as exc:
            if exc.stream is not request.channel.stream:
                raise
            log.warning(
                "Channel was closed before the response to {0} could be sent",
                request.describe(),
            )

    def continue_request(self, request: Request):
        # Respond before resuming: user threads can finish and shut down the
        # interpreter before this handler returns. The same applies to stepping.
        if self._single_thread_argument(request):
            thread_id = request("threadId", (int, str), optional=True)
            if thread_id in ((), "*"):
                raise request.isnt_valid("singleThread requires a threadId")
            thread_id = request("threadId", int)
            assert isinstance(thread_id, int)
            with _execution_errors(request):
                self._execution.resume_thread(
                    thread_id,
                    before_resume=lambda all_continued: self._respond_before_resume(
                        request, {"allThreadsContinued": all_continued}
                    ),
                )
        else:
            self._execution.resume(
                before_resume=lambda all_continued: self._respond_before_resume(
                    request, {"allThreadsContinued": all_continued}
                ),
            )
        return messaging.NO_RESPONSE

    def stepIn_request(self, request: Request):
        return self._step_request(request, "in")

    def stepOut_request(self, request: Request):
        return self._step_request(request, "out")

    def next_request(self, request: Request):
        return self._step_request(request, "over")

    def _step_request(self, request: Request, kind: Literal["in", "out", "over"]):
        granularity = self._stepping_granularity(request)
        single_thread = self._single_thread_argument(request)
        thread_id = request("threadId", int)
        assert isinstance(thread_id, int)
        with _execution_errors(request):
            self._execution.validate_thread_id(thread_id)
        target_id = request("targetId", int, optional=True) if kind == "in" else None
        if target_id == ():
            target_id = None
        assert target_id is None or isinstance(target_id, int)
        with _execution_errors(request):
            self._execution.step(
                thread_id, kind, target_id=target_id, granularity=granularity,
                single_thread=single_thread,
                before_resume=lambda: self._respond_before_resume(request, {}),
            )
        return messaging.NO_RESPONSE

    def stepInTargets_request(self, request: Request):
        frame_id = request("frameId", int)
        assert isinstance(frame_id, int)
        with _execution_errors(request):
            targets = self._execution.step_in_targets(frame_id)

        # Convert to DAP format
        dap_targets = []
        if not targets:
            return {"targets": dap_targets}
        for target in targets:
            source = target.source
            dap_target = {
                "id": target.id,
                "label": target.label,
            }
            display_source = None
            line = None
            if target.line is not None:
                display_source, line, mapped = source.map_to_client(target.line)
                dap_target["line"] = line
            else:
                mapped = False
            if target.column is not None and not mapped:
                dap_target["column"] = target.column
            if target.end_line is not None:
                end_source, end_line, end_mapped = source.map_to_client(target.end_line)
                if mapped == end_mapped and (
                    not mapped or (
                        line is not None
                        and target.line is not None
                        and display_source == end_source
                        and end_line - target.end_line == line - target.line
                    )
                ):
                    dap_target["endLine"] = end_line
            if target.end_column is not None and not mapped:
                dap_target["endColumn"] = target.end_column
            dap_targets.append(dap_target)

        return {"targets": dap_targets}

    def gotoTargets_request(self, request: Request) -> dict:
        source = request("source", json.object())
        assert isinstance(source, messaging.MessageDict)
        path = source("path", str)
        assert isinstance(path, str)
        source, _ = _source_from_client(self, path)
        source_paths = getattr(self, "_source_paths", None)
        line = request("line", int)
        if source_paths is not None:
            source_paths.register_client(source, path)
        target_id = self._goto_targets_map.obtain_key((source, line))
        target = {"id": target_id, "label": f"({path}:{line})", "line": line}

        return {"targets": [target]}

    def goto_request(self, request: Request):
        thread_id = request("threadId", int)
        assert isinstance(thread_id, int)
        with _execution_errors(request):
            self._execution.validate_thread_id(thread_id)
        target_id = request("targetId", int)
        try:
            source, line = self._goto_targets_map.obtain_value(target_id)
        except KeyError:
            raise request.isnt_valid("Invalid targetId for goto")
        maps = getattr(self, "_source_maps", None)
        if maps is not None:
            source, line, _ = maps.to_runtime(source, line)

        # Create a callback for when the goto actually finishes. We don't
        # want to send our response until then.
        def goto_finished(e: Exception | None):
            if e is not None:
                request.cant_handle(
                    f"Line {line} is not in the same code block as the current frame",
                    silent=True,
                )
            else:
                request.respond({})

        try:
            with _execution_errors(request):
                self._execution.goto_location(thread_id, source, line, goto_finished)
        except ValueError as exc:
            raise request.cant_handle(str(exc))

        # Response will happen when the line_change_callback happens
        return messaging.NO_RESPONSE
