# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.


from __future__ import annotations

import builtins
import dataclasses
import functools
import inspect
import keyword
import math
import os
import sys
import threading
from contextlib import contextmanager, nullcontext
from itertools import islice
from typing import TYPE_CHECKING, Callable, Iterator, Mapping

from debugpy.common import json, log, messaging
from debugpy.common._real_threading import RealCondition
from debugpy.common.messaging import JsonIOError, NoMoreMessages, Request
from debugpy.server import eval, evaluation, memory
from debugpy.server.adapters._request_helpers import require_thread
from debugpy.server.source_paths import SourcePaths
from debugpy.server.sources import SourceRegistry
from debugpy.server.tracing import Source, StackFrame
from debugpy.server.tracing._state import _cvar
from debugpy.server.inspect.repr import formatted_repr

if TYPE_CHECKING:
    from debugpy.server.inspect.repl import ReplFormatter
    from debugpy.server.tracing.tracer import Tracer


"""DAP state-inspection requests (threads, stacks, scopes, variables, evaluation, modules, source, completions)."""


# Default max_length for values copied to the clipboard ("Copy Value"). Much
# larger than the tooltip default so the full value is copied, but still bounded
# to guard against pathological reprs. See microsoft/debugpy#1819.
_CLIPBOARD_MAX_LENGTH = 1024 * 1024


# Completion types mapped to DAP CompletionItemType values
_COMPLETION_TYPE_CLASS = "class"
_COMPLETION_TYPE_FUNCTION = "function"
_COMPLETION_TYPE_FIELD = "field"
_COMPLETION_TYPE_MODULE = "module"
_COMPLETION_TYPE_PROPERTY = "property"
_COMPLETION_TYPE_KEYWORD = "keyword"
_COMPLETION_TYPE_VARIABLE = "variable"


def _completion_sort_text(name: str) -> str:
    """Rank public names ahead of single-underscore private and dunder names."""
    if name.startswith("__"):
        tier = "2"
    elif name.startswith("_"):
        tier = "1"
    else:
        tier = "0"
    return f"{tier}_{name}"


def _unblock_timeout(name: str, default: float) -> float:
    value = os.environ.get(
        "DEBUGPY_" + name, os.environ.get("PYDEVD_" + name, str(default))
    )
    try:
        timeout = float(value)
        if math.isfinite(timeout) and timeout <= threading.TIMEOUT_MAX:
            return timeout
    except ValueError:
        pass
    log.warning("Invalid {0} timeout: {1!r}; thread unblocking disabled", name, value)
    return -1.0


def _extract_token_and_qualifier(text: str, line: int, column: int) -> tuple[str, str]:
    """
    Extract the token (object path) and qualifier (partial attribute name) from text.

    For "foo.bar.ba|" returns ("foo.bar", "ba")
    For "some|" returns ("", "some")

    :param text: The input text
    :param line: 0-based line number
    :param column: 0-based column number
    :return: Tuple of (token, qualifier)
    """
    if line < 0:
        line = 0
    if column < 0:
        column = 0

    lines = text.splitlines()
    try:
        text = lines[line]
    except IndexError:
        return ("", "")

    if column >= len(text):
        column = len(text)

    text = text[:column]
    token = ""
    qualifier = ""

    # Walk backwards to find the identifier expression
    identifier_chars = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.")
    temp_token = []
    for i in range(column - 1, -1, -1):
        c = text[i]
        if c in identifier_chars:
            temp_token.append(c)
        else:
            break
    temp_token = "".join(reversed(temp_token))

    if "." in temp_token:
        parts = temp_token.split(".")
        token = ".".join(parts[:-1])
        qualifier = parts[-1]
    else:
        qualifier = temp_token

    return (token, qualifier)


