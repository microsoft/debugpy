# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

import io
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import urllib.request
import venv

import psutil
import pytest

from benchmarks import ci, compare, sessions, statistics, stress, workload
from benchmarks.dap import Client, DAPError, read_message
from benchmarks.process import Job, ProcessTree, SUPPORTED_PLATFORMS


ROOT = Path(__file__).resolve().parents[2]
windows = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Requires Windows Job Objects",
)
posix = pytest.mark.skipif(
    sys.platform not in ("linux", "darwin"), reason="POSIX sessions"
)
POSIX_CPU_SCOPES = {
    "linux": "contained_tree",
    "darwin": "root_and_waited_descendants",
}


def packet(message):
    body = json.dumps(message, ensure_ascii=False).encode("utf-8")
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


def test_dap_byte_framing_and_short_reads():
    class ShortReads(io.BytesIO):
        def read(self, size=-1):
            return super().read(min(size, 2))

    message = {"seq": 1, "type": "event", "event": "\u03bb"}
    assert read_message(ShortReads(packet(message))) == message


@pytest.mark.parametrize(
    "data",
    [
        b"Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}",
        b"Content-Length: -1\r\n\r\n",
        b"Content-Length: 16777217\r\n\r\n",
        b"Content-Length: 2\r\n\r\n[}",
        b"Other: 2\r\n\r\n{}",
    ],
)
def test_dap_rejects_malformed_frames(data):
    with pytest.raises(DAPError):
        read_message(io.BytesIO(data))


def test_dap_rejects_truncated_body():
    with pytest.raises(EOFError, match="inside"):
        read_message(io.BytesIO(b"Content-Length: 3\r\n\r\n{}"))


def test_dap_correlates_out_of_order_responses_and_keeps_events():
    transcript = []
    incoming = io.BytesIO(
        b"".join(
            packet(message)
            for message in [
                {"seq": 1, "type": "event", "event": "initialized"},
                {
                    "seq": 2,
                    "type": "response",
                    "request_seq": 2,
                    "command": "second",
                    "success": True,
                    "body": {"value": 2},
                },
                {
                    "seq": 3,
                    "type": "response",
                    "request_seq": 1,
                    "command": "first",
                    "success": True,
                    "body": {"value": 1},
                },
            ]
        )
    )
    sink = io.BytesIO()
    client = Client(incoming, sink, 1, transcript)
    try:
        first, _ = client.send("first", {"value": "\u03bb"})
        second, _ = client.send("second")
        body, _, wire_bytes = client.response_with_size(first, "first")
        assert body == {"value": 1}
        assert wire_bytes == len(
            json.dumps(
                {
                    "seq": 3,
                    "type": "response",
                    "request_seq": 1,
                    "command": "first",
                    "success": True,
                    "body": {"value": 1},
                },
                ensure_ascii=False,
            ).encode("utf-8")
        )
        assert client.response(second, "second")[0] == {"value": 2}
        assert client.event("initialized")[0] == {}
        assert read_message(io.BytesIO(sink.getvalue()))["arguments"] == {
            "value": "\u03bb"
        }
        assert len(transcript) == 5
        assert all(record["body_bytes"] > 0 for record in transcript)
    finally:
        client.reader.join(1)
        assert not client.reader.is_alive()


def test_dap_timeout_does_not_leave_reader_running():
    release = threading.Event()

    class BlockingReader:
        def readline(self, _):
            assert release.wait(5)
            return b""

    client = Client(BlockingReader(), io.BytesIO(), 0.02, [])
    try:
        with pytest.raises(TimeoutError, match="initialized"):
            client.event("initialized")
    finally:
        release.set()
        client.reader.join(1)
        assert not client.reader.is_alive()


@pytest.mark.parametrize(
    "message",
    [
        {
            "seq": 1,
            "type": "response",
            "request_seq": 1,
            "command": "initialize",
            "success": False,
            "message": "deliberately rejected",
        },
        {"seq": 1, "type": "request", "command": "runInTerminal"},
    ],
)
def test_dap_failure_is_not_a_measurement(message):
    client = Client(io.BytesIO(packet(message)), io.BytesIO(), 1, [])
    try:
        with pytest.raises(DAPError):
            client.request("initialize")
    finally:
        client.reader.join(1)
        assert not client.reader.is_alive()


@pytest.mark.parametrize(
    ("version", "final_notification", "succeeds"),
    [("1.8.22", True, True), ("1.8.22", False, False), ("2", False, True)],
)
def test_dap_stdio_disconnect_requires_fresh_notification_only_for_legacy_release(
    version, final_notification, succeeds
):
    # Emulate an earlier notification still in the queue when disconnect starts.
    messages = [
        {
            "seq": 1,
            "type": "event",
            "event": "output",
            "body": {
                "category": "telemetry",
                "output": "debugpy",
                "data": {"packageVersion": version},
            },
        },
        {"seq": 2, "type": "event", "event": "debugpySockets"},
        {
            "seq": 3,
            "type": "response",
            "request_seq": 1,
            "command": "disconnect",
            "success": True,
        },
    ]
    if final_notification:
        messages.append({"seq": 4, "type": "event", "event": "debugpySockets"})
    writer = io.BytesIO()
    client = Client(io.BytesIO(b"".join(map(packet, messages))), writer, 1, [])
    try:
        if succeeds:
            client.disconnect_stdio()
            assert writer.closed
        else:
            with pytest.raises(DAPError, match="event debugpySockets"):
                client.disconnect_stdio()
            assert not writer.closed
    finally:
        client.reader.join(1)
        assert not client.reader.is_alive()


@pytest.mark.parametrize("name", compare.WORKLOADS)
@pytest.mark.parametrize("iterations", [15, 16, 255, 256, 257])
def test_workload_checksums(name, iterations):
    assert getattr(workload, name)(iterations) == compare.expected_value(
        name, iterations
    )


def output_markers():
    return [
        {
            "kind": "ready",
            "workload": "calls",
            "iterations": 16,
            "mode": "plain",
            "python": sys.executable,
            "debugger": None,
        },
        {"kind": "checkpoint", "at_ns": 10},
        {"kind": "resumed", "at_ns": 20},
        {
            "kind": "result",
            "workload": "calls",
            "iterations": 16,
            "value": 16,
            "start_ns": 30,
            "end_ns": 40,
            "execution_ns": 10,
            "inspection_guard": [2, 3, 4],
            "step_guard": 17,
        },
    ]


def marker_output(markers):
    return "\n".join(compare.PREFIX + json.dumps(marker) for marker in markers) + "\n"


def test_output_correctness_and_plain_import_gate():
    markers = output_markers()
    assert (
        compare.validate_output(
            marker_output(markers), None, sys.executable, "plain", "calls", 16
        )
        == markers
    )
    markers[0]["debugger"] = {"path": "unexpected", "version": "2"}
    with pytest.raises(DAPError, match="Plain Python imported"):
        compare.validate_output(
            marker_output(markers), None, sys.executable, "plain", "calls", 16
        )


@pytest.mark.parametrize("change", ["checksum", "duration", "order", "stdout"])
def test_output_rejects_semantic_or_timing_failures(change):
    markers = output_markers()
    if change == "checksum":
        markers[-1]["value"] = 15
    elif change == "duration":
        markers[-1]["execution_ns"] = 11
    elif change == "order":
        markers[1], markers[2] = markers[2], markers[1]
    output = marker_output(markers)
    if change == "stdout":
        output += "unexpected output\n"
    with pytest.raises(DAPError):
        compare.validate_output(output, None, sys.executable, "plain", "calls", 16)


def test_incorrect_stop_and_stack_are_rejected():
    line = compare.marker_lines()["breakpoint"]
    body = {
        "stackFrames": [
            {
                "id": 1,
                "name": "main",
                "line": line,
                "source": {"path": str(compare.WORKLOAD)},
            },
            {
                "id": 2,
                "name": "<module>",
                "line": 999,
                "source": {"path": str(compare.WORKLOAD)},
            },
        ]
    }
    assert compare.validate_stack(body, line)[0] == 1
    with pytest.raises(DAPError, match="Incorrect logical"):
        compare.validate_stack(body, line + 1)
    body["stackFrames"][0]["source"]["path"] = str(ROOT / "wrong.py")
    with pytest.raises(DAPError):
        compare.validate_stack(body, line)


@pytest.mark.parametrize("bad_page", [False, True])
@pytest.mark.parametrize("scope_name", ["Locals", "local"])
def test_inspection_requires_equivalent_paged_values(bad_page, scope_name):
    class Inspector:
        def request(self, command, arguments):
            if command == "scopes":
                return {"scopes": [{"name": scope_name, "variablesReference": 100}]}, 1
            if arguments["variablesReference"] == 100:
                return {
                    "variables": [
                        {"name": "iterations", "value": "16"},
                        {"name": "items", "variablesReference": 200},
                    ]
                }, 1
            assert arguments == {
                "variablesReference": 200,
                "filter": "indexed",
                "start": 2,
                "count": 3,
            }
            return {
                "variables": [
                    {"name": f"[{index}]", "value": str(index + int(bad_page))}
                    for index in (2, 3, 4)
                ]
            }, 1

    if bad_page:
        with pytest.raises(DAPError, match="Incorrect paged"):
            compare.inspect(Inspector(), 1, 16, {})
    else:
        assert compare.inspect(Inspector(), 1, 16, {})["iterations"] == 16


def test_environment_removes_inherited_debugger_and_python_overrides(monkeypatch):
    monkeypatch.setenv("DEBUGPY_USE_SETTRACE", "1")
    monkeypatch.setenv("PYDEVD_USE_CYTHON", "NO")
    monkeypatch.setenv("PYTHONPATH", "wrong")
    monkeypatch.setenv("PYTHONTRACEMALLOC", "10")
    cell = compare.Cell("candidate", ROOT / "src")
    clean = compare.environment(cell)
    assert "DEBUGPY_USE_SETTRACE" not in clean
    assert "PYDEVD_USE_CYTHON" not in clean
    assert "PYTHONTRACEMALLOC" not in clean
    assert clean["PYTHONPATH"] == str(cell.root)
    assert compare.environment(cell, "settrace")["DEBUGPY_USE_SETTRACE"] == "1"
    assert "PYTHONPATH" not in compare.environment()


def test_bootstrap_ratios_and_decisions():
    baseline, candidate = [100] * 25, [140] * 25
    summary = statistics.summarize(baseline)
    assert summary["median_ci95_ns"] == [100, 100]
    comparison = statistics.ratio(baseline, candidate)
    assert comparison == {
        "median_ratio": 1.4,
        "ci95": [1.4, 1.4],
        "median_difference_ns": 40,
        "difference_ci95_ns": [40, 40],
    }
    settings = {
        "slowdown": 1.1,
        "minimum_effect_ns": 10,
        "max_spread": 0.2,
        "controls_stable": True,
    }
    assert (
        statistics.verdict(baseline, candidate, comparison, **settings) == "regression"
    )
    settings["minimum_effect_ns"] = 50
    assert (
        statistics.verdict(baseline, candidate, comparison, **settings)
        == "within_threshold"
    )
    settings["controls_stable"] = False
    assert (
        statistics.verdict(baseline, candidate, comparison, **settings)
        == "unstable_controls"
    )
    settings["controls_stable"] = True
    assert (
        statistics.verdict(baseline[:3], candidate[:3], comparison, **settings)
        == "insufficient_samples"
    )
    noisy = [10, 100, 1000] * 10
    assert (
        statistics.verdict(noisy, candidate, comparison, **settings)
        == "unstable_samples"
    )


