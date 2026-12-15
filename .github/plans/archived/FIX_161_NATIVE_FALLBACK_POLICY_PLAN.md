# Issue #161: Mechanism-specific native fallback policy

- **Status:** Implementation locally complete; ready for trusted PR-preparation archival. Downstream lifecycle remains pending.
- **Current phase:** Phase 4 — archive-readiness handoff. W03–W09 are locally complete within the recorded Windows/interpreter/build limits; W10 direct diff/caller review and W11 local quality/acceptance are complete. Optional source AI review failed/unavailable, not passed or approval-eligible. Required PR CI/review remains pending under W17.
- **Last checkpoint:** 2026-11-20.
- **Plan writer:** `_DebugpyPlanner` only.
- **Execution owners:** Entrusted coordinator/implementer, source review owner, trusted PR-preparation/publication owner, and source PR Watcher.
- **PR-preparation readiness:** W12 ready for trusted archival. This plan remains at its active path for the trusted owner; no archival, commit, push, PR, Watcher, required CI/review, or merge completion is recorded for W13–W18.

## Context

- **Source issue:** [microsoft/debugpy2#161](https://github.com/microsoft/debugpy2/issues/161).
- **Kind:** Feature.
- **Authority source:** `approved_handoff`.
- **Authority reference:** [Approved design artifact, revision 2](https://github.com/microsoft/debugpy2/issues/161/artifacts/1); [Finn approval](https://github.com/microsoft/debugpy2/issues/161#issuecomment-6822008713); faithful coordinator handoff of 2026-11-20 implementing that design with the full PR lifecycle previously entrusted for #7.
- **Goal:** Implement the approved mechanism-specific CPython remote-debugging opt-out policy consistently across adapter, CLI, and helpers, with truthful structured facts, focused tests, and documentation.
- **User impact:** Disabling or lacking CPython remote execution is not treated as a prohibition on native injection. Known disabled/unavailable rejection may select native continuation, and that decision must survive helper dispatch without retrying remote execution. Explicit native selection must bypass remote execution entirely.

### Scope

In scope:

- Shared classification and selection at the common PID-attach seam.
- Native-only continuation after a known disabled/unavailable rejection.
- Helper propagation, including existing elevated-helper reporting.
- Existing override semantics and original automatic-versus-explicit provenance.
- Structured failure facts and retention of original exceptions.
- Native acceptance, focused regression tests, and related documentation.
- Archive-readiness handoff, archival by its trusted owner, commit, push, PR, source Watcher, review/CI handling, and entrusted merge.

Out of scope:

- Post-scheduling recovery or another retry coordinator.
- OS permission changes, a release, an integration feature, or a new DAP capability.
- Resource-bearing coordination, fixed-backend descriptors, deadlines, cancellation, and handshake owned by #163.
- Integration validation/import-order owned by #98; backend selection cannot fix gevent patch-before-debugger startup.
- Execution/control/suspension identity owned separately by #187.
- New foreground CLI waiting or a stronger, all-mechanism opt-out policy.

### Bound continuation context

- **Worktree:** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-161-define-native-fallback-behavior-~~875419da`.
- **Existing branch:** `heejaechang-native-fallback-design`.
- **Latest clean baseline, supplied by coordinator:** `origin/main` at `4a39b8c84210bee5af53b0441d0c32d08f5015a1`.
- **Private artifacts root, supplied by the same-root host policy:** `C:\Users\hechang\.copilot\session-state\df50190f-612b-434c-9262-e22e4917b621\files`.
- **Selected interpreter:** CPython 3.15.0b3, Windows AMD64 standard build, at `C:\Users\hechang\AppData\Roaming\uv\python\cpython-3.15-windows-x86_64-none\python.exe`.
- The worktree, root binding, and selected interpreter must not be silently substituted. This is not a new-worktree request.
- **Current coordinator checkpoint:** HEAD remains `4a39b8c84210bee5af53b0441d0c32d08f5015a1` on the existing branch. Product/test/doc changes are locally implemented, but no implementation commit, push, PR, or Watcher exists yet. The original clean baseline is historical, not a claim that the current worktree has no changes.
- The full faithful #7 lifecycle, including merge, remains entrusted and unfinished. This maintenance request is content-only for the same plan, not new lifecycle authority.

## Acceptance Contract

Checked items below record only the supplied local implementation, direct diff/caller review, focused unit results, and controlled Windows CPython 3.15.0b3 DAP evidence. Unit simulations of unavailable builds/platforms or elevated-helper channels are not physical execution. These checks do not certify older-native interpreters, compiled-out CPython, free-threaded builds, Linux, macOS, elevation, a full matrix, or required PR approval/CI.

1. **Observable change:** The approved mechanism-specific policy yields consistent attach decisions and truthful diagnostics across adapter, CLI, and helpers. Native fallback remains permitted after known disabled/unavailable remote-execution rejection; explicit native selection does not attempt remote execution.
2. **Success criteria:**
   - [x] Equal shared policy inputs yield equal affected side, category, and selected action across entry points. **Evidence scope:** Shared policy/entry-point unit tests and direct caller review; final focused selectors pass under both configured Windows backends.
   - [x] Known disabled/unavailable rejection resolves to the approved native-only continuation; downstream helpers do not retry remote execution. **Evidence scope:** Unit/helper cases and controlled Windows disabled-runtime DAP cases; build/platform-unavailable and elevated cases are simulated, not physical proof.
   - [x] Trimmed `DEBUGPY_USE_INJECTION=1` directly selects native and produces zero remote-execution calls, preserving explicit-selection provenance. **Evidence scope:** Supplied zero-call unit coverage and explicit-native DAP coverage with no remotely executed bootstrap paths in native cases.
   - [x] Bootstrap/tempfile/preparation errors do not acquire CPython target opt-out facts merely because their wording resembles a backend rejection. **Evidence scope:** Operation-provenance unit tests and direct review of the adapter backend-call flags and CLI wrapper around only `sys.remote_exec`.
   - [x] Controlled real caller and target flag/environment cases are proved separately; native attach establishes an actual connection where supported. Automatic fallback and explicit native are both covered. **Evidence scope:** Selected Windows AMD64 standard CPython 3.15.0b3; caller/target environment and `-X` controls, both disabled, adapter/CLI, override/no override, target state before attach and package/engine after attach.
   - [x] When native continuation also fails, both original error causes are retained. Side, category, cause, evidence source, and identities reflect only established facts. **Evidence scope:** Supplied local error/provenance implementation, unit coverage and direct diff/caller review retaining original exceptions and known identities; not a physical OS/build failure matrix.
   - [x] Scheduling success does not introduce another retry. **Evidence scope:** Supplied tests and direct diff/caller review; no new scheduling-success recovery or coordinator.
   - [x] Documentation explains mechanism-specific permission, existing override semantics, and the limit on target-disabled provenance. **Evidence scope:** Locally completed `README.md` and `TROUBLESHOOTING.md` changes and direct doc review.
3. **Regression guard:**
   - [x] Mismatch, permission, lookup, and unclassified failures are not opt-out proof; unrelated error handling is preserved. **Evidence scope:** Focused units and direct review, not physical permission/elevation tests.
   - [ ] Older-interpreter native attach and Python >=3.10 compatibility remain intact. **Limit:** Older native interpreters were not locally run; selected-interpreter tests and scoped Pyright do not prove this compatibility criterion.
   - [x] CLI success remains scheduling-only; no new foreground waiting, post-scheduling recovery, or handshake is introduced. **Evidence scope:** Direct caller review and focused scheduling/path-selection coverage; actual DAP connections are separate evidence, not a stronger CLI success contract.
   - [x] Parent and target environments are not mutated to carry the resolved helper action. **Evidence scope:** Copied helper environment, local unit/direct review and controlled Windows caller/target cases.
   - [x] Existing elevated-helper supported reporting channels remain in use; uncertain terminal dispatch does not authorize another injection. **Evidence scope:** Direct diff/caller review and helper-channel unit simulations only; actual macOS/Linux/elevation execution remains untested.
   - [x] Original automatic-versus-explicit provenance survives helper propagation. **Evidence scope:** Local helper/path-selection units and direct caller review; no physical elevated-platform claim.
4. **Scope boundary:** No new retry/resource coordinator, OS permission change, release, integration feature, DAP capability, or changes to the separately owned #163, #98, or #187 responsibilities.

## Constraints & policies

- The common PID-attach classification/decision seam is context-free and resource-free. It may supply facts and `native-permitted`/reason to #163, but must not acquire #163's orchestration responsibilities.
- Approved revision 2 is mechanism-specific: automatic native fallback remains permitted, and trimmed `DEBUGPY_USE_INJECTION=1` directly selects native. Do not invent a stronger policy.
- Facts distinguish affected side (`caller`/`target`/`unknown`), category, disabled cause (`runtime`/`build`/`unknown`), evidence source, only known identities, and original exceptions.
- Actual backend-operation provenance is required. Similarly worded preparation, bootstrap, or tempfile errors are not CPython target evidence.
- CPython target-disabled rejection reports effective `config.remote_debug`, which also represents compiled-out support. The target's disabled cause remains unknown; do not infer runtime versus build.
- Caller-disabled and unavailable API/build/platform cases remain distinct. Do not upgrade mismatch, permission, lookup, or unclassified failures to opt-out proof.
- Preserve the original selection provenance while propagating the resolved native-only action through ordinary and elevated helpers. Do not prescribe a new transport or mutate parent/target environment.
- Keep the target's native regression harness and source-owned validation/review/publication processes. Distinguish backend-selection tests, tracing-backend observations, native-injection observations, and actual DAP connection evidence.
- Use existing test files where appropriate. If a new test file is added, update the actual explicit inventories in each applicable `full-tests*.yml`; consider the smoke-test group in `.github/workflows/ci.yml`, recording any deliberate exclusion.
- Retain actual failing and passing evidence and verify final behavior without investigative instrumentation. Use debugger inspection when the causal question requires runtime state, control flow, ordering, timing, concurrency, or competing-producer evidence.
- Preserve source attribution, Python >=3.10, unrelated error handling, and creation-owned resource cleanup.
- Only the planner edits plan content. It does not implement, run tests, operate Git, publish, discover strategy, or invoke other agents for this request.
- The target has no `.github/plans/README.md` at materialization. The installed pack's `.github/plans/README.md` supplies fallback conventions; no target policy/template file is created or replaced.
- Beads was not requested; availability was not supplied or probed. This plan is the source of truth and no Beads mirror is used.

### Lifecycle authority and archival boundary

The coordinator handoff explicitly carries the original #7 workflow, including merge, to #161. Record that entrusted scope without treating monitoring, a receipt, or an agent registration as additional authority. The source Watcher remains the sole monitoring owner.

At PR readiness, a bounded planner `UPDATE` records status, completed work, evidence, and the archive-readiness handoff only. The trusted host/source PR-preparation owner performs archival with `git mv` through the source preparation sequence and its applicable confirmation. The planner must not move, archive, or delete this artifact itself. Subsequent updates use the returned archived `PLAN_PATH`; do not create an active duplicate for CI or review follow-ups.

## Strategy

This is materialization of supplied approved decisions, not discovery or a new RCA.

### Phase 1 — Shared facts and selection

Deliver a common context-free, resource-free policy outcome with consistent side/category/action and truthful provenance. Separate caller-disabled, target-effective-disabled, unavailable, and unrelated failures. Preserve unknowns and original exceptions rather than guessing identities or target build/runtime cause.

**Exit:** Equivalent input cases agree across entry points; known rejection is distinguished from similarly worded preparation failures; explicit native bypasses remote execution.

### Phase 2 — Entry points and helper propagation

Apply the approved outcome consistently to adapter, CLI, and helper dispatch. After known disabled/unavailable rejection, the resolved native-only action survives the ordinary CLI injector and existing elevated-helper channels. Preserve original automatic-versus-explicit provenance and scheduling-only behavior.

**Exit:** Helpers cannot retry remote execution after a native-only resolution; uncertain dispatch cannot cause a second injection; parent/target environment and unrelated error behavior are preserved.

### Phase 3 — Focused proof and documentation

Cover shared inputs, operation provenance, helper continuation, explicit-native zero-remote behavior, and both retained error causes. Use controlled subprocess/DAP evidence to distinguish real caller versus target flags/environment and prove native connection success where supported. Recheck the existing focused selectors and affected older-interpreter/supported backend combinations; record actual supported and unsupported combinations rather than assuming them.

Existing baseline selectors are useful regression-placement candidates, to verify rather than mandatory implementation locations:

- `tests\tests\test_pid_attach.py`
- `tests\tests\test_attach_pid_path_selection.py`
- `tests\debugpy\server\test_attach_to_pid.py`

Document the proven mechanism-specific behavior and its provenance limits. Exact product-code locations and implementation API choices are for the implementer to verify, not directives in this plan.

**Exit:** Acceptance and regression guards have actual evidence, docs match that evidence, and newly added test files are present in applicable explicit workflow inventories.

### Phase 4 — Source review, PR preparation, and entrusted closeout

Complete source review and applicable native quality gates; resolve concrete findings and reverify affected behavior. Record a PR-ready checkpoint and archive-readiness handoff. The trusted preparation/publication owner archives the implementation plan, commits, pushes, and creates the PR. Use the existing source Watcher for CI/review/conflict handling, then execute the separately recorded entrusted merge action only after required gates and feedback are satisfied.

**Exit:** Archived plan path is retained, push and PR identity are confirmed, source Watcher ownership is recorded, required checks/review are satisfied, and the entrusted merge/closeout outcome is recorded by its actual owner.

## Work items

Statuses describe supplied evidence, not unperformed validation. No pending item is satisfied by the clean baseline alone. “Locally complete” is bounded to the evidence and limits in the current checkpoint; it does not close unrun platforms/builds/interpreters or required PR gates.

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W01 | Approved design, scope, and acceptance materialization | Complete | Coordinator / planner | Revision 2 authority, explicit lifecycle scope, and acceptance contract retained in this plan. |
| W02 | Baseline environment and focused native tests | Complete, baseline only | Coordinator / native validation owner | Supplied interpreter, policy/environment receipts, selectors, counts, and evidence limits recorded. |
| W03 | Shared classification and selection | Locally complete | Implementer | Resource-free shared outcome distinguishes side/category/cause/provenance; equal inputs agree; unknowns remain unknown. |
| W04 | Adapter and CLI policy consistency | Locally complete | Implementer | Automatic known-disabled/unavailable continuation and trimmed explicit-native behavior satisfy the shared contract without changing unrelated failures. |
| W05 | Native-only helper propagation | Locally complete; elevated paths unit-only | Implementer | Ordinary/elevated helpers preserve resolved action and original selection provenance; no remote retry, environment mutation, or uncertain-dispatch reinjection. Physical macOS/Linux/elevation remains unrun. |
| W06 | Focused policy/provenance/error regression tests | Locally complete | Implementer | Shared parity, explicit-native zero remote calls, preparation-error boundaries, and both original failure causes are proved within supplied local unit/direct review evidence. |
| W07 | Real caller/target native acceptance | Locally complete, Windows CPython 3.15.0b3 only | Implementer / native validation owner | Separate flag/environment subprocess cases prove actual connection success where supported for automatic and explicit native. |
| W08 | Native regression and compatibility verification | Locally complete, selected matrix only; older-native unrun | Implementer / native validation owner | Focused selectors rechecked after changes under configured monitoring/settrace; actual results and untested interpreter/build/platform limits recorded. Older-native/Python >=3.10 compatibility is not claimed. |
| W09 | Documentation and test inventory updates | Locally complete | Implementer | Docs state mechanism-specific permission and target-cause limits; no new test file, and existing explicit workflows already select the changed test files. |
| W10 | Source code review and finding disposition | Complete, direct diff/caller review; optional source AI failed/unavailable | Coordinator / implementer; source AI review owner for attempted optional review | Complete actual product/caller/test/doc diff and review rules read; local issues corrected and final focused behavior reverified. Optional AI result is invalid and not approval-eligible; required GitHub review remains W17. |
| W11 | Applicable quality gates and PR-readiness checkpoint | Complete, local quality/acceptance only | Coordinator / implementer | Implementation, selected acceptance/regressions, docs, direct review, passed local gates, retained failures, and remaining limits accurately recorded. No full typecheck/build or required PR CI/approval claim. |
| W12 | Archive-readiness handoff | Ready for trusted PR-preparation archival | Coordinator / planner | This bounded UPDATE records readiness and hands off archival; planner changes content only and leaves this artifact in place. Actual archival remains W13. |
| W13 | Final plan archival | Pending | Trusted host / source PR-preparation owner | Source preparation sequence archives with `git mv`; final archived `PLAN_PATH` is returned and becomes the update target. |
| W14 | Final implementation commit | Pending | Entrusted Git/publication owner | Approved implementation/tests/docs and finalized archived plan are committed; actual commit identity is recorded. |
| W15 | Push and remote verification | Pending | Entrusted Git/publication owner | Push succeeds and committed branch state is confirmed up to date with its intended remote; failures are repaired within entrusted scope. |
| W16 | Pull request creation | Pending | Source publication owner | Actual PR URL/number and head/base identities are recorded with implementation summary, validation evidence, and remaining limits. |
| W17 | Source Watcher and CI/review/conflict handling | Pending | Source PR Watcher / assigned repair owners | Entrusted Watcher identity and actual state are recorded; required PR CI, GitHub review/approval and feedback are satisfied without a second monitor/controller. Failed optional local AI review is not approval evidence. |
| W18 | Entrusted merge and closeout | Pending | Entrusted merge owner / coordinator | Explicitly entrusted merge action completes after required gates; actual merge, issue status, and creation-owned cleanup/handoff are recorded. No release. |

## Investigation log

### 2026-11-20 — Coordinator-supplied baseline checkpoint

The following facts and receipt hashes come from the approved handoff. The planner did not run these commands, rerun tests, inspect debugger state, or independently verify the receipt hashes.

| Observation | Recorded result / evidence | Limit |
| --- | --- | --- |
| Clean implementation baseline | `origin/main` `4a39b8c84210bee5af53b0441d0c32d08f5015a1`, existing `heejaechang-native-fallback-design` branch/worktree | Supplied clean-baseline observation, not a new Git operation by the planner. |
| Native binding / policy recovery | Initial binding rejected updated target policy. Supported `debugpy_session_policy` captured/read a fresh same-root operation registry at this revision; catalog, target reads, requirements, test preparation, and native pytest subsequently succeeded. Policy SHA256: `0242c8412dfeef9aed0589dfa354fb77a56debd7f9728e7bd13068b699c7030c`. | No App/MCP restart or replacement service; does not establish host-loaded definitions or whole-toolset readiness. |
| Selected debugger interpreter | CPython 3.15.0b3 Windows AMD64 standard build at the path in bound continuation context | Interpreter selection is not tracing/native-injection proof. |
| Native test environment preparation | Missing pytest confirmed; source uv environment preparation passed. Receipt: `native-fallback-validation-env\environment.json`; SHA256: `731f1a6effd212bfe94867d8841ee0f0372682a6b0951846d33b644e23e7b1f2`. | Preparation receipt, not behavior acceptance. |
| Actual focused native pytest | Selectors: `tests\tests\test_pid_attach.py`, `tests\tests\test_attach_pid_path_selection.py`, `tests\debugpy\server\test_attach_to_pid.py`. **106 passed, 1 skipped, 0 failed/errors.** Receipt: `native-fallback-baseline\tests.json`; SHA256: `9d2c35f1089a93d71a861116c7697de4413c4eac03f99041bd22ba4683521ed7`. | Configured backend **default**. This selection does not prove tracing-backend or native-injection behavior, caller/target controls, or actual connection success. |
| Implementation/publication state | No product changes, commits, pushes, PRs, or Watcher existed at baseline | Implementation, source review, PR readiness, and downstream lifecycle remain pending. |

Receipt paths are relative to the private artifacts root. The exact test invocation was not supplied beyond selectors and configured default backend; do not invent it.

### 2026-11-20 — Plan materialization

- Materialized the approved handoff and acceptance contract without implementation, tests, Git, publication, discovery, or child agents.
- Used the installed pack's fallback plan conventions because the target plan and target plan README did not exist.
- Retained baseline results separately from pending feature proof; no failed-then-passing feature evidence or native acceptance is claimed.

### 2026-11-20 — Coordinator-supplied local implementation and archive-readiness checkpoint

This checkpoint records the bounded supplied facts, not independent product/test execution by the planner. The preceding baseline/materialization entries remain historical. All supplied report hashes below are retained as supplied, not independently recomputed by the planner.

#### Local implementation, documentation, and adaptations

- Implemented immutable `RemoteExecFacts` and `PidAttachDecision`, plus `resolve_pid_attach_action`, in resource-free `common.pid_attach`. Mechanism-specific native permission remains true without granting OS/access/safe-initialization authority. Caller runtime-disable, target effective-disable/cause unknown, caller build/platform unavailability, mismatch, permission, unknown and preparation failures remain distinct; original exceptions and only known identities are retained.
- Adapter, CLI, and helper use the same seam. Adapter flags actual backend calls; CLI wraps only `sys.remote_exec` itself so preparation failures do not gain target evidence. Known disabled/unavailable rejection selects native through a copied helper environment; parent and target remain unchanged. Original automatic-versus-explicit provenance and the ordinary failure pipeline are retained. Trimmed explicit `DEBUGPY_USE_INJECTION=1` makes zero remote calls.
- The macOS adaptation remains in the existing captured helper channel: `osascript` cannot propagate Python exit status, so native-only selection is a final structured stdout record validated after any startup prelude. Exit 0 without recognized scheduling output is failure, never scheduling success; original diagnostics remain. Unknown terminal dispatch does not start another injection. This is implementation/direct review and unit-channel evidence, not actual macOS/elevation execution.
- No new scheduling-success retry, #163 coordinator, CLI wait, DAP capability, OS permission, or debugger timeout change was made.
- Changed product files only: `src\debugpy\common\pid_attach.py`, `src\debugpy\adapter\servers.py`, `src\debugpy\server\attach_to_pid.py`.
- Changed existing test files: `tests\tests\test_pid_attach.py`, `tests\tests\test_attach_pid_path_selection.py`, `tests\debugpy\server\test_attach_to_pid.py`, `tests\debugpy\test_remote_exec_attach.py`. No new test file; existing explicit workflows already select these files.
- Changed docs: `README.md`, `TROUBLESHOOTING.md`. No workflow, native C/binary, pack/version/lock/release changes; the target version is dynamic.

#### Actual controlled DAP observations

- Real caller and target environment and `-X` controls were exercised separately, including both disabled, override/no override, adapter and CLI, on the selected Windows AMD64 standard CPython 3.15.0b3.
- Target reports actual remote-enabled state before attach, and package and engine class after attach. Native cases have no remotely executed bootstrap paths. Breakpoints, variables, step-in/out/next and live disconnect work; remote stepping is preserved.
- These DAP assertions distinguish actual connection/debugging evidence from CLI scheduling-only success and from the generic runner's backend-verification flag. They do not extend the result to unrun interpreters/builds/platforms.

#### Final selectors used for each configured backend

- `tests\tests\test_pid_attach.py`
- `tests\tests\test_attach_pid_path_selection.py`
- `tests\debugpy\server\test_attach_to_pid.py`
- `tests\tests\test_attach_pid_bootstrap.py`
- `tests\tests\test_pid_injection.py`
- `tests\debugpy\test_remote_exec_attach.py::test_attach_pid_remote_debug_disabled`
- `tests\debugpy\test_remote_exec_attach.py::test_attach_pid_remote_exec_stepping`

The selectors and results are supplied; full launcher commands and identifiers for earlier unnamed reports were not supplied and are not reconstructed here.

#### Retained failed and passing validation reports

| Attempt / observation | Actual supplied result / evidence | Interpretation / limit |
| --- | --- | --- |
| Initial unit attempt | Failed because of a misplaced provenance variable and four mock traceback setups; corrected before later passing runs. Earlier failing evidence retained by coordinator; exact report path/hash not supplied. | A real failed attempt, not passing evidence. |
| Initial DAP node selection | Wrong node lacked the `program-` harness prefix and collected 0. Actual IDs were discovered with collect-only and selection corrected. Exact earlier report path/hash not supplied. | Zero collection is not a passing acceptance run. |
| Final monitoring cell | `native-fallback-final-matrix\windows-monitoring\1\tests.json`; SHA256 `9ca8653b9b2b5b957cfe0e4415e0e95b7a70da903c5f4199c731b16b9c446f07`. **198 passed, 1 skipped, 0 failed/errors; 199 cases.** Owner-inclusive elapsed **115.6 s**. | Final selected Windows monitoring result, not a full platform/interpreter matrix or benchmark. |
| Combined final matrix, original settrace cell | Exceeded its declared default **300 s** during the final control scenario after earlier cases passed. Failed/unverified report retained; exact report path/hash not supplied. | Validation-tool budget failure, not a debugger attach timeout change or a demonstrated code hang. This attempt remains failed/unverified despite the later retry. |
| Ownership/cleanup after that budget failure | Exact runner **44216**, last registered owned target **70204**, adapter **4796**, and runner children were checked and no longer existed. | No executable-name kill, unrelated cleanup, or inferred code-hang claim. |
| Retry of only failed settrace cell | Justified **600 s** budget. `native-fallback-final-settrace\windows-settrace\1\tests.json`; SHA256 `124e0bf4a73eb2c35502eb2957c4fe032f85df0e6efe194b24e88fc8854fce53`. **198 passed, 1 skipped, 0 failed/errors; 199 cases; cleanup_verified=true.** Elapsed **377.7 s**. | Separate successful bounded retry; does not erase the original failure or establish benchmark/full-matrix/release readiness. |
| Retry matrix receipt and final-source identity | `native-fallback-final-settrace\matrix.json`; SHA256 `0d59b16a9f573ea0d54cf9ecba12c2be696f76e3dc915209cb980ca208c90f91`. Matching final source fingerprint `23ec9b12a6d1e0f7c6985b06da701520336033cadcf62c007597ccbcd18e7927`; case SHA256 `119c8d13d120c1668bd92be849f5b9a880f973f41bd58232bd581920f92326d2`; 199 cases in each final backend selection. | Generic tool reports `backend_execution_verified=false`; DAP tests themselves assert actual target engine classes. Do not silently turn the generic flag into verified=true. |

The selected interpreter and existing `native-fallback-validation-env` receipt are unchanged. Older native interpreters, compiled-out CPython, free-threaded builds, and actual Linux/macOS/elevation were not locally run. Unit simulation is not physical proof. Required PR CI/review is still pending.

#### Local quality and review

| Observation | Actual supplied result / evidence | Limit |
| --- | --- | --- |
| Repository Ruff | Locked pack `check.py ruff check --no-cache .` passed over the full repository. | Caller execution; planner did not run checks. |
| Diff whitespace check | `git diff --check` passed. | Caller execution; planner did not operate Git. |
| Shared-seam scoped typecheck | `common.pid_attach` scoped Pyright with actual pyproject/native Python through isolated uv recovery passed: **0 errors, 0 warnings, 0 informations**. Missing tools were probed before recovery; original environment unchanged. | No whole-project typecheck or distribution build claimed. |
| Direct local review — W10 | Complete actual product/caller/test/doc diff and review rules were read. Direct review and native acceptance are complete; corrected local issues are followed by the final passing selected tests above. | Direct review, not a source AI pass or actual required GitHub approval. |
| Optional source AI review | Source `ReviewService.ai_review_local`, `native-fallback-review.json`, failed before review: **“Start and retain the exact source Watcher; no unique native adapter is available”**. `result_valid=false`; `approval_eligible=false`. | Failed/unavailable, not passed or approval-eligible. No duplicate review/monitor bypass; required PR review remains W17. |
| Publication preparation state | PR template absent in tracked inventory and `.github\PULL_REQUEST_TEMPLATE`. No commit/push/PR/Watcher yet. | W13–W18 remain pending. Local readiness is not publication or lifecycle completion. |

### 2026-11-20 — Same-plan bounded maintenance and policy recovery

- Original plan materialization was by the designated `_DebugpyPlanner`. A sync update failed at stale bootstrap without edits; sync follow-ups were refused by `write_agent`. This retained writer is used only for bounded maintenance of the same plan.
- Caller supplied the parent fresh-policy receipt `native-fallback-implementation-policy-refresh.json\policy.json`, SHA256 `67ddc0aab48158357dd777036acf9de4772dd50180bd78c02448726fa3542cf4`, and policy `native-sessions\1f80d7ec80cf4278bf719fd1b1faeea8\root-policy.txt`, SHA256 `0242c8412dfeef9aed0589dfa354fb77a56debd7f9728e7bd13068b699c7030c`. These receipts are not permission or proof of current host-loaded definitions.
- This planner attempted one exact same-root `debugpy_bind_session`; it reported stale policy. The supported `debugpy_session_policy` then captured a fresh same-root operation registry. The complete returned policy was read through MCP `read_file(root='artifacts')`, with the worktree, private artifacts root and `microsoft/debugpy2` context matching this plan.
- Current maintenance capture: `native-fallback-plan-update-policy-refresh.json\policy.json`, SHA256 `b2b2c50cea696591c2dd1665cd1a9210bbe4de9a619e613fdc20793c52176ff5`; policy `native-sessions\530576850ac34544950efec31fa8ec13\root-policy.txt`, SHA256 `0242c8412dfeef9aed0589dfa354fb77a56debd7f9728e7bd13068b699c7030c`. Scoped MCP reads subsequently succeeded. No repeated bind, MCP restart/rebind, host-definition refresh, alternate checkout, shell-write bypass, or replacement controller was used.
- Actual `debugpy_toolset_identity` receipt: `native-fallback-plan-update-toolset-identity.json`, SHA256 `423fd8e9e77645df4e704d5f507dfad6579df3942a6565ab0874bc3c6229ac5a`. No export report supplied; host-loaded agent/skill content remains unknown. Source/disk/running-MCP observations do not prove host-definition loading or debugger execution.
- The target plan README remains absent; the installed pack fallback conventions were read. This UPDATE changes the existing plan content only; it performs no implementation, tests, Git, archival, publication, discovery, or child-agent work.

### Remaining execution / evidence limits

- The older-native/Python >=3.10 regression checkbox remains open: older native interpreters were not locally executed.
- Compiled-out CPython, free-threaded builds, actual Linux/macOS/elevation and physical build/platform-unavailable cases remain unrun; unit simulations do not fill those limits.
- Final focused monitoring and settrace runs passed separately for the selected Windows standard CPython 3.15.0b3 and matching source/case fingerprints. The original combined-matrix settrace budget failure remains retained as failed/unverified.
- The generic backend-verification flag remains false; actual engine-class DAP assertions are separately recorded. No benchmark, exhaustive matrix, whole-project typecheck, distribution build, or release claim.
- Optional source AI review failed before review and is unavailable/not approval-eligible. Actual required GitHub review/approval and PR CI remain pending under W17.
- Archival, commit, push, PR identity, source Watcher ownership/state, required gates and entrusted merge/closeout remain W13–W18, pending execution by their actual owners.

## Decisions

Dates below are checkpoint dates for supplied decisions, not independently established approval timestamps.

| Date | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-20 | Implement approved design revision 2: mechanism-specific opt-out, automatic native fallback permitted, trimmed explicit-native override direct to native. | Approved artifact, Finn approval, and faithful coordinator handoff; no stronger policy. |
| 2026-11-20 | Retain side/category/cause/source/known identities/original exceptions with actual backend provenance. Target-effective-disabled cause remains unknown. | Effective `config.remote_debug` also represents compiled-out support; wording alone is not target evidence. |
| 2026-11-20 | Propagate resolved native-only action through helpers while preserving original selection provenance. | Existing ordinary CLI injector can otherwise retry remote execution; no parent/target environment mutation or new uncertain-dispatch injection. |
| 2026-11-20 | Keep the shared seam context-free/resource-free and leave #163, #98, and #187 responsibilities separate. | Approved coordination, integration/import-order, and identity boundaries. |
| 2026-11-20 | Continue in the existing bound worktree/branch from the supplied clean baseline. | Same-root constraint; no new worktree or replacement service. |
| 2026-11-20 | Treat baseline pytest as a baseline only, not native/tracing/DAP acceptance. | Supplied configured-default result explicitly limits that claim. |
| 2026-11-20 | Retain full entrusted #7-style lifecycle for #161, including merge; archive through the source preparation owner and monitor through the source Watcher. | Explicit coordinator handoff; planner authority remains editorial only and monitoring does not itself authorize merge. |
| 2026-11-20 | Retain the macOS native-only selection record in the existing captured helper stdout channel, validated after startup prelude; exit 0 without recognized scheduling output is failure. | Caller-supplied adaptation: `osascript` does not propagate Python exit status. No new transport or uncertain-dispatch injection; physical macOS/elevation proof not claimed. |
| 2026-11-20 | Retry only the failed settrace selection with a justified 600 s validation budget, retaining the original 300 s failure. | Caller-supplied executed recovery; final retry passed in 377.7 s. Validation-tool budget is not a debugger attach limit or code-hang diagnosis. |
| 2026-11-20 | Record W03–W09 locally complete, W10 direct review complete, W11 local quality/acceptance complete, and W12 ready for trusted archival, with explicit untested limits. | Supplied implementation, final focused reports, DAP observations, docs and local checks; no full matrix or older-native/build/platform certification. |
| 2026-11-20 | Record optional source AI review as failed/unavailable and not approval-eligible; leave required GitHub review/CI under W17 and W13–W18 pending. | Actual failed ReviewService result and no PR/Watcher yet; no duplicate service or approval bypass. |

## Risks / unknowns

- Local operation provenance and helper propagation are implemented and covered by the supplied focused tests/direct review; physical macOS/Linux/elevation and unavailable-build/platform behavior remain unrun.
- The target's runtime-versus-compiled-out disabled cause is intentionally unknown, not a missing fact to guess.
- The selected Windows AMD64 standard CPython 3.15.0b3 monitoring/settrace results do not establish older-native, Python >=3.10, compiled-out, free-threaded, or exhaustive platform/interpreter compatibility.
- Separate real caller and target controls are locally proved on the selected Windows build only; simulation or interpreter selection is not physical proof elsewhere.
- Successful scheduling is not successful connection and does not establish safe post-scheduling recovery.
- Existing elevated dispatch uncertainty must remain visible through supported reporting; it is not permission to inject again. The macOS adaptation has unit/direct review evidence, not physical execution.
- The original settrace budget failure is retained as failed/unverified; the separate passing retry does not justify inferring a product hang or performance result.
- Policy recovery receipts do not prove host-loaded agent/skill freshness or whole-toolset readiness. Preserve same-root continuity without claiming a restart/replacement.
- Optional source AI review failed/unavailable before review, with invalid/not-approval-eligible result. Direct review/local acceptance do not satisfy required GitHub approval or CI.
- Actual archival, Git publication, PR/Watcher identity/state, required CI/review/conflict handling and entrusted merge remain pending. No whole-project typecheck, distribution build, benchmark, full matrix or release is claimed.

## Learnings

Local implementation/docs and the supplied checkpoint record these distinctions; retain them through downstream review without extending the evidence scope:

- CPython remote-debugging opt-out concerns its mechanism, not every attach mechanism.
- Target-effective `config.remote_debug` cannot distinguish runtime disabling from compiled-out support.
- Backend-operation evidence must remain distinct from bootstrap/tempfile/preparation errors.
- Native-only helper continuation and original automatic-versus-explicit provenance are separate facts that both need preservation.
- Scheduling-only CLI return and #163's future coordination/handshake responsibility must not be conflated with connection success or recovery.
- Backend selection does not repair gevent import-order integration.
- A helper's exit 0 alone is not scheduling evidence when the existing macOS `osascript` channel cannot propagate Python exit status; preserve the structured final record and original diagnostics.
- Keep validation-tool budget failures separate from debugger attach limits and retain failed attempts alongside bounded passing retries.

## Next steps

1. **Trusted host / source PR-preparation owner — W13:** Follow the entrusted source preparation sequence, staging the exact currently untracked `.github\plans\FIX_161_NATIVE_FALLBACK_POLICY_PLAN.md`, then archiving with `git mv` to `.github\plans\archived\FIX_161_NATIVE_FALLBACK_POLICY_PLAN.md`. Verify old path absent/new path present and perform final candidate checks. **Exit:** Actual archival confirmed and returned archived `PLAN_PATH` retained as the only future update target; this planner has not moved the file or created an active duplicate.
2. **Entrusted Git/source publication owner — W14–W16:** Commit the exact implementation/tests/docs and finalized archived plan, push and verify the intended remote, then create the PR within the already entrusted lifecycle. Preserve final report identities, the failed-then-passing settrace history, optional AI failure and untested limits in preparation. The supplied tracked inventory and `.github\PULL_REQUEST_TEMPLATE` have no PR template. **Exit:** Actual commit identity, successful remote verification, PR URL/number and head/base identities returned; no inferred publication completion.
3. **Source PR Watcher / assigned repair owners — W17:** Start and retain the exact source Watcher for the actual PR, record its identity/state, and satisfy required PR CI, GitHub review/approval and any feedback/conflicts through their source owners. Do not bypass the unavailable optional local AI review with a duplicate review/monitor. **Exit:** Actual required checks/review/feedback satisfied and source ownership recorded; local direct review and failed AI result are not substituted for PR approval.
4. **Entrusted merge owner / coordinator — W18:** Execute the explicitly entrusted merge only after required gates and feedback are satisfied; record actual merge, issue status and creation-owned cleanup/handoff. **Exit:** Actual entrusted closeout recorded; no release or unrelated cleanup.

For every later checkpoint, supply bounded facts and operations to `_DebugpyPlanner` and reuse this plan, or its archived path after source-owned archival. W13–W18 remain pending until their actual execution results are supplied.
