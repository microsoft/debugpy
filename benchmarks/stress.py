# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Opt-in replayable randomized DAP stress and hotspot search runner."""

from __future__ import annotations

import argparse
from collections import defaultdict
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import shutil
import statistics
import subprocess
import sys

from benchmarks import compare, sessions, statistics as stats
from benchmarks.dap import Client, DAPError
from benchmarks.fixtures import stress_app
from benchmarks.process import ProcessTree, SUPPORTED_PLATFORMS


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(stress_app.__file__).resolve()
INSPECTABLE_FUNCTIONS = frozenset(
    {"run_workload", "outer", "middle", "inner", "leaf", "caught_probe"}
)
CANONICAL_LOCALS = frozenset(
    {"round_idx", "items", "table", "box", "scratch_scalar", "scratch_items"}
)
COLD_MARKERS = tuple(f"cold_{index}" for index in range(8))
HOT_MARKERS = (
    "middle_stop",
    "middle_call",
    "loop_body",
    "inner_call",
    "leaf_stop",
)
EXPRESSIONS = (
    "round_idx + len(items)",
    "items[0] + items[-1]",
    "sum(items[:8])",
    "table['key_03'] + box.tag",
    "[value & 15 for value in items[:12]]",
)
require = compare.require
RUN_ERRORS = (
    DAPError,
    EOFError,
    OSError,
    TimeoutError,
    subprocess.SubprocessError,
)


def marker_table(path: Path = FIXTURE) -> dict[str, int]:
    return sessions.lines(path)


def _reverse_markers(location: dict[str, int]) -> dict[int, str]:
    return {line: marker for marker, line in location.items()}


def _generate_breakpoint_specs(rng: random.Random) -> list[dict[str, str]]:
    specs: list[dict[str, str]] = [
        {"marker": "outer_stop"},
        {"marker": "final_anchor"},
    ]
    cold_count = rng.choice((0, 2, 4, 8))
    for marker in rng.sample(COLD_MARKERS, cold_count):
        specs.append({"marker": marker})
    variant = rng.choice(
        ("plain_hot", "conditional_hit", "conditional_miss", "hit_count", "logpoint")
    )
    if variant == "plain_hot":
        specs.append({"marker": rng.choice(HOT_MARKERS)})
    elif variant == "conditional_hit":
        specs.append({"marker": "loop_body", "condition": "loop_idx == 4"})
    elif variant == "conditional_miss":
        specs.append({"marker": "loop_body", "condition": "loop_idx == 99"})
    elif variant == "hit_count":
        specs.append({"marker": "leaf_stop", "hitCondition": str(rng.choice((2, 3)))})
    elif variant == "logpoint":
        specs.append(
            {"marker": "inner_call", "logMessage": "stress-log round={round_idx}"}
        )
    deduped: dict[str, dict[str, str]] = {}
    for spec in specs:
        deduped[spec["marker"]] = spec
    return [deduped[key] for key in sorted(deduped)]


def generate_plan(
    seed: int,
    *,
    max_stops: int = 8,
    rounds: int = 5,
    width: int = 64,
) -> dict[str, object]:
    if max_stops < 1:
        raise ValueError("max_stops must be at least 1")
    if rounds < 2:
        raise ValueError("rounds must be at least 2")
    if width < 16:
        raise ValueError("width must be at least 16")
    rng = random.Random(seed)
    initial_breakpoints = _generate_breakpoint_specs(rng)
    initial_filters = ["raised"] if rng.random() < 0.3 else []
    inspection_kinds = (
        "threads",
        "stack_trace_full",
        "stack_trace_paged",
        "variables_locals",
        "variables_page",
        "variables_children",
        "evaluate",
        "set_variable",
        "set_expression",
        "edit_breakpoints",
    )
    stop_plans: list[dict[str, object]] = []
    for stop_index in range(max_stops):
        action_count = rng.randint(3, 6)
        chosen = rng.choices(inspection_kinds, k=action_count)
        inspections: list[dict[str, object]] = []
        for kind in chosen:
            if kind == "threads":
                inspections.append({"kind": "threads"})
            elif kind == "stack_trace_full":
                inspections.append({"kind": "stack_trace_full", "levels": 32})
            elif kind == "stack_trace_paged":
                inspections.append(
                    {
                        "kind": "stack_trace_paged",
                        "start_frame": rng.choice((0, 1)),
                        "levels": rng.choice((1, 2, 3)),
                    }
                )
            elif kind == "variables_locals":
                inspections.append({"kind": "variables_locals"})
            elif kind == "variables_page":
                page_count = rng.choice((4, 8))
                start = rng.randint(0, max(0, width - page_count))
                inspections.append(
                    {
                        "kind": "variables_page",
                        "start": start,
                        "count": page_count,
                    }
                )
            elif kind == "variables_children":
                inspections.append(
                    {
                        "kind": "variables_children",
                        "target": rng.choice(("table", "box")),
                    }
                )
            elif kind == "evaluate":
                inspections.append(
                    {
                        "kind": "evaluate",
                        "context": rng.choice(("watch", "repl")),
                        "expression": rng.choice(EXPRESSIONS),
                    }
                )
            elif kind == "set_variable":
                inspections.append(
                    {
                        "kind": "set_variable",
                        "name": "scratch_scalar",
                        "value": str(rng.randint(100, 999)),
                    }
                )
            elif kind == "set_expression":
                inspections.append(
                    {
                        "kind": "set_expression",
                        "expression": "scratch_items[0]",
                        "value": str(rng.randint(200, 899)),
                    }
                )
            elif kind == "edit_breakpoints":
                inspections.append(
                    {
                        "kind": "edit_breakpoints",
                        "breakpoints": _generate_breakpoint_specs(rng),
                    }
                )
        if stop_index == max_stops - 1:
            resume_kind = "continue_to_end"
        else:
            resume_kind = rng.choices(
                ("next", "stepIn", "stepOut", "continue"),
                weights=(3, 2, 2, 4),
                k=1,
            )[0]
        stop_plans.append(
            {
                "stop_index": stop_index,
                "inspections": inspections,
                "resume": {"kind": resume_kind},
            }
        )
    return {
        "seed": seed,
        "rounds": rounds,
        "width": width,
        "max_stops": max_stops,
        "initial_breakpoints": initial_breakpoints,
        "initial_exception_filters": initial_filters,
        "stop_plans": stop_plans,
    }