@pytest.mark.parametrize("effect_boundary", [False, True])
def test_threshold_straddling_interval_is_inconclusive(effect_boundary):
    baseline = [100_000_000] * 25
    if effect_boundary:
        candidate = [100_500_000] * 10 + [101_000_000] * 5 + [101_500_000] * 10
        slowdown = 1.001
    else:
        candidate = [107_000_000] * 10 + [112_000_000] * 5 + [117_000_000] * 10
        slowdown = 1.1
    comparison = statistics.ratio(baseline, candidate)
    if effect_boundary:
        assert comparison["difference_ci95_ns"][0] < 1_000_000
        assert comparison["difference_ci95_ns"][1] > 1_000_000
    else:
        assert comparison["ci95"][0] < slowdown < comparison["ci95"][1]
    assert (
        statistics.verdict(
            baseline,
            candidate,
            comparison,
            slowdown=slowdown,
            minimum_effect_ns=1_000_000,
            max_spread=0.2,
            controls_stable=True,
        )
        == "inconclusive_interval"
    )


@pytest.mark.parametrize(
    "platform,candidate_time,samples,expected_exit",
    [
        ("win32", 140_000_000, 20, 2),
        ("win32", 100_000_000, 20, 0),
        ("linux", 100_000_000, 20, 0),
        ("darwin", 100_000_000, 20, 0),
        ("win32", 100_000_000, 3, 3),
    ],
)
def test_cli_check_and_versioned_raw_report(
    monkeypatch, tmp_path, platform, candidate_time, samples, expected_exit
):
    cells = []
    for label in ("baseline", "candidate"):
        root = tmp_path / label
        (root / "debugpy").mkdir(parents=True)
        (root / "debugpy" / "__init__.py").write_text("# test package\n")
        cells.append(root)

    if platform == "win32":
        resources = {
            "status": "collected",
            "user_cpu_100ns": 500_000,
            "kernel_cpu_100ns": 0,
            "total_processes": 2,
            "active_processes": 0,
            "terminated_processes": 0,
            "peak_job_memory_bytes": 1_000_000,
        }
    else:
        resources = {
            "status": "collected",
            "cpu_time_ns": 50_000_000,
            "cpu_scope": POSIX_CPU_SCOPES[platform],
        }

    def run(python, cell, name, iterations, mode, **kwargs):
        value = candidate_time if cell and cell.label == "candidate" else 100_000_000
        return {
            "cell": "plain" if cell is None else cell.label,
            "mode": mode,
            "workload": name,
            "iterations": iterations,
            "status": "passed",
            "metrics_ns": {"execution": value},
            "correctness": {"passed": True},
            "markers": [
                {
                    "python_version": "test build",
                    "debugger": None
                    if cell is None
                    else {"path": str(cell.package), "version": cell.label},
                }
            ],
            "transcript": [],
            "cleanup": {"complete": True},
            "resources": resources,
            "failure": None,
        }

    monkeypatch.setattr(compare, "run_sample", run)
    monkeypatch.setattr(
        compare,
        "sys",
        SimpleNamespace(
            platform=platform,
            executable=sys.executable,
            version=sys.version,
            version_info=sys.version_info,
            stderr=sys.stderr,
        ),
    )
    output = tmp_path / "report.json"
    code = compare.main(
        [
            "--baseline",
            str(cells[0]),
            "--candidate",
            str(cells[1]),
            "--output",
            str(output),
            "--samples",
            str(samples),
            "--warmups",
            "1",
            "--iterations",
            "1",
            "--workloads",
            "calls",
            "--modes",
            "attached",
            "--check",
        ]
    )
    assert code == expected_exit
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["schema_version"] == 2
    assert report["resources"] == {
        "source": "windows_job" if platform == "win32" else "posix_wait4",
        "scope": "sample",
    }
    assert len(report["samples"]) == 4 * (samples + 1)
    assert all(sample["resources"] == resources for sample in report["samples"])
    for label, root in zip(("baseline", "candidate"), cells):
        identity = report["identities"][label]
        assert identity["package"] == str(root / "debugpy" / "__init__.py")
        assert identity["version"] == label
        assert identity["python_build"] == "test build"
        assert identity["source_unchanged"]
    assert sum(sample["phase"] == "warmup" for sample in report["samples"]) == 4
    assert report["configuration_order"][0]["control_position"] == "before"
    assert report["configuration_order"][-1]["control_position"] == "after"
    row = next(row for row in report["summary"] if row["cell"] == "candidate")
    assert row["over_plain"]["median_ratio"] == candidate_time / 100_000_000
    assert row["over_baseline"]["median_ratio"] == candidate_time / 100_000_000
    with pytest.raises(SystemExit, match="overwrite"):
        compare.main(
            [
                "--baseline",
                str(cells[0]),
                "--candidate",
                str(cells[1]),
                "--output",
                str(output),
            ]
        )


def test_cli_rejects_unsupported_driver(monkeypatch, tmp_path):
    monkeypatch.setattr(compare, "sys", SimpleNamespace(version_info=(3, 9)))
    output = tmp_path / "report.json"
    with pytest.raises(SystemExit, match="require Python 3.10 or later"):
        compare.main(["--baseline", str(ROOT / "src"), "--output", str(output)])
    assert not output.exists()


def test_cli_rejects_unsupported_workload_interpreter(monkeypatch, tmp_path):
    monkeypatch.setattr(
        compare,
        "sys",
        SimpleNamespace(
            platform="win32",
            executable=sys.executable,
            version_info=sys.version_info,
        ),
    )
    original_run = compare.subprocess.run

    def run_as_unsupported_python(command, **kwargs):
        return original_run(
            [
                *command[:-1],
                "import sys; sys.version_info = (3, 9); " + command[-1],
            ],
            **kwargs,
        )

    monkeypatch.setattr(compare.subprocess, "run", run_as_unsupported_python)
    output = tmp_path / "report.json"
    with pytest.raises(SystemExit, match="require Python 3.10 or later"):
        compare.main(["--baseline", str(ROOT / "src"), "--output", str(output)])
    assert not output.exists()


def test_workload_rejects_unsupported_python(monkeypatch):
    monkeypatch.setattr(workload, "sys", SimpleNamespace(version_info=(3, 9)))
    with pytest.raises(SystemExit, match="require Python 3.10 or later"):
        workload.main()


@windows
def test_job_contains_venv_launcher_and_interpreter(monkeypatch, tmp_path):
    env_dir = tmp_path / "test venv"
    venv.EnvBuilder(with_pip=False).create(env_dir)
    python = env_dir / "Scripts" / "python.exe"
    script = tmp_path / "actor.py"
    script.write_text(
        "import os, sys\nprint(os.getpid(), flush=True)\nsys.stdin.read()\n",
        encoding="utf-8",
    )
    assign = Job.assign

    def assign_after_launcher_has_a_chance_to_spawn(job, pid):
        launcher = psutil.Process(pid)
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline and not launcher.children():
            time.sleep(0.01)
        assign(job, pid)

    monkeypatch.setattr(Job, "assign", assign_after_launcher_has_a_chance_to_spawn)
    tree = ProcessTree(python, script, [], compare.environment(), tmp_path)
    with tree:
        try:
            interpreter_pid = int(tree.process.stdout.readline())
            contained = tree.job.active()
        finally:
            tree.process.stdin.close()
        assert tree.wait(10) == 0
    assert interpreter_pid != tree.process.pid
    assert contained == 2


@windows
def test_job_assignment_failure_cleans_suspended_root(monkeypatch, tmp_path):
    script = tmp_path / "actor.py"
    marker = tmp_path / "must-not-exist"
    script.write_text(f"open({str(marker)!r}, 'w').close()", encoding="utf-8")
    tree = ProcessTree(sys.executable, script, [], compare.environment(), tmp_path)

    def reject(self, pid):
        raise OSError("deliberate assignment failure")

    monkeypatch.setattr(Job, "assign", reject)
    with pytest.raises(OSError, match="deliberate assignment"):
        with tree:
            pytest.fail("uncontained actor was released")
    assert not marker.exists()
    assert tree.process.poll() is not None
    assert tree.cleanup["complete"] and tree.cleanup["forced"]
    assert tree.resources["status"] == "not_collected"
    assert set(tree.resources) == {"status", "reason"}


@windows
def test_job_resources_include_exited_child(tmp_path):
    allocation_bytes = 32 * 1024 * 1024
    script = tmp_path / "actor.py"
    script.write_text(
        f"""\
import subprocess
import sys
import time

if len(sys.argv) > 1:
    block = bytearray({allocation_bytes})
    for i in range(0, len(block), 4096):
        block[i] = 1
    print("allocated", flush=True)
    sys.stdin.readline()
    del block
    print("released", flush=True)
    sys.stdin.readline()
    deadline = time.process_time_ns() + 200_000_000
    while time.process_time_ns() < deadline:
        pass
else:
    # Keep a root allocation alive to distinguish the job peak from a process peak.
    root_block = bytearray(8 * 1024 * 1024)
    print("ready", flush=True)
    sys.stdin.readline()
    subprocess.run([sys.executable, __file__, "child"], check=True)
    print(time.process_time_ns(), flush=True)
""",
        encoding="utf-8",
    )
    tree = ProcessTree(
        sys._base_executable, script, [], compare.environment(), tmp_path
    )
    messages = queue.Queue()

    def read_stdout():
        for line in tree.process.stdout:
            messages.put(line.strip())

    with tree:
        tree.start_reader(read_stdout, "job-resource-stdout")
        assert messages.get(timeout=10) == b"ready"
        before = tree.job.resources()
        tree.process.stdin.write(b"\n")
        assert messages.get(timeout=10) == b"allocated"
        allocated = tree.job.resources()
        tree.process.stdin.write(b"\n")
        assert messages.get(timeout=10) == b"released"
        released = tree.job.resources()
        tree.process.stdin.write(b"\n")
        root_cpu_ns = int(messages.get(timeout=10))
        assert tree.wait(10) == 0

    resources = tree.resources
    assert resources["status"] == "collected"
    assert before["total_processes"] == before["active_processes"] == 1
    assert allocated["total_processes"] == allocated["active_processes"] == 2
    assert released["active_processes"] == 2
    assert resources["total_processes"] == 2
    assert resources["active_processes"] == resources["terminated_processes"] == 0
    job_cpu_ns = 100 * (resources["user_cpu_100ns"] + resources["kernel_cpu_100ns"])
    assert job_cpu_ns - root_cpu_ns >= 100_000_000
    assert resources["user_cpu_100ns"] > before["user_cpu_100ns"]
    peak = allocated["peak_job_memory_bytes"]
    assert peak - before["peak_job_memory_bytes"] >= allocation_bytes
    assert released["peak_job_memory_bytes"] >= peak
    assert resources["peak_job_memory_bytes"] >= released["peak_job_memory_bytes"]
    assert tree.cleanup["complete"] and not tree.cleanup["forced"]


