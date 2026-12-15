# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Plan a manual comparison and collate per-cell reports without hiding missing jobs."""

import argparse
import itertools
import json
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys
import sysconfig
import tempfile

from benchmarks import compare, statistics as stats
from benchmarks.process import ProcessTree


ROOT = Path(__file__).resolve().parents[1]
SUITES = ("quick", "core", "deep")
PLATFORM_RUNNERS = {
    "ubuntu": "ubuntu-latest",
    "macos": "macos-latest",
    "windows-x64": "windows-latest",
    "windows-arm64": "windows-11-arm",
}
BASELINE = ROOT / "benchmarks" / "requirements-baseline.txt"


def plan(matrix, *, python_version, target_platform):
    # Project out the test groups, including any group-specific rules.
    cases = [
        dict(zip(("os", "python-version", "group"), values))
        for values in itertools.product(
            matrix["os"], matrix["python-version"], matrix["group"]
        )
    ]
    for exclude in matrix.get("exclude", []):
        cases = [
            item
            for item in cases
            if not all(item.get(key) == value for key, value in exclude.items())
        ]
    targets = {(item["os"], item["python-version"]) for item in cases}
    for include in matrix.get("include", []):
        axes = ("os", "python-version", "group")
        # An include that only adds job settings to an existing case cannot
        # change the platform projection. An unmatched include creates a case.
        if not any(
            all(item[key] == include[key] for key in axes if key in include)
            for item in cases
        ):
            targets.add((include["os"], include["python-version"]))
    selected_runner = (
        None if target_platform == "all" else PLATFORM_RUNNERS[target_platform]
    )
    selected = [
        {"runner": runner, "python": version, "id": f"{runner}-py{version}"}
        for runner, version in sorted(targets)
        if (selected_runner is None or runner == selected_runner)
        and (python_version == "all" or version == python_version)
    ]
    if not selected:
        raise ValueError(
            f"No Full Tests targets for Python {python_version!r} "
            f"on platform {target_platform!r}"
        )
    return {"include": selected}


def save(path, data):
    with path.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.write("\n")


def verify_runtime(version, runner):
    free = version.endswith("t")
    build = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
    actual = f"{sys.version_info.major}.{sys.version_info.minor}"
    if actual != version.removesuffix("t") or free != build:
        raise ValueError(
            f"Expected Python {version}, got {sys.version} (free-threaded: {build})"
        )
    if runner == "windows-11-arm" and sysconfig.get_platform() != "win-arm64":
        raise ValueError("Expected native Windows ARM64 Python")
    return {
        "version": sys.version,
        "free_threaded_build": build,
        "gil_enabled": getattr(sys, "_is_gil_enabled", lambda: True)(),
        "platform": sysconfig.get_platform(),
        "machine": platform.machine(),
        "system": platform.platform(),
        "distribution": platform.freedesktop_os_release()
        if sys.platform == "linux"
        else None,
    }


def install_baseline(work, directory):
    wheels = work / "baseline-wheels"
    wheels.mkdir()
    common = [sys.executable, "-m", "pip", "--disable-pip-version-check"]
    download = subprocess.run(
        [
            *common,
            "download",
            "--no-deps",
            "--only-binary=:all:",
            "-r",
            str(BASELINE),
            "--dest",
            str(wheels),
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    diagnostics = download.stdout + download.stderr
    (directory / "baseline-install.txt").write_text(diagnostics, encoding="utf-8")
    if download.returncode:
        # A resolver miss is expected on some native/FT builds. Network and
        # resolver errors are not support decisions.
        if re.search(
            r"No matching distribution found for debugpy==[\d.]+", diagnostics
        ) and not re.search(
            r"warning:|retrying|connection|timed? out|HTTP error|could not fetch",
            diagnostics,
            re.I,
        ):
            return None, None
        raise subprocess.CalledProcessError(
            download.returncode, download.args, output=diagnostics
        )
    available = sorted(wheels.glob("debugpy-*.whl"))
    if len(available) != 1:
        raise ValueError(f"Expected one released baseline wheel: {available}")
    baseline = work / "baseline"
    subprocess.run(
        [
            *common,
            "install",
            "--no-index",
            "--no-deps",
            "--target",
            str(baseline),
            "--report",
            str(directory / "baseline-wheel.json"),
            str(available[0]),
        ],
        timeout=120,
        check=True,
    )
    return baseline, available[0].name


def build_candidate(work, directory):
    wheels = work / "candidate-wheels"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--wheel-dir",
            str(wheels),
            ".",
        ],
        cwd=ROOT,
        timeout=300,
        check=True,
    )
    available = sorted(wheels.glob("debugpy-*.whl"))
    if len(available) != 1:
        raise ValueError(f"Expected one built candidate wheel: {available}")
    candidate = work / "candidate"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            "--target",
            str(candidate),
            "--report",
            str(directory / "candidate-wheel.json"),
            str(available[0]),
        ],
        timeout=120,
        check=True,
    )
    return candidate, available[0].name