def slice_plan(plan: dict[str, object], stop_limit: int | None) -> dict[str, object]:
    cloned = copy.deepcopy(plan)
    if stop_limit is None:
        return cloned
    if stop_limit < 1:
        raise ValueError("stop_limit must be at least 1")
    stops = list(cloned["stop_plans"])[:stop_limit]  # type: ignore[index]
    if stops:
        stops[-1]["resume"] = {"kind": "continue_to_end"}
    cloned["stop_plans"] = stops
    cloned["max_stops"] = len(stops)
    return cloned


def _materialize_breakpoints(
    specs: list[dict[str, str]], location: dict[str, int]
) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    for spec in specs:
        entry: dict[str, object] = {"line": location[spec["marker"]]}
        for extra in ("condition", "hitCondition", "logMessage"):
            if extra in spec:
                entry[extra] = spec[extra]
        items.append(entry)
    return items


def _apply_breakpoints(
    client: Client,
    fixture_path: Path,
    specs: list[dict[str, str]],
    location: dict[str, int],
) -> tuple[int, int, dict[str, object]]:
    requested = _materialize_breakpoints(specs, location)
    body, duration, wire_bytes = client.request_with_size(
        "setBreakpoints",
        {"source": {"path": str(fixture_path)}, "breakpoints": requested},
    )
    accepted = body.get("breakpoints", ())
    require(isinstance(accepted, list), f"Malformed setBreakpoints response: {body}")
    verified = sum(
        isinstance(actual, dict) and actual.get("verified") is True
        for actual in accepted
    )
    exact = sum(
        isinstance(actual, dict)
        and actual.get("verified") is True
        and actual.get("line", expected["line"]) == expected["line"]
        for actual, expected in zip(accepted, requested)
    )
    require(
        len(accepted) == len(requested) and exact == len(requested),
        f"Stress breakpoints did not bind at requested lines: {accepted}",
    )
    return (
        duration,
        wire_bytes,
        {
            "requested": len(requested),
            "verified": verified,
            "exact_lines": exact,
        },
    )


def _wait_stop_or_exit(client: Client) -> tuple[str, dict[str, object], int]:
    message, received, _ = client._wait(
        lambda item: (
            item["type"] == "event" and item.get("event") in ("stopped", "exited")
        ),
        "event stopped or exited",
    )
    event_name = str(message["event"])
    body = message.get("body", {})
    require(isinstance(body, dict), f"Malformed {event_name} body")
    return event_name, body, received


def _inspect_stop_context(
    client: Client,
    thread_id: int,
    fixture_path: Path,
    line_to_marker: dict[int, str],
) -> tuple[dict[str, object], dict[str, object], int, int]:
    body, duration, wire_bytes = client.request_with_size(
        "stackTrace", {"threadId": thread_id, "startFrame": 0, "levels": 32}
    )
    frames = body.get("stackFrames")
    require(isinstance(frames, list) and frames, "Missing stack frames on stop")
    user_frames = [
        frame
        for frame in frames
        if isinstance(frame, dict)
        and isinstance(frame.get("source"), dict)
        and isinstance(frame["source"].get("path"), str)
        and Path(frame["source"]["path"]).resolve() == fixture_path
    ]
    require(bool(user_frames), f"No fixture frames in stack: {frames}")
    selected = next(
        (frame for frame in user_frames if frame.get("name") in INSPECTABLE_FUNCTIONS),
        user_frames[0],
    )
    top = user_frames[0]
    top_line = top.get("line")
    require(type(top_line) is int, f"Missing top frame line: {top}")
    marker = line_to_marker.get(top_line, f"line_{top_line}")
    stop_work = {
        "top_function": top.get("name"),
        "top_location": marker,
        "selected_function": selected.get("name"),
        "user_depth": len(user_frames),
    }
    return selected, stop_work, duration, wire_bytes


def _fetch_locals(
    client: Client, frame_id: int
) -> tuple[int, dict[str, dict[str, object]], int, int]:
    scopes_body, scopes_ns, scopes_bytes = client.request_with_size(
        "scopes", {"frameId": frame_id}
    )
    scopes = scopes_body.get("scopes")
    require(isinstance(scopes, list), "Missing scopes")
    locals_scopes = [
        scope
        for scope in scopes
        if isinstance(scope, dict)
        and (
            scope.get("presentationHint") == "locals"
            or str(scope.get("name", "")).casefold() in ("local", "locals")
        )
    ]
    require(len(locals_scopes) == 1, f"Expected one locals scope: {scopes}")
    locals_ref = locals_scopes[0].get("variablesReference")
    require(type(locals_ref) is int and locals_ref > 0, "Invalid locals reference")
    vars_body, vars_ns, vars_bytes = client.request_with_size(
        "variables", {"variablesReference": locals_ref}
    )
    variables = vars_body.get("variables")
    require(
        isinstance(variables, list)
        and all(isinstance(item, dict) for item in variables),
        "Invalid locals list",
    )
    by_name = {str(entry.get("name")): entry for entry in variables}
    return locals_ref, by_name, scopes_ns + vars_ns, scopes_bytes + vars_bytes


