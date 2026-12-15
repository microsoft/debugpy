# Issue #7: six-caller DAP thread lookup extraction

Status: **Archived and ready for publication; W11 complete. Implementation, supported acceptance checks, native evidence, and direct quality gates complete. Optional source AI review is incomplete and deferred to the persistent PR Watcher. Commit/push/PR, Watcher startup, CI/PR review, and authorized merge remain pending.**
Kind: feature / behavior-preserving extraction.
Created and last checkpoint recorded: 2026-11-20.
Source of truth: this archived file, `.github/plans/archived/FIX_7_DAP_THREAD_VALIDATION_PLAN.md`, maintained only by `_DebugpyPlanner`. It is the ONLY plan; do not create an active copy.

## Context

- Source issue: **microsoft/debugpy2#7**, https://github.com/microsoft/debugpy2/issues/7.
- Approved design: the existing issue body and issue artifact #1. Do not rewrite either.
- Approval reference: https://github.com/microsoft/debugpy2/issues/7#issuecomment-6817799633.
- Authority: `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: approved_handoff`.
- Authority reference: direct user relay `b5feac83-ba8d-4330-acd2-5385f47169dd`, revision **3**, and the approved design/approval links above. The supplied `HANDOFF_CONTEXT` is part of this authority.
- Latest checkpoint authority: bounded `PLAN_REQUEST: UPDATE` with caller-supplied trusted-host archival and publication-readiness facts. Original scope, ownership, and lifecycle permissions remain unchanged.
- Finn's approval, as supplied by the caller: "@heejaechang this one looks good to me. I think moving the 6 callers is a good idea even if it is small."
- Goal: implement the approved six-caller extraction without observable DAP behavior change, then complete the entrusted implementation, validation/review, plan archival, commit/push/PR, persistent source Watcher, and merge.
- User impact: existing successful requests, failures, field precedence, and completion timing remain unchanged; the production code removes six duplicated lookup/error blocks.
- Issue state and assignees, supplied by the caller: OPEN; `heejaechang` and `finnagin`.
- Current lifecycle state, caller-supplied: issue #7 remains **OPEN**; W11 is complete and the sole archived plan is ready for publication of the existing staged candidate. No commit, push, PR, Watcher, or merge yet; no `sourceWatcher` service receipt exists. W12–W15 remain pending. Do not treat publication or merge as completed.

### Entrusted permissions and ownership

The caller supplies this direct user instruction:

> 엉 issue 나한테 assign 하고 그 nested session에 구현 하라고 해줘. full lifecycle이야, 구현하고, pr만들고, pr watch 하고, merge 하고 오케이?

This supersedes the earlier design-only restriction for #7 and explicitly entrusts implementation, publication, monitoring, and merge to the existing owner/nested session. Merge authority comes from that instruction, not from monitoring or Finn's design approval. No release, replacement App session, competing publication controller, or competing PR monitor is authorized.

This planner operation writes the supplied plan only. It does not implement, run tests, operate Git, publish, archive, merge, perform RCA, or invoke discovery/panels. Those actions remain with their entrusted downstream owners.

### Bound continuation context

| Item | Supplied or observed value |
| --- | --- |
| Target repository | `microsoft/debugpy2` |
| Workspace/worktree | `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-7-grill-centralized-dap-request-vali~~720fa7b5` |
| Private artifacts root | `C:\Users\hechang\.copilot\session-state\fa6d2b79-269f-40db-b505-c2c3fa377ab2\files` |
| Dedicated branch, caller-supplied | `heejaechang-dap-validation-design` |
| Baseline revision | `6b7b2a333df6c992bb53fe719be07ae5afccfe40`; caller reports rebase onto `origin/main`, and the inherited binding observes this revision |
| Branch/remote state, caller-supplied | Clean with no remote head/PR at the original handoff; candidate implementation now supplied. Commit/push/PR remain pending; no current clean/remote-state guarantee is inferred. |
| Selected debugger Python | `C:\Users\hechang\AppData\Roaming\uv\python\cpython-3.15-windows-x86_64-none\python.exe` |
| Selected version/platform, caller-supplied | Python `3.15.0b3`, `win32` |
| Recovered native test interpreter, caller-supplied | `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-4d655fae6774b9ba\Scripts\python.exe` |
| Recovered pytest, caller-supplied | `9.2.0` |
| Current minimum Python requirement, caller-supplied | `python_requires >=3.10`, not the older design's `>=3.9` |
| Current installed pack | `C:\Users\hechang\.copilot\installed-plugins\_direct\profile-plugin-2728e421`, version `0.2.59`; use this reconciled pack, not `profile-plugin-ea6848a9` |
| Current running MCP | PID `75964`; same-context bootstrap and identity diagnostic agree with the caller's current context |
| Current complete policy | `native-sessions/fbccbd2e077e4ee5b624711af254a2ad/root-policy.txt`; parent and this planner read the complete current policy |
| Parent current identity receipt | `identity/pr-preparation-current-pack.json`; SHA256 `4f3df2a3ea98996f613a72d40dddc011053c336328c4189177572bfb887d6276` |

