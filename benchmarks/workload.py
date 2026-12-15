# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Deterministic debuggee. Only the requested modes import a debugger."""

import json
import platform
import struct
import sys
import sysconfig
import time


PREFIX = "DEBUGPY_PERF:"


def gil_enabled():
    return getattr(sys, "_is_gil_enabled", lambda: True)()


def emit(value):
    print(PREFIX + json.dumps(value, sort_keys=True), flush=True)


def lines(iterations):
    result = 0
    for index in range(iterations):
        result += index & 255
    return result


def increment(value):
    return value + 1


def calls(iterations):
    result = 0
    for _ in range(iterations):
        result = increment(result)
    return result


def exceptions(iterations):
    result = 0
    for index in range(iterations):
        try:
            raise ValueError(index & 15)
        except ValueError as exc:
            result += exc.args[0]
    return result


def stdlib(iterations):
    result = 0
    for _ in range(iterations):
        result += json.loads('{"value":7,"items":[1,2,3,4,5]}')["value"]
    return result


def unreachable():
    return -1  # perf:unreachable


def main():
    if sys.version_info < (3, 10):
        raise SystemExit("Performance benchmarks require Python 3.10 or later.")
    name, count, mode = sys.argv[1:]
    iterations = int(count)
    if iterations <= 0:
        raise ValueError("iterations must be positive")
    import_ns = listen_ns = None
    listen_endpoint = None
    if mode in ("imported", "listening"):
        start = time.perf_counter_ns()
        import debugpy

        import_ns = time.perf_counter_ns() - start
        if mode == "listening":
            start = time.perf_counter_ns()
            listen_endpoint = debugpy.listen(("127.0.0.1", 0))
            listen_ns = time.perf_counter_ns() - start
    debugger = sys.modules.get("debugpy")
    trace = sys.gettrace()
    tools = {}
    if hasattr(sys, "monitoring"):
        tools = {
            str(index): sys.monitoring.get_tool(index)
            for index in range(6)
            if sys.monitoring.get_tool(index) is not None
        }
    emit(
        {
            "kind": "ready",
            "workload": name,
            "iterations": iterations,
            "mode": mode,
            "listen_endpoint": (
                list(listen_endpoint) if listen_endpoint is not None else None
            ),
            "at_ns": time.perf_counter_ns(),
            "python": sys.executable,
            "python_version": sys.version,
            "runtime": {
                "implementation": sys.implementation.name,
                "architecture": platform.machine(),
                "pointer_bits": struct.calcsize("P") * 8,
                "prefix": sys.prefix,
                "base_prefix": sys.base_prefix,
                "free_threaded_build": bool(
                    sysconfig.get_config_var("Py_GIL_DISABLED")
                ),
                "gil_enabled": gil_enabled(),
            },
            "debugger": None
            if debugger is None
            else {
                "path": debugger.__file__,
                "version": debugger.__version__,
            },
            "trace_function": None if trace is None else type(trace).__name__,
            "monitoring_tools": tools,
            "shared_clock": True,
        }
    )
    items = list(range(16))
    marker_start = time.perf_counter_ns()
    emit({"kind": "checkpoint", "at_ns": marker_start})
    marker_overhead_ns = time.perf_counter_ns() - marker_start
    checkpoint = iterations  # perf:breakpoint
    after_step = checkpoint + 1  # perf:next
    emit({"kind": "resumed", "at_ns": time.perf_counter_ns()})
    start = time.perf_counter_ns()
    result = globals()[name](iterations)
    end = time.perf_counter_ns()
    emit(
        {
            "kind": "result",
            "workload": name,
            "iterations": iterations,
            "value": result,
            "execution_ns": end - start,
            "start_ns": start,
            "end_ns": end,
            "import_ns": import_ns,
            "listen_ns": listen_ns,
            "marker_overhead_ns": marker_overhead_ns,
            "inspection_guard": items[2:5],
            "step_guard": after_step,
            "gil_enabled": gil_enabled(),
        }
    )


if __name__ == "__main__":
    main()
