# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Shared deterministic work for neutral protocol and editor benchmarks."""

import json
import gc
import os
from pathlib import Path
import socket
import sys
import sysconfig
import threading
import time

from session_worker import leaf


PREFIX = "DEBUGPY_SESSION:"


def emit(kind, **values):
    sys.stdout.write(f"{PREFIX}{json.dumps({'kind': kind, **values})}\n")
    sys.stdout.flush()


def gil_enabled():
    return getattr(sys, "_is_gil_enabled", lambda: True)()


def runtime(role="debuggee"):
    debugpy = sys.modules.get("debugpy")
    trace = sys.gettrace()
    monitoring = getattr(sys, "monitoring", None)
    emit(
        "runtime",
        role=role,
        pid=os.getpid(),
        python=sys.executable,
        version=sys.version,
        platform=sysconfig.get_platform(),
        free_threaded=bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
        gil_enabled=gil_enabled(),
        debugger=None if debugpy is None else [debugpy.__file__, debugpy.__version__],
        trace=None if trace is None else type(trace).__name__,
        monitoring=[monitoring.get_tool(i) for i in range(6)] if monitoring else [],
    )


def result(role="debuggee", **values):
    emit("result", role=role, gil_enabled=gil_enabled(), **values)


def on_error(value):
    # These are valid cold breakpoint locations in the CLI workload.
    retry = value + 1  # perf:cold_retry
    valid = retry >= 0  # perf:cold_valid
    detail = {"retry": retry, "valid": valid}  # perf:cold_detail
    if not valid:  # perf:cold_check
        detail["retry"] = 0  # perf:cold_reset
    return detail  # perf:cold_return


def transform(value, depth, width):
    if depth:
        return transform(value, depth - 1, width)
    items = list(range(width))
    guard = value + 1  # perf:stop
    subtotal = leaf(guard)  # perf:call
    total = subtotal + items[-1]  # perf:after
    return total


def wait_checkpoint(kind):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(180)
        emit(kind, port=listener.getsockname()[1])
        connection, _ = listener.accept()
        connection.close()


def after_rounds(measure_idle):
    if measure_idle:
        wait_checkpoint("idle_wait")
    release = Path("release")
    deadline = time.monotonic() + 180
    print(PREFIX + json.dumps({"kind": "idle"}), flush=True)  # perf:pause_ready
    while not release.exists():
        if time.monotonic() > deadline:
            raise TimeoutError("Benchmark did not release its debuggee")
        time.sleep(0.005)  # perf:pause


class Box:
    def __init__(self, item):
        self.item = item


def breakpoint_modes(mode, iterations):
    iterations = int(iterations)
    runtime()
    started = time.perf_counter_ns()
    acc = 0
    for step in range(iterations):
        acc += step + 1  # perf:bp_mode
    elapsed_ns = time.perf_counter_ns() - started
    emit("timing", mode=mode, loop_wall_ns=elapsed_ns)
    result(mode=mode, iterations=iterations, checksum=acc)


def mutate_round(index):
    scalar = index
    box = Box(index + 1)
    items = [index, index + 2]
    target = index * 2
    marker = index + 1  # perf:mutate_stop
    return scalar + box.item + items[0] + target + marker


def mutations(rounds):
    rounds = int(rounds)
    runtime()
    observed = [mutate_round(index) for index in range(rounds)]
    result(rounds=rounds, observed=observed)


def raise_caught(index):
    try:
        raise ValueError(f"perf-raised-{index}")  # perf:raised_site
    except ValueError as exc:
        return len(str(exc))


def raise_uncaught():
    raise RuntimeError("perf-uncaught")  # perf:uncaught_site


def exceptions(mode, rounds=4):
    rounds = int(rounds)
    runtime()
    caught = sum(raise_caught(index) for index in range(rounds))
    result(mode=mode, rounds=rounds, caught=caught)
    if mode == "uncaught":
        raise_uncaught()


def scale_stack(depth):
    if depth > 1:
        return 1 + scale_stack(depth - 1)
    marker = depth  # perf:stack_leaf
    return marker


def stack_scaling(depth, rounds=2):
    depth, rounds = int(depth), int(rounds)
    runtime()
    total = sum(scale_stack(depth) for _ in range(rounds))
    result(depth=depth, rounds=rounds, checksum=total)


def thread_scaling(worker_count, rounds=2):
    worker_count, rounds = int(worker_count), int(rounds)
    runtime()
    ready = threading.Barrier(worker_count + 1, timeout=60)
    release = threading.Event()

    def worker_entry():
        ready.wait()
        if not release.wait(timeout=180):
            raise TimeoutError("Benchmark did not release worker thread")

    workers = [
        threading.Thread(target=worker_entry, name=f"perf-worker-{index}")
        for index in range(worker_count)
    ]
    for worker in workers:
        worker.start()
    try:
        ready.wait()
        observed = 0
        for index in range(rounds):
            observed += index + 1  # perf:thread_stop
    finally:
        release.set()
        for worker in workers:
            worker.join(timeout=30)
    alive = sum(worker.is_alive() for worker in workers)
    if alive:
        raise RuntimeError(f"{alive} worker threads did not join cleanly")
    result(
        workers=worker_count,
        rounds=rounds,
        joined=len(workers) - alive,
        checksum=observed,
    )


def main(rounds, depth, width, endurance=0, measure_idle=0):
    if endurance:
        gc.disable()
    runtime()
    if measure_idle:
        wait_checkpoint("baseline_wait")
    total = 0
    for index in range(rounds):
        total += transform(index, depth, width)
    after_rounds(measure_idle)
    result(rounds=rounds, checksum=total, automatic_gc=gc.isenabled())


if __name__ == "__main__":
    if sys.argv[1].lstrip("-").isdigit():
        main(*map(int, sys.argv[1:]))
    else:
        {
            "breakpoint_modes": breakpoint_modes,
            "mutations": mutations,
            "exceptions": exceptions,
            "stack_scaling": stack_scaling,
            "thread_scaling": thread_scaling,
        }[sys.argv[1]](*sys.argv[2:])