def _get_completions(
    namespace: dict, token: str, qualifier: str, column: int
) -> list[dict]:
    """
    Get completions for the given token and qualifier in namespace.

    :param namespace: The namespace dict to search in (e.g., frame.f_locals merged with f_globals)
    :param token: The object path to complete attributes of (e.g., "foo.bar")
    :param qualifier: The partial attribute name being typed (e.g., "ba")
    :param column: DAP column (1-based) for calculating start position
    :return: List of DAP CompletionItem dicts
    """
    targets = []
    qualifier_lower = qualifier.lower()
    qualifier_len = len(qualifier)
    # start position: where the qualifier begins (0-based in DAP)
    start = column - qualifier_len - 1  # column is 1-based, convert to 0-based

    obj = None
    if token:
        # Completing attributes of an object
        try:
            # Use builtins.eval since we import the eval module which shadows the builtin
            obj = builtins.eval(token, namespace)
            candidates = dir(obj)
        except Exception:
            # Completion is best-effort: the partial expression may not evaluate
            # (syntax error, side-effecting attribute, etc.). Offer no candidates.
            return []
    else:
        # Completing global/local names and keywords
        candidates = list(namespace.keys())
        candidates.extend(dir(builtins))
        candidates.extend(keyword.kwlist)
        candidates = list(set(candidates))  # deduplicate

    for name in candidates:
        if name.lower().startswith(qualifier_lower):
            # Determine completion type
            completion_type = _COMPLETION_TYPE_VARIABLE
            try:
                is_property = False
                if token:
                    try:
                        static_val = inspect.getattr_static(obj, name)
                    except AttributeError:
                        static_val = None
                    if isinstance(static_val, (property, functools.cached_property)):
                        completion_type = _COMPLETION_TYPE_PROPERTY
                        is_property = True
                    else:
                        val = getattr(obj, name, None)
                else:
                    val = namespace.get(name) or getattr(builtins, name, None)

                if not is_property and val is not None:
                    if inspect.isclass(val):
                        completion_type = _COMPLETION_TYPE_CLASS
                    elif (
                        inspect.isfunction(val)
                        or inspect.ismethod(val)
                        or inspect.isbuiltin(val)
                    ):
                        completion_type = _COMPLETION_TYPE_FUNCTION
                    elif inspect.ismodule(val):
                        completion_type = _COMPLETION_TYPE_MODULE
                    else:
                        completion_type = _COMPLETION_TYPE_FIELD
            except Exception:
                # Determining the completion kind is best-effort; fall back to
                # the default variable type if introspection fails.
                pass

            # Check if it's a keyword
            if not token and keyword.iskeyword(name):
                completion_type = _COMPLETION_TYPE_KEYWORD

            targets.append(
                {
                    "label": name,
                    "sortText": _completion_sort_text(name),
                    "type": completion_type,
                    "start": start,
                    "length": qualifier_len,
                }
            )

    # Sort by sortText so wire order matches client ranking
    targets.sort(key=lambda t: t["sortText"])
    return targets