Keep the inherited workspace, artifacts root, issue repository, and selected debugger interpreter binding. Do not retarget this server. Preserve the separate automation environment and recovered native test environment.

The host refreshed the installed pack externally during this task. The caller explicitly reconciled the supported current pack/server, resolving the earlier old-pack mismatch; target and pack AGENTS exact content hashes are unchanged from the earlier policy. This is runtime-context reconciliation, not new publication or release permission. Identity receipts do not prove host-loaded agent/skill content or debugger execution.

## Constraints & policies

### Approved production boundary

- Extract **one private, explicitly called** `require_thread(request, already_parsed_thread_id)` function in the server/adapters layer.
- Replace only the six approved identical lookup/error sites: **stepIn, stepOut, next, goto, stackTrace, exceptionInfo**.
- The helper consumes the already-parsed thread ID. Preserve each handler's original field-read order and handler-specific checks; do not move parsing into the helper.
- Preserve the same registry lookup synchronization and the same `Thread` object. No cache, additional/broadened lock, or identifier-lifetime change.
- Preserve the existing error text, error class, cause, immediate emission, original-request correlation, and once-only response behavior.
- Preserve response-before-resume for stepping and deferred goto callback completion.
- Leave stackTrace snapshot details and other handler-specific state behavior untouched. The readiness checkpoint reports these remain unchanged after the six-caller extraction.
- **Strict production reduction:** added production nonblank/noncomment lines, including imports and call sites, must be **fewer than** removed production nonblank/noncomment lines. Caller-reported complete-helper accounting: **16 added < 18 removed; net -2**.

### Tests and documentation

- Add focused compatibility coverage to the **existing** native `test_tracer_stop_state.py` file. Caller-supplied location: `tests/tests/test_tracer_stop_state.py`; the implementer must verify that location against the existing file, not create a duplicate from an unverified spelling.
- Retain the existing `test_tracer_stop_state.py`, `test_step_target_lifetime.py`, `common/test_messaging.py`, and relevant DAP stepping guards.
- Use the native harness and applicable settrace/monitoring guards. Record actual interpreter, platform, backend, commands, results, artifacts, and unsupported/unrun combinations.
- No new test file or workflow entry is planned. The target's explicit full-tests file-list rule applies when adding a new test file, not merely extending an already listed file.
- Update only directly related `CONTEXT.md` documentation. Describe the narrow extraction, not a new generic DAP validation framework.
- The caller reports that the target plan README is absent. This artifact follows the installed pack's plan conventions; no target conventions file is introduced.
- Keep private debugpy2 source and evidence out of public debugpy outputs.

### Explicit exclusions

Pause/continue; schemas; dispatchers; decorators; new generic error codes; protocol tightening; domain/tracing changes; caching; identifier-lifetime changes; snapshot redesign; new test files/workflows; rewriting the approved design; release work; and replacement coordination/publication/monitoring owners are out of scope.

## Acceptance Contract

1. **Observable change**: no observable DAP behavior change. Only the approved six duplicated thread lookup/error blocks are extracted.
2. **Success criteria**:
   - [x] Each of stepIn, stepOut, next, goto, stackTrace, and exceptionInfo with an existing thread preserves its success/domain/result behavior and uses the same `Thread` object.
   - [x] An unknown thread ID produces exactly the existing `Invalid message: Unknown thread with "threadId":<id>` failure, with the existing error class and cause.
   - [x] Each unknown-ID request receives that failure immediately and exactly once, correlated to the original request; no domain call occurs.
   - [x] With multiple invalid fields, stepping validates granularity before thread lookup.
   - [x] With multiple invalid fields, stackTrace reads/validates paging and format before thread lookup.
   - [x] With multiple invalid fields, goto validates the thread before its target.
   - [x] The extraction satisfies the strict added-versus-removed production-line inequality, counting helper/import/call-site additions.