def _execute_inspection(
    client: Client,
    capabilities: dict[str, object],
    spec: dict[str, object],
    *,
    thread_id: int,
    selected_frame: dict[str, object],
    fixture_path: Path,
    location: dict[str, int],
) -> tuple[str, int, int, dict[str, object]]:
    kind = str(spec["kind"])
    frame_id = selected_frame["id"]
    require(type(frame_id) is int, f"Invalid frame id: {selected_frame}")
    frame_fn = str(selected_frame.get("name"))

    if kind == "threads":
        body, duration, wire_bytes = client.request_with_size("threads")
        entries = body.get("threads")
        require(isinstance(entries, list) and entries, f"Invalid threads: {body}")
        names = [str(entry.get("name")) for entry in entries if isinstance(entry, dict)]
        require("MainThread" in names, f"Missing MainThread in {names}")
        workers = sorted(name for name in names if name.startswith("stress-worker-"))
        return (
            "threads",
            duration,
            wire_bytes,
            {"has_main": True, "matched_workers": workers},
        )

    if kind == "stack_trace_full":
        levels = int(spec["levels"])
        body, duration, wire_bytes = client.request_with_size(
            "stackTrace",
            {"threadId": thread_id, "startFrame": 0, "levels": levels},
        )
        frames = body.get("stackFrames")
        require(isinstance(frames, list) and frames, "Missing stack frames")
        user_depth = sum(
            isinstance(frame, dict)
            and isinstance(frame.get("source"), dict)
            and isinstance(frame["source"].get("path"), str)
            and Path(frame["source"]["path"]).resolve() == fixture_path
            for frame in frames
        )
        return (
            "stack_trace_full",
            duration,
            wire_bytes,
            {"user_depth": user_depth, "frame_function": frame_fn},
        )

    if kind == "stack_trace_paged":
        start_frame = int(spec["start_frame"])
        levels = int(spec["levels"])
        body, duration, wire_bytes = client.request_with_size(
            "stackTrace",
            {"threadId": thread_id, "startFrame": start_frame, "levels": levels},
        )
        frames = body.get("stackFrames")
        require(isinstance(frames, list), "Malformed paged stackTrace")
        honored = len(frames) <= levels
        return (
            "stack_trace_paged",
            duration,
            wire_bytes,
            {
                "start_frame": start_frame,
                "requested_levels": levels,
                "paged_honored": honored,
            },
        )

    if kind == "variables_locals":
        _, by_name, duration, wire_bytes = _fetch_locals(client, frame_id)
        has_canonical = CANONICAL_LOCALS.issubset(by_name)
        if frame_fn in INSPECTABLE_FUNCTIONS:
            require(
                has_canonical,
                f"Missing canonical locals in {frame_fn}: {sorted(by_name)}",
            )
        return (
            "variables_locals",
            duration,
            wire_bytes,
            {"frame_function": frame_fn, "has_canonical_locals": has_canonical},
        )

    if kind == "variables_page":
        start = int(spec["start"])
        count = int(spec["count"])
        _, by_name, locals_ns, locals_bytes = _fetch_locals(client, frame_id)
        if "items" not in by_name:
            return (
                "variables_page",
                locals_ns,
                locals_bytes,
                {"applicable": False, "frame_function": frame_fn},
            )
        items_ref = by_name["items"].get("variablesReference")
        require(type(items_ref) is int and items_ref > 0, "Missing items reference")
        body, page_ns, page_bytes = client.request_with_size(
            "variables",
            {
                "variablesReference": items_ref,
                "filter": "indexed",
                "start": start,
                "count": count,
            },
        )
        entries = body.get("variables")
        require(isinstance(entries, list), "Malformed paged variables")
        return (
            "variables_page",
            locals_ns + page_ns,
            locals_bytes + page_bytes,
            {
                "applicable": True,
                "start": start,
                "count": count,
                "returned": len(entries),
                "paged_honored": len(entries) == count,
            },
        )

    if kind == "variables_children":
        target = str(spec["target"])
        _, by_name, locals_ns, locals_bytes = _fetch_locals(client, frame_id)
        if target not in by_name:
            return (
                "variables_children",
                locals_ns,
                locals_bytes,
                {"applicable": False, "target": target},
            )
        child_ref = by_name[target].get("variablesReference")
        require(
            type(child_ref) is int and child_ref > 0,
            f"Missing child reference for {target}",
        )
        body, child_ns, child_bytes = client.request_with_size(
            "variables", {"variablesReference": child_ref}
        )
        children = body.get("variables")
        require(isinstance(children, list) and children, f"Empty children for {target}")
        return (
            "variables_children",
            locals_ns + child_ns,
            locals_bytes + child_bytes,
            {"applicable": True, "target": target, "non_empty": True},
        )

    if kind == "evaluate":
        context = str(spec["context"])
        expression = str(spec["expression"])
        metric_kind = f"evaluate_{context}"
        if frame_fn not in INSPECTABLE_FUNCTIONS:
            return (
                metric_kind,
                1,
                0,
                {"applicable": False, "context": context, "expression": expression},
            )
        body, duration, wire_bytes = client.request_with_size(
            "evaluate",
            {"frameId": frame_id, "expression": expression, "context": context},
        )
        result_text = body.get("result")
        require(
            isinstance(result_text, str) and bool(result_text),
            f"Empty evaluate result for {expression}: {body}",
        )
        return (
            metric_kind,
            duration,
            wire_bytes,
            {
                "applicable": True,
                "context": context,
                "expression": expression,
                "result": result_text,
            },
        )

    if kind == "set_variable":
        name = str(spec["name"])
        value = str(spec["value"])
        if (
            not capabilities.get("supportsSetVariable")
            or frame_fn not in INSPECTABLE_FUNCTIONS
        ):
            return (
                "set_variable",
                1,
                0,
                {
                    "supported": bool(capabilities.get("supportsSetVariable")),
                    "applicable": frame_fn in INSPECTABLE_FUNCTIONS,
                },
            )
        locals_ref, _, locals_ns, locals_bytes = _fetch_locals(client, frame_id)
        updated, edit_ns, edit_bytes = client.request_with_size(
            "setVariable",
            {"variablesReference": locals_ref, "name": name, "value": value},
        )
        require(
            updated.get("value") == value,
            f"setVariable did not report {value}: {updated}",
        )
        _, after_locals, verify_ns, verify_bytes = _fetch_locals(client, frame_id)
        require(
            after_locals.get(name, {}).get("value") == value,
            f"setVariable read-back mismatch for {name}: {after_locals.get(name)}",
        )
        return (
            "set_variable",
            locals_ns + edit_ns + verify_ns,
            locals_bytes + edit_bytes + verify_bytes,
            {"supported": True, "applicable": True, "name": name, "verified": value},
        )

    if kind == "set_expression":
        expression = str(spec["expression"])
        value = str(spec["value"])
        if (
            not capabilities.get("supportsSetExpression")
            or frame_fn not in INSPECTABLE_FUNCTIONS
        ):
            return (
                "set_expression",
                1,
                0,
                {
                    "supported": bool(capabilities.get("supportsSetExpression")),
                    "applicable": frame_fn in INSPECTABLE_FUNCTIONS,
                },
            )
        updated, edit_ns, edit_bytes = client.request_with_size(
            "setExpression",
            {"frameId": frame_id, "expression": expression, "value": value},
        )
        require(
            updated.get("value") == value,
            f"setExpression did not report {value}: {updated}",
        )
        verify_body, verify_ns, verify_bytes = client.request_with_size(
            "evaluate",
            {"frameId": frame_id, "expression": expression, "context": "watch"},
        )
        require(
            verify_body.get("result") == value,
            f"setExpression read-back mismatch: {verify_body}",
        )
        return (
            "set_expression",
            edit_ns + verify_ns,
            edit_bytes + verify_bytes,
            {
                "supported": True,
                "applicable": True,
                "expression": expression,
                "verified": value,
            },
        )

    if kind == "edit_breakpoints":
        bp_specs = list(spec["breakpoints"])  # type: ignore[arg-type]
        duration, wire_bytes, bp_work = _apply_breakpoints(
            client, fixture_path, bp_specs, location
        )
        return ("edit_breakpoints", duration, wire_bytes, bp_work)

    raise ValueError(f"Unknown stress inspection action: {kind}")