class _InspectionHandlers:
    _source_paths: SourcePaths | None = None
    _memory: memory.BytesRegistry
    _capabilities: Mapping[str, object] | None
    _rich_repl_formatter: ReplFormatter | None = None
    _variable_presentation: dict[str, object] | None = None
    _client_language: str = ""
    _tracer: Tracer

    def memory_reference(self, frame: StackFrame | None, value: object) -> str | None:
        if type(value) is not bytes or frame is None or frame.python_frame is None:
            return None
        capabilities = self._capabilities
        if not capabilities or not capabilities.get("supportsMemoryReferences", False):
            return None
        warning = False
        with _cvar:
            token, _ = self._tracer.inspection_stop_tokens(frame)
            if token is None or not self._tracer.is_thread_suspended(frame.thread):
                return None
            reference = self._memory.reference(
                frame.id, frame.thread.id, token, value
            )
            if reference is None:
                warning = self._memory.report_limit()
        if warning:
            log.warning("Memory reference omitted: bytes retention limit reached")
        return reference

    def readMemory_request(self, request: Request) -> dict[str, object]:
        reference = request.arguments.get("memoryReference")
        if not isinstance(reference, str):
            raise request.isnt_valid("memoryReference must be a string")
        try:
            offset = memory.read_offset(request.arguments.get("offset", ()))
            count = memory.read_count(request.arguments.get("count", ()))
        except ValueError as exc:
            raise request.isnt_valid("{0}", str(exc))
        error = None
        record = None
        with _cvar:
            try:
                record = self._memory.get(reference)
            except ValueError as exc:
                error = str(exc)
            else:
                frame = StackFrame.get(record.frame_id)
                token = None
                if frame is not None:
                    token, _ = self._tracer.inspection_stop_tokens(frame)
                if (
                    token is not record.stop_token
                    or frame is None
                    or not self._tracer.is_thread_suspended(frame.thread)
                ):
                    error = "Unknown or expired memoryReference"
        if error is not None or record is None:
            raise request.isnt_valid("{0}", error)
        return memory.read(record, offset, count)
    _sources: SourceRegistry | None = None

    def _module_state(self, module: dict) -> dict:
        source_paths = self._source_paths
        if source_paths is None or "path" not in module:
            return module
        return dict(
            module,
            path=source_paths.server_path(Source(module["path"])),
        )

    def threads_request(self, request: Request):
        # Sync all Python threads so that any threads initially registered
        # via _DummyThread get updated with their real Thread objects and
        # report correct user-assigned names.
        return {
            "threads": [
                {"id": thread.id, "name": thread.name}
                for thread in self._tracer.sync_and_prune_threads()
            ]
        }

    def modules_request(self, request: Request):
        """Handle DAP 'modules' request.

        Returns a list of loaded modules derived from sys.modules.
        Supports optional paging via startModule and moduleCount arguments.
        """
        start_module = request("startModule", 0)
        module_count = request("moduleCount", int, optional=True)

        all_modules = self._modules.loaded_modules()

        # Apply paging
        total_modules = len(all_modules)
        if not module_count:
            paged_modules = all_modules[start_module:]
        else:
            paged_modules = all_modules[start_module : start_module + module_count]

        return {
            "modules": [self._module_state(module) for module in paged_modules],
            "totalModules": total_modules,
        }

    def source_request(self, request: Request):
        """Handle DAP 'source' request — return source code by sourceReference."""
        source_ref = request("sourceReference", int)
        assert isinstance(source_ref, int)
        source = self._source_by_reference(request, source_ref)
        sources = self._sources
        assert sources is not None
        sources.refresh()
        self._send_source_events()
        try:
            content, mime_type = sources.content(source_ref)
        except (OSError, UnicodeError, SyntaxError, ValueError) as exc:
            raise request.isnt_valid(
                "Source unavailable for {0!r}: Cannot read source: {1}", source.path, exc
            )
        response = {"content": content}
        if mime_type is not None:
            response["mimeType"] = mime_type
        return response

    def _source_by_reference(self, request: Request, reference: int) -> Source:
        if type(reference) is not int or reference <= 0:
            raise request.isnt_valid(f"Source unavailable for sourceReference {reference}")
        if self._sources is None:
            raise request.isnt_valid(f"Unknown sourceReference: {reference}")
        try:
            return self._sources.resolve(reference)
        except ValueError as exc:
            raise request.isnt_valid("{0}", str(exc))

    def loadedSources_request(self, request: Request):
        if self._sources is None:
            raise request.cant_handle("loadedSources requires a launch or attach session")
        sources = self._sources.loaded_sources()
        self._send_source_events()
        return {"sources": sources}

    def _send_source_events(self):
        sources = self._sources
        if sources is None:
            return
        with sources.event_lock:
            for body in sources.drain_events():
                try:
                    self.channel.send_event("loadedSource", body)
                except JsonIOError as exc:
                    if exc.stream is not self.channel.stream or (
                        not isinstance(exc, NoMoreMessages)
                        and not isinstance(exc.cause, OSError)
                    ):
                        raise
                    log.warning("Closing channel after loadedSource event failure: {0}", exc)
                    try:
                        self.channel.close()
                    except OSError as close_error:
                        log.warning("I/O error closing source event channel: {0}", close_error)
                    break

    def _send_new_module_events(self, stack_frames):
        """Send DAP 'module' events for modules appearing in the stack trace.

        Only reports modules that appear in the stack frames, avoiding
        flooding the channel with events for every loaded module.
        """
        for frame_data in stack_frames:
            module_id = frame_data.get("moduleId")
            if module_id is None or module_id in self._reported_modules:
                continue
            try:
                self.channel.send_event(
                    "module",
                    {
                        "reason": "new",
                        "module": self._module_state(self._modules.get(module_id)),
                    },
                )
            except JsonIOError as exc:
                if exc.stream is not self.channel.stream or (
                    not isinstance(exc, NoMoreMessages)
                    and not isinstance(exc.cause, OSError)
                ):
                    raise
                log.warning(
                    "Closing channel after failure to send module event for module {0}: {1}",
                    module_id, exc,
                )
                try:
                    self.channel.close()
                except OSError as close_error:
                    log.warning(
                        "I/O error closing channel after module event failure: {0}",
                        close_error,
                    )
                break
            self._reported_modules.add(module_id)

    def stackTrace_request(self, request: Request):
        thread_id = request("threadId", int)
        start_frame = request("startFrame", 0)
        assert isinstance(start_frame, int)
        levels = request("levels", int, optional=True)
        if levels == ():
            levels = 0
        assert isinstance(levels, int)
        format_options = request("format", json.object(), optional=True)

        thread = require_thread(request, thread_id)

        # Inspection can run instrumented Python without disabling stops on peers.
        engine = self._tracer._engine
        previous_tracing = engine.suspend_current_thread_tracing()
        try:
            fmt = {}
            if format_options != ():
                assert isinstance(format_options, dict)
                fmt = format_options
            for _ in range(2):
                sources = self._sources
                observing = (
                    sources.observing() if sources is not None else nullcontext()
                )
                with observing:
                    try:
                        snapshot = thread.snapshot_stack_trace()
                    except ValueError:
                        raise request.isnt_valid(f"Thread {thread_id} is not suspended")
                    if snapshot is None:
                        continue
                    total_frames = len(snapshot.frames)
                    stop_frame = total_frames if levels == 0 else start_frame + levels
                    log.info("stackTrace info {0} {1}", start_frame, stop_frame)
                    observed_entries = None if sources is None else set()
                    observe_source = (
                        None
                        if sources is None
                        else sources.source_observer(observed_entries=observed_entries)
                    )
                    module_cache: dict[tuple[int, str], dict | None] = {}
                    frame_list = []
                    for frame in islice(snapshot.frames, start_frame, stop_frame):
                        frame_data = frame.to_dap(
                            fmt,
                            sources_by_filename=snapshot.sources_by_filename,
                            library_by_filename=snapshot.library_by_filename,
                        )
                        python_frame = frame.python_frame
                        if python_frame is not None:
                            frame_globals = python_frame.f_globals
                            mod_name = frame_globals.get("__name__")
                            if isinstance(mod_name, str):
                                mod_key = (id(frame_globals), mod_name)
                                if mod_key in module_cache:
                                    module = module_cache[mod_key]
                                else:
                                    module = module_cache[mod_key] = (
                                        self._modules.for_frame(python_frame)
                                    )
                            else:
                                module = None
                            if module is not None:
                                frame_data["moduleId"] = module["id"]
                        source = frame_data.get("source")
                        if isinstance(source, Source):
                            frame_data["source"] = (
                                source.__getstate__()
                                if observe_source is None
                                else observe_source(source)
                            )
                        frame_list.append(frame_data)

                    publish_slice = getattr(snapshot, "publish_slice", None)
                    if publish_slice is not None:
                        stack_slice = publish_slice(start_frame, stop_frame)
                    else:
                        full_stack = snapshot.publish()
                        stack_slice = (
                            None
                            if full_stack is None
                            else full_stack[start_frame:stop_frame]
                        )
                    if stack_slice is None:
                        continue
                    for frame_data, frame in zip(frame_list, stack_slice):
                        frame_data["id"] = frame.id
                    result = {
                        "stackFrames": frame_list,
                        "totalFrames": total_frames,
                    }

                    # Send module events after building the response.
                    # Only report modules that appear in the stack trace.
                    self._send_new_module_events(frame_list)
                    if sources is not None and start_frame == 0 and levels == 0:
                        sources.refresh(exclude=observed_entries)
                    self._send_source_events()

                    return result
            raise request.cant_handle(
                f"Thread {thread_id} changed state while collecting its stack"
            )
        finally:
            engine.resume_current_thread_tracing(previous_tracing)

    def exceptionInfo_request(self, request: Request):
        thread_id = request("threadId", int)
        thread = require_thread(request, thread_id)
        exc_info = thread.get_exception_info()
        if exc_info is None:
            raise request.cant_handle(
                f'No current exception on thread with "threadId":{thread_id}'
            )
        return exc_info

    def scopes_request(self, request: Request):
        frame_id = request("frameId", int)
        frame = StackFrame.get(frame_id)
        if frame is None:
            # This is fairly common when user quickly resumes after stopping on a breakpoint
            # or an exception, such that "scopes" request from the client gets processed at
            # the point where the frame is already invalidated.
            return request.isnt_valid(f'Invalid "frameId": {frame_id}', silent=True)
        return {"scopes": [scope.__getstate__() for scope in frame.scopes()]}

    def _parse_value_format(
        self, request: Request, property: str = "format", max_length: int = 1024
    ) -> eval.ValueFormat:
        presentation = self._variable_presentation or {}
        result = eval.ValueFormat(
            hex=False,
            max_length=max_length,  # VSCode limit for tooltips
            truncation_suffix="⌇⋯",
            circular_ref_marker="↻",
            show_object_address=bool(presentation.get("showObjectAddress", True)),
        )

        format = request(property, json.object())
        if format == {}:
            return result

        hex = format("hex", bool, optional=True)
        if hex != ():
            result.hex = hex

        max_length = format("debugpy.maxLength", int, optional=True)
        if max_length != ():
            result.max_length = max_length

        truncation_suffix = format("debugpy.truncationSuffix", str, optional=True)
        if truncation_suffix != ():
            result.truncation_suffix = truncation_suffix

        circular_ref_marker = format("debugpy.circularRefMarker", str, optional=True)
        if circular_ref_marker != ():
            result.circular_ref_marker = circular_ref_marker

        return result

    def _parse_name_format(self, request: Request) -> eval.ValueFormat:
        # Name format uses the same hex setting as value format (from "format" property)
        # but with a shorter max_length, and can be overridden by "debugpy.nameFormat"
        base_format = self._parse_value_format(request, max_length=32)
        override = self._parse_value_format(request, "debugpy.nameFormat", max_length=32)
        # Merge: if debugpy.nameFormat is specified, use it; otherwise use base format
        if override.hex or not base_format.hex:
            return override
        # Copy hex setting from base format
        return dataclasses.replace(override, hex=base_format.hex)

    def variables_request(self, request: Request):
        name_format = self._parse_name_format(request)
        value_format = self._parse_value_format(request)
        start = request("start", 0)
        if start < 0:
            return request.isnt_valid(f'Invalid "start": {start}')

        count = request("count", int, optional=True)
        if count == () or count == 0:
            count = None
        elif count < 0:
            return request.isnt_valid(f'Invalid "count": {count}')

        filter = request("filter", str, optional=True)
        if filter == ():
            filter = {"named", "indexed"}
        elif filter in ("named", "indexed"):
            filter = {filter}
        else:
            return request.isnt_valid(f'Invalid "filter": {filter!r}')

        container_id = request("variablesReference", int)
        container = eval.VariableContainer.get(container_id)
        if container is None:
            if self._client_language == "ja":
                return request.isnt_valid(
                    f'無効な "variablesReference": {container_id}'
                )
            return request.isnt_valid(f'Invalid "variablesReference": {container_id}')

        timeout = _unblock_timeout("UNBLOCK_THREADS_ON_VARIABLES_TIMEOUT", 3.0)
        with self._unblock_other_threads(container.frame, timeout):
            variables = list(
                container.variables(filter, name_format, value_format, start, count)
            )
            # Child formatting can run user code as well.
            return {"variables": [variable.__getstate__() for variable in variables]}

    @contextmanager
    def _unblock_other_threads(
        self, frame: StackFrame | None, timeout: float
    ) -> Iterator[None]:
        if timeout < 0 or frame is None or frame.thread is None:
            yield
            return

        thread_id = frame.thread.id
        stop_token, peer_stop_tokens = self._tracer.inspection_stop_tokens(frame)
        if stop_token is None:
            yield
            return
        lease = None
        finished = False
        lock = RealCondition()

        def on_timeout():
            nonlocal lease
            with lock:
                if not finished:
                    lease = self._tracer.resume_other_threads(
                        thread_id, stop_token, peer_stop_tokens
                    )

        timer = self._tracer.inspection_timer(timeout, on_timeout)
        try:
            timer.start()
            yield
        finally:
            timer.cancel()
            with lock:
                finished = True
                completed_lease = lease
            if completed_lease is not None:
                self._tracer.re_suspend_other_threads(completed_lease)

    def evaluate_request(self, request: Request):
        # DAP allows omitting frameId, especially for context="repl".
        # Tests use this to poke debuggee state via ScratchPad.
        context = request("context", str, optional=True)

        # "Copy Value" in the variables view sends an evaluate request with
        # context="clipboard". The default max_length is tuned for tooltips, which
        # would truncate the copied value; for the clipboard the user wants the
        # whole thing, so use a much larger default budget (still bounded to guard
        # against pathological/huge reprs, and still overridable via
        # "debugpy.maxLength"). See https://github.com/microsoft/debugpy/issues/1819.
        if context == "clipboard":
            format = self._parse_value_format(request, max_length=_CLIPBOARD_MAX_LENGTH)
        else:
            format = self._parse_value_format(request)
        format.context = context if context != () else None
        expr = request("expression", str)
        assert isinstance(expr, str)
        mode: evaluation.EvaluationMode = "repl" if context == "repl" else "eval"
        if mode == "repl" and self._variable_presentation is not None:
            format.numpy_array_summary = str(
                self._variable_presentation.get("numpyArraySummary", "off")
            )
        # Rich renders its own representations, including those of nested objects.
        formatter = None
        if mode == "repl" and not format.hex and format.show_object_address:
            formatter = self._rich_repl_formatter

        def evaluate(
            get_value: Callable[[], object], frame: StackFrame | None = None
        ) -> dict[str, object]:
            text = None
            try:
                value = get_value()
            except BaseException as exc:
                value = exc
            else:
                if formatter is not None and value is not None:
                    text = formatter(value, format)

            if frame is not None:
                return eval.Result(frame, value, format).to_response(text)
            return {
                "result": formatted_repr(value, format) if text is None else text,
                "variablesReference": 0,
                "type": getattr(type(value), "__name__", ""),
            }

        frame_id = request("frameId", int, optional=True)
        allow_breakpoints = self._debug_console_breakpoints and context == "repl"

        if frame_id != ():
            frame = StackFrame.get(frame_id)
            if frame is None:
                return request.isnt_valid(f'Invalid "frameId": {frame_id}', silent=True)

            if allow_breakpoints:

                def run_eval() -> tuple[object, bool]:
                    try:
                        return frame.evaluate(expr, mode), False
                    except BaseException as exc:
                        return exc, True

                def format_eval(eval_result: tuple[object, bool]) -> dict[str, object]:
                    value, failed = eval_result
                    text = None
                    if not failed and formatter is not None and value is not None:
                        text = formatter(value, format)
                    return eval.Result(frame, value, format).to_response(text)

                return self._execute_in_frame(
                    request,
                    frame,
                    run_eval,
                    unblock_timeout=_unblock_timeout("UNBLOCK_THREADS_TIMEOUT", -1.0),
                    allow_breakpoints=True,
                    post_callback=format_eval,
                )

            return self._execute_in_frame(
                request,
                frame,
                lambda: evaluate(lambda: frame.evaluate(expr, mode), frame),
                unblock_timeout=_unblock_timeout("UNBLOCK_THREADS_TIMEOUT", -1.0),
            )

        # No frameId: evaluate in the __main__ module globals.
        # This is sufficient for ScratchPad usage and basic REPL commands.
        globals_ = vars(sys.modules["__main__"])
        # ScratchPad expressions commonly reference sys.modules without importing
        # sys in __main__.
        globals_.setdefault("sys", sys)
        return evaluate(
            lambda: evaluation.evaluate(
                expr, globals_, globals_, mode, filename="<repl>"
            )
        )

    def _execute_in_frame(
        self,
        request,
        frame,
        callback,
        *,
        unblock_timeout=-1,
        allow_breakpoints=False,
        post_callback=None,
    ):
        def finish(result, error):
            if error is None:
                request.respond(result)
            else:
                request.cant_handle("{0}", str(error))

        try:
            self._tracer.execute_on_suspended_thread(
                frame.thread,
                callback,
                finish,
                channel=request.channel,
                frame=frame,
                unblock_timeout=unblock_timeout,
                allow_breakpoints=allow_breakpoints,
                post_callback=post_callback,
            )
        except ValueError as exc:
            raise request.cant_handle("{0}", str(exc))
        return messaging.NO_RESPONSE

    def completions_request(self, request: Request):
        text = request("text", str)
        column = request("column", int)
        # line is optional, defaults to 1
        line = request("line", 1)
        frame_id = request("frameId", int, optional=True)

        # Get the namespace for completions
        if frame_id != ():
            frame = StackFrame.get(frame_id)
            if frame is None:
                return request.isnt_valid(f'Invalid "frameId": {frame_id}', silent=True)
            # Merge globals and locals, with locals taking precedence
            namespace = {}
            namespace.update(frame.python_frame.f_globals)
            namespace.update(frame.python_frame.f_locals)
        else:
            # No frameId: use __main__ module globals
            namespace = vars(sys.modules["__main__"])
            namespace.setdefault("sys", sys)

        # Extract the token and qualifier from the text at the given position
        # DAP column is 1-based, convert to 0-based
        token, qualifier = _extract_token_and_qualifier(text, line - 1, column - 1)

        targets = _get_completions(namespace, token, qualifier, column)
        return {"targets": targets}

    def setVariable_request(self, request: Request):
        format = self._parse_value_format(request)
        name = request("name", str)
        value = request("value", str)
        container_id = request("variablesReference", int)
        container = eval.VariableContainer.get(container_id)
        if container is None:
            raise request.isnt_valid(f'Invalid "variablesReference": {container_id}')
        return self._execute_in_frame(
            request,
            container.frame,
            lambda: container.set_variable(name, value, format).__getstate__(),
        )

    def setExpression_request(self, request: Request):
        expr = request("expression", str)
        value = request("value", str)
        frame_id = request("frameId", int)
        value_format = self._parse_value_format(request)
        frame = StackFrame.get(frame_id)
        if frame is None:
            return request.isnt_valid(f'Invalid "frameId": {frame_id}', silent=True)
        def set_expression():
            frame.evaluate(f"{expr} = ({value})", "exec")
            result = frame.evaluate(expr)
            return eval.Value(frame, result, value_format).__getstate__()

        return self._execute_in_frame(request, frame, set_expression)
