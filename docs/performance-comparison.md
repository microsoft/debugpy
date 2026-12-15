# Neutral performance comparisons

The standalone `benchmarks` package compares released debugpy, this checkout,
and plain Python without importing either debugger's test harness. It implements
the first useful comparison in
[issue 11's incremental plan](https://github.com/microsoft/debugpy2/issues/11).
It does not change debugger behavior. The microbenchmark remains available as
`benchmarks.compare`; `benchmarks.sessions` measures what a debugger user waits
for across a complete session.

## Run in GitHub Actions

Open **Actions > Performance comparison > Run workflow**, select the branch
containing the benchmark changes, and choose a Python version, platform, and suite.
The default is Python `3.15` on platform `all` with suite `quick` and `check` off.

**Python version** selects one version (including free-threaded variants) or
`all`. **Platform** selects `ubuntu`, `macos`, `windows-x64`, `windows-arm64`,
or `all`. For example, Python `all` with platform `windows-x64` runs every
supported version on Windows x64. Selecting `all` in both dropdowns runs all
31 headless targets.

| Suite | What it runs |
| --- | --- |
| `quick` | Containment/reporting smoke tests, one short execution workload and one pass through each CLI session shape. For correctness, not a timing verdict. |
| `core` | Repeated measurements of four execution workloads plus stdlib session scenarios (`cli`, `breakpoint_modes`, `mutations`, and `exceptions`). |
| `deep` | Core plus breakpoint-count, stack-depth, and thread-list scaling curves, pytest exceptions, Flask attach, concurrent/subprocess debugging, and endurance/resource measurements. Includes one separate pinned Ubuntu VS Code job on Python 3.12, regardless of the headless filters. |

Full Tests supplies the target list and exclusions. Windows ARM64 starts at
Python 3.11, so selecting Python `3.10` with platform `windows-arm64` is an
error. The workflow pairs two isolated installed wheels under the same
interpreter; it will neither build debugpy 1 from an sdist nor substitute a
different runtime or architecture. If pip selects the released
universal wheel instead of a native wheel, the report shows its filename.
An unavailable baseline wheel is reported as unsupported and the candidate
still runs the headless suites.
Setup, correctness, and cleanup failures are failures, not unsupported results.
The run summary includes every expected target, even those with no artifact.
Selected timings show median and p95 in milliseconds, with candidate/baseline
ratios and paired 95% intervals where comparable.
Each target has its own artifact with wheel metadata, raw reports, runtime
observations and DAP transcripts. Timing is report-only by default. The
optional `check` input is available for `core` and `deep` only. It gates the
microbenchmarks, not sessions or the UI. Leave it off on shared runners.

## Local setup

The benchmarks support Windows, Linux, and macOS. Python 3.10+ is required for
both the driver and the selected workload interpreter. A run uses **one exact
Python executable** for plain, baseline, and candidate. The core benchmarks
use only the standard library.

Install the pinned released baseline, currently **debugpy 1.8.22**, into a fresh,
separate directory. Do not install it over the candidate or into an existing
debugger environment. From the repository root in PowerShell:

```powershell
C:\Python312\python.exe -m pip install --only-binary=:all: --no-deps `
  --target C:\perf\baseline -r .\benchmarks\requirements-baseline.txt

C:\Python312\python.exe -m benchmarks.compare `
  --python C:\Python312\python.exe `
  --baseline C:\perf\baseline --candidate .\src `
  --output C:\perf\comparison.json
```

`--baseline` and `--candidate` name directories **containing** a `debugpy`
package, not the package directories themselves. Every child has an empty
temporary working directory, an explicit package search path, disabled user
site packages/bytecode writes, and the same hash seed. Inherited `DEBUGPY*`,
`PYDEVD*`, and `PYTHON*` overrides are removed before the declared settings are
applied. The report retains removed names, not potentially sensitive values.
Launch transcripts contain only the controlled Python/debugger overrides,
never a dump of the host environment.

The report records actual package paths and versions, package-content SHA-256
fingerprints, candidate Git revision/dirty status where available, driver and
workload fingerprints, Python executable/build/architecture, and tracing
observations. The source fingerprint is checked again after the run. A dirty
checkout is identifiable, not silently described as its committed revision.

## Work and correctness

### Execution microbenchmarks

Each of four deterministic workloads runs in the following configurations:

| Workload | Checked result |
| --- | --- |
| `lines` | Sum of bounded integer values in a tight line loop |
| `calls` | Count accumulated through Python function calls |
| `exceptions` | Sum of values from deliberately caught exceptions |
| `stdlib` | Checked values from repeated standard-library JSON decoding |

| Configuration | Work performed |
| --- | --- |
| Plain Python | No debugger imported; before/after controls surround each workload |
| `imported` | Debugger imported, no listen or client |
| `listening` | Listening on an ephemeral loopback port, no client (default on Windows; opt-in via `--modes listening` on Linux and macOS) |
| `attached` | Fresh adapter and configured launch, no breakpoints |
| `unreachable` | One verified breakpoint in a function that never runs |
| `interactive` | One breakpoint, stack/scopes/locals/paged list inspection, one `next`, then continue |

Every process is fresh, including warmups and calibration. The neutral DAP
requests and client capabilities are identical for both debuggers. On stdio,
the client lets debugpy 1.8.22 send its final socket notification after the
disconnect response before closing stdin. Disconnect request timing still ends
at the response, and a clean exit is still required. Launches use
the same program, arguments, interpreter, internal console, and explicit
uncaught-exception filter. Other launch options retain shipping defaults.
`--settings controlled` instead explicitly aligns Just My Code, subprocess
debugging, output redirection, and return-value display; these are separate
result sets, not default results.

Interactive samples must stop in `main` at the designated line, expose the
expected logical user stack, return the correct iteration count and the three
requested list values, and step to the designated next line in the same
thread. Internal frame IDs and variable-reference IDs are not correctness
values. All modes validate exact marker order, workload checksum, completed
iterations, interpreter/package identity, normal exit, and owned cleanup.
Unexpected output, wrong stops/values, unsuccessful requests, malformed frames,
EOF, timeouts, and incomplete cleanup fail the run. Failed samples retain raw
evidence but are not summarized as timing results.

The benchmark starts the root process suspended and assigns it to a Windows Job
Object before resuming it. This keeps native virtual-environment launchers from
spawning an interpreter outside the job; debuggees and listening adapters stay
in the job as well. Success waits for the complete job to exit.
On Linux and macOS a foreground supervisor creates and owns a new session before
starting the command. It tracks all process groups within it, including the
group created by the debugger's launcher. Cleanup joins a group within that
session before signalling it, so it cannot signal a reused ID outside the
owned session. The supervisor also cleans up if its control socket closes.
Default POSIX runs stay within that foreground session (`PORTABLE_MODES`).
When `--modes listening` is explicitly selected on Linux or macOS, the
supervisor enables pre-launch detached-adapter containment for the unmodified
`debugpy.listen(("127.0.0.1", 0))` out-of-process adapter (`PR_SET_CHILD_SUBREAPER`
reparenting plus `/proc` `(ppid, starttime)` chains and `pidfd` termination on
Linux; `libproc` `PROC_PIDTBSDINFO` start-time plus exclusive per-sample
temporary `cwd` vnode tracking on macOS). The workload records the bound
ephemeral endpoint, and normal completion waits for all owned processes
(including the daemonized adapter exiting after socket close). If forced
termination is required or any owned process survives cleanup, the sample fails
with structured `cleanup` diagnostics (`remaining_pids`, `detached_scope`, and
error details). This is not a general process sandbox. Success waits for owned
processes and readers to exit. If removing the working directory fails, the
sample fails with `cleanup.directory_error` without losing the workload result
or any earlier benchmark failure.

### Everyday debugging journeys

| Scenario | What it exercises and verifies |
| --- | --- |
| `cli` | Two shapes with shallow/deep stacks and small/larger lists; sparse/denser breakpoint sets; locals, watches and REPL; repeated next/step in/step out across modules; continue and pause. Verifies source locations, stack depth, values, stops, checksum, and exit. |
| `breakpoint_modes` | Isolated hot-loop comparisons for conditional breakpoints (`step % 50 == 49`), hit-count breakpoints (`%50`), and formatted logpoints (`{step}:{acc}`), verifying exact stop counts/values or all emitted logpoint messages without stopping. |
| `mutations` | Repeated `setVariable` (frame local and object attribute) and `setExpression` (subscript and frame local) edits, checking advertised capabilities and verifying both the DAP responses and the post-resume Python execution results. |
| `exceptions` | Standalone stdlib `raised` (caught `ValueError`s) and `uncaught` (caught exceptions ignored, then unhandled `RuntimeError` termination) filters, verifying exact stop locations, `exceptionInfo`, and expected zero vs. non-zero debuggee exit. |
| `breakpoint_scaling` | Single-variable scaling curve across `1, 16, 64, 256` ordinary line breakpoints on one generated module, recording `setBreakpoints` latency, wire response bytes, and verified counts. |
| `stack_scaling` | Single-variable recursion scaling across depths `8, 32, 128, 256` with fixed breakpoints and locals, measuring both paged (`levels=20`) and full `stackTrace` latency, frame counts, and wire response bytes, withholding ratios if frame counts differ. |
| `thread_scaling` | Single-variable worker-thread scaling across `1, 8, 32, 128` barrier-synchronized named workers (`perf-worker-*`), measuring `threads` latency, wire response bytes, and logical worker-set equivalence (withholding ratios if returned thread sets differ). |
| `pytest` | Launch a real failing test, inspect a local on the way to the assertion, verify the raised exception and pytest exit status. |
| `web` | Wait for a Flask service to listen before connecting the debugger over loopback, then debug a request and verify its response. This is cooperative socket attach, not native PID injection. |
| `concurrent` | Run an asyncio task with native zlib work on a worker thread; verify a conditional breakpoint, logpoint output, and a breakpoint and locals in a separately debugged child. |
| `endurance` | Repeat 120 stop/resume cycles in one process with automatic GC disabled to expose retention; collect resources as described below. This is diagnostic, not a memory-leak verdict. |
| VS Code (separate Ubuntu job) | A pinned desktop editor and minimal adapter extension launch and step through the same fixture. The renderer measures from clicking Start Debugging or Step Over to the expected visible Call Stack row, and separately checks the actual stops, checksum, and exit. Does not benchmark Python extension startup or compare directly with headless DAP numbers. |

```powershell
C:\Python312\python.exe -m benchmarks.sessions `
  --baseline C:\perf\baseline --candidate .\src `
  --output C:\perf\sessions.json
```

Install `benchmarks/requirements-deep.txt` to select `pytest`, `web`, or
`--resources`. For example, use `--scenarios pytest web concurrent endurance
--resources` to run the deep journeys locally. These runs have a separate
report with the `debugging_sessions` suite identifier. It retains all repeated
action timings, observations and DAP messages. Comparisons use independent
session pairs: the median action time within each session is one observation.
P95 of session medians and the median of within-session p95s are recorded
separately. A step is measured to both its stop and to a usable stack. When
`stepOut` lands on different lines, the one-request ratio is withheld; the
separate journey metric measures reaching the same post-call location,
including an extra `next` if needed. Over-fetched variable pages likewise get
no ratio. Results with different or unstable effective GIL states are not
compared.

With resource collection enabled, the runner takes process-tree RSS and
handle/FD snapshots at a pre-first-stop `baseline` checkpoint, at defined
`suspended` checkpoints, and at a post-resume `idle` quiescence checkpoint. It
records both suspended growth (`suspended_*_growth`) and post-quiescence
retention (`retained_rss_bytes` and `retained_handles_or_fds`, computed as
`idle - baseline`), plus live CPU while the fixture blocks awaiting a loopback
connection. The RSS peak is **sampled**, not a kernel high-water mark; it sums
resident sets and can count shared pages more than once. Windows also reports
the job's CPU, total process count and peak commit (not RSS); Linux reaps and
accounts for exited descendants, and macOS CPU totals cover the root plus
descendants that were waited for. Resource figures are diagnostic and are not
pooled across platforms.

## Microbenchmark process-tree resources

Report version 2 records lifetime resource use in each sample's `resources`
object, including controls, calibration, and warmups. These totals cover more
than the timed workload: they include process startup and shutdown.

On Linux and macOS, the source is `posix_wait4`. The supervisor reports combined
user and system CPU time in `cpu_time_ns` as it reaps workload processes. The
`cpu_scope` is `contained_tree` on Linux (including opt-in `listening` runs,
where `PR_SET_CHILD_SUBREAPER` reparents and reaps the daemonized adapter via
`wait4`), and `root_and_waited_descendants` on macOS, where descendants count
only if their usage was collected through waits (so double-forked `listening`
adapters are contained for cleanup and socket closure, while CPU accounting
covers the root and waited children). Use these figures to compare runs on the
same OS; no peak memory or process counts are collected here.

On Windows, the source is `windows_job`. The driver reads the raw Job Object
counters after process exit and before closing the handle. These totals include
descendants that have already exited.

| Field | Meaning |
| --- | --- |
| `user_cpu_100ns`, `kernel_cpu_100ns` | Cumulative user-mode and kernel-mode CPU time in Windows 100 ns ticks. |
| `total_processes` | Number of processes associated with the job over its lifetime, including those that exited. |
| `active_processes` | Number of processes still in the job at readout (zero after complete job exit). |
| `terminated_processes` | Number of processes terminated for a job limit violation, not the number of exits. |
| `peak_job_memory_bytes` | High-water mark of committed memory charged to the job as a whole, in bytes. This is not RSS (resident working set) or a single-process peak. |

`status: "collected"` means the counters were read; zero is a valid value. If
setup or teardown prevents readout, `status: "not_collected"` gives a `reason`
instead. A failed Windows Job Object query yields `status: "error"` and the
query error without counters. Failed samples that reach readout can still carry
resource values from their partial run, including forced shutdown. Resource
data is diagnostic; it does not change correctness checks, cleanup, or timing
verdicts.

## Timing boundaries

All raw times are integer nanoseconds. Execution uses debuggee-side
`perf_counter_ns()` markers around the workload only, excluding imports,
adapter/interpreter startup, inspection pauses, and shutdown.

| Metric | Boundary |
| --- | --- |
| `adapter_startup` | Root process creation to initialize response received |
| `initialize` | Initialize request sent to response received |
| `launch_to_initialized` | Launch request sent to initialized event received |
| `session_startup` | Launch request sent to configured launch response received |
| `execution` | Debuggee-side timed workload start to end |
| `import`, `listen` | Debuggee-side API call duration, outside execution |
| `stack_trace`, `scopes`, `variables_*`, `disconnect` | Request sent to response received |
| `next` | Step request sent to the next stopped event |
| `breakpoint_delivery` | Debuggee checkpoint marker to stopped event receipt |
| `continue_response` | Continue request to response |
| `resume_delivery` | Continue request to debuggee resumed marker |
| `shutdown` | Disconnect initiation to complete process-tree exit |
| `process_total` | Root creation to complete process-tree exit; not tracing overhead |
| `marker_overhead` | Report-only debuggee checkpoint-marker emission cost |

The interactive breakpoint is **before**, not inside, the timed workload.
Those samples measure stopping/inspection/stepping separately while leaving
the breakpoint installed during execution. They are not hot-loop breakpoint
throughput benchmarks. Delivery includes marker emission/transport overhead;
plain controls measure that overhead independently, without subtracting it.
Supported interpreters on Windows, Linux and macOS provide a shared monotonic
performance-counter clock across processes for these markers.

## Statistics and checking

By default the driver calibrates each workload to at least 100 ms of plain
execution, runs three discarded-but-retained warmups, then 25 measurements per
configuration. Workload and complete debugger-configuration order are randomized with recorded `--seed`; baseline and
candidate sessions are interleaved within each configuration, and plain controls
bracket each workload.
Warmups/calibration never enter summaries.

Calibration targets plain Python and does not secretly reduce work for a slow
debugger. A debugger that cannot finish that same work within `--timeout`
produces an explicit failed run. Use fixed `--iterations` for bounded diagnostic
runs, not as evidence that the short plain controls meet the signal threshold.

The [versioned JSON contract](../benchmarks/schema.json) retains every sample,
effective common settings, canonical correctness, output, exits, cleanup, and
every sent/received DAP message with its timestamp. Summary rows identify the
workload/configuration/cell/metric and retain sample count, median, p90/p95/p99,
relative p90-minus-p10 spread, and a 95% bootstrap median interval (2,000
resamples). Execution rows include debugger/plain ratios; candidate rows
include candidate/baseline ratios and paired-bootstrap ratio intervals.
Each ratio also retains the median difference and its bootstrap interval in
nanoseconds, so practical-effect uncertainty is visible. Comparable candidate
rows participate in the overall check except `marker_overhead`, which diagnoses
the benchmark's own checkpoint emission and remains report-only.
There is deliberately no overall winner/resource score.

Released debugpy 1.8.22 ignores the list request's `start`/`count` and returns
all indexed children plus presentation groups. The driver validates the
requested values and records the actual indexed/total counts and response-body
bytes. It does **not** call that equivalent paging work: `variables_page` and
interactive `process_total` rows receive `non_equivalent_work`, no
candidate/baseline ratio, and an inconclusive check outcome. Other operation
rows remain available. This makes the baseline's limitation visible instead of
crediting the candidate for returning less data. Use a selection such as
`--modes attached unreachable` to avoid the non-equivalent interactive paging
work; the check still includes the other comparable operations in those modes.

`--check` enables exit-code enforcement:

| Exit | Meaning |
| --- | --- |
| 0 | Report-only successful execution, or a qualified check within threshold |
| 1 | Correctness, setup, protocol, cleanup, or execution failure |
| 2 | Qualified regression, with `--check` |
| 3 | Statistically inconclusive, with `--check` |

A qualified regression needs at least **20 measurements** for both cells,
stable controls and cell samples, a ratio interval wholly above
`--slowdown` (default 1.10), and a difference interval wholly at or above
`--minimum-effect-ms` (default 1 ms). `--max-spread` defaults to 0.20.
Controls also reject excessive before/after drift and execution below half the
calibration target. Short/noisy controls and small sample sets are
**inconclusive**, never passing performance checks. "Within threshold" is not
proof of equivalence or improvement: it requires the ratio interval's upper
bound at/below the slowdown threshold or the difference interval's upper bound
below the practical-effect threshold. An interval crossing either relevant
boundary is `inconclusive_interval`, not a pass. Report-only mode records the actual
verdict; exit 0 does not turn inconclusive data into a passing check.
A qualified regression in any comparable row is still a regression even when
other rows are inconclusive; per-row outcomes remain authoritative.

Use an idle, consistent machine for decisions. Record power/thermal conditions
externally and choose affinity appropriate to the workload. Shared CI runners
are useful for exercising/reporting the comparison, not establishing a
production speedup. The manually dispatched **Performance comparison** workflow
uses the same interpreter for both debuggers within each target and retains
each target's reports and DAP transcripts under `performance-<target-id>`, even
on failure when available. Ordinary pull requests run harness correctness tests,
not timing thresholds.

A quick **diagnostic**, not a statistically qualified performance result:

```powershell
C:\Python312\python.exe -m benchmarks.compare `
  --baseline C:\perf\baseline --candidate .\src `
  --output C:\perf\smoke.json --samples 3 --warmups 0 `
  --iterations 1000 --workloads calls
```

Use `--candidate-backend settrace` for a **separate diagnostic run** with
`DEBUGPY_USE_SETTRACE=1`; it does not change upstream's shipping configuration.
Never pool those samples with candidate-default results. Reports are
creation-only: use a new output path instead of overwriting earlier evidence.

## Replayable randomized stress and hotspot search

`benchmarks.stress` is an opt-in exploratory runner for uncovering latency and
resource outliers across seeded, mixed DAP sessions (`setBreakpoints` edits
with conditions/hit counts/logpoints, `threads`, full and paged `stackTrace`,
`scopes`/`variables` locals, children, and indexed pages, `evaluate` in `watch`
and `repl` contexts, `setVariable`/`setExpression` on dedicated scratch locals,
caught exceptions, and `next`/`stepIn`/`stepOut`/`continue`). Stress runs are
report-only and never feed `benchmarks.compare --check` thresholds:

```powershell
C:\Python312\python.exe -m benchmarks.stress `
  --baseline C:\perf\baseline --candidate .\src `
  --seed-start 1000 --seed-count 20 --max-stops 10 --resources `
  --output C:\perf\stress-campaign.json

C:\Python312\python.exe -m benchmarks.stress `
  --baseline C:\perf\baseline --candidate .\src `
  --replay C:\perf\stress-campaign.json --seed 1002 --repeats 10 `
  --output C:\perf\stress-replay-1002.json
```

Each seed generates a canonical logical plan against
`benchmarks/fixtures/stress_app.py` (which binds canonical and scratch locals
on entry across all six workload functions so stepped stops remain inspectable
without extra pre-check roundtrips). `--replay` re-executes the recorded plan
verbatim, with optional `--seed` selection and `--stop-limit` prefix slicing.
Failed or uncleaned runs exit `1`, retain full DAP transcripts and failure
records, and are excluded from clean timing summaries. Paired `baseline` vs.
`candidate` runs compare step-level `stop_context` and `observed_work` and
withhold `over_baseline` ratios whenever logical work diverges (for example on
`variables_page`, where debugpy 1.8.22 ignores indexed paging). `top_outliers`
ranks in-session stop actions (`stop_index >= 0`) separately from process
startup.

An initial 20-seed Windows x64 Python 3.15 campaign (`seeds 1000..1019`, 10
stops/seed, 60/60 clean runs across `debugpy==1.8.22`, candidate `monitoring`,
and candidate `settrace`) followed by 10x unprofiled replays of top outlier
`seed=1002` established two reproducible hotspot classes for follow-up:

- **Inspection/mutation roundtrips vs. `debugpy==1.8.22` (`monitoring`)**:
  all stop-phase actions stayed under ~25 ms with lower session RSS retention
  (~+1.2 MB vs. ~+14.5 MB in 1.8.22) and faster startup (`initialize` and
  `launch_to_initialized` ~0.56x), while multi-roundtrip variable operations
  remained consistently slower (`set_variable` 15.70 ms vs. 5.49 ms, 2.86x,
  95% CI [2.56x, 3.09x], +10.21 ms across 60 step pairs; `variables_children`
  10.44 ms vs. 4.01 ms, 2.60x, 95% CI [2.29x, 3.05x], +6.43 ms across 50 pairs).
- **Paused-session operations under `settrace` vs. `monitoring`**: on
  `seed=1002` (`repeats=10`), `edit_breakpoints` measured 44.16 ms vs. 23.29 ms
  (1.90x, 95% CI [1.75x, 2.21x], +20.86 ms across 70 pairs) and `evaluate_repl`
  measured 11.66 ms vs. 2.02 ms (5.78x, 95% CI [4.36x, 7.29x], +9.64 ms across
  30 pairs).

## Variance reporting, baseline pinning, and runner drift

The benchmark suite is an internal engineering tool used to guide development
and verify targeted optimizations. It is **not** part of the release pipeline,
never blocks or runs during releases, and never attaches benchmark bundles to
GitHub Releases.

### Gated vs. report-only suites and investigation rule

- **Gated (`--check`)**: Restricted to calibrated low-variance
  `benchmarks.compare` microbenchmarks on controlled hosts (`>= 20` samples,
  enforced `plain` control stability and `--max-spread`).
- **Report-only**: `benchmarks.sessions`, `deep` scenarios (frameworks,
  subprocesses, attach, endurance, scaling curves), the Ubuntu VS Code
  rendering job, and `benchmarks.stress` never fail on wall-clock variance;
  they exit `1` only on correctness, protocol, timeout, or cleanup failures.
- **Explicit row states**: Summary rows distinguish comparable ratios
  (`over_baseline`), withheld non-equivalent or unsupported rows
  (`not_comparable_reason` / `unsupported`), and statistically noisy or
  under-powered intervals (`inconclusive_interval`, `unstable_*`,
  `insufficient_samples`).
- **Investigation trigger for report-only suites**: Treat a report-only timing
  shift as an actionable optimization target when backed by **>= 8 paired
  runs**, a **paired 95% CI lower bound > 1.25x**, and a **median delta >= 5
  ms** (or monotonic post-quiescence retention in `endurance`). For example, in
  8 paired Windows Python 3.15 `thread_scaling` runs, `threads` stayed sub-4 ms
  at 1, 8, and 32 workers (`1.52 ms`, `2.19 ms`, `3.94 ms`) before jumping at
  128 workers to `28.07 ms` vs. `1.55 ms` (`18.15x`, 95% CI `[9.77x, 21.70x]`,
  `+26.53 ms` at `5,184 B` vs. `5,049.5 B`), cleanly crossing the trigger while
  smaller worker counts stay below the 5 ms practical floor.

### Baseline retention and runner-drift attribution

- **Live wheel pairing instead of historical raw-timing storage**: Dedicated
  long-term storage for raw historical timings is intentionally deferred.
  Every run pairs the candidate live against the pinned wheel in
  `benchmarks/requirements-baseline.txt` (`debugpy==1.8.22`, and later a pinned
  released `2.x` wheel) plus `plain` Python controls on the same interpreter
  and host. Routine `workflow_dispatch` artifacts (`performance-<target-id>`)
  use standard GitHub Actions retention, and optimization PRs or issues attach
  supporting JSON reports directly rather than committing benchmark artifacts
  to git.
- **Pinning and host metadata**: Reports record `schema_version`,
  `driver_fingerprint`, `workload_sha256` / `fixture_sha256`, wheel filenames
  and package SHA-256 digests, Python build/GIL/tracing-backend observations,
  and `host` metadata (`cpu_model`, `logical_cpus`, `image_os`,
  `image_version`, and `runner_name` from GitHub-hosted runner environment
  variables when present).
- **Separating runner drift from debugger changes**:
  1. Within a single run, interleaved `plain` controls and the pinned
     `requirements-baseline.txt` wheel absorb shared host thermal/load and
     runner-image changes.
  2. Across separate ad-hoc runs, if `plain` or pinned-baseline raw medians
     shift alongside `host.image_version` / `host.cpu_model` while paired
     `candidate / baseline` ratios remain stable, attribute the shift to
     runner, OS, or CPython build drift rather than debugger code.
  3. Do not compare raw nanoseconds across runs whose `driver_fingerprint` or
     `workload_sha256` / `fixture_sha256` differ.
- **Ownership**: Repository maintainers update
  `benchmarks/requirements-baseline.txt` through ordinary pull requests when
  advancing the pinned comparison target.

## Scope limits

The suite does not measure native attach-by-PID, arbitrary user daemonization
outside opt-in `listening` mode, or editor-extension startup. Platform-specific
resource scopes and shared-runner noise limit the decisions that can be made
from one dispatch. Use raw artifacts and repeat the same profile on a stable
runner before drawing conclusions about historical changes.