@windows
def test_microbenchmark_resource_readout_failure_is_diagnostic(monkeypatch):
    def fail_readout(self):
        raise OSError("deliberate resource query failure")

    monkeypatch.setattr(Job, "resources", fail_readout)
    sample = compare.run_sample(sys.executable, None, "calls", 32, "plain")
    assert sample["status"] == "passed", sample["failure"]
    assert sample["cleanup"]["complete"]
    assert sample["resources"] == {
        "status": "error",
        "error": {"type": "OSError", "message": "deliberate resource query failure"},
    }


@windows
@pytest.mark.parametrize("root_exits", [False, True])
def test_job_cleans_descendant_on_error_or_shutdown_timeout(tmp_path, root_exits):
    script = tmp_path / "actor.py"
    script.write_text(
        "import subprocess,sys,time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(child.pid, flush=True)\n" + ("" if root_exits else "time.sleep(60)\n"),
        encoding="utf-8",
    )
    tree = ProcessTree(sys.executable, script, [], compare.environment(), tmp_path)
    expected_error = (
        pytest.raises(TimeoutError, match=r"^Benchmark process tree did not exit\.$")
        if root_exits
        else pytest.raises(ValueError, match="^deliberate scenario failure$")
    )
    with expected_error, tree:
        child = psutil.Process(int(tree.process.stdout.readline()))
        if not root_exits:
            raise ValueError("deliberate scenario failure")
        # Reading the child's PID does not mean the root process has exited.
        assert tree.process.wait(timeout=10) == 0
        assert child.is_running()
        tree.wait(0.1)
    child.wait(timeout=3)
    assert tree.cleanup["complete"] and tree.cleanup["forced"]
    assert tree.process.poll() is not None
    assert tree.readers and all(not reader.is_alive() for reader in tree.readers)


@windows
@pytest.mark.parametrize("backend", ["default", "settrace"])
@pytest.mark.parametrize("dependency_state", ["cold", "preloaded", "unavailable"])
def test_listening_prepares_process_names(pyfile, backend, dependency_state):
    @pyfile
    def actor():
        import faulthandler
        import json
        import sys
        import threading

        sys.path.insert(0, sys.argv[2])
        from benchmarks.workload import calls

        faulthandler.dump_traceback_later(4, repeat=True)
        state = sys.argv[1]
        assert "multiprocessing" not in sys.modules
        if state == "preloaded":
            import multiprocessing

            multiprocessing.current_process().name = "preloaded-worker"

        imports = []
        daemon_imports = []
        unavailable = state == "unavailable"

        class ImportAudit:
            def find_spec(self, fullname, path=None, target=None):
                daemon = threading.current_thread().daemon
                if daemon:
                    daemon_imports.append(fullname)
                if fullname == "multiprocessing":
                    imports.append(daemon)
                    if unavailable:
                        raise ModuleNotFoundError(
                            "optional multiprocessing unavailable"
                        )

        sys.meta_path.insert(0, ImportAudit())
        import debugpy
        from debugpy.common import messaging
        from debugpy.server import process_name
        from debugpy.server.adapters import Adapter

        assert ("multiprocessing" in sys.modules) == (state == "preloaded")
        start = messaging.JsonMessageChannel.start

        def checked_start(channel):
            assert imports == [], imports
            module = sys.modules.get("multiprocessing")
            if state == "preloaded":
                assert module is not None and not module.__spec__._initializing
            else:
                assert module is None
            return start(channel)

        messaging.JsonMessageChannel.start = checked_start
        server_info = Adapter.debugpyServerInfo_request
        responses = []
        handled = threading.Event()

        def capture_info(adapter, request):
            assert threading.current_thread().daemon
            response = server_info(adapter, request)
            responses.append(response)
            handled.set()
            return response

        Adapter.debugpyServerInfo_request = capture_info
        debugpy.configure(subProcess=False)
        debugpy.listen(("127.0.0.1", 0))
        value = calls(32)
        assert value == 32
        assert handled.wait(10), "No real debugpyServerInfo request completed"
        assert not daemon_imports, daemon_imports
        assert imports == [], imports
        assert (
            responses[0]["process"].get("processName")
            == {
                "cold": "MainProcess",
                "preloaded": "preloaded-worker",
                "unavailable": "MainProcess",
            }[state]
        )

        if unavailable:
            process_name.set_multiprocessing_name_hint("hint-worker")
            assert process_name.get_process_names() == ("hint-worker", "hint-worker")
            assert imports == [], imports
            unavailable = False

        import multiprocessing

        multiprocessing.current_process().name = "renamed-worker"
        assert process_name.get_process_names() == ("renamed-worker", "renamed-worker")
        if state != "unavailable":
            multiprocessing.current_process().name = "MainProcess"
            process_name.set_execution_target("file", "first.py")
            assert process_name.get_process_names() == ("first.py", "MainProcess")
            process_name.set_execution_target("module", "second")
            assert process_name.get_process_names() == ("second", "MainProcess")

        faulthandler.cancel_dump_traceback_later()
        print(
            json.dumps({"result": value, "trace_installed": sys.gettrace() is not None})
        )

    tree = ProcessTree(
        sys.executable,
        actor,
        [dependency_state, ROOT],
        compare.environment(compare.Cell("candidate", ROOT / "src"), backend),
        ROOT,
    )
    stdout = bytearray()

    def read_stdout():
        while chunk := tree.process.stdout.read(65536):
            stdout.extend(chunk)

    try:
        with tree:
            tree.start_reader(read_stdout, "process-name-stdout")
            tree.wait(30)
    finally:
        diagnostics = json.dumps(
            {
                "root_exit_code": None
                if tree.process is None
                else tree.process.returncode,
                "stdout": stdout.decode("utf-8", errors="replace"),
                "stderr": tree.stderr.decode("utf-8", errors="replace"),
                "cleanup": tree.cleanup,
            },
            indent=2,
        )
        print(diagnostics)

    assert tree.process.returncode == 0, diagnostics
    assert tree.cleanup["complete"] and not tree.cleanup["forced"], diagnostics
    result = json.loads(stdout)
    assert result["result"] == 32
    if backend == "settrace":
        assert result["trace_installed"]


@pytest.mark.parametrize("backend", ["default", "settrace"])
@pytest.mark.parametrize("mode", ("plain", *compare.MODES))
@pytest.mark.skipif(
    sys.platform not in SUPPORTED_PLATFORMS, reason="Unsupported platform"
)
def test_neutral_driver_against_candidate(mode, backend):
    cell = None if mode == "plain" else compare.Cell("candidate", ROOT / "src")
    sample = compare.run_sample(
        sys.executable, cell, "calls", 32, mode, timeout=30, backend=backend
    )
    assert sample["status"] == "passed", json.dumps(sample, indent=2)
    assert sample["correctness"]["passed"]
    assert sample["cleanup"]["complete"] and not sample["cleanup"]["forced"]
    assert sample["metrics_ns"]["execution"] > 0
    resources = sample["resources"]
    assert resources["status"] == "collected"
    if sys.platform == "win32":
        assert resources["total_processes"] >= (
            3 if mode in ("attached", "unreachable", "interactive") else 1
        )
        assert resources["active_processes"] == 0
        assert resources["peak_job_memory_bytes"] > 0
    else:
        assert set(resources) == {"status", "cpu_time_ns", "cpu_scope"}
        cpu_time_ns = resources["cpu_time_ns"]
        assert isinstance(cpu_time_ns, int) and cpu_time_ns >= 0
        assert resources["cpu_scope"] == POSIX_CPU_SCOPES[sys.platform]
    if mode == "interactive":
        assert sample["correctness"]["inspection"]["page"] == [
            {"name": str(index), "value": str(index)} for index in (2, 3, 4)
        ]
        assert sample["metrics_ns"]["next"] > 0
        assert sample["metrics_ns"]["breakpoint_delivery"] > 0
        assert sample["metrics_ns"]["resume_delivery"] > 0


def test_failed_performance_sample_reports_diagnostics(monkeypatch):
    sample = {
        "status": "failed",
        "padding": "x" * 1000,
        "failure": {"type": "TimeoutExpired", "message": "workload timed out"},
        "stdout": "result marker",
    }
    monkeypatch.setattr(compare, "run_sample", lambda *args, **kwargs: sample)

    with pytest.raises(AssertionError) as exc:
        test_neutral_driver_against_candidate("listening", "settrace")

    assert "TimeoutExpired" in str(exc.value)
    assert "result marker" in str(exc.value)


@windows
@pytest.mark.parametrize("workload_fails", [False, True])
def test_resource_query_failure_preserves_sample(monkeypatch, workload_fails):
    def denied(job):
        raise PermissionError("deliberate resource query failure")

    monkeypatch.setattr(Job, "resources", denied)
    sample = compare.run_sample(
        sys.executable, None, "invalid" if workload_fails else "calls", 32, "plain"
    )
    assert sample["resources"] == {
        "status": "error",
        "error": {
            "type": "PermissionError",
            "message": "deliberate resource query failure",
        },
    }
    assert sample["cleanup"]["complete"] and not sample["cleanup"]["forced"]
    assert sample["correctness"]["passed"] == (not workload_fails)
    if workload_fails:
        assert sample["status"] == "failed"
        assert sample["failure"]["message"] == "Workload process failed."
    else:
        assert sample["status"] == "passed"
        assert sample["failure"] is None


@windows
@pytest.mark.parametrize("workload_fails", [False, True])
def test_directory_cleanup_error_preserves_sample(monkeypatch, workload_fails):
    class LockedDirectory(compare.tempfile.TemporaryDirectory):
        def cleanup(self):
            super().cleanup()
            raise PermissionError(13, "directory is in use", self.name, 32)

    monkeypatch.setattr(
        compare, "tempfile", SimpleNamespace(TemporaryDirectory=LockedDirectory)
    )
    sample = compare.run_sample(
        sys.executable, None, "invalid" if workload_fails else "calls", 32, "plain"
    )
    assert sample["status"] == "failed"
    assert sample["cleanup"]["complete"]
    assert sample["correctness"]["passed"] == (not workload_fails)
    error = sample["cleanup"]["directory_error"]
    assert "WinError 32" in error["message"]
    if workload_fails:
        assert sample["failure"]["message"] == "Workload process failed."
        assert "KeyError" in sample["stderr"]
    else:
        assert sample["failure"] == error
        assert sample["markers"][-1]["kind"] == "result"


