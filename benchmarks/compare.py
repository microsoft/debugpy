# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Run with python -m benchmarks.compare --help. No debugger imports here."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import signal
import statistics
import subprocess
import sys
import tempfile
import time

from benchmarks.dap import Client, DAPError
from benchmarks.process import ProcessTree, SUPPORTED_PLATFORMS
from benchmarks import statistics as stats


WORKLOAD = Path(__file__).with_name("workload.py").resolve()
WORKLOADS = ("lines", "calls", "exceptions", "stdlib")
MODES = ("imported", "listening", "attached", "unreachable", "interactive")
PORTABLE_MODES = tuple(mode for mode in MODES if mode != "listening")
REPORT_ONLY_METRICS = frozenset({"marker_overhead"})
PREFIX = "DEBUGPY_PERF:"
RUN_ERRORS = (DAPError, OSError, subprocess.SubprocessError, KeyboardInterrupt)
REPORT_ERRORS = (*RUN_ERRORS, ValueError)
INITIALIZE = {
    "clientID": "debugpy-performance",
    "adapterID": "python",
    "pathFormat": "path",
    "linesStartAt1": True,
    "columnsStartAt1": True,
    "supportsVariablePaging": True,
    "supportsRunInTerminalRequest": False,
}
CONTROLLED = {
    "justMyCode": True,
    "subProcess": False,
    "redirectOutput": True,
    "showReturnValue": False,
}


def require(condition, message):
    if not condition:
        raise DAPError(message)


def fingerprint(directory, exclude=()):
    entries = []
    for path in sorted(directory.rglob("*")):
        if (
            path.is_file()
            and "__pycache__" not in path.parts
            and not set(exclude).intersection(path.relative_to(directory).parts)
        ):
            entries.append(
                [
                    path.relative_to(directory).as_posix(),
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                ]
            )
    encoded = json.dumps(entries, separators=(",", ":"), ensure_ascii=True).encode()
    return {"sha256": hashlib.sha256(encoded).hexdigest(), "files": len(entries)}


def driver_fingerprint():
    return fingerprint(Path(__file__).parent, exclude=("node_modules",))


def _cpu_model():
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if isinstance(value, str) and value.strip():
                    return value.strip()
        except (ImportError, OSError):
            pass
    elif sys.platform == "linux":
        try:
            text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
            for line in text.splitlines():
                head, sep, tail = line.partition(":")
                if (
                    sep
                    and head.strip() in ("model name", "Model", "Hardware", "Processor")
                    and tail.strip()
                ):
                    return tail.strip()
        except OSError:
            pass
    elif sys.platform == "darwin":
        try:
            probe = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if probe.returncode == 0 and probe.stdout.strip():
                return probe.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return (
        os.environ.get("PROCESSOR_IDENTIFIER")
        or platform.processor()
        or platform.machine()
        or "unknown"
    )


def host_metadata(environ=None):
    env = os.environ if environ is None else environ
    return {
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "controller_python": sys.version,
        "processor": platform.processor(),
        "cpu_model": _cpu_model(),
        "logical_cpus": os.cpu_count(),
        "image_os": env.get("ImageOS") or None,
        "image_version": env.get("ImageVersion") or None,
        "runner_name": env.get("TARGET_RUNNER") or env.get("RUNNER_OS") or None,
    }


def install_cancellation_handler():
    def cancel(*_):
        raise KeyboardInterrupt("Benchmark interrupted")

    name = "SIGBREAK" if sys.platform == "win32" else "SIGTERM"
    signal.signal(getattr(signal, name), cancel)


