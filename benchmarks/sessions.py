# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Run matched, long-lived debugging journeys without either debugger's test API."""

from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, suppress
from datetime import datetime, timezone
import json
from pathlib import Path
import queue
import random
import re
import shutil
import socket
import sys
import time
import urllib.request

from benchmarks import compare, statistics as stats
from benchmarks.dap import Client, DAPError
from benchmarks.process import ProcessTree


FIXTURES = Path(__file__).with_name("fixtures")
PREFIX = "DEBUGPY_SESSION:"
SCENARIOS = (
    "cli",
    "breakpoint_modes",
    "mutations",
    "exceptions",
    "breakpoint_scaling",
    "stack_scaling",
    "thread_scaling",
    "pytest",
    "web",
    "concurrent",
    "endurance",
)
SHAPES = {
    "cli": ((2, 0, 16), (4, 24, 96)),
    "breakpoint_modes": (
        ("conditional", 200),
        ("hit_count", 200),
        ("logpoint", 40),
    ),
    "mutations": ((4,),),
    "exceptions": (("raised",), ("uncaught",)),
    "breakpoint_scaling": ((1,), (16,), (64,), (256,)),
    "stack_scaling": ((8,), (32,), (128,), (256,)),
    "thread_scaling": ((1,), (8,), (32,), (128,)),
    "endurance": ((120, 12, 96),),
}
INITIALIZE = {**compare.INITIALIZE, "supportsStartDebuggingRequest": False}
require = compare.require
# CPython 3.10 on Windows can intermittently fault during late process teardown
# (python/cpython#105400). Remove after Python 3.10 support ends in debugpy 2.
_WIN_PY310_TEARDOWN_EXIT_CODES = (-1073741819, 3221225477)
_WIN_PY310_TEARDOWN_RETRY_REASON = "win32_py310_teardown_access_violation"


def _is_win_py310():
    return sys.platform == "win32" and sys.version_info[:2] == (3, 10)


def _has_dap_stderr(sample):
    return any(
        record.get("direction") == "receive"
        and (message := record.get("message", {})).get("event") == "output"
        and (body := message.get("body", {})).get("category") == "stderr"
        and bool(body.get("output"))
        for key in ("transcript", "child_transcript")
        for record in sample.get(key, ())
    )


def _can_retry_win_py310_teardown_crash(sample):
    return (
        _is_win_py310()
        and sample.get("status") == "failed"
        and sample.get("retryable_failure") == _WIN_PY310_TEARDOWN_RETRY_REASON
        and sample.get("cleanup", {}).get("directory_error") is None
    )


class Unsupported(DAPError):
    """The debugger explicitly does not advertise an operation we need."""


def lines(path):
    return {
        line.split("# perf:", 1)[1].strip(): number
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "# perf:" in line
    }


def endpoint_from(body, *, internal):
    values = body.get("sockets", ())
    # Port zero is allocated by the adapter, never selected by a close/rebind race.
    for endpoint in values:
        if (
            endpoint.get("internal") is internal
            and endpoint.get("host") in ("127.0.0.1", "::1", "localhost")
            and type(port := endpoint.get("port")) is int
            and 0 < port <= 65535
        ):
            return endpoint["host"], port
    return None


def markers(output):
    result = []
    for line in output.splitlines():
        if line.startswith(PREFIX):
            try:
                marker = json.loads(line[len(PREFIX) :])
            except json.JSONDecodeError as exc:
                raise DAPError(f"Malformed session marker: {line}") from exc
            require(
                isinstance(marker, dict) and isinstance(marker.get("kind"), str),
                "Invalid session marker",
            )
            result.append(marker)
    return result


def validate_runtime(python, cell, observed):
    require(len(observed) == 1, "Missing or duplicate runtime identity")
    runtime = observed[0]
    require(
        compare.same_interpreter(runtime["python"], python), "Wrong session interpreter"
    )
    loaded = runtime["debugger"]
    require(
        isinstance(loaded, list)
        and len(loaded) == 2
        and Path(loaded[0]).resolve() == cell.package.resolve()
        and isinstance(loaded[1], str),
        "Session imported the wrong debugger",
    )
    return runtime


def locals_in(client, frame):
    reference, scopes = compare.locals_reference(client, frame)
    body, duration = client.request("variables", {"variablesReference": reference})
    variables = body.get("variables")
    require(
        isinstance(variables, list)
        and all(isinstance(item, dict) for item in variables),
        "Missing session locals",
    )
    return {entry["name"]: entry for entry in variables}, scopes, duration


