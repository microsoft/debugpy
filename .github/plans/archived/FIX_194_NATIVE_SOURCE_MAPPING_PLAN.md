# Issue #194: Native generated-source location mapping

## Context

- **Issue:** microsoft/debugpy2#194 — https://github.com/microsoft/debugpy2/issues/194
- **Kind:** Feature, not a bugfix. No root cause or failing-before reproduction is asserted or required by this contract.
- **Goal:** Implement native generated-source location mapping through the explicitly sent `setSourceMap` custom request and its `sourceMaps` argument in this actual Copilot App checkout and source workflow.
- **User impact:** A client can identify generated runtime code with editor source locations so native breakpoints and reported locations remain coherent without requiring physical files for synthetic runtime names.
- **Authority:** `PLAN_REQUEST: MATERIALIZE`; `AUTHORITY_SOURCE: approved_handoff`. Authority reference: "Entrusted real Copilot App assignment for https://github.com/microsoft/debugpy2/issues/194, complete body fetched 2026-11-09 in this bound session; the issue is the developer-approved feature contract." The supplied `HANDOFF_CONTEXT` is approved authority for this plan; this planner did not independently fetch the issue.
- **Issue snapshot supplied by caller:** Open, assigned to `heejaechang`, comments empty, artifact list empty. This is the handoff snapshot, not a fresh remote-state check.
- **In scope:** An independent mapping service; integration with native breakpoint installation/reporting, stack frames, supported stepping/goto, ordinary path mapping composition and session cleanup; native tests and protocol documentation.
- **Out of scope:** pydevd integration; `setPydevdSourceMap` or `pydevdSourceMaps` aliases; automatic mapping generation; client changes; arbitrary column mapping; unrelated PRs/services; merge and releases.
- **PR:** https://github.com/microsoft/debugpy2/pull/221 — OPEN, author `heejaechang`, head branch `heejaechang-native-source-mapping`, with independently observed matching local/remote/PR head `7497e44797c125ad86ec9123a925bf9d79cb56d7` on 2026-11-10 UTC. The same-file archive publication completed at that head; neither publication nor owner cache is current-head approval or CI completion. The retained root-App owner remains responsible for lifecycle monitoring and handoff. No merge or release is authorized.

### Current state and resume anchors