3. **Regression guard**:
   - [x] Registry synchronization, handler-specific checks, and identifier lifetime remain unchanged; no cache or broadened lock is introduced.
   - [x] Stepping replies before execution resumes.
   - [x] Goto remains deferred and completes through its existing callback behavior.
   - [x] stackTrace snapshot behavior remains unchanged.
   - [x] Existing stop-state, step-target-lifetime, messaging, and relevant DAP stepping guards remain intact; applicable native settrace/monitoring checks have actual recorded outcomes.
4. **Scope boundary**: only the private helper, its six approved call sites, focused coverage in the existing native test file, and directly related `CONTEXT.md` documentation. The exclusions above remain binding.

Completion records the caller's direct inspection and native evidence on **CPython 3.15.0b3 / Windows**. The candidate passed **121 cases for each configured backend**, monitoring and settrace, with no failures/errors/skips. Both reports retain `backend_execution_verified=false`: configured-backend outcomes are recorded, not independently instrumented or attested backend execution. Other Python/platform/free-threaded matrices were not locally run. The original-source 26-case pass is baseline characterization, not a failing-before bug proof; optional source AI review is not a passed acceptance/review gate.

## Strategy

This is materialization of the supplied approved strategy, not discovery or a new root-cause investigation.

1. **Bounded extraction and compatibility coverage.** The implementer verifies the existing locations, extracts only the approved common lookup/error behavior, preserves all surrounding handler behavior, and extends the existing native test module against the Acceptance Contract.
2. **Direct native proof and documentation.** Use the recovered native environment for focused compatibility coverage and the supplied regression guards on applicable tracing backends. Record actual outcomes and production-line accounting; update the directly related context documentation.
3. **Validation/review closeout.** Record completed direct native proof, direct inspection, and quality gates, together with acceptance results, retained evidence, remaining limits, and preparation readiness. Optional source AI review remains incomplete and is deferred to the persistent source PR Watcher; do not count its invalid local report as approval or mark unrun checks as passed.
4. **Archival complete; publish the existing staged candidate.** The caller reports that the trusted preparation/publication host completed W11 before commit/publication/monitoring. The existing publication owner performs the entrusted commit/push/PR sequence using the sole archived plan at `.github/plans/archived/FIX_7_DAP_THREAD_VALIDATION_PLAN.md`. Use this path for all subsequent planner updates; do not repeat archival or create an active copy.
5. **Persistent Watcher and merge.** Hand the actual PR to the source PR Watcher under `debugpy-pr-lifecycle`, retain its persistent ownership, address entrusted CI/review work, and complete the explicitly authorized merge only when the actual PR is ready. Record the real final state and creation-owned cleanup.

### Verification approach and limits

- Native compatibility results, not the environment provisioning receipt or a policy/catalog response, establish behavior.
- This is a behavior-preserving extraction; no failing bug reproduction or verified root cause has been supplied or is claimed.
- Use the smallest relevant direct proof. If focused tests/probes cannot establish a runtime-state or ordering claim, the implementing owner must use the appropriate source debugger evidence; verify final behavior again without investigative instrumentation.
- Apply `debugpy-post-implementation-validation` for proof/optional coverage choices and `debugpy-code-review` for the entrusted review. Optional assistance is not an additional implementation strategy or a mandatory extra workflow.
- CPython `3.15.0b3` on Windows is the supplied tested runtime. Native requests configured monitoring and settrace and passed 121 cases each, but both reports retain `backend_execution_verified=false`. Do not claim independently attested tracing-callback execution, older-Python, other-platform, free-threaded, or full-matrix validation.
- The supplied current minimum is `>=3.10`; the historical `>=3.9` statement is not current validation authority.
- Supplied native request configuration, selectors, and passing report references are recorded below. Do not reconstruct a test CLI or imply that this planner reran tests. Retained initial failures are test-authoring/collection recovery, not product bugs fixed by this extraction.

## Work items