def run_seed(
    python: Path | str,
    cell: compare.Cell,
    plan: dict[str, object],
    *,
    timeout: float = 45.0,
    backend: str = "default",
    resources: bool = False,
    repeat: int = 0,
) -> dict[str, object]:
    python_path = Path(python)
    seed = int(plan["seed"])  # type: ignore[arg-type]
    rounds = int(plan["rounds"])  # type: ignore[arg-type]
    width = int(plan["width"])  # type: ignore[arg-type]
    sample: dict[str, object] = {
        "cell": cell.label,
        "seed": seed,
        "repeat": repeat,
        "status": "failed",
        "plan": copy.deepcopy(plan),
        "executed_actions": [],
        "stops_observed": 0,
        "total_action_ns": 0,
        "max_single_action_ns": 0,
        "stop_action_ns": 0,
        "max_stop_action_ns": 0,
        "resource_snapshots": [],
        "transcript": [],
        "runtimes": {},
        "results": {},
        "failure": None,
        "cleanup": {"complete": False},
        "resources": {},
        "stderr": "",
    }
    executed_actions: list[dict[str, object]] = sample["executed_actions"]  # type: ignore[assignment]
    snapshots: list[dict[str, object]] = sample["resource_snapshots"]  # type: ignore[assignment]

    with compare._sample_directory(sample) as root:
        root_dir = Path(root).resolve()
        fixture_copy = root_dir / FIXTURE.name
        shutil.copy2(FIXTURE, fixture_copy)
        location = marker_table(fixture_copy)
        line_to_marker = _reverse_markers(location)
        env = compare.environment(cell, backend)
        tree = ProcessTree(
            python_path,
            "debugpy.adapter",
            [],
            env,
            root_dir,
            module=True,
            measure_resources=resources,
        )
        try:
            with tree:
                assert tree.process is not None
                client = Client(
                    tree.process.stdout,
                    tree.process.stdin,
                    timeout,
                    sample["transcript"],
                    tree.start_reader,
                )
                capabilities, init_ns, init_bytes = client.request_with_size(
                    "initialize", sessions.INITIALIZE
                )
                executed_actions.append(
                    {
                        "step_index": len(executed_actions),
                        "stop_index": -1,
                        "kind": "initialize",
                        "duration_ns": init_ns,
                        "response_bytes": init_bytes,
                        "stop_context": None,
                        "observed_work": {"phase": "initialize"},
                    }
                )
                launch_req, launch_sent = client.send(
                    "launch",
                    {
                        "name": "stress",
                        "type": "python",
                        "request": "launch",
                        "python": [str(python_path), "-Xfrozen_modules=off"],
                        "program": str(fixture_copy),
                        "args": [str(rounds), str(width)],
                        "cwd": str(root_dir),
                        "console": "internalConsole",
                        "redirectOutput": True,
                        **(compare.CONTROLLED),
                    },
                )
                _, initialized_at = client.event("initialized")
                executed_actions.append(
                    {
                        "step_index": len(executed_actions),
                        "stop_index": -1,
                        "kind": "launch_to_initialized",
                        "duration_ns": initialized_at - launch_sent,
                        "response_bytes": 0,
                        "stop_context": None,
                        "observed_work": {"phase": "initialized"},
                    }
                )
                bp_ns, bp_bytes, bp_work = _apply_breakpoints(
                    client,
                    fixture_copy,
                    list(plan["initial_breakpoints"]),  # type: ignore[arg-type]
                    location,
                )
                executed_actions.append(
                    {
                        "step_index": len(executed_actions),
                        "stop_index": -1,
                        "kind": "initial_breakpoints",
                        "duration_ns": bp_ns,
                        "response_bytes": bp_bytes,
                        "stop_context": None,
                        "observed_work": bp_work,
                    }
                )
                filters = list(plan["initial_exception_filters"])  # type: ignore[arg-type]
                exc_ns = 0
                exc_bytes = 0
                if filters:
                    advertised = {
                        item.get("filter")
                        for item in capabilities.get("exceptionBreakpointFilters", ())
                        if isinstance(item, dict)
                    }
                    require(
                        set(filters).issubset(advertised),
                        f"Unsupported exception filters {filters}; advertised {advertised}",
                    )
                _, exc_ns, exc_bytes = client.request_with_size(
                    "setExceptionBreakpoints", {"filters": filters}
                )
                _, cfg_ns, cfg_bytes = client.request_with_size("configurationDone")
                _, launch_done = client.response(launch_req, "launch")
                executed_actions.append(
                    {
                        "step_index": len(executed_actions),
                        "stop_index": -1,
                        "kind": "configuration_done",
                        "duration_ns": exc_ns
                        + cfg_ns
                        + max(0, launch_done - initialized_at),
                        "response_bytes": exc_bytes + cfg_bytes,
                        "stop_context": None,
                        "observed_work": {"exception_filters": filters},
                    }
                )

                if resources:
                    snapshots.append({"phase": "post_launch", **tree.snapshot()})

                stop_plans = list(plan["stop_plans"])  # type: ignore[arg-type]
                resume_sent = launch_done
                exited_body: dict[str, object] | None = None
                stops_observed = 0

                for stop_plan in stop_plans:
                    stop_index = int(stop_plan["stop_index"])
                    event_name, event_body, event_at = _wait_stop_or_exit(client)
                    if event_name == "exited":
                        exited_body = event_body
                        break
                    stops_observed += 1
                    thread_id = event_body.get("threadId")
                    stop_reason = str(event_body.get("reason", ""))
                    require(
                        type(thread_id) is int and bool(stop_reason),
                        f"Invalid stopped event: {event_body}",
                    )
                    selected_frame, stop_work, stack_ns, stack_bytes = (
                        _inspect_stop_context(
                            client, thread_id, fixture_copy, line_to_marker
                        )
                    )
                    stop_context = {"reason": stop_reason, **stop_work}
                    executed_actions.append(
                        {
                            "step_index": len(executed_actions),
                            "stop_index": stop_index,
                            "kind": "stop_to_stack",
                            "duration_ns": max(1, (event_at - resume_sent) + stack_ns),
                            "response_bytes": stack_bytes,
                            "stop_context": stop_context,
                            "observed_work": stop_context,
                        }
                    )

                    if resources:
                        snapshots.append(
                            {
                                "phase": "stopped",
                                "stop_index": stop_index,
                                **tree.snapshot(),
                            }
                        )

                    for inspection_spec in stop_plan["inspections"]:
                        action_kind, action_ns, action_bytes, work = (
                            _execute_inspection(
                                client,
                                capabilities,
                                inspection_spec,
                                thread_id=thread_id,
                                selected_frame=selected_frame,
                                fixture_path=fixture_copy,
                                location=location,
                            )
                        )
                        executed_actions.append(
                            {
                                "step_index": len(executed_actions),
                                "stop_index": stop_index,
                                "kind": action_kind,
                                "duration_ns": max(1, action_ns),
                                "response_bytes": action_bytes,
                                "stop_context": stop_context,
                                "observed_work": work,
                            }
                        )

                    resume_kind = str(stop_plan["resume"]["kind"])
                    if resume_kind == "continue_to_end":
                        clear_bp_ns, clear_bp_bytes, _ = _apply_breakpoints(
                            client, fixture_copy, [], location
                        )
                        _, clear_exc_ns, clear_exc_bytes = client.request_with_size(
                            "setExceptionBreakpoints", {"filters": []}
                        )
                        req_seq, resume_sent = client.send(
                            "continue", {"threadId": thread_id}
                        )
                        _, cont_ack, cont_bytes = client.response_with_size(
                            req_seq, "continue"
                        )
                        executed_actions.append(
                            {
                                "step_index": len(executed_actions),
                                "stop_index": stop_index,
                                "kind": "continue_to_end",
                                "duration_ns": (
                                    clear_bp_ns
                                    + clear_exc_ns
                                    + max(1, cont_ack - resume_sent)
                                ),
                                "response_bytes": (
                                    clear_bp_bytes + clear_exc_bytes + cont_bytes
                                ),
                                "stop_context": stop_context,
                                "observed_work": {"resume": "continue_to_end"},
                            }
                        )
                    else:
                        req_seq, resume_sent = client.send(
                            resume_kind, {"threadId": thread_id}
                        )
                        _, ack_at, ack_bytes = client.response_with_size(
                            req_seq, resume_kind
                        )
                        executed_actions.append(
                            {
                                "step_index": len(executed_actions),
                                "stop_index": stop_index,
                                "kind": resume_kind,
                                "duration_ns": max(1, ack_at - resume_sent),
                                "response_bytes": ack_bytes,
                                "stop_context": stop_context,
                                "observed_work": {"resume": resume_kind},
                            }
                        )

                while exited_body is None:
                    event_name, event_body, _ = _wait_stop_or_exit(client)
                    if event_name == "exited":
                        exited_body = event_body
                    else:
                        extra_thread = event_body.get("threadId")
                        require(
                            type(extra_thread) is int,
                            f"Unexpected trailing stop without threadId: {event_body}",
                        )
                        _apply_breakpoints(client, fixture_copy, [], location)
                        client.request("setExceptionBreakpoints", {"filters": []})
                        client.request("continue", {"threadId": extra_thread})

                require(
                    exited_body.get("exitCode") == 0,
                    f"Stress debuggee exited non-zero: {exited_body}",
                )
                client.event("terminated")
                disconnect_ns = client.disconnect_stdio()
                executed_actions.append(
                    {
                        "step_index": len(executed_actions),
                        "stop_index": -1,
                        "kind": "disconnect",
                        "duration_ns": max(1, disconnect_ns),
                        "response_bytes": 0,
                        "stop_context": None,
                        "observed_work": {"exit_code": 0},
                    }
                )
                adapter_code = tree.wait(timeout)
                require(
                    adapter_code == 0,
                    f"Adapter exited non-zero in stress run: {adapter_code}",
                )

                stdout = "".join(
                    body.get("output", "")
                    for record in sample["transcript"]  # type: ignore[union-attr]
                    if record["direction"] == "receive"
                    and record["message"].get("event") == "output"
                    and (body := record["message"].get("body", {})).get("category")
                    == "stdout"
                    and "source" not in body
                )
                parsed = sessions.markers(stdout)
                runtimes = [item for item in parsed if item["kind"] == "runtime"]
                results = [item for item in parsed if item["kind"] == "result"]
                sample["runtimes"] = {
                    "debuggee": sessions.validate_runtime(python_path, cell, runtimes)
                }
                require(len(results) == 1, f"Missing or duplicate result: {results}")
                actual_result = {
                    key: value for key, value in results[0].items() if key != "kind"
                }
                expected_result = {
                    "rounds": rounds,
                    "width": width,
                    "checksum": stress_app.expected_checksum(rounds, width),
                }
                require(
                    actual_result == expected_result,
                    f"Stress checksum mismatch: {actual_result} != {expected_result}",
                )
                sample["results"] = {"debuggee": actual_result}
                sample["stops_observed"] = stops_observed
                require(stops_observed >= 1, "Stress run completed with zero stops")
                sample["status"] = "passed"
        except RUN_ERRORS as exc:
            sample["failure"] = {"type": type(exc).__name__, "message": str(exc)}
        finally:
            sample["cleanup"] = tree.cleanup
            sample["resources"] = tree.resources
            sample["stderr"] = tree.stderr.decode("utf-8", errors="replace")

    if sample["cleanup"].get("directory_error") is not None or not sample[
        "cleanup"
    ].get(  # type: ignore[union-attr]
        "complete", False
    ):
        sample["status"] = "failed"
        if sample["failure"] is None:
            sample["failure"] = {
                "type": "CleanupError",
                "message": f"Incomplete stress cleanup: {sample['cleanup']}",
            }

    durations = [int(item["duration_ns"]) for item in executed_actions]
    stop_durations = [
        int(item["duration_ns"])
        for item in executed_actions
        if int(item["stop_index"]) >= 0
    ]
    sample["total_action_ns"] = sum(durations)
    sample["max_single_action_ns"] = max(durations, default=0)
    sample["stop_action_ns"] = sum(stop_durations)
    sample["max_stop_action_ns"] = max(stop_durations, default=0)
    if snapshots:
        rss_values = [int(item["rss_bytes"]) for item in snapshots]
        fd_values = [int(item["handles_or_fds"]) for item in snapshots]
        sample["resource_retention"] = {
            "start_rss_bytes": rss_values[0],
            "peak_rss_bytes": max(rss_values),
            "end_minus_start_rss_bytes": rss_values[-1] - rss_values[0],
            "start_handles_or_fds": fd_values[0],
            "peak_handles_or_fds": max(fd_values),
            "end_minus_start_handles_or_fds": fd_values[-1] - fd_values[0],
        }
    return sample