class Journey:
    def __init__(self, tree, client, sample):
        self.tree, self.client, self.sample = tree, client, sample
        self.actions = sample["actions_ns"]
        self.capabilities = {}
        self.deferred_exit_code = None
        self.deferred_exit_failure = None

    def measure(self, metric, duration):
        require(type(duration) is int and duration > 0, f"Invalid {metric} duration")
        self.actions.setdefault(metric, []).append(duration)

    def _request_with_size(self, command, arguments=None):
        if hasattr(self.client, "request_with_size"):
            return self.client.request_with_size(command, arguments)
        body, duration = self.client.request(command, arguments)
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        return body, duration, len(encoded)

    def _response_with_size(self, request, command):
        if hasattr(self.client, "response_with_size"):
            return self.client.response_with_size(request, command)
        body, received = self.client.response(request, command)
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        return body, received, len(encoded)

    def _check_capabilities(self, breakpoints, filters, required_capabilities):
        for capability in required_capabilities:
            if not self.capabilities.get(capability):
                raise Unsupported(f"Debugger does not advertise {capability}")
        for locations in breakpoints.values():
            if any("condition" in item for item in locations) and not (
                self.capabilities.get("supportsConditionalBreakpoints")
            ):
                raise Unsupported("Debugger does not advertise conditional breakpoints")
            if any("hitCondition" in item for item in locations) and not (
                self.capabilities.get("supportsHitConditionalBreakpoints")
            ):
                raise Unsupported("Debugger does not advertise hit-count breakpoints")
            if any("logMessage" in item for item in locations) and not (
                self.capabilities.get("supportsLogPoints")
            ):
                raise Unsupported("Debugger does not advertise logpoints")
        if filters:
            if not self.capabilities.get("supportsExceptionInfoRequest"):
                raise Unsupported("Debugger does not advertise exception inspection")
            advertised = {
                item.get("filter")
                for item in self.capabilities.get("exceptionBreakpointFilters", ())
                if isinstance(item, dict)
            }
            for flt in filters:
                if flt not in advertised:
                    raise Unsupported(
                        f"Debugger does not advertise exception filter {flt!r}"
                    )

    def begin(
        self,
        name,
        arguments,
        breakpoints,
        filters,
        on_pending=None,
        *,
        required_capabilities=(),
    ):
        self.capabilities, duration = self.client.request("initialize", INITIALIZE)
        self.measure("adapter_initialize", duration)
        self._check_capabilities(breakpoints, filters, required_capabilities)
        request, sent = self.client.send(name, arguments)
        if on_pending is not None:
            on_pending()
        _, received = self.client.event("initialized")
        self.measure(f"{name}_to_initialized", received - sent)
        for path, locations in breakpoints.items():
            body, duration, wire_bytes = self._request_with_size(
                "setBreakpoints",
                {"source": {"path": str(path)}, "breakpoints": locations},
            )
            accepted = body.get("breakpoints", ())
            require(
                isinstance(accepted, list),
                f"Malformed breakpoints response for {path.name}: {body}",
            )
            verified = sum(
                isinstance(actual, dict) and actual.get("verified") is True
                for actual in accepted
            )
            exact = sum(
                isinstance(actual, dict)
                and actual.get("verified") is True
                and actual.get("line", expected["line"]) == expected["line"]
                for actual, expected in zip(accepted, locations)
            )
            self.sample.setdefault("breakpoint_observations", []).append(
                {
                    "file": path.name,
                    "requested": len(locations),
                    "returned": len(accepted),
                    "verified": verified,
                    "exact_lines": exact,
                    "response_bytes": wire_bytes,
                }
            )
            require(
                len(accepted) == len(locations) and exact == len(locations),
                f"Breakpoints not bound at requested locations in {path.name}: {accepted}",
            )
            self.measure("set_breakpoints", duration)
        self.client.request("setExceptionBreakpoints", {"filters": filters})
        self.client.request("configurationDone")
        _, received = self.client.response(request, name)
        self.measure(f"{name}_configured", received - sent)
        return sent

    def launch(
        self,
        program,
        arguments,
        breakpoints,
        *,
        filters=(),
        subprocesses=False,
        required_capabilities=(),
    ):
        return self.begin(
            "launch",
            {
                "name": "performance",
                "type": "python",
                "request": "launch",
                "python": [self.tree.command[0], "-Xfrozen_modules=off"],
                "program": str(program),
                "args": list(map(str, arguments)),
                "cwd": str(self.tree.cwd),
                "console": "internalConsole",
                "subProcess": subprocesses,
                "redirectOutput": True,
            },
            breakpoints,
            list(filters),
            required_capabilities=required_capabilities,
        )

    def stack(self, thread, path, expected, *, recursive=0, suffix=""):
        request, sent = self.client.send(
            "stackTrace", {"threadId": thread, "startFrame": 0, "levels": 60}
        )
        body, received = self.client.response(request, "stackTrace")
        self.measure("stack" + suffix, received - sent)
        frames = body.get("stackFrames")
        require(isinstance(frames, list) and frames, "Missing session stack")
        top = frames[0]
        require(
            Path(top.get("source", {}).get("path", "")).resolve() == path
            and top.get("line") in expected
            and type(top.get("id")) is int,
            f"Wrong logical stop (expected {path.name}:{expected}): {top}",
        )
        if recursive:
            require(
                sum(
                    frame.get("name") == "transform"
                    and Path(frame.get("source", {}).get("path", "")).resolve() == path
                    for frame in frames
                )
                == recursive,
                "Missing recursive frames",
            )
        self.sample["stacks"].append(
            {"name": top.get("name"), "file": path.name, "line": top["line"]}
        )
        return top["id"], top["line"], received

    def stopped(self, reason):
        stop, received = self.client.event("stopped")
        thread = stop.get("threadId")
        require(
            stop.get("reason") == reason and type(thread) is int, f"Wrong stop: {stop}"
        )
        return thread, received

    def step(self, command, thread, path, expected, suffix=""):
        request, sent = self.client.send(command, {"threadId": thread})
        self.client.response(request, command)
        stopped_thread, received = self.stopped("step")
        require(stopped_thread == thread, f"{command} stopped the wrong thread")
        self.measure(command + "_to_stop" + suffix, received - sent)
        _, line, stack_received = self.stack(
            thread, path, expected, suffix="_after_" + command + suffix
        )
        self.measure(command + "_to_stack" + suffix, stack_received - sent)
        return line, sent, stack_received

    def resume(self, thread):
        _, duration = self.client.request("continue", {"threadId": thread})
        self.measure("continue", duration)

    def watch(self, frame, expression, expected, *, context="watch", suffix=""):
        body, duration = self.client.request(
            "evaluate", {"frameId": frame, "expression": expression, "context": context}
        )
        require(
            body.get("result") == str(expected), f"Incorrect {context} value: {body}"
        )
        self.measure("evaluate_" + context + suffix, duration)

    def output(self, category, *, include_sourced=True):
        with self.client.lock:
            return "".join(
                body.get("output", "")
                for record in self.sample["transcript"]
                if record["direction"] == "receive"
                and (message := record["message"]).get("event") == "output"
                and (body := message.get("body", {})).get("category") == category
                and (include_sourced or "source" not in body)
            )

    def wait_marker(self, kind):
        found = None

        def match(body):
            nonlocal found
            if body.get("category") != "stdout":
                return False
            stdout = self.output("stdout", include_sourced=False)
            # Only parse complete lines while output is still arriving.
            found = next(
                (
                    item
                    for item in markers(stdout[: stdout.rfind("\n") + 1])
                    if item.get("kind") == kind
                ),
                None,
            )
            return found is not None

        self.client.event("output", match=match)
        assert found is not None
        return found

    def end(self, *, launched, expected_stops, expect_nonzero_exit=False):
        if launched:
            exited, _ = self.client.event("exited")
            code = exited.get("exitCode")
            if expect_nonzero_exit:
                require(
                    type(code) is int and code != 0,
                    f"Expected non-zero debuggee exit: {exited}",
                )
            elif (
                _is_win_py310()
                and type(code) is int
                and code in _WIN_PY310_TEARDOWN_EXIT_CODES
            ):
                # Finish protocol shutdown and marker validation before deciding
                # whether this matches the Windows Python 3.10 teardown fault.
                self.deferred_exit_code = code
                self.deferred_exit_failure = f"Debuggee failed: {exited}"
            else:
                require(code == 0, f"Debuggee failed: {exited}")
        self.client.event("terminated")
        self.measure("disconnect", self.client.disconnect_stdio())
        code = self.tree.wait(self.client.timeout)
        require(code == 0, f"Adapter exited with code {code}")
        stops = sum(
            record["direction"] == "receive"
            and record["message"].get("event") == "stopped"
            for record in self.sample["transcript"]
        )
        require(stops == expected_stops, f"Unexpected debugger stop count: {stops}")