Statuses distinguish caller-reported local completion, the qualified W9 review state, and pending downstream work. Local readiness is not completion of the PR lifecycle.

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W1 | Approved scope, authority, and acceptance recorded | Complete | `_DebugpyPlanner` | This plan preserves the supplied six-caller decision, lifecycle permissions, boundaries, and Acceptance Contract. |
| W2 | Isolated native environment recovery | Complete — caller-reported | Existing implementation host | Supplied recovered interpreter/pytest and receipt are retained; this does not assert that tests ran. |
| W3 | Six-caller private extraction | Complete — caller-reported | Existing implementer/nested session | One private helper replaces only the six approved lookup/error sites; surrounding behavior, the returned Thread object, and synchronization are unchanged. |
| W4 | Focused compatibility coverage | Complete — caller-reported | Implementer | 26 compatibility cases extend the existing native test module; no new test file or workflow change. |
| W5 | Direct native validation and regression guards | Complete — caller-reported, matrix-limited | Implementer / native validation owner | Candidate selectors pass 121 cases each for configured monitoring/settrace on CPython 3.15.0b3 / Windows; retained reports and backend-attestation/unrun-matrix limits are explicit. |
| W6 | Directly related context documentation | Complete — caller-reported | Implementer | Four related `CONTEXT.md` lines describe the narrow extraction; no unrelated documentation/source formatting. |
| W7 | Strict production-line reduction | Complete — caller-reported | Implementer | Complete-helper/import/call-site accounting: 16 added nonblank/noncomment production lines < 18 removed, net -2. |
| W8 | Evidence verification | Complete — caller-reported, stated limits retained | Implementer | Native compatibility/ordering outcomes, source outcomes, and creation-owned cleanup are verified; baseline characterization and non-attested backend execution are not overstated. |
| W9 | Entrusted validation/review and in-scope findings | Direct inspection / quality gates complete; optional source AI review incomplete — deferred to PR Watcher | Existing source review owner / implementer | Direct surgical-diff inspection found no unintended in-scope changes; compilation, formatting/lint, diff hygiene, and import contracts passed. Local source review has result_valid=false / approval_eligible=false and is not an approval; downstream source AI/PR review remains visible in W14. |
| W10 | Implementation-ready-for-PR checkpoint | Complete | Existing coordinator supplies facts; `_DebugpyPlanner` writes | The prior readiness UPDATE recorded W3–W8 completion, supported acceptance checks, qualified W9 outcomes, retained evidence, and open limits without moving or duplicating the plan; subsequent trusted-host archival is recorded in W11. |
| W11 | Archive the same implementation plan | Complete — caller-reported | Trusted PR-preparation/publication owner | Trusted host staged and archived this same artifact with `git add` then `git mv` before commit/publication/monitoring. Actual archived PLAN_PATH is `.github/plans/archived/FIX_7_DAP_THREAD_VALIDATION_PLAN.md`; active path absent, archived path present and staged, no duplicate. Planner did not perform Git archival. |
| W12 | Commit, successful push, and actual PR | Pending | Existing publication owner | Actual changes are committed and successfully pushed; actual PR URL/head/base are recorded within the entrusted repository/task. |
| W13 | Persistent source PR Watcher handoff | Pending | Existing source Watcher owner | Actual PR has the persistent source-owned Watcher handoff/identity; no replacement App session or competing monitor is created. |
| W14 | CI and PR review follow-through | Pending | Existing Watcher/repair owners | Actual CI/review results and in-scope repairs are recorded; unresolved work remains visible. |
| W15 | Explicitly authorized merge and closeout | Pending | Existing merge/lifecycle owner | Actual PR readiness is established and merge succeeds under the supplied authority; issue/work status, remaining work, handoff, and owned cleanup are truthful. No release is performed. |

## Investigation log

All engineering facts below are caller-supplied unless explicitly labeled as observed by this planner. No product inspection, test execution, Git operation, publication, or plan archival was performed by this planner during materialization or bounded maintenance. Earlier entries remain historical context, not current pending-state assertions.