def test_overfetch_is_visible_and_cannot_create_a_paging_speedup():
    class Overfetch:
        def request(self, command, arguments):
            if command == "scopes":
                return {"scopes": [{"name": "Locals", "variablesReference": 100}]}, 1
            if arguments["variablesReference"] == 100:
                return {
                    "variables": [
                        {"name": "iterations", "value": "16"},
                        {"name": "items", "variablesReference": 200},
                    ]
                }, 1
            return {
                "variables": [
                    {"name": f"{index:02}", "value": str(index)} for index in range(16)
                ]
                + [
                    {
                        "name": "special variables",
                        "value": "",
                        "variablesReference": 300,
                    }
                ]
            }, 1

    observation = compare.inspect(Overfetch(), -4, 16, {})
    assert observation["returned_indexed"] == 16
    assert observation["returned_total"] == 17
    assert not observation["paging_honored"]
    samples = []
    for cell, position in (
        ("plain", "before"),
        ("plain", "after"),
        ("baseline", None),
        ("candidate", None),
    ):
        for _ in range(20):
            metrics = {"execution": 100_000_000}
            if cell != "plain":
                metrics["variables_page"] = 1000 if cell == "candidate" else 10_000
            samples.append(
                {
                    "status": "passed",
                    "phase": "measurement",
                    "workload": "calls",
                    "mode": "plain" if cell == "plain" else "interactive",
                    "cell": cell,
                    "control_position": position,
                    "metrics_ns": metrics,
                    "correctness": {
                        "inspection": {
                            "paging_honored": cell != "baseline",
                        }
                    },
                }
            )
    rows, status = compare.build_summary(
        samples,
        {
            "workloads": ["calls"],
            "seed": 1,
            "max_spread": 0.2,
            "target_seconds": 0.1,
            "slowdown": 1.1,
            "minimum_effect_ms": 1,
        },
    )
    assert status == "inconclusive"
    page = next(
        row
        for row in rows
        if row["cell"] == "candidate" and row["metric"] == "variables_page"
    )
    assert page["verdict"] == "non_equivalent_work"
    assert "over_baseline" not in page


def test_report_only_marker_overhead_does_not_gate_check():
    samples = []
    for cell, position in (
        ("plain", "before"),
        ("plain", "after"),
        ("baseline", None),
        ("candidate", None),
    ):
        for index in range(20):
            metrics = {"execution": 100_000_000}
            if cell != "plain":
                metrics["marker_overhead"] = (
                    10_000 if cell == "baseline" or index % 2 == 0 else 20_000
                )
            samples.append(
                {
                    "status": "passed",
                    "phase": "measurement",
                    "workload": "calls",
                    "mode": "plain" if cell == "plain" else "attached",
                    "cell": cell,
                    "control_position": position,
                    "metrics_ns": metrics,
                    "correctness": {},
                }
            )

    rows, status = compare.build_summary(
        samples,
        {
            "workloads": ["calls"],
            "seed": 1,
            "max_spread": 0.2,
            "target_seconds": 0.1,
            "slowdown": 1.1,
            "minimum_effect_ms": 1,
        },
    )

    assert status == "within_threshold"
    marker = next(
        row
        for row in rows
        if row["cell"] == "candidate" and row["metric"] == "marker_overhead"
    )
    assert marker["over_baseline"]["median_difference_ns"] == 5_000
    assert "verdict" not in marker


@posix
@pytest.mark.parametrize("failure", ["timeout", "cancel", "error"])
def test_posix_owns_new_group_even_after_root_exits(tmp_path, failure):
    child_script = tmp_path / "child.py"
    child_script.write_text(
        "import os,sys,time\nos.setpgrp()\n"
        "parent = int(sys.argv[1])\n"
        "while os.getppid() == parent:\n    time.sleep(0.01)\n"
        "print(os.getpid(), flush=True)\ntime.sleep(60)\n",
        encoding="utf-8",
    )
    root = tmp_path / "root.py"
    root.write_text(
        "import os,subprocess,sys\n"
        "subprocess.Popen([sys.executable, sys.argv[1], str(os.getpid())])\n",
        encoding="utf-8",
    )
    child_pid = []
    ready = threading.Event()
    tree = ProcessTree(
        sys.executable, root, [child_script], compare.environment(), tmp_path
    )

    def observe():
        process = tree.process
        assert process is not None
        line = process.stdout.readline()
        if line:
            child_pid.append(int(line))
        ready.set()

    error = {
        "timeout": subprocess.TimeoutExpired,
        "cancel": KeyboardInterrupt,
        "error": RuntimeError,
    }[failure]
    child = None
    with pytest.raises(error):
        with tree:
            tree.start_reader(observe, "observe-group")
            assert ready.wait(10) and child_pid
            child = psutil.Process(child_pid[0])
            assert child.is_running()
            if failure == "timeout":
                tree.wait(0.1)
            else:
                raise error
    assert child is not None
    child.wait(timeout=5)
    assert tree.cleanup["complete"] and tree.cleanup["forced"]
    assert tree.cleanup["containment"] == "posix_session"
    assert tree.process is not None and tree.process.returncode == 0


@pytest.mark.skipif(
    sys.platform not in SUPPORTED_PLATFORMS, reason="Unsupported platform"
)
@pytest.mark.parametrize("measure_resources", [True, pytest.param(False, marks=posix)])
def test_resource_accounting_keeps_short_lived_child_cpu(tmp_path, measure_resources):
    root = tmp_path / "root.py"
    root.write_text(
        "import subprocess,sys\n"
        "subprocess.run([sys.executable, '-c', "
        "'import time; end=time.process_time()+0.12\\n"
        "while time.process_time()<end: pass'], check=True)\n",
        encoding="utf-8",
    )
    tree = ProcessTree(
        sys.executable,
        root,
        [],
        compare.environment(),
        tmp_path,
        measure_resources=measure_resources,
    )
    with tree:
        assert tree.wait(15) == 0
    assert tree.cleanup["complete"] and not tree.cleanup["forced"]
    resources = tree.session_resources
    raw = tree.resources
    assert raw["status"] == "collected"
    if sys.platform == "win32":
        assert resources["cpu_time_ns"] >= 100_000_000
        assert resources["cpu_scope"] == "contained_tree"
        assert (
            resources["cpu_time_ns"]
            == (raw["user_cpu_100ns"] + raw["kernel_cpu_100ns"]) * 100
        )
        assert resources["total_processes"] == raw["total_processes"] >= 2
        assert resources["peak_job_commit_bytes"] == raw["peak_job_memory_bytes"] > 0
    else:
        assert raw["cpu_time_ns"] >= 100_000_000
        assert raw["cpu_scope"] == POSIX_CPU_SCOPES[sys.platform]
        if measure_resources:
            assert raw == {"status": "collected", **resources}
        else:
            assert not resources


@pytest.mark.parametrize(
    ("marker", "offset", "wrong_source"),
    [
        pytest.param("pause_ready", 0, False, id="ready-marker"),
        pytest.param("pause", 0, False, id="wait-loop"),
        pytest.param("pause_ready", -1, False, id="before-marker"),
        pytest.param("pause", 1, False, id="after-loop"),
        pytest.param("pause_ready", 0, True, id="wrong-source"),
    ],
)
def test_cli_pause_validates_ready_region(
    tmp_path, monkeypatch, marker, offset, wrong_source
):
    app = (sessions.FIXTURES / "session_app.py").resolve()
    worker = app.with_name("session_worker.py")
    frame = {
        "id": 17,
        "line": sessions.lines(app)[marker] + offset,
        "source": {"path": str(worker if wrong_source else app)},
    }
    requests = {
        "threads": {"threads": [{"id": 7, "name": "MainThread"}]},
        "continue": {},
    }
    responses = {
        (1, "pause"): ({}, 20),
        (2, "stackTrace"): ({"stackFrames": [frame]}, 40),
    }
    events = {"stopped": ({"reason": "pause", "threadId": 7}, 25)}
    client = SimpleNamespace(
        request=lambda command, args=None: (requests[command], 1),
        send=lambda command, args: {"pause": (1, 10), "stackTrace": (2, 30)}[command],
        response=lambda seq, command: responses[seq, command],
        event=events.__getitem__,
    )
    sample = {"actions_ns": {}, "stacks": [], "step_out_landings": []}
    journey = sessions.Journey(SimpleNamespace(cwd=tmp_path), client, sample)
    monkeypatch.setattr(journey, "launch", lambda *_: 0)
    monkeypatch.setattr(journey, "wait_marker", lambda _: {"kind": "idle"})
    monkeypatch.setattr(journey, "end", lambda **_: None)

    # Skip the breakpoint rounds to exercise only the pause path.
    args = (journey, app, worker, "cli", (0, 0, 16), False)
    release = tmp_path / "release"
    if offset or wrong_source:
        with pytest.raises(DAPError, match="Wrong logical stop"):
            sessions.cli(*args)
        assert not release.exists()
    else:
        sessions.cli(*args)
        assert sample["actions_ns"]["pause_to_stack"] == [30]
        assert release.is_file()


@pytest.mark.skipif(
    sys.platform not in SUPPORTED_PLATFORMS, reason="Unsupported platform"
)
def test_everyday_session_against_candidate():
    import debugpy

    cell = compare.Cell("candidate", Path(debugpy.__file__).resolve().parents[1])
    sample = sessions.run_sample(
        sys.executable, cell, "cli", (2, 4, 16), timeout=25, resources=True
    )
    assert sample["status"] == "passed", json.dumps(sample, indent=2)
    assert sample["results"]["debuggee"]["checksum"] == 42
    assert len(sample["actions_ns"]["next_to_stack_deep"]) == 2
    assert sum(frame["file"] == "session_worker.py" for frame in sample["stacks"]) == 2
    assert len(sample["actions_ns"]["step_out_to_after_call_deep"]) == 2
    assert sample["actions_ns"]["pause_to_stack"]
    assert [item["phase"] for item in sample["resource_snapshots"]] == [
        "baseline",
        "suspended",
        "suspended",
        "idle",
    ]
    assert "retained_rss_bytes" in sample["resources"]
    assert "retained_handles_or_fds" in sample["resources"]
    (resources,) = sample["resources"]["trees"]
    assert resources["cpu_time_ns"] > 0
    assert resources["cpu_scope"] in {"contained_tree", "root_and_waited_descendants"}


@pytest.mark.skipif(
    sys.platform not in SUPPORTED_PLATFORMS, reason="Unsupported platform"
)
def test_web_fixture_serves_without_reverse_dns(tmp_path):
    import debugpy

    fixture = sessions.FIXTURES / "integration_app.py"
    bootstrap = """
import runpy, socket, sys
from pathlib import Path

def reject_lookup(host=""):
    raise AssertionError(f"Unexpected reverse lookup for {host}")

socket.getfqdn = reject_lookup
fixture = sys.argv.pop(1)
sys.path.insert(0, str(Path(fixture).parent))
runpy.run_path(fixture, run_name="__main__")
"""
    cell = compare.Cell("candidate", Path(debugpy.__file__).resolve().parents[1])
    tree = ProcessTree(
        sys.executable,
        "-c",
        [bootstrap, fixture, "web"],
        compare.environment(cell),
        tmp_path,
    )
    with tree:
        endpoints = queue.Queue()
        sessions.read_stdout(tree, [], endpoints)
        port = endpoints.get(timeout=25)
        if isinstance(port, int):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(
                f"http://127.0.0.1:{port}/order/10", timeout=10
            ) as response:
                assert json.load(response) == {"total": 32}
    assert isinstance(port, int), (
        f"{port}: {tree.stderr.decode('utf-8', errors='replace')}"
    )