| Field | State |
| --- | --- |
| Plan status | Archived: implementation ready for PR; existing PR and same-file archive publication completed at `7497e44797c125ad86ec9123a925bf9d79cb56d7`. Ongoing lifecycle is not complete |
| Current phase | Phase 4: W10/W11 historical completion retained; W12 complete (published PR #221 and archive metadata publication); W13 ongoing/retained source monitoring and handoff |
| Updated | 2026-11-10 UTC — supplied post-archive owner and publication anchors, not approval |
| Plan path | `.github/plans/archived/FIX_194_NATIVE_SOURCE_MAPPING_PLAN.md` — actual location of this same file; no second active plan |
| Target repository | `microsoft/debugpy2` |
| Current managed workspace, supplied by caller | `C:\Users\hechang\.copilot\session-state\b1ed8dd5-2b3f-463c-bb81-c96b19ea93b9\files\pr-watch-clones\microsoft-debugpy2-pr-221-014cce212245` |
| Original evidence worktree | `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-194-add-native-generated-source-mapping-via-2b147e`; historical execution provenance, not the current managed workspace |
| Branch / origin, supplied by caller | `heejaechang-native-source-mapping`; `https://github.com/microsoft/debugpy2.git`; clean and tracking origin branch before this editorial update |
| Original baseline, supplied by caller | Clean checkout at `749c9fbb8510c7678c3402e4ce7808328be5a4c7` when originally bound; historical, not current HEAD |
| Independently observed local / remote / PR head, supplied by caller | All agreed at `7497e44797c125ad86ec9123a925bf9d79cb56d7` after archive publication on 2026-11-10 UTC. This completed publication fact is not current-head approval or CI completion |
| Current policy capture | Parent read full policy; target root matches the current managed workspace. `native-sessions\bc3095e149f04d5b8f6dd062a89a0264\root-policy.txt` and `binding.json` under the current operator artifact root; no MCP rebind/restart. Policy receipt is not runtime proof |
| Current operator private artifact root | `C:\Users\hechang\.copilot\session-state\b1ed8dd5-2b3f-463c-bb81-c96b19ea93b9\files\dd72f390f6972c5308ee9b04e193323ff71c6d8a5ed0582fed389132c546de49` |
| Original evidence private artifact root | `C:\Users\hechang\.copilot\session-state\0abb21a6-b33e-41f3-a90b-418caa9cb168\files`; retained ledger, hashes, environment and historical investigation provenance |
| Original provisioned debugger Python | `C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe`; CPython 3.13.12, Windows x64, monitoring supported; pytest absent and this environment preserved unchanged |
| Original isolated native pytest Python | `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-75e95d191a8e4aaa\Scripts\python.exe`; prepared by the source environment owner |
| Original automation Python | Separate uv Python 3.14 environment, not the debugger/native-test environment |
| Support and executed surface | Target requires Python >=3.9; tox covers 3.9–3.15. Original execution covered only Windows CPython 3.13.12 with actual settrace and monitoring runtime assertions; no rerun is asserted |
| Evidence state | Historical native results, final lint/diff checks and local review are retained with their limits. The local review was full, valid, non-stale and approval-eligible at that checkpoint, with no actionable/unresolved/deferred findings; it is not current-head approval or a fresh CI/review result |
| Original toolset evidence | Installed/running `0.2.31`, MCP PID `51976` at the historical checkpoint; retained identity receipt below, not a current toolset observation. Host-loaded agent/skill content parity remains unknown |
| Lifecycle state | W01–W12 complete within recorded scope; W13 ongoing. The authoritative retained root-App owner is `debugpy_eng.fix_loop.pr_monitor.PrMonitor` at `http://127.0.0.1:61354/?pr=221`. The exact post-archive receipt snapshot selected `monitoring=true`, `status=open`, `fix_count=3`, `error=''`, `warning=''`, with cached head `92223338e732d5fde682c381e6d40d47ec38c516`; it is not an independently refreshed live observation. Separately supplied root-App identity facts are MCP PID `49908`, birth `2026-11-10T00:47:20.8366510Z`, and running version `0.2.37`. That cache is distinct from independently observed archive-publication head `7497e44797c125ad86ec9123a925bf9d79cb56d7` and proves neither current-head approval nor CI completion. The `53015` / `prs: []` observation is superseded for ownership: a historical nested-workspace-context probe from the same PID, not the entrusted owner, a claim of no active entry, or another MCP process. Archive publication is complete; preserve the existing owner, with no second dispatcher, merge or release |
| Tracking | Plan-only; Beads was not requested, probed or used |

## Constraints & policies

- Materialization is editorial only. The planner writes this artifact, not product code, and does not research, invoke children, perform RCA, run tests, use Git or publish.
- The target has no `.github/plans/README.md`, as supplied by the caller. Use the installed pack's fallback `.github/plans/README.md` conventions without installing or replacing target instructions.
- Keep all behavior and changes native. Do not route this feature through pydevd or add compatibility aliases.
- Equivalent observable behavior is required for native monitoring and settrace backends. Verify actual interpreter/backend support rather than assuming it.
- Use the target's native regression harness and its actual requirements. Keep automation Python and dependencies separate from the provisioned debugger interpreter; preserve existing environments.
- Evidence verification is required for behavioral changes. Select focused native tests or probes for the acceptance question; inspect with the debugger when runtime state, control flow, ordering, freshness, timing, concurrency or competing producers cannot otherwise be distinguished. Recheck behavior without investigative instrumentation if used.
- Preserve ordinary launch, attach, thread, subprocess and unmapped debugging behavior. Do not advertise unsupported stepping or goto operations.
- Keep planned verification separate from executed results, including exact interpreter, platform, backend, outcome, artifact references and any unsupported combinations.
- Preserve original authorization for commits, push, PR publication and actual source PR Watcher monitoring. Use the source lifecycle owners in this Copilot App task, not a separate SDK pipeline or manually detached watcher. Monitoring does not authorize merge.
- The parent/controller owns Git, publication, lifecycle closeout and creation-owned cleanup. The planner must not move, archive or delete this plan at PR preparation; it only records a bounded readiness update when supplied.
- PR preparation remains independently entrusted to this Copilot App host: host Git/GitHub tools own the exact current branch, then the actual source PR Watcher owns monitoring. No separate SDK issue/publication controller, Agent merge, merge or release is authorized; local review eligibility does not extend those permissions.
- Retain private debugpy2 source and evidence within their entrusted visibility. No public `microsoft/debugpy` output or release is authorized.

## Acceptance Contract

**Checkpoint coverage qualifier (2026-11-09):** All requirements below are implemented and covered on the tested Windows CPython 3.13.12 surface. Checked boxes record that bounded result, including per-backend DAP assertions of actual settrace/monitoring execution; they do not certify the full Python/OS support matrix. The 16 unavailable Windows-symlink cases in ordinary regression coverage are skips, not passes. The native tool's `backend_execution_verified` flag remains `false`; runtime assertions are narrower evidence, not an upgrade of that flag. The contract and exclusions are unchanged.

1. **Observable change:** An explicitly requested editor-to-runtime source map makes generated native code debuggable at editor locations, while locations outside the map retain ordinary behavior.
2. **Success criteria:**
   - [x] `setSourceMap` accepts `source.path` for the editor source and `sourceMaps` entries containing `line`, `endLine`, `runtimeSource: {path}` and `runtimeLine`.
   - [x] The inclusive editor range `[line, endLine]` maps to the equally sized runtime range `[runtimeLine, runtimeLine + endLine - line]`. Forward and reverse translations preserve the offset from the corresponding range start, including both boundaries.
   - [x] One editor source can map to multiple runtime sources, including synthetic names with no physical files.
   - [x] Each request completely replaces the editor source's mappings; an empty `sourceMaps` array clears them.
   - [x] Ordinary `pathMappings` compose first toward the runtime environment, followed by generated-source mapping.
   - [x] Installation, replacement and clearing rebind existing breakpoints, including destinations removed by replacement or clearing. Ordinary breakpoint notifications communicate verification/location changes.
   - [x] Missing paths, invalid ranges, overlap/ambiguity and different editor sources claiming the same runtime source are rejected atomically; the prior valid mappings remain intact on every validation failure.
   - [x] Stack frames report coherent editor locations. Supported stepping and goto operations remain coherent with those locations; unsupported operations are explicitly identified rather than claimed to work.
   - [x] Mappings remain session-local and are cleared at session end; a later session does not inherit them.
   - [x] **Minimal observable scenario:** With `justMyCode: false`, `generated_demo.py` embeds `value = 40`, `value += 2` and `print(value)` at editor lines 2–4 and compiles that code as `<generated-cell-1>`. An editor line 3 breakpoint stops at runtime line 2, the stack displays editor line 3, inspection yields `value == 40`, and continuing prints `42`.
   - [x] Focused native coverage establishes the contract for both monitoring and settrace on their supported interpreter combinations; limits are recorded, not silently counted as passes.
   - [x] Protocol documentation covers payload, lifecycle, validation and the requirement for an explicit client request.
3. **Regression guard:**
   - [x] Unmapped locations retain ordinary behavior both with no mapping installed and outside installed ranges.
   - [x] Ordinary launch, attach, threads and subprocess debugging remain intact in relevant native regression coverage.
   - [x] No pydevd dependency, compatibility alias, implicit mapping generation or client change is introduced.
4. **Scope boundary:** Only issue #194's native generated-source mapping contract and its tests/documentation are authorized. Arbitrary column mapping, unsupported-operation promises, unrelated work, merge and releases remain excluded.

## Strategy

This sequence materializes the supplied strategy; no discovery or repository-derived implementation design has been added. Specific product file/function locations are deliberately not prescribed.

### Phase 1 — Establish the actual native execution surface

- The entrusted implementer inspects the target harness requirements, provisioned interpreter and actual supported monitoring/settrace combinations.
- Identify the native request, breakpoint, location-reporting and supported step/goto surfaces needed for this contract. Record support and limitations rather than guessing file/function locations.
- Exit: A runnable native verification route and concrete supported-operation/backend matrix are recorded in a bounded plan update.

### Phase 2 — Deliver the native mapping behavior

- Implement the independent mapping service with inclusive bidirectional offsets, multi-runtime support, synthetic names, full replacement/clear and session-local lifetime.
- Expose the explicit `setSourceMap` request, preserving prior mappings on atomic validation failure.
- Integrate ordinary path mapping composition, breakpoint installation/rebinding/reporting and stack locations; maintain coherence for supported stepping/goto.
- Exit: The supplied behavior is implemented without pydevd paths, aliases or implicit client behavior; direct native evidence remains a separate completion requirement.

### Phase 3 — Verify the contract and document it

- Exercise the minimal observable scenario and the focused coverage matrix below using the actual native harness.
- Run the smallest relevant native tests and required target quality gates. Preserve actual commands, results, environment and evidence limits.
- Document the protocol contract and explicit-client-request lifecycle.
- Exit: Acceptance and regression criteria have actual supporting evidence, or explicit remaining failures/unsupported combinations remain open.

### Phase 4 — Selected source review and entrusted delivery

- Obtain the selected source review, address accepted findings and rerun affected native proof/quality gates.
- Supply actual review and evidence facts for a bounded update of this same plan.
- The original controller commits, pushes and publishes the PR within its entrusted permissions, then monitors through the actual source PR Watcher without merge.
- Exit: Delivery and monitoring state are recorded truthfully. Do not declare the lifecycle finished merely because the implementation or PR preparation is ready.

### Contract verification matrix

| Area | Required observable proof |
| --- | --- |
| Range translation | Forward/reverse offsets at inclusive starts and ends, together with unmapped positions |
| Runtime destinations | Multiple runtime sources for one editor source; synthetic names without physical files |
| Breakpoint order | Map before breakpoints and map after existing breakpoints; expected verification and locations |
| Replacement/clear | Complete replacement and empty-array clearing rebind breakpoints and remove stale destinations |
| Atomic validation | Missing paths, invalid ranges, overlap/ambiguity and cross-editor runtime-source conflicts reject without altering prior valid behavior |
| Composition | Ordinary `pathMappings` toward the runtime environment precede generated-source mapping; location reporting remains coherent |
| Runtime acceptance | The `generated_demo.py` / `<generated-cell-1>` scenario stops, reports, inspects and continues with the exact Acceptance Contract outcomes |
| Stack and control flow | Mapped stack locations and actually supported stepping/goto behavior; explicit unsupported-operation limits |
| Session lifetime | End-of-session cleanup and a distinct subsequent session with no inherited mapping |
| Backend parity | Equivalent observables under native monitoring and settrace for verified supported combinations |
| Ordinary behavior | Unmapped debugging and relevant launch/attach/thread/subprocess regression guards |

This matrix preserves the planned observable contract. Executed results and historical failures are recorded in the native evidence ledger below, not inferred from this table. Coverage is limited to Windows CPython 3.13.12 with both tracing backends; other Python/OS combinations and skipped symlink cases are not claimed as passes.

## Work items

Owners below are handoff roles, not evidence that an agent, reviewer or watcher has been started.

W01–W09 completion records the supplied implementation, documentation, focused native proof and quality gates on the tested surface, not full support-matrix execution. W10 and W11 retain their historical local-review/readiness completion, not current-head approval. W12 is complete: the implementation and same-file archive were published in PR #221 at independently observed local/remote/PR head `7497e44797c125ad86ec9123a925bf9d79cb56d7`. W13 remains ongoing/retained source monitoring and handoff; the historical nested-context `prs: []` probe does not establish an active polling entry. Archive means implementation ready for PR, not CI repair completion, current-head approval or overall lifecycle success.

| ID | Deliverable | Status | Owner | Prerequisites | Exit criteria |
| --- | --- | --- | --- | --- | --- |
| P01 | Approved-contract plan | Complete | `_DebugpyPlanner` | Supplied approved handoff | This issue-numbered artifact preserves scope, acceptance, evidence limits and next work |
| W01 | Native harness/support checkpoint | Complete | Entrusted implementer | P01 | Actual interpreter/harness requirements, native backend combinations and supported step/goto surface recorded |
| W02 | Independent session-local mapping service | Complete | Entrusted implementer | W01 | Inclusive forward/reverse mapping, multi-runtime/synthetic support, full replacement/clear and atomic validation satisfy the contract |
| W03 | Explicit native protocol request | Complete | Entrusted implementer | W01, W02 | `setSourceMap` and `sourceMaps` contract works through native handling, with no pydevd aliases or automatic generation |
| W04 | Path composition and breakpoint integration | Complete | Entrusted implementer | W02, W03 | Correct path mapping order; installation/replacement/clearing rebind existing breakpoints, including removed destinations, with ordinary notifications |
| W05 | Stack and supported control-flow integration | Complete | Entrusted implementer | W02, W03 | Stack locations and supported stepping/goto are coherent; unsupported operations and unmapped behavior are preserved |
| W06 | Session cleanup and tracing parity | Complete | Entrusted implementer | W02–W05 | No map leakage across sessions; equivalent observable behavior for native monitoring and settrace |
| W07 | Focused native tests and minimal acceptance proof | Complete | Entrusted implementer | W02–W06 | Planned verification matrix and exact minimal scenario supported by actual native results on supported combinations |
| W08 | Protocol documentation | Complete | Entrusted implementer | W03–W06 | Payload, inclusive ranges, explicit request, lifecycle, composition and validation/rejection behavior documented without excluded promises |
| W09 | Required quality gates and evidence checkpoint | Complete | Entrusted implementer; planner records supplied facts | W07, W08 | Smallest relevant native tests and required target gates recorded with exact environment, results, artifacts and remaining limits |
| W10 | Selected source review and follow-through | Complete — historical local checkpoint, not current-head approval | Selected source ReviewService reviewer; entrusted implementer | W09 | Full, valid, non-stale, approval-eligible local result retained in `issue194/source-review-1.json`; no actionable file comments, error or unresolved/deferred findings; product/tests unchanged since final native checks at that checkpoint only |
| W11 | PR-preparation readiness checkpoint | Complete | Parent/controller; planner records supplied facts | W10 | Acceptance, local review, final quality gates and retained evidence/limits reconciled; ready for entrusted App-host PR preparation, without planner archival/publication or a delivery-complete claim |
| W12 | Commit, push and PR publication | Complete — existing PR #221 and same-file archive published | Original entrusted App host using host Git/GitHub tools | W11 | Matching independently observed local/remote/PR head `7497e44797c125ad86ec9123a925bf9d79cb56d7` establishes completed archive publication on the exact branch; this metadata correction requires no repeat of the original archive move, commit, push or remote confirmation, without precluding its distinct parent-owned publication |
| W13 | Source PR Watcher monitoring and handoff | Ongoing — authoritative retained root-App owner | Existing `debugpy_eng.fix_loop.pr_monitor.PrMonitor` at root detail URL `http://127.0.0.1:61354/?pr=221` | W12 | Retain supplied selected owner status and next-owner handoff without treating cached head, historical nested-context `prs: []`, or historical feedback reports as current-head approval, CI completion, or monitoring completion; no second owner/dispatcher, merge or release |

## Investigation log

### 2026-11-09 — Supplied handoff and editorial materialization

- **Supplied, not independently researched:** Issue requirements and remote snapshot, clean baseline, app branch rename, provisioned debugger Python and original lifecycle permissions are recorded above.
- **Binding:** The planner bound the exact supplied worktree and private artifact directory through `debugpy_bind_session`, then read the complete captured root policy. The returned target/artifact roots match the supplied paths; binding observed revision `749c9fbb8510c7678c3402e4ce7808328be5a4c7`.
- **Formatting inputs:** Read the installed planner definition and fallback plan conventions. The requested target plan did not exist before this materialization.
- **Toolset evidence:** Caller supplied `issue194/toolset-identity.json`. The planner also retained `issue194/planner-toolset-identity.json` under the bound artifact root. Pack version `0.2.31` and running MCP PID `51976` were observed; export comparison was not supplied, and host-loaded agent/skill parity remains unknown. Disk/import identity is not proof of host-loaded prompts or native debugger execution.
- **Policy/binding artifacts:** `native-sessions/d13b8b643565416e832b85985126f6f4/root-policy.txt` and `native-sessions/d13b8b643565416e832b85985126f6f4/binding.json`, relative to the private artifact root.
- **Product/runtime evidence:** None executed by this planner. No repository research, RCA, debugger scenario, test, quality gate, child invocation, Git operation or publication occurred.
- **Reproduction status:** Not applicable as a bug reproduction gate; this is a feature. The supplied minimal acceptance scenario is planned, not demonstrated.

### 2026-11-09 — Supplied implementation and validation checkpoint

The following implementation, execution and Git/lifecycle facts are supplied by the caller, not independently researched or re-executed by this editorial update. The original workspace, artifact root, bound server and policy remain in use.

- **Environment and recovery:** The provisioned Windows x64 CPython 3.13.12 debugger supports monitoring but lacked pytest; it was preserved unchanged. The source environment owner prepared the isolated uv native pytest interpreter recorded in the resume anchors. The first isolated-environment attempt rejected the dirty untracked plan. After the plan-only commit and a successful `git pull --rebase`, a retry required a fresh artifact directory because the rejected attempt had reserved its output. The automation interpreter remains a separate uv Python 3.14 environment. Actual target support is Python >=3.9, with tox 3.9–3.15; only Windows CPython 3.13.12 was executed here.
- **Mapping service and protocol:** New `source_mapping.py` owns session-local inclusive bidirectional maps, multiple runtime sources/disjoint ranges, synthetic names, atomic replacement/clear, raw-path/range validation and rejection of cross-editor runtime-source ownership. Native `setSourceMap` composes ordinary `pathMappings` first, then generated maps. No pydevd integration, aliases, automatic generation, client changes or arbitrary column mapping was added.
- **Breakpoint/location/control-flow integration:** Breakpoints retain requested editor coordinates, IDs, predicates, log messages and hit counts while runtime bindings are replaced or retired; ordinary changed events report changes. Stacks/scopes, logpoint line/source reporting, step targets and goto are mapped. Explicit synthetic mapping enables classification/tracing, including already-active frames. Disconnect/terminate/reset clear maps; abrupt disconnect also clears its breakpoint registry. Goto IDs are per session.
- **Deliverables:** Added `docs/source-mapping.md`, the README feature link, unit tests in `tests/tests/test_source_mapping.py`, native DAP tests in `tests/debugpy/test_source_mapping.py`, and core-selection entries in CI/full-test workflow definitions.
- **Preserved structural/test-fixture failures:** `implementation-unit-1` had 33 preexisting structural-test failures from instance helper calls. `implementation-unit-2` had 6 new request-fixture/path-validation test failures. Both were fixed; the focused regression subsequently passes those surfaces. The helper refactor preserved `SimpleNamespace` handler test seams.
- **Preserved incomplete native attempts:** `acceptance-1` waited for a changed event during startup configuration, but the broker defers it until `configurationDone`. `edge-acceptance-1` used driver arguments that `Target.configure` overwrote; the fixture instead uses `targets.Program(args=...)`. The attach fixture also required a `debuggee.setup` wrapper while preserving the exact minimal example itself. These were harness-assumption fixes, not a change to product notification ordering. Both timed-out/aborted actor reports lack a complete execution report and cannot count as completed validation or verified cleanup.
- **Confirmed product edge gaps and repairs:** Edge checks found direct-runtime breakpoint presentation using the wrong client path after reverse mapping, and mapped breakpoints surviving abrupt disconnect. Both tightly coupled gaps were fixed with direct unit regressions.
- **Preserved goto regression:** In `ordinary-dap-regression-1`, an introduced goto error callback explicitly responded around `cant_handle()`, although `Request.error` already sends the error response. The second response asserted and killed the tracing callback. Removing the redundant response repaired this implementation defect. Existing ordinary invalid-then-valid goto and new mapped invalid-then-valid goto now pass; the failed attempt is not an automation success.
- **Runtime evidence boundary:** DAP `assert_runtime` checks the actual paused frame's `co_filename`/`f_lineno`, actual `SettraceEngine`/`MonitoringEngine` class, active `f_trace`/local LINE events, and debugger path loaded from this worktree. Per-backend DAP cases and these assertions are real, narrower evidence. The native tool's `backend_execution_verified` remains `false` because its configuration label is not engine proof; do not upgrade this flag.
- **Quality gates and formatting:** Repository CI lint is `ruff check .`; it passed via isolated uv tool execution, as did `git diff --check`. Ruff formatting was limited to the three new Python files, without broad formatting churn. No required target pyright CI gate was found. No release/native injection build or full Python/OS matrix is claimed.
- **Delivery boundary:** Current branch is `heejaechang-native-source-mapping`; HEAD `e5eaaa3789128c1ac5cf4b38799329b856838bf4` is the plan-only commit, with all implementation changes uncommitted. No push, PR, source watcher, merge or release has occurred. No separate SDK issue pipeline/coordinator was started. Original publication authority is unchanged; selected source ReviewService review of the actual local diff is next and has not run.

### 2026-11-09 — Supplied local review and PR-preparation readiness checkpoint

The following facts are supplied by the caller for this bounded editorial update, not independently researched or re-executed by the planner. The actual App worktree and private artifact roots remain the same already-bound roots; do not retarget.

- **Actual local source review:** `debugpy_code_review` ran through `debugpy_eng.review.review_service.ReviewService.ai_review_local` against `origin/main`, including committed, uncommitted and untracked content, in lightweight single-reviewer mode with default model selection. The retained result is `issue194/source-review-1.json`. Review completeness is `full`, `result_valid: true`, `stale: false` and `approval_eligible: true`; there are no actionable file comments, no error and no unresolved/deferred findings. This is a local review result, not a submitted GitHub approval or permission to merge.
- **Unchanged tested content:** Product/test changes are unchanged since the final native checks except for the prior supplied plan update. The previous checkpoint's native results and limits remain accurate: 519 focused passes; 47 ordinary DAP passes with 16 Windows symlink-privilege skips; final new-file coverage of 56 passes (34 unit plus 22 actual DAP), including same-process reattach. Final repository `ruff check .` and `git diff --check` passed; formatting left the three new Python files unchanged. No additional test execution is asserted by this review checkpoint.
- **Independent creation-owned cleanup inspection:** After the final run, the exact creation-owned PID identities recorded in `acceptance-1`, `edge-acceptance-1` and `ordinary-dap-regression-1` were inspected; no matching recorded process was still alive. This separate inspection does not rewrite the aborted native reports' `cleanup_verified: false`, their result-integrity flags or their incomplete/failure states.
- **Readiness and presentation:** Acceptance, review and retained limits are reconciled for PR preparation. The implementer read the final actual request/presentation/tracing/CI diff before drafting. W10 and W11 are complete; W12 is in progress and W13 remains pending. No push, PR or watcher exists yet, and delivery is not complete.
- **Unchanged ownership and permissions:** PR preparation is independently entrusted to this App host. Host Git/GitHub tools own the exact current branch; after publication, the actual source PR Watcher owns monitoring and handoff. No separate SDK issue/publication controller, Agent merge, merge or release is authorized. This planner only records the bounded update; it does not archive, move or delete the plan, invoke children, research, test, use Git or publish.

### 2026-11-10 UTC — Editorial-stage snapshot: supplied published-PR and nested-context observations

These are parent-supplied closeout-start observations, not independent planner research, native execution, review or CI verification. The monitor/publication observations in this snapshot came from a nested workspace context and are superseded for current ownership by the later root-App receipt below. The 2026-11-09 checkpoints below/above remain historical snapshots; their original worktree, environment, toolset and evidence provenance are not replaced by the current managed workspace.

- **Current workspace and branch:** The actual managed workspace is `C:\Users\hechang\.copilot\session-state\b1ed8dd5-2b3f-463c-bb81-c96b19ea93b9\files\pr-watch-clones\microsoft-debugpy2-pr-221-014cce212245`. Branch `heejaechang-native-source-mapping`, origin `https://github.com/microsoft/debugpy2.git`, was clean and tracking origin before this update.
- **Published PR and head observation:** Parent's `gh pr view 221` reported OPEN, author `heejaechang`, URL `https://github.com/microsoft/debugpy2/pull/221`, headRefName `heejaechang-native-source-mapping`, headRefOid `92223338e732d5fde682c381e6d40d47ec38c516`. Parent's `git rev-parse HEAD` and `git ls-remote --heads origin heejaechang-native-source-mapping` agreed at that SHA. This is a 2026-11-10 UTC closeout-start observation only, not current-head approval or an archive-publication result.
- **Supplied committed history:** `92223338e732d5fde682c381e6d40d47ec38c516` — `Address selected review feedback`; `867a46b2821120d1416763cfa1e6c639cc5c267e` — `Add native generated-source mapping through setSourceMap`; `e5eaaa3789128c1ac5cf4b38799329b856838bf4` — `Plan native generated-source mapping for issue 194`. W12 publication is established; earlier uncommitted/no-PR assertions remain historical snapshots only.
- **Nested-context monitor observation (superseded for current ownership):** The nested workspace status probe returned detail URL `http://127.0.0.1:53015/?pr=221` and `prs: []`. It does not prove an active polling entry, CI status, current-head approval or completed monitoring, and it is not the entrusted owner or another MCP process.
- **Nested-context publication observation (superseded for archive publication):** The nested workspace `debugpy_publication` status returned implementation `debugpy_eng.pyfixer.publication.read_pending_publication`, result `null`. It is scoped only to that nested context, not a new archive-publication result or authoritative root-ownership evidence.
- **Historical feedback reports:** Existing append-only journal `C:\Users\hechang\.copilot\session-state\b1ed8dd5-2b3f-463c-bb81-c96b19ea93b9\files\pr-watcher\journal\pr_microsoft__debugpy2_221.md` contains completed `address_feedback` turns at `2026-11-10T01:46:44.438288+00:00` and `2026-11-10T01:58:56.275387+00:00`. They reported no open actionable feedback and a synchronized branch. These are historical reports, not fresh current-head approval or CI completion; this planner did not revisit threads.
- **Policy and provenance:** Parent read the full current capture under `C:\Users\hechang\.copilot\session-state\b1ed8dd5-2b3f-463c-bb81-c96b19ea93b9\files\dd72f390f6972c5308ee9b04e193323ff71c6d8a5ed0582fed389132c546de49`: `native-sessions\bc3095e149f04d5b8f6dd062a89a0264\root-policy.txt` and `binding.json`. Target root matches the current workspace; no MCP rebind/restart occurred. Policy receipts are not runtime proof. Original evidence remains under `C:\Users\hechang\.copilot\session-state\0abb21a6-b33e-41f3-a90b-418caa9cb168\files`, with all historical hashes, paths, failures, skips, cleanup caveats and support limits retained.
- **Authority and narrow archival scope:** `USER_DIRECTED_PLAN_ARCHIVE_194_PR221_20261110` is the explicit operator authority for updating this same plan and for the parent to move it to its archived destination and commit/push only this closeout on the existing PR branch. Archive means implementation ready for PR; the PR is already published and the existing source owner retains the ongoing lifecycle. It does not mean CI repair completion, current-head approval, merge, release or overall completion. The canonical before-monitor agent/skill rule belongs to a separate toolset owner and is out of scope.
- **Editorial-stage pending action / no new proof (superseded history):** At that editorial-stage snapshot, the parent still had to move this same file, verify references, perform the scoped commit/push and confirm the resulting remote head. No product, tests, CI configuration, review threads, PR body, issue state or installed/root toolset files changed. No new native execution, review or CI result was asserted.
- **Parent move observation (superseded history):** Parent subsequently completed `git mv` of this same plan from `.github/plans/FIX_194_NATIVE_SOURCE_MAPPING_PLAN.md` to this archived path, confirmed the old active path absent and this destination present, and reported that Git status contains only this plan's rename/delete-add pair. The later completed archive publication is recorded in the following checkpoint.

### 2026-11-10 UTC — Supplied post-archive owner and publication anchor correction

- **Authority and scope:** `USER_PLAN_ARCHIVE_ANCHORS_194_PR221_20261110`, a bounded follow-up to `USER_DIRECTED_PLAN_ARCHIVE_194_PR221_20261110` under the original commit/push authority, corrects only this archived plan's anchors.
- **Completed archive publication:** Parent completed and published the same-file archive at `7497e44797c125ad86ec9123a925bf9d79cb56d7` (parent `92223338e732d5fde682c381e6d40d47ec38c516`). Root verification found only this plan rename/content update, the active path absent, the archive path present, a clean branch, and matching `ls-remote` and fresh PR #221 head. This is completed historical publication, not a pending action and not a reason to repeat a move, commit, push, or remote confirmation.
- **Authoritative retained owner:** Immutable native post-archive receipt `C:\Users\hechang\.copilot\session-state\b1ed8dd5-2b3f-463c-bb81-c96b19ea93b9\files\activation\pr221-plan-archive-published-owner-status.json` identifies root-App `debugpy_eng.fix_loop.pr_monitor.PrMonitor` at `http://127.0.0.1:61354/?pr=221`. The receipt's selected state is `monitoring=true`, `status=open`, `fix_count=3`, `error=''`, `warning=''`; cached `head_sha` is `92223338e732d5fde682c381e6d40d47ec38c516`, distinct from the independently observed published head. Separately supplied authoritative root-App identity facts are MCP PID `49908`, birth `2026-11-10T00:47:20.8366510Z`, and running version `0.2.37`; they are not asserted to occur in the native JSON receipt. This selected post-archive receipt snapshot is not a refreshed live observation, current-head approval, CI completion, merge readiness, or end-to-end completion.
- **Listener/context qualification:** Root OS inspection found both the `61354` listener and extra empty `53015` listener in the same MCP PID `49908`. The historical `53015` `prs: []` and publication `null` observations are nested operator workspace-context probes, not the entrusted owner, evidence that the actual owner has no active entry, another MCP process, or archive-publication outcomes.
- **Owner queue and boundary:** The existing owner accepted this exact request in `activation\pr221-plan-archive-publication.json` as `USER_PLAN_ARCHIVE_ANCHORS_194_PR221_20261110`, accepted `2026-11-10T02:11:26.7546139+00:00`, acknowledgment `Queued question (#1 in queue)`. An intervening address-feedback turn made no changes or replies; the existing owner retains ordinary slot/publication ownership. These supplied immutable receipts are not live service operations by this editorial worker. The separate source `0.2.38` agent/skill correction is not installed into the running `0.2.37` owner and is outside this PR.

### Native evidence ledger

All artifact paths below are relative to the original evidence private artifact root `C:\Users\hechang\.copilot\session-state\0abb21a6-b33e-41f3-a90b-418caa9cb168\files`, not the current operator artifact root. Results are supplied owner reports; this planner did not run the tests or reconstruct unsupplied invocation commands. Historical failures remain part of the evidence. The 2026-11-09 local review and Git/PR/source-watcher row are historical, not current-head approval or current publication anchors.

| Evidence item | State / result | Environment / artifact and limits |
| --- | --- | --- |
| Resumed toolset identity | Installed/running `0.2.31`; MCP PID `51976` | `issue194/resumed-toolset-identity.json`; SHA256 `f500b01a86bf383bcb8bca0e48c7da413fdaaec8d856c69c2d4cf876d81ccad4`. Host-loaded agent/skill parity unknown; source/disk/import receipts are not execution proof |
| Isolated native environment | Prepared by source environment owner; provisioned debugger unchanged | `issue194/native-environment-2/environment.json`; SHA256 `dd5dd6329a298120fe57a1177f0690c17b3fd61f74e42894de7bc3c23fd07c5e`. Native execution limited to Windows CPython 3.13.12, both tracing backends |
| `baseline-unit` | Passed 98 preexisting source-path/breakpoint-validation unit cases | `issue194/baseline-unit`; preimplementation baseline, not feature proof |
| `implementation-unit-1` | Retained failure: 33 preexisting structural-test failures | `issue194/implementation-unit-1`; instance helper-call seam issue fixed; those surfaces subsequently pass in focused regression |
| `implementation-unit-2` | Retained failure: 6 new request-fixture/path-validation test failures | `issue194/implementation-unit-2`; subsequently fixed and covered by focused regression |
| `acceptance-1` | Timed out/aborted; no complete execution report | `issue194/acceptance-1`; startup changed-event wait was incompatible with deferral until `configurationDone`. Not completed validation; owned cleanup unverified |
| `edge-acceptance-1` | Timed out/aborted; no complete execution report | `issue194/edge-acceptance-1`; `Target.configure` overwrote driver args; fixture corrected to `targets.Program(args=...)`. Not completed validation; owned cleanup unverified |
| `ordinary-dap-regression-1` | Retained implementation failure: duplicate goto error response killed tracing callback | `issue194/ordinary-dap-regression-1`; redundant response removed. Subsequent ordinary and mapped invalid-then-valid goto pass |
| `focused-regression-1` | 519 passed; 0 failed/errors/skipped; integrity and owned cleanup verified | `issue194/focused-regression-1/tests.json`; SHA256 `080e5d9285af8a9360c7e50b30fa5d2b04662faea42fb8a87abdfb8e30cb8666`. 13 relevant unit files plus then-current 20 DAP source-map cases; predates final goto callback repair |
| `ordinary-dap-regression-2` | 63 cases: 47 passed, 16 skipped, 0 failed/errors; integrity and owned cleanup verified | `issue194/ordinary-dap-regression-2/tests.json`; SHA256 `69cfed0bc67ee9cce5a88d68ab68589dc448e6db8d218161d9aa1f796d728f8a`. All 16 skips are unavailable Windows symlink creation (`WinError 1314`), not passes |
| `source-map-final-1` | 56 passed: 34 unit + 22 actual DAP; 0 failed/errors/skipped; integrity and owned cleanup verified | `issue194/source-map-final-1/tests.json`; SHA256 `5584968e788b2fe7ef49cc2653712e802f0c27109f24af56785248f32fbb6123`. Final new-file coverage, including repaired mapped invalid-then-valid goto |
| Required quality gates | Final `ruff check .` and `git diff --check` passed | Supplied results; isolated uv lint execution. Formatting left the three new Python files unchanged. No required target pyright CI gate found; no full-matrix or release/native injection build claim |
| Selected source review | Complete: `full`, `result_valid: true`, `stale: false`, `approval_eligible: true`; no actionable file comments, error or unresolved/deferred findings | `issue194/source-review-1.json`; actual source `ReviewService.ai_review_local` via `debugpy_code_review`, base `origin/main`, committed/uncommitted/untracked content, lightweight single-reviewer mode, default model selection. Local result only, not a submitted GitHub approval or merge permission |
| Post-final-run creation-owned PID inspection | No matching recorded process was still alive | Supplied independent inspection of exact creation-owned PID identities from `acceptance-1`, `edge-acceptance-1` and `ordinary-dap-regression-1`. Does not alter aborted reports' `cleanup_verified: false`, result-integrity flags or historical failures |
| Git / PR / source watcher — historical 2026-11-09 snapshot | Plan-only commit exists; PR preparation ready; feature delivery still open | Supplied HEAD above; implementation uncommitted. W10/W11 complete, W12 in progress, W13 pending. No push, PR or source watcher; App-host Git/GitHub tools then source PR Watcher retain ownership; no separate SDK issue/publication controller, Agent merge, merge or release authorized |

**Coverage detail and chronology:**

- `focused-regression-1`: The native owner selected 13 relevant unit files covering mapping, source paths, breakpoint validation/predicates, classification/callbacks/settrace, step completion/targets/lifetime, stop state, template stepping and exceptions, plus the then-current 20 DAP source-map cases. This report predates the final goto callback repair; later DAP reports supply the repair's passing evidence.
- `ordinary-dap-regression-2`: New source maps plus existing goto/step targets/comprehension stepping, stack positions, breakpoint add/remove/hit IDs/exclusion, concurrent thread stops, attach disconnect, ordinary source paths and multiprocessing spawn auto-attach. Symlink skips remain explicit limits.
- `source-map-final-1`: Exact minimal scenario in launch and CLI attach, map-before/after-breakpoint orders, active-frame late mapping, condition/hit count/logpoint presentation, replacement/clear/invalid-state retention, cross-OS path mappings in canonical/logical modes, invalid-then-valid mapped goto, multiple runtime sources with step in/out/over/targets, and same-process reattach without inherited maps or bindings.
- Cross-OS path-mapping cases executed on Windows do not constitute execution on another OS. Reports overlap; their pass counts are not a count of distinct tests across runs.
- Integrity and owned cleanup are verified only where explicitly reported above. Later successful runs do not retroactively complete the timed-out/aborted reports or verify their cleanup.
- The separately supplied post-final-run PID-identity inspection found no matching recorded process still alive for the three named earlier attempts. That current liveness observation is not a retroactive change to native report cleanup/integrity fields or validation outcomes.

Future bounded updates must continue distinguishing intended work from actual executions, retaining failures, skips and support limits without upgrading infrastructure receipts or configuration labels into feature/backend evidence.

## Decisions

| Date | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-09 | Treat #194 as a native feature, not a defect RCA task | Explicit approved handoff; no invented root cause or failing-before requirement |
| 2026-11-09 | Use only explicit `setSourceMap` / `sourceMaps` | Developer-approved feature contract; pydevd aliases and automatic generation excluded |
| 2026-11-09 | Use an independent mapping service with inclusive forward/reverse offsets | Supplied scope and range semantics |
| 2026-11-09 | Replace a source's entire mapping on each request; empty array clears | Supplied lifecycle contract, including rebinding removed destinations |
| 2026-11-09 | Apply ordinary path mapping toward runtime before generated-source mapping | Supplied composition order |
| 2026-11-09 | Reject invalid or conflicting requests atomically while retaining the prior valid mapping | Supplied validation contract, including distinct editor sources claiming the same runtime source |
| 2026-11-09 | Keep mappings session-local and require monitoring/settrace parity | Supplied cleanup and observable parity requirements |
| 2026-11-09 | Use this single plan and the installed fallback conventions | Explicit plan path and caller-supplied absence of target plan README |
| 2026-11-09 | Leave Git/publication/monitoring with the original controller; never merge or release | Original entrusted workflow; this request is materialization only |
| 2026-11-09 | Mark W10/W11 complete and proceed to entrusted App-host PR preparation with W12 in progress and W13 pending | Supplied full, valid, non-stale, approval-eligible local review without actionable/unresolved/deferred findings; native evidence, limits and final gates remain accurate; no delivery-complete claim or planner archival |
| 2026-11-09 | Keep publication with host Git/GitHub tools on the exact current branch, then use the actual source PR Watcher | Supplied original permissions remain unchanged; local review is not a GitHub approval or authorization for a separate SDK issue/publication controller, Agent merge, merge or release |
| 2026-11-10 | Record W12 as published and retain W13 as ongoing with the existing source owner | Supplied OPEN PR #221, committed history and matching local/remote/PR head establish publication; the historical nested-context monitor probe's `prs: []` and historical feedback reports do not establish active polling, CI completion, current-head approval or overall success |
| 2026-11-10 | Record completed same-file archive publication at `7497e44797c125ad86ec9123a925bf9d79cb56d7`; retain W13 with the authoritative root-App owner | `USER_PLAN_ARCHIVE_ANCHORS_194_PR221_20261110` and supplied immutable root receipt: matching local/remote/PR head confirms publication; root-App `PrMonitor` at `61354` is the retained owner, while `53015` observations are superseded nested-context history. Archive remains implementation ready for PR, not lifecycle completion, CI completion, current-head approval, merge, or release |

## Risks / unknowns

- Execution is limited to Windows x64 CPython 3.13.12 with settrace and monitoring. Target Python >=3.9 / tox 3.9–3.15 support is not a claim that those other versions or OSes were tested.
- All 16 ordinary-regression skips are unavailable Windows symlink creation (`WinError 1314`); symlink coverage remains unexecuted, not passing.
- Selected local source ReviewService review and PR-preparation readiness retain their historical completion. The retained review was full/valid/non-stale/approval-eligible with no actionable/unresolved/deferred findings at that checkpoint; it is not current-head approval, a submitted GitHub approval or merge permission.
- `focused-regression-1` predates the final goto callback repair. Later ordinary/final DAP evidence verifies the repair, but the earlier report must not be relabeled as a post-repair full rerun.
- `acceptance-1` and `edge-acceptance-1` retain incomplete timed-out/aborted reports and unverified report cleanup. Independent post-final-run inspection of their exact recorded PID identities and those of `ordinary-dap-regression-1` found no matching process still alive; this does not rewrite the aborted reports' `cleanup_verified: false`, result-integrity flags or failures.
- The native tool's `backend_execution_verified` remains `false`. Actual engine/frame/tracing assertions are narrower evidence; configuration labels and environment receipts do not prove execution.
- Host-loaded agent/skill content parity remains unknown despite observed pack/disk/running-MCP identity.
- PR #221 is OPEN and archive publication is complete at independently observed local/remote/PR head `7497e44797c125ad86ec9123a925bf9d79cb56d7`; W12 is complete. W13 remains ongoing with root-App `PrMonitor` at `http://127.0.0.1:61354/?pr=221`. Its cached `92223338e732d5fde682c381e6d40d47ec38c516` head and selected status do not establish current-head approval, CI status, merge readiness, or completed monitoring.
- The historical `http://127.0.0.1:53015/?pr=221` / `prs: []` and publication `null` observations are nested-workspace-context probes in the same MCP PID, superseded for current ownership and archive-publication state. They neither identify the entrusted owner nor prove it has no active entry. The completed archive hash is known; this metadata-only correction requires no repeat of the original archive move, commit, push, or remote confirmation, while its distinct parent-owned publication remains separate. Archive does not claim CI repair completion, current-head approval, merge/release or overall lifecycle success; no second owner/dispatcher or separate SDK issue/publication controller is authorized.
- No release/native injection build or full Python/OS matrix is claimed. No required target pyright CI gate was found; do not invent a successful pyright gate.
- Issue, branch, Git/lifecycle and validation details remain attributed caller-supplied snapshots. This planner has not independently checked Git, remote state, runtime behavior or cleanup.

## Learnings

- **Environment isolation:** A provisioned debugger without pytest can remain untouched while the source environment owner supplies an isolated uv native pytest interpreter. A rejected environment attempt can reserve its artifact output; retain the rejection and use a fresh output directory for the retry.
- **Harness contracts:** Startup changed events are deferred until `configurationDone`; tests must respect that ordering rather than changing product notifications. `Target.configure` overwrites driver args, so the corrected fixture uses `targets.Program(args=...)`. CLI attach needs a `debuggee.setup` wrapper while retaining the exact minimal example.
- **Structural seams:** Preserve `SimpleNamespace` handler seams when refactoring instance helper calls; the initial 33 structural failures and 6 new fixture/path-validation failures remain recorded even after their passing regressions.
- **Breakpoint lifecycle/presentation:** Reverse mapping must preserve correct direct-runtime client presentation as well as requested editor coordinates. Abrupt disconnect must clear the breakpoint registry, not only maps, to avoid stale mapped bindings. Direct unit regressions cover both discovered gaps.
- **Single error response:** `Request.error` already sends the response around `cant_handle()`. The introduced duplicate goto response asserted and killed tracing; the regression guard found a real implementation defect. Ordinary and mapped invalid-then-valid goto now pass after removal of the redundant response.
- **Runtime proof:** Assert actual paused code filename/line, engine class, active tracing/local LINE events and worktree debugger path. Keep these observed per-backend assertions distinct from the native tool's still-false `backend_execution_verified` flag and unknown host-loaded prompt parity.
- **Contract documentation:** `docs/source-mapping.md` and the README link record the explicit request, inclusive maps, composition, replacement/clear, validation and session-local behavior without extending the feature exclusions.
- Keep future notes attributable to supplied evidence and batch them into meaningful checkpoints. Preserve failures, skipped symlinks, overlapping reports and platform/version limits rather than replacing them with an unqualified success claim.

## Next steps

1. **Existing source PR Watcher owner — W13 (ongoing/retained):** Retain root-App `debugpy_eng.fix_loop.pr_monitor.PrMonitor` at `http://127.0.0.1:61354/?pr=221`; preserve actual monitoring status, feedback and next-owner handoff within the original scope. **Exit:** Later supplied root-owner evidence supports any state change; cached head, nested-context `prs: []`, historical feedback reports and policy receipts are not treated as active polling, CI completion or current-head approval. No second owner/dispatcher, substitute service, Agent merge, merge or release.
2. **Archive-publication anchor — stable fact:** The original archive publication is complete at `7497e44797c125ad86ec9123a925bf9d79cb56d7` (parent `92223338e732d5fde682c381e6d40d47ec38c516`). A later metadata-only commit need not embed its own hash or reopen archive-publication work.
3. **`_DebugpyPlanner` at meaningful checkpoints:** Apply only supplied bounded `UPDATE` requests to `.github/plans/archived/FIX_194_NATIVE_SOURCE_MAPPING_PLAN.md`. **Exit:** Status, evidence, remaining limits and next owner stay accurate without implementation, research, tests, Git, publication, child invocation, moving/deleting/archiving this plan or a premature delivery-complete claim by this editorial planner.
