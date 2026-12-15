# Issue #223 — uncaught exception hook tracing

Status: **Implementation, regression, selected native/backend, installed acceptance, quality and local review checkpoint complete; host archival complete. Current phase: final post-archive focused native acceptance/lint, then entrusted Git/push/PR publication. Final results, publication and source watcher/CI/review remain pending.**
Last checkpoint: 2026-11-11. Current authority: bounded `PLAN_REQUEST: UPDATE` with caller-supplied completed host-archive facts. Implementation evidence authority remains the complete caller-supplied `validation/implementation-checkpoint.txt`. Initial materialization authority remains `AUTHORITY_SOURCE: approved_handoff`, the entrusted original request and supplied `HANDOFF_CONTEXT`; no discovery or strategy change.

## Context

- Source issue: [microsoft/debugpy2#223](https://github.com/microsoft/debugpy2/issues/223). At handoff: OPEN, assigned to `heejaechang`, no comments, issue artifacts response successful with length 0, no images. PR: pending.
- Canonical `PLAN_PATH`: `.github\plans\archived\FIX_223_UNCAUGHT_EXCEPTION_TRACING_PLAN.md`. Host archival is complete; all future follow-ups use this archived file. The former active path is absent, with no duplicate active copy.
- Original permission: “Handle this issue end to end in debugpy2. Investigate, implement, add tests, and validate. Commit and push, open a PR, and monitor and address CI failures and review feedback until it is ready to merge. Do not merge.”
- Goal/user impact: Windows CPython 3.14 forced-settrace startup-configuration uncaught exceptions must publish the expected exception stop, preserve filtered stack/exceptionInfo/output, and complete after continue rather than deadlocking.
- Historical report, not a current validation result: baseline `59bc6a27`, installed package 2, Windows AMD64 uv CPython 3.14.6 / pytest 9.2, forced settrace. The reported original journey is `tests/debugpy/test_api.py::test_startup_configuration_reaches_debug_session[attach_connect(api)]`, with a `startup_vendor` callback, `redirectOutput=true`, module exclusion `startup_vendor/include=false`, `maxExceptionStackFrames=-2`, and the uncaught filter.
- Current supplied baseline: `4a26b14a22216b134712454c414466fd290ede10`, including #225; the baseline still reproduces. The worktree was clean at initial handoff, before this plan and before product/test edits. The implementation checkpoint now records the narrow hook repair, regression tests and ADR 0001. Actual branch remains `heejaechang-issue-223-windows-cpython-3-14-settrace-startup-co-fc37ed`. App-managed rename failed with a Git reflog path error; no raw rename performed.
- Workspace: `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-223-windows-cpython-3-14-settrace-startup-co-fc37ed`.
- Private evidence root: `C:\Users\hechang\.copilot\session-state\0f06b617-e3a9-41ca-8884-54565ff5933a\files`. All evidence paths below are relative to this root, not repository paths.
- In scope: native regression, narrow caller-owned uncaught-hook tracing-context correction for sys/threading counterparts, saved-state/finally restoration, original-hook chaining, selected backend/native/installed validation, source review, source PR preparation and host archival, commit/push/PR, and one source watcher through ready-to-merge.
- Non-goals: merge, release, toolset/parent-checkout changes, broad exception-processing/trace-consumer/stop-coordinator changes, or fixing the uv stdlib-alias classification defect here. That defect remains a separate contributing-producer follow-up in the existing [microsoft/debugpy2#224](https://github.com/microsoft/debugpy2/issues/224), not a claimed fix or a new/duplicate implementation task.

## Constraints & policies

- This archived file is the source of truth; `_DebugpyPlanner` is its only content writer. Subsequent requests use bounded `UPDATE` operations against `.github\plans\archived\FIX_223_UNCAUGHT_EXCEPTION_TRACING_PLAN.md` only. Do not recreate an active copy or repeat the completed host archive.
- Target `.github/plans/README.md` and this plan were absent at materialization. The explicitly authorized fallback is the installed pack's `.github/plans/README.md`; no target instruction/agent directories are replaced.
- Engineering outcomes below are attributed to the initial approved handoff, the explicitly identified caller-supplied implementation checkpoint or later bounded host facts, not independently rerun by the planner. This operation does not authorize planner execution, source edits, Git, children, publication, or archival.
- Retain the native harness and original journey/settings. Cover selected monitoring/settrace backends, both hook counterparts, API/CLI and socket directions. Record actual interpreter/platform/backend evidence and unsupported combinations; a requested backend alone is not verified engine execution.
- Preserve exception selection, frame filtering, stop-event coordination/atomicity, consumer suspension, original hook arguments/returns, and owned cleanup. Restore the exact prior tracing-suspension state even when processing fails, before calling user/original hooks. Untraced-thread hooks retain no-stop/chaining behavior.
- Keep evidence private to debugpy2. Preserve actual failure receipts and passing proof, distinguish observer samples from debugger stops and installed acceptance, and rerun final behavior without investigative shims.
- Use source validation/review/publication owners. The supplied requirements/environment are already captured; do not modify selected debugger environments or transpose pack `check.py`/toolset-version/lock chores into this debugger fix. The target uses versioneer and has no static project locks/version bump target for this change per handoff. No release is authorized.
- Preserve target landing policy for the entrusted implementation owner: quality gates, remaining-work issues/status updates, successful push and up-to-date verification, owned cleanup, and durable handoff. Original permission covers Git/push/PR/monitoring, never merge.
- Source `debugpy-pr-preparation` and trusted host own archival; the supplied host checkpoint records the completed `git mv` and no-duplicate verification. Planner records supplied status only and does not repeat archival. Final post-archive validation/publication still precedes monitoring. Use one source PR Watcher, not App Agent merge; if MCP persistence is unavailable, the host uses the documented source `monitor-pr` detached lifecycle with readiness and after-idle evidence.

## Acceptance Contract

1. **Observable change**: the original Windows CPython 3.14 startup uncaught-exception journey stops once with the configured presentation, then continues and exits instead of hanging.
2. **Success criteria**:
   - [x] Original native journey/settings produce exactly one exception stop; stack is `inner, middle, outer, <module>`; exceptionInfo stack is `middle, inner`; redirected stdout is the configured output followed by a newline; continue completes/exits.
   - [x] Explicit original-scenario coverage exercises API and CLI in both socket directions with selected settrace and monitoring engines; record actual results and any unsupported combinations.
   - [x] A real worker-thread uncaught hook exercises both engines through DAP, including the required stop/continue and real custom/original-hook behavior.
   - [x] Nested prior-suspended state and processing failures preserve exact saved-state/finally restoration. Complete debugger-owned processing includes preprocessing/log formatting, thread lookup, selection, and stop production, including `str`/framework callbacks.
   - [x] User-supplied original sys/threading hooks run after restoration and preserve arguments/returns.
   - [x] Private isolated installed baseline fails and installed candidate succeeds at the same behavioral boundary; final native and installed journeys run without investigative shims.
   - [x] Selected exception/trigger/API attach regressions and repository lint pass; source review is complete and actionable findings are resolved or explicitly dispositioned.
3. **Regression guard**:
   - [x] Untraced-thread hooks preserve no-stop/chaining; existing exception selection, configured filtering/output, stop-event coordination and atomicity remain unchanged.
   - [x] Do not weaken consumer suspension or broaden `process_exception`/callback-consumer behavior to evade re-entrancy.
   - [x] Do not claim stdlib-alias classification repaired, artifact-only interventions installed acceptance, or native receipt flags stronger than observed.
4. **Scope boundary**: narrow uncaught-hook ownership repair and the entrusted validation/PR lifecycle only; separate tracking for residual alias classification; no merge/release/toolset/parent changes.

Completed checks record the supplied pre-archive implementation evidence below. They do not complete final post-archive candidate acceptance/lint, Git/publication or CI/review. Selected backend cases passed, but native receipts still report `backend_execution_verified=false`; no full interpreter/platform/free-threaded matrix or full callback/backend attestation is claimed.

## Strategy

The approved strategy is supplied, not discovered here. Specific symbols below are observed causal anchors or implementation hypotheses to verify, not mandated edit sites.

1. **Preserve the accepted causal boundary.** Reuse the gate/challenge evidence for hook-owned re-entrant self-suspension after enqueue and before publication; do not restart discovery or treat alias classification as the only cause.
2. **Tests before behavioral edits.** Add and run failing native mechanism tests; add explicit original-scenario backend coverage and real threading/custom-hook DAP proof.
3. **Minimal producer correction.** Suggested approach: protect complete debugger-owned uncaught-hook processing with the existing engine saved-state suspension/finally-restoration semantics; restore before invoking original/user hooks. Verify both hook counterparts and preprocessing coverage against actual code. Existing `trigger_exception_handler` is supplied analogous prior art. Do not transplant artifact intervention wrappers wholesale or change stop consumers.
4. **Causal spike and clean acceptance.** Run the same causal spike against the real candidate, then the uninstrumented boundary. Record `ROOT_CAUSE` / `VERIFIED` / `FIX_SPIKE` / `APPROACH` together after actual results. Artifact-only interventions do not satisfy this phase.
5. **Validate and review.** Retain installed baseline/candidate proof in private isolated targets, final native/backend/lint results, cleanup evidence, and source review. Optional impact/coverage assistance follows `debugpy-post-implementation-validation`; local source review follows `debugpy-code-review`, without substituting for direct proofs.
6. **Prepare and shepherd, never merge.** Track residual alias work, truthfully update source status, record readiness, complete source preparation/host archival and commit/push/PR, then one source watcher addresses CI/review until ready to merge. User alone merges.

## Work items

“Done (supplied)” means completed evidence recorded by the caller, not rerun here. Implementation gates are complete within the recorded scope and limits. W11's host-archive portion is complete; its final validation/publication gates and W12 remain pending. W7 records pre-archive validation, not the pending final post-archive rerun.

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W1 | Issue intake, requirements/environment, original baseline and control | Done (supplied; limits retained) | Entrusted fix owner | Complete report read; exact original settrace timeout retained as failure; monitoring control and cleanup/evidence pointers preserved. |
| W2 | Bounded RCA gate and adversarial challenge | Done (supplied) | Source RCA owners | `RCA_GATE: PASS`, `block_implementation: no`; `RCA_ADVERSARY: SURVIVED` for the stated joint-producer mechanism, without uniqueness/installed/spike claims. |
| W3 | Failing native regressions and explicit coverage | Done (supplied) | Implementer | Mechanism baseline: 24 fail / 24 pass; new DAP baseline: all 8 fail at the unexpected first breakpoint. Explicit original backend/API/CLI/socket and real threading/custom-hook cases retained. |
| W4 | Narrow uncaught-hook ownership repair | Done (supplied) | Implementer | Both uncaught hooks save the actual engine's state before all debugger-owned preprocessing/stop work, restore in `finally`, then chain with original arguments/returns. Only behavioral source change is `exception_handler.py`; ADR 0001 records ownership. No consumer/coordinator/filter/alias-classifier edits. |
| W5 | Candidate causal spike and evidence checkpoint | Done (supplied) | Implementer / fix owner | `hook-spike-after`: 64 passed, including original boundary and new DAP; actual `ROOT_CAUSE/VERIFIED/FIX_SPIKE/APPROACH`, uninstrumented proof and owned cleanup recorded below. |
| W6 | Isolated installed before/after acceptance | Done (supplied) | Fix owner | Exact installed baseline times out at 30s with no incoming stopped packet; installed candidate original 8 + new DAP 8 all pass naturally. Package/handler identities, original assertions, corrected analyzer and cleanup retained. |
| W7 | Selected native/backend regressions and repository quality gates (pre-archive) | Done (supplied; backend limits retained) | Implementer / validation owner | Candidate 64, related settrace 124 and related monitoring 20 passed; native execution/integrity/cleanup true, backend verification conservatively false. Repository Ruff and `git diff --check` passed. Final post-archive acceptance/lint remains W11. |
| W8 | Source code review | Done (supplied; findings dispositioned) | Source review owner / fix owner | Full valid source review includes all 6 candidate files with all stages complete. Two evidence-only findings dispositioned below; no product repair requested. Local approval eligibility is not GitHub review or CI approval. |
| W9 | Residual alias follow-up and truthful issue status | Done (supplied; existing follow-up linked) | Fix owner | Existing https://github.com/microsoft/debugpy2/issues/224 tracks residual alias classification; no duplicate/new implementation. #223 stays open until merge; alias repair is not claimed. |
| W10 | Plan closeout and readiness handoff | Done (supplied; readiness retained) | Fix owner + planner | Actual results, identities, limitations, review dispositions and learnings recorded. Host has now archived this same plan; this bounded UPDATE records the canonical archived path without recreating an active copy. |
| W11 | Source preparation, archive, final acceptance, commit/push and PR | Archive complete (supplied); final validation/publication pending — next | Trusted host / source preparation owner | Host staged only the exact formerly untracked active plan, moved it with `git mv`, and verified active absent / archived present / no duplicate; canonical path recorded. Remaining: final cleanup and post-archive focused native acceptance/lint, required-coauthor commit, pull/rebase, successful push/upstream verification and PR against `main`; retain actual final results and PR URL. None of those final validation/publication outcomes is yet observed. |
| W12 | Single-watcher CI/review shepherding | Pending | Source PR Watcher / fix owner | After archival/publication, one persistent source watcher demonstrably runs; attributable CI/review/conflict follow-ups resolved until ready-to-merge, final status/remaining limits reported. No merge or release; #223 stays open until merge. |

## Investigation log

These are supplied executed results, not planned commands. Exact invocations belong to the retained artifacts; no command is invented here.

| Evidence / journey | Supplied outcome and limits | Private pointer |
| --- | --- | --- |
| Native requirements/environment | Windows AMD64 CPython 3.14.6, GIL=true, pytest 9.2.0. Selected interpreter `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-f98f15bfa252817d\Scripts\python.exe`; no selected debugger environment modified. | `bootstrap/native-requirements.json/requirements.json`; `bootstrap/native-environment/environment.json` |
| Original uninstrumented settrace | Timed out at 90 seconds waiting for stop. Native tool reported “Native pytest returned1 without a unique execution report”; native execution/integrity/cleanup/backend flags false. Runner/server/adapter PIDs 65164/62496/69444 subsequently verified gone. Do not convert receipt to success. | `repro/baseline-settrace/` |
| Exact monitoring control | 1 passed; integrity/cleanup true; `backend_execution_verified=false` retained conservatively. | `repro/baseline-monitoring/tests.json` |
| Unchanged runtime capture | Exact original fixtures byte-identical; observer-only runtime samples, not breakpoint evidence. Real wire uncaught request/verified response/configurationDone/output match live receiver flags/config/exclusion/limit. All 11 owned actors joined/gone. Not installed-wheel acceptance. | `investigation/exception-state/RCA_EVIDENCE_REPORT.md`; accompanying `server-53320.json`, `wire-evidence.json`, manifest, invocation and cleanup |
| Independent debugger attempt | Failed before launch because selected native environment lacked an installed debugpy distribution. No environment modified; no successful debugger launch claimed. | Same RCA report |
| Step 4 gate | `RCA_GATE: PASS`, `KIND: bug`, `EVIDENCE_REQUIRED: none`, `block_implementation: no`; all checks passed, 25 manifest hashes and 61 packet anchors verified. No additional gate evidence required for this bounded claim. | Approved handoff; supporting RCA report/artifacts above |
| Adversarial challenge | `RCA_ADVERSARY_ACTION: run` because initial challenge was missing; completed `RCA_ADVERSARY: SURVIVED`. Fresh unchanged server 73652 deadlocked after enqueue/before publication and was intentionally terminated with 15; not a native pass. Alias-only and hook-only artifact interventions each naturally passed 1 with original fixtures/settings/actor and correct DAP stack/exceptionInfo/output/continue. Each case's 11 owned actors joined/gone; target clean. | `investigation/adversary-223/challenge-observations.json` |
| Binding/identity | Inherited `native-sessions/` and `bootstrap/toolset-identity.json` retained. Materialization re-bound the same explicit roots and read captured target policy; identity diagnostic written separately. Host-loaded agent/skill equality remains unknown, neither verified nor an invented blocker. No debugger/test execution by planner. | `native-sessions/f7ba1e117ff44e51bbc23fcf86cbfd1c/root-policy.txt`; `bootstrap/planner-toolset-identity.json` |

Retained supplied SHA-256 anchors:

- Native environment: `cb63c813352575e71ab706653eca5442bd23266f35d94fcb5b79efc969101f53`.
- Monitoring tests receipt: `37dcd740ae1b8ff142dc07ea4095bbf4e7fe7d4b53144caee2bb9b65194b776d`.
- Original raw `server-53320.json`: `8db0ee1a8b11c254f51b91b2946b3319bcd6151226a6bd55590ee98a9e4106bf`.
- Adversary observations: `7f119d9b3d18e2a683e232077ffcd841fcbd8c1859a39a33b06d1ae9ee7ec463`.

### Historical RCA checkpoint — before implementation; original distinctions retained

The following checkpoint is retained as the pre-implementation state. Its pending candidate/spike/installed statements describe that time, not the current status; the later implementation checkpoint below records the supplied completed proof separately.

- **ROOT_CAUSE:** two stable original main-thread snapshots show `_sys_excepthook` → `process_exception` → `_stop_on_exception` → `_begin_stop` → uv alias `threading.Condition.notify_all` → actual `Settrace._trace_callback` on a line event → `_handle_line` → `_suspend_this_thread` wait. The original main thread is traced. Correct exception selection and stopped body are already queued, but no stopped packet is published.
- **Ordering/state:** `_stopped_by`, publication thread and current thread match; allowedThreads is empty, event.completed=false, `_publishing=false`, publisher_ident=null. The supported boundary is **after enqueue, before publication**; the original pre-enqueue hypothesis was refuted.
- **Contributing producer:** initialized resolved stdlib roots use `cpython-3.14.6`; the traced uv alias filename uses `cpython-3.14`. Fast `is_stdlib_filename=false` while resolved `is_stdlib_frame=true`. Hook-only intervention suppresses false→true→false while alias filename classification remains false. Alias-only also passes: neither correction is uniquely necessary.
- **VERIFIED:** supplied gate PASS and independent challenge SURVIVED establish the bounded hook-owned re-entrant self-suspension/joint-contributor claim. They do not establish a universal alias cause, unique correction, candidate product fix, installed acceptance, or final spike.
- **FIX_SPIKE:** pending against real product/test edits. Artifact-only hook/alias interventions are diagnostic evidence, not completed native candidate or package validation.
- **APPROACH:** supplied suggested narrow hook-owned saved-state suspension/finally restoration, including preprocessing, with restoration before original hooks. Precise implementation remains to be verified; `trigger_exception_handler` is analogous prior art. Consumer suspension is not to be weakened.

### Implementation checkpoint — 2026-11-11, authoritative supplied facts

Authority: the complete private `validation/implementation-checkpoint.txt`, supplied by the existing fix owner for this exact plan and the same workspace/artifacts roots in Context. Facts below are recorded without independently rerunning, researching or altering their receipts. The earlier synchronous UPDATE omitted the absolute artifact root and read/changed nothing; this is its bounded same-plan retry, not a new materialization or discovery.

#### Causal and implementation result

- **ROOT_CAUSE:** ordinary uncaught-hook processing re-enters tracing and suspends the stop-producing thread after enqueueing stopped and before publishing it. The uv lexical/resolved stdlib-alias mismatch is an enabling contributor. The earlier pre-enqueue hypothesis remains refuted.
- **VERIFIED:** original runtime state and `investigation/exception-state/RCA_EVIDENCE_REPORT.md`, independently reproduced baseline and alias-only/hook-only controls in `investigation/adversary-223/challenge-observations.json`; `RCA_GATE: PASS`, `EVIDENCE_REQUIRED: none`, `block_implementation: no`, `RCA_ADVERSARY: SURVIVED`. Neither correction location is uniquely necessary. Completed native and installed before/after proof below establishes the candidate boundary without converting the earlier diagnostic interventions into installed acceptance.
- **FIX_SPIKE:** real-engine mechanism baseline has 24 failures / 24 passing true-state controls; all 8 new DAP baseline cases fail at an actual unexpected first breakpoint rather than the exception stop. With the candidate, the 48 mechanism + 8 original startup + 8 new DAP cases all pass (64); installed baseline failure and installed candidate 16-pass acceptance independently retain the original behavioral boundary.
- **APPROACH (implemented):** both uncaught hooks in `exception_handler.py` save the actual engine's current-thread suspension state before logging, thread lookup, exception selection and stop production; restore it in `finally`; then chain original/user hooks with original arguments and returns. This is a root-cause correction of one evidenced tracing-ownership producer, not a uniqueness or alias-repair claim. No stop-coordinator, callback-consumer, filtering or alias-classifier edits. ADR 0001 documents the ordinary-entrypoint tracing ownership invariant. No dependency/version/tag/release change.

#### Native regression and quality receipts

Interpreter/platform: `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-f98f15bfa252817d\Scripts\python.exe`; Windows AMD64, ordinary GIL-enabled CPython 3.14.6, pytest 9.2.0. Paths are relative to the private evidence root.

| Executed proof | Actual supplied outcome | Receipt / identity |
| --- | --- | --- |
| Failing-before real-engine mechanism tests | `tests/tests/test_exception_hooks.py`: sys/threading hooks, both engines, traced/untraced/missing threads, initial false/true state, original chaining arguments/return, restoration when logging, thread lookup or exception processing raises. 48 cases: 24 fail / 24 pass. False-state assertions fail at unprotected formatting/lookup/processing; true-state controls pass. Native execution/integrity/cleanup verified. | `validation/hook-regressions-before/tests.json` |
| Failing-before DAP boundary | `test_uncaught_hook_restores_tracing_for_chained_hook`: main/worker, API socket both directions and both backends. All 8 fail because the first stop is a breakpoint in debugger-invoked `__str__`, not the required exception. Native execution/integrity/cleanup verified. | `validation/hook-dap-before/tests.json` |
| Passing-after spike, original and new DAP | 64 passed: 48 mechanism + 8 original startup + 8 new DAP. Original startup test explicitly uses `tracing_backend` for both engines across the original 4 API/CLI socket modes; surrounding fixture and exclusion/output/stack-limit/uncaught assertions remain intact. New DAP first stops for the exception, then after continue reaches chained user-hook and user-invoked `__str__` breakpoints and expected output/exit. | `validation/hook-spike-after/tests.json`; SHA256 `4c16e0d61c419a43c15d29a264458995db7693a9330e69e02b260eabdaa09197` |
| Related selected settrace regressions | 124 passed: stop-state/SystemExit/callback unit modules, trigger handler and selected unhandled/exception-stack/internal/propagation/recursion/control-flow DAP nodes; declared fixture-level backend cases retained. | `validation/related-settrace/tests.json`; SHA256 `b4d842ae2603e9be62bca37be29024cf321b2480387c2ef57dbaa3464c4830a5` |
| Related selected monitoring regressions | 20 passed: trigger handler and selected uncaught/internal/propagation/recursion/control-flow DAP nodes. | `validation/related-monitoring/tests.json`; SHA256 `7bf44936bf9b24c71ebd397a9ff44fd87172f76f254b7e06a60fbd0c6f2a7eef` |
| Repository quality | Ruff passed via the locked pack `check.py` PEP 723 launcher; `git diff --check` passed. These are supplied executed results, not planner commands. | `validation/ruff.log`; authoritative checkpoint |

For the three passing native runs, native execution, result integrity and cleanup are true. `backend_execution_verified` remains conservatively false in the native receipts; do not rewrite it or infer full callback/backend attestation from selected configuration. The original runtime evidence observes the actual `SettraceEngine` callback. No investigative shims were active. No full interpreter/platform/free-threaded local matrix is claimed, and selected original environments were preserved.

#### Isolated installed acceptance and measurement transparency

- `installed-proof/provenance.json` retains the exact baseline `git archive`, separately uv-built wheels and `--no-deps --target` installations in private artifacts. Candidate source snapshot differs from baseline **only** in `exception_handler.py`; this installed source comparison does not imply the complete candidate lacks test/docs/plan changes.
- Actual runner identities and **all** actual server `debugpy.__file__` log entries verify the respective installed package rather than source/candidate leakage. Retained provenance and baseline/candidate logs are the identity evidence; no new interpreter/environment installation is implied.

| Artifact / exact-byte identity | Supplied SHA256 |
| --- | --- |
| Baseline archive | `3d1ddd7d61461126635c546a381267c14fd25e1f15d306b48062c21f6087ab02` |
| Baseline wheel | `86b392261bc731ea3bbc6db1bf1e3d5e96060ee0fbb547d18ffb22eaf3a083df` |
| Candidate wheel | `fda67c34809caa5fbcac75e1ab864159137abdb745a9d3266e163fbd274c365d` |
| Baseline source/installed handler | `7b1e8e85aed057b046c9104294e5c1120df56f78e8f08fb639b311f4de407934` |
| Candidate source/installed/workspace handler | `a1f1ef952ba8ccede014b8f7c9a56453d7fa6025b4e7d066616968cc113bc05d` |

- Installed baseline exact `[settrace-attach_connect(api)]`: 30s test timeout waiting for the exception, original hook then self-suspension in logs, exit 1, **zero actual incoming stopped packets**. This is distinct from the original 90s native timeout and intentionally terminated adversary run.
- Installed candidate: original 8 + new DAP 8, all **16 pass naturally**, exit 0, with expected stop/stack/exceptionInfo/output/continue/exit assertions. `installed-proof/acceptance.json`, `installed-proof/baseline-run/reanalysis.json` and `installed-proof/candidate-run/result.json`/JUnit/logs preserve the results.
- The first analyzer mistakenly counted the client's `"Waiting for next ... stopped"` expectation string as an emitted packet and asserted. Preserve `installed-proof/baseline-run/result.json` unchanged. The corrected JSON decoder reads only incoming Adapter wire packets; `installed-proof/baseline-run/stopped-packets.json` contains zero. Reanalysis reused the same real baseline run without rerunning it; candidate acceptance then succeeded. Do not silently relabel the first analyzer failure as a clean initial success.
- All recorded owned PIDs are gone/joined; no cleanup kills. No existing environment installation, product instrumentation or parent-checkout write.

#### Source review and finding dispositions

- Full source `debugpy_code_review`: `base_ref=baseline`, `include_committed=false`, `include_uncommitted=true`, `include_untracked=true`, `lightweight=false`. Exact full original result remains in `review/initial`; all 6 candidate files were included.
- Completeness full, `result_valid=true`; advocate/skeptic/architect/rules/synthesizer stages all completed without errors. Local `approval_eligible=true` is **not** a posted GitHub review or CI approval.

| Finding | Original report | Disposition and evidence |
| --- | --- | --- |
| `598a29cb35901e00` | Warning / verified: plan still pending acceptance. | **ACCEPTED; resolved by this evidence checkpoint.** Record the already executed native/installed results and identities above, not test inspection alone. Initial review correctly saw a stale pending plan and lacked the final evidence; retain its original report. |
| `723ce81bc56f9ca5` | Info / unverified: product causal correction. | **RESOLVED — evidence-only.** Actual failing-before/passing-after native tests, installed original-boundary proof and prior independent intervention controls supply the evidence. No fabricated independent reviewer reproduction is claimed. |

No concrete behavioral code defect or applicable rule violation was established; review requested no product repair. These dispositions do not complete later PR review/CI or imply a second independent review run.

#### Implementation handoff and current preparation boundary

- Implementation readiness is retained and host archival is now complete, not lifecycle completion. Residual alias coverage is already tracked in https://github.com/microsoft/debugpy2/issues/224; do not create a duplicate or implement it as part of this fix. Source #223 stays open until merge.
- Supplied executed preparation facts: root/`.github`/`docs` searches found no PR template; `git fetch --prune origin` succeeded, `origin/main` remains the exact baseline, and there are no stashes. App-managed branch rename was attempted and failed; the actual feature branch remains the exact Context branch.
- The host archival requirement from the implementation handoff is now completed by the supplied archive checkpoint below. The canonical path is `.github\plans\archived\FIX_223_UNCAUGHT_EXCEPTION_TRACING_PLAN.md`; do not repeat the move or recreate an active copy. No archival/move/deletion is performed by the planner.
- **Pending:** final post-archive acceptance/lint, commit with required coauthor, pull/rebase, push/upstream verification, PR creation against `main`, and single persistent source watcher/CI/review follow-through. Original user expressly entrusted those Git/PR/watch actions; do not seek repeated authorization for that existing scope. **Never merge or release.**

### Host archive checkpoint — 2026-11-11, authoritative supplied facts

- Trusted host successfully staged only the exact formerly untracked active plan, then used `git mv` to move it to `.github\plans\archived\FIX_223_UNCAUGHT_EXCEPTION_TRACING_PLAN.md`.
- Host filesystem verification: former active path present = `False`; exact archived file present = `True`. Scoped Git status showed `A` at the archived path only, with no duplicate active copy. These verification results are supplied host observations, not independently rerun by the planner.
- This archived path is the new canonical `PLAN_PATH` for all follow-ups. No product/test edits have occurred since the reviewed/validated candidate; prior evidence, results and review dispositions remain unchanged.
- Current phase is final post-archive focused native acceptance/lint, followed by entrusted commit/pull-rebase/push/PR publication. Final results and those Git/PR facts have not yet been observed. The single persistent source watcher/CI/review remains pending; merge remains prohibited.

## Decisions

| Date | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-11 | Materialize one issue-numbered plan without discovery. | Approved handoff supplies goal, contract, strategy and bounded evidence; target plan/README absent, authorized pack fallback used. |
| 2026-11-11 | Proceed from accepted gate/challenge to tests and minimal hook-owned repair. | Gate PASS does not block implementation; adversary survived the bounded joint-producer mechanism. No need to rerun discovery or claim stronger proof. |
| 2026-11-11 | Protect complete debugger-owned hook processing, restore before original hooks; verify precise edit sites. | Supplied technical decision; addresses re-entrancy without changing consumer/coordinator semantics. Artifact wrappers are not a patch prescription. |
| 2026-11-11 | Keep uv alias classification as separate remaining work. | Independent alias-only and hook-only successes show multiple contributors; hook repair leaves alias classification false. At materialization the follow-up URL was not yet supplied; the later checkpoint identifies existing #224. |
| 2026-11-11 | Initial handoff: keep candidate spike/native/installed/review/Git/CI gates pending; archive only through source host preparation. | Historical state at materialization: no product/test edits or final spike yet. Original permission entrusts delivery and monitoring, not merge/release or planner execution. Later checkpoint completes implementation gates only. |
| 2026-11-11 | Accept completed narrow hook-owned repair and supplied implementation evidence; mark ready for PR preparation. | Authoritative `validation/implementation-checkpoint.txt` supplies real before/after native and installed results, exact identities, quality checks, full source review and cleanup. No strategy rediscovery or planner reruns. |
| 2026-11-11 | Resolve the two local review findings with actual evidence, not product changes. | Preserve original full review and measurement-error history; acceptance warning is accepted and documented, causal-info finding is evidence-dispositioned without claiming independent reviewer reproduction. No established code defect or applicable rule violation. |
| 2026-11-11 | Use existing https://github.com/microsoft/debugpy2/issues/224 for residual alias coverage. | The narrow repair addresses one evidenced ownership producer and does not fix alias classification. No duplicate issue or additional implementation is needed in this task. |
| 2026-11-11 | Keep W11 final validation/publication and W12 pending; host archival of this same plan is now complete. | Supplied archive completion does not establish final acceptance/Git/PR/CI results. Existing user authority covers delivery/watch, never merge/release; preserve a single archived plan and watcher. |
| 2026-11-11 | Adopt `.github\plans\archived\FIX_223_UNCAUGHT_EXCEPTION_TRACING_PLAN.md` as the canonical path. | Host supplied successful stage/move and active-absent / archived-present / scoped `A`-only verification, with no duplicate or product/test edits. All future follow-ups use the archived path; no active copy is recreated. |

## Risks / unknowns

- Supplied mechanism/DAP/installed proof now covers both hooks, preprocessing, nested/exceptional restoration, original chaining and real worker/backend cases. Coverage remains the selected Windows AMD64, GIL-enabled CPython 3.14.6 scope, not a full interpreter/platform/free-threaded matrix.
- The enabling uv stdlib-alias classification defect remains in existing https://github.com/microsoft/debugpy2/issues/224; do not describe the hook repair as a classification fix or create duplicate work.
- Original native settrace receipt has false verification flags despite separately verified cleanup; monitoring control also lacks backend-execution verification. Later actual results must be recorded independently, not overwrite history.
- Passing native receipts verify execution/integrity/cleanup but retain `backend_execution_verified=false`; original runtime evidence, selected fixture settings and installed package identities must not be conflated into full backend attestation.
- The installed baseline's first analyzer failed from counting an expectation string, not an incoming stopped packet. Its original receipt stays unchanged; corrected reanalysis proves zero packets using the same baseline run. Preserve this distinction alongside the actual timeout/failure and candidate pass.
- Host archival and the canonical archived path are established by supplied host facts. Final post-archive acceptance/lint, commit/push/upstream verification, PR and source watcher/CI/review readiness remain unestablished; no PR URL is supplied. Local review eligibility is not remote review/CI approval.
- Host-loaded definitions remain unknown. The failed debugger launch is not runtime-debugger evidence; supplied observer samples and gate/challenge limits must remain explicit.
- Worktree, evidence and owned cleanup must survive handoff; do not broaden cleanup to unrelated processes/resources or edit toolset/parent checkouts to address the branch rename failure.

## Learnings

- Supplied learning: distinguish exception enqueue from publication; correct queued DAP content does not prove a stop reached the client.
- Supplied learning: uv alias filename and resolved-frame classifications can diverge; multiple independently effective producer interventions do not establish a uniquely necessary fix.
- Supplied prior art: complete caller-owned tracing suppression with saved-state/finally restoration, as in `trigger_exception_handler`, is preferable here to weakening stop consumers.
- Supplied implementation learning: protect complete ordinary-entrypoint preprocessing as well as stop production; restore the actual engine's exact previous state in `finally` before chaining. ADR 0001 captures that ownership invariant.
- Supplied validation learning: retain failing false-state cases and passing true-state controls; test debugger-invoked versus user-invoked `__str__` separately, including worker hooks, so restored user tracing is observable.
- Supplied measurement learning: decode incoming Adapter wire packets rather than matching expectation/log strings; preserve failed analyzer output and correct it by explicit same-run reanalysis, not a fabricated clean run.
- Supplied package learning: exact archive/wheel/handler hashes plus runner identities and every server `debugpy.__file__` entry distinguish installed before/after proof from source leakage; retain owned-PID cleanup and conservative backend flags.
- No docs/skills/toolset edits are authorized by this planner operation; the supplied ADR is an existing implementation deliverable, not a planner-created change.

## Next steps

1. **Entrusted fix/preparation owner — W11, final acceptance:** finish final cleanup and post-archive focused native acceptance/lint for the unchanged reviewed/validated candidate; do not repeat the completed archive. Exit: actual final results retained and supplied against `.github\plans\archived\FIX_223_UNCAUGHT_EXCEPTION_TRACING_PLAN.md`.
2. **Entrusted fix/preparation owner — W11, publication:** after final acceptance, finish required-coauthor commit, pull/rebase, push/upstream verification and PR creation against `main` under existing user authority. Exit: actual successful pushed/up-to-date state and canonical PR URL retained; no merge/release.
3. **Same planner — bounded follow-up only:** record supplied final validation/publication results against `.github\plans\archived\FIX_223_UNCAUGHT_EXCEPTION_TRACING_PLAN.md`, without recreating an active copy or replaying completed archive/implementation work. Exit: one source-of-truth archived plan with truthful W11 state and retained limitations.
4. **Source PR Watcher / fix owner — W12:** after publication, operate one persistent source watcher and address attributable CI/review/conflicts until ready-to-merge. Exit: source watcher liveness and actual CI/review readiness established and reported, #223 stays open until merge, #224 remains separate; **never merge or release**.

Tracking: plan-only. Beads was not requested or used; `bd` is not exposed as an available tool for this bounded planner call and was not probed.