def test_session_summaries_do_not_pool_actions_or_compare_different_work():
    samples = []
    for pair in range(3):
        for label in ("baseline", "candidate"):
            candidate = label == "candidate"
            samples.append(
                {
                    "scenario": "cli",
                    "shape": (2, 0, 16),
                    "phase": "measurement",
                    "pair": pair,
                    "cell": label,
                    "status": "passed",
                    "actions_ns": {
                        "next_to_stack": [2, 6] if candidate else [4, 12],
                        "variables_page": [2],
                        "stepOut_to_stack": [10],
                    },
                    "runtimes": {"debuggee": {"gil_enabled": True}},
                    "results": {"debuggee": {"gil_enabled": True}},
                    "pages": [{"paging_honored": candidate}],
                    "step_out_landings": ["after_call" if candidate else "call"],
                }
            )
    rows = {row["metric"]: row for row in sessions.summarize(samples, seed=3)}
    assert rows["next_to_stack"]["candidate"]["count"] == 3
    assert rows["next_to_stack"]["candidate"]["median_ns"] == 4
    assert rows["next_to_stack"]["over_baseline"]["ci95"] == [0.5, 0.5]
    assert "over_baseline" not in rows["variables_page"]
    assert "over_baseline" not in rows["stepOut_to_stack"]
    samples[-1]["results"]["debuggee"]["gil_enabled"] = False
    assert all(
        "over_baseline" not in row for row in sessions.summarize(samples, seed=3)
    )


@pytest.fixture
def performance_target_matrix():
    return {
        "os": ["windows-latest", "windows-11-arm"],
        "python-version": ["3.10", "3.15", "3.15t"],
        "group": [{"name": "core"}, {"name": "unit"}],
        "exclude": [{"os": "windows-11-arm", "python-version": "3.10"}],
    }


@pytest.mark.parametrize(
    ("version", "target_platform", "expected"),
    [
        ("3.10", "all", [("windows-latest", "3.10")]),
        ("3.15t", "windows-x64", [("windows-latest", "3.15t")]),
        (
            "all",
            "windows-arm64",
            [("windows-11-arm", "3.15"), ("windows-11-arm", "3.15t")],
        ),
        (
            "all",
            "all",
            [
                ("windows-11-arm", "3.15"),
                ("windows-11-arm", "3.15t"),
                ("windows-latest", "3.10"),
                ("windows-latest", "3.15"),
                ("windows-latest", "3.15t"),
            ],
        ),
    ],
)
def test_performance_plan_combines_python_and_platform_filters(
    performance_target_matrix, version, target_platform, expected
):
    planned = ci.plan(
        performance_target_matrix,
        python_version=version,
        target_platform=target_platform,
    )
    assert [(cell["runner"], cell["python"]) for cell in planned["include"]] == expected


@pytest.mark.parametrize(
    ("version", "target_platform"), [("3.12", "all"), ("3.10", "windows-arm64")]
)
def test_performance_plan_rejects_empty_selection(
    performance_target_matrix, version, target_platform
):
    with pytest.raises(ValueError, match="No Full Tests targets"):
        ci.plan(
            performance_target_matrix,
            python_version=version,
            target_platform=target_platform,
        )