def _first_divergence(
    baseline_actions: list[dict[str, object]],
    candidate_actions: list[dict[str, object]],
) -> str | None:
    for idx, (left, right) in enumerate(zip(baseline_actions, candidate_actions)):
        if left["kind"] != right["kind"]:
            return f"Step {idx} executed {right['kind']} vs baseline {left['kind']}"
        if left["observed_work"] != right["observed_work"]:
            return f"Step {idx} ({right['kind']}) observed non-equivalent debugger work"
    if len(baseline_actions) != len(candidate_actions):
        return (
            f"Action count diverged ({len(candidate_actions)} vs "
            f"baseline {len(baseline_actions)})"
        )
    return None


def summarize_campaign(
    samples: list[dict[str, object]], *, seed_num: int = 1000
) -> dict[str, object]:
    clean = [sample for sample in samples if sample["status"] == "passed"]
    failed = [
        {
            "cell": sample["cell"],
            "seed": sample["seed"],
            "repeat": sample["repeat"],
            "failure": sample["failure"],
        }
        for sample in samples
        if sample["status"] != "passed"
    ]

    by_seed_cell: dict[tuple[int, str], list[dict[str, object]]] = defaultdict(list)
    by_pair: dict[tuple[int, int], dict[str, dict[str, object]]] = defaultdict(dict)
    for sample in clean:
        seed = int(sample["seed"])
        repeat = int(sample["repeat"])
        cell = str(sample["cell"])
        by_seed_cell[(seed, cell)].append(sample)
        by_pair[(seed, repeat)][cell] = sample

    seed_summaries: list[dict[str, object]] = []
    seeds_seen = sorted({int(sample["seed"]) for sample in clean})
    cells_seen = sorted({str(sample["cell"]) for sample in clean})
    for seed in seeds_seen:
        for cell in cells_seen:
            runs = by_seed_cell.get((seed, cell), [])
            if not runs:
                continue
            totals = [int(item["total_action_ns"]) for item in runs]
            peaks = [int(item["max_single_action_ns"]) for item in runs]
            entry: dict[str, object] = {
                "seed": seed,
                "cell": cell,
                "clean_runs": len(runs),
                "stops_observed": runs[0]["stops_observed"],
                "total_action_ns": stats.summarize(
                    totals, f"{seed_num}:seed_total:{seed}:{cell}"
                ),
                "max_single_action_ns": stats.summarize(
                    peaks, f"{seed_num}:seed_peak:{seed}:{cell}"
                ),
            }
            retentions = [
                int(item["resource_retention"]["end_minus_start_rss_bytes"])
                for item in runs
                if "resource_retention" in item
            ]
            if retentions:
                entry["median_rss_retention_bytes"] = statistics.median(retentions)
            if cell == "candidate":
                comparable_totals: list[tuple[int, int]] = []
                divergence_reasons: list[str] = []
                for run in runs:
                    repeat = int(run["repeat"])
                    base_run = by_pair.get((seed, repeat), {}).get("baseline")
                    if base_run is None:
                        continue
                    reason = _first_divergence(
                        base_run["executed_actions"],  # type: ignore[arg-type]
                        run["executed_actions"],  # type: ignore[arg-type]
                    )
                    if reason is None:
                        comparable_totals.append(
                            (
                                int(base_run["total_action_ns"]),
                                int(run["total_action_ns"]),
                            )
                        )
                    else:
                        divergence_reasons.append(reason)
                if comparable_totals and not divergence_reasons:
                    entry["equivalent_work"] = True
                    entry["over_baseline"] = stats.ratio(
                        [item[0] for item in comparable_totals],
                        [item[1] for item in comparable_totals],
                        f"{seed_num}:seed_ratio:{seed}",
                        paired=True,
                    )
                elif divergence_reasons:
                    entry["equivalent_work"] = False
                    entry["not_comparable_reason"] = divergence_reasons[0]
            seed_summaries.append(entry)

    action_values: dict[tuple[str, str], list[int]] = defaultdict(list)
    for sample in clean:
        cell = str(sample["cell"])
        for action in sample["executed_actions"]:  # type: ignore[union-attr]
            action_values[(cell, str(action["kind"]))].append(
                int(action["duration_ns"])
            )

    comparable_step_pairs: dict[str, list[tuple[int, int]]] = defaultdict(list)
    divergent_step_counts: dict[str, int] = defaultdict(int)
    for (_, _), pair_map in sorted(by_pair.items()):
        if "baseline" not in pair_map or "candidate" not in pair_map:
            continue
        base_actions = pair_map["baseline"]["executed_actions"]
        cand_actions = pair_map["candidate"]["executed_actions"]
        for base_step, cand_step in zip(base_actions, cand_actions):  # type: ignore[arg-type]
            if base_step["kind"] != cand_step["kind"]:
                divergent_step_counts[str(cand_step["kind"])] += 1
                continue
            kind = str(cand_step["kind"])
            if (
                base_step["stop_context"] == cand_step["stop_context"]
                and base_step["observed_work"] == cand_step["observed_work"]
            ):
                comparable_step_pairs[kind].append(
                    (int(base_step["duration_ns"]), int(cand_step["duration_ns"]))
                )
            else:
                divergent_step_counts[kind] += 1

    action_summaries: list[dict[str, object]] = []
    for (cell, kind), values in sorted(action_values.items()):
        row: dict[str, object] = {
            "cell": cell,
            "action": kind,
            **stats.summarize(values, f"{seed_num}:action:{cell}:{kind}"),
        }
        if cell == "candidate" and "baseline" in cells_seen:
            pairs = comparable_step_pairs.get(kind, [])
            divergent = divergent_step_counts.get(kind, 0)
            row["comparable_pairs"] = len(pairs)
            row["divergent_pairs"] = divergent
            if pairs:
                row["over_baseline"] = stats.ratio(
                    [item[0] for item in pairs],
                    [item[1] for item in pairs],
                    f"{seed_num}:action_ratio:{kind}",
                    paired=True,
                )
            elif divergent:
                row["not_comparable_reason"] = (
                    "All paired executions observed non-equivalent debugger work"
                )
        action_summaries.append(row)

    outliers = sorted(
        (
            {
                "cell": sample["cell"],
                "seed": sample["seed"],
                "repeat": sample["repeat"],
                "total_action_ns": sample["total_action_ns"],
                "stop_action_ns": sample["stop_action_ns"],
                "max_single_action_ns": sample["max_single_action_ns"],
                "max_stop_action_ns": sample["max_stop_action_ns"],
                "slowest_stop_action": max(
                    (
                        item
                        for item in sample["executed_actions"]  # type: ignore[union-attr]
                        if int(item["stop_index"]) >= 0
                    ),
                    key=lambda item: int(item["duration_ns"]),
                    default=None,
                ),
            }
            for sample in clean
        ),
        key=lambda item: int(item["max_stop_action_ns"]),  # type: ignore[arg-type]
        reverse=True,
    )[:10]

    return {
        "clean_sample_count": len(clean),
        "failed_sample_count": len(failed),
        "failed_samples": failed,
        "seed_summaries": seed_summaries,
        "action_summaries": action_summaries,
        "top_outliers": outliers,
    }