def cli(journey, path, worker, scenario, shape, resources):
    client, tree = journey.client, journey.tree
    rounds, depth, width = shape
    endurance = scenario == "endurance"
    suffix = "_deep" if depth else "_shallow"
    location = lines(path)
    step_in = lines(worker)["leaf"]
    points = [{"line": location["stop"]}]
    if depth:
        # Install additional reachable and cold breakpoints before the session,
        # then exercise a single repeatedly hit breakpoint at the leaf.
        points += [
            {"line": location[key], "condition": "False"} for key in ("call", "after")
        ]
        points += [
            {"line": line}
            for marker, line in location.items()
            if marker.startswith("cold")
        ]
    launched_at = journey.launch(
        path, (*shape, int(endurance), int(resources)), {path: points}
    )
    if resources:
        baseline_port = journey.wait_marker("baseline_wait").get("port")
        arrived_ns = time.perf_counter_ns()
        require(
            type(baseline_port) is int and 0 < baseline_port <= 65535,
            "Invalid baseline fixture port",
        )
        journey.sample["resource_snapshots"].append(
            {"phase": "baseline", **tree.snapshot()}
        )
        with socket.create_connection(
            ("127.0.0.1", baseline_port), timeout=client.timeout
        ):
            pass
        launched_at += time.perf_counter_ns() - arrived_ns
    for index in range(rounds):
        thread, _ = journey.stopped("breakpoint")
        frame, _, stack_received = journey.stack(
            thread, path, (location["stop"],), recursive=depth + 1, suffix=suffix
        )
        if index == 0:
            journey.measure("launch_to_first_stack", stack_received - launched_at)
        local, scopes, duration = locals_in(client, frame)
        journey.measure("scopes" + suffix, scopes)
        journey.measure("variables_locals" + suffix, duration)
        require(
            local.get("value", {}).get("value") == str(index), "Wrong inspected round"
        )
        journey.watch(frame, "value + items[-1]", index + width - 1, suffix=suffix)
        if index == 0 or not endurance:
            journey.watch(frame, "value * 3", index * 3, context="repl", suffix=suffix)
            metric = "variables_page" + suffix
            timing = {}
            page = compare.variable_page(
                client,
                local["items"]["variablesReference"],
                width // 2,
                4,
                timing,
                metric,
            )
            journey.measure(metric, timing[metric])
            journey.sample["pages"].append(page)
        if resources and index in {0, rounds // 2, rounds - 1}:
            journey.sample["resource_snapshots"].append(
                {"phase": "suspended", "round": index, **tree.snapshot()}
            )
        if not endurance or index % 20 == 0:
            journey.step("next", thread, path, (location["call"],), suffix)
            journey.step("stepIn", thread, worker, (step_in,), suffix)
            after, sent, stack_received = journey.step(
                "stepOut", thread, path, (location["after"], location["call"]), suffix
            )
            journey.sample["step_out_landings"].append(
                "after_call" if after == location["after"] else "call"
            )
            if after == location["call"]:
                # Normalize to the same user-visible destination; preserve the
                # extra request and do not compare one-step latencies.
                _, _, stack_received = journey.step(
                    "next",
                    thread,
                    path,
                    (location["after"],),
                    "_after_step_out" + suffix,
                )
            journey.measure("step_out_to_after_call" + suffix, stack_received - sent)
        journey.resume(thread)
    if resources:
        port = journey.wait_marker("idle_wait").get("port")
        require(type(port) is int and 0 < port <= 65535, "Invalid idle fixture port")
        journey.sample["resource_snapshots"].append(
            {"phase": "idle", **tree.snapshot()}
        )
        started = time.perf_counter_ns()
        before = tree.snapshot(cpu=True)
        time.sleep(0.25)
        after = tree.snapshot(cpu=True)
        elapsed = time.perf_counter_ns() - started
        require(before["pids"] == after["pids"], "Idle process membership changed")
        idle_cpu = after["cpu_time_ns"] - before["cpu_time_ns"]
        require(idle_cpu >= 0, "Invalid idle CPU delta")
        journey.sample["idle"] = {"elapsed_ns": elapsed, "cpu_time_ns": idle_cpu}
        with socket.create_connection(("127.0.0.1", port), timeout=client.timeout):
            pass
    journey.wait_marker("idle")
    threads, _ = client.request("threads")
    main = [
        item["id"]
        for item in threads.get("threads", [])
        if item["name"] == "MainThread"
    ]
    require(len(main) == 1, "Could not identify the main thread for pause")
    request, sent = client.send("pause", {"threadId": main[0]})
    client.response(request, "pause")
    thread, _ = journey.stopped("pause")
    require(thread == main[0], "Pause stopped the wrong thread")
    # The marker can reach the driver before its print returns.
    pause_lines = range(location["pause_ready"], location["pause"] + 1)
    _, _, stack_received = journey.stack(thread, path, pause_lines, suffix="_pause")
    journey.measure("pause_to_stack", stack_received - sent)
    (tree.cwd / "release").touch()
    journey.resume(thread)
    stepped = (rounds + 19) // 20 if endurance else rounds
    journey.end(
        launched=True,
        expected_stops=rounds
        + 3 * stepped
        + 1
        + journey.sample["step_out_landings"].count("call"),
    )
    expected = {
        "rounds": rounds,
        "checksum": rounds * (rounds - 1) + rounds * (width + 4),
        "automatic_gc": not endurance,
    }
    return {"debuggee": expected}


def write_breakpoint_fixture(path, max_points=256):
    body = [
        "import sys",
        "import time",
        "from session_app import emit, result, runtime",
        "",
        "def cold_block(seed):",
        "    total = seed",
    ]
    for index in range(max_points):
        body.append(f"    total += {index + 1}  # perf:bp_{index}")
    body += [
        "    return total",
        "",
        "def run_work(count):",
        "    runtime()",
        "    started = time.perf_counter_ns()",
        "    acc = 0",
        "    for step in range(64):",
        "        acc += step + 1",
        "    hit = acc + count  # perf:bp_hit",
        "    emit('timing', requested=count, execution_ns=time.perf_counter_ns() - started)",
        "    result(requested=count, checksum=hit)",
        "",
        "if __name__ == '__main__':",
        "    run_work(int(sys.argv[1]))",
        "",
    ]
    path.write_text("\n".join(body), encoding="utf-8")


def _timing_marker(journey):
    found = [
        item
        for item in markers(journey.output("stdout", include_sourced=False))
        if item["kind"] == "timing"
    ]
    require(len(found) == 1, f"Missing or duplicate timing marker: {found}")
    return found[0]


def breakpoint_modes_journey(journey, app, shape):
    mode, iterations = shape
    line = lines(app)["bp_mode"]
    spec = {"line": line}
    if mode == "conditional":
        spec["condition"] = "step % 50 == 49"
    elif mode == "hit_count":
        spec["hitCondition"] = "%50"
    elif mode == "logpoint":
        spec["logMessage"] = "perf log {step}:{acc}"
    else:
        raise ValueError(f"Unknown breakpoint mode: {mode}")
    started_from = journey.launch(
        app, ["breakpoint_modes", mode, iterations], {app: [spec]}
    )
    if mode == "logpoint":
        journey.end(launched=True, expected_stops=0)
        expected_logs = [
            f"{step}:{step * (step + 1) // 2}" for step in range(iterations)
        ]
        actual_logs = re.findall(
            r"perf log (\d+:\d+)",
            journey.output("stdout") + journey.output("console"),
        )
        require(actual_logs == expected_logs, "Incorrect logpoint output")
        journey.measure("logpoint_wall", _timing_marker(journey)["loop_wall_ns"])
    else:
        expected_steps = [step for step in range(iterations) if step % 50 == 49]
        for expected_step in expected_steps:
            thread, stopped_at = journey.stopped("breakpoint")
            journey.measure(f"{mode}_stop", stopped_at - started_from)
            frame, _, stack_received = journey.stack(
                thread, app, (line,), suffix=f"_{mode}"
            )
            journey.measure(f"{mode}_to_stack", stack_received - started_from)
            journey.watch(frame, "step", expected_step)
            started_from = time.perf_counter_ns()
            journey.resume(thread)
        journey.end(launched=True, expected_stops=len(expected_steps))
        journey.measure(f"{mode}_loop_wall", _timing_marker(journey)["loop_wall_ns"])
    return {
        "debuggee": {
            "mode": mode,
            "iterations": iterations,
            "checksum": iterations * (iterations + 1) // 2,
        }
    }


def mutations_journey(journey, app, shape):
    (rounds,) = shape
    line = lines(app)["mutate_stop"]
    journey.launch(
        app,
        ["mutations", rounds],
        {app: [{"line": line}]},
        required_capabilities=("supportsSetVariable", "supportsSetExpression"),
    )
    expected_observed = []
    for index in range(rounds):
        thread, _ = journey.stopped("breakpoint")
        frame, _, _ = journey.stack(thread, app, (line,))
        locals_ref, scopes = compare.locals_reference(journey.client, frame)
        body, duration = journey.client.request(
            "variables", {"variablesReference": locals_ref}
        )
        variables = body.get("variables")
        require(
            isinstance(variables, list)
            and all(isinstance(item, dict) for item in variables),
            "Missing session locals",
        )
        local = {entry["name"]: entry for entry in variables}
        journey.measure("scopes", scopes)
        journey.measure("variables_locals", duration)
        require(
            local.get("scalar", {}).get("value") == str(index),
            "Wrong pre-edit scalar value",
        )
        box_ref = local.get("box", {}).get("variablesReference")
        require(type(box_ref) is int and box_ref > 0, "Missing mutable Box variable")
        new_scalar = index + 100
        updated, edit_ns = journey.client.request(
            "setVariable",
            {
                "variablesReference": locals_ref,
                "name": "scalar",
                "value": str(new_scalar),
            },
        )
        require(
            updated.get("value") == str(new_scalar),
            f"Unexpected local setVariable response: {updated}",
        )
        journey.measure("set_variable_local", edit_ns)
        new_item = index + 200
        updated, edit_ns = journey.client.request(
            "setVariable",
            {
                "variablesReference": box_ref,
                "name": "item",
                "value": str(new_item),
            },
        )
        require(
            updated.get("value") == str(new_item),
            f"Unexpected attribute setVariable response: {updated}",
        )
        journey.measure("set_variable_attribute", edit_ns)
        new_elem = index + 300
        updated, edit_ns = journey.client.request(
            "setExpression",
            {
                "frameId": frame,
                "expression": "items[0]",
                "value": str(new_elem),
            },
        )
        require(
            updated.get("value") == str(new_elem),
            f"Unexpected subscript setExpression response: {updated}",
        )
        journey.measure("set_expression_subscript", edit_ns)
        new_target = index + 400
        updated, edit_ns = journey.client.request(
            "setExpression",
            {
                "frameId": frame,
                "expression": "target",
                "value": str(new_target),
            },
        )
        require(
            updated.get("value") == str(new_target),
            f"Unexpected local setExpression response: {updated}",
        )
        journey.measure("set_expression", edit_ns)
        expected_observed.append(
            new_scalar + new_item + new_elem + new_target + index + 1
        )
        journey.resume(thread)
    journey.end(launched=True, expected_stops=rounds)
    return {"debuggee": {"rounds": rounds, "observed": expected_observed}}


def exceptions_journey(journey, app, shape):
    (kind,) = shape
    rounds = 4
    location = lines(app)
    started_from = journey.launch(
        app, ["exceptions", kind, rounds], {}, filters=(kind,)
    )
    if kind == "raised":
        for index in range(rounds):
            thread, stopped_at = journey.stopped("exception")
            journey.measure("exception_stop", stopped_at - started_from)
            _, _, stack_received = journey.stack(
                thread, app, (location["raised_site"],), suffix="_exception"
            )
            journey.measure("exception_to_stack", stack_received - started_from)
            body, duration = journey.client.request(
                "exceptionInfo", {"threadId": thread}
            )
            require(
                "ValueError" in body.get("exceptionId", "")
                and f"perf-raised-{index}" in json.dumps(body),
                f"Unexpected raised exceptionInfo: {body}",
            )
            journey.measure("exception_info", duration)
            started_from = time.perf_counter_ns()
            journey.resume(thread)
        journey.end(launched=True, expected_stops=rounds)
    elif kind == "uncaught":
        thread, stopped_at = journey.stopped("exception")
        journey.measure("exception_stop", stopped_at - started_from)
        _, _, stack_received = journey.stack(
            thread, app, (location["uncaught_site"],), suffix="_exception"
        )
        journey.measure("exception_to_stack", stack_received - started_from)
        body, duration = journey.client.request("exceptionInfo", {"threadId": thread})
        require(
            "RuntimeError" in body.get("exceptionId", "")
            and "perf-uncaught" in json.dumps(body),
            f"Unexpected uncaught exceptionInfo: {body}",
        )
        journey.measure("exception_info", duration)
        journey.resume(thread)
        journey.end(launched=True, expected_stops=1, expect_nonzero_exit=True)
    else:
        raise ValueError(f"Unknown exception benchmark kind: {kind}")
    expected_caught = sum(len(f"perf-raised-{index}") for index in range(rounds))
    return {"debuggee": {"mode": kind, "rounds": rounds, "caught": expected_caught}}


def breakpoint_scaling_journey(journey, cwd, shape):
    (count,) = shape
    target = cwd / "generated_breakpoints.py"
    write_breakpoint_fixture(target)
    location = lines(target)
    points = [{"line": location[f"bp_{index}"]} for index in range(count - 1)] + [
        {"line": location["bp_hit"]}
    ]
    launched_at = journey.launch(target, [count], {target: points})
    thread, stopped_at = journey.stopped("breakpoint")
    journey.measure("launch_to_stop", stopped_at - launched_at)
    frame, _, stack_received = journey.stack(thread, target, (location["bp_hit"],))
    journey.measure("launch_to_first_stack", stack_received - launched_at)
    journey.watch(frame, "acc", 64 * 65 // 2)
    journey.resume(thread)
    journey.end(launched=True, expected_stops=1)
    journey.measure("configured_execution", _timing_marker(journey)["execution_ns"])
    return {"debuggee": {"requested": count, "checksum": 64 * 65 // 2 + count}}


def stack_scaling_journey(journey, app, shape):
    (depth,) = shape
    rounds = 2
    line = lines(app)["stack_leaf"]
    launched_at = journey.launch(
        app, ["stack_scaling", depth, rounds], {app: [{"line": line}]}
    )
    for index in range(rounds):
        thread, _ = journey.stopped("breakpoint")
        for kind, levels, expected_recursive in (
            ("page", 20, min(20, depth)),
            ("full", depth + 16, depth),
        ):
            request, sent = journey.client.send(
                "stackTrace",
                {"threadId": thread, "startFrame": 0, "levels": levels},
            )
            body, received, wire_bytes = journey._response_with_size(
                request, "stackTrace"
            )
            journey.measure(f"stack_{kind}", received - sent)
            if index == 0 and kind == "page":
                journey.measure("launch_to_first_stack", received - launched_at)
            frames = body.get("stackFrames")
            require(isinstance(frames, list) and frames, "Missing scaled stack")
            top = frames[0]
            require(
                Path(top.get("source", {}).get("path", "")).resolve() == app
                and top.get("line") == line
                and top.get("name") == "scale_stack",
                f"Wrong top frame for stack_{kind}: {top}",
            )
            app_frames = [
                frame
                for frame in frames
                if Path(frame.get("source", {}).get("path", "")).resolve() == app
            ]
            recursive_count = sum(
                frame.get("name") == "scale_stack" for frame in app_frames
            )
            require(
                1 <= recursive_count <= expected_recursive,
                f"Invalid recursive frame count ({recursive_count}): {frames[:3]}",
            )
            truncated = recursive_count < expected_recursive
            if kind == "full" and not truncated:
                require(
                    app_frames[-1].get("name") == "<module>",
                    f"Missing module bottom frame: {app_frames[-1]}",
                )
            journey.sample.setdefault("stack_observations", []).append(
                {
                    "kind": kind,
                    "round": index,
                    "requested_levels": levels,
                    "expected_recursive": expected_recursive,
                    "returned_frames": len(frames),
                    "recursive_frames": recursive_count,
                    "truncated": truncated,
                    "response_bytes": wire_bytes,
                }
            )
        journey.resume(thread)
    journey.end(launched=True, expected_stops=rounds)
    return {"debuggee": {"depth": depth, "rounds": rounds, "checksum": depth * rounds}}


def thread_scaling_journey(journey, app, shape):
    (worker_count,) = shape
    rounds = 2
    line = lines(app)["thread_stop"]
    expected_workers = {f"perf-worker-{index}" for index in range(worker_count)}
    launched_at = journey.launch(
        app, ["thread_scaling", worker_count, rounds], {app: [{"line": line}]}
    )
    for index in range(rounds):
        stopped_thread, _ = journey.stopped("breakpoint")
        if index == 0:
            _, _, first_stack = journey.stack(stopped_thread, app, (line,))
            journey.measure("launch_to_first_stack", first_stack - launched_at)
        else:
            journey.stack(stopped_thread, app, (line,))
        body, duration, wire_bytes = journey._request_with_size("threads")
        journey.measure("threads", duration)
        entries = body.get("threads")
        require(
            isinstance(entries, list) and entries,
            f"Missing threads response: {body}",
        )
        seen_ids = set()
        names = []
        for entry in entries:
            require(
                isinstance(entry, dict)
                and type(entry.get("id")) is int
                and isinstance(entry.get("name"), str)
                and bool(entry["name"]),
                f"Malformed thread entry: {entry}",
            )
            require(
                entry["id"] not in seen_ids,
                f"Duplicate thread id in threads response: {entries}",
            )
            seen_ids.add(entry["id"])
            names.append(entry["name"])
        require(
            stopped_thread in seen_ids,
            f"Stopped thread {stopped_thread} missing from threads response",
        )
        require(
            "MainThread" in names,
            f"MainThread missing from threads response: {names}",
        )
        worker_entries = [name for name in names if name.startswith("perf-worker-")]
        matched_workers = set(worker_entries)
        require(
            len(worker_entries) == worker_count and matched_workers == expected_workers,
            f"Expected {worker_count} unique perf-worker-* threads, got {worker_entries}",
        )
        extra_threads = sorted(
            name
            for name in names
            if name != "MainThread" and name not in expected_workers
        )
        journey.sample.setdefault("thread_observations", []).append(
            {
                "round": index,
                "requested_workers": worker_count,
                "returned_threads": len(entries),
                "matched_workers": len(matched_workers),
                "has_main_thread": True,
                "extra_threads": extra_threads,
                "response_bytes": wire_bytes,
            }
        )
        journey.resume(stopped_thread)
    journey.end(launched=True, expected_stops=rounds)
    return {
        "debuggee": {
            "workers": worker_count,
            "rounds": rounds,
            "joined": worker_count,
            "checksum": rounds * (rounds + 1) // 2,
        }
    }


def pytest_journey(journey, app, integration):
    journey.launch(
        integration,
        ["pytest"],
        {app: [{"line": lines(app)["stop"]}]},
        filters=("raised",),
    )
    thread, _ = journey.stopped("breakpoint")
    frame, _, _ = journey.stack(thread, app, (lines(app)["stop"],))
    journey.watch(frame, "value", 3)
    journey.resume(thread)
    thread, _ = journey.stopped("exception")
    journey.stack(thread, integration, (lines(integration)["assert"],))
    body, duration = journey.client.request("exceptionInfo", {"threadId": thread})
    require(
        "AssertionError" in body.get("exceptionId", ""), f"Wrong test exception: {body}"
    )
    journey.measure("exception_info", duration)
    journey.resume(thread)
    journey.end(launched=True, expected_stops=2)
    return {"debuggee": {"pytest_exit": 1}}


def read_stdout(tree, chunks, output):
    def drain():
        while line := tree.process.stdout.readline():
            text = line.decode("utf-8", errors="replace")
            chunks.append(text)
            try:
                for marker in markers(text):
                    if marker["kind"] == "service":
                        output.put(marker["port"])
            except DAPError as exc:
                output.put(exc)
                return
        output.put(DAPError("Service process closed stdout"))

    tree.start_reader(drain, "benchmark-fixture-stdout")


def web_journey(journey, app, integration, stack, trees, sample):
    tree, client = journey.tree, journey.client
    service = ProcessTree(
        tree.command[0],
        integration,
        ["web"],
        tree.env,
        tree.cwd,
        measure_resources=tree.measure_resources,
    )
    trees.append(service)
    stack.enter_context(service)
    endpoints = queue.Queue()
    chunks = []
    sample["fixture_stdout"] = chunks
    read_stdout(service, chunks, endpoints)
    try:
        http_port = endpoints.get(timeout=client.timeout)
    except queue.Empty as exc:
        raise TimeoutError("Flask fixture did not listen") from exc
    if isinstance(http_port, DAPError):
        raise http_port
    require(type(http_port) is int and 0 < http_port <= 65535, "Invalid service port")

    def connect():
        body, _ = client.event(
            "debugpySockets", match=lambda body: endpoint_from(body, internal=True)
        )
        pending = tree.cwd / "attach-port.tmp"
        pending.write_text(
            json.dumps(endpoint_from(body, internal=True)), encoding="ascii"
        )
        pending.replace(tree.cwd / "attach-port")

    journey.begin(
        "attach",
        {"listen": {"host": "127.0.0.1", "port": 0}},
        {app: [{"line": lines(app)["stop"]}]},
        [],
        on_pending=connect,
    )

    def request():
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(
            f"http://127.0.0.1:{http_port}/order/10", timeout=client.timeout
        ) as response:
            return json.load(response)

    with ThreadPoolExecutor(max_workers=1) as executor:
        sent = time.perf_counter_ns()
        response = executor.submit(request)
        thread, _ = journey.stopped("breakpoint")
        frame, _, stack_received = journey.stack(
            thread, app, (lines(app)["stop"],), recursive=3
        )
        journey.measure("request_to_first_stack", stack_received - sent)
        journey.watch(frame, "value", 10)
        journey.resume(thread)
        require(
            response.result(timeout=client.timeout) == {"total": 32}, "Wrong HTTP reply"
        )
        journey.measure("http_request", time.perf_counter_ns() - sent)
    service_code = service.wait(client.timeout)
    if (
        _is_win_py310()
        and type(service_code) is int
        and service_code in _WIN_PY310_TEARDOWN_EXIT_CODES
    ):
        journey.deferred_exit_code = service_code
        journey.deferred_exit_failure = f"Web fixture failed: {service_code}"
    else:
        require(service_code == 0, "Web fixture failed")
    journey.end(launched=False, expected_stops=1)
    return {"debuggee": {"requests": 1}}


def tcp_client(stack, host, port, tree, transcript, timeout):
    require(host in ("127.0.0.1", "::1", "localhost"), "Expected loopback DAP endpoint")
    stream = stack.enter_context(
        socket.create_connection((host, port), timeout=timeout)
    )
    stream.settimeout(None)
    reader = stack.enter_context(stream.makefile("rb", buffering=0))
    writer = stack.enter_context(stream.makefile("wb", buffering=0))
    client = Client(reader, writer, timeout, transcript, tree.start_reader)

    # Wake the reader before the stream is closed on an exceptional path.
    def shutdown():
        with suppress(OSError):
            stream.shutdown(socket.SHUT_RDWR)

    stack.callback(shutdown)
    return client


def concurrent_journey(journey, integration, stack):
    location = lines(integration)
    journey.launch(
        integration,
        ["concurrent"],
        {
            integration: [
                {"line": location["conditional"], "condition": "index == 6"},
                {"line": location["logpoint"], "logMessage": "perf order {index}"},
            ]
        },
        subprocesses=True,
    )
    thread, _ = journey.stopped("breakpoint")
    frame, _, _ = journey.stack(thread, integration, (location["conditional"],))
    journey.watch(frame, "index", 6)
    threads, duration = journey.client.request("threads")
    require(
        any(
            item["id"] == thread and item["name"] == "order-worker"
            for item in threads.get("threads", [])
        ),
        "Conditional breakpoint did not stop the worker thread",
    )
    journey.measure("threads", duration)
    journey.resume(thread)
    child_args, announced = journey.client.event("debugpyAttach")
    require(
        type(child_args.get("subProcessId")) is int, "No subprocess attach identity"
    )
    address = child_args["connect"]
    sample = journey.sample
    child_sample = {
        "actions_ns": {},
        "transcript": sample["child_transcript"],
        "stacks": [],
    }
    client = tcp_client(
        stack,
        address["host"],
        address["port"],
        journey.tree,
        child_sample["transcript"],
        journey.client.timeout,
    )
    child = Journey(journey.tree, client, child_sample)
    child.begin(
        "attach",
        child_args,
        {integration: [{"line": location["child"]}]},
        [],
    )
    thread, _ = child.stopped("breakpoint")
    frame, _, stack_received = child.stack(thread, integration, (location["child"],))
    journey.measure("subprocess_to_first_stack", stack_received - announced)
    if journey.tree.measure_resources:
        sample["resource_snapshots"].append(
            {"phase": "subprocess_suspended", **journey.tree.snapshot()}
        )
    child.watch(frame, "len(values)", 8)
    child.resume(thread)
    client.event("terminated")
    client.request("disconnect", {"terminateDebuggee": False})
    require(
        sum(
            record["direction"] == "receive"
            and record["message"].get("event") == "stopped"
            for record in sample["child_transcript"]
        )
        == 1,
        "Unexpected subprocess stop count",
    )
    journey.end(launched=True, expected_stops=1)
    sample["child_stdout"] = child.output("stdout")
    sample["child_pid"] = child_args["subProcessId"]
    require(
        re.findall(
            r"perf order (\d+)", journey.output("stdout") + journey.output("console")
        )
        == list(map(str, range(12))),
        "Incorrect logpoint output",
    )
    return {
        "debuggee": {"values": [19 * 2048 + sum(range(12)), 12]},
        "child": {"checksum": 28},
    }


def run_sample(
    python, cell, scenario, shape, *, timeout=60, backend="default", resources=False
):
    sample = {
        "cell": cell.label,
        "scenario": scenario,
        "shape": shape,
        "status": "failed",
        "actions_ns": {},
        "transcript": [],
        "child_transcript": [],
        "pages": [],
        "resource_snapshots": [],
        "failure": None,
        "stacks": [],
        "step_out_landings": [],
        "breakpoint_observations": [],
        "stack_observations": [],
        "thread_observations": [],
    }
    python = Path(python).absolute()
    trees = []
    expected = None
    journey = None
    with compare._sample_directory(sample) as directory:
        cwd = Path(directory).resolve()
        try:
            app = cwd / "session_app.py"
            worker = cwd / "session_worker.py"
            integration = cwd / "integration_app.py"
            for fixture in (app, worker, integration):
                shutil.copyfile(FIXTURES / fixture.name, fixture)
            tree = ProcessTree(
                python,
                "debugpy.adapter",
                [],
                compare.environment(cell, backend),
                cwd,
                module=True,
                measure_resources=resources,
            )
            trees.append(tree)
            with ExitStack() as stack:
                stack.enter_context(tree)
                process = tree.process
                assert process is not None
                client = Client(
                    process.stdout,
                    process.stdin,
                    timeout,
                    sample["transcript"],
                    tree.start_reader,
                )
                journey = Journey(tree, client, sample)
                if scenario in ("cli", "endurance"):
                    expected = cli(journey, app, worker, scenario, shape, resources)
                elif scenario == "breakpoint_modes":
                    expected = breakpoint_modes_journey(journey, app, shape)
                elif scenario == "mutations":
                    expected = mutations_journey(journey, app, shape)
                elif scenario == "exceptions":
                    expected = exceptions_journey(journey, app, shape)
                elif scenario == "breakpoint_scaling":
                    expected = breakpoint_scaling_journey(journey, cwd, shape)
                elif scenario == "stack_scaling":
                    expected = stack_scaling_journey(journey, app, shape)
                elif scenario == "thread_scaling":
                    expected = thread_scaling_journey(journey, app, shape)
                elif scenario == "pytest":
                    expected = pytest_journey(journey, app, integration)
                elif scenario == "web":
                    expected = web_journey(
                        journey, app, integration, stack, trees, sample
                    )
                elif scenario == "concurrent":
                    expected = concurrent_journey(journey, integration, stack)
                else:
                    raise ValueError(f"Unknown session scenario: {scenario}")
        except Unsupported as exc:
            sample.update(
                status="unsupported",
                failure={"type": type(exc).__name__, "message": str(exc)},
            )
        except compare.RUN_ERRORS as exc:
            sample["failure"] = {"type": type(exc).__name__, "message": str(exc)}
        finally:
            sample["cleanup"] = {
                "complete": bool(trees)
                and all(tree.cleanup["complete"] for tree in trees),
                "trees": [tree.cleanup for tree in trees],
            }
            sample["stderr"] = [
                tree.stderr.decode("utf-8", errors="replace") for tree in trees
            ]
            if resources and trees:
                snapshots = sample["resource_snapshots"]
                stopped = [item for item in snapshots if item["phase"] == "suspended"]
                baseline_snap = next(
                    (item for item in snapshots if item["phase"] == "baseline"), None
                )
                idle_snap = next(
                    (item for item in snapshots if item["phase"] == "idle"), None
                )
                sample["resources"] = {
                    "trees": [tree.session_resources for tree in trees],
                    **(
                        {
                            "peak_sampled_rss_bytes": max(
                                item["rss_bytes"] for item in snapshots
                            ),
                            "peak_sampled_handles_or_fds": max(
                                item["handles_or_fds"] for item in snapshots
                            ),
                        }
                        if snapshots
                        else {}
                    ),
                    **(
                        {
                            "suspended_rss_growth_bytes": stopped[-1]["rss_bytes"]
                            - stopped[0]["rss_bytes"],
                            "suspended_handles_or_fds_growth": stopped[-1][
                                "handles_or_fds"
                            ]
                            - stopped[0]["handles_or_fds"],
                        }
                        if len(stopped) > 1
                        else {}
                    ),
                    **(
                        {
                            "retained_rss_bytes": idle_snap["rss_bytes"]
                            - baseline_snap["rss_bytes"],
                            "retained_handles_or_fds": idle_snap["handles_or_fds"]
                            - baseline_snap["handles_or_fds"],
                        }
                        if baseline_snap is not None and idle_snap is not None
                        else {}
                    ),
                }
            if not sample["cleanup"]["complete"]:
                sample["status"] = "failed"
        if expected is not None and sample["failure"] is None:
            try:
                assert journey is not None
                work = markers(journey.output("stdout", include_sourced=False))
                work += markers("".join(sample.get("fixture_stdout", ())))
                work += markers(sample.get("child_stdout", ""))
                sample["runtimes"] = {}
                sample["results"] = {}
                for role, expected_result in expected.items():
                    # The child can be forwarded to both sessions; identical
                    # copies are still one observed result from that process.
                    def unique(kind):
                        entries = [
                            item
                            for item in work
                            if item["kind"] == kind and item.get("role") == role
                        ]
                        return list(
                            {
                                json.dumps(item, sort_keys=True): item
                                for item in entries
                            }.values()
                        )

                    runtime = validate_runtime(python, cell, unique("runtime"))
                    actual = unique("result")
                    require(
                        len(actual) == 1,
                        f"Missing or duplicate {role} result: {actual}",
                    )
                    require(
                        {key: actual[0].get(key) for key in expected_result}
                        == expected_result,
                        f"Incorrect {role} result: {actual[0]} (expected {expected_result})",
                    )
                    sample["runtimes"][role] = runtime
                    sample["results"][role] = actual[0]
                if "child" in expected:
                    require(
                        sample["runtimes"]["child"]["pid"] == sample["child_pid"],
                        "Subprocess notification matched the wrong process",
                    )
                require(
                    sample["cleanup"]["complete"]
                    and not any(tree.cleanup["forced"] for tree in trees),
                    "Session did not shut down without forced cleanup",
                )
                if journey.deferred_exit_failure is not None:
                    sample["failure"] = {
                        "type": "DAPError",
                        "message": journey.deferred_exit_failure,
                    }
                    if (
                        all(not text for text in sample["stderr"])
                        and not _has_dap_stderr(sample)
                        and bool(sample["runtimes"])
                        and all(
                            isinstance(runtime.get("version"), str)
                            and runtime["version"].startswith("3.10.")
                            for runtime in sample["runtimes"].values()
                        )
                    ):
                        sample["retryable_failure"] = _WIN_PY310_TEARDOWN_RETRY_REASON
                        sample["retryable_exit_code"] = journey.deferred_exit_code
                else:
                    sample["status"] = "passed"
            except DAPError as exc:
                sample["failure"] = {"type": type(exc).__name__, "message": str(exc)}
    return sample


def _breakpoint_signature(sample):
    return [
        (item["requested"], item["verified"], item["exact_lines"])
        for item in sample.get("breakpoint_observations", ())
    ]


def _stack_signature(sample, kind):
    return [
        (item["returned_frames"], item["recursive_frames"], item["truncated"])
        for item in sample.get("stack_observations", ())
        if item["kind"] == kind
    ]


def _thread_signature(sample):
    return [
        (
            item["requested_workers"],
            item["matched_workers"],
            item.get("has_main_thread", True),
            item["returned_threads"],
            tuple(item.get("extra_threads", ())),
        )
        for item in sample.get("thread_observations", ())
    ]


def _response_bytes_for(sample, metric):
    if metric == "set_breakpoints":
        return [
            item["response_bytes"]
            for item in sample.get("breakpoint_observations", ())
            if "response_bytes" in item
        ]
    if metric in ("stack_page", "stack_full"):
        kind = "page" if metric == "stack_page" else "full"
        return [
            item["response_bytes"]
            for item in sample.get("stack_observations", ())
            if item["kind"] == kind and "response_bytes" in item
        ]
    if metric == "threads":
        return [
            item["response_bytes"]
            for item in sample.get("thread_observations", ())
            if "response_bytes" in item
        ]
    return []


def summarize(samples, seed):
    runs = defaultdict(dict)
    shapes = {}
    for sample in samples:
        if sample["phase"] == "measurement":
            shape_key = tuple(sample["shape"])
            shapes[(sample["scenario"], shape_key)] = sample["shape"]
            runs[(sample["scenario"], shape_key, sample["pair"])][sample["cell"]] = (
                sample
            )
    groups = defaultdict(list)
    for (scenario, shape_key, _), cells in runs.items():
        groups[(scenario, shape_key)].append(cells)
    rows = []
    for (scenario, shape_key), pairs in groups.items():
        shape = shapes[(scenario, shape_key)]
        names = {
            name
            for pair in pairs
            for sample in pair.values()
            if sample["status"] == "passed"
            for name in sample["actions_ns"]
        }

        gil_states = {
            tuple(
                sorted(
                    (
                        role,
                        runtime["gil_enabled"],
                        sample["results"][role]["gil_enabled"],
                    )
                    for role, runtime in sample["runtimes"].items()
                )
            )
            for pair in pairs
            for sample in pair.values()
            if sample["status"] == "passed"
        }
        matched_gil = len(gil_states) == 1 and all(
            start == finish for _, start, finish in next(iter(gil_states))
        )

        for name in sorted(names):
            row = {"scenario": scenario, "shape": shape, "metric": name}
            values = {}
            for cell in ("baseline", "candidate"):
                actions = [
                    pair[cell]["actions_ns"].get(name, [])
                    if cell in pair and pair[cell]["status"] == "passed"
                    else []
                    for pair in pairs
                ]
                if all(actions):
                    values[cell] = [stats.percentile(items, 0.5) for items in actions]
                    row[cell] = stats.summarize(values[cell], seed)
                    row[cell]["median_session_p95_ns"] = stats.percentile(
                        [stats.percentile(items, 0.95) for items in actions], 0.5
                    )
                    sizes = [
                        stats.percentile(items, 0.5)
                        for pair in pairs
                        if (items := _response_bytes_for(pair[cell], name))
                    ]
                    if len(sizes) == len(actions):
                        row[cell]["median_response_bytes"] = stats.percentile(
                            sizes, 0.5
                        )
            if len(values) != 2:
                row["not_comparable_reason"] = "Missing action on one or both debuggers"
            elif not matched_gil:
                row["not_comparable_reason"] = "Different effective GIL states"
            elif name.startswith("variables_page") and any(
                not page["paging_honored"]
                for pair in pairs
                for sample in pair.values()
                for page in sample["pages"]
            ):
                row["not_comparable_reason"] = (
                    "A debugger returned more than the requested page"
                )
            elif "stepOut" in name and any(
                pair["baseline"]["step_out_landings"]
                != pair["candidate"]["step_out_landings"]
                for pair in pairs
            ):
                row["not_comparable_reason"] = (
                    "Step out stopped on different source lines"
                )
            elif (
                scenario == "breakpoint_scaling" or name == "set_breakpoints"
            ) and any(
                _breakpoint_signature(pair["baseline"])
                != _breakpoint_signature(pair["candidate"])
                for pair in pairs
            ):
                row["not_comparable_reason"] = (
                    "Debuggers verified different breakpoint sets"
                )
            elif name in ("stack_page", "stack_full") and any(
                _stack_signature(
                    pair["baseline"], "page" if name == "stack_page" else "full"
                )
                != _stack_signature(
                    pair["candidate"], "page" if name == "stack_page" else "full"
                )
                for pair in pairs
            ):
                row["not_comparable_reason"] = (
                    "Stack trace returned different frame counts"
                )
            elif name == "threads" and any(
                _thread_signature(pair["baseline"])
                != _thread_signature(pair["candidate"])
                for pair in pairs
            ):
                row["not_comparable_reason"] = (
                    "Threads request returned non-equivalent thread sets"
                )
            else:
                row["over_baseline"] = stats.ratio(
                    values["baseline"], values["candidate"], seed, paired=True
                )
            rows.append(row)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    baseline = parser.add_mutually_exclusive_group(required=True)
    baseline.add_argument("--baseline", type=Path)
    baseline.add_argument(
        "--candidate-only", action="store_true", help=argparse.SUPPRESS
    )
    parser.add_argument("--candidate", type=Path, default=Path("src"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scenarios", choices=SCENARIOS, nargs="+", default=["cli"])
    parser.add_argument("--samples", type=compare.positive_integer, default=8)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--timeout", type=compare.positive_float, default=45)
    parser.add_argument("--seed", type=int, default=1729)
    parser.add_argument("--resources", action="store_true")
    parser.add_argument(
        "--candidate-backend", choices=("default", "settrace"), default="default"
    )
    args = parser.parse_args(argv)
    if not 0 <= args.warmups <= 10:
        parser.error("--warmups must be between 0 and 10")
    if args.output.exists():
        parser.error(f"Refusing to overwrite {args.output}")
    python = args.python.absolute()
    if sys.version_info < (3, 10):
        parser.error("Performance benchmarks require Python 3.10 or later")
    if not python.is_file():
        parser.error(f"Python executable not found: {python}")
    compare.check_interpreter(python)
    cells = [compare.Cell("candidate", args.candidate.resolve())]
    if not args.candidate_only:
        cells.insert(0, compare.Cell("baseline", args.baseline.resolve()))
    report = {
        "schema_version": 1,
        "suite": "debugging_sessions",
        "status": "incomplete",
        "settings": {
            key: str(value) if isinstance(value, Path) else value
            for key, value in vars(args).items()
        },
        "host": compare.host_metadata(),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "samples": [],
        "retries": [],
        "summary": [],
        "identities": {},
        "driver_fingerprint": compare.driver_fingerprint(),
        "common_dap": {"initialize": INITIALIZE, "console": "internalConsole"},
    }
    args.output.parent.mkdir(exist_ok=True, parents=True)
    try:
        report["identities"] = {cell.label: cell.identity() for cell in cells}
        rng = random.Random(args.seed)
        for scenario in dict.fromkeys(args.scenarios):
            for shape in SHAPES.get(scenario, ((),)):
                for pair in range(args.warmups + args.samples):
                    order = cells.copy()
                    rng.shuffle(order)
                    for cell in order:
                        phase = "warmup" if pair < args.warmups else "measurement"
                        sample = run_sample(
                            python,
                            cell,
                            scenario,
                            shape,
                            timeout=args.timeout,
                            backend=args.candidate_backend,
                            resources=args.resources,
                        )
                        sample.update(pair=pair, phase=phase)
                        if _can_retry_win_py310_teardown_crash(sample):
                            first_sample = sample
                            print(
                                f"{cell.label}/{scenario}/{shape}: retrying once after "
                                "Windows Python 3.10 teardown access violation",
                                file=sys.stderr,
                                flush=True,
                            )
                            sample = run_sample(
                                python,
                                cell,
                                scenario,
                                shape,
                                timeout=args.timeout,
                                backend=args.candidate_backend,
                                resources=args.resources,
                            )
                            sample.update(pair=pair, phase=phase, retry_count=1)
                            report["retries"].append(
                                {
                                    "cell": cell.label,
                                    "scenario": scenario,
                                    "shape": list(shape),
                                    "pair": pair,
                                    "phase": phase,
                                    "reason": _WIN_PY310_TEARDOWN_RETRY_REASON,
                                    "exit_code": first_sample.get(
                                        "retryable_exit_code"
                                    ),
                                    "failure": first_sample["failure"],
                                    "runtimes": first_sample.get("runtimes", {}),
                                    "results": first_sample.get("results", {}),
                                    "retry_status": sample["status"],
                                }
                            )
                        report["samples"].append(sample)
                        if sample["status"] == "failed":
                            raise DAPError(
                                f"{cell.label}/{scenario}/{shape}: {sample['failure']}"
                            )
                print(f"{scenario}/{shape}: session sampling complete", flush=True)
        for cell in cells:
            identity = report["identities"][cell.label]
            identity["source_unchanged"] = identity[
                "fingerprint"
            ] == compare.fingerprint(cell.package.parent)
            require(identity["source_unchanged"], f"{cell.label} changed during run")
            observed = [
                runtime
                for sample in report["samples"]
                if sample["cell"] == cell.label
                for runtime in sample.get("runtimes", {}).values()
            ]
            versions = {runtime["debugger"][1] for runtime in observed}
            builds = {(runtime["version"], runtime["platform"]) for runtime in observed}
            require(
                len(versions) <= 1 and len(builds) <= 1,
                "Session runtime identity changed",
            )
            if versions:
                identity["version"] = versions.pop()
                identity["python_build"], identity["platform"] = builds.pop()
        require(
            len(
                {
                    (identity["python_build"], identity["platform"])
                    for identity in report["identities"].values()
                    if "python_build" in identity
                }
            )
            <= 1,
            "Baseline and candidate used different session Python builds",
        )
        report["summary"] = summarize(report["samples"], args.seed)
        differences = {row.get("not_comparable_reason") for row in report["summary"]}
        report["status"] = (
            "inconclusive"
            if args.candidate_only
            or "Different effective GIL states" in differences
            or any(item["status"] == "unsupported" for item in report["samples"])
            else "report_only"
        )
    except compare.REPORT_ERRORS as exc:
        report.update(
            status="failed", failure={"type": type(exc).__name__, "message": str(exc)}
        )
        print(str(exc), file=sys.stderr)
    finally:
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
    return int(report["status"] in ("failed", "incomplete"))


if __name__ == "__main__":
    compare.install_cancellation_handler()
    raise SystemExit(main())
