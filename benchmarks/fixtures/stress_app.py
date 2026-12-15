# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Deterministic debuggee fixture for replayable randomized DAP stress runs."""

from __future__ import annotations

import json
import os
import sys
import sysconfig
import threading


PREFIX = "DEBUGPY_SESSION:"


class Box:
    def __init__(self, round_idx: int, width: int) -> None:
        self.tag = round_idx * 7 + 3
        self.width = width
        self.label = f"box-{round_idx}"
        self.nested = {"even": round_idx % 2 == 0, "span": width}


def emit(kind: str, **payload: object) -> None:
    debugpy = sys.modules.get("debugpy")
    trace = sys.gettrace()
    monitoring = getattr(sys, "monitoring", None)
    body: dict[str, object] = {"kind": kind, **payload}
    if kind == "runtime":
        body.update(
            {
                "pid": os.getpid(),
                "python": sys.executable,
                "version": sys.version,
                "platform": sysconfig.get_platform(),
                "free_threaded": bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
                "gil_enabled": getattr(sys, "_is_gil_enabled", lambda: True)(),
                "debugger": (
                    None if debugpy is None else [debugpy.__file__, debugpy.__version__]
                ),
                "trace": None if trace is None else type(trace).__name__,
                "monitoring": (
                    [monitoring.get_tool(i) for i in range(6)] if monitoring else []
                ),
            }
        )
    print(PREFIX + json.dumps(body, sort_keys=True), flush=True)


def caught_probe(
    round_idx: int,
    items: list[int],
    table: dict[str, int],
    box: Box,
    scratch_scalar: int,
    scratch_items: list[int],
) -> int:
    try:
        raise ValueError(f"stress-{round_idx}")  # perf:caught_site
    except ValueError as exc:
        value = (
            len(exc.args[0]) + (items[0] & 7) + (box.tag & 3) + (table["key_00"] & 1)
        )
    _ = (scratch_scalar, scratch_items)
    return value


def leaf(
    round_idx: int,
    items: list[int],
    table: dict[str, int],
    box: Box,
    scratch_scalar: int,
    scratch_items: list[int],
) -> int:
    total = items[0] + items[-1] + table["key_03"] + box.tag  # perf:leaf_stop
    _ = (scratch_scalar, scratch_items)
    return total  # perf:leaf_return


def inner(
    round_idx: int,
    items: list[int],
    table: dict[str, int],
    box: Box,
    scratch_scalar: int,
    scratch_items: list[int],
) -> int:
    acc = 0
    for loop_idx in range(6):
        acc += (items[loop_idx] ^ loop_idx) & 31  # perf:loop_body
    leaf_val = leaf(  # perf:inner_call
        round_idx, items, table, box, round_idx + 3, [10, 20, 30]
    )
    _ = (scratch_scalar, scratch_items)
    return acc + leaf_val  # perf:inner_after


def middle(
    round_idx: int,
    items: list[int],
    table: dict[str, int],
    box: Box,
    scratch_scalar: int,
    scratch_items: list[int],
) -> int:
    caught = caught_probe(  # perf:middle_stop
        round_idx, items, table, box, round_idx, [10, 20, 30]
    )
    nested = inner(  # perf:middle_call
        round_idx, items, table, box, round_idx + 2, [10, 20, 30]
    )
    _ = (scratch_scalar, scratch_items)
    return caught + nested  # perf:middle_after


def outer(
    round_idx: int,
    width: int,
    items: list[int],
    table: dict[str, int],
    box: Box,
    scratch_scalar: int,
    scratch_items: list[int],
) -> int:
    items = [round_idx * 100 + index for index in range(width)]
    table = {f"key_{index:02d}": round_idx + index for index in range(16)}
    box = Box(round_idx, width)
    cold = 0
    if round_idx < 0:
        cold += 1  # perf:cold_0
        cold += 2  # perf:cold_1
        cold += 3  # perf:cold_2
        cold += 4  # perf:cold_3
        cold += 5  # perf:cold_4
        cold += 6  # perf:cold_5
        cold += 7  # perf:cold_6
        cold += 8  # perf:cold_7
    cold += round_idx & 0  # perf:outer_stop
    combined = middle(  # perf:outer_call
        round_idx, items, table, box, round_idx + 1, [10, 20, 30]
    )
    _ = (scratch_scalar, scratch_items)
    return cold + combined  # perf:outer_after


def run_workload(
    rounds: int,
    width: int,
    round_idx: int,
    items: list[int],
    table: dict[str, int],
    box: Box,
    scratch_scalar: int,
    scratch_items: list[int],
) -> dict[str, int]:
    worker_ready = threading.Barrier(2, timeout=30)
    worker_stop = threading.Event()

    def background_worker() -> None:
        worker_ready.wait()
        ticks = 0
        while not worker_stop.wait(0.01):
            ticks += 1

    worker = threading.Thread(target=background_worker, name="stress-worker-0")
    worker.start()
    worker_ready.wait()
    checksum = 0
    try:
        for round_idx in range(rounds):
            checksum += outer(  # perf:round_dispatch
                round_idx, width, items, table, box, round_idx, [10, 20, 30]
            )
        checksum += width  # perf:final_anchor
    finally:
        worker_stop.set()
        worker.join(timeout=10)
        if worker.is_alive():
            raise RuntimeError("Background stress worker did not join")
    _ = (items, table, box, scratch_scalar, scratch_items)
    return {"rounds": rounds, "width": width, "checksum": checksum}


def expected_checksum(rounds: int, width: int) -> int:
    total = 0
    for round_idx in range(rounds):
        items = [round_idx * 100 + index for index in range(width)]
        table = {f"key_{index:02d}": round_idx + index for index in range(16)}
        tag = round_idx * 7 + 3
        caught = (
            len(f"stress-{round_idx}")
            + (items[0] & 7)
            + (tag & 3)
            + (table["key_00"] & 1)
        )
        acc = sum((items[loop_idx] ^ loop_idx) & 31 for loop_idx in range(6))
        leaf_val = items[0] + items[-1] + table["key_03"] + tag
        total += caught + acc + leaf_val
    return total + width


def main() -> None:
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    width = int(sys.argv[2]) if len(sys.argv) > 2 else 64
    emit("runtime")
    outcome = run_workload(
        rounds,
        width,
        0,
        list(range(width)),
        {f"key_{index:02d}": index for index in range(16)},
        Box(0, width),
        0,
        [10, 20, 30],
    )
    emit("result", **outcome)


if __name__ == "__main__":
    main()