| Recorded date | Source / event | Result and significance |
| --- | --- | --- |
| 2026-11-20 | Approved handoff | Existing design and Finn's six-caller approval supplied. Strategy is settled; do not reopen discovery. |
| 2026-11-20 | Parent preparation, caller-reported | Dedicated clean branch rebased onto the baseline revision; no remote head/PR. Six identical blocks remain; stackTrace snapshots stay untouched. |
| 2026-11-20 | Initial collection, caller-reported | Failed with `No module named pytest`. Exact command was not supplied. No native tests executed. |
| 2026-11-20 | `debugpy_test_environment`, caller-reported | Recovery succeeded in the isolated native environment with pytest `9.2.0`; receipt below. Provisioning is not a native test pass. |
| 2026-11-20 | Prior planner attempt / recovery, caller-reported | Prior same-role attempt wrote nothing because of stale policy. User restarted the server and parent rebound/read the fresh policy. This retry follows that resolved blocker. |
| 2026-11-20 | `debugpy_bind_session`, planner-observed | Same supplied target/artifacts/issue context inherited; selected Python preserved; baseline revision observed. Fresh policy path read completely; no retargeting. |
| 2026-11-20 | `debugpy_toolset_identity`, planner-observed | Running MCP PID `8424`; source disk drift since import reports a match. No export report supplied; host-loaded agent/skill content remains unknown. This is not debugger/test execution or whole-toolset readiness. |
| 2026-11-20 | Plan/conventions reads, planner-observed | Requested target plan did not exist. Installed pack planner conventions were read; new artifact materialized from supplied authority only. |
| 2026-11-20 | Current pack/server reconciliation, caller-reported | Host refreshed the installed pack externally; parent reconciled current `profile-plugin-2728e421` / version 0.2.59 / MCP PID 75964 and read its complete current policy. Target/pack AGENTS exact hashes are unchanged. Earlier old-pack mismatch is resolved without extending original permissions. |
| 2026-11-20 | Readiness bootstrap, planner-observed | Explicit same workspace/artifacts/issue repository/Python binding returned the current pack, PID context, baseline, and policy path. Complete policy read; current identity has matching source disk-at-import/no disk drift. Export was not supplied and host-loaded definitions remain unknown; no debugger/test/whole-toolset attestation is inferred. |
| 2026-11-20 | Production extraction, caller-reported | New private `server/adapters/_request_helpers.py` exposes `require_thread(Request, parsed int) -> Thread`, using one existing `Thread.get` and the unchanged associated unknown-thread failure. stepIn/stepOut/next/goto/stackTrace/exceptionInfo call it at their original locations. Same Thread object, registry synchronization, field order, operation logic, and response timing; no common-layer/tracer/schema/dispatcher/decorator/error-code/cache or other product changes. |
| 2026-11-20 | Compatibility coverage/documentation, caller-reported | 26 cases added in existing `tests/tests/test_tracer_stop_state.py`: all six success paths, once-only associated/correlated unknown-ID failures for integer/numeric-string inputs, registry-removal rejection without cache, tolerated future fields, multiple-invalid-field precedence, replies before steps, and deferred goto. No new test file/workflow changes; `CONTEXT.md` has four related lines. |
| 2026-11-20 | Original-source characterization, caller-reported | Original production source passed all 26 new compatibility cases before extraction; `validation/b2/tests.json`. This establishes baseline behavior, not a product failing-before proof. |
| 2026-11-20 | Candidate native proof, caller-reported | Existing environment receipt, require_clean=false; supplied selectors passed 121 cases each for configured monitoring (`validation/v1/tests.json`) and settrace (`validation/v2/tests.json`), with 0 failures/errors/skips in each. CPython 3.15.0b3 / Windows; source outcomes and creation-owned cleanup verified. Both reports retain backend_execution_verified=false; other Python/platform/free-threaded matrices unrun locally. |
| 2026-11-20 | Retained initial failures/recovery, caller-reported | `validation/baseline-thread-requests`: Windows-invalid autogenerated quoted test IDs corrected with safe explicit IDs. `validation/b1`: incorrect missing/null integer error-text assumptions in new tests removed, without product parsing changes. Neither failure is a product bug fixed by the extraction. |
| 2026-11-20 | Size and direct quality gates, caller-reported | Git diff plus complete helper measured 16 production nonblank/noncomment additions, including helper/imports/calls, versus 18 removals, net -2. compile() of changed production files, helper ruff format --check, git diff --check, and existing check.py ruff check on all changed Python files passed. Only the new-test-section range was formatted; no unrelated source formatting. |
| 2026-11-20 | Static import contracts/recovery, caller-reported | Approved feed returned 404 for grimp 3.20 wheel metadata. Isolated existing-automation-Python recovery with grimp<3.20 passed lint-imports: 88 files, 379 dependencies, 3 contracts kept, 0 broken. No feed bypass, new Python, or original-environment changes; supplied command below. |
| 2026-11-20 | Direct inspection and optional source review, caller-reported | Surgical-diff inspection found no unintended in-scope changes. `review/local-candidate.json` has no findings but result_valid=false and approval_eligible=false: no unique native adapter existed before persistent source Watcher startup. Optional source AI review remains incomplete/downstream, not a passed gate. |
| 2026-11-20 | GitHub protection snapshot, caller-reported | Main protection query returned `Branch not protected` 404; repository permits merge/squash/rebase. This does not replace actual PR CI/review/mergeability checks. No PR/monitor/merge yet; issue #7 remains OPEN. |
| 2026-11-20 | Ready-for-PR checkpoint | W3–W8 and supported acceptance items complete; W9 direct inspection/quality gates complete with optional source AI review deferred; W10 complete. W11–W15 remain pending. Same active plan retained for trusted-host archival before commit/publication/monitoring. |
| 2026-11-20 | Trusted-host archival checkpoint, caller-reported | Publication host ran `git add` on the exact untracked active plan, then `git mv` to `.github/plans/archived/FIX_7_DAP_THREAD_VALIDATION_PLAN.md`. Verified active path absent, archived path present, and no duplicate copy. The sole archived file is staged with exactly the intended helper, six caller replacements, related `CONTEXT.md`, and existing tests file. W11 complete; retain only this archived plan for future updates. |
| 2026-11-20 | Final staged hygiene / publication readiness, caller-reported | Final staged `git diff --check` and current `check.py ruff check` on all four changed Python files passed. No commit, push, PR, or Watcher yet; no `sourceWatcher` service receipt exists. Publish the existing staged candidate next, then source Watcher, CI/review, and explicitly authorized merge. W12–W15 remain pending; optional source AI review and all acceptance/evidence limits are unchanged. |