def _parse_seeds(
    raw_seeds: list[str] | None, seed_start: int, seed_count: int
) -> list[int]:
    if not raw_seeds:
        return [seed_start + offset for offset in range(seed_count)]
    parsed: list[int] = []
    for token in raw_seeds:
        for part in token.split(","):
            stripped = part.strip()
            if stripped:
                parsed.append(int(stripped))
    if not parsed:
        raise ValueError("No valid seeds supplied")
    return list(dict.fromkeys(parsed))


def load_replay_plans(
    replay_path: Path,
    *,
    selected_seed: int | None = None,
    stop_limit: int | None = None,
) -> list[dict[str, object]]:
    payload = json.loads(replay_path.read_text(encoding="utf-8"))
    plans_by_seed: dict[int, dict[str, object]] = {}
    if (
        isinstance(payload, dict)
        and "plans" in payload
        and isinstance(payload["plans"], list)
    ):
        for plan in payload["plans"]:
            plans_by_seed[int(plan["seed"])] = plan
    elif isinstance(payload, dict) and "samples" in payload:
        for sample in payload["samples"]:
            plan = sample.get("plan")
            if isinstance(plan, dict) and "seed" in plan:
                plans_by_seed.setdefault(int(plan["seed"]), plan)
    elif isinstance(payload, dict) and "stop_plans" in payload and "seed" in payload:
        plans_by_seed[int(payload["seed"])] = payload
    else:
        raise ValueError(f"Unrecognized stress replay document: {replay_path}")

    if selected_seed is not None:
        if selected_seed not in plans_by_seed:
            raise ValueError(
                f"Seed {selected_seed} not found in {replay_path} "
                f"(available: {sorted(plans_by_seed)})"
            )
        chosen = [plans_by_seed[selected_seed]]
    else:
        chosen = [plans_by_seed[key] for key in sorted(plans_by_seed)]
    return [slice_plan(plan, stop_limit) for plan in chosen]


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--baseline", type=Path, help="Baseline site-packages root")
    result.add_argument(
        "--candidate",
        type=Path,
        default=ROOT / "src",
        help="Candidate import root, defaulting to this checkout's src/",
    )
    result.add_argument("--candidate-only", action="store_true")
    result.add_argument("--python", type=Path, default=Path(sys.executable))
    result.add_argument(
        "--candidate-backend",
        choices=("default", "settrace"),
        default="default",
    )
    result.add_argument(
        "--seeds",
        nargs="*",
        help="Explicit integer seeds (space- or comma-separated)",
    )
    result.add_argument("--seed-start", type=int, default=1000)
    result.add_argument("--seed-count", type=int, default=12)
    result.add_argument("--max-stops", type=int, default=8)
    result.add_argument("--rounds", type=int, default=5)
    result.add_argument("--width", type=int, default=64)
    result.add_argument("--repeats", type=int, default=1)
    result.add_argument("--timeout", type=float, default=45.0)
    result.add_argument("--resources", action="store_true")
    result.add_argument(
        "--replay",
        type=Path,
        help="Replay exact recorded plan(s) from a previous stress JSON report",
    )
    result.add_argument(
        "--seed",
        type=int,
        help="Select one seed when using --replay",
    )
    result.add_argument(
        "--stop-limit",
        type=int,
        help="Truncate replayed/generated plans to the first K stops for bisecting",
    )
    result.add_argument("--output", type=Path, required=True)
    return result