def invoke(command, timeout, *, env=None):
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    with subprocess.Popen(
        command,
        cwd=ROOT,
        creationflags=flags,
        env=env,
    ) as process:
        try:
            return process.wait(timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            if process.poll() is None:
                try:
                    process.send_signal(
                        signal.CTRL_BREAK_EVENT
                        if sys.platform == "win32"
                        else signal.SIGTERM
                    )
                    process.wait(35)
                except (OSError, subprocess.TimeoutExpired):
                    process.kill()
                    process.wait(10)
            raise


def editor(work, directory, baseline, candidate):
    import random
    import shutil

    version_dir = ROOT / "benchmarks" / "editor"
    runner = version_dir / "run.cjs"
    samples = []
    report = {
        "schema_version": 1,
        "suite": "vscode",
        "status": "incomplete",
        "host": compare.host_metadata(),
        "samples": samples,
    }
    try:
        order = ["baseline", "candidate"]
        rng = random.Random(1729)
        roots = {"baseline": baseline, "candidate": candidate}
        identities = {
            label: compare.Cell(label, root).identity() for label, root in roots.items()
        }
        report["identities"] = identities
        for pair in range(4):
            rng.shuffle(order)
            for label in order:
                root = roots[label]
                session = work / f"editor-{pair}-{label}"
                session.mkdir()
                artifact = directory / (session.name + ".json")
                for fixture in ("session_app.py", "session_worker.py"):
                    shutil.copyfile(
                        ROOT / "benchmarks" / "fixtures" / fixture, session / fixture
                    )
                env = compare.environment()
                env["BENCH_EDITOR_CACHE"] = str(work / "vscode")
                node = shutil.which("node")
                if node is None:
                    raise OSError("Node.js is required for the editor benchmark")
                # The editor and its adapter run in one owned foreground session.
                tree = ProcessTree(
                    sys.executable,
                    "-c",
                    [
                        "import os,sys; os.execv(sys.argv[1], sys.argv[1:])",
                        node,
                        runner,
                        sys.executable,
                        root,
                        session,
                        artifact,
                    ],
                    env,
                    session,
                )
                output = bytearray()
                try:
                    with tree:
                        process = tree.process
                        assert process is not None

                        def drain(stream=process.stdout, buffer=output):
                            while chunk := stream.read(65536):
                                buffer.extend(chunk)

                        tree.start_reader(drain, "benchmark-editor-stdout")
                        code = tree.wait(180)
                finally:
                    (directory / (session.name + ".txt")).write_bytes(
                        output + tree.stderr
                    )
                if code or not tree.cleanup["complete"] or tree.cleanup["forced"]:
                    raise ValueError(
                        f"Editor session {session.name} failed (exit {code})"
                    )
                sample = json.loads(artifact.read_text(encoding="utf-8"))
                if sample["status"] != "passed":
                    raise ValueError(f"Editor sample {session.name} did not pass")
                samples.append(
                    sample
                    | {
                        "cell": label,
                        "pair": pair,
                        "cleanup": tree.cleanup,
                        "phase": "warmup" if pair == 0 else "measurement",
                    }
                )
        for label, root in roots.items():
            unchanged = identities[label]["fingerprint"] == compare.fingerprint(
                root / "debugpy"
            )
            if not unchanged:
                raise ValueError(f"{label} changed during editor runs")
        measured = [sample for sample in samples if sample["phase"] == "measurement"]
        gil = {
            (sample["runtime"]["gil_enabled"], sample["gil_enabled_at_exit"])
            for sample in measured
        }
        rows = []
        for action in ("launch_to_visible_stack", "step_to_visible_stack"):
            values = {
                label: [
                    item["actions_ns"][action]
                    for item in measured
                    if item["cell"] == label
                ]
                for label in roots
            }
            row = {
                "metric": action,
                **{label: stats.summarize(times) for label, times in values.items()},
            }
            if gil in ({(True, True)}, {(False, False)}):
                row["over_baseline"] = stats.ratio(
                    values["baseline"], values["candidate"], paired=True
                )
            else:
                row["not_comparable_reason"] = "Different effective GIL states"
            rows.append(row)
        report.update(
            status="report_only" if "over_baseline" in rows[0] else "inconclusive",
            summary=rows,
        )
    except (OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        report.update(status="failed", failure=str(exc))
        raise
    finally:
        save(directory / "editor.json", report)
    return report["status"]


def run_cell(args):
    directory = args.output.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    result = {
        "schema_version": 1,
        "id": args.id,
        "profile": args.suite,
        "status": "incomplete",
        "host": compare.host_metadata(),
        "suites": {},
        "revision": os.getenv("GITHUB_SHA"),
    }
    with tempfile.TemporaryDirectory(prefix="debugpy-performance-ci-") as work:
        return _run_cell(args, Path(work), directory, result)


def _run_cell(args, work, directory, result):
    main_status = 0
    try:
        result["runtime"] = verify_runtime(args.python_version, args.runner)
        baseline, wheel = install_baseline(work, directory)
        result["baseline_wheel"] = wheel
        if args.candidate is None:
            candidate, wheel = build_candidate(work, directory)
            result["candidate_wheel"] = wheel
        else:
            candidate = args.candidate.resolve()
        if args.editor_only:
            if baseline is None:
                result.update(
                    status="unsupported", reason="No compatible released baseline wheel"
                )
                return 0
            status = editor(work, directory, baseline, candidate)
            result["suites"]["editor"] = {"status": status, "exit_code": 0}
            result["status"] = status
            return 0
        common = ["--candidate", str(candidate)]
        common += (
            ["--candidate-only"] if baseline is None else ["--baseline", str(baseline)]
        )
        if args.suite == "quick":
            code = invoke(
                [
                    sys.executable,
                    "-Xfrozen_modules=off",
                    "-m",
                    "pytest",
                    "--noconftest",
                    "-o",
                    "addopts=",
                    "tests/tests/test_performance_comparison.py",
                    "-k",
                    "posix_owns_new_group or resource_accounting or resource_retention or session_summaries or matrix_summary",
                ],
                300,
                env=compare.environment(compare.Cell("candidate", candidate)),
            )
            if code:
                raise ValueError(f"Harness smoke checks failed (pytest exit {code})")
            micro = [
                "--samples",
                "1",
                "--warmups",
                "0",
                "--iterations",
                "500",
                "--workloads",
                "calls",
                "--modes",
                "imported",
                "attached",
            ]
            journeys = ["--samples", "1", "--warmups", "0"]
        else:
            micro = [
                "--samples",
                "20" if args.check else "5",
                "--warmups",
                "1",
                "--target-seconds",
                "0.05",
                "--modes",
                "imported",
                "attached",
                "unreachable",
            ]
            journeys = [
                "--scenarios",
                "cli",
                "breakpoint_modes",
                "mutations",
                "exceptions",
                "--samples",
                "8",
                "--warmups",
                "1",
            ]
        if args.check and baseline is not None:
            micro += ["--check"]
        work = [
            ("micro", "compare", micro, 18 * 60),
            ("sessions", "sessions", journeys, 20 * 60),
        ]
        if args.suite == "deep":
            work.append(
                (
                    "deep",
                    "sessions",
                    [
                        "--scenarios",
                        "breakpoint_scaling",
                        "stack_scaling",
                        "thread_scaling",
                        "pytest",
                        "web",
                        "concurrent",
                        "endurance",
                        "--resources",
                        "--samples",
                        "3",
                    ],
                    25 * 60,
                )
            )
        for name, module, options, timeout in work:
            output = directory / (name + ".json")
            code = invoke(
                [
                    sys.executable,
                    "-m",
                    f"benchmarks.{module}",
                    *common,
                    "--output",
                    str(output),
                    "--timeout",
                    "25",
                    *options,
                ],
                timeout,
            )
            status = "missing_report"
            if output.is_file():
                status = json.loads(output.read_text(encoding="utf-8"))["status"]
            result["suites"][name] = {"status": status, "exit_code": code}
            if code not in (0, 2, 3) or status in (
                "missing_report",
                "failed",
                "incomplete",
            ):
                result.update(
                    status="failed", reason=f"{name} did not complete successfully"
                )
                return 1
            if code == 2 or not main_status:
                main_status = code
        if baseline is None:
            result.update(
                status="unsupported",
                reason="No compatible released baseline wheel; candidate exercised",
            )
            return 0
        statuses = {value["status"] for value in result["suites"].values()}
        result["status"] = next(
            (value for value in ("regression", "inconclusive") if value in statuses),
            "report_only",
        )
        return main_status
    except (OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        result.update(status="failed", reason=str(exc))
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        save(directory / "cell.json", result)


def summary(planned, reports, *, editor=False, check=False):
    available = {}
    for path in sorted(reports.rglob("cell.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        cell = result["id"]
        if cell in available:
            raise ValueError(f"Duplicate report for {cell}")
        available[cell] = result, path.parent
    rows = [
        "| Target | Status | Baseline wheel / detail | Micro | Sessions | Deep / editor |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    ids = [cell["id"] for cell in planned["include"]]
    if editor:
        ids.append("vscode-ubuntu-latest")
    failed = False
    timings = []

    def safe(value):
        return str(value).replace("|", "&#124;").replace("\n", " ")[:240]

    for cell in ids:
        result, directory = available.get(
            cell, ({"status": "missing", "reason": "No artifact was received"}, None)
        )
        suites = result.get("suites", {})
        status = result["status"]
        failed |= status in ("failed", "missing", "incomplete")
        failed |= check and any(
            suite.get("exit_code", 0) != 0 for suite in suites.values()
        )
        rows.append(
            "| "
            + " | ".join(
                map(
                    safe,
                    (
                        cell,
                        status,
                        result.get("reason", result.get("baseline_wheel", "-")),
                        suites.get("micro", {}).get("status", "-"),
                        suites.get("sessions", {}).get("status", "-"),
                        suites.get("deep", suites.get("editor", {})).get("status", "-"),
                    ),
                )
            )
            + " |"
        )
        if directory is not None:
            timings.extend(timing_rows(cell, directory, suites))

    timing_summary = ""
    if timings:
        timing_summary = (
            "\n\n### Selected timings\n\n"
            "Each cell shows median / p95 in milliseconds. For repeated session actions, "
            "p95 is calculated from independent session medians. Ratios divide candidate "
            "by baseline; above 1 is slower. Intervals use paired resampling. Single-pair "
            "smoke results have no interval.\n\n"
            "| Target | Operation | Plain | Baseline | Candidate | Ratio [95% CI] |\n"
            "| --- | --- | ---: | ---: | ---: | --- |\n"
            + "\n".join("| " + " | ".join(map(safe, row)) + " |" for row in timings)
        )
    return (
        "## Debugger performance comparison\n\n"
        + "\n".join(rows)
        + timing_summary
        + "\n\nTiming is report-only by default. See each artifact for paired timings, "
        "uncertainty, runtime/GIL observations, correctness and DAP transcripts.\n",
        failed,
    )


def timing_rows(cell, directory, suites):
    def milliseconds(values):
        if values is None:
            return "-"
        return f"{values['median_ns'] / 1e6:.3f} / {values['p95_ns'] / 1e6:.3f}"

    def row(label, baseline, candidate, comparison, *, plain=None, reason=None):
        text = reason or "No comparable pair"
        if comparison is not None:
            text = f"{comparison['median_ratio']:.2f}x"
            if candidate["count"] > 1:
                lower, upper = comparison["ci95"]
                text += f" [{lower:.2f}, {upper:.2f}]"
        return (
            cell,
            label,
            milliseconds(plain),
            milliseconds(baseline),
            milliseconds(candidate),
            text,
        )

    for suite, info in suites.items():
        if info["status"] in ("failed", "incomplete", "missing_report"):
            continue
        data = json.loads((directory / (suite + ".json")).read_text(encoding="utf-8"))
        summaries = data["summary"]
        if suite == "micro":
            execution = {
                (item["mode"], item["cell"]): item
                for item in summaries
                if item["workload"] == "calls" and item["metric"] == "execution"
            }
            candidate = execution.get(("attached", "candidate"))
            if candidate is not None:
                yield row(
                    "Attached Python calls",
                    execution.get(("attached", "baseline")),
                    candidate,
                    candidate.get("over_baseline"),
                    plain=execution.get(("plain", "plain")),
                    reason=candidate.get("not_comparable_reason"),
                )
            continue
        for item in summaries:
            metric = item["metric"]
            shape = tuple(item.get("shape", ()))
            if suite == "sessions":
                if item["scenario"] == "cli":
                    if not shape[1]:
                        continue
                    label = {
                        "launch_to_first_stack": "CLI launch to first stack",
                        "stack_deep": "Deep CLI stack request",
                        "next_to_stack_deep": "Deep CLI next to stack",
                        "pause_to_stack": "CLI pause to stack",
                    }.get(metric)
                else:
                    label = {
                        (
                            "breakpoint_modes",
                            ("conditional", 200),
                            "conditional_to_stack",
                        ): "Conditional breakpoint to stack",
                        (
                            "breakpoint_modes",
                            ("hit_count", 200),
                            "hit_count_to_stack",
                        ): "Hit-count breakpoint to stack",
                        (
                            "breakpoint_modes",
                            ("logpoint", 40),
                            "logpoint_wall",
                        ): "Logpoint loop execution",
                        (
                            "mutations",
                            (4,),
                            "set_variable_local",
                        ): "setVariable (local)",
                        (
                            "mutations",
                            (4,),
                            "set_expression",
                        ): "setExpression",
                        (
                            "exceptions",
                            ("raised",),
                            "exception_to_stack",
                        ): "Raised exception to stack",
                        (
                            "exceptions",
                            ("uncaught",),
                            "exception_to_stack",
                        ): "Uncaught exception to stack",
                    }.get((item["scenario"], shape, metric))
            elif suite == "deep":
                label = {
                    (
                        "breakpoint_scaling",
                        (256,),
                        "set_breakpoints",
                    ): "Configure 256 breakpoints",
                    (
                        "stack_scaling",
                        (256,),
                        "stack_page",
                    ): "Stack page at depth 256",
                    (
                        "stack_scaling",
                        (256,),
                        "stack_full",
                    ): "Full stack at depth 256",
                    (
                        "thread_scaling",
                        (128,),
                        "threads",
                    ): "List threads (128 workers)",
                    ("pytest", (), "exception_info"): "pytest exception inspection",
                    ("web", (), "request_to_first_stack"): "Flask request to stack",
                    (
                        "concurrent",
                        (),
                        "subprocess_to_first_stack",
                    ): "Child attach to stack",
                    (
                        "endurance",
                        (120, 12, 96),
                        "next_to_stack_deep",
                    ): "Endurance next to stack",
                }.get((item["scenario"], shape, metric))
            else:
                label = {
                    "launch_to_visible_stack": "VS Code launch to visible stack",
                    "step_to_visible_stack": "VS Code next to visible stack",
                }.get(metric)
            if label is not None:
                yield row(
                    label,
                    item.get("baseline"),
                    item.get("candidate"),
                    item.get("over_baseline"),
                    reason=item.get("not_comparable_reason"),
                )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    matrix = commands.add_parser("plan")
    matrix.add_argument(
        "--python-version", default="3.15", help="Python version or all"
    )
    matrix.add_argument("--platform", choices=("all", *PLATFORM_RUNNERS), default="all")
    cell = commands.add_parser("run")
    cell.add_argument("suite", choices=SUITES)
    cell.add_argument("--python-version", required=True)
    cell.add_argument("--runner", required=True)
    cell.add_argument("--id", required=True)
    cell.add_argument(
        "--candidate",
        type=Path,
        help="Preinstalled candidate directory instead of building a wheel",
    )
    cell.add_argument("--editor-only", action="store_true")
    cell.add_argument("--output", type=Path, required=True)
    cell.add_argument("--check", action="store_true")
    aggregate = commands.add_parser("summary")
    aggregate.add_argument("--matrix", type=json.loads, required=True)
    aggregate.add_argument("--reports", type=Path, required=True)
    aggregate.add_argument("--output", type=Path)
    aggregate.add_argument("--editor", action="store_true")
    aggregate.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "plan":
        import yaml

        workflow = yaml.safe_load(
            (ROOT / ".github" / "workflows" / "full-tests.yml").read_text(
                encoding="utf-8"
            )
        )
        try:
            planned = plan(
                workflow["jobs"]["test"]["strategy"]["matrix"],
                python_version=args.python_version,
                target_platform=args.platform,
            )
        except ValueError as exc:
            matrix.error(str(exc))
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
                print(
                    "matrix=" + json.dumps(planned, separators=(",", ":")),
                    file=stream,
                )
        else:
            print(json.dumps(planned, indent=2))
        return 0
    if args.command == "run":
        if args.check and args.suite == "quick":
            cell.error("--check requires the core or deep suite")
        return run_cell(args)
    report, failed = summary(
        args.matrix, args.reports, editor=args.editor, check=args.check
    )
    if args.output is None:
        print(report)
    else:
        with args.output.open("a", encoding="utf-8") as stream:
            stream.write(report)
    return int(failed)


if __name__ == "__main__":
    compare.install_cancellation_handler()
    raise SystemExit(main())