@dataclass(frozen=True)
class Cell:
    label: str
    root: Path

    @property
    def package(self):
        return self.root / "debugpy" / "__init__.py"

    def identity(self):
        if not self.package.is_file():
            raise ValueError(f"No debugpy package at {self.package}")
        source: dict[str, object] = {
            "root": str(self.root),
            "package": str(self.package),
        }
        source["fingerprint"] = fingerprint(self.package.parent)
        if (self.root.parent / ".git").exists():
            for key, arguments in (
                ("revision", ["rev-parse", "HEAD"]),
                ("worktree_status", ["status", "--porcelain"]),
            ):
                result = subprocess.run(
                    ["git", "-C", str(self.root.parent), *arguments],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                source[key] = result.stdout.strip()
        return source


def environment(cell=None, backend="default"):
    result = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("DEBUGPY", "PYDEVD", "PYTHON"))
    }
    result.update(
        {
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONHASHSEED": "0",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    if cell is not None:
        result["PYTHONPATH"] = str(cell.root)
        if cell.label == "candidate" and backend == "settrace":
            result["DEBUGPY_USE_SETTRACE"] = "1"
    return result


def expected_value(workload, iterations):
    if workload == "lines":
        blocks, remainder = divmod(iterations, 256)
        return blocks * 32640 + remainder * (remainder - 1) // 2
    if workload == "calls":
        return iterations
    if workload == "exceptions":
        blocks, remainder = divmod(iterations, 16)
        return blocks * 120 + remainder * (remainder - 1) // 2
    if workload == "stdlib":
        return 7 * iterations
    raise ValueError(f"Unknown workload: {workload}")


def marker_lines():
    return {
        line.rsplit("perf:", 1)[1].strip(): number
        for number, line in enumerate(
            WORKLOAD.read_text(encoding="utf-8").splitlines(), 1
        )
        if "# perf:" in line
    }


def validate_output(stdout, cell, python, mode, workload, iterations):
    markers = []
    for line in stdout.splitlines():
        require(line.startswith(PREFIX), f"Unexpected workload stdout: {line!r}")
        try:
            marker = json.loads(line[len(PREFIX) :])
        except json.JSONDecodeError as exc:
            raise DAPError(f"Malformed workload marker: {line!r}") from exc
        require(isinstance(marker, dict), "Workload marker is not an object.")
        markers.append(marker)
    require(
        [marker.get("kind") for marker in markers]
        == ["ready", "checkpoint", "resumed", "result"],
        "Missing, duplicate, or out-of-order workload markers.",
    )
    ready, checkpoint, resumed, result = markers
    for item in (ready, result):
        require(item.get("workload") == workload, "Wrong workload executed.")
        require(item.get("iterations") == iterations, "Wrong iteration count.")
    require(ready.get("mode") == mode, "Wrong benchmark mode.")
    if mode == "listening" and "listen_endpoint" in ready:
        endpoint = ready.get("listen_endpoint")
        require(
            isinstance(endpoint, list)
            and len(endpoint) == 2
            and isinstance(endpoint[0], str)
            and type(endpoint[1]) is int
            and 0 < endpoint[1] <= 65535,
            f"Invalid listen endpoint: {endpoint!r}",
        )
    require(
        isinstance(ready.get("python"), str)
        and same_interpreter(ready["python"], python),
        "Debuggee used a different Python executable.",
    )
    loaded = ready.get("debugger")
    if cell is None:
        require(loaded is None, "Plain Python imported a debugger.")
    else:
        require(isinstance(loaded, dict), "Requested debugger was not loaded.")
        require(
            isinstance(loaded.get("path"), str)
            and Path(loaded["path"]).resolve() == cell.package.resolve(),
            "Debuggee imported the wrong debugger package.",
        )
        require(isinstance(loaded.get("version"), str), "Missing debugger version.")
    require(
        result.get("value") == expected_value(workload, iterations),
        "Workload checksum mismatch.",
    )
    require(result.get("step_guard") == iterations + 1, "Wrong post-step value.")
    require(result.get("inspection_guard") == [2, 3, 4], "Wrong inspection values.")
    timestamps = [
        checkpoint.get("at_ns"),
        resumed.get("at_ns"),
        result.get("start_ns"),
        result.get("end_ns"),
    ]
    require(
        all(type(value) is int and value > 0 for value in timestamps)
        and timestamps == sorted(timestamps),
        "Invalid workload timing boundaries.",
    )
    require(
        type(result.get("execution_ns")) is int
        and result["execution_ns"] > 0
        and result["execution_ns"] == timestamps[-1] - timestamps[-2],
        "Invalid measured execution duration.",
    )
    return markers


def validate_stack(body, expected_line):
    frames = body.get("stackFrames")
    require(isinstance(frames, list) and frames, "Missing stack frames.")
    user_frames = []
    for frame in frames:
        require(isinstance(frame, dict), "Malformed stack frame.")
        source = frame.get("source", {})
        require(isinstance(source, dict), "Malformed stack source.")
        path = source.get("path")
        if isinstance(path, str) and Path(path).resolve() == WORKLOAD:
            user_frames.append({"name": frame.get("name"), "line": frame.get("line")})
    require(
        len(user_frames) == 2
        and [frame["name"] for frame in user_frames] == ["main", "<module>"]
        and user_frames[0]["line"] == expected_line,
        f"Incorrect logical user stack/stop: {user_frames!r}",
    )
    top = frames[0]
    require(
        top.get("name") == "main"
        and top.get("line") == expected_line
        and isinstance(top.get("source"), dict)
        and Path(top["source"].get("path", "")).resolve() == WORKLOAD
        and type(top.get("id")) is int,
        "Top frame is not the expected stopped user frame.",
    )
    return top["id"], user_frames


def same_interpreter(observed, expected):
    # Resolve the containing directory, not the executable symlink: two venvs
    # can use the same underlying executable but have different dependencies.
    left, right = Path(observed), Path(expected)
    return left.parent.resolve() / left.name == right.parent.resolve() / right.name


def inspect(client, frame, iterations, metrics):
    reference, metrics["scopes"] = locals_reference(client, frame)
    body, metrics["variables_locals"] = client.request(
        "variables", {"variablesReference": reference}
    )
    variables = body.get("variables")
    require(isinstance(variables, list), "Missing local variables.")
    require(all(isinstance(value, dict) for value in variables), "Invalid variables.")
    by_name = {value.get("name"): value for value in variables}
    require(
        by_name.get("iterations", {}).get("value") == str(iterations),
        "Incorrect inspected iteration count.",
    )
    reference = by_name.get("items", {}).get("variablesReference")
    require(type(reference) is int and reference > 0, "Missing inspectable list.")
    return variable_page(client, reference, 2, 3, metrics, "variables_page") | {
        "iterations": iterations
    }


def locals_reference(client, frame):
    body, duration = client.request("scopes", {"frameId": frame})
    scopes = body.get("scopes")
    require(isinstance(scopes, list), "Missing scopes.")
    locals_scopes = [
        scope
        for scope in scopes
        if isinstance(scope, dict)
        and (
            scope.get("presentationHint") == "locals"
            or str(scope.get("name", "")).casefold() in ("local", "locals")
        )
    ]
    require(len(locals_scopes) == 1, "Expected exactly one locals scope.")
    reference = locals_scopes[0].get("variablesReference")
    require(type(reference) is int and reference > 0, "Invalid locals reference.")
    return reference, duration


def variable_page(client, reference, start, count, metrics, name):
    body, metrics[name] = client.request(
        "variables",
        {
            "variablesReference": reference,
            "filter": "indexed",
            "start": start,
            "count": count,
        },
    )
    page = body.get("variables")
    require(
        isinstance(page, list) and all(isinstance(value, dict) for value in page),
        "Malformed paged variables.",
    )
    indexed = {}
    for value in page:
        name = str(value.get("name", "")).strip("[]")
        if name.isdecimal():
            index = int(name)
            require(index not in indexed, "Duplicate indexed variable.")
            indexed[index] = value.get("value")
    requested = list(range(start, start + count))
    canonical = [
        {"name": str(index), "value": indexed.get(index)} for index in requested
    ]
    require(
        canonical == [{"name": str(index), "value": str(index)} for index in requested],
        f"Incorrect paged variable values: {canonical!r}",
    )
    return {
        "page": canonical,
        "paging_honored": sorted(indexed) == requested,
        "returned_indexed": len(indexed),
        "returned_total": len(page),
        "response_body_bytes": len(
            json.dumps(body, ensure_ascii=False).encode("utf-8")
        ),
    }


def run_dap(tree, client, python, cell, workload, iterations, mode, settings, sample):
    metrics = sample["metrics_ns"]
    request, sent = client.send("initialize", INITIALIZE)
    _, received = client.response(request, "initialize")
    metrics["adapter_startup"] = received - tree.started_ns
    metrics["initialize"] = received - sent
    launch = {
        "name": "performance",
        "type": "python",
        "request": "launch",
        "python": [str(python), "-Xfrozen_modules=off"],
        "program": str(WORKLOAD),
        "args": [workload, str(iterations), mode],
        "cwd": str(tree.cwd),
        "console": "internalConsole",
        "env": {
            key: value
            for key, value in tree.env.items()
            if key.startswith(("PYTHON", "DEBUGPY"))
        },
    }
    if settings == "controlled":
        launch.update(CONTROLLED)
    launch_request, launch_sent = client.send("launch", launch)
    _, initialized = client.event("initialized")
    metrics["launch_to_initialized"] = initialized - launch_sent
    lines = marker_lines()
    breakpoints = []
    if mode in ("interactive", "unreachable"):
        breakpoints = [
            {"line": lines["breakpoint" if mode == "interactive" else "unreachable"]}
        ]
    body, metrics["set_breakpoints"] = client.request(
        "setBreakpoints",
        {
            "source": {"path": str(WORKLOAD)},
            "breakpoints": breakpoints,
        },
    )
    configured = body.get("breakpoints")
    require(
        isinstance(configured, list)
        and len(configured) == len(breakpoints)
        and all(
            isinstance(item, dict) and item.get("verified") is True
            for item in configured
        ),
        "Breakpoint configuration was not accepted.",
    )
    client.request("setExceptionBreakpoints", {"filters": ["uncaught"]})
    client.request("configurationDone")
    _, launched = client.response(launch_request, "launch")
    metrics["session_startup"] = launched - launch_sent
    if mode == "interactive":
        stopped, stop_received = client.event("stopped")
        require(stopped.get("reason") == "breakpoint", "Wrong initial stop reason.")
        thread = stopped.get("threadId")
        require(type(thread) is int, "Missing stopped thread.")
        body, metrics["stack_trace"] = client.request(
            "stackTrace", {"threadId": thread, "startFrame": 0, "levels": 20}
        )
        frame, stack = validate_stack(body, lines["breakpoint"])
        sample["correctness"]["initial_stack"] = stack
        sample["correctness"]["inspection"] = inspect(
            client, frame, iterations, metrics
        )
        request, sent = client.send("next", {"threadId": thread})
        client.response(request, "next")
        stopped, received = client.event("stopped")
        require(
            stopped.get("reason") == "step" and stopped.get("threadId") == thread,
            "Wrong step stop reason or thread.",
        )
        metrics["next"] = received - sent
        body, metrics["stack_trace_after_step"] = client.request(
            "stackTrace", {"threadId": thread, "startFrame": 0, "levels": 20}
        )
        _, stack = validate_stack(body, lines["next"])
        sample["correctness"]["stepped_stack"] = stack
        request, continue_sent = client.send("continue", {"threadId": thread})
        _, received = client.response(request, "continue")
        metrics["continue_response"] = received - continue_sent
        sample["interactive_timestamps"] = {
            "stop_received_ns": stop_received,
            "continue_sent_ns": continue_sent,
        }
    exited, _ = client.event("exited")
    require(exited.get("exitCode") == 0, f"Debuggee failed: {exited!r}")
    client.event("terminated")
    shutdown = time.perf_counter_ns()
    metrics["disconnect"] = client.disconnect_stdio()
    code = tree.wait(client.timeout)
    require(code == 0, f"Adapter exited with code {code}.")
    metrics["shutdown"] = time.perf_counter_ns() - shutdown


@contextmanager
def _sample_directory(sample):
    directory = tempfile.TemporaryDirectory(prefix="debugpy-performance-")
    try:
        yield directory.name
    finally:
        try:
            directory.cleanup()
        except OSError as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
            sample["cleanup"]["directory_error"] = error
            if sample["failure"] is None:
                sample["failure"] = error
            sample["status"] = "failed"


def run_sample(
    python,
    cell,
    workload,
    iterations,
    mode,
    *,
    timeout=60,
    settings="defaults",
    backend="default",
):
    sample = {
        "cell": "plain" if cell is None else cell.label,
        "workload": workload,
        "iterations": iterations,
        "mode": mode,
        "status": "failed",
        "metrics_ns": {},
        "correctness": {"passed": False},
        "transcript": [],
        "markers": [],
        "stdout": "",
        "stderr": "",
        "failure": None,
        "cleanup": {"complete": False},
    }
    raw_stdout = bytearray()
    if sys.platform not in SUPPORTED_PLATFORMS:
        raise ValueError(f"Unsupported performance platform: {sys.platform}")
    is_dap = mode in ("attached", "unreachable", "interactive")
    target = "debugpy.adapter" if is_dap else WORKLOAD
    arguments = [] if is_dap else [workload, iterations, mode]
    with _sample_directory(sample) as cwd:
        tree = ProcessTree(
            python,
            target,
            arguments,
            environment(cell, backend),
            cwd,
            module=is_dap,
            contain_detached=(mode == "listening"),
        )
        try:
            with tree:
                process = tree.process
                assert process is not None
                if is_dap:
                    client = Client(
                        process.stdout,
                        process.stdin,
                        timeout,
                        sample["transcript"],
                        tree.start_reader,
                    )
                    run_dap(
                        tree,
                        client,
                        python,
                        cell,
                        workload,
                        iterations,
                        mode,
                        settings,
                        sample,
                    )
                else:

                    def read_stdout():
                        while True:
                            chunk = process.stdout.read(65536)
                            if not chunk:
                                return
                            raw_stdout.extend(chunk)

                    tree.start_reader(read_stdout, "benchmark-stdout")
                    require(tree.wait(timeout) == 0, "Workload process failed.")
                sample["metrics_ns"]["process_total"] = (
                    time.perf_counter_ns() - tree.started_ns
                )
        except RUN_ERRORS as exc:
            failure: dict[str, str | dict[str, str]] = {
                "type": type(exc).__name__,
                "message": str(exc),
            }
            if exc.__context__ is not None and exc.__context__ is not exc.__cause__:
                context = exc.__context__
                failure["preceding_error"] = {
                    "type": type(context).__name__,
                    "message": str(context),
                }
            sample["failure"] = failure
        finally:
            sample["cleanup"] = tree.cleanup
            sample["resources"] = tree.resources
            sample["root_exit_code"] = (
                None if tree.process is None else tree.process.returncode
            )
            sample["stderr"] = tree.stderr.decode("utf-8", errors="replace")
            if is_dap:
                outputs = [
                    record["message"].get("body", {})
                    for record in sample["transcript"]
                    if record["direction"] == "receive"
                    and record["message"].get("event") == "output"
                ]
                sample["stdout"] = "".join(
                    body.get("output", "")
                    for body in outputs
                    if body.get("category") == "stdout"
                )
                sample["stderr"] += "".join(
                    body.get("output", "")
                    for body in outputs
                    if body.get("category") == "stderr"
                )
            else:
                sample["stdout"] = raw_stdout.decode("utf-8", errors="replace")
        if sample["failure"] is None:
            try:
                markers = validate_output(
                    sample["stdout"], cell, python, mode, workload, iterations
                )
                sample["markers"] = markers
                result = markers[-1]
                for name in ("execution", "import", "listen", "marker_overhead"):
                    value = result.get(name + "_ns")
                    if value is not None:
                        require(
                            type(value) is int and value > 0,
                            f"Invalid {name} timing.",
                        )
                        sample["metrics_ns"][name] = value
                if is_dap:
                    stops = [
                        entry
                        for entry in sample["transcript"]
                        if entry["direction"] == "receive"
                        and entry["message"].get("event") == "stopped"
                    ]
                    require(
                        len(stops) == (2 if mode == "interactive" else 0),
                        "Unexpected number of debugger stops.",
                    )
                if mode == "interactive":
                    timestamps = sample["interactive_timestamps"]
                    delivery = timestamps["stop_received_ns"] - markers[1]["at_ns"]
                    resume = markers[2]["at_ns"] - timestamps["continue_sent_ns"]
                    require(delivery > 0 and resume > 0, "Invalid shared clock.")
                    sample["metrics_ns"].update(
                        {
                            "breakpoint_delivery": delivery,
                            "resume_delivery": resume,
                        }
                    )
                require(
                    sample["cleanup"]["complete"] and not sample["cleanup"]["forced"],
                    "Process shutdown required forced cleanup or did not complete.",
                )
                sample["correctness"]["passed"] = True
                sample["status"] = "passed"
            except DAPError as exc:
                sample["failure"] = {"type": type(exc).__name__, "message": str(exc)}
    return sample


def build_summary(samples, settings):
    measured = [item for item in samples if item.get("phase") == "measurement"]
    if any(item["status"] != "passed" for item in samples):
        return [], "failed"
    groups = {}
    gil_by_cell = {}
    for sample in measured:
        for metric, value in sample["metrics_ns"].items():
            key = sample["workload"], sample["mode"], sample["cell"], metric
            groups.setdefault(key, []).append(value)
        gil_by_cell.setdefault(
            (sample["workload"], sample["mode"], sample["cell"]), set()
        ).add(gil_state(sample.get("markers", [])))
    controls = {}
    for workload in settings["workloads"]:
        values = groups.get((workload, "plain", "plain", "execution"), [])
        if not values:
            raise ValueError(f"Missing plain controls for {workload}")
        control = stats.summarize(values, settings["seed"])
        positions = {
            position: [
                sample["metrics_ns"]["execution"]
                for sample in measured
                if sample["workload"] == workload
                and sample["cell"] == "plain"
                and sample.get("control_position") == position
            ]
            for position in ("before", "after")
        }
        require(all(positions.values()), "Missing before/after plain controls.")
        before, after = (
            statistics.median(positions[position]) for position in ("before", "after")
        )
        controls[workload] = (
            control["relative_spread"] <= settings["max_spread"]
            and control["median_ns"] >= settings["target_seconds"] * 0.5e9
            and max(before / after, after / before) <= 1 + settings["max_spread"]
        )
    rows = []
    decisions = []
    for (workload, mode, cell, metric), values in sorted(groups.items()):
        row = {
            "workload": workload,
            "mode": mode,
            "cell": cell,
            "metric": metric,
            **stats.summarize(values, settings["seed"]),
        }
        gil = gil_by_cell[(workload, mode, cell)]
        if (
            metric == "execution"
            and cell != "plain"
            and compatible_gil(gil, gil_by_cell[(workload, "plain", "plain")])
        ):
            row["over_plain"] = stats.ratio(
                groups[(workload, "plain", "plain", "execution")],
                values,
                settings["seed"],
            )
        if cell == "candidate":
            baseline = groups.get((workload, mode, "baseline", metric))
            if baseline is not None:
                unequal_page = (
                    mode == "interactive"
                    and metric in ("variables_page", "process_total")
                    and any(
                        not sample["correctness"]["inspection"]["paging_honored"]
                        for sample in measured
                        if sample["workload"] == workload
                        and sample["mode"] == mode
                        and sample["cell"] in ("baseline", "candidate")
                    )
                )
                if unequal_page or not compatible_gil(
                    gil, gil_by_cell[(workload, mode, "baseline")]
                ):
                    row["verdict"] = "non_equivalent_work"
                    row["not_comparable_reason"] = (
                        "A debugger returned indexed entries outside the requested page."
                        if unequal_page
                        else "Debugger runs used different effective GIL states."
                    )
                else:
                    row["over_baseline"] = stats.ratio(
                        baseline,
                        values,
                        settings["seed"],
                        paired=settings.get("paired", False),
                    )
                    if metric not in REPORT_ONLY_METRICS:
                        row["verdict"] = stats.verdict(
                            baseline,
                            values,
                            row["over_baseline"],
                            slowdown=settings["slowdown"],
                            minimum_effect_ns=settings["minimum_effect_ms"] * 1e6,
                            max_spread=settings["max_spread"],
                            controls_stable=controls[workload],
                        )
                if "verdict" in row:
                    decisions.append(row["verdict"])
        rows.append(row)
    if "regression" in decisions:
        return rows, "regression"
    if (
        not all(controls.values())
        or any(
            decision not in ("regression", "within_threshold") for decision in decisions
        )
        or not decisions
    ):
        return rows, "inconclusive"
    return rows, "within_threshold"


def gil_state(markers):
    if not markers:
        return None, None
    return markers[0].get("runtime", {}).get("gil_enabled"), markers[-1].get(
        "gil_enabled"
    )


def compatible_gil(baseline, candidate):
    return (
        len(baseline) == 1
        and baseline == candidate
        and all(start == end for start, end in baseline)
    )


def positive_integer(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def positive_float(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be finite and positive")
    return number


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--python", type=Path, default=Path(sys.executable))
    baseline = result.add_mutually_exclusive_group(required=True)
    baseline.add_argument(
        "--baseline",
        type=Path,
        help="Directory containing the released debugpy package",
    )
    baseline.add_argument(
        "--candidate-only", action="store_true", help=argparse.SUPPRESS
    )
    result.add_argument(
        "--candidate",
        type=Path,
        default=Path("src"),
        help="Directory containing the candidate debugpy package",
    )
    result.add_argument("--output", type=Path, required=True)
    result.add_argument("--samples", type=positive_integer, default=25)
    result.add_argument("--warmups", type=int, default=3)
    result.add_argument(
        "--iterations",
        type=positive_integer,
        help="Fixed work size instead of calibration (diagnostic runs)",
    )
    result.add_argument("--target-seconds", type=positive_float, default=0.1)
    result.add_argument("--timeout", type=positive_float, default=60)
    result.add_argument("--workloads", choices=WORKLOADS, nargs="+", default=WORKLOADS)
    result.add_argument("--modes", choices=MODES, nargs="+")
    result.add_argument(
        "--settings", choices=("defaults", "controlled"), default="defaults"
    )
    result.add_argument(
        "--candidate-backend", choices=("default", "settrace"), default="default"
    )
    result.add_argument("--seed", type=int, default=1729)
    result.add_argument("--slowdown", type=positive_float, default=1.1)
    result.add_argument("--minimum-effect-ms", type=positive_float, default=1)
    result.add_argument("--max-spread", type=positive_float, default=0.2)
    result.add_argument(
        "--check",
        action="store_true",
        help="Exit 2 on regression, 3 if statistically inconclusive",
    )
    return result


def main(argv=None):
    if sys.version_info < (3, 10):
        raise SystemExit("Performance benchmarks require Python 3.10 or later.")
    arguments = parser().parse_args(argv)
    if not 0 <= arguments.warmups <= 10:
        raise SystemExit("--warmups must be between 0 and 10")
    if arguments.slowdown <= 1:
        raise SystemExit("--slowdown must be greater than 1")
    if arguments.candidate_only and arguments.check:
        raise SystemExit("--check requires both debuggers")
    if sys.platform not in SUPPORTED_PLATFORMS:
        raise SystemExit(f"Unsupported performance platform: {sys.platform}")
    if arguments.modes is None:
        arguments.modes = MODES if sys.platform == "win32" else PORTABLE_MODES
    python = arguments.python.absolute()
    if not python.is_file():
        raise SystemExit(f"Python executable not found: {python}")
    check_interpreter(python)
    cells = [Cell("candidate", arguments.candidate.resolve())]
    if not arguments.candidate_only:
        cells.insert(0, Cell("baseline", arguments.baseline.resolve()))
    return run_comparison(arguments, python, cells)


def check_interpreter(python):
    check = subprocess.run(
        [
            str(python),
            "-I",
            "-S",
            "-c",
            "import sys; sys.exit("
            "'Performance benchmarks require Python 3.10 or later.' "
            "if sys.version_info < (3, 10) else 0)",
        ],
        env=environment(),
        capture_output=True,
        text=True,
        timeout=15,
    )
    if check.returncode:
        raise SystemExit(
            f"Benchmark interpreter check failed for {python} "
            f"(exit {check.returncode}):\n{check.stderr.strip()}"
        )


def run_comparison(arguments, python, cells):
    settings = {
        key: str(value) if isinstance(value, Path) else value
        for key, value in vars(arguments).items()
    }
    settings["python"] = str(python)
    settings["paired"] = True
    report = {
        "schema_version": 2,
        "status": "incomplete",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "settings": settings,
        "host": host_metadata(),
        "workload_sha256": hashlib.sha256(WORKLOAD.read_bytes()).hexdigest(),
        "driver_fingerprint": driver_fingerprint(),
        "identities": {},
        "configuration_order": [],
        "samples": [],
        "summary": [],
        "common_dap": {
            "initialize": INITIALIZE,
            "exception_filters": ["uncaught"],
            "launch_overrides": CONTROLLED
            if arguments.settings == "controlled"
            else {},
            "unspecified_options": "debugger shipping defaults",
        },
        "environment_policy": {
            "removed_inherited_names": sorted(
                key
                for key in os.environ
                if key.upper().startswith(("DEBUGPY", "PYDEVD", "PYTHON"))
            ),
            "common": {
                key: value
                for key, value in environment().items()
                if key.startswith("PYTHON")
            },
            "candidate_backend": arguments.candidate_backend,
        },
        "resources": {
            "source": "windows_job" if sys.platform == "win32" else "posix_wait4",
            "scope": "sample",
        },
        "limitations": [
            "Interactive stops are outside measured execution.",
            "Marker delivery includes marker emission overhead; no subtraction.",
            "Machine isolation, affinity, thermal state and power mode are operator-owned.",
            "Bootstrap intervals do not establish equivalence or production improvement.",
        ],
    }
    output = arguments.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise SystemExit(f"Refusing to overwrite an existing report: {output}")
    rng = random.Random(arguments.seed)

    def record(cell, workload, iterations, mode, phase, position=None, pair=None):
        sample = run_sample(
            python,
            cell,
            workload,
            iterations,
            mode,
            timeout=arguments.timeout,
            settings=arguments.settings,
            backend=arguments.candidate_backend,
        )
        sample.update(
            {
                "index": len(report["samples"]),
                "phase": phase,
                "control_position": position,
                "pair": pair,
            }
        )
        report["samples"].append(sample)
        if sample["status"] != "passed":
            raise DAPError(f"{sample['cell']}/{workload}/{mode}: {sample['failure']}")
        return sample

    try:
        report["identities"] = {cell.label: cell.identity() for cell in cells}
        workloads = list(dict.fromkeys(arguments.workloads))
        rng.shuffle(workloads)
        for workload in workloads:
            iterations = arguments.iterations or 1000
            if arguments.iterations is None:
                while True:
                    sample = record(None, workload, iterations, "plain", "calibration")
                    elapsed = sample["metrics_ns"]["execution"]
                    if elapsed >= arguments.target_seconds * 1e9:
                        break
                    iterations *= max(
                        2, min(10, math.ceil(arguments.target_seconds * 1e9 / elapsed))
                    )
                    if iterations > 100_000_000:
                        raise DAPError("Calibration exceeded 100 million iterations.")
            modes = list(dict.fromkeys(arguments.modes))
            rng.shuffle(modes)

            def schedule(cell, mode, position=None):
                report["configuration_order"].append(
                    {
                        "workload": workload,
                        "iterations": iterations,
                        "mode": mode,
                        "cell": "plain" if cell is None else cell.label,
                        "control_position": position,
                    }
                )

            def plain(position):
                schedule(None, "plain", position)
                for _ in range(arguments.warmups):
                    record(None, workload, iterations, "plain", "warmup", position)
                for _ in range(arguments.samples):
                    record(None, workload, iterations, "plain", "measurement", position)

            plain("before")
            for mode in modes:
                order = cells.copy()
                for cell in order:
                    schedule(cell, mode)
                for pair in range(arguments.warmups + arguments.samples):
                    rng.shuffle(order)
                    phase = "warmup" if pair < arguments.warmups else "measurement"
                    for cell in order:
                        record(cell, workload, iterations, mode, phase, pair=pair)
            plain("after")
        for cell in cells:
            identity = report["identities"][cell.label]
            identity["source_unchanged"] = identity["fingerprint"] == fingerprint(
                cell.package.parent
            )
            require(identity["source_unchanged"], f"{cell.label} changed during run.")
            observed = [
                sample["markers"][0]
                for sample in report["samples"]
                if sample["cell"] == cell.label
            ]
            versions = {item["debugger"]["version"] for item in observed}
            builds = {item["python_version"] for item in observed}
            require(len(versions) == len(builds) == 1, "Runtime identity changed.")
            identity.update({"version": versions.pop(), "python_build": builds.pop()})
        require(
            len(
                {identity["python_build"] for identity in report["identities"].values()}
            )
            == 1,
            "Baseline and candidate used different Python builds.",
        )
        report["summary"], report["status"] = build_summary(report["samples"], settings)
    except REPORT_ERRORS as exc:
        report["status"] = "failed"
        report["failure"] = {"type": type(exc).__name__, "message": str(exc)}
        print(str(exc), file=sys.stderr)
    finally:
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        with output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
    print(f"{report['status']}: {output}")
    for row in report["summary"]:
        if row["metric"] == "execution":
            comparison = row.get("over_baseline", {}).get("median_ratio")
            suffix = (
                "" if comparison is None else f", candidate/baseline={comparison:.3f}"
            )
            print(
                f"{row['workload']}/{row['mode']}/{row['cell']}: "
                f"{row['median_ns'] / 1e6:.3f} ms{suffix}"
            )
    if report["status"] in ("failed", "incomplete"):
        return 1
    if arguments.check:
        return {"within_threshold": 0, "regression": 2, "inconclusive": 3}[
            report["status"]
        ]
    return 0


if __name__ == "__main__":
    install_cancellation_handler()
    raise SystemExit(main())
