# Issue #192: Explicit top-level await in debugger evaluation

**Status:** Implementation complete / archived; feature and previous plan-only closeout published. The user has now entrusted PR preparation/publication and persistent source PR Watcher startup for this issue/session; PR and monitor outcomes remain pending. No implementation or review work is reopened.
**Current phase:** Normal PR preparation/publication and persistent source-owner handoff, beginning with host persistence of this bounded authorization checkpoint. Merge and release remain unrequested; this new plan-only change is not yet claimed committed or pushed.
**Checkpoint date:** 2026-11-11 UTC (2026-11-10 in the caller's -08:00 timezone).
**Plan owner / sole writer:** `_DebugpyPlanner`.
**Execution owner:** Existing owning `DebugpyCode` session.

## Context

- **Source issue:** [microsoft/debugpy2#192](https://github.com/microsoft/debugpy2/issues/192).
- **Kind:** Feature, not an asserted source bug with a verified RCA receipt.
- **Goal:** Support explicit top-level await in selected-frame expressions and REPL statements, returning completed values and useful errors while preserving namespaces, write-back, normal evaluation, and debugger lifecycles.
- **User-visible deliverable:** An explicit awaited expression produces its completed value; an awaited REPL statement can update the selected namespace for subsequent evaluation.
- **Authority:** `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: approved_handoff`.
- **Authority reference:** Current owning DebugpyCode session kickoff for feature https://github.com/microsoft/debugpy2/issues/192 and parent tool-owner handback explicitly authorizing this ONE corrected-input MATERIALIZE after actual retained failed args proved target_python was omitted.
- The supplied `HANDOFF_CONTEXT` defines the approved decisions and prior evidence. This plan materializes that authority; no discovery, new RCA, or strategy selection was performed by the planner.
- **Current continuation authority:** The user directed, **“follow as the agent said. create PR and start pr monitor.”** Parent `23f36cb1-a056-4ffe-b1fd-5d21768c4cc6` explicitly forwarded that instruction and withdrew the old commit/push-only/no-PR restriction for **this issue/session**. Historical no-PR checkpoints below remain accurate history, not current prohibitions. PR publication and persistent source PR Watcher startup are entrusted; merge and release are not.
- **Issue snapshot supplied by owner:** OPEN enhancement; author `heejaechang`; zero comments; successful empty artifacts list; no images. No remote issue change is authorized by this snapshot.
- **Worktree:** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-192-support-top-level-await-in-debugger-eval-b1b330`.
- **Branch supplied by owner:** `heejaechang-top-level-await`.
- **Base HEAD:** `7b947c3066d527faafabb07cc4834b335b9009a1`; also observed by the corrected binding.
- **Published feature commit:** `1177d02da67c42a2a2e6c6f0264a6f54cd08e0ce`; upstream `origin/heejaechang-top-level-await`.
- **Final pre-continuation HEAD:** `9dfa182a696d2231952623db7af3450cf7d40673`, containing feature `1177d02` plus the sole archived-plan closeout `9dfa182`. Actual owner evidence `closeout-final.json` records remote HEAD = local HEAD = `9dfa182`, `0/0`, clean status, unchanged tested feature payload, and active-plan absent / archived-plan present. The future SHA of this new authorization checkpoint is unknown and is not required in the plan.
- **Canonical continuation PLAN_PATH:** `.github/plans/archived/FIX_192_TOP_LEVEL_AWAIT_PLAN.md`. The trusted host archived the existing plan; its old active path is absent, with no duplicate active plan. Historical paths below remain evidence, not current continuation targets.
- **Owning app session:** `98e54126-c52d-4218-92e5-3f774f2fbff9`.
- **Owning CLI session:** `58f0de0d-6db0-4ac7-a405-ad021aa0ff95`.
- **Private evidence root:** `C:\Users\hechang\.copilot\session-state\58f0de0d-6db0-4ac7-a405-ad021aa0ff95\files`.
- At the original materialization handoff there were no target product-code changes. The owner reported no existing `*192*` plan; materialization also observed the requested plan path absent before creation.
- **Latest owner-supplied checkpoint:** Implementation, native final 42/42 validation, selected full source review, feature publication, and previous archived-plan closeout are complete. Product/docs/tests are unchanged since the recorded checks. Exact-commit `9dfa182` native wheel verification also passed as recorded below. This continuation is PR preparation/publication and persistent source-owner handoff, not another bug investigation.
- **Current issue state supplied by owner:** Issue #192 remains OPEN. Existing implementation/acceptance issue artifact #1 has already been updated to completed implementation/acceptance; do not create another plan/document artifact here.

### Scope and non-goals

In scope: issue #192 only in this isolated worktree; the completed shared evaluation, selected-frame and established no-frame `__main__` feature, retained native unit/DAP proof and documentation, validated branch publication, and the newly user-directed normal PR preparation/publication plus persistent source PR Watcher startup and parent handoff. Use branch `heejaechang-top-level-await` and base `main`.

Out of scope: issue closure, merge, release, a separate SDK/private dispatcher lifecycle or coordinator, a parallel MCP monitor, shared-plugin changes, #110 cleanup, #191 autoReload, unrelated namespace redesign, recursively driving the paused application's loop, universal support for arbitrary custom loop-bound objects, and general cancellation of arbitrary Python evaluation.

## Constraints & policies

- `_DebugpyPlanner` alone writes this plan. Product implementation, test execution, Git, and remote effects remain with the entrusted execution owner, not the planner.
- Reuse this exact archived plan at the canonical continuation path above for bounded updates. Do not recreate the old active copy or create a second plan, discovery stage, publication controller, or issue lifecycle.
- Target `.github/plans/README.md` was absent. The installed pack's `.github/plans/README.md` was read as the fallback convention; no target instruction or agent definition was replaced.
- Preserve selected namespaces, nested-scope lookup, supported write-back, existing adapter error/output handling, evaluation timeout/unblocking/re-suspension semantics, and debugger stop/continue behavior.
- Use the target's native regression harness and retained isolated test environment. Keep automation dependencies separate from the selected debugger interpreter; preserve the original environment.
- Supplied requirements: packaging supports Python >=3.9; tox declares 3.9-3.15. Monitoring applies on 3.12+; settrace applies on older versions and when forced. A declared or configured backend is not live-engine execution evidence.
- Retain actual failures, passes, cleanup evidence, interpreter/platform identity, and remaining coverage limits. Verify behavior again without investigative instrumentation. Runtime ordering, tracing, concurrency, and affinity claims need direct runtime proof.
- Keep private debugpy2 source and evidence private. A comparison or feature pass does not authorize public issue closure.
- Preserve creation-owned process/task/session/worktree cleanup. Join actual owned work; do not infer cleanup from a count, cancellation, or a request returning.
- Git closeout is authorized for the current branch after validation. The parent clarified that the requirement is the exact two commit trailers below, not an installed capture operation or a separate installed-0.2.39 capture schema. Retain actual native Git commands/results, exact committed source identity, and upstream/remote-HEAD/0-0/clean readbacks; never substitute a failed planner ID or invent a child ID, capture schema, or future result.
  - `Co-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>`
  - `Copilot-Session: 58f0de0d-6db0-4ac7-a405-ad021aa0ff95`
- The trusted host already archived this plan, ran final candidate checks, published the feature, and published the previous plan-only closeout at `9dfa182a696d2231952623db7af3450cf7d40673`. The owner will ordinarily commit this new plan-only authorization checkpoint, perform mandated pull/rebase/push/readbacks with the same exact trailers, then continue with the entrusted PR/monitor work. Its future SHA/push is not claimed or required here. Actual final readbacks belong in native session evidence and the parent handoff, not another recursive implementation-plan commit. The planner must not move/stage/archive anything, operate Git, publish, or start a monitor.
- Keep implementation/review complete and the plan archived, with no active duplicate. Unchanged product/docs/tests reuse the retained passing validation and selected review; do not require repeated passing gates, discovery, new plans, new status schemas, or implementation reopening for this normal PR continuation. After monitor startup, ongoing CI/review/conflict evidence belongs in the source PR Watcher journal, not further implementation-plan commits.
- No shared-pack change or pack version bump is planned for this debugger-only feature. Follow an actually applicable target version policy if one is identified; the handoff does not authorize shared-plugin work.
- Beads was not requested or probed. The markdown plan contains the essential state and is the source of truth.

### Immutable native binding and continuation identity

Every `debugpy_bind_session` request must retain **all four** original fields, including `target_python`; do not change roots, choose defaults, or substitute another checkout/interpreter:

```json
{
  "workspace_root": "C:\\Users\\hechang\\.copilot\\repos\\copilot-worktrees\\debugpy2\\heejaechang-issue-192-support-top-level-await-in-debugger-eval-b1b330",
  "artifacts_root": "C:\\Users\\hechang\\.copilot\\session-state\\58f0de0d-6db0-4ac7-a405-ad021aa0ff95\\files",
  "issue_repository": "microsoft/debugpy2",
  "target_python": "C:\\dd\\pyrx4\\.generated\\debugpy-eng-live\\environments\\target\\Scripts\\python.exe"
}
```

- Historical original and corrected binding receipt: `native-sessions/58d4ce0b69904ea5a48ce4a6f871550b/binding.json`.
- Historical policy: `native-sessions/58d4ce0b69904ea5a48ce4a6f871550b/root-policy.txt`, SHA-256 `fff4bdccf374331bbdae19ce6ed10547ff3e84ef1a966f1446deacf1b5baf5a6`.
- The original materialization passed the exact four-field binding, observed those roots/receipt/policy hash, and read the complete 85-line policy before further operations.
- Historical installed pack: `0.2.39`, root `C:\Users\hechang\.copilot\installed-plugins\_direct\debugpy-eng-0.2.39-plugin-8b84e370`. That suffixed root is not the current pack.
- Current resumed installed pack: `C:\Users\hechang\.copilot\installed-plugins\_direct\debugpy-eng-0.2.39-plugin`. The owner reports a successful fresh-server binding to the exact original four fields, receipt `native-sessions/dcee9ebdeec34671b9c725ce7b1b8715/binding.json`, and complete 85-line `root-policy.txt` read; policy SHA-256 `a6664711197a58461b3d7936d8ececdd8b6d0dcdf452d70a7cc348c875c9d2eb`.
- **Observed by the planner in this continuation:** reasserting all four original fields succeeded with those exact current roots, target interpreter, receipt, and policy hash; the complete fresh 85-line policy was read before other operations. No agent-specific artifacts, alternate checkout, default interpreter, restart, installation, or retarget was used.
- Binding is not debugger execution, backend execution, remote-authenticity proof, or host-loaded prompt attestation.
- The immutable binding also applies to every assertion/reassertion: retain all four fields, never server defaults or task-specific artifacts. No retarget, server restart, or source-tool change is entrusted.

## Acceptance Contract

Checked criteria below are supported by the owner's actual candidate unit/DAP/scenario evidence, not by the pre-feature baseline or standalone strategy experiments. All checked results are limited to **CPython 3.13.12 / Windows AMD64** and the exercised native scope. Backend registration/hook observations and semantic DAP behavior are distinct from instrumented tracing-callback execution: **`backend_execution_verified: false` remains false throughout**. Open boxes retain unexercised portions of the original contract; they do not authorize a new implementation or review workstream.

1. **Observable change**:
   - `await helper(value)` returns `42`.
   - REPL `answer = await helper(value)` stores `42`; subsequent `answer` returns `42`.
   - An awaited REPL expression retains and returns its completed value rather than discarding it.
2. **Success criteria**:
   - [x] Selected-frame awaited expressions resolve local/global names and nested scopes correctly.
   - [x] Awaited statements preserve supported frame-local and module-global write-back.
   - [x] Statements that assign before a later error preserve those partial assignments.
   - [x] Errors before and after suspension propagate through existing error handling exactly once; a runtime `SyntaxError` is not mistaken for an expression-compilation fallback.
   - [x] Persistent no-frame `__main__` expression/statement evaluation remains available, including namespace persistence across requests.
   - [x] Evaluation of self-contained compatible coroutines remains independent of an active application event loop; the paused application's loop is never recursively driven.
   - [x] Incompatible pending foreign Future/Task yields and bound asyncio synchronization/stream operations diagnose unsupported affinity without avoidable deadlock. Proof covers the supplied pending Future/Task/indirect/gather and bound Event/StreamReader cases, not arbitrary custom loop-bound code.
   - [x] Rejected pending application Future/Task awaits do not damage those objects' state or their later application use.
   - [x] Already-completed foreign values/operations that do not need the other loop can complete; the supported boundary is documented without promising arbitrary loop-bound-object compatibility.
   - [x] Awaited evaluation preserves stdout/stderr capture. Awaited output and both existing output-capture modes passed in the selected native scope.
   - [ ] Debugger helper code does not become normal user breakpoint/step activity. Helper/default-executor breakpoint suppression and a normal application breakpoint after resume passed; separate step-specific proof was not supplied.
   - [x] Repeated evaluation joins owned helper threads, closes owned loops, and finalizes owned tasks, async generators, and the default executor as applicable.
3. **Regression guard**:
   - [x] Ordinary expressions, REPL statements, comprehensions, `setVariable`, and `setExpression` retain existing behavior. Coupled native callers also cover three completion scopes and local/global scope updates.
   - [x] A synchronous expression returning a coroutine object is not implicitly awaited, scheduled, or otherwise converted into the explicit-await path.
   - [ ] Thread unblocking/re-suspension, output, and stop/continue behavior remain correct under applicable monitoring and settrace execution. The sync/async thread-unblocking and DAP behavior checks passed with both backend fixture variants, and source scenarios observed both registered backends/hooks; individual callback-execution instrumentation remains unverified/false.
   - [ ] Default-executor/internal-shutdown thread tracing behavior is directly verified rather than inferred from a hidden top-level helper thread. Default-executor breakpoint suppression and repeated shutdown/cleanup passed; separate internal-shutdown tracing proof was not supplied.
   - [ ] Cross-version frame-local behavior is directly verified where exercised, with untested interpreter/platform combinations stated explicitly. Optimized-frame write-back passed on CPython 3.13.12 only; other declared 3.9-3.15 versions, platforms, and free-threaded builds were not exercised.
4. **Scope boundary**:
   - Only explicit top-level await in the entrusted evaluation paths is added. No application-loop re-entry, universal custom loop-affinity support, general arbitrary-evaluation cancellation, or unrelated cleanup is included. Subsequent PR publication and persistent source PR Watcher startup are separately entrusted by the continuation authority above; issue closure, merge, and release remain excluded.

## Strategy

The following completed implementation phases record the original approved handoff, not a new strategy discovered by this planner. The subsequent user-directed PR/monitor continuation is recorded in W11-W12 and Next steps without reopening these phases.

### Phase 1 — Coherent evaluation feature

- Introduce shared async-aware compilation/execution for explicit await while preserving normal synchronous evaluation and coroutine-valued synchronous results.
- Integrate selected-frame expressions/REPL statements and the target's established persistent no-frame `__main__` behavior.
- Preserve expression-first REPL value handling, selected namespaces, supported write-back, and assignments completed before a later error.
- Retain existing adapter error/output handling and the evaluation timer's thread-unblocking/re-suspension integration.
- **Placement hypothesis to verify:** A server evaluation helper plus current frames/inspection callers. This is general implementation direction, not an instruction to edit a particular file/function blindly. Avoid unrelated namespace redesign.

### Phase 2 — Owned asynchronous lifecycle and affinity boundary

- Execute explicit awaited code on an owned real hidden helper thread with a new loop, synchronously joined by the evaluation caller; use native asyncio lifecycle finalization.
- The helper is not the application loop/thread. Preserve the existing timeout/unblocking contract; do not claim general cancellation of arbitrary Python evaluation.
- Diagnose unsupported pending foreign yields and bound operations while preserving application-owned Future/Task state. Permit compatible completed operations that need no work on the foreign loop.
- The caller's Coroutine-adapter/task-factory experiment is a viable bounded implementation reference, not completed product code or a requirement to adopt all experimental machinery. Keep extra machinery limited to proven compatibility and cleanup needs.

### Phase 3 — Native semantic and regression proof

- Add focused native unit and DAP coverage for the Acceptance Contract and the listed regression guards.
- Reuse the retained environment for targeted candidate validation; a dirty candidate is permitted by the supplied validation scope.
- Obtain source scenario proof of both live tracing backends and semantic results. Retain the backend configuration separately from proof that the actual hooks ran.
- Directly verify error ordering, Future/Task preservation, helper/executor thread tracing, namespace write-back, stop/continue, repeated cleanup, and active-loop independence where required by the contract.
- Retain failed/pass/cleanup evidence and repeat relevant behavior without investigative instrumentation.
- Record remaining interpreter/platform limits truthfully. Feature work has no supplied mandatory failing-before test or source-bug RCA gate.

### Phase 4 — Review, documentation, and entrusted closeout

- Complete the selected source-native review and correct accepted findings within issue #192 scope.
- Document explicit-await behavior, compatible completed foreign operations, unsupported affinity, and lifecycle limitations.
- Supply bounded same-plan checkpoints with actual evidence and remaining limits.
- The original closeout completed validated native commit/push of the current branch with the required trailers and actual command/readback evidence, then handed the result to the existing parent. The original no-PR restriction is historical and is now explicitly superseded for PR publication and persistent source PR Watcher startup only; no issue closure, merge, or release is entrusted.

## Work items

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W01 | Materialize the approved plan and corrected binding checkpoint | Complete | `_DebugpyPlanner` | This issue-numbered source-of-truth plan records supplied strategy, acceptance, evidence, scope, and remaining work; exact full-field binding succeeds. |
| W02 | Implement coherent explicit-await evaluation and namespace/write-back behavior | Complete | Owning `DebugpyCode` / entrusted implementer | Selected-frame and persistent no-frame expression/statement behavior meets the corresponding Acceptance Contract without implicit coroutine awaiting or unrelated namespace redesign. |
| W03 | Implement bounded helper lifecycle and affinity protection | Complete | Owning `DebugpyCode` / entrusted implementer | Owned hidden helper/new loop is joined/finalized; unsupported affinity is useful and preserves application objects; existing timer/error/output integration remains intact. |
| W04 | Add focused native unit/DAP feature and regression coverage | Complete | Owning `DebugpyCode` / entrusted implementer | Coverage exercises explicit-await values, namespace/write-back, partial errors/runtime SyntaxError, affinity, output, lifecycle, and synchronous regressions using the target harness. |
| W05 | Execute direct native validation and live-backend scenario proof | Complete for exercised scope; limits retained | Owning `DebugpyCode` | Targeted tests and semantic DAP scenarios retain actual results, live monitoring/settrace evidence, failed/pass/cleanup artifacts, and an uninstrumented confirmation; interpreter/platform limits are stated. |
| W06 | Complete selected source-native review and corrections | Complete for selected seven-file candidate | Owning `DebugpyCode` with selected source review owner | Actual review result is retained; accepted findings are corrected and affected proofs rerun. No review pass is inferred from baseline tests or experiments. |
| W07 | Document supported behavior and limits | Complete | Owning `DebugpyCode` / entrusted implementer | Related documentation matches the Acceptance Contract, explicit-only awaiting, affinity boundary, persistence, and cleanup/timeout limitations. |
| W08 | Record implementation/validation/review checkpoints | Complete through this bounded continuation-authorization checkpoint | Owner supplies facts; `_DebugpyPlanner` records bounded updates | The same archived plan preserves completed work, precise evidence, prior closeout, current PR/monitor authority, and remaining limits without inventing validation or a future checkpoint SHA. No recursive bookkeeping is required. |
| W09 | Validate, commit, and push the entrusted feature branch | Complete for observed feature and previous plan-only closeout | Owning `DebugpyCode` | Final candidate validation passed; native Git commands/results, both required trailers, exact committed source identity, successful feature push `1177d02`, and final previous closeout `9dfa182a696d2231952623db7af3450cf7d40673` retain matching remote/local HEAD, upstream, `0/0`, clean status, and unchanged tested payload. No separate capture schema is required or invented. |
| W10 | Return feature-publication parent handoff | Complete for observed feature-publication checkpoint | Owning `DebugpyCode` | Parent `23f36cb1-a056-4ffe-b1fd-5d21768c4cc6` was sent actual publication, archived plan, acceptance/evidence, review, cleanup, and remaining limits; send status `accepted` proves queue admission, not parent execution. New PR/monitor handoff outcomes remain pending under W12. |
| W11 | Complete normal PR preparation/publication | Pending; newly entrusted | Existing owning host / `DebugpyCode` | Persist this authorization checkpoint with the required trailers and actual pull/rebase/push/readbacks; reuse an actual existing PR if found, otherwise use supported `create_pull_request` for this branch/base `main`. Retain the actual PR number/URL and an issue-linked body with exact coverage/limits. Do not duplicate issue artifact #1 or invent a draft/ready policy. |
| W12 | Start persistent source PR Watcher and hand off actual status | Pending; newly entrusted | Existing owning host, then source PR Watcher | Reuse an actual existing monitor if found; otherwise start the documented standalone source owner for the actual PR with the original context and host async `detach:true`. Verify source process URL/status and persistent ownership, open its exact returned URL in `debugpy-pr-monitor`, and send actual PR/monitor status to the existing parent. Ongoing evidence goes to the watcher journal; merge/release are not authorized. |

W02-W08 completion records the owner's supplied implementation, actual native proof, documentation, selected review, and this meaningful checkpoint. W05's live-backend evidence is **registered-backend/hook observation plus semantic DAP proof**, not verified individual callback execution. W06 had zero actionable findings; no correction or review-driven rerun is invented. The unchecked acceptance portions and matrix limits below remain explicit, not new implementation tasks.

W09-W10 remain complete for their observed closeout/handoff scope. The previous sole plan-only closeout is now observed at `9dfa182`, and existing issue artifact #1 is already updated. The parent's capture clarification still requires real identities/native evidence and the two exact trailers above, not a separate installed-0.2.39 capture schema. W11-W12 are the newly entrusted normal PR/monitor continuation, not reopened implementation/review. PR publication, monitor startup, this new checkpoint's future commit/push, and the new parent handoff remain pending; none is fabricated or made conditional on recursive plan bookkeeping.

## Investigation log

Unless explicitly identified as observed by the planner, entries below are **caller-supplied evidence**. Prior materialization evidence is retained as historical context. Private paths are relative to the private evidence root above, not public attachments. Exact commands were not supplied for every operation; none are reconstructed here.

### Prior source observations and strategy evidence

| Observation | Supplied outcome / relevance | Limit |
| --- | --- | --- |
| Current issue body/comments/artifacts | Read completely; OPEN enhancement, zero comments, empty artifacts list, no images | No remote lifecycle action follows from the read. |
| Current frame evaluation | Ordinary compilation; locals-over-globals merged copy preserves nested-scope lookup; exec syncs fast locals only on successful return | Supplied source observations, not completed feature validation. |
| Inspection / REPL / timer paths | Separate no-frame `__main__` compilation; REPL catches any `SyntaxError`, including runtime errors; existing frame timer unblocks and re-suspends other threads | Must preserve/integrate correctly; feature proof pending. |
| Synthetic frames / internal threads | Synthetic frames have an independent eval path; hidden-thread marker excludes internal threads; `_ThreadReaper` provides RealThread plus bootstrap engine-suppression prior art | Does not prove every helper/executor/shutdown thread will be untraced. |
| Public upstream `pydevd_vars.py`, inspected with `gh` by owner | Allows top-level await compilation; dispatches on compiled `CO_COROUTINE` rather than result type; joined debugger-owned thread/new loop; expression-first REPL value preservation; partial statement write-back in finally | Exact upstream revision was not supplied. Upstream no-frame returns `None`; do not remove the target's established persistent `__main__` behavior to copy that difference. |
| `await_acceptance_probe.log` | Raw cross-loop pending Task await raised mismatch but left `_asyncio_future_blocking` true; later application await failed | Standalone strategy evidence, not product behavior or mandatory feature red-baseline. Retain the failed evidence. |
| `await_acceptance_probe_instrumented.log` | Native diagnostics and manual probe-only state reset retained | Investigative instrumentation/reset is not product acceptance or an application-state repair strategy. |
| `await_affinity_probe_v3.log` | Coroutine-adapter/task-factory experiment passed on selected CPython 3.13.12; preserved pending foreign Future/Task state while rejecting yielded objects, including nested await/create_task/gather, catchable failures, pre-start cancellation; no RuntimeWarnings; owned loops closed; ordinary coroutine results unchanged | Viable source-grounded experiment only. Product integration, bound-operation acceptance, native DAP, cross-version/platform, and live-backend proof remain pending. Preserve earlier failed experiment logs as well. |

### Prepared environment and existing native baseline

- `requirements/startup/requirements.json` — SHA-256 `cd9fb835fbd418f398822f7337d8b9e007e945ec69ce496567d9ce0ac4eb3ea3`; supplied support/backend requirements recorded above.
- Selected target interpreter: `C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe`.
- `identity/target-startup` — import identity PASSED: CPython 3.13.12, Windows AMD64, source from this exact checkout. Import identity is not debugger execution proof.
- `debugpy_test_environment` — PASSED; retained receipt `environment/target/environment.json`, SHA-256 `86e9e952133b94ce1faa510efbdb8aa48a5bd63e3ba90f4c51f0edfe7755f035`.
- `uv`: `C:\Users\hechang\.local\bin\uv.exe`; retained script-lock hash `a83b7727cfdf167f8cd1b1f04d2099e0007fa5c714330652e486581f96765c9e`.
- Prepared test interpreter: `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-56d8217e4416d865\Scripts\python.exe`.
- Original selected interpreter environment remained unchanged; no requirements changed; automation environment is separate.
- Existing native baseline PASSED **4/4**: `test_evaluate`, `test_evaluate_comprehension_sees_locals`, `test_evaluate_thread_locks`, and `test_set_expression`.
- Baseline receipt: `validation/existing-evaluation-monitoring/tests.json`, SHA-256 `1664765ecd8194f9b478b0a22820401a82971f4a11a69bb3b74baa4525869418`.
- Baseline monitoring was configured, with **`backend_execution_verified: false`**. Do not promote this to live monitoring-hook proof or feature proof.
- **At the original materialization checkpoint**, feature tests, native DAP live-hook scenarios, final review, and candidate commit/push had not been run/completed. The later implementation/validation and feature-publication checkpoints below supersede only that pending-work state; they do not relabel baseline evidence. The planner executed no tests or Git commands.

### Binding failure, correction, and toolset identity

- Previous failed planner: `9fb6ac2d-68a3-4428-b533-a08d263acb81`; owner states it ended without plan read/write/create and is not a concurrent writer.
- Failed bind call `call_AerqOdP7iCzBlRpZlSzirFvt`, event `6cb7523d-be17-4dfa-abab-a64c8ca947e1`, at `2026-11-11T02:11:08.496Z`: correct workspace/artifacts/issue repository, but `target_python` was **omitted**.
- Error event `3c5f72d9-3eec-4508-9995-508e19f6c3cd`: `already bound to another session context`. Exact native events retained in `planner-materialize-binding-failure-events.json`.
- Owner's corrected full-field reassertion passed with the original receipt/roots/policy. **Observed during this materialization:** the same exact four-field binding also passed, followed by a complete policy read. No server/source repair or alternate checkout was needed for this correction.
- Owner's first identity attempt, `identity/startup`, failed: `Toolset content changed during identity capture`. Retain the failure; no cause is inferred.
- Owner's one fresh-sibling recapture, `identity/startup-retry`, passed: artifact SHA-256 `58bea584a8f99ef58b708b5a3294f157cdcff5c87d1d4b2dab225f9ce4a3f494`; source fingerprint `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`; installed fingerprint `01d34f94dee8265ae00e5c2ca756fc3475f56970a142219e5fa8c53647040439`; running-MCP receipt `426c732d63ca5fb66eee3684e896b53062eaa6f7e03fd14d3000da922c458e3e`; disk drift matches true.
- **Observed during this materialization:** `identity/issue192-plan-materialization`, artifact SHA-256 `3dac5f676478a4c5fc85c9d32a2382cdb15d592a2b85a0d25704ff93532f9fd6`, outcome `observed`.
  - Source fingerprint remained `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`.
  - Current installed-copy fingerprint was `52e58fa30464a088df4a1b8104fd0950566df6f32214bca15a5611194fd4baf5`; no cause is inferred for its difference from the earlier supplied installed observation.
  - Running-MCP receipt remained `426c732d63ca5fb66eee3684e896b53062eaa6f7e03fd14d3000da922c458e3e`; import-source disk drift matches true.
  - Export report was not supplied; atomic snapshots were not verified; host-loaded agent/skill content remains unknown. Disk hashes do not attest prompt loading.
- **Observed during this materialization:** requested target plan and target plan README were absent; installed `_DebugpyPlanner` definition and fallback plan README were read. Only the requested target plan is created; no product or shared-pack edits are made.

### Implementation, direct coverage, and documentation checkpoint

The following is the owner's supplied completed work, recorded 2026-11-11 UTC:

- Added the shared compiler/executor in `src/debugpy/server/evaluation.py`: `PyCF_ALLOW_TOP_LEVEL_AWAIT`, compiled `CO_COROUTINE` dispatch, compilation-only REPL fallback, Coroutine protocol adapter and owned-loop task factory protecting foreign-Future blocking state, owned hidden `RealThread` with bootstrap tracing suppression, hidden default-executor initializer, `asyncio.run` finalization, and a joined helper.
- Existing-frame namespace merge remains. Frame write-back is in `finally` so partial statement assignments survive later errors. Synthetic frames and no-frame inspection share the evaluator.
- No-frame inspection/completion now obtains active `sys.modules['__main__']`, rather than the module-import-time cached `__main__`, because the current CLI uses a runpy temporary main module. This is tightly coupled to the promised program-global no-frame resolution/persistence; direct DAP source helper/global assignment tests passed. Ordinary ScratchPad `sys` convenience is retained. No unrelated namespace redesign or implicit await of coroutine-valued synchronous expressions was introduced.
- Added **20 focused domain cases** in `tests/tests/test_evaluation.py`, plus DAP acceptance in `tests/debugpy/test_evaluate.py` using the existing `tracing_backend` fixture.
  - Coverage includes completed values, REPL expressions/statements/new names, selected locals/global lookup/comprehensions/module globals, partial optimized-frame write-back, and errors before/after suspension including exact-once runtime `SyntaxError` and BaseExceptions.
  - Coverage includes no-frame namespace persistence and expression-only watch mode, active-loop independence, pending foreign Future/Task/indirect/gather rejection while application objects remain usable, bound Event/StreamReader diagnostics, completed foreign Future success, and ordinary coroutine results unchanged.
  - Coverage includes output, helper/default-executor breakpoint suppression, a regular application breakpoint after resume, repeated task/asyncgen/executor/thread/loop cleanup, and async/sync thread-unblocking variants. These are behavioral assertions, not individual backend-callback instrumentation.
- Added `docs/evaluation.md` and a README feature link: selected/no-frame namespaces, explicit-only await, independent helper loop, incompatible-loop diagnostics and completed-value boundary, output/tracing/finalization, existing selected-frame unblock timeout versus no-frame behavior, and unsupported arbitrary blocking/cancellation.

### Actual candidate native runs and retained corrections

All runs below used the retained environment where stated and actual CPython **3.13.12 / Windows AMD64**. Dirty-candidate validation was permitted. No source-bug red baseline is invented for this feature.

| Retained receipt | Actual result | Evidence / limits |
| --- | --- | --- |
| `validation/await-unit-first/tests.json` | **PASSED 20/20**; `cleanup_verified: true` | SHA-256 `4e5a76b3ebcf62cac8e1013e7bd468e289cb698a4ffbdd354a2dedd637ac6d33`. |
| `validation/await-dap-first/tests.json` | **FAILED: 13 passed / 2 failed** | Only two new fixture assertions failed: `StopInfo` has `frames`, not `frame`. Both backend cases had reached the final post-evaluation application stop after all semantic/lifecycle checks, then the typo failed. Corrected to `application_stop.frames[0]`; the original failures remain retained. No product failure was concealed. |
| `validation/await-dap-corrected/tests.json` | **PASSED 35/35**, 0 failures / 0 errors / 0 skips; `cleanup_verified: true` | SHA-256 `f555067621b4494caee3f4aec3f4030bd41910d22092cf48e661a0d380600e78`. Includes 20 domain cases, monitoring/settrace variants of four new DAP groups and the sync/async thread-lock group, plus existing eval/comprehension/`setExpression`. `backend_execution_verified: false` remains false. |
| `validation/evaluation-callers-settrace/tests.json` | **PASSED 7/7**; `cleanup_verified: true` | SHA-256 `d92d304e411b91f093bc17c103f496c34c063c87e8ed08ce952dfe901ac3564e`. Coupled callers: `setVariable` with correct local/global scope updates, three completion scopes, both existing output-capture modes. Backend configured `settrace`; `backend_execution_verified: false`. |

The corrected coherent run used `environment/target/environment.json`, SHA-256 `86e9e952133b94ce1faa510efbdb8aa48a5bd63e3ba90f4c51f0edfe7755f035`. Fixture selection is not promoted into individual callback instrumentation.

### Source breakpoint scenarios: failure, correction, and observed backends

- Initial `validation/await-scenario-monitoring/run.json` **FAILED** because the caller supplied a label-to-expression map instead of the required expression-to-expected-repr evaluation map. Actual error: `Unexpected evaluation result for completed_result`, `NameError`. The caller corrected the input in fresh output; no product repair was needed. Preserve the initial failure and its cleanup record.
- Corrected source breakpoint scenarios on an active asyncio main passed at the exact selected source:
  - `await helper(value)` returned `42`.
  - Independent helper-loop closed state was `True`.
  - Selected local remained `21`; `application_loop.is_running` remained `True`.
  - stdout was `21` newline `42` newline.
  - Monitoring: `validation/await-scenario-monitoring-corrected/run.json`, SHA-256 `45614ee106a09f96e1baa9f559a3878b0391d11639fd9bdf99a2e52284a9cf02`.
  - Settrace: `validation/await-scenario-settrace/run.json`, SHA-256 `b5f447b09abcd40e19906be1457a14b44b6c944460e8ae43e7d89d83df0aa718`.
- Both successful scenarios report **`debugger_execution_verified: true`**, **`backend_observation_verified: true`**, and **`cleanup_verified: true`**, with **`backend_execution_verified: false` explicitly retained**. They prove semantic DAP behavior and observed registered backend/hook, not instrumented individual tracing-callback invocation.
- No investigative instrumentation is present in the product/scenario acceptance runs.

### Selected source-native review and dispositions

- Actual source request: `debugpy_code_review(include_committed:false, include_uncommitted:true, include_untracked:false, lightweight:false, output:'review\\await-local')`.
- Used `ReviewService.ai_review_local` on the exact staged **seven-file product/docs/tests candidate**, excluding the plan.
- Full review completeness: all required reviewers/synthesis complete; `result_valid: true`, `stale: false`, `error: null`, `approval_eligible: true`; `file_comments` empty.
- **Dispositions:** Zero actionable defects/rule violations. No accepted, disproved, or deferred actionable finding exists; no review-driven product correction or rerun is invented.
- Retained artifacts: `review/await-local`, exact SHA-256 `f2e071d3194120b07eb4c05bae6dd8e325e975e3f6067803e8c83443dcde4866`; overflow copy `C:\Users\hechang\AppData\Local\Temp\1794365042234-copilot-tool-output-c5ae059c68f441748fe35a39a640ddc3.txt`.
- Reviewer's reported private probes are not substituted for owner native DAP proof. The owner confirms the selected review remained full/valid/nonstale with zero actionable findings and `error: null`; no source product changes followed it, only plan archival/checkpoint edits. Final candidate validation is recorded below, not inferred from review. No second review/controller or GitHub review was started; no merge action was requested/performed.

### Hygiene, type checking, and isolated tool recovery

- Target Black/Flake8 were initially absent, with actual module-not-found output. Pyright was initially absent too. The owner used temporary isolated uv environments for existing declared dev tools, including isolated `uv --with pyright`; selected/native-test/automation environments and dependency manifests were not changed.
- Initial `black --check` reported expected formatting differences. Black corrected only changed hunks in existing files and all new Python files before the final semantic native run.
- Flake8 on all **five changed Python files PASSED**. `git diff --check` and cached `--check` **PASSED** as owner-supplied results; the planner did not run Git.
- New shared `evaluation.py` Pyright, using the actual repository config and native-test Python, **PASSED with 0 errors / 0 warnings / 0 informations**. Retained log: `validation/evaluation-pyright.log`.
- At this earlier checkpoint, these retained results did not replace the trusted host's then-pending final candidate checks after plan archival. The actual final passing run is recorded in the later publication checkpoint below; existing Black/Flake8/Pyright gates passed.

### Pre-publication checkpoint closeout state and limits (historical)

The pending archival/Git/handoff state in this subsection is retained as the earlier checkpoint, not current continuation state. The later feature-publication checkpoint below supersedes it without erasing earlier evidence or coverage limits.

- Same owning app `98e54126-c52d-4218-92e5-3f774f2fbff9`, CLI `58f0de0d-6db0-4ac7-a405-ad021aa0ff95`, branch `heejaechang-top-level-await`, and base HEAD `7b947c3066d527faafabb07cc4834b335b9009a1`. No user scope change; no PR creation, issue closure, merge, release, or shared-plugin edits.
- Actual runtime coverage is CPython 3.13.12 / Windows AMD64 only. Other declared 3.9-3.15 interpreters, other platforms, free-threaded builds, attachment/subprocess/VS Code UI/native-binary/release matrix were not exercised.
- Both actual registered-backend observations and DAP behaviors passed. Individual callback-execution instrumentation remains **unverified/false**. Separate step-specific and internal-shutdown tracing proof was not supplied; default-executor breakpoint suppression and cleanup were supplied.
- Arbitrary custom loop-bound code, custom executors/out-of-loop spawned work, recursive application-loop execution, and general cancellation remain outside contract. Documented arbitrary-blocking limits remain.
- **At that pre-publication checkpoint:** product candidate: seven files staged; active plan: untracked, awaiting trusted-host stage/archive. Actual commit/push, committed source identity, final upstream/remote-HEAD/0-0/clean readbacks, and final parent handoff remained **pending**. No future Git result was recorded.
- Existing private issue artifact #1 should be updated, not duplicated, by the owning session for final status; issue remains OPEN.
- **Observed by the planner during that pre-publication bounded update:** exact original four-field binding succeeded with the same roots, receipt, and policy hash; complete returned policy read before subsequent operations. Target plan README remained absent; installed planner/fallback conventions were read.
- Required read-only toolset identity observation: `identity/planner-issue-192-checkpoint`, SHA-256 `c0839b6bd16b55585bc6e62aa54675da98a328d91d7defef0ebf64de926560a2`; source fingerprint `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`; installed fingerprint `30964f8ade5fdb40415e766ca24fe69d2fcfa8b30517fa4cb82b04cc91e56de1`; running-MCP receipt `426c732d63ca5fb66eee3684e896b53062eaa6f7e03fd14d3000da922c458e3e`; import-source disk drift matches true. No export supplied, atomic snapshot unverified, host-loaded agent/skill content unknown; no cause inferred for differing installed-copy observations and no retarget/restart/source-tool change performed.
- Planner scope remains editorial: only this existing plan is updated; no tests, product changes, Git, staging, archival, issue-artifact publication, or child/review-panel invocation.

### Trusted-host archival and final coherent candidate validation — 2026-11-11 UTC

These are already observed facts supplied by the owning host for this bounded plan-only update; the planner did not run the commands, tests, review, archival, or publication.

- The host staged exactly the authorized active plan, then used `git mv` from `.github/plans/FIX_192_TOP_LEVEL_AWAIT_PLAN.md` to `.github/plans/archived/FIX_192_TOP_LEVEL_AWAIT_PLAN.md`. Actual native path readbacks were `active_exists=False` / `archived_exists=True`; no duplicate active plan exists. The archived plan is tracked in the feature commit below. The old path is retained here solely as historical archival evidence.
- Final coherent native validation **after archival PASSED 42/42**, with **0 failed / 0 errors / 0 skips** and **`cleanup_verified: true`**.
  - Receipt: `validation/await-final-candidate/tests.json`, SHA-256 `2889bfa61dd847f1da007150bdba0238b457ef1f73bde01ad6b8846197252d8b`.
  - JUnit SHA-256: `c13812e88a2f51dc2d8c3480045104b0a931eaf12c1f8a6af1aff3282dd3cb3a`.
  - Coverage: 20 domain cases; both backend fixture variants of four new groups and async/sync thread-unblocking; existing evaluation/comprehension/`setExpression`/`setVariable`/scope updates/completions/output.
  - Native tests package snapshot SHA-256: `db7757875ffe41e0813bfd6f7f16f2e1574a5b1c191c35e799ceab37fdbcfc52` (**94 files / 1,458,562 bytes**).
  - The additional earlier **7/7 settrace caller regressions** remain recorded above; no earlier failure, correction, or evidence is removed.
- Actual runtime coverage remains **CPython 3.13.12 / Windows AMD64 only**. Fixture variants do not establish individual tracing-callback execution. Both real source DAP scenarios retain `debugger_execution_verified: true`, `backend_observation_verified: true`, `cleanup_verified: true`, and explicitly **`backend_execution_verified: false`**.
- No active investigative instrumentation remains in product validation. The selected full/valid/nonstale review and passed Black/Flake8/Pyright gates remain as recorded above; no post-review source product change or additional review was introduced.

### Actual feature publication, Git commands/readbacks, and committed source identity — 2026-11-11 UTC

- Feature commit **`1177d02da67c42a2a2e6c6f0264a6f54cd08e0ce`** was actually created:
  - Message: `Support explicit top-level await in debugger evaluation`; body: `Refs #192`.
  - Required trailers: `Co-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>` and `Copilot-Session: 58f0de0d-6db0-4ac7-a405-ad021aa0ff95`.
  - **8 authorized files**, including the archived plan, docs, shared evaluator/callers/tests; **1,143 insertions / 45 deletions**.
  - No amendment or separate native capture schema was used.

| Actual native command / operation supplied by owner | Observed outcome / boundary |
| --- | --- |
| `git pull --rebase` | Current branch up to date; base main `7b947c3066d527faafabb07cc4834b335b9009a1` unchanged. |
| First `git push -u origin heejaechang-top-level-await` | **SUCCEEDED**, creating the owned branch. Exact remote readback `1177d02da67c42a2a2e6c6f0264a6f54cd08e0ce` was obtained before any config/verification step. The successful push was not replayed or relabeled as failed. |
| `git remote set-branches --add origin heejaechang-top-level-await` | Applied only after known publication: the actual origin fetch map was narrow and lacked this new owned branch. Every existing mapping was preserved; no broad remote-config replacement. |
| Narrow native fetch of only `refs/heads/heejaechang-top-level-await:refs/remotes/origin/heejaechang-top-level-await` | Established the owned remote-tracking ref without broadening the fetch to unrelated branches. |
| Native upstream / HEAD / left-right / status readbacks | Upstream `origin/heejaechang-top-level-await`; HEAD and remote `1177d02da67c42a2a2e6c6f0264a6f54cd08e0ce`; counts **`0/0`**; **clean** status at the feature-publication checkpoint, before this bookkeeping edit. |

- No force push, broad remote-config replacement, or unowned stash/branch cleanup occurred.
- Clean committed source import identity **PASSED** in `identity/published-feature` using the original selected `target_python` and expected revision `1177d02da67c42a2a2e6c6f0264a6f54cd08e0ce`; **`worktree_dirty: false`** at that check. The original environment remained unchanged.
- Its package snapshot SHA-256 `db7757875ffe41e0813bfd6f7f16f2e1574a5b1c191c35e799ceab37fdbcfc52` (**94 files / 1,458,562 bytes**) exactly matches the final tested candidate. Import identity is not debugger execution proof.

### Accepted parent handoff, remaining limits, and sole bookkeeping continuation — 2026-11-11 UTC (historical checkpoint)

- The no-PR and pending-bookkeeping state in this subsection is retained as history. The completed previous closeout and later user-authorized PR/monitor continuation immediately below supersede that state, not its evidence or coverage limits.
- Parent **`23f36cb1-a056-4ffe-b1fd-5d21768c4cc6`** was sent the actual published feature commit/branch, clean `0/0` and remote readbacks, own-session trailers, canonical archived plan path, native **42/42** and earlier **7/7** receipts, source fingerprint, complete review receipt/hash, native scenario distinction, docs/existing issue artifact #1, cleanup, and remaining scope/coverage limits.
- Send status was **`accepted`**: queue admission, not proof the parent executed a new task. That message explicitly stated implementation/review complete and only one plan-only bookkeeping record/commit remaining. W09/W10 are complete for this observed feature-publication checkpoint.
- No new implementation follow-up defect is known and no issue was filed. No stash was created by this task and no unrelated source changed. Worktree/session/private evidence are intentionally retained for handoff.
- Other declared Python 3.9-3.15 versions, platforms, free-threaded builds, attachment/subprocess/VS Code UI/native-binary/release matrix, separate step/internal-shutdown tracing, and individual tracing-callback execution remain unexercised as stated above. Arbitrary custom loop-affinity and cancellation-resistant/blocking work remain outside the support promise. These are retained limits, not reopened implementation/review tasks.
- No PR creation, issue closure, merge, release, or source watcher was requested/performed; issue #192 remains **OPEN**. No new discovery, lifecycle, CI, product edit, Git action, or additional review is requested of the planner.
- **This sole archival plan update documents already observed feature publication.** After it is saved, the host will persist this plan-only change in **one ordinary bookkeeping commit** with the same required trailers, perform mandated pull/rebase/push and final own-branch/remote-SHA/`0/0`/clean readbacks, then update existing issue artifact #1 rather than duplicate it and send the final parent handoff. None of those future results is asserted here.
- Final bookkeeping HEAD and Git readbacks will be retained in **native session evidence and the final parent handoff**, not another recursive plan commit. This plan is not required to name its own future SHA. The bookkeeping commit is not yet claimed pushed; the future issue-artifact API result is likewise not invented. No implementation or review work remains.

### Completed previous closeout and user-directed PR/monitor continuation — 2026-11-11 UTC

These are already-observed closeout/resume facts supplied by the owning host, except where explicitly marked as planner observations. They do not assert future publication or monitor results.

- **Authority change:** The user said **“follow as the agent said. create PR and start pr monitor.”** The same parent `23f36cb1-a056-4ffe-b1fd-5d21768c4cc6` explicitly forwarded the instruction and withdrew the old no-PR restriction for this issue/session. Publication and persistent source-owner startup are entrusted; merge/release remain unrequested. No implementation, discovery, new plan, repeated passing validation/review, or future recursive bookkeeping is requested.
- **Session/branch identity:** Same app `98e54126-c52d-4218-92e5-3f774f2fbff9`, actual CLI `58f0de0d-6db0-4ac7-a405-ad021aa0ff95`, branch `heejaechang-top-level-await`, base `main`, and source issue https://github.com/microsoft/debugpy2/issues/192. The canonical plan remains archived and the original active copy absent.
- **Previous closeout is now actual:** Final pre-continuation HEAD `9dfa182a696d2231952623db7af3450cf7d40673` contains feature `1177d02` plus the sole archived-plan closeout. Actual native `closeout-final.json` records remote HEAD = local HEAD = `9dfa182`, upstream `origin/heejaechang-top-level-await`, `0/0`, clean status, unchanged payload from tested feature `1177d02`, and active-plan false / archived-plan true. This new authorization checkpoint will be ordinarily committed/pulled/pushed by the owner with the exact trailers above; its unknown future SHA is not claimed.
- **Exact-commit wheel proof:** Additional native wheel verification at exact commit `9dfa182` passed after the prior plan checkpoint: `validation/await-wheel/artifact.json`, SHA-256 `1e002db6e2d52b987f4bb5fc125ca24671388628dfa3f17dca27f9701380b32f`. Build, install, RECORD, offline fresh install, import, CLI identity, and owned cleanup were verified. This is not a native-components, full-matrix, or release claim.
- **Source/validation continuity:** Clean imported source fingerprint `db7757875ffe41e0813bfd6f7f16f2e1574a5b1c191c35e799ceab37fdbcfc52` exactly matches the final native candidate. The owner reread the feature diff in this continuation; product/docs/tests remain unchanged since final **42/42**, additional **7/7 settrace callers**, both successful source DAP scenarios, the full source review with **zero actionable findings**, and passing Black/Flake8/new-evaluator Pyright checks. Scenario debugger/backend-observation/cleanup flags stay true and **`backend_execution_verified: false`** stays false. Runtime coverage remains **CPython 3.13.12 / Windows AMD64 only**; all other-version/platform/callback-instrumentation and remaining acceptance limits are retained.
- **Existing artifact:** Issue artifact **#1** has already been updated to completed implementation/acceptance. Do not create another plan/document artifact. The PR body will link the actual source issue and retain exact coverage/limits; no issue closure is asserted.
- **Actual PR lookup at resume:** `gh pr list --repo microsoft/debugpy2 --head heejaechang-top-level-await --state all` returned **`[]`**. No existing PR was found at that observation, and no PR has yet been created by this continuation. Reuse an actual existing PR if one appears rather than duplicate it; otherwise the owner will use supported `create_pull_request` for the current branch and `main`. The user did not choose draft status; do not invent a ready/draft flag policy.
- **Template lookup at resume:** Repository-root / `.github` / `docs` PR-template globs found none; no template headings were discarded.
- **Monitor/process state at resume:** The owning host reported no active PowerShell sessions. No PR watcher was started in the original work because its explicit scope excluded PR work. This observation is not future startup or cleanup proof; reuse an actual existing monitor if found rather than duplicate it.
- **Renewed owner binding/identity:** The fresh binding and complete policy read are recorded in the immutable-context section above. Owner receipt `identity/pr-startup` observed source fingerprint `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`, installed fingerprint `e759604b329e6b05d63fcac34ca3c95c8d031de19ea6a880aab3b3eababdfb86`, running MCP process **44448**, receipt SHA-256 `581d11e41c8233bfa0768ac66a7b86f0c8369fae3b4342d803c0f15e0dd5fc4e`, and import-source disk-drift matches true. Host-loaded agent/skill content remains unknown/not attested by hashes. No shared-tool/source change is reported.
- **Planner identity observation:** The required capture at `identity/planner-pr-authorization-update` failed with **`Toolset content changed during identity capture`**; retain that failure without inferring a cause. One fresh-sibling capture at `identity/planner-pr-authorization-update-retry` succeeded, artifact SHA-256 `81092508715dd30b4f077b81b51db661a9827578d82e2569e1308525a4493506`. Source fingerprint, running process/receipt, and disk-drift matches remained as above; its installed-copy fingerprint was `22742be7fb924269889e88b682c1ac4ca8b2b029b9f52530150a1cab399ffa45`. This is a separate disk observation, not an explanation for the differing earlier installed fingerprint or host-loaded prompt attestation. No export was supplied; atomic snapshot verification remains false. No install/restart/retarget or shared-source edit was performed.
- **Supplied owner readiness:** Current installed PR-preparation, PR-lifecycle, runtime, and planner skills were loaded. This is not additional execution or host-loaded-content hash attestation.
- **Entrusted persistent route, not executed here:** Use the documented standalone source launcher, `uv run --locked --no-project --script CURRENT_PACK\run.py monitor-pr <actualnumber>`, where `CURRENT_PACK` is the current unsuffixed pack root above, with the actual published worktree and original `target_python`, private artifact root, and issue repository `microsoft/debugpy2`. Host execution uses async **`detach:true`**. Do not start a parallel MCP monitor, SDK lifecycle, or private dispatcher. Verify source process URL/status and persistent ownership, open the exact returned URL in the `debugpy-pr-monitor` canvas, and hand actual PR/monitor status to the parent. PR/monitor outcomes are **pending**; startup is not lifecycle `MERGED`.
- **Evidence ownership after startup:** Ongoing CI/review/conflict handling and lifecycle evidence belong to the source PR Watcher and its journal, not more implementation-plan commits. Merge remains an explicit separate authority; no release is authorized.
- **Planner boundary:** Only this existing archived file is edited. No product changes, tests, Git, publication, monitor startup, children, new strategy, or new plan/document artifact are performed by the planner.

## Decisions

These are supplied approved decisions, recorded on 2026-11-11 UTC unless otherwise stated; they are not independent planner strategy changes. Original no-PR decisions below are historical and explicitly superseded for this issue/session by the later continuation decision.

### Original supplied strategy and closeout decisions (historical)

| Decision | Rationale / boundary |
| --- | --- |
| Treat #192 as explicit-await feature work | No invented source-bug RCA receipt or mandatory failing-before test. |
| Detect asynchronous compiled code, not a coroutine-valued synchronous result | Preserve ordinary evaluation and require explicit await syntax. Upstream compiler/`CO_COROUTINE` handling is a reference cue, not proof of target integration. |
| Use shared async-aware evaluation with an owned real hidden helper thread/new loop joined synchronously | Preserve synchronous debugger request flow without recursively driving the paused application loop; retain native lifecycle finalization. |
| Preserve and extend target no-frame persistent `__main__` behavior | Upstream's `None` no-frame behavior is not a reason to remove established target functionality. |
| Preserve namespace semantics and partial successful assignments before an error | Await support must not introduce unrelated namespace redesign or silently discard executed writes. |
| Protect pending application Future/Task state at the unsupported-affinity boundary | Raw mismatch errors alone were insufficient in the retained experiment; product proof remains required. |
| Keep experimental machinery bounded | v3 establishes a viable approach on one interpreter, not universal loop-bound compatibility or final native DAP acceptance. |
| Reuse retained environment and obtain actual live monitoring/settrace proof | Configured backend and passing existing tests do not establish live-engine behavior or feature coverage. |
| Continue with the existing owner and this one plan after exact corrected binding | The actual earlier input omitted `target_python`; the supplied four-field correction succeeded with the original binding. No unresolved human choice remains in this handoff. |
| Stop entrusted closeout at validated commit/push plus parent handoff | PR creation, issue closure, merge, release, separate lifecycle, and unrelated work remain outside scope. |

### Supplied implementation/checkpoint decisions (pre-publication) — 2026-11-11 UTC

| Decision | Rationale / boundary |
| --- | --- |
| Record W02-W04/W07 complete; W05/W06 complete for exercised scope; W08 complete through this meaningful checkpoint | Actual implementation, 20/20 and corrected 35/35 native evidence, coupled 7/7 callers, documentation, source scenarios, and complete selected review were supplied. Preserve earlier failures and all unexercised limits. |
| Use the active `sys.modules['__main__']` for no-frame inspection/completion | The CLI's runpy temporary main module requires current program globals for the promised no-frame name resolution/persistence. Preserve ScratchPad `sys`; no unrelated namespace redesign. |
| Keep `backend_observation_verified` separate from `backend_execution_verified` | Both scenario backend observations and semantic DAP results passed, while every supplied individual callback-execution verification flag remains false. |
| Treat first DAP and scenario failures as retained fixture/input corrections | `StopInfo.frame` typo and reversed scenario map caused actual failures; corrections passed without inventing a source-bug baseline or concealing product failures. |
| Complete selected review with no actionable dispositions | Full valid/nonstale source review found no actionable defects/rule violations on the staged seven-file candidate; do not start an unrelated review panel or substitute private reviewer probes for owner proof. |
| Ready for trusted-host archival/final checks and authorized Git closeout, not a PR | The host archives this existing plan and runs final candidate checks before permitted commit/push. Planner does not stage/move/archive; actual Git and final handoff remain pending. |
| Use the parent's exact coauthor and `Copilot-Session` trailers | Parent clarified trailers, not an installed capture operation. Preserve real native Git evidence and synchronization readbacks; do not invent an installed-0.2.39 schema or future Git success. |

### Supplied archival/publication checkpoint decisions — 2026-11-11 UTC

| Decision | Rationale / boundary |
| --- | --- |
| Use only the canonical archived plan path; preserve earlier active-path references as historical evidence | The trusted host already performed `git mv` and observed no active duplicate. The planner updates this archived file only, without moving, staging, or using Git. |
| Record implementation complete / archived and W09/W10 complete for observed feature publication | Final 42/42 validation, published feature commit, exact clean source identity, actual Git synchronization, and accepted parent handoff are supplied facts. No implementation/review work remains. |
| Preserve original failures, actual corrections, acceptance evidence, and coverage limits | The later pass does not erase fixture/input failures or turn backend observations into callback-execution proof; runtime coverage is still CPython 3.13.12 / Windows AMD64 only. |
| Persist this sole plan-only bookkeeping update once through the host, without a self-referential SHA demand | The host will commit/push after the planner saves it, with required trailers and actual final readbacks. Final bookkeeping HEAD belongs in native evidence/parent handoff, not another recursive plan commit. Do not invent future push, issue-artifact, or parent-execution results. |

### Supplied continuation decisions — 2026-11-11 UTC

| Decision | Rationale / boundary |
| --- | --- |
| Supersede the old commit/push-only/no-PR restriction for this issue/session | The user explicitly requested “follow as the agent said. create PR and start pr monitor.” The existing parent forwarded the instruction and withdrew the restriction. PR publication and persistent source PR Watcher startup are entrusted; merge/release are not. |
| Keep implementation/review complete, this plan archived, and the active copy absent | This is normal PR preparation/publication and source-owner handoff, not another investigation. Product/docs/tests are unchanged; preserve prior passing proof and limitations without repeated gates, discovery, new plans, or implementation reopening. |
| Record actual previous closeout `9dfa182` and completed existing issue artifact #1 | Actual clean/synchronized native Git evidence and exact-commit wheel proof were supplied. Do not keep those prior outcomes falsely pending, duplicate the artifact, or invent this new checkpoint's future SHA. |
| Keep W11-W12 pending until actual PR/monitor outcomes exist | Resume lookup found no PR and no original watcher had been started. Reuse an actual existing PR/monitor if found; otherwise use the supported creation tool and the documented standalone persistent source owner. No draft/ready flag policy is inferred. |
| Transfer ongoing evidence to the source PR Watcher journal after startup | Verify actual process URL/status/persistent ownership, open its exact returned UI URL, and hand actual PR/monitor status to the existing parent. CI/review/conflicts do not require recursive implementation-plan commits; monitor startup does not mean `MERGED` or authorize merge/release. |

## Risks / unknowns

- Pending foreign awaits can mutate application Future/Task bookkeeping before a normal cross-loop exception. Product/native rejection and subsequent application usability now passed for the supplied Future/Task/indirect/gather cases; this is not universal custom-loop proof.
- Bound Event/StreamReader diagnostics and completed foreign Future success passed. Other bound asyncio objects and arbitrary custom awaitables may differ; the contract does not promise universal compatibility.
- Helper/default-executor breakpoint suppression, resumed normal application breakpoints, and repeated cleanup passed. Separate step-specific/internal-shutdown tracing and individual backend-callback execution were not supplied; hiding the initial helper alone must not be used to fill those gaps.
- Frame-local write-back, including partial optimized-frame assignments, passed on CPython 3.13.12. Other declared 3.9-3.15 versions, platforms, and free-threaded builds remain untested.
- Compilation-only REPL fallback and exact-once runtime `SyntaxError` propagation passed in the focused native scope; do not infer other-version coverage.
- Selected-frame/no-frame DAP and focused shared-evaluator cases are recorded as supplied. Synthetic frames share the evaluator, but no additional independent synthetic-frame acceptance scenario is invented.
- Existing timer/unblocking behavior does not imply cancellation of arbitrary Python evaluation or prevention of every possible application deadlock.
- Native feature/coupled-caller behavior, source backend observations, cleanup, and selected review passed in the recorded scope. Callback-execution instrumentation, attachment/subprocess/VS Code UI/native-binary/release matrix, and other interpreter/platform combinations remain unverified.
- Arbitrary custom loop-bound code, custom executors/out-of-loop spawned work, recursive application-loop execution, arbitrary blocking, and general cancellation remain outside the documented contract.
- Trusted-host archival, final 42/42 candidate validation, feature publication, prior plan-only closeout at `9dfa182`, exact committed source identity, clean/synchronized readbacks, exact-commit wheel verification, existing issue artifact #1 update, and the observed feature-publication parent handoff are complete as supplied. This new checkpoint's host persistence and the newly entrusted PR publication/persistent watcher/parent handoff remain pending. Their future results are not asserted; they do not reopen implementation/review or authorize merge/release.
- Exact upstream revision and the full command lines of some prior observations were not supplied; this plan does not invent them.
- No new human choice, actionable review finding, or product blocker was supplied. Remaining acceptance/matrix limits are retained rather than silently promoted to complete or converted into new work.

## Learnings

- Binding identity includes optional-looking immutable context: omitting the originally selected `target_python` is a changed-context input, not an idempotent retry.
- Keep setup/import identity, native baseline results, strategy experiments, feature behavior, and live tracing-hook evidence distinct.
- Preserve failed experiments and probe-only repair/instrumentation details; later passes do not erase them or prove product correctness.
- Explicit-await dispatch must not accidentally await ordinary coroutine-valued results.
- Public upstream behavior can inform implementation while established target semantics, especially persistent no-frame evaluation, remain part of the target contract.
- Record useful final behavior/limits in related target documentation. No shared skill/plugin modification is authorized by these learnings.
- The CLI's active runpy `__main__` matters for program-global no-frame evaluation/completion; a module-import-time cached object is not equivalent.
- Preserve test-fixture/input failures separately from product failures: the `StopInfo.frames` correction and scenario map correction are retained, not relabeled as feature red baselines.
- Backend fixture/configuration and actual registered-hook observation support semantic DAP claims but do not set individual callback-execution verification true.
- Required commit trailers and real native Git evidence are not a license to invent an installed capture schema. Final closeout must retain actual source identity and synchronization results.
- A first successful push stays successful even when a narrow fetch map needs an additive owned-branch mapping afterward. Keep publication readbacks distinct from later tracking configuration.
- A plan-only final bookkeeping commit need not name its own future SHA. Retain its actual final HEAD/readbacks in native evidence and parent handoff rather than creating recursive plan commits.

## Next steps

1. **Owner: trusted host / existing `DebugpyCode`, not the planner.** Persist this bounded plan-only authorization checkpoint in one ordinary commit with the exact `Co-authored-by` and `Copilot-Session` trailers above; perform mandated pull/rebase/push and final own-branch/remote-SHA/`0/0`/clean readbacks. **Exit:** actual commit/push/synchronization evidence is retained in native session evidence. Its future SHA is not guessed here or required in another plan commit; unchanged product/docs/tests do not require repeated passing validation/review.
2. **Owner: existing owning host / `DebugpyCode`.** Reuse an actual existing PR if found; otherwise use supported `create_pull_request` for `heejaechang-top-level-await` against `main`. Link the actual source issue and state exact coverage/limits in the body. The recorded template lookup found none; do not invent a draft/ready policy or duplicate completed issue artifact #1. **Exit:** actual PR number/URL and publication outcome are retained, without claiming issue closure, merge, release, or parent execution.
3. **Owner: existing owning host, then source PR Watcher.** Reuse an actual existing monitor if found; otherwise start the documented standalone `monitor-pr <actualnumber>` source owner using the actual published worktree and all original interpreter/artifact/issue-repository context, with host async `detach:true`. Verify source process URL/status and persistent ownership, open its exact returned URL in `debugpy-pr-monitor`, and hand actual PR/monitor status plus native Git evidence to parent `23f36cb1-a056-4ffe-b1fd-5d21768c4cc6`. **Exit:** actual persistent source ownership and UI/status handoff are retained. Ongoing CI/review/conflict evidence belongs in the source watcher journal, not further implementation-plan commits. No parallel MCP/SDK/private dispatcher, merge, or release is authorized.

There are **no remaining implementation or review steps**. W01-W10 stay complete for their recorded scopes; W11-W12 are pending normal PR/monitor continuation only. Keep the plan archived and the active copy absent. No future recursive bookkeeping, repeated passing gates, discovery, or new plan is required.