### Retained private evidence

Paths in this list are relative to the private artifacts root, not public attachments.

- Recovered native environment receipt, supplied by caller: `validation/native-environment/environment.json`.
  - Supplied SHA256: `e56721ec78dfa61bf5c73130ea953f1da630bc74497fc565a98ac84c93470895`.
  - Receipt contents/hash were not independently revalidated by this planner.
- Earlier materialization policy, retained as historical context: `native-sessions/58e9e7ba10124ece927c330957aef219/root-policy.txt`.
  - Binding-reported SHA256: `f7b8436ca9162405c2b40ba2009f92c05f35e3960a515d3d3025fbd51c6ee90b`.
- Earlier inherited binding receipt: `native-sessions/58e9e7ba10124ece927c330957aef219/binding.json`.
- Earlier planner bootstrap identity diagnostic: `planning/FIX_7_DAP_THREAD_VALIDATION_toolset_identity.json`.
  - Returned SHA256: `ec31063575d2d194a00c5e9f58088faf02606a1ae2caf7fc43d7e4817a2f4b87`.
- Current complete policy: `native-sessions/fbccbd2e077e4ee5b624711af254a2ad/root-policy.txt`.
  - Binding-reported SHA256: `91840c919a0d7b20d97b9704ef7fbc054e8bf8350a8987c346b8c24c79fa82cc`.
- Current binding receipt: `native-sessions/fbccbd2e077e4ee5b624711af254a2ad/binding.json`.
- Parent reconciled identity receipt: `identity/pr-preparation-current-pack.json`.
  - Supplied SHA256: `4f3df2a3ea98996f613a72d40dddc011053c336328c4189177572bfb887d6276`.
  - Same-content planner diagnostic: `identity/planner-readiness-current-pack.json`; tool-returned SHA256 is identical.
- Original production source / 26-case characterization: `validation/b2/tests.json`.
  - Supplied SHA256: `fabd8114e1ca5b26686767e45a848f8f2ed3068e80e0458b4f0729b6700dbb4d`.
- Candidate / configured monitoring / 121 passed, 0 failures/errors/skips: `validation/v1/tests.json`.
  - Supplied SHA256: `25153e0122f591069c1a16eca9fa3e1cd387460febff875088d6f01652f17b6c`.
- Candidate / configured settrace / 121 passed, 0 failures/errors/skips: `validation/v2/tests.json`.
  - Supplied SHA256: `37741474082d493380b73f202e7ec02d6e515e1733b73188b70f26f3ccce6366`.