def main(argv: list[str] | None = None) -> int:
    arguments = parser().parse_args(argv)
    if sys.platform not in SUPPORTED_PLATFORMS:
        raise SystemExit(f"Unsupported stress platform: {sys.platform}")
    if not arguments.candidate_only and arguments.baseline is None:
        raise SystemExit("--baseline is required unless --candidate-only is set")
    if arguments.repeats < 1:
        raise SystemExit("--repeats must be at least 1")

    python = arguments.python.absolute()
    if not python.is_file():
        raise SystemExit(f"Python executable not found: {python}")
    compare.check_interpreter(python)

    cells = [compare.Cell("candidate", arguments.candidate.resolve())]
    if not arguments.candidate_only:
        assert arguments.baseline is not None
        cells.insert(0, compare.Cell("baseline", arguments.baseline.resolve()))

    if arguments.replay is not None:
        plans = load_replay_plans(
            arguments.replay.resolve(),
            selected_seed=arguments.seed,
            stop_limit=arguments.stop_limit,
        )
    else:
        seeds = _parse_seeds(
            arguments.seeds, arguments.seed_start, arguments.seed_count
        )
        plans = [
            slice_plan(
                generate_plan(
                    seed,
                    max_stops=arguments.max_stops,
                    rounds=arguments.rounds,
                    width=arguments.width,
                ),
                arguments.stop_limit,
            )
            for seed in seeds
        ]

    output = arguments.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise SystemExit(f"Refusing to overwrite an existing report: {output}")

    report: dict[str, object] = {
        "schema_version": 1,
        "suite": "stress",
        "report_only": True,
        "status": "incomplete",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "settings": {
            "python": str(python),
            "candidate_only": arguments.candidate_only,
            "candidate_backend": arguments.candidate_backend,
            "repeats": arguments.repeats,
            "timeout": arguments.timeout,
            "resources": arguments.resources,
            "replay_source": (
                str(arguments.replay.resolve()) if arguments.replay else None
            ),
            "stop_limit": arguments.stop_limit,
        },
        "host": compare.host_metadata(),
        "fixture_sha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
        "driver_fingerprint": compare.driver_fingerprint(),
        "identities": {},
        "plans": plans,
        "samples": [],
        "campaign": {},
    }

    samples: list[dict[str, object]] = report["samples"]  # type: ignore[assignment]
    try:
        report["identities"] = {cell.label: cell.identity() for cell in cells}
        for plan in plans:
            seed = int(plan["seed"])  # type: ignore[arg-type]
            rng = random.Random(f"{seed}:pair_order")
            for repeat in range(arguments.repeats):
                order = cells.copy()
                rng.shuffle(order)
                for cell in order:
                    sample = run_seed(
                        python,
                        cell,
                        plan,
                        timeout=arguments.timeout,
                        backend=arguments.candidate_backend,
                        resources=arguments.resources,
                        repeat=repeat,
                    )
                    samples.append(sample)
        campaign = summarize_campaign(samples)
        report["campaign"] = campaign
        report["status"] = (
            "failed" if int(campaign["failed_sample_count"]) > 0 else "reported"  # type: ignore[arg-type]
        )
    finally:
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        output.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    print(
        f"{report['status']}: {output} "
        f"(clean={report['campaign'].get('clean_sample_count', 0)}, "  # type: ignore[union-attr]
        f"failed={report['campaign'].get('failed_sample_count', 0)})",  # type: ignore[union-attr]
        file=sys.stderr,
    )
    return 0 if report["status"] == "reported" else 1


if __name__ == "__main__":
    raise SystemExit(main())
