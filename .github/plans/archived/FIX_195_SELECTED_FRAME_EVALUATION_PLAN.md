# Issue #195: Selected-frame evaluation on suspended application threads

## Context

- **Issue:** microsoft/debugpy2#195 — https://github.com/microsoft/debugpy2/issues/195
- **Kind:** Feature / enhancement.
- **Status:** Implementation acceptance complete; W03–W13 complete, W14 ready for PR preparation, and W15 archival complete as of the caller's final pre-publication checkpoint on 2026-11-11. Post-archival candidate DAP verification and the focused fork-reset cleanup guard pass. W16–W18 remain pending; no monitor has started. Validation and review dispositions below are caller-supplied, not independently revalidated by this planner; publication and CI/merge readiness are not complete.
- **Authority:** Initial `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: human`; the latest bounded `PLAN_REQUEST: UPDATE` supplies completed archival, final candidate verification, tightly coupled fork-reset cleanup evidence, and pending host publication/monitoring. The feature-specific insertion/analogy gate remains the classification; no RCA gate/adversary verdict is asserted.
- **Original entrusted request:** “Issue: https://github.com/microsoft/debugpy2/issues/195 Handle this issue end to end in debugpy2. Investigate, implement, add tests, and validate. Commit and push, open a PR, and monitor and address CI failures and review feedback until it is ready to merge. Do not merge.”
- **Goal / user impact:** Selected-frame DAP evaluation and frame-associated mutations execute on the selected suspended application's owning thread, including synchronous result formatting. Expressions that observe thread identity, thread-local state, and current application context must see the application thread/context rather than the message-handler thread.
- **In scope:** Main and worker threads; older selected frames; watch/REPL evaluation; `setExpression` and `setVariable`; queued suspended work; early notifications; resume/step/disconnect/session races; thread-unblocking timeout ownership; reuse of the shared infrastructure for goto.
- **Out of scope:** Changes to frame-less evaluation; changes to debugger-owned top-level-await event-loop execution; reconstruction of historical context; arbitrary interruption of application code; merge; release.
- **Target worktree:** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-195-match-upstream-debugpy-s-selecte~~53b4307e`
- **Private artifacts root:** `C:\Users\hechang\.copilot\session-state\b4a2a914-7062-4611-b201-9b5ee7d755e2\files`
- **Caller-reported clean baseline:** `820fdf5372ccdcee718183f94b7dbb541654972a`.
- **Caller-reported branch:** `heejaechang-selected-frame-evaluation`, already renamed through the app; do not rename again.
- **Current caller-reported HEAD:** `820fdf5372ccdcee718183f94b7dbb541654972a`; `origin/main` had no newer commits at the last fetch. Implementation changes are not yet committed or pushed.
- **PR:** Creation pending; no PR URL supplied.
- **Current plan path / ownership:** `.github\plans\archived\FIX_195_SELECTED_FRAME_EVALUATION_PLAN.md` is the sole source of truth; `_DebugpyPlanner` remains its writer. The trusted parent staged only the untracked active plan and used `git mv` to this archived path, verifying the original active file absent, the archived file present, and scoped Git status containing only the archived addition. No active copy may be recreated. Final post-archival candidate probes are complete; commit/push/PR creation and source PR Watcher startup remain host-owned and pending. No merge or release.

## Constraints & policies

- Implement only in the bound debugpy2 worktree and retain evidence in its supplied private artifacts directory. Do not touch the main checkout or expose private source/evidence in public debugpy outputs.
- Use backend-neutral infrastructure without a pydevd dependency. Preserve monitoring/settrace parity, Python >=3.9 support, the native regression harness, source attribution, and existing namespace/locals-writeback behavior.
- Preserve the debugger-owned top-level-await helper boundary and document it explicitly. Owner-thread execution does not promise historical context reconstruction for older frames.
- Execute suspended application work outside debugger state locks, with engine tracing suppression restored afterward. Evaluation itself must not emit stopped/continued events; goto retains its existing stopped event.
- Reject stale or unavailable selected-frame context rather than silently falling back to another frame or thread.
- Cancellation is not arbitrary application-code interruption. Retain a running item's frame until actual completion; cancel queued work when its stop/session retires.
- Preserve `DEBUGPY_UNBLOCK_THREADS_TIMEOUT` semantics, with hidden timers owned only by running evaluations and isolated to their originating work/stop/session.
- Retain actual failing and passing evidence. Behavioral verification is required; use debugger inspection where runtime state, control flow, ordering, freshness, timing, concurrency, or competing producers require it. Recheck behavior without investigative instrumentation.
- Use the native environment and uv/PEP 723 launchers; preserve recovered environments and use the repository's applicable native check entry points rather than ad hoc dependency installation.
- Follow applicable delivered-change version/lock and source-attribution/adaptation policies. No release is authorized.
- The original engineering task authorizes commits, pushes, PR creation, CI/review repairs, and source PR Watcher monitoring until ready to merge. **Merging is expressly forbidden.** This is not a pipeline fix-loop.
- This planner operation is a bounded update only: no research, discovery, delegation, product edits, tests, Git, archival, publication, or monitoring.
- Formatting follows the installed pack's `.github/plans/README.md`; the target has no such README at materialization time. The installed README contains no enumerated canonical required-work-item list. The authorized implementation, evidence, validation, documentation, and lifecycle work is explicitly tracked below; no missing canonical list was invented.
- Beads was not requested or used; its availability was not checked. Tracking is plan-only.

## Acceptance Contract

**Implementation acceptance: complete** on the supplied local native and exact-program DAP evidence recorded below, including final uninstrumented post-archival candidate probes and the focused fork-reset cleanup regression. This does not claim other interpreter/platform coverage, callback-entry execution attestation, publication, or CI readiness. Those remaining limits and lifecycle work stay explicit.

1. **Observable change:** Selected-frame evaluation and frame-associated mutations run on their suspended application's owning thread, with synchronous response formatting on that thread and no pydevd dependency.
2. **Success criteria:**
   - [x] The unchanged issue program's four DAP expressions produce, in order, `True`, `application-thread`, `application-context`, and `(1,)`.
   - [x] Main-thread and worker-thread stops both satisfy application-thread and application-context observations.
   - [x] Selecting an older frame uses that frame's namespace while executing on its owning thread; it does not reconstruct historical context.
   - [x] Synchronous result `__repr__` observes the same owning application thread/context.
   - [x] `setExpression` and frame-associated `setVariable` use the shared suspended-work scheduler and preserve existing mutation/writeback behavior.
   - [x] Per-thread work is FIFO, early notifications do not lose work, and logical request completion occurs at most once.
   - [x] Invalid/unavailable/stale frames are rejected without fallback; resume, step, disconnect, stop retirement, and session replacement do not execute queued stale work or respond through a replacement session's channel.
   - [x] Running work retains its frame until actual completion; queued cancellation is not represented as interruption of running application code.
   - [x] Evaluation emits no accidental stopped/continued events, and goto retains its existing stopped event.
   - [x] Hidden unblock timers start only for running evaluations; completion/retirement cleanup and timeout effects remain owned by the originating work/stop/session. Old timers cannot alter a new stop, and concurrent evaluations remain safe.
   - [x] Native regressions cover both monitoring and settrace, including deterministic scheduling/lifecycle cases. Supplied local execution is Windows AMD64 CPython 3.14.6 only; no other interpreter/platform combination is claimed tested.
3. **Regression guard:**
   - [x] Ordinary watches, REPL behavior, local updates, comprehensions, and clipboard evaluation remain compatible.
   - [x] Existing namespace selection and locals writeback remain intact.
   - [x] Frame-less evaluation and debugger-owned top-level-await helper/event-loop execution remain unchanged; the helper boundary is documented.
   - [x] Goto, tracing, evaluation, and disconnect behavior pass the smallest related native suites; repository lint passes.
   - [x] Python >=3.9 compatibility remains a preserved implementation constraint, and applicable engine parity is covered locally on CPython 3.14.6; other versions/platforms remain untested locally and downstream CI is pending.
4. **Scope boundary:** No historical-context reconstruction, arbitrary code interruption, change to frame-less evaluation or the top-level-await helper's event-loop ownership, pydevd dependency, main-checkout work, merge, or release.

## Strategy

The following phases materialize the caller-authorized strategy, not new discovery. Specific symbols recorded in the investigation log are insertion-point/analogy candidates to verify during implementation, not instructions to edit a presumed location.

### Phase 1 — Native characterization and regression contract

Reuse the supplied unchanged-program failures as pre-change evidence. Add native DAP characterization/regression coverage and deterministic suspended-work scheduling/lifecycle tests for the acceptance contract. Keep configured backend selection distinct from observed live callback execution.

**Exit:** Native tests express the selected-frame, formatting, mutation, FIFO, cancellation, timeout, and event contracts, with retained results and explicit coverage limits.

### Phase 2 — Shared suspended-thread execution

Replace the single callback slot with per-thread queued suspended work. Associate each item with the selected frame, owning thread, stop identity, and original channel. Defer DAP responses, execute outside debugger state locks with engine tracing suppression restored afterward, and materialize synchronous response formatting on the application thread.

Use the shared scheduler for selected-frame evaluation, frame-associated mutations, and goto. Preserve existing namespace/writeback semantics and goto's stopped event; evaluation adds no stopped/continued events. Leave frame-less evaluation and debugger-owned top-level-await execution unchanged.

**Exit:** The shared backend-neutral scheduler and its consumers meet the observable acceptance contract without pydevd.

### Phase 3 — Lifecycle and timeout ownership

Reject unavailable/stale context rather than falling back. Cancel queued work on stop/session retirement; retain the frame of running work until actual completion. Handle early notifications, resume/step/disconnect/session replacement, FIFO, and at-most-once logical completion without treating cancellation as application-code interruption.

Preserve `DEBUGPY_UNBLOCK_THREADS_TIMEOUT` behavior while starting owned hidden timers only for running evaluations. Bind timeout effects and cleanup to the originating work/stop/session, including concurrent evaluations and protection against retired timers affecting a fresh stop.

**Exit:** Deterministic lifecycle/scheduling tests establish the ownership invariants; required runtime-state/concurrency evidence is retained.

### Phase 4 — Evidence, native validation, and documentation

Verify all four issue outputs and synchronous formatting on main/worker stops, plus the older-frame and mutation cases. Retain passing evidence and verify final behavior without investigative instrumentation. Run the smallest related evaluation/tracing/goto/disconnect suites and repository lint.

Record actual interpreter versions, platform, applicable backends, results, unsupported combinations, and remaining limits. Assess documentation/lessons and applicable attribution/version/lock obligations. The supplied completed Source ReviewService review and focused warning disposition are recorded below; no new review owner is introduced.

**Exit:** Required evidence and native checks pass or have explicit unresolved blockers; documentation assessment and any selected review are recorded truthfully.

### Phase 5 — Entrusted PR preparation and monitoring

After implementation readiness is demonstrated, send a bounded planner update recording readiness. The trusted host/source PR-preparation owner performs final plan archival through the existing PR-preparation procedure; the planner does not move, delete, or copy this plan. Record the resulting archived `PLAN_PATH` and use it for subsequent updates.

The trusted host has completed archival to `.github\plans\archived\FIX_195_SELECTED_FRAME_EVALUATION_PLAN.md`, with no active duplicate, and completed final uninstrumented exact issue-program DAP probes for both observed engines. The final focused fork-reset cleanup regression and repository hygiene checks also pass. This is the final pre-publication bounded plan edit; commit/push/PR creation and Watcher startup remain host-owned and pending. The plan does not need to predict or name its own future publication commit.

The original engineering/publication owner commits, pushes, and opens the PR within the entrusted scope. Complete plan archival before handing the PR to the source PR Watcher and its UI. Address CI failures and review feedback through the existing owners until ready to merge; record actual closeout and creation-owned cleanup. Do not merge or release.

**Exit:** The PR is ready for human merge, with CI/review disposition and cleanup recorded, and remains unmerged by the agent.

## Work items

Statuses reflect caller-supplied results, not planner execution. W01–W02 retain their historical `recorded` status; W03–W13 are complete, W14 is ready for PR preparation, W15 is complete, and W16–W18 remain pending. Implementation acceptance and final candidate verification are complete; publication, monitoring, and CI/merge readiness are not.

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W01 | Supplied feature characterization and insertion/analogy checkpoint | recorded | Original investigator; planner records | Baseline, two failure receipts, source hash, structural observations, and live-backend-attestation limit retained below; no RCA verdict invented. |
| W02 | Native environment recovery checkpoint | recorded | Original engineering owner; planner records | Supplied uv/PEP 723 environment receipt and hash retained; recovery is not reported as passing feature validation. |
| W03 | Native DAP and deterministic scheduling/lifecycle regressions | complete | Implementer | Tests encode the acceptance contract across applicable engines, main/worker stops, older frames, formatting, mutations, FIFO/early notification, stale context, lifecycle races, and timeout ownership; supplied native receipts pass. |
| W04 | Backend-neutral queued suspended-work infrastructure | complete | Implementer | Per-thread FIFO work is bound to frame/thread/stop/original channel and actual suspension generation, executed outside state locks with tracing suppression restored and at-most-once logical completion. |
| W05 | Selected-frame evaluation and synchronous formatting | complete | Implementer | All four issue outputs and result `__repr__` observe the application thread/context; namespace/writeback and out-of-scope boundaries are preserved. |
| W06 | Frame-associated mutation consumers | complete | Implementer | `setExpression` and `setVariable` share the scheduler and retain existing mutation semantics. |
| W07 | Goto migration and event compatibility | complete | Implementer | Goto reuses the scheduler and begins a fresh stop only after completion is claimed; returned new-stop frames support immediate evaluation. Existing stopped-event behavior is retained; evaluation adds no stopped/continued events. |
| W08 | Stop/session retirement and request races | complete | Implementer | Queued stale work and retired results fail explicitly; running frames remain valid until actual completion. Suspension-generation ownership and waiter frame refresh prevent replacement-session acceptance of old work; execution guards include evaluation-unblocked threads. Running-registration retirement tolerates inherited-work removal by `reset_for_fork`, with a focused real dispatcher/reset lifecycle regression. |
| W09 | Unblock-timeout ownership and concurrent evaluation safety | complete | Implementer | Only running evaluations own hidden timers; tracing-suppressed bootstrap, origin-scoped checks, cancel/join outside debugger locks, independent concurrent flags, and protection of currently evaluating owners are recorded and tested. |
| W10 | Behavioral evidence verification | complete | Engineering owner | Passing issue, formatting, mutation, and lifecycle evidence retained with backend-observation limits explicit. Final uninstrumented post-archival exact-program probes pass all four outputs under separately observed monitoring/settrace engines, with owned cleanup verified; this is not callback-entry instrumentation. |
| W11 | Native related suites and repository lint | complete | Engineering owner | Related native selections and final fork-work-retirement selection pass; the latter reports 20 passed and 12 platform-dependent skips. Final repository Ruff plus unstaged/staged `git diff --check` pass. Exact local results, hashes, skip meanings, and untested-platform limits are recorded below. |
| W12 | Any selected source review | complete | Engineering owner / existing source review owner | Full Source ReviewService review found no actionable defects. Focused double-completion warning is REFUTED by the supplied code-ordering disposition and native/DAP tests; review limits are retained below. |
| W13 | Documentation/lessons and applicable policy assessment | complete | Engineering owner | `docs\evaluation.md` updated for context, formatting, queues/cancellation, await-helper boundary, and scoped/concurrent timers. No separate unrelated LESSONS entry needed; supplied Git/Versioneer, dependency/lock, and fork-manifest applicability assessment recorded. |
| W14 | Ready-for-PR-preparation checkpoint | ready for PR preparation | Engineering owner supplies facts; planner updates | Implementation acceptance, evidence, validation, review dispositions, documentation, and remaining limits are recorded. Archival and post-archival final candidate verification are complete; publication/CI completion is not implied. |
| W15 | Trusted PR-preparation archival | complete | Trusted host / source PR-preparation owner | Trusted parent staged only the untracked active plan and used `git mv` to `.github\plans\archived\FIX_195_SELECTED_FRAME_EVALUATION_PLAN.md`; original active file absent, archived file present, scoped Git status only the archived addition. Future updates use this archived path without an active duplicate. Planner performs bounded content/status edits only. |
| W16 | Commit, push, and PR creation | pending | Original engineering/publication owner | Authorized changes committed and successfully pushed; actual PR URL and publication receipts recorded; no merge or release. |
| W17 | CI and review-feedback repairs through source PR Watcher | pending | Original engineering owner / existing repair and Watcher owners | Actual CI failures and review feedback handled, fixes validated and pushed as needed, and source PR Watcher/UI state retained without a competing monitor. |
| W18 | Ready-to-merge handoff and owned cleanup | pending | Original engineering owner / source PR Watcher | Actual CI/review readiness and remaining limits recorded; creation-owned resources cleaned up/joined; final handoff leaves the PR unmerged. |

## Investigation log

### Supplied evidence — recorded 2026-11-11

These are caller-supplied facts, not new planner execution. Exact command arguments were not supplied and have not been reconstructed. Receipt paths below are relative to the private artifacts root.

| Activity | Reported observation | Evidence / limits |
| --- | --- | --- |
| Source issue retrieval with `gh` | Issue #195 and all comments fetched; comments and issue artifact list empty; no issue images. | Supplied handoff; no separate snapshot path supplied. |
| Baseline | Clean pre-materialization revision `820fdf5372ccdcee718183f94b7dbb541654972a`; no behavioral product code edited yet. | Supplied handoff. This does not claim the workspace stays clean after this plan is created. |
| `debugpy_scenario`, monitoring configuration | Unchanged issue program in a real launch/DAP session on Windows AMD64 CPython 3.14.6 failed the first expected check: `threading.get_ident() == expected_ident` returned `False`, expected `True`. | `investigation/before-monitoring/run.json`; fail-fast occurred before live backend attestation. Creation-owned cleanup reported verified. |
| `debugpy_scenario`, settrace configuration | Same unchanged issue program/platform/interpreter and same first-check failure. | `investigation/before-settrace/run.json`; fail-fast occurred before live backend attestation. Creation-owned cleanup reported verified. |
| Issue-program identity | Supplied source SHA256: `6cfd0b4ed0682e151c720031844c135a96615c90379c41f18cb5685891c37e24`. | Identifies the unchanged program used by both supplied failure runs; later issue checks were not reached in those runs. |
| Native environment recovery | Chosen harness initially failed because `pytest_timeout` was missing; environment subsequently recovered using uv/PEP 723, with a verified receipt reported by the caller. | `bootstrap/native-environment/environment.json`; SHA256 `aa74401dd01f7ff1b7d6d6efdebb69a66f68c48ffa2275adb443958e32c94305`. This is environment evidence, not a feature pass. |

### Supplied structural observations — insertion/analogy context

- `_inspection.evaluate_request` invokes frame evaluation directly on the message-handler thread.
- `eval.Result` and `eval.Value` lazily format values during serialization.
- `StackFrame.evaluate` already owns namespace selection and locals writeback.
- `Thread.pending_callback` and `Tracer._suspend_this_thread` provide an analogous goto callback path outside `_cvar`; the single slot can overwrite and is checked only after waiting.
- The existing stop coordinator provides stop tokens and original channels.

These observations identify candidate integration points to verify during implementation. They are **not independent concurrency proof** or instructions to edit an assumed file/function. This enhancement uses the feature-specific insertion/analogy gate; no `RCA_GATE`, `RCA_ADVERSARY`, or verified bug root-cause verdict is claimed.

### Planner materialization — 2026-11-11

- Bound the exact supplied target and private artifacts roots; the returned roots matched them. Read the freshly captured root policy and installed planner/plan conventions.
- The bootstrap policy is `native-sessions/aa90bd4c0e3047e0b3896597a50827b9/root-policy.txt`. Toolset identity was recorded at `planner/materialization-toolset-identity.json`. Host-loaded agent/skill content remains unverified; bootstrap/identity is not debugger execution or backend callback evidence.
- The target plan and target plans README did not exist when read. Created this active plan from the supplied human authority, using the installed pack README.
- No source research, child agents, product edits, tests, Git, PR publication, or monitoring performed by the planner.

### Supplied implementation and acceptance checkpoint — 2026-11-11

The following implementation, validation, and review facts are supplied by the caller. The planner records them without source research, receipt re-execution, or an independent RCA verdict. Receipt paths are relative to the private artifacts root above.

#### Delivered implementation

- Implemented Tracer-owned per-thread FIFO suspended work, binding the original channel, selected frame, stop token, and actual suspended-thread generation. Queued work is checked before waiting and executes outside `_cvar`, with engine tracing suppression restored.
- Selected-frame evaluation, `setExpression`, frame-associated `setVariable`, and goto share scheduling and response materialization on the application thread. Frame-less evaluation and debugger-owned top-level-await behavior remain unchanged.
- Queued work and retired results fail explicitly on resume/step/disconnect/frame/session retirement. Running callbacks retain their frame until actual completion; cancellation does not interrupt arbitrary application code.
- A focused native replacement-frame test exposed that a new session could accept a still-running old suspension. Added suspension-generation ownership; waiters refresh obsolete frame handles when generations change. Goto begins a fresh stop only after completion is claimed. Execution-control suspended checks include evaluation-unblocked threads.
- Hidden `RealThread` timers suppress tracing during bootstrap, start only for running evaluations, validate original work/stop/channel before unblocking, and cancel/join outside debugger locks at completion. Concurrent evaluations own independent unblocking flags and do not unblock currently evaluating owners.

#### Native and DAP evidence

| Activity | Reported result | Receipt / limits |
| --- | --- | --- |
| Initial failing-before native characterization | Eight launch/current-older/main-worker/monitoring-settrace context cases failed before product changes: wrong thread identity, missing `threading.local` / `ContextVar`, wrong-thread SQLite `ProgrammingError`, and wrong `repr` context. | `investigation\native-before\tests.json`. |
| Later failing-before generation regression | Native replacement-frame test exposed replacement-session acceptance of a still-running old suspension before the generation correction. | `investigation\replacement-frame-before\tests.json`. |
| Initial native DAP proof | 15 passed. | `validation\initial-dap\tests.json`. |
| Related native selection | 134 passed, 13 skipped, no failures/errors; included evaluation, stop state, tracing callbacks, fork reset, goto, and disconnect. | `validation\related-native\tests.json`. |
| Final generation selection — default outer configuration | 117 passed, 1 skipped on Windows AMD64 CPython 3.14.6. | `validation\generation-default\tests.json`; SHA256 `f2e514f7c997fa5dc1268962a788b6899cb89c654fc576ba9a23e6b973751426`. |
| Final generation selection — forced-settrace outer configuration | 117 passed, 1 skipped on the same platform/interpreter. | `validation\generation-settrace\tests.json`; SHA256 `28f667573c9d1985d089393b17b9ab2ae89dbb29f120f510461d4c8e78038e92`. |
| Latest final execution-guard proof | All 89 cases passed from `test_step_target_lifetime.py`, `test_tracer_stop_state.py`, and `test_set_next_statement`. Goto immediately evaluates with the returned new-stop frame; both backend variants pass. | `validation\execution-guard\tests.json`; SHA256 `6f184755af913636b52f4dfd429db34c071f29fcfeb58cc3a65f0ded871b02f9`. |
| Exact unchanged issue-program DAP probes | All four required outputs passed under separately observed live monitoring and settrace engine identities. | `validation\issue-monitoring\run.json` and `validation\issue-settrace\run.json`. Tools attest debugger/backend observation, not callback-entry execution. Post-archival final candidate reruns are recorded in the later checkpoint below. |
| Repository hygiene | Repository-wide Ruff check and `git diff --check` pass. Changed Python ranges formatted with repository Ruff, without unrelated whole-file churn. | Supplied results; exact commands or separate receipts were not supplied and are not reconstructed. |

- The final generation selections cover `tests\debugpy\test_evaluate.py`, `tests\tests\test_tracer_stop_state.py`, `tests\tests\test_tracing_callbacks.py`, `tests\debugpy\test_step.py::test_set_next_statement`, and `tests\debugpy\test_disconnect.py`. New DAP fixtures explicitly exercise monitoring/settrace and launch/CLI attach.
- The single skip in each final generation run is the existing NumPy `resize(refcheck=True)` baseline limitation; it is **not a refcount proof**.
- Deterministic/native coverage includes early FIFO, at-most-once completion, no extra events, stale queue/frame/session, running-frame retention, old timers versus a new stop, and concurrent timer lifetimes.
- No other interpreter/platform is claimed locally tested. Downstream CI remains pending; completed post-archival candidate verification is recorded below.

#### Source review and dispositions

- Full Source ReviewService review `review\initial.json` found no actionable defects.
- Focused review `review\generation.json` raised one unverified warning claiming successful goto completes twice. **Disposition: REFUTED.** The supplied code-ordering assessment states that `_run_suspended_thread_work` validates and removes the running record **before** invoking `_finish_thread_work`; finish is called once, with no later validity/completion check after goto's new stop. The native completion-count test and real DAP goto-then-evaluate tests pass.
- The informational finding supports the root execution-context correction; it does not change the feature-gate classification or supply an RCA gate/adversary verdict.
- Reviewer-owned failed harness attempts are not the validation authority. The source-bound native receipts above are the supplied validation authority.

#### Documentation, policy assessment, and remaining publication state

- `docs\evaluation.md` documents owning-thread/current-context behavior and formatting, queues/cancellation, the preserved await-helper boundary, and scoped/concurrent timers. No separate unrelated `LESSONS` entry is needed.
- No dependency manifest changed. The supplied target assessment is Git/Versioneer package versioning with no applicable project locks or `fork-manifest`; no arbitrary release/version metadata was introduced.
- Issue artifact #1 preserves a concise plan/acceptance contract and an early evidence checkpoint. Revise that artifact after publication rather than creating a duplicate. At initial retrieval, no original issue comments/artifacts/images existed.
- No known implementation blocker remains. Plan archival and final candidate DAP verification are complete as recorded below; commit, push, PR creation, downstream CI, and source Watcher readiness remain pending.
- The archived plan at `.github\plans\archived\FIX_195_SELECTED_FRAME_EVALUATION_PLAN.md` is now the sole source of truth. This final pre-publication bounded edit does not recreate an active copy or operate Git, tests, publication, or monitoring.

### Supplied final pre-publication checkpoint — 2026-11-11

These are caller-supplied completed host operations and validation results, not planner execution. The same explicit target, private artifacts root, and issue repository remain selected.

- **Archival complete — W15:** The trusted parent staged only the untracked active plan and used `git mv` to `.github\plans\archived\FIX_195_SELECTED_FRAME_EVALUATION_PLAN.md`. It verified the original active file absent, the archived file present, and scoped Git status containing only that archived addition. No monitor has started.
- **Final candidate DAP verification:** Uninstrumented exact-issue-program probes after archival passed all four issue outputs for separately observed monitoring and settrace engines. Both receipts report debugger execution/backend observation and owned cleanup verified; this is not callback-entry instrumentation.

| Final evidence | Reported result | Receipt / SHA256 |
| --- | --- | --- |
| Post-archival monitoring candidate probe | All four issue outputs passed; debugger/backend observation and owned cleanup verified. | `validation\candidate-monitoring\run.json`; `f1b68aa7f923ef639913f7e568bd36acc1ca202af3754f5ebf7b9430d1093699`. |
| Post-archival settrace candidate probe | All four issue outputs passed; debugger/backend observation and owned cleanup verified. | `validation\candidate-settrace\run.json`; `f3a3508a1a4687849b86b3c49b88e4acd39533474bccaf9b8603568e7fd319bf`. |
| Focused dispatcher/reset lifecycle and existing `test_fork_reset.py` selection | 20 passed, 12 platform-dependent skips. This establishes reset ownership on Windows, not an actual Windows fork. | `validation\fork-work-retirement\tests.json`; `d750d429c5b5ae7d10ea4f3e176b75ba49f2d19424fdc9d9dba22e988a538e1f`. |

- **Tightly coupled cleanup guard:** Retiring a running registration uses `pop` rather than `del` because `reset_for_fork` deliberately discards inherited work. A focused real dispatcher/reset lifecycle regression was added and is included in the passing native selection above.
- **Final hygiene:** Repository Ruff, unstaged `git diff --check`, and staged `git diff --check` all passed after the candidate probes.
- **Handoff / limits:** No known implementation blockers. W16–W18, actual publication, CI/PR/merge readiness, and source Watcher startup remain pending and host-owned. No merge or release is authorized. This pre-publication plan does not require its own future publication commit to be named.

### Results still to record

- Actual commit/push/PR receipts and PR URL, and revision of existing issue artifact #1 after publication. These are subsequent publication records, not a requirement to name this plan's future commit before publication.
- Downstream CI/review disposition, source PR Watcher/UI readiness, ready-to-merge handoff, and creation-owned cleanup. Merge remains forbidden.

## Decisions

| Date | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-11 | Materialize the supplied enhancement strategy; do not discover or perform new RCA. | Explicit human-authorized `MATERIALIZE` request and supplied feature gate. |
| 2026-11-11 | Use shared per-thread queued suspended work for evaluation, frame-associated mutations, and goto. | Issue-authorized strategy avoids a single overwritable callback slot and keeps infrastructure backend-neutral without pydevd. |
| 2026-11-11 | Bind work to selected frame/thread/stop/original channel and defer responses, including owner-thread synchronous formatting. | Required application-thread/context behavior and protection against stale context and session races. |
| 2026-11-11 | Preserve namespace/writeback and the top-level-await helper boundary. | Explicit compatibility and scope constraints; no historical-context reconstruction. |
| 2026-11-11 | Cancel queued retired work, retain running frames to actual completion, and isolate running-evaluation timeout ownership. | Caller-authorized lifecycle semantics; cancellation must not imply arbitrary application-code interruption. |
| 2026-11-11 | Record configured monitoring/settrace failures without claiming live callback attestation or later-expression results. | Both supplied runs failed fast at the first check before that attestation. |
| 2026-11-11 | Keep publication/monitoring with existing source owners and stop at ready for merge. | Original end-to-end delegation authorizes those operations, but explicitly forbids merge and release; planner remains editorial only. |
| 2026-11-11 | Record actual suspension-generation ownership and waiter frame refresh as delivered. | Supplied replacement-frame failing-before regression and passing generation/guard selections establish the implementation checkpoint; this is not a new planner strategy or RCA verdict. |
| 2026-11-11 | Refute the focused successful-goto double-completion warning. | Caller supplied validate/remove-before-finish ordering, no later completion check after the fresh stop, and passing completion-count plus DAP goto-then-evaluate tests. |
| 2026-11-11 | Mark W03–W13 and implementation acceptance complete; W14 ready for PR preparation. | Supplied native/DAP proofs, source review dispositions, documentation, and hygiene results; no known implementation follow-up remains. Local platform/backend attestation limits remain explicit. |
| 2026-11-11 | At the earlier readiness checkpoint, leave W15–W18 pending for the trusted host. | Historical handoff to stage/archive, verify, publish, and start the source PR Watcher; archival and candidate verification are now completed in the later checkpoint, while W16–W18 remain pending. |
| 2026-11-11 | Revise issue artifact #1 after publication rather than duplicate it. | Existing artifact retains the concise acceptance contract and early checkpoint; original issue retrieval had no prior comments/artifacts/images. |
| 2026-11-11 | Mark W15 archival complete and use only the archived plan path. | Trusted parent reported the scoped stage/`git mv`, original active file absent, archived file present, and scoped status containing only the archived addition. No active copy is recreated. |
| 2026-11-11 | Record final uninstrumented candidate DAP passes and tightly coupled fork-reset cleanup proof. | Supplied post-archival monitoring/settrace receipts, focused dispatcher/reset result of 20 passed / 12 platform-dependent skips, and final Ruff plus staged/unstaged whitespace checks. Backend observation is not callback-entry instrumentation, and Windows reset coverage is not an actual fork. |
| 2026-11-11 | Keep W16–W18 pending after this final pre-publication bounded edit. | Commit/push/PR and Watcher remain host-owned; no monitor has started, no future publication commit is required in advance, and no merge or release is authorized. |

## Risks / unknowns

- Supplied native tests cover notification ordering, completion ownership, frame lifetime, replacement-session generation, and timer isolation. Structural analogy alone was not treated as proof; final uninstrumented post-archival candidate probes now pass for both observed engines.
- Exact-program probes separately observed live engine identities, but tools attest debugger/backend observation rather than callback-entry execution. Neither historical fail-fast run establishes callback entry.
- Local evidence is limited to Windows AMD64 CPython 3.14.6. No other interpreter/platform is claimed tested; downstream CI remains pending and monitoring must not be claimed on unsupported interpreters.
- The existing NumPy `resize(refcheck=True)` skip is not a refcount proof. Earlier related-native skips remain reported as skips, not passes.
- The final fork-work-retirement selection reports 12 platform-dependent skips; its Windows dispatcher/reset lifecycle coverage does not claim an actual Windows fork.
- Older-frame namespace selection must remain distinct from current owning-thread context; historical context is explicitly unavailable/out of scope.
- Running application code may outlive a cancellation request. No cancellation/timeout result may falsely claim that arbitrary application code was stopped.
- Full/focused source review and documentation assessment are recorded, with the single focused warning refuted on supplied ordering and test evidence. Reviewer-owned failed harness attempts are not substituted for native validation.
- Archival and final candidate proof are complete, but actual commit/push/PR receipts, CI/review readiness, and source Watcher readiness remain pending. No monitor has started; implementation acceptance does not imply publication or ready-to-merge status.

## Learnings

- `docs\evaluation.md` now preserves the distinction between selected-frame namespace, current owning-thread/application context, synchronous formatting, and debugger-owned top-level-await helper execution.
- Keep configured backends, observed live engine identities, and callback-entry execution attestation distinct. Keep environment recovery separate from behavioral validation, and insertion/analogy evidence separate from runtime/concurrency proof.
- The supplied replacement-frame regression demonstrated the need to bind actual suspension generations in addition to frame/stop/channel ownership and refresh waiter handles across generations.
- Queue cancellation is not running-code interruption; origin-scoped timers require independent concurrent ownership and cleanup outside debugger locks. Documentation covers these boundaries; no unrelated separate LESSONS entry is needed.
- Running-registration retirement must tolerate inherited-work removal by `reset_for_fork`; the focused real dispatcher/reset lifecycle regression records that ownership boundary without claiming an actual fork on Windows.

## Next steps

1. **Original engineering/publication owner — W16 pending:** Commit, push, and open the entrusted PR using the completed archival and final candidate evidence. Revise existing issue artifact #1 after publication rather than duplicating it. **Exit:** Successful publication and actual PR URL are available; subsequent receipt updates use `.github\plans\archived\FIX_195_SELECTED_FRAME_EVALUATION_PLAN.md` only. No pre-publication self-referential commit requirement, merge, or release.
2. **Original engineering owner / source PR Watcher — W17–W18 pending:** Start the source PR Watcher/UI after publication, monitor and repair downstream CI/review through the existing owners until ready to merge, then hand off with creation-owned cleanup and remaining coverage limits. **Exit:** Actual Watcher and CI/review readiness is evidenced, owned work is joined/cleaned up, and the PR remains unmerged. Do not recreate an active plan.