def test_performance_quick_rejects_check(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        ci.main(
            [
                "run",
                "quick",
                "--check",
                "--python-version",
                "3.12",
                "--runner",
                "windows-latest",
                "--id",
                "windows-latest-py3.12",
                "--output",
                str(tmp_path),
            ]
        )
    assert exc.value.code == 2
    assert "--check requires the core or deep suite" in capsys.readouterr().err


def test_matrix_summary_surfaces_missing_and_unavailable_baselines(tmp_path):
    ci.save(
        tmp_path / "cell.json",
        {
            "id": "no-wheel",
            "status": "unsupported",
            "reason": "No compatible released baseline wheel; candidate exercised",
        },
    )
    plan = {"include": [{"id": "no-wheel"}, {"id": "never-started"}]}
    report, failed = ci.summary(plan, tmp_path, editor=True)
    assert failed
    assert "| no-wheel | unsupported |" in report
    assert "| never-started | missing |" in report
    assert "| vscode-ubuntu-latest | missing |" in report


def test_matrix_summary_shows_comparable_timings_without_inventing_smoke_ci(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    ci.save(
        target / "cell.json",
        {
            "id": "target",
            "status": "report_only",
            "suites": {"sessions": {"status": "report_only"}},
        },
    )
    baseline = {"count": 3, "median_ns": 10_000_000, "p95_ns": 12_000_000}
    candidate = {"count": 3, "median_ns": 20_000_000, "p95_ns": 21_000_000}
    ratio = {"median_ratio": 2, "ci95": [1.5, 2.5]}
    core = {"scenario": "cli", "shape": [4, 24, 96], "baseline": baseline}
    ci.save(
        target / "sessions.json",
        {
            "summary": [
                {
                    **core,
                    "metric": "next_to_stack_deep",
                    "candidate": candidate,
                    "over_baseline": ratio,
                },
                {
                    **core,
                    "metric": "launch_to_first_stack",
                    "baseline": {**baseline, "count": 1},
                    "candidate": {**candidate, "count": 1},
                    "over_baseline": ratio,
                },
                {
                    **core,
                    "metric": "stack_deep",
                    "candidate": candidate,
                    "not_comparable_reason": "Different effective GIL states",
                },
            ]
        },
    )
    report, failed = ci.summary({"include": [{"id": "target"}]}, tmp_path)
    assert not failed
    assert (
        "| Deep CLI next to stack | - | 10.000 / 12.000 | 20.000 / 21.000 | 2.00x [1.50, 2.50] |"
        in report
    )
    assert (
        "| CLI launch to first stack | - | 10.000 / 12.000 | 20.000 / 21.000 | 2.00x |"
        in report
    )
    assert (
        "| Deep CLI stack request | - | 10.000 / 12.000 | 20.000 / 21.000 | Different effective GIL states |"
        in report
    )


@pytest.mark.skipif(
    sys.platform not in SUPPORTED_PLATFORMS, reason="Unsupported platform"
)
def test_resource_retention_distinguishes_live_from_released(tmp_path):
    script = tmp_path / "retention_fixture.py"
    script.write_text(
        """\
import mmap
import os
import sys

retain = sys.argv[1] == "retain"
r0, w0 = os.pipe()
os.close(r0)
os.close(w0)
with mmap.mmap(-1, 4096) as warm:
    warm[0] = 1

held_fds = []
held_maps = []
print("baseline", flush=True)
sys.stdin.readline()

pipes = [os.pipe() for _ in range(12)]
block = mmap.mmap(-1, 16 * 1024 * 1024)
for offset in range(0, 16 * 1024 * 1024, 4096):
    block[offset] = 1

if retain:
    for r_fd, w_fd in pipes:
        held_fds.extend((r_fd, w_fd))
    held_maps.append(block)
else:
    for r_fd, w_fd in pipes:
        os.close(r_fd)
        os.close(w_fd)
    block.close()

print("quiescent", flush=True)
sys.stdin.readline()
for fd in held_fds:
    os.close(fd)
for mapping in held_maps:
    mapping.close()
""",
        encoding="utf-8",
    )

    def measure(mode):
        mode_dir = tmp_path / mode
        mode_dir.mkdir()
        tree = ProcessTree(
            sys.executable,
            script,
            [mode],
            compare.environment(),
            mode_dir,
            measure_resources=True,
        )
        with tree:
            assert tree.process.stdout.readline().strip() == b"baseline"
            baseline = tree.snapshot()
            tree.process.stdin.write(b"\n")
            tree.process.stdin.flush()
            assert tree.process.stdout.readline().strip() == b"quiescent"
            idle = tree.snapshot()
            tree.process.stdin.write(b"\n")
            tree.process.stdin.flush()
            assert tree.wait(15) == 0
        return (
            idle["handles_or_fds"] - baseline["handles_or_fds"],
            idle["rss_bytes"] - baseline["rss_bytes"],
        )

    released_handles, released_rss = measure("release")
    retained_handles, retained_rss = measure("retain")
    assert released_handles == 0
    assert retained_handles >= 24
    assert retained_rss - released_rss >= 8 * 1024 * 1024


@pytest.mark.skipif(
    sys.platform not in SUPPORTED_PLATFORMS, reason="Unsupported platform"
)
@pytest.mark.parametrize("backend", ["default", "settrace"])
@pytest.mark.parametrize(
    ("scenario", "shape"),
    [
        ("breakpoint_modes", ("conditional", 100)),
        ("breakpoint_modes", ("hit_count", 100)),
        ("breakpoint_modes", ("logpoint", 20)),
        ("mutations", (2,)),
        ("exceptions", ("raised",)),
        ("exceptions", ("uncaught",)),
        ("breakpoint_scaling", (16,)),
        ("stack_scaling", (32,)),
        ("thread_scaling", (1,)),
        ("thread_scaling", (8,)),
    ],
)
def test_expanded_session_scenarios_against_candidate(backend, scenario, shape):
    import debugpy

    cell = compare.Cell("candidate", Path(debugpy.__file__).resolve().parents[1])
    sample = sessions.run_sample(
        sys.executable, cell, scenario, shape, timeout=30, backend=backend
    )
    assert sample["status"] == "passed", json.dumps(sample, indent=2)
    if scenario == "breakpoint_modes":
        mode, _ = shape
        if mode == "logpoint":
            assert sample["actions_ns"]["logpoint_wall"]
        else:
            assert len(sample["actions_ns"][f"{mode}_to_stack"]) == 2
            assert sample["actions_ns"][f"{mode}_loop_wall"]
    elif scenario == "mutations":
        for metric in (
            "set_variable_local",
            "set_variable_attribute",
            "set_expression_subscript",
            "set_expression",
        ):
            assert len(sample["actions_ns"][metric]) == 2
    elif scenario == "exceptions":
        expected_stops = 4 if shape == ("raised",) else 1
        assert len(sample["actions_ns"]["exception_to_stack"]) == expected_stops
        assert len(sample["actions_ns"]["exception_info"]) == expected_stops
    elif scenario == "breakpoint_scaling":
        (obs,) = sample["breakpoint_observations"]
        assert obs["requested"] == obs["verified"] == obs["exact_lines"] == 16
        assert obs["response_bytes"] > 0
        assert sample["actions_ns"]["configured_execution"]
    elif scenario == "stack_scaling":
        pages = [obs for obs in sample["stack_observations"] if obs["kind"] == "page"]
        full = [obs for obs in sample["stack_observations"] if obs["kind"] == "full"]
        assert len(pages) == len(full) == 2
        assert all(
            obs["returned_frames"] == 20 and not obs["truncated"] for obs in pages
        )
        assert all(
            obs["recursive_frames"] == 32 and not obs["truncated"] for obs in full
        )
        assert all(
            f["response_bytes"] > p["response_bytes"] for p, f in zip(pages, full)
        )
    elif scenario == "thread_scaling":
        (worker_count,) = shape
        observations = sample["thread_observations"]
        assert len(observations) == 2
        assert len(sample["actions_ns"]["threads"]) == 2
        assert len(sample["actions_ns"]["launch_to_first_stack"]) == 1
        for obs in observations:
            assert obs["requested_workers"] == obs["matched_workers"] == worker_count
            assert obs["returned_threads"] >= worker_count + 1
            assert obs["has_main_thread"]
            assert obs["response_bytes"] > 0


@pytest.mark.parametrize(
    ("breakpoints", "filters", "required", "match"),
    [
        (
            {Path("app.py"): [{"line": 5, "hitCondition": "%10"}]},
            [],
            (),
            "hit-count breakpoints",
        ),
        (
            {Path("app.py"): [{"line": 5, "logMessage": "hi"}]},
            [],
            (),
            "logpoints",
        ),
        (
            {},
            ["uncaught"],
            (),
            "exception filter 'uncaught'",
        ),
        (
            {},
            [],
            ("supportsSetVariable",),
            "supportsSetVariable",
        ),
    ],
)
def test_journey_checks_advertised_capabilities(
    tmp_path, breakpoints, filters, required, match
):
    capabilities = {
        "supportsConditionalBreakpoints": True,
        "supportsHitConditionalBreakpoints": False,
        "supportsLogPoints": False,
        "supportsExceptionInfoRequest": True,
        "exceptionBreakpointFilters": [{"filter": "raised"}],
        "supportsSetVariable": False,
    }
    client = SimpleNamespace(
        request=lambda command, args=None: (capabilities, 10),
    )
    journey = sessions.Journey(
        SimpleNamespace(cwd=tmp_path, command=[sys.executable]),
        client,
        {"actions_ns": {}},
    )
    with pytest.raises(sessions.Unsupported, match=match):
        journey.begin(
            "launch",
            {},
            breakpoints,
            filters,
            required_capabilities=required,
        )


def test_session_summaries_guard_scaling_equivalence_and_report_wire_bytes(tmp_path):
    samples = []
    for pair in range(3):
        for label in ("baseline", "candidate"):
            candidate = label == "candidate"
            samples.append(
                {
                    "scenario": "stack_scaling",
                    "shape": [256],
                    "phase": "measurement",
                    "pair": pair,
                    "cell": label,
                    "status": "passed",
                    "actions_ns": {
                        "set_breakpoints": [100],
                        "stack_page": [200 if candidate else 400],
                        "stack_full": [500 if candidate else 1000],
                    },
                    "runtimes": {"debuggee": {"gil_enabled": True}},
                    "results": {"debuggee": {"gil_enabled": True}},
                    "pages": [],
                    "step_out_landings": [],
                    "breakpoint_observations": [
                        {
                            "requested": 1,
                            "verified": 1,
                            "exact_lines": 1,
                            "response_bytes": 96,
                        }
                    ],
                    "stack_observations": [
                        {
                            "kind": "page",
                            "returned_frames": 20,
                            "recursive_frames": 20,
                            "truncated": False,
                            "response_bytes": 1800,
                        },
                        {
                            "kind": "full",
                            "returned_frames": 258 if candidate else 128,
                            "recursive_frames": 256 if candidate else 126,
                            "truncated": not candidate,
                            "response_bytes": 24000 if candidate else 12000,
                        },
                    ],
                }
            )
    rows = {row["metric"]: row for row in sessions.summarize(samples, seed=5)}
    assert rows["stack_page"]["over_baseline"]["median_ratio"] == 0.5
    assert rows["stack_page"]["candidate"]["median_response_bytes"] == 1800
    assert "over_baseline" not in rows["stack_full"]
    assert (
        rows["stack_full"]["not_comparable_reason"]
        == "Stack trace returned different frame counts"
    )

    samples[0]["breakpoint_observations"][0]["verified"] = 0
    rows = {row["metric"]: row for row in sessions.summarize(samples, seed=5)}
    assert "over_baseline" not in rows["set_breakpoints"]
    assert (
        rows["set_breakpoints"]["not_comparable_reason"]
        == "Debuggers verified different breakpoint sets"
    )

    thread_samples = []
    for pair in range(3):
        for label in ("baseline", "candidate"):
            candidate = label == "candidate"
            thread_samples.append(
                {
                    "scenario": "thread_scaling",
                    "shape": [128],
                    "phase": "measurement",
                    "pair": pair,
                    "cell": label,
                    "status": "passed",
                    "actions_ns": {"threads": [300 if candidate else 600]},
                    "runtimes": {"debuggee": {"gil_enabled": True}},
                    "results": {"debuggee": {"gil_enabled": True}},
                    "pages": [],
                    "step_out_landings": [],
                    "breakpoint_observations": [],
                    "stack_observations": [],
                    "thread_observations": [
                        {
                            "requested_workers": 128,
                            "matched_workers": 128,
                            "has_main_thread": True,
                            "returned_threads": 129,
                            "extra_threads": [],
                            "response_bytes": 4200,
                        }
                    ],
                }
            )
    comparable_threads = sessions.summarize(thread_samples, seed=5)[0]
    assert comparable_threads["over_baseline"]["median_ratio"] == 0.5
    assert comparable_threads["candidate"]["median_response_bytes"] == 4200

    thread_samples[0]["thread_observations"][0]["extra_threads"] = ["helper-thread"]
    thread_samples[0]["thread_observations"][0]["returned_threads"] = 130
    divergent_threads = sessions.summarize(thread_samples, seed=5)[0]
    assert "over_baseline" not in divergent_threads
    assert (
        divergent_threads["not_comparable_reason"]
        == "Threads request returned non-equivalent thread sets"
    )

    target = tmp_path / "target"
    target.mkdir()
    ci.save(
        target / "cell.json",
        {
            "id": "target",
            "status": "report_only",
            "suites": {
                "sessions": {"status": "report_only"},
                "deep": {"status": "report_only"},
            },
        },
    )
    metric = {"count": 3, "median_ns": 10_000_000, "p95_ns": 12_000_000}
    ratio = {"median_ratio": 1.25, "ci95": [1.1, 1.4]}
    ci.save(
        target / "sessions.json",
        {
            "summary": [
                {
                    "scenario": "breakpoint_modes",
                    "shape": ["hit_count", 200],
                    "metric": "hit_count_to_stack",
                    "baseline": metric,
                    "candidate": metric,
                    "over_baseline": ratio,
                },
                {
                    "scenario": "mutations",
                    "shape": [4],
                    "metric": "set_expression",
                    "baseline": metric,
                    "candidate": metric,
                    "over_baseline": ratio,
                },
                {
                    "scenario": "exceptions",
                    "shape": ["uncaught"],
                    "metric": "exception_to_stack",
                    "baseline": metric,
                    "candidate": metric,
                    "over_baseline": ratio,
                },
            ]
        },
    )
    ci.save(
        target / "deep.json",
        {
            "summary": [
                *(
                    entry
                    for entry in sessions.summarize(samples[2:], seed=5)
                    if entry["metric"] in ("stack_page", "stack_full")
                ),
                comparable_threads,
            ]
        },
    )
    report, failed = ci.summary({"include": [{"id": "target"}]}, tmp_path)
    assert not failed
    assert "| target | Hit-count breakpoint to stack |" in report
    assert "| target | setExpression |" in report
    assert "| target | Uncaught exception to stack |" in report
    assert "| target | Stack page at depth 256 |" in report
    assert "| target | List threads (128 workers) |" in report
    assert "Stack trace returned different frame counts" in report


# Remove after Python 3.10 support ends in debugpy 2 (python/cpython#105400).
@pytest.mark.parametrize(
    (
        "platform_name",
        "version_info",
        "exit_code",
        "runtime_version",
        "result_value",
        "tree_stderr",
        "dap_stderr",
        "forced_cleanup",
        "expect_retryable",
    ),
    [
        (
            "win32",
            (3, 10, 11, "final", 0),
            -1073741819,
            "3.10.11",
            42,
            b"",
            "",
            False,
            True,
        ),
        (
            "win32",
            (3, 10, 11, "final", 0),
            3221225477,
            "3.10.11",
            42,
            b"",
            "",
            False,
            True,
        ),
        (
            "win32",
            (3, 11, 0, "final", 0),
            -1073741819,
            "3.10.11",
            42,
            b"",
            "",
            False,
            False,
        ),
        (
            "linux",
            (3, 10, 20, "final", 0),
            -1073741819,
            "3.10.20",
            42,
            b"",
            "",
            False,
            False,
        ),
        ("win32", (3, 10, 11, "final", 0), 1, "3.10.11", 42, b"", "", False, False),
        (
            "win32",
            (3, 10, 11, "final", 0),
            -1073741819,
            "3.10.11",
            99,
            b"",
            "",
            False,
            False,
        ),
        (
            "win32",
            (3, 10, 11, "final", 0),
            -1073741819,
            "3.10.11",
            42,
            b"boom",
            "",
            False,
            False,
        ),
        (
            "win32",
            (3, 10, 11, "final", 0),
            -1073741819,
            "3.10.11",
            42,
            b"",
            "err",
            False,
            False,
        ),
        (
            "win32",
            (3, 10, 11, "final", 0),
            -1073741819,
            "3.11.9",
            42,
            b"",
            "",
            False,
            False,
        ),
        (
            "win32",
            (3, 10, 11, "final", 0),
            -1073741819,
            "3.10.11",
            42,
            b"",
            "",
            True,
            False,
        ),
    ],
)
def test_session_win32_py310_teardown_access_violation_classification(
    monkeypatch,
    platform_name,
    version_info,
    exit_code,
    runtime_version,
    result_value,
    tree_stderr,
    dap_stderr,
    forced_cleanup,
    expect_retryable,
):
    python = Path(sys.executable).absolute()
    cell = compare.Cell("candidate", (ROOT / "src").resolve())
    runtime_marker = {
        "kind": "runtime",
        "role": "debuggee",
        "python": str(python),
        "version": runtime_version,
        "platform": platform_name,
        "debugger": [str(cell.package.resolve()), "2.0.0"],
    }
    result_marker = {"kind": "result", "role": "debuggee", "value": result_value}
    stdout_text = (
        f"{sessions.PREFIX}{json.dumps(runtime_marker)}\n"
        f"{sessions.PREFIX}{json.dumps(result_marker)}\n"
    )

    class FakeTree:
        def __init__(self, *args, **kwargs):
            self.process = SimpleNamespace(stdout=io.BytesIO(), stdin=io.BytesIO())
            self.stderr = tree_stderr
            self.cleanup = {"complete": True, "forced": forced_cleanup}
            self.session_resources = {}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def start_reader(self, target, name):
            pass

        def wait(self, timeout):
            return 0

    class FakeClient:
        def __init__(self, stdout, stdin, timeout, transcript, start_reader):
            self.timeout = timeout
            self.lock = threading.Lock()
            self._transcript = transcript
            transcript.append(
                {
                    "direction": "receive",
                    "at_ns": 1,
                    "message": {
                        "type": "event",
                        "event": "output",
                        "body": {"category": "stdout", "output": stdout_text},
                    },
                }
            )
            transcript.append(
                {
                    "direction": "receive",
                    "at_ns": 2,
                    "message": {"type": "event", "event": "stopped", "body": {}},
                }
            )
            if dap_stderr:
                transcript.append(
                    {
                        "direction": "receive",
                        "at_ns": 3,
                        "message": {
                            "type": "event",
                            "event": "output",
                            "body": {"category": "stderr", "output": dap_stderr},
                        },
                    }
                )

        def event(self, name, match=None):
            if name == "exited":
                return {"exitCode": exit_code}, 4
            if name == "terminated":
                return {}, 5
            raise AssertionError(f"Unexpected event {name}")

        def disconnect_stdio(self):
            return 10

    def fake_cli(journey, app, worker, scenario, shape, resources):
        journey.end(launched=True, expected_stops=1)
        return {"debuggee": {"value": 42}}

    monkeypatch.setattr(
        sessions,
        "sys",
        SimpleNamespace(
            platform=platform_name,
            version_info=version_info,
            executable=sys.executable,
            stderr=sys.stderr,
        ),
    )
    monkeypatch.setattr(sessions, "ProcessTree", FakeTree)
    monkeypatch.setattr(sessions, "Client", FakeClient)
    monkeypatch.setattr(sessions, "cli", fake_cli)

    sample = sessions.run_sample(python, cell, "cli", (), timeout=5)
    assert sample["status"] == "failed"
    assert sample["failure"] is not None
    if expect_retryable:
        assert (
            sample["failure"]["message"]
            == f"Debuggee failed: {{'exitCode': {exit_code}}}"
        )
        assert sample["retryable_failure"] == sessions._WIN_PY310_TEARDOWN_RETRY_REASON
        assert sample["retryable_exit_code"] == exit_code
        assert sessions._can_retry_win_py310_teardown_crash(sample)
        sample_with_dir_error = {
            **sample,
            "cleanup": {
                **sample["cleanup"],
                "directory_error": {"type": "PermissionError", "message": "locked"},
            },
        }
        assert not sessions._can_retry_win_py310_teardown_crash(sample_with_dir_error)
    else:
        assert "retryable_failure" not in sample
        assert not sessions._can_retry_win_py310_teardown_crash(sample)
        if result_value != 42:
            assert "Incorrect debuggee result" in sample["failure"]["message"]
        elif forced_cleanup:
            assert "forced cleanup" in sample["failure"]["message"]
        else:
            assert (
                sample["failure"]["message"]
                == f"Debuggee failed: {{'exitCode': {exit_code}}}"
            )


# Remove after Python 3.10 support ends in debugpy 2 (python/cpython#105400).
def test_sessions_main_retries_win32_py310_teardown_crash_once_and_records_retry(
    monkeypatch, tmp_path
):
    stderr = io.StringIO()
    monkeypatch.setattr(
        sessions,
        "sys",
        SimpleNamespace(
            platform="win32",
            version_info=(3, 10, 11, "final", 0),
            executable=sys.executable,
            stderr=stderr,
        ),
    )
    monkeypatch.setattr(compare, "check_interpreter", lambda python: None)

    def make_sample(*, status, retryable=False, directory_error=None):
        sample = {
            "cell": "candidate",
            "scenario": "pytest",
            "shape": (),
            "status": status,
            "actions_ns": {"launch_to_first_stack": [1000]},
            "transcript": [],
            "child_transcript": [],
            "pages": [],
            "resource_snapshots": [],
            "failure": (
                None
                if status == "passed"
                else {
                    "type": "DAPError",
                    "message": "Debuggee failed: {'exitCode': -1073741819}",
                }
            ),
            "cleanup": {"complete": True, "trees": []},
            "stderr": [""],
            "runtimes": {
                "debuggee": {
                    "version": "3.10.11",
                    "platform": "win32",
                    "gil_enabled": True,
                    "debugger": [str((ROOT / "src" / "debugpy").resolve()), "2.0.0"],
                }
            },
            "results": {"debuggee": {"pytest_exit": 1, "gil_enabled": True}},
            "stacks": [],
            "step_out_landings": [],
            "breakpoint_observations": [],
            "stack_observations": [],
        }
        if retryable:
            sample["retryable_failure"] = sessions._WIN_PY310_TEARDOWN_RETRY_REASON
            sample["retryable_exit_code"] = -1073741819
        if directory_error is not None:
            sample["cleanup"]["directory_error"] = directory_error
        return sample

    def run_main_with(sequence, output_name):
        calls = []

        def fake_run_sample(*args, **kwargs):
            calls.append((args, kwargs))
            return sequence[len(calls) - 1]

        monkeypatch.setattr(sessions, "run_sample", fake_run_sample)
        output = tmp_path / output_name
        exit_code = sessions.main(
            [
                "--candidate-only",
                "--candidate",
                str(ROOT / "src"),
                "--output",
                str(output),
                "--scenarios",
                "pytest",
                "--samples",
                "1",
                "--warmups",
                "0",
            ]
        )
        return exit_code, calls, json.loads(output.read_text(encoding="utf-8"))

    # Succeeds when the single retry passes and records the retried failure.
    code, calls, report = run_main_with(
        [
            make_sample(status="failed", retryable=True),
            make_sample(status="passed"),
        ],
        "retry-pass.json",
    )
    assert code == 0
    assert len(calls) == 2
    assert len(report["samples"]) == 1
    assert report["samples"][0]["status"] == "passed"
    assert report["samples"][0]["retry_count"] == 1
    assert len(report["retries"]) == 1
    retry_entry = report["retries"][0]
    assert retry_entry["reason"] == sessions._WIN_PY310_TEARDOWN_RETRY_REASON
    assert retry_entry["exit_code"] == -1073741819
    assert retry_entry["retry_status"] == "passed"
    assert retry_entry["phase"] == "measurement"
    assert retry_entry["pair"] == 0
    assert (
        "retrying once after Windows Python 3.10 teardown access violation"
        in stderr.getvalue()
    )

    # Fails after at most one retry if the retry also crashes.
    code, calls, report = run_main_with(
        [
            make_sample(status="failed", retryable=True),
            make_sample(status="failed", retryable=True),
        ],
        "retry-fail.json",
    )
    assert code == 1
    assert len(calls) == 2
    assert report["status"] == "failed"
    assert len(report["retries"]) == 1
    assert report["retries"][0]["retry_status"] == "failed"

    # Never retries when cleanup directory deletion failed.
    code, calls, report = run_main_with(
        [
            make_sample(
                status="failed",
                retryable=True,
                directory_error={"type": "PermissionError", "message": "locked"},
            ),
        ],
        "no-retry-dir-error.json",
    )
    assert code == 1
    assert len(calls) == 1
    assert report["status"] == "failed"
    assert report["retries"] == []


def test_compare_default_modes_preserve_portable_posix_defaults(monkeypatch, tmp_path):
    assert "listening" in compare.MODES
    assert "listening" not in compare.PORTABLE_MODES
    observed_modes = []

    monkeypatch.setattr(compare, "check_interpreter", lambda python: None)
    monkeypatch.setattr(
        compare,
        "run_comparison",
        lambda arguments, python, cells: (
            observed_modes.append(tuple(arguments.modes)) or 0
        ),
    )
    for posix_platform in ("linux", "darwin"):
        monkeypatch.setattr(compare.sys, "platform", posix_platform)
        assert (
            compare.main(
                [
                    "--candidate-only",
                    "--candidate",
                    str(ROOT / "src"),
                    "--output",
                    str(tmp_path / f"default-{posix_platform}.json"),
                ]
            )
            == 0
        )
        assert (
            compare.main(
                [
                    "--candidate-only",
                    "--candidate",
                    str(ROOT / "src"),
                    "--output",
                    str(tmp_path / f"listening-{posix_platform}.json"),
                    "--modes",
                    "listening",
                ]
            )
            == 0
        )
    assert observed_modes == [
        compare.PORTABLE_MODES,
        ("listening",),
        compare.PORTABLE_MODES,
        ("listening",),
    ]


@posix
@pytest.mark.parametrize("scenario", ["normal", "timeout", "cancel", "startup_failure"])
def test_posix_contains_setsid_double_fork_daemon(tmp_path, scenario):
    import signal as sig_mod
    import socket

    unrelated_dir = tmp_path / "unrelated"
    unrelated_dir.mkdir()
    unrelated_ready = unrelated_dir / "ready.txt"
    unrelated_script = unrelated_dir / "unrelated.py"
    unrelated_script.write_text(
        "import os, pathlib, time\n"
        "os.setsid()\n"
        "ready_path = pathlib.Path(os.environ['READY_FILE'])\n"
        "temporary = ready_path.with_name(ready_path.name + '.tmp')\n"
        "temporary.write_text(str(os.getpid()), encoding='utf-8')\n"
        "os.replace(temporary, ready_path)\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    unrelated_env = compare.environment() | {"READY_FILE": str(unrelated_ready)}
    unrelated_proc = subprocess.Popen(
        [sys.executable, str(unrelated_script)],
        cwd=unrelated_dir,
        env=unrelated_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 5.0
        while not unrelated_ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert unrelated_ready.exists()
        unrelated_ps = psutil.Process(int(unrelated_ready.read_text(encoding="utf-8")))
        assert unrelated_ps.is_running()

        sample_dir = tmp_path / f"sample-{scenario}"
        sample_dir.mkdir()
        state_file = sample_dir / "daemon.json"
        daemon_script = sample_dir / "daemon.py"
        daemon_script.write_text(
            "import json, os, pathlib, socket, sys, time\n"
            "mode = sys.argv[1]\n"
            "state_path = pathlib.Path(sys.argv[2])\n"
            "def publish(path, payload):\n"
            "    temporary = path.with_name(path.name + '.tmp')\n"
            "    temporary.write_text(payload, encoding='utf-8')\n"
            "    os.replace(temporary, path)\n"
            "os.setsid()\n"
            "pid = os.fork()\n"
            "if pid != 0:\n"
            "    os._exit(0)\n"
            "devnull = os.open(os.devnull, os.O_RDWR)\n"
            "for fd in (0, 1, 2):\n"
            "    os.dup2(devnull, fd)\n"
            "os.close(devnull)\n"
            "if mode == 'startup_failure':\n"
            "    publish(state_path, json.dumps({'pid': os.getpid(), 'port': None}))\n"
            "    time.sleep(60)\n"
            "    os._exit(0)\n"
            "srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
            "srv.bind(('127.0.0.1', 0))\n"
            "srv.listen(1)\n"
            "port = srv.getsockname()[1]\n"
            "publish(state_path, json.dumps({'pid': os.getpid(), 'port': port}))\n"
            "if mode == 'normal':\n"
            "    time.sleep(0.15)\n"
            "    srv.close()\n"
            "    os._exit(0)\n"
            "time.sleep(60)\n",
            encoding="utf-8",
        )
        root_script = sample_dir / "root.py"
        root_script.write_text(
            "import json, pathlib, subprocess, sys, time\n"
            "mode, daemon, state = sys.argv[1:4]\n"
            "subprocess.run([sys.executable, daemon, mode, state], check=True, close_fds=True)\n"
            "state_path = pathlib.Path(state)\n"
            "deadline = time.monotonic() + 5.0\n"
            "while not state_path.exists() and time.monotonic() < deadline:\n"
            "    time.sleep(0.01)\n"
            "if mode == 'startup_failure':\n"
            "    sys.exit(2)\n"
            "if mode == 'normal':\n"
            "    sys.exit(0)\n"
            "time.sleep(60)\n",
            encoding="utf-8",
        )

        tree = ProcessTree(
            sys.executable,
            root_script,
            [scenario, str(daemon_script), str(state_file)],
            compare.environment(),
            sample_dir,
            contain_detached=True,
        )
        daemon_ps = None
        daemon_port = None
        if scenario == "normal":
            with tree:
                assert tree.wait(10) == 0
                info = json.loads(state_file.read_text(encoding="utf-8"))
                daemon_port = info["port"]
                try:
                    daemon_ps = psutil.Process(info["pid"])
                except psutil.NoSuchProcess:
                    daemon_ps = None
            assert tree.cleanup["complete"] and not tree.cleanup["forced"]
        elif scenario == "startup_failure":
            with tree:
                assert tree.wait(10) == 2
                info = json.loads(state_file.read_text(encoding="utf-8"))
                daemon_ps = psutil.Process(info["pid"])
                assert daemon_ps.is_running()
            assert tree.cleanup["complete"] and tree.cleanup["forced"]
        else:
            expected_exc = (
                subprocess.TimeoutExpired
                if scenario == "timeout"
                else KeyboardInterrupt
            )
            with pytest.raises(expected_exc):
                with tree:
                    deadline = time.monotonic() + 5.0
                    while not state_file.exists() and time.monotonic() < deadline:
                        time.sleep(0.01)
                    assert state_file.exists()
                    info = json.loads(state_file.read_text(encoding="utf-8"))
                    daemon_port = info["port"]
                    daemon_ps = psutil.Process(info["pid"])
                    assert daemon_ps.is_running()
                    assert tree.owns(info["pid"])
                    assert not tree.owns(unrelated_ps.pid)
                    if scenario == "timeout":
                        tree.wait(0.1)
                    else:
                        raise KeyboardInterrupt
            assert tree.cleanup["complete"] and tree.cleanup["forced"]

        if daemon_ps is not None:
            daemon_ps.wait(timeout=5)
            assert not daemon_ps.is_running()
        if daemon_port is not None:
            with pytest.raises(OSError):
                with socket.create_connection(("127.0.0.1", daemon_port), timeout=0.2):
                    pass
        assert unrelated_ps.is_running()
    finally:
        try:
            import os as _os

            _os.kill(unrelated_proc.pid, sig_mod.SIGKILL)
        except ProcessLookupError:
            pass
        unrelated_proc.wait(timeout=5)


def test_incomplete_posix_cleanup_fails_listening_sample_with_diagnostics(monkeypatch):
    class LeakySession:
        returncode = 0
        cleanup_result = {
            "timeout": True,
            "forced": True,
            "remaining_pids": [42424],
            "detached_scope": "linux_subreaper",
            "returncode": 0,
        }

        def __init__(self, *args, **kwargs):
            self.stdout = io.TextIOWrapper(io.BytesIO(b""), encoding="utf-8")
            self.stderr = io.TextIOWrapper(io.BytesIO(b""), encoding="utf-8")

        def wait(self, timeout=None):
            return 0

        def snapshot(self):
            return {
                "session_id": 100,
                "pids": [42424],
                "detached_scope": "linux_subreaper",
            }

        def finish(self, force=False):
            err = TimeoutError(
                "Timed out terminating POSIX session 100; remaining PIDs: [42424]"
            )
            err.cleanup_result = self.cleanup_result
            raise err

        def close(self):
            return None

    import benchmarks.posix_session as posix_session_mod
    import benchmarks.process as process_mod

    monkeypatch.setattr(process_mod.sys, "platform", "linux")
    monkeypatch.setattr(posix_session_mod, "SessionProcess", LeakySession)
    cell = compare.Cell("candidate", ROOT / "src")
    sample = compare.run_sample(
        sys.executable, cell, "calls", 16, "listening", timeout=5, backend="default"
    )
    assert sample["status"] == "failed"
    assert sample["cleanup"]["complete"] is False
    assert sample["cleanup"]["forced"] is True
    assert sample["cleanup"]["remaining_pids"] == [42424]
    assert sample["cleanup"]["detached_scope"] == "linux_subreaper"
    assert "42424" in sample["cleanup"]["error"]["message"]
    assert sample["failure"] is not None


@pytest.mark.skipif(
    sys.platform not in SUPPORTED_PLATFORMS, reason="Unsupported platform"
)
def test_repeated_listening_samples_leave_no_adapter_or_socket():
    import debugpy
    import socket

    cell = compare.Cell("candidate", Path(debugpy.__file__).resolve().parents[1])
    for _ in range(3):
        sample = compare.run_sample(
            sys.executable,
            cell,
            "calls",
            32,
            "listening",
            timeout=30,
            backend="default",
        )
        assert sample["status"] == "passed", json.dumps(sample, indent=2)
        assert sample["metrics_ns"]["listen"] > 0
        assert sample["metrics_ns"]["execution"] > 0
        assert sample["cleanup"]["complete"] and not sample["cleanup"]["forced"]
        ready_marker = sample["markers"][0]
        endpoint = ready_marker["listen_endpoint"]
        assert isinstance(endpoint, list) and len(endpoint) == 2
        with pytest.raises(OSError):
            with socket.create_connection((endpoint[0], endpoint[1]), timeout=0.2):
                pass


def test_host_metadata_records_pinning_and_runner_drift_fields():
    meta = compare.host_metadata(
        {
            "ImageOS": "ubuntu24",
            "ImageVersion": "20260412.1.0",
            "TARGET_RUNNER": "ubuntu-24.04",
        }
    )
    assert isinstance(meta["platform"], str) and meta["platform"]
    assert isinstance(meta["architecture"], str) and meta["architecture"]
    assert isinstance(meta["cpu_model"], str) and meta["cpu_model"]
    assert isinstance(meta["logical_cpus"], int) and meta["logical_cpus"] >= 1
    assert meta["image_os"] == "ubuntu24"
    assert meta["image_version"] == "20260412.1.0"
    assert meta["runner_name"] == "ubuntu-24.04"

    local_meta = compare.host_metadata({})
    assert local_meta["image_os"] is None
    assert local_meta["image_version"] is None
    assert local_meta["runner_name"] is None


def test_stress_plan_generation_slicing_and_replay_loading(tmp_path):
    plan_a = stress.generate_plan(1042, max_stops=8)
    plan_b = stress.generate_plan(1042, max_stops=8)
    plan_other = stress.generate_plan(1043, max_stops=8)
    assert plan_a == plan_b
    assert plan_a != plan_other
    assert len(plan_a["stop_plans"]) == 8
    assert plan_a["stop_plans"][-1]["resume"] == {"kind": "continue_to_end"}

    sliced = stress.slice_plan(plan_a, 3)
    assert len(sliced["stop_plans"]) == 3
    assert sliced["stop_plans"][:2] == plan_a["stop_plans"][:2]
    assert sliced["stop_plans"][-1]["resume"] == {"kind": "continue_to_end"}
    assert sliced["max_stops"] == 3

    report_path = tmp_path / "stress-report.json"
    report_path.write_text(
        json.dumps({"plans": [plan_a, plan_other]}, indent=2),
        encoding="utf-8",
    )
    reloaded = stress.load_replay_plans(report_path, selected_seed=1042, stop_limit=3)
    assert reloaded == [sliced]


def test_stress_summary_excludes_failures_and_withholds_divergent_ratios():
    def _sample(cell, seed, status="passed", page_honored=True, failed_msg=None):
        return {
            "cell": cell,
            "seed": seed,
            "repeat": 0,
            "status": status,
            "stops_observed": 2,
            "total_action_ns": 1_000_000 if cell == "baseline" else 2_000_000,
            "max_single_action_ns": 500_000,
            "stop_action_ns": 600_000 if cell == "baseline" else 1_200_000,
            "max_stop_action_ns": 400_000,
            "failure": (
                None
                if status == "passed"
                else {"type": "DAPError", "message": failed_msg or "boom"}
            ),
            "resource_retention": {
                "start_rss_bytes": 10_000_000,
                "peak_rss_bytes": 12_000_000,
                "end_minus_start_rss_bytes": 1_000_000,
                "start_handles_or_fds": 20,
                "peak_handles_or_fds": 24,
                "end_minus_start_handles_or_fds": 1,
            },
            "executed_actions": [
                {
                    "step_index": 0,
                    "stop_index": 0,
                    "kind": "threads",
                    "duration_ns": 200_000 if cell == "baseline" else 400_000,
                    "response_bytes": 180,
                    "stop_context": {
                        "reason": "breakpoint",
                        "top_location": "outer_stop",
                    },
                    "observed_work": {
                        "has_main": True,
                        "matched_workers": ["stress-worker-0"],
                    },
                },
                {
                    "step_index": 1,
                    "stop_index": 0,
                    "kind": "variables_page",
                    "duration_ns": 400_000 if cell == "baseline" else 800_000,
                    "response_bytes": 512,
                    "stop_context": {
                        "reason": "breakpoint",
                        "top_location": "outer_stop",
                    },
                    "observed_work": {
                        "applicable": True,
                        "returned": 8 if page_honored else 64,
                        "paging_honored": page_honored,
                    },
                },
            ],
        }

    campaign = stress.summarize_campaign(
        [
            _sample("baseline", 2001, page_honored=False),
            _sample("candidate", 2001, page_honored=True),
            _sample("candidate", 2002, status="failed", failed_msg="simulated crash"),
        ]
    )
    assert campaign["clean_sample_count"] == 2
    assert campaign["failed_sample_count"] == 1
    assert [row["seed"] for row in campaign["seed_summaries"]] == [2001, 2001]
    cand_seed = [
        row
        for row in campaign["seed_summaries"]
        if row["seed"] == 2001 and row["cell"] == "candidate"
    ][0]
    assert cand_seed["equivalent_work"] is False
    assert "over_baseline" not in cand_seed
    assert "variables_page" in cand_seed["not_comparable_reason"]

    by_action = {
        (row["cell"], row["action"]): row for row in campaign["action_summaries"]
    }
    assert "over_baseline" in by_action[("candidate", "threads")]
    assert "over_baseline" not in by_action[("candidate", "variables_page")]
    assert (
        by_action[("candidate", "variables_page")]["not_comparable_reason"]
        == "All paired executions observed non-equivalent debugger work"
    )


@pytest.mark.skipif(
    sys.platform not in SUPPORTED_PLATFORMS, reason="Unsupported platform"
)
def test_stress_cli_multi_seed_and_deterministic_replay(tmp_path):
    import debugpy

    candidate_root = Path(debugpy.__file__).resolve().parents[1]
    initial = tmp_path / "stress-initial.json"
    code = stress.main(
        [
            "--python",
            sys.executable,
            "--candidate",
            str(candidate_root),
            "--candidate-only",
            "--seeds",
            "3001",
            "3002",
            "--max-stops",
            "4",
            "--resources",
            "--output",
            str(initial),
        ]
    )
    assert code == 0
    report = json.loads(initial.read_text(encoding="utf-8"))
    assert report["status"] == "reported"
    assert report["report_only"] is True
    assert report["campaign"]["clean_sample_count"] == 2
    assert report["campaign"]["failed_sample_count"] == 0

    replayed = tmp_path / "stress-replayed.json"
    replay_code = stress.main(
        [
            "--python",
            sys.executable,
            "--candidate",
            str(candidate_root),
            "--candidate-only",
            "--replay",
            str(initial),
            "--seed",
            "3001",
            "--stop-limit",
            "3",
            "--repeats",
            "2",
            "--output",
            str(replayed),
        ]
    )
    assert replay_code == 0
    replay_report = json.loads(replayed.read_text(encoding="utf-8"))
    assert replay_report["campaign"]["clean_sample_count"] == 2
    r0, r1 = replay_report["samples"]
    assert r0["stops_observed"] == 3
    assert r1["stops_observed"] == 3
    assert [
        (item["kind"], item["stop_context"], item["observed_work"])
        for item in r0["executed_actions"]
    ] == [
        (item["kind"], item["stop_context"], item["observed_work"])
        for item in r1["executed_actions"]
    ]