- Retained initial-failure locations: `validation/baseline-thread-requests` and `validation/b1`; interpretations/recovery are recorded above.
- Optional lightweight local source-review report: `review/local-candidate.json`.
  - No findings; `result_valid=false`, `approval_eligible=false`; no unique native adapter before persistent source Watcher startup. Not an eligible source AI approval.
- Test/review report contents and supplied hashes were not independently revalidated by this planner. Production-size/direct-check outcomes are caller-reported; no separate artifact path was supplied for them.
- Archival checkpoint, caller-reported: trusted host staged the exact active plan and used `git mv` to `.github/plans/archived/FIX_7_DAP_THREAD_VALIDATION_PLAN.md`; active path absent, archived path present and staged, no duplicate. No separate archival receipt was supplied.
- Commit/push/PR, persistent Watcher, actual PR CI/review, and authorized merge evidence: **pending / not yet supplied**. No `sourceWatcher` service receipt exists.

### Supplied native request configuration

- Candidate requests: `require_clean=false`, existing `validation/native-environment/environment.json` receipt, selected CPython 3.15.0b3 / Windows; configured `backend=monitoring` then `backend=settrace`.
- Same selectors in both candidate requests:
  - `test_tracer_stop_state.py`
  - `test_step_target_lifetime.py`
  - `common/test_messaging.py::TestJsonMessageChannel::{test_requests,test_invalid_request_handling,test_async_request_response}`
  - Native DAP `test_threads.py::test_step_out_response_before_exit`
- Both candidate reports explicitly retain `backend_execution_verified=false`. Native source outcomes and owned cleanup are verified as supplied; independent callback/backend attestation and other Python/platform/free-threaded matrix execution are not claimed.

### Supplied isolated import-contract recovery

- Approved-feed failure: 404 for grimp 3.20 wheel metadata.
- Caller-reported recovery command: `uv tool run --no-config --no-python-downloads --python <existing automation Python3.14> --from import-linter --with grimp<3.20 lint-imports --no-cache`, with `PYTHONPATH=<workspace>/src`. Interpreter/workspace placeholders are retained as supplied, not reconstructed.
- Result: **88 files, 379 dependencies, 3 contracts kept, 0 broken**. No feed bypass, new Python, or changes to the original environments.

## Decisions

Dates are checkpoint recording dates; original approval timestamps were not supplied.

| Recorded date | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-20 | Materialize, do not discover | Approved handoff and Finn's explicit six-caller approval already define the strategy. |
| 2026-11-20 | Preserve the narrow explicitly called helper and six callers | Supplied approved scope; no generic protocol-validation expansion. |
| 2026-11-20 | Preserve every observable compatibility boundary | Supplied error, field order, synchronization, state, and request-completion constraints. |
| 2026-11-20 | Require net production-line removal under the specified counting rule | Supplied strict reduction constraint includes imports and call sites. |
| 2026-11-20 | Extend existing native tests only | Supplied coverage location/guards; no new file/workflow entry needed. |
| 2026-11-20 | Full lifecycle belongs to the existing entrusted owner | Supplied direct user relay explicitly authorizes implementation, PR, Watcher, and merge; no release or new owner/session. |
| 2026-11-20 | Archive this same plan before commit/publication/monitoring | Supplied readiness constraint and pack closeout convention. Archival is performed by the trusted preparation owner, not the planner; subsequent updates use the actual archived path, with no active duplicate. |
| 2026-11-20 | Record current Python minimum and unrun validation honestly | Supplied native requirements say `>=3.10`; recovered pytest does not imply tested compatibility. |
| 2026-11-20 | Record local implementation readiness without closing the lifecycle | Supplied W3–W8 completion, supported acceptance checks, size/direct gates, and retained native results support W10. W11–W15 remain pending; original explicit merge authority is unchanged. |
| 2026-11-20 | Defer optional source AI review to the persistent source Watcher | Supplied local report is invalid and ineligible despite no findings; lack of a unique native adapter before Watcher startup is a review limitation, not a passed approval or permission to create another owner. |
| 2026-11-20 | Continue with the explicitly reconciled current pack/server | Parent reconciliation and same-context bootstrap resolve the old-pack mismatch. Receipts do not grant new publication/release authority or prove host-loaded definitions/backend execution. |
| 2026-11-20 | Retain completed archival and publish the existing staged candidate | Supplied trusted-host archival/staging and final hygiene facts complete W11. The archived path is the ONLY plan; do not create an active copy or repeat archival. W12–W15 remain pending, deferred optional source AI review remains visible, and original full-lifecycle/authorized-merge authority and the no-release boundary are unchanged. |

