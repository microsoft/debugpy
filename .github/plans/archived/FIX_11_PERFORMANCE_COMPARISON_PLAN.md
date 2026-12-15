# Issue 11 — Reproducible performance comparison

## Context

- **Kind:** feature. The issue-numbered `FIX_11` filename is for plan discovery, not a bug/RCA classification.
- **Source issue:** [microsoft/debugpy2#11](https://github.com/microsoft/debugpy2/issues/11).
- **Goal:** add a reproducible performance comparison check between released debugpy and this debugpy2 checkout, using neutral fresh-process DAP measurements and correctness gates.
- **User impact:** developers can distinguish startup, measured execution, interactive latency, and shutdown costs, inspect the underlying evidence, and explicitly request a statistically qualified comparison without adding a noisy ordinary-PR timing gate.
- **Authority:** `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: existing_plan`; issue 11 and its linked planning-branch documents:
  - `docs/planning-notes/feature-gap-exploration/perf_comparison_plan.md`
  - `docs/planning-notes/feature-gap-exploration/perf_comparison_plan_addendum.md`
- The caller already fetched and read those documents. This artifact materializes the caller's supplied scope, decisions, and `HANDOFF_CONTEXT`; the planner did not independently fetch the issue or research the documents.
- **Caller-selected incremental delivery boundary:** the Windows-core scope below is derived from the issue-linked Phase 1–4 addendum. This records the caller's incremental scope selection, not separate human approval of that detailed subset. Later roadmap items remain follow-up, not implied support.
- **Follow-up:** [microsoft/debugpy2#239](https://github.com/microsoft/debugpy2/issues/239) tracks deferred coverage and is linked in the documentation; that coverage is not implemented here.
- **PR / issue:** no PR exists; issue 11 remains open, per the caller's latest checkpoint.
- **Repository / base:** the caller's latest GitHub API observation confirms `microsoft/debugpy2` is **PRIVATE** and `main` remains `820fdf5372ccdcee718183f94b7dbb541654972a`.
- **Status:** W03–W12 complete within the actual Windows-core implementation, local validation, and source-review scope. W13 archival is complete and verified by the trusted host, per the caller; the current `PLAN_PATH` is `.github/plans/archived/FIX_11_PERFORMANCE_COMPARISON_PLAN.md`. W14/W15 remain pending. Both concrete local review findings are resolved; no qualified passing performance check or speedup is claimed, and remote manual-workflow execution remains unverified.
- **Last checkpoint:** 2026-11-11.

### Resume identity

| Item | Retained value / provenance |
| --- | --- |
| Target | `microsoft/debugpy2` |
| Worktree | `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-11-add-a-performance-comparison-check-e084eb` |
| Private artifact root | `C:\Users\hechang\.copilot\session-state\f1097512-d46d-4c05-98f9-483d859c8636\files` |
| Branch | `heejaechang-performance-comparison-check` — caller-reported snapshot |
| Starting source revision | `820fdf5372ccdcee718183f94b7dbb541654972a` |
| Initial repository state | Clean before implementation, per caller; materializing this plan changes that state |
| Initial development platform | Windows AMD64, CPython 3.14.6 |
| Released baseline | Exactly `debugpy` v1.8.22, observed by the caller through the GitHub API; do not silently substitute a later release |
| Benchmark interpreter | Both cells used the same selected CPython 3.14.6 executable, per caller; the executable's absolute path was not supplied in this UPDATE and must not be inferred from environment preparation |
| Isolated baseline installation | Exactly debugpy 1.8.22, installed using `uv --no-deps` from the new pinned manifest into private artifacts `baseline`; existing debugger environments preserved |
| Native-test preparation | `native/environment/environment.json`, relative to the private artifact root |
| Preparation SHA256 | `1781e025fc67df50ec02e3be9f57ac928e9f912f5f9cb46aa13107a18642a947` — caller supplied |
| Prepared native-test executable | `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-0fb93900cf39ef3d\Scripts\python.exe` |

The preparation receipt alone is not execution proof. The latest caller-supplied native and live evidence is recorded below, independently of preparation. Native tests used the existing receipt with expected revision `820fdf5372ccdcee718183f94b7dbb541654972a` and `require_clean=false`.

### Scope and non-goals

Deliver four deterministic workloads:

1. Line loop.
2. Function calls.
3. Caught exceptions.
4. Standard-library task.

Cover plain Python plus these debugger configurations:

| Configuration | Required observation |
| --- | --- |
| Plain Python | Control execution and canonical workload result, without importing either debugger |
| Imported, inactive | Cost with the selected debugger imported but inactive |
| Listening, no client | Cost while listening without a DAP client |
| Attached, no breakpoints | Cost with an attached client and no breakpoints |
| Unreachable breakpoint | Cost with a configured breakpoint that the workload never reaches |
| Interactive | A breakpoint and `next`, `stackTrace`, `scopes`, and paged `variables`, with correct canonical requested values, actual returned work/bytes, and separately reported latency; unequal paging work is not a comparable latency result |

Exercise the real neutral driver against both released baseline and candidate in all initial configurations. Demonstrate candidate shipping-default and forced-settrace operation; do not imply that this exercises the full supported Python/platform/backend matrix. Plain controls have no debugger backend.

The implemented local core is Windows AMD64 / CPython 3.14.6. Windows Job Objects contain the root before debugger code is released; unsupported platforms fail explicitly rather than claiming portable containment. The manual workflow targets Windows / Python 3.12 but has not executed remotely.

Out of scope: full process-tree resource accounting, portable containment, stress/scaling and operations suites, framework suites, subprocess suites, attach-by-PID suites, integration/endurance suites, the full measured performance matrix, historical drift tracking, debugger-product behavior changes, a production-performance-improvement claim, release readiness, and merging the PR. Deferred work is tracked in [issue 239](https://github.com/microsoft/debugpy2/issues/239), not delivered by this checkpoint. Process-tree **cleanup** remains required even though process-tree resource **measurement** is deferred.

## Constraints & policies

- This is native-host feature work, not a fix-loop controller handoff. No failing-before bug reproduction or root-cause analysis is required.
- The planner only writes this plan. Implementation, execution, Git, publication, and monitoring belong to the entrusted host and selected source owners.
- Preserve the actual worktree and private artifact binding above; do not retarget to another checkout or a shared artifact directory.
- Benchmark measurements must use a neutral external DAP driver, not either debugger's native test harness. Native regression tests may test the new benchmark harness itself.
- Compare the same selected Python executable, identical requested operations, and normal shipping defaults. Keep the candidate's explicitly requested `DEBUGPY_USE_SETTRACE=1` run separately identified rather than presenting it as the default.
- Caller-reported support context: packaging supports Python >=3.9; tox covers 3.9–3.15. Python 3.12+ normally uses monitoring; `DEBUGPY_USE_SETTRACE=1` selects the alternate engine. These facts are not a claim that all combinations have been tested.
- Install the exact baseline package in a private isolated directory. Preserve existing debugger environments and keep automation dependencies separate from selected debugger interpreters.
- Use fresh processes, warmups, randomized configuration order, plain-Python ratios, per-operation latency, exact identity, and retained raw samples.
- Keep startup, debuggee-side measured execution, interactive latency, and shutdown distinct. Interactive stops must be outside the measured execution region so paused time cannot masquerade as tracing overhead.
- Correctness is a prerequisite to a passing measurement. Wrong stops, stacks, values, or output; failed requests; timeouts; and unstable controls cannot pass.
- Identical requested paging operations are not proof of equal returned work. Preserve correct canonical requested values plus `paging_honored`, returned indexed/total counts, and `response_body_bytes`. Overfetch marks `variables_page` and interactive `process_total` as `non_equivalent_work`, omits their candidate/baseline `over_baseline` ratios, and prevents a passing full-suite check. The full check is inconclusive unless a separate qualified comparable row establishes regression, in which case regression still wins.
- Clean complete creation-owned process trees and reader threads on success and failure, and join owned work during cancellation. Never use machine-wide process-name cleanup or infer cleanup from a process count.
- Keep private debugpy2 source and evidence out of public debugpy outputs. Distinguish neutral DAP observations from native regression, editor, tracing-callback, or native-code evidence.
- The user already entrusts implementation, tests, validation, commits, pushes, opening a PR, and CI/review repairs through ready-to-merge. Do not request repeated permission for that scope. Merging is explicitly forbidden.
- Preserve target instructions and definitions. The host owns applicable quality gates, successful commit/push verification, follow-up issues, and creation-owned cleanup. Keep issue 11 open until its PR is merged; do not merge to satisfy closeout.
- Keep this as the single authoritative plan. The planner does not archive it. At PR preparation, the trusted host follows the source archival procedure; later updates use the resulting archived path, without creating an active duplicate.

## Acceptance Contract

1. **Observable change:** a standalone CLI produces a reproducible, correctness-qualified comparison of released debugpy and this checkout, with transparent timing boundaries and an explicitly opt-in comparison check.
2. **Success criteria:**
   - [x] The four workloads and all initial configurations execute in fresh processes for released baseline and candidate on Windows AMD64 / CPython 3.14.6: `core-default.json` retains 144 semantically passing samples.
   - [x] Real calibration exercises the default 25 measurements / 3 warmups: five calibration samples, 12 warmups, and 100 measured samples completed. The diagnostic all-configuration runs explicitly used zero warmups.
   - [ ] Randomized configuration order is retained with the report. This existing requirement is not separately proved by the supplied checkpoint; do not infer it from sample totals.
   - [x] The same selected CPython 3.14.6 executable and identical requested operations are used for baseline/candidate; default and candidate-only forced-settrace runs remain explicit and separate. Equal paging requests are not represented as equal work when overfetch occurs.
   - [ ] A versioned JSON report contains exact interpreter identity, debugger package/source fingerprints, workload revision, effective settings, warmups, every raw sample, and the complete timestamped DAP transcript. Three real reports passed the new schema, but a field-by-field proof of this entire requirement was not supplied.
   - [x] Real reports and transcripts retain observed canonical results; native tests exercise explicit wrong-stop/output/inspection and timeout failure handling rather than timing-only success.
   - [ ] Startup, measured execution, interactive latency, and shutdown are distinct metrics, and breakpoint/inspection/stepping pauses do not contaminate measured execution. Implementation/local evidence is complete as reported, but proof of every timing boundary was not itemized in the supplied facts.
   - [ ] Debugger/plain and candidate/baseline ratios, medians, p90/p95/p99, and bootstrap confidence intervals are available per applicable metric. Statistical/check coverage and parameters are supplied below; a field-by-field proof of every summary is not supplied.
   - [x] Requested page values must be canonically correct while actual returned indexed/total work and response bytes remain visible. Non-equivalent paging has no candidate/baseline latency ratio for `variables_page` or interactive `process_total` and cannot produce a passing full-suite check; a separate qualified comparable-row regression still reports regression.
   - [x] Wrong stops/output/inspection, timeouts, and unstable controls are nonpassing. Native coverage and the real unstable-control `--check` exit 3 establish these paths within the local scope.
   - [ ] Failed requests are nonpassing rather than successful or silently omitted measurements. This existing requirement was not separately itemized in the supplied test coverage.
   - [x] The opt-in check uses confidence on both the ratio and practical effect, minimum sample count, spread, control drift, and signal guards. For otherwise qualified comparable rows, ratio and median-difference intervals use the same bootstrap draws: regression requires the lower ratio bound to exceed the slowdown limit and the lower difference bound to meet the practical-effect floor; `within_threshold` requires the upper ratio or practical-effect bound to be within policy; otherwise the result is `inconclusive_interval`. Two focused ratio/effect boundary tests cover the correction. The documented manual/optional-check path adds no ordinary-PR timing gate; actual local results do not claim a qualified pass.
   - [x] Complete created Windows jobs, root processes, and readers are awaited/reaped/joined on success and failure. Native coverage includes Job assignment failure and descendant cleanup after error/shutdown timeout; live comparison samples required zero forced cleanups.
   - [x] Deterministic native tests cover DAP framing, response correlation, timeouts, deliberately incorrect stop/inspection/output, statistical/check decisions, overfetch, and cleanup: the final file run passed 58/58 with zero skips/failures/errors, including the two focused ratio/effect boundary tests. The earlier 56-case milestone and intermediate failures remain historical evidence below.
   - [x] Retained real-run evidence exercises upstream v1.8.22 and candidate across all initial configurations and demonstrates candidate default and forced settrace on the selected Windows development platform.
   - [x] Smallest relevant native regression tests, Ruff formatting, and targeted lint passed with the outcomes retained below. Final changed-file formatting reported all seven Python files formatted; no Python edit followed those checks.
   - [x] Full-repository Ruff passed, per the caller's final validation checkpoint.
   - [x] Manual workflow and usage documentation are delivered; JSON/YAML parsed locally, actual local CLI operation and the original three schema-valid raw reports are retained. The new current-statistics report also validates against Draft 2020-12; `median_difference_ns` and `difference_ci95_ns` are explicitly documented, and old retained reports remain valid additive schema records. The agent-imposed workflow completion deadline was removed and YAML re-parsed/inspected with no `timeout-minutes` field.
     Remote evidence limit, not an added local-core delivery gate: the Windows / Python 3.12 workflow has not run on GitHub because it is not on the default branch. Remote raw-artifact retention and Python 3.12 live validation are unverified.
3. **Regression guard:**
   - [x] No debugger product source changed; the delivered change is benchmark tooling, its tests, documentation, and manual workflow, not a debugger behavior fix or full behavior-equivalence proof.
   - [x] Native regression machinery validates the harness but is not its measurement driver; the independent driver imports neither debugger nor native test harness.
   - [x] Existing debugger environments are preserved. Windows Job containment and owned root/reader cleanup, not broad process-name termination, provide the recorded local cleanup proof.
   - [x] Default and alternate tracing runs are not pooled; Windows AMD64 / CPython 3.14.6 evidence is not described as tracing-callback or full-matrix proof.
4. **Scope boundary:** deliver the caller-selected incremental Windows core derived from the issue-linked addendum. The deferred roadmap is documented and tracked in [issue 239](https://github.com/microsoft/debugpy2/issues/239), not implemented. Remote workflow execution is explicitly unverified. Do not claim resource-accounting coverage, portable containment, full-matrix coverage, production improvement, release readiness, or merge authority.

Checkboxes reflect only the supplied evidence, not blanket completion of the original broader contract. W03–W11 completion denotes implementation/local Windows-core evidence, and W12 denotes completed source review and dispositions. Unchecked reporting/boundary details remain unproved by the supplied checkpoints; review completeness does not silently prove them, and remote execution is not promoted to complete.

## Strategy

The following are editorial groupings of the caller-selected incremental deliverables derived from the issue-linked Phase 1–4 addendum, not a reconstruction of its exact phase numbering, separate detailed human approval, or an additional discovery result.

### Neutral execution and identity

Deliver a standalone comparison entry point that selects the exact isolated baseline and this checkout, preserves their identities, and runs matched operations with the same interpreter. Establish fresh-process ownership, bounded DAP transport behavior, explicit errors, and cleanup before trusting measured results.

### Workloads, correctness, and timing boundaries

Deliver the deterministic workloads and initial configurations. Retain independent canonical workload results and expected interactive observations. Separate startup and shutdown from the debuggee-side measured region, and report interactive operations independently. Apply correctness gates before treating a sample as a passing measurement. For paging, validate the canonical requested values and retain actual returned work/bytes; do not turn overfetch into an equivalent-work comparison.

### Reports and opt-in decisions

Retain the complete versioned report, raw data, transcript, identities, settings, warmups, and actual configuration order. Provide the required summaries, ratios, percentiles, and bootstrap intervals for applicable metrics, retaining ratio and practical-effect confidence from the same draws. Make checks opt-in: otherwise qualified comparable rows regress only when both lower bounds establish the policy limits, pass only when an upper ratio or practical-effect bound is within policy, and otherwise remain `inconclusive_interval`. Make unstable controls and invalid measurements visibly nonpassing. Non-equivalent paging suppresses its candidate/baseline ratios and precludes a full-suite pass; it does not suppress a separately qualified comparable-row regression.

### Native validation, manual operation, and delivery

Use deterministic native tests to validate harness correctness and failure handling, then collect real neutral-driver evidence against both debuggers on the selected platform. Run the smallest relevant native tests and Ruff. Deliver usage documentation, the manual benchmark workflow, and the explicitly deferred roadmap. Complete the selected source review and normal PR-preparation/publication/monitoring sequence without merging.

### Original suggestions and actual local scope

- A standalone `benchmarks` package and stdlib-only DAP transport were suggested organization/dependency choices, not mandatory APIs. The caller now reports an implemented independent `benchmarks` package; its supplied component/evidence inventory is below.
- The original cleanup suggestion mentioned Windows Job / POSIX process-group containment. The actual delivered core uses Windows Job Objects and fails explicitly on unsupported platforms. Portable containment is deferred to issue 239; no POSIX implementation or validation is claimed.
- Debuggee-side monotonic markers and independent workload checksums remain suggested mechanisms for the supplied timing/correctness boundaries, not additional verified implementation facts.
- The original native-test placement suggestion under `tests/tests` is now realized by `tests/tests/test_performance_comparison.py` and the supplied native core result; this is not remote CI-execution evidence.
- No exact implementation file, function, line, variable name, numerical statistical threshold, or command syntax is prescribed by this materialization.

## Work items

Statuses describe retained evidence, not intent. W03–W11 are complete for caller-reported implementation/local Windows-core evidence only; W12 is complete for source review and resolved findings. None establishes a qualified performance pass, full matrix, or remote workflow execution. W13 is complete for caller-reported trusted-host archival verification only; pending items are not executed results.

| ID | Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W01 | Materialize caller-selected scope and acceptance | Complete | Planner | This source-of-truth plan records supplied authority, boundaries, evidence state, and assignable next work |
| W02 | Prepare native-test environment | Complete — caller reported | Entrusted host | Existing preparation receipt and executable retained; no test/debugger execution inferred |
| W03 | Establish isolated baseline/candidate execution | Complete — local Windows core, caller reported | Implementer | Exact v1.8.22 baseline installed privately using the pinned manifest and `uv --no-deps`; both cells use the same selected CPython 3.14.6 executable; existing debugger environments preserved |
| W04 | Deliver neutral DAP lifecycle and cleanup | Complete — local Windows core, caller reported | Implementer | Independent DAP/process components and native framing/correlation/timeout coverage delivered; root contained before debugger release; disconnect closes stdin, then entire job exit/root reaping/reader joins are required; unsupported platforms fail explicitly |
| W05 | Deliver workload/configuration coverage | Complete — local Windows core, caller reported | Implementer | Four workloads/all initial configurations retain canonical results and matched requests; actual paging overfetch remains visible as non-equivalent work, not a product fix |
| W06 | Deliver distinct timing and raw reporting | Complete — implementation/local evidence, caller reported | Implementer | Reporting/schema delivered; original three reports and the new confidence-fix report are schema-valid. Additive difference fields documented; preserve original timing/provenance requirements, with unsupplied detailed proofs left unchecked in Acceptance Contract |
| W07 | Deliver statistics and opt-in check | Complete — implementation/local evidence, caller reported | Implementer | Ratio and practical-effect confidence use the same bootstrap draws; aggregation/schema/docs and two boundary tests align. Native guards and real inconclusive results retained; no qualified passing check or speedup claimed |
| W08 | Deliver deterministic harness regression tests | Complete — local Windows core, caller reported | Implementer | Final native file run passed 58/58, zero skips/failures/errors; includes live candidate six-mode operation, failure semantics, ratio/effect boundaries, overfetch, and Windows ownership/cleanup. Historical 56-case result and intermediate 57/58 run retained |
| W09 | Collect direct real-driver evidence | Complete — diagnostic local evidence, caller reported | Entrusted host / implementer | Default report: 144 samples/all initial configurations; separate settrace report: 48 samples/selected modes; all semantic checks passed, zero forced cleanups. Real default calibration/check also executed but was inconclusive; no full-matrix or improvement claim |
| W10 | Run smallest relevant native tests and Ruff | Complete — final local gates, caller reported | Entrusted host / implementer | Final native run 58/58; full-repository Ruff passed; changed-file formatting reports all seven Python files formatted. No later Python edits; final workflow-only deadline removal parsed/inspected. Receipt/revision/artifact hashes retained below |
| W11 | Deliver manual workflow and documentation | Complete — delivered/local validation only, caller reported | Implementer | Documentation includes ratio/difference confidence and additive fields; manual Windows/Python 3.12 workflow, optional check, raw-report retention, and issue-239 roadmap delivered. Explicit completion deadline removed, YAML re-parsed, no `timeout-minutes` field. GitHub execution/Python 3.12 live validation unverified |
| W12 | Complete selected source review | Complete — both concrete findings resolved, caller reported | Source review owner, coordinated by host | Full source reviews retained at `reviews/local-initial.json` and `reviews/local-final.json`; ratio/effect-confidence finding and agent-imposed workflow deadline accepted and corrected. Final validation retained, no unresolved local finding; `approval_eligible=true` is not submitted GitHub approval |
| W13 | PR-preparation handoff and plan archival | Complete — trusted-host archival verified, caller reported | Trusted host / source PR-preparation owner; planner records bounded facts | Trusted host staged the exact original untracked plan and used `git mv` to `.github/plans/archived/FIX_11_PERFORMANCE_COMPARISON_PLAN.md`. Scoped status: `A .github/plans/archived/FIX_11_PERFORMANCE_COMPARISON_PLAN.md`; filesystem: `active=False`, `archived=True`, no active duplicate. Use this existing archived `PLAN_PATH`; readiness limits preserved |
| W14 | Commit, push, and open PR | Pending | Entrusted host / source publication owner | In-scope changes are committed and successfully pushed, remote state verified, PR linked to issue 11, and actual PR identity retained |
| W15 | Monitor and repair CI/review; hand off without merge | Pending | Source PR Watcher / entrusted host | Source-owned monitoring and repairs reach ready-to-merge or a truthful explicit blocker; review/CI state and follow-ups retained; PR unmerged and issue 11 open |

Implementation/local evidence and W12 source review for the selected Windows core are complete; W13 trusted-host archival is complete, per the caller. The real neutral-driver measurements in W09 remain separate from native harness tests in W08/W10. W14/W15 remain pending. The current continuation/handoff `PLAN_PATH` is `.github/plans/archived/FIX_11_PERFORMANCE_COMPARISON_PLAN.md`, with no active duplicate. No PR exists or monitoring has started, and merge remains forbidden.

## Investigation log

### 2026-11-11 — initial supplied caller checkpoint (historical)

| Observation / activity | Result and limit |
| --- | --- |
| Issue read (`gh issue view`, caller reported) | Issue 11 open, labeled enhancement; body only links the two plans; no comments returned |
| Issue artifacts / images | Artifact listing succeeded with zero artifacts; no embedded images present |
| Existing source plans | Caller fetched and read the planning-branch plan and addendum; this planner used the caller-supplied incremental scope summary |
| Target reconnaissance | Caller found no existing performance/benchmark files; starting revision and clean state recorded above |
| Python/backend context | Packaging >=3.9, tox 3.9–3.15; 3.12+ monitoring default and forced-settrace selector reported by caller, not a completed matrix run |
| Baseline lookup | Caller observed latest upstream release as v1.8.22 through the GitHub API; exact baseline selected |
| Native environment preparation | Passed, receipt and SHA256 retained above; dependencies came from actual tests requirements |
| Tests / benchmark / debugger execution | At materialization, no tests had run; preparation alone did not establish execution. Superseded by the implementation/local-evidence checkpoint below |

### 2026-11-11 — planner materialization

- Rebound idempotently to the supplied worktree/private artifacts and read the captured root policy. Returned target/artifact roots match the supplied paths; no retargeting occurred.
- Read the designated planner definition and fallback plan conventions. Target `.github/plans/README.md` and this target plan did not exist, so no existing target plan content was replaced.
- Retained toolset identity at private artifact `native/planning/issue-11-materialize-toolset-identity.json`, SHA256 `31d8114c107a4da3190a245b91a8c2bad72e87d9c4dc4d1c03ff4a9d130baa50`.
- That receipt records disk/running-MCP observations only: no export was supplied, host-loaded agent/skill content remains unknown, and it is not debugger-execution evidence.
- Created this plan only. No children, repository research, tests, debugger runs, Git operations, product edits, publication, or monitoring were performed by the planner.

### 2026-11-11 — implementation/local-evidence checkpoint (historical, caller supplied)

This is a bounded `UPDATE` to the same successfully materialized source-of-truth plan, not discovery or a new plan. The caller reports that the prior synchronous writer cannot receive `write_agent` follow-ups; this update retains the same planner persona and plan path. Worktree/private artifacts remain the exact paths in Resume identity. The following execution results are caller-supplied, not tests or research performed by this planner.

#### Delivered scope

- Independent `benchmarks` package: compare, DAP, process, workload, statistics, schema, and pinned baseline requirements. The measurement driver imports neither debugger nor native test harness.
- `tests/tests/test_performance_comparison.py`, `docs/performance-comparison.md`, a CONTRIBUTING link, and manual `.github/workflows/performance.yml` are delivered. No debugger product source changed.
- Exactly debugpy 1.8.22 was installed using `uv --no-deps` from the new manifest into private artifacts `baseline`; existing debugger environments remain preserved. Both comparison cells use the same selected CPython 3.14.6 executable.
- Windows Job Objects contain the created root before debugger code is released. Success/shutdown requires complete-job exit, root reaping, and reader joins. Unsupported platforms explicitly fail; portable containment is future coverage, not an implemented fallback.

#### Failed assumptions and corrections

| Actual failed assumption / observation | Correction and retained limit |
| --- | --- |
| Initial native tests failed 1/53; the initial upstream interactive sample failed strict page length | These were harness compatibility assumptions, not evidence requiring debugger product changes; corrected native/live evidence follows below |
| Actual candidate transcript used signed thread ID `-3` | Treat thread IDs as opaque signed IDs; positive variable-reference checks remain |
| Candidate scope name `local`, upstream `Locals` | Normalize these local-scope names rather than reject semantically equivalent scope naming |
| Upstream request `start=2`, `count=3` returned 16 indexed entries plus three presentation items | Caller inspected upstream package source and confirmed this path ignores `start`/`count`. Validate canonical requested values, preserve actual work/bytes, and report overfetch rather than require an incorrect exact response length |
| Focused disconnect experiment required client stdin EOF before adapter exit | Close client stdin after disconnect, then await the entire job rather than assuming a disconnect response establishes complete shutdown |

Paging records `paging_honored`, actual returned indexed/total counts, and `response_body_bytes`. Overfetch marks `variables_page` and interactive `process_total` as `non_equivalent_work`; neither gets an `over_baseline` latency ratio. A full-suite check cannot pass on this evidence: it is inconclusive unless a separate qualified comparable row reports regression. Such a regression is still reported, not hidden by non-equivalent paging.

#### Native, live, and schema evidence

Artifact paths below are relative to the retained private artifact root. SHA256 values are caller supplied. Exact full command lines and the benchmark executable's absolute path were not supplied; do not reconstruct them.

| Evidence / artifact | Actual result and limits |
| --- | --- |
| Native owner: `tests/tests/test_performance_comparison.py`; result `native/core-tests/tests.json` | 56/56 passed, zero skips/failures/errors. Result SHA256 `c6ae6d26dc4d3b184e0387558698e0129611cb2149696f987d9d842b8497da2e`; JUnit SHA256 `6b61e90094b5da3f8df5708d091d2e0e2c06fa96030f76f56d79a961365ae85d` (JUnit artifact path not supplied). Existing preparation receipt SHA256 `1781e025fc67df50ec02e3be9f57ac928e9f912f5f9cb46aa13107a18642a947`, expected revision `820fdf5372ccdcee718183f94b7dbb541654972a`, `require_clean=false` |
| Native coverage | Live candidate all six modes; DAP framing/correlation/timeouts; wrong stop/output/inspection; statistics/checks; overfetch; Job assignment failure; descendant cleanup after error/shutdown timeout. Native owner does not claim tracing-callback or full-matrix proof |
| `comparisons/core-default.json` | SHA256 `362625fd374688aaadc661b2252002b131c88324a3e41378b425259b93615d60`. Four workloads, all initial configurations, three measurements/configuration, zero warmups, 1,000 iterations, timeout 30. All 144 samples passed semantic checks, zero forced cleanups. Verdict inconclusive: short diagnostic controls and non-equivalent paging, not improvement evidence |
| Candidate attached default observation | `trace_function` null; monitoring tool 0 named `debugpy`. This is the retained live observation on CPython 3.14.6, not tracing-callback proof |
| `comparisons/core-settrace.json` | SHA256 `ca2144d641d75fa62a88714e5ed9439cd6f156b62940880e6ba848ba06b10004`. Calls/exceptions, attached/unreachable/interactive, three samples, zero warmups, 1,000 iterations. All 48 samples passed semantic checks, zero forced cleanups. `DEBUGPY_USE_SETTRACE=1` applied only to candidate; no pooling with default |
| Candidate attached forced-settrace observation | `trace_function` method; `monitoring_tools` empty. Selected alternate-backend evidence only, not all-version/backend validation |
| `comparisons/calibrated-imported-check.json` | Actual plain calibration and defaults of 25 measurements / three warmups exercised: five calibration samples, 12 warmups, 100 measurements. Execution completed, but unstable plain controls yielded inconclusive status and `--check` exit 3. Proves operation, not a qualified pass or speedup; hash not supplied |
| Real report schema checks | All three real reports validated against the new Draft 2020-12 JSON schema using existing `jsonschema` |
| Formatting / lint | Ruff formatting and targeted lint passed after fixes. Full-repository Ruff is being run separately by caller; no outcome supplied |
| Manual workflow / local parsing | Windows/Python 3.12 workflow selects the exact isolated baseline, supports optional `--check`, and retains raw JSON even on failure. JSON/YAML parsed locally. No GitHub workflow run: new workflow is not on the default branch; no Python 3.12 live validation |

#### Statistical policy and evidence limits

- Implemented settings: 2,000 bootstrap resamples, 95% intervals, minimum 20 measured samples/cell; default slowdown threshold 1.10 plus at least 1 ms median practical effect; default `(p90 - p10) / median` spread limit 0.20; bracketed-control drift and minimum-signal guards.
- Calibration is plain-based and does not lower equal work for slow debugger cells. Timeouts fail explicitly. Fixed-iteration runs remain diagnostic.
- The three-sample diagnostic cells do not meet the minimum measured sample count. The calibrated run exercises default counts/warmups but fails control stability. None of these actual reports establishes a qualified passing full-suite check or performance improvement.
- Local evidence is Windows AMD64 / CPython 3.14.6 only. Default and forced-settrace reports remain separate. No full platform/version matrix, tracing-callback, production-performance, or remote-workflow claim follows.
- Deferred resources, portable containment, scaling/operations, full measured matrix, integration/endurance, and historical drift tracking are linked in the docs and tracked at [issue 239](https://github.com/microsoft/debugpy2/issues/239). This is future coverage, not implemented scope.
- Selected source review has not run; W12 is in progress awaiting it. No PR exists; issue 11 remains open; W13–W15 are pending and merge remains forbidden.

### 2026-11-11 — final review, validation, and PR-preparation readiness (caller supplied)

This bounded checkpoint supersedes the earlier current-status claims without erasing initial failures, the 56-case milestone, or diagnostic/inconclusive limits. Worktree/private artifacts, source issue, and original end-to-end permissions are unchanged. The planner records these supplied results; it did not inspect product files, rerun validation, operate Git, archive, or publish.

#### Source review dispositions

| Retained review | Concrete finding and actual disposition |
| --- | --- |
| `reviews/local-initial.json` | Full source ReviewService review verified one warning: a stable, sufficient-sample ratio interval crossing slowdown could receive `within_threshold`. Accepted as behavioral, not dismissed as style. Statistics now retain `median_difference_ns` / `difference_ci95_ns` from the same bootstrap draws as the ratio interval. For otherwise qualified comparable rows, regression requires the lower ratio bound to exceed the slowdown limit and the lower difference bound to meet the practical-effect floor; passing requires the upper ratio or practical-effect bound to be within policy; otherwise return `inconclusive_interval`. Aggregation, schema, documentation, and two focused ratio/effect boundary tests align |
| `reviews/local-final.json` | Follow-up source ReviewService review found no new behavioral issue but identified agent-imposed `timeout-minutes: 90` as contrary to the supplied automation timeout policy. Accepted: removed the explicit workflow completion deadline, re-parsed/inspected YAML, and verified no `timeout-minutes` field. Provider-imposed limits remain provider-owned |

Both source reviews reported full completeness and `approval_eligible=true`; neither submitted GitHub approval. Both concrete findings are resolved in current files, with no unresolved local finding. W12 is complete; review metadata is not evidence of remote workflow execution or a qualified performance pass.

#### Final validation and retained intermediate failure

| Evidence / artifact | Actual result and limits |
| --- | --- |
| Intermediate post-review native file run | 57/58 passed. A Windows descendant was already `status=terminated`, but `psutil.is_running` remained true while its process object persisted. Corrected the cleanup test to wait on that actual owned process with `child.wait(timeout=3)`, rather than require immediate PID disappearance. This strengthens the exit proof; it does not change product or Job cleanup behavior |
| Final `tests/tests/test_performance_comparison.py` run: `native/final-tests/tests.json` | 58/58 passed, zero failures/errors/skips. JSON SHA256 `1292cc824ad5096102983bf235c6b3ed2488dcdfff13d298b4cee67e928d7edb`; JUnit SHA256 `76cc0d7fc0e0d5915fcf72a8c19b788786c2214b9812e839edbdc7843eb50dcf` (JUnit artifact path not supplied). Same prepared environment and expected base revision `820fdf5372ccdcee718183f94b7dbb541654972a`, dirty candidate allowed. Supersedes, but does not erase, the earlier 56-case milestone |
| Existing `comparisons/core-default.json` and `comparisons/core-settrace.json` | The 144 default + 48 forced-settrace samples remain successful semantic/cleanup evidence in exactly the previously recorded configurations, with zero forced cleanup. Their performance verdicts remain diagnostic/inconclusive, not qualified passes or speedups |
| New current-statistics CLI report: `comparisons/review-fix-report.json` | Twelve imported/plain calls samples after the confidence fix; execution and cleanup passed, verdict inconclusive. The new ratio/difference fields and report validate against the current Draft 2020-12 schema. Old retained reports remain valid additive schema records; new difference fields are explicitly documented |
| Final local quality gates | Full-repository Ruff passed. Changed-file formatting reported all seven Python files formatted; no Python edit followed those checks. The last change removed the workflow completion deadline, whose YAML was parsed/inspected |
| Documentation / product boundary | `docs/performance-comparison.md`, aggregation, and schema align with confidence on both ratio and practical effect and the additive difference fields. No debugger product source changed |
| Repository / PR preparation observations | Caller GitHub API confirmed `microsoft/debugpy2` **PRIVATE**, with `main` still `820fdf5372ccdcee718183f94b7dbb541654972a`; no PR exists yet. Repository glob checks found no PR template |

#### Current statistical acceptance and readiness limits

- Retain the existing 2,000 resamples / 95% intervals, minimum 20 measured samples/cell, default slowdown threshold 1.10, at least 1 ms practical-effect floor, spread/control-drift/signal guards, and non-equivalent-work rules. Confidence now applies to both ratio and practical effect, rather than allowing a median point effect or a slowdown-crossing interval to imply a pass.
- The new 12-sample report is another successful operation/schema proof, not a qualified check. The original short diagnostics, unstable calibrated controls, and upstream non-equivalent paging block remain exactly as recorded; none is renamed a pass or speedup.
- Initial Windows-only scope, deferred full measured matrix/resource limits, and [issue 239](https://github.com/microsoft/debugpy2/issues/239) remain unchanged. Actual remote manual workflow execution is unverified because the new workflow is not yet on the default branch; local evidence does not establish Python 3.12 live behavior.
- Implementation is ready for PR preparation, with W12 complete. W13 is ready for the trusted host to stage/move/verify this exact plan at the intended `.github/plans/archived/FIX_11_PERFORMANCE_COMPARISON_PLAN.md`; that move has **not** occurred. Keep the active `PLAN_PATH` until the host supplies filesystem/Git verification, and do not create an active duplicate.
- After verified archival, the host owns final scoped checks, commit/push/PR, and source PR Watcher handoff under the original permissions, without merge. W14/W15 remain pending. This pre-publication plan does not need to predict its own future publication commit.

### Evidence state

| Evidence class | Current state |
| --- | --- |
| Failing-before bug / verified RCA | Not applicable: feature; none required or claimed |
| Environment preparation | Passed — existing receipt reused with the supplied expected revision and `require_clean=false`; execution proof is separate |
| Harness deterministic tests | Final run passed 58/58, zero skips/failures/errors; original 56-case milestone and intermediate 57/58 cleanup-test failure retained separately |
| Real neutral baseline/candidate measurements | Default 144 and selected-settrace 48 semantic successes, zero forced cleanups; real calibration/check and new 12-sample current-statistics CLI operation also completed, all with retained inconclusive limits. No qualified full-suite pass or speedup |
| Candidate default / forced-settrace evidence | Actual attached observations retained separately: monitoring tool 0 / null trace function versus method trace function / no monitoring tools |
| Native regression / Ruff | Final native 58/58 and full-repository Ruff passed; all seven changed Python files formatted, with no later Python edits |
| JSON schema / workflow | Original three reports and new confidence-fix report schema-valid; additive difference fields documented. Workflow deadline removed, YAML re-parsed/inspected, no `timeout-minutes` field. GitHub execution and Python 3.12 live validation unverified |
| Source review | W12 complete: both full source ReviewService reviews retained, both concrete findings accepted/resolved, no unresolved local finding. `approval_eligible=true` in both is not submitted GitHub approval |
| PR preparation / archive | W13 complete — trusted-host stage/move/filesystem/Git verification supplied by caller; existing archived `PLAN_PATH`, no active duplicate |
| PR / CI / review monitoring | No PR exists; W14/W15 pending. Caller API confirms private repository and unchanged `main` base |

Future supplied executed results must retain actual command or entry point, interpreter, platform, applicable backend, outcome, and artifact reference when available; missing details are not invented. Planned actions are not validation evidence. Additional runtime inspection is needed only when a causal question cannot be resolved by the selected focused proof; no blanket RCA task is added to this feature.

## Decisions

| Date | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-11 | Materialize rather than discover strategy | Caller supplied existing-plan authority and handoff facts; no new discovery or separate detailed human scope approval is implied |
| 2026-11-11 | Deliver the caller-selected incremental Windows core derived from the issue-linked Phase 1–4 addendum | Caller scope selection within the original entrusted task; later suites, portable containment, and full measured matrix remain issue-239 follow-up |
| 2026-11-11 | Use neutral external DAP measurements, with native tests only for harness correctness | Prevent either debugger's native harness from defining the comparison workload |
| 2026-11-11 | Pin the released baseline to v1.8.22 and isolate it privately | Caller selected exact observed release; preserve environments and reproducibility |
| 2026-11-11 | Separate timing domains and correctness gates | Interactive pauses or invalid results must not appear as meaningful tracing-overhead measurements |
| 2026-11-11 | Use opt-in confidence/effect-size checking and a manual workflow | Avoid noisy ordinary-PR timing gates |
| 2026-11-11 | Begin with Windows AMD64 / CPython 3.14.6 and demonstrate candidate default/settrace | Explicit development selection, not full-platform/version support evidence |
| 2026-11-11 | No failing-before bug or RCA required | Feature addition, with direct correctness and runtime evidence still required |
| 2026-11-11 | Reuse this plan through archival and CI/review updates | Preserve one source of truth; planner does not archive |
| 2026-11-11 | Publish and monitor within entrusted scope, never merge | User expressly authorized delivery/repairs and forbade merging; keep issue open until merge |
| 2026-11-11 | Correct harness assumptions, not debugger product behavior | Real transcripts/source comparison supplied signed thread IDs, local-scope naming, upstream paging overfetch, and disconnect stdin-EOF evidence |
| 2026-11-11 | Retain actual paging work and withhold non-equivalent latency ratios | Correct requested values do not make returned work equivalent; full check cannot pass, while independent qualified comparable-row regression remains visible |
| 2026-11-11 | Mark W03–W11 complete only for actual implementation/local Windows evidence | Native/live/schema/targeted-lint evidence is supplied; short or unstable measurements are not speedup/pass proof, and remote workflow/Python 3.12 remains unverified |
| 2026-11-11 | Initially proceed to selected source review before source PR preparation | Historical checkpoint; superseded by completed W12 below. Only the trusted host/source preparation owner archives the same plan, then updates use that verified archived path |
| 2026-11-11 | Accept and correct the ratio/effect-confidence finding | A stable sufficient-sample slowdown-crossing interval must not pass. Use ratio and median-difference intervals from the same bootstrap draws; require both lower bounds for regression, an upper ratio or effect bound within policy for passing, otherwise `inconclusive_interval`. Aggregation/schema/docs and two boundary tests align |
| 2026-11-11 | Remove the agent-imposed workflow completion deadline | Accepted follow-up source-review finding; no `timeout-minutes` field remains after YAML parsing/inspection. Provider limits remain provider-owned |
| 2026-11-11 | Prove owned Windows descendant exit by waiting, not immediate PID disappearance | Intermediate 57/58 run observed terminated status with `psutil.is_running` still true. Test now uses `child.wait(timeout=3)` on the actual owned process; no product/Job cleanup change |
| 2026-11-11 | Close W12 and hand off W13 as ready, not archived | Both review findings resolved; final 58/58, full-repository Ruff, formatting, current-statistics schema/CLI evidence retained. Trusted host stages/moves/verifies this exact plan before changing `PLAN_PATH`; W14/W15 pending, merge forbidden |

## Risks / unknowns

- Implementation components, actual diagnostic workload settings, and statistical parameters are now caller supplied above. This planner did not independently inspect implementation or execute evidence; unchecked detailed acceptance proofs must not be inferred solely from implementation-complete status or schema validation.
- Randomized report order, the complete provenance/transcript field inventory, every timing boundary, and every required summary statistic were not individually proved in the supplied checkpoint. Preserve those existing acceptance requirements without inventing validation.
- A noisy machine or unstable plain control can make comparisons nonpassing. Actual calibrated controls were unstable (`--check` exit 3), and three-sample diagnostics fall below the 20-sample minimum. The new 12-sample current-statistics report also remains inconclusive. Retain uncertainty rather than imply qualified statistical power, full-suite passing status, or production improvement; ratio/effect confidence must not be reduced to median point effects.
- Upstream paging ignores `start`/`count` on the observed path. Identical requests plus correct requested values still produce unequal work; retain returned counts/bytes, omit affected candidate/baseline ratios, and keep the full check inconclusive unless a separate qualified comparable row establishes regression.
- Backend selection must remain visible. Demonstrating candidate default and forced settrace on the development interpreter does not validate every Python version or baseline/backend combination.
- Partial transport failures, stalled children, and lingering reader threads are correctness and ownership risks, not acceptable timing samples.
- The manual Windows/Python 3.12 workflow has not run on GitHub because it is not on the default branch. Local JSON/YAML/schema validation and Windows/CPython 3.14.6 runs do not establish remote execution or Python 3.12 live behavior.
- Final full-repository Ruff and local source review are complete as caller reported; neither proves remote CI or constitutes a submitted GitHub approval. No unresolved local finding remains.
- No PR URL exists yet. The current archived `PLAN_PATH` is `.github/plans/archived/FIX_11_PERFORMANCE_COMPARISON_PLAN.md`, following trusted-host stage/move/filesystem/Git verification supplied by the caller; no active duplicate exists. Follow-up issue 239 is actual and linked, not completed deferred implementation. Record only actual publication identities later; do not require prediction of the plan's own future commit.
- Portable containment, resource accounting, the full measured matrix, operations/integration/endurance suites, and historical drift remain deferred; unsupported platforms currently fail explicitly.

## Learnings

- Preserve neutral-driver timing boundaries, canonical correctness, invalid/non-equivalent-sample handling, statistical policy, report provenance, and creation-owned process/reader cleanup in the delivered usage documentation.
- Treat thread IDs as opaque signed values, keep positive variable-reference validation, and normalize the observed `local`/`Locals` scope naming difference.
- Correct requested paging values are distinct from paging being honored. Report actual indexed/total work and bytes, and never manufacture a latency ratio from unequal work.
- A disconnect response alone is not complete adapter shutdown: the supplied experiment required client stdin EOF, followed by complete-job exit, root reaping, and reader joins.
- Retain actual default-versus-settrace observations with Windows AMD64 / CPython 3.14.6 context: monitoring tool 0 with null trace function versus method trace function with no monitoring tools. These are not tracing-callback or full-matrix proof.
- A completed calibrated run can still be inconclusive; unstable plain controls and short diagnostics are operation evidence, not speedup evidence.
- Confidence applies to both ratio and practical effect. Preserve same-draw bootstrap difference fields and the regression/pass/inconclusive boundaries in `docs/performance-comparison.md`, aggregation, and schema; old additive report records remain valid.
- A terminated owned Windows process can still have a persistent process object/PID. Await that actual process to prove exit rather than treating immediate PID disappearance as the proof.
- Do not impose an agent-owned workflow completion deadline contrary to the supplied timeout policy; distinguish provider-owned limits from such a deadline.
- The docs link deferred resources, portable containment, scaling/operations, full matrix, integration/endurance, and historical drift work to issue 239. Preserve that distinction between future coverage and delivered capability.

## Next steps

1. **Trusted host / source PR-preparation owner — W13 complete (caller reported).** The host staged and moved this exact plan under `debugpy-pr-preparation` and supplied filesystem/Git verification with no active duplicate. The planner did not perform the move. Continue with the existing archived `PLAN_PATH`, `.github/plans/archived/FIX_11_PERFORMANCE_COMPARISON_PLAN.md`; do not repeat archival or create an active copy. Preserve Windows-only scope, diagnostic/inconclusive verdicts, non-equivalent upstream paging, measured-matrix/resource limits, issue-239 follow-up, and unverified remote workflow/Python 3.12 execution.
2. **Entrusted host / source publication owner — complete pending W14 now that archival is verified.** Perform final scoped checks, commit, successfully push and verify remote state, and open the issue-11 PR under the original end-to-end permissions. No PR template was found by the caller's repository glob checks. Exit: actual final-check/commit/push/PR evidence is supplied for the same archived plan and handoff; do not require this plan to predict its own future publication commit. No repeated permission or merge is requested.
3. **Source PR Watcher / entrusted host — complete W15 after publication.** Hand the actual PR and verified archived plan to source-owned monitoring; repair CI/review through ready-to-merge or a truthful explicit blocker, retaining actual results and owned cleanup. Exit: final review/CI/follow-up state recorded, PR unmerged, issue 11 still open; monitoring never grants merge authority.

### Continuation contract

- The planner remains the sole plan writer. Supply bounded `UPDATE_OPERATIONS` and `SUPPLIED_FACTS` for meaningful completed implementation/evidence/review/handoff checkpoints; do not update after every navigation or intermediate read.
- Preserve source issue, actual evidence references, original scope/permissions, current owner, completed work, active blockers, and the next bounded action in each handoff.
- Use the existing verified archived `PLAN_PATH`, `.github/plans/archived/FIX_11_PERFORMANCE_COMPARISON_PLAN.md`, for all continuation, handoff, and updates. Trusted-host filesystem/Git verification is supplied; no active duplicate exists. Preserve historical active-path observations as historical context, not current instructions.
- The original end-to-end implementation/test/validation/commit/push/PR/CI-and-review-repair permissions remain intact. This bounded planner update does not execute those host-owned actions and never authorizes merge.
- Beads is not requested or used. Availability was not probed in materialization or this bounded update; this markdown artifact contains all essential state.