## Risks / unknowns

- Local native proof is limited to CPython 3.15.0b3 / Windows. Other supported Python versions/platforms/free-threaded combinations were not run locally; current floor remains `>=3.10`.
- Monitoring/settrace requests each have passing outcomes, but both reports retain `backend_execution_verified=false`. Do not claim independent instrumentation/attestation of actual backend execution.
- Original-source 26-case success is characterization, not a failing-before bug proof. The two retained initial failures were new-test collection/expectation problems, not product defects repaired by the extraction.
- Optional source AI review remains incomplete: `review/local-candidate.json` has no findings but is invalid/ineligible. Actual downstream source AI/PR review belongs to the persistent Watcher/review owners.
- Production reduction and direct gates are complete as supplied; report hashes/contents and these caller-run checks were not independently revalidated or rerun by the planner.
- Main's `Branch not protected` 404 and allowed merge methods do not waive actual PR CI, review, or mergeability checks, or establish that a nonexistent PR is ready to merge.
- Clean/no-remote state was an original handoff snapshot, not a current/future guarantee. No PR/monitor/merge exists at this checkpoint; publication owners must retain actual outcomes.
- The old-pack mismatch is resolved through explicit parent reconciliation/current bootstrap, not through a new authority grant. Host-loaded definitions remain unknown in the identity diagnostic; receipts do not establish debugger execution or universal readiness.
- The actual archived plan path is `.github/plans/archived/FIX_7_DAP_THREAD_VALIDATION_PLAN.md`, the sole plan retained after caller-reported trusted-host archival. Commit/push outcomes, PR URL/head/base, persistent Watcher identity/service receipt, actual CI/review results, and merge outcome remain unsupplied. Downstream updates must use this same archived artifact and supply actual state, not reconstruct it or create an active copy.

## Learnings

- Current supplied native requirements supersede the historical `>=3.9` design statement with `>=3.10`.
- Isolated native environment recovery resolved missing pytest without replacing the selected debugger or automation environment.
- Context documentation should distinguish shared thread lookup/error behavior from handler-specific parsing, domain checks, snapshots, and completion timing.
- Safe explicit test IDs resolved Windows-invalid autogenerated quoted IDs; correcting new-test missing/null error expectations required no product parsing changes.
- Approved-feed metadata failure was recovered with isolated existing-automation-Python import-linter/grimp<3.20 execution, without feed bypass or changes to the selected debugger/original environments.
- No-findings source review is not approval when `result_valid=false` / `approval_eligible=false`; retain the limitation and downstream owner.
- Preserve useful actual validation/review lessons in future bounded checkpoints. No new docs/skills work beyond the approved `CONTEXT.md` change is authorized here.

## Next steps

1. **Owner: existing publication owner.** Publish the existing staged candidate and complete W12 under the original task authority; W11 is already complete. Include this bounded archived-plan checkpoint in the candidate without recreating an active plan. Exit: actual candidate changes are committed, push succeeds, and actual PR URL/head/base are retained with `.github/plans/archived/FIX_7_DAP_THREAD_VALIDATION_PLAN.md`. Do not infer completion from local readiness or the protection snapshot.
2. **Owner: existing persistent source PR Watcher owner.** Complete W13 through `debugpy-pr-lifecycle`. Exit: the actual PR has a persistent source-owned Watcher handoff/identity and owned lifecycle; no replacement App session or competing monitor.
3. **Owner: existing Watcher/repair/review owners.** Complete W14, including the deferred optional source AI review and actual PR CI/review/mergeability checks. Exit: actual results and any entrusted in-scope repairs are retained, unresolved findings remain visible, and no invalid local review is treated as approval.
4. **Owner: existing authorized merge/lifecycle owner.** Complete W15 only after actual PR readiness is established. Exit: explicitly authorized merge succeeds, final issue/work state and creation-owned cleanup are recorded truthfully, and remaining work/handoff are retained. No release or new lifecycle authority.

Tracking: plan-only. Beads was not requested; availability was not supplied or probed, and `bd` was not used.
