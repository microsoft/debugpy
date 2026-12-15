# Issue #98: gevent configuration alignment

**Status:** Implementation archived by the trusted host; W2–W9 complete within the evidence limits below. After-archive final candidate checks passed. Not committed, pushed, or published.
**Current phase:** W10 in progress, awaiting commit/rebase/push/PR; W11 pending.
**Checkpoint date:** 2026-12-01.
**Writer:** `_DebugpyPlanner`; subsequent changes use bounded planner updates.

## Context

- Issue: [microsoft/debugpy2#98](https://github.com/microsoft/debugpy2/issues/98).
- Authority: [artifact 1, accepted current revision 3](https://github.com/microsoft/debugpy2/issues/98/artifacts/1), dated 2026-11-20; [acceptance comment](https://github.com/microsoft/debugpy2/issues/98#issuecomment-6848133892); and the caller-supplied original-user-approved DebugpyCode handoff.
- Local authority captures: `issue98-implementation-current.json` and `issue98-artifact-implementation-current.json` in the private artifact directory below. The supplied handoff reports identical revision 3 in both; the artifact's design body was read for this materialization.
- Goal/user impact: remove the misleading gevent enable path while retaining real supported gevent debugging. Obsolete DAP enable requests receive actionable errors before startup; omission/exact false remains compatible. Application-owned environment values and shipped GUI functionality remain intact.
- Remaining scope is **gevent only**. [Qt/GUI PR #285](https://github.com/microsoft/debugpy2/pull/285), closing [#210](https://github.com/microsoft/debugpy2/issues/210), is delivered behavior to preserve, not work to replace.
- This planner assignment authorizes only this existing archived plan file. Never recreate the active plan. It does not authorize planner discovery, delegation, implementation, tests, Git, publication, monitoring, or archival.

### Resume identity and preserved work

| Item | Supplied state |
|---|---|
| Workspace | `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-98-align-optional-integration-config~~601f0f9b` |
| Private artifact directory | `C:\Users\hechang\.copilot\session-state\af135786-a321-4d19-8429-4be35e38bdf3\files` |
| Branch | `heejaechang-optional-integration-configuration` |
| Current HEAD / verified clean comparison base | `de0f1a71de971dc3a383c91b434dd6b8478a89b3` |
| Current candidate | All 11 gevent-only implementation/test/documentation files remain uncommitted and identical to the successful source review. After-archive final native/quality checks passed; no product commits, push, or PR yet. |
| Authoritative plan | `.github/plans/archived/FIX_98_GEVENT_CONFIGURATION_PLAN.md`. Trusted host staged the authorized untracked active plan, then used `git mv` to archive it. At archival, before this bounded content update, the Git blob was identical; active `.github/plans/FIX_98_GEVENT_CONFIGURATION_PLAN.md` was verified absent with no duplicate. |
| Selected interpreter base | `C:\Users\hechang\AppData\Roaming\uv\python\cpython-3.14-windows-x86_64-none\python.exe` |
| Prepared test executable | `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-fcf59e6dcf69a3e9\Scripts\python.exe` |
| Historical checkpoint | Local-only stash commit `1ce04d747e8b34bc88078011f44e07cfb5450019`, named stash and `refs/heads/local-recovery/issue-98-stale-20261111` |
| Checkpoint receipts | `issue98-stale-checkpoint-before.json`, `issue98-stale-checkpoint-verified.json` |

The parent reports that the historical 11-file patch and untracked old plan were preserved exactly, with all 12 Git object hashes verified. That checkpoint is not an ancestor of the publication branch. **Do not apply or push it wholesale.** The exact old plan remains only in the checkpoint; this archived plan follows current revision 3, not the superseded blanket Qt rejection. Check the eventual candidate against the accepted current design.

The separate clean-base comparison described below restored all 12 current candidate Git object hashes exactly. Only its temporary candidate stash was dropped; the original historical stash remains preserved. These are distinct recovery events, not publication ancestry.

## Constraints & policies

- Use the existing API/CLI, adapter, launcher, resident-server, native regression, review, publication, and source PR Watcher owners. Do not introduce a competing dispatcher, integration framework, controller, monitor, capability, registry, framework import, or persistent integration state.
- Preserve `GUI_OPTIONS`, `validate_gui_option`, existing defaults/overrides, target-side dependency checks, and runtime hooks. Supported `qt` values remain `none`, `auto`, `pyside6`, `pyqt6`; `guiEventLoop` remains `none`, `qt`, `qt6`, `tk`, `matplotlib`, including the existing alias and support limits.
- Keep field validation pure and narrow. Preserve message-associated errors, single-response ownership, unrelated request fields, ordinary/noDebug behavior, and existing initialization/resource ownership.
- Use existing test files. The target policy requires any new test file to be listed in each applicable explicit `full-tests*.yml` group and considered for smoke coverage; this approved work avoids new files.
- Preserve existing synchronization/xdist grouping, native-housekeeping assertions, process-owned primitives, and lifecycle cleanup. No unpatching, primitive recapture, framework repair, or recovery after partial initialization.
- Use supported native environment preparation, not manual pip installation. Keep selected debugger interpreters and automation environments separate. Report skips, timeouts, missing dependencies, and unsupported combinations honestly.
- Behavioral changes require actual native evidence. Use runtime inspection when ordering, runtime state, concurrency, or competing producers cannot be established by the focused proof; verify again without investigative instrumentation. Do not invent a feature failing-before requirement or treat source inspection as runtime proof.
- Parent's original entrusted scope includes implementation, tests, native review, commit, push, PR, and one persistent source PR Watcher through CI/review/conflict follow-up. It excludes merge/auto-merge and assignee changes. This materialization does not expand that authority.
- Keep private debugpy2 source/evidence private. No release, public debugpy publication, unrelated issue closure, or application of the historical patch is authorized here.

### Policy and runtime continuity

The supplied fresh same-root policy was read from `native-sessions\7f93b67cb07141a0b24e5f304c1f5183\root-policy.txt`. Its caller-supplied SHA256 is `42aba6aa8ca73820620d09e1d5f7ddf786f2d63bd6777310aa73d5d21c93eae4`; capture receipt: `policy\fresh-issue98-current-main-20261201\policy.json`. The target had no `.github/plans/README.md` at materialization, so the installed pack's plan conventions were used.

The old MCP object still rejects `Session policy changed` and is **not reconnected or rebound**. The parent recovered native operations through the documented same-root installed-pack `run.py` path, including environment preparation and dedicated source review, without pack edits or a replacement controller. These fresh same-root source calls are not an MCP reconnect. The exact installed pack is `C:\Users\hechang\.copilot\installed-plugins\_direct\profile-plugin-953131fa`. This bounded update uses ordinary file reads and `apply_patch`; it does not reconnect the MCP server or execute engineering work. The complete same fresh policy was read through normal `view`; its pack and target roots match the supplied roots. The target plan README remains absent and installed-pack conventions apply.

## Acceptance Contract

**Acceptance status, supplied by the parent:** the candidate self-check satisfies every caller-referenced `artifact3` acceptance criterion within the empirical limits recorded below. Checked items do not claim a full suite, platform/interpreter/backend matrix, optional-GUI-package coverage, or final-SHA publication validation.

1. **Observable change**: Debugpy no longer presents a misleading gevent enable switch or synthesizes its environment variable. Legacy compatible DAP input still starts normally; unsupported enable requests fail clearly before startup side effects.
2. **Success criteria**:
   - [x] API and CLI `gevent` configuration remains unsupported for both true and false through the existing unknown-property behavior. The stale API gevent TODO is removed without adding an inert property.
   - [x] DAP launch and attach accept omission and exact Boolean false. Null, true, numeric zero/one, strings, arrays, objects, and all other non-Boolean-false supplied values are rejected.
   - [x] Equivalent rejection/acceptance is exercised at direct launcher and resident startup boundaries, not only through adapter commands.
   - [x] Invalid input produces the existing message-associated invalid-argument response before mode/profile latching, acquisition, spawning, scheduling/injection, bootstrap resources, or `initialized` events. No duplicate response is introduced.
   - [x] A valid subsequent request succeeds after pre-acquisition validation rejection. This does not promise retry after resources or partial initialization exist.
   - [x] The launcher no longer automatically assigns `GEVENT_SUPPORT=True`. Independently supplied application/parent values survive unchanged under existing environment precedence and Windows case rules.
   - [x] Default serialized `gevent:false` continues to work; retain it or provide explicit compatibility coverage if redundant fixture state is removed.
   - [x] Existing real gevent breakpoint/continue/completed-work and disconnect/reattach/native-housekeeping scenarios pass without legacy true configuration or test-written enable environment setup. Their assertions and grouping remain intact.
   - [x] A focused positive API-order scenario completes the existing runner/`debuggee.setup` listen/connect startup **before** `patch_all`. Bare `import debugpy` is not counted as startup.
   - [x] The explicit patch-before-initialization attach-API exclusion remains. Tests/docs do not claim a runtime recovery path.
   - [x] README explains the absence of an enable switch, migration from obsolete true, process initialization before monkey-patching, bare-import insufficiency, and actual tested backend/dependency limits.
3. **Regression guard**:
   - [x] Preserve shipped Qt/GUI options, defaults, explicit `none` overrides, API/CLI/DAP paths, target-side checks, hooks, and README GUI section.
   - [x] Preserve ordinary debugging, unrelated fields, noDebug behavior, existing error/response ownership, and process-owned native primitives.
   - [x] Record focused boundary/API/CLI results, real gevent results under monitoring and forced settrace on an available supported GIL interpreter, directly affected GUI regression results with honest optional-package skips, and configured package-import/lint results.
4. **Scope boundary**: No blanket Qt/GUI rejection, narrowing to `none`, new Qt binding/event mode, API gevent key, runtime toggle, pydevd port, greenlet scheduling/identity, targeted Pause, whole-request schema, attach authorization/retry redesign, arbitrary monkey-patch recovery, or performance/full-matrix promise.

## Strategy

The following phases retain the approved handoff; they are not discovery or a new strategy. Phases 1–4 are complete within the recorded scope and coverage limits. Phase 5 is in progress: trusted-host archival and after-archive scoped candidate checks are complete; commit/push/PR and monitoring remain pending.

1. **Retain current authority and recover native preparation.** Preserve the isolated historical checkpoint, current revision 3, exact task roots, and current ownership. Parent recovered the selected-interpreter identity failure through the supported environment owner using the observed provisioned uv alias; original environments were not mutated.
2. **Deliver the bounded configuration/environment cleanup together.** Extend or rename the existing narrow common validation and existing adapter/launcher/resident startup calls. Preserve GUI checks and all existing owners. Keep API/CLI gevent unsupported, remove the stale TODO, and remove only automatic launcher environment synthesis.
3. **Adapt existing regressions and documentation.** Cover both DAP commands and direct boundaries, strict types, acceptance/retry, environment ownership, real gevent scenarios, and genuine API-before-patching startup. Document only the supported contract and evidenced combinations.
4. **Obtain native evidence and source review.** Parent runs the focused validation below, obtains source design/code review, fixes actionable findings, and reruns the affected proof. Record actual commands, results, versions, backends, artifacts, and remaining limits via bounded planner updates.
5. **Preparation/publication handoff.** The trusted native preparation owner has archived the plan and completed after-archive final native/quality checks. Parent retains commit/rebase/push/PR ownership. Preserve any actual PR template and one versioned Agent assessment tied to the exact final SHA; no repository PR template was found. After publication, hand off to one persistent source PR Watcher and its detail canvas; CI/review/conflicts remain separate from implementation closeout. Never merge.

### Supplied navigation pointers — verify during implementation

These are authority-supplied locations/symbols to verify against the current checkout, not independent planner findings or an instruction to follow guessed implementation details.

| Layer | Supplied pointer and required outcome |
|---|---|
| Shared configuration | `src/debugpy/common/configuration.py`: narrow named-field checks; preserve delivered GUI validation. |
| Adapter startup | `src/debugpy/adapter/clients.py`: existing launch/attach boundaries reject before startup side effects. |
| Launcher | `src/debugpy/launcher/handlers.py`: existing boundary validation and removal of automatic environment synthesis only. |
| Resident startup | `src/debugpy/server/adapters/_core.py`: existing direct startup boundary and response ownership. |
| API/CLI owner | `src/debugpy/server/api.py`: keep the gevent-free schema and remove stale TODO; preserve CLI conversion ownership. |
| PID normalization, confirmed by supplied implementation | `src/debugpy/server/attach_to_pid.py`: uses the same narrow integration validation; no new startup/control path. |
| Approved regression placement | Extend `tests/debugpy/test_api.py`, `tests/debugpy/server/test_cli.py`, `tests/tests/test_adapter_clients.py`, and `tests/debugpy/test_gevent.py`; no new test files. |
| Preserved regression surface | Directly affected Qt/GUI tests, including the supplied `tests/debugpy/test_gui.py` pointer; do not replace supported-mode tests with rejection tests. |
| User documentation | Existing README gevent guidance; preserve the shipped GUI section. |

## Work items

Statuses below record parent-supplied implementation and evidence, not planner execution. W2–W9 are complete within the documented empirical limits. W10 is in progress: after-archive final candidate checks passed, while commit/rebase/push/PR remain pending. W11 remains pending.

| ID | Deliverable | Status | Owner | Exit criteria |
|---|---|---|---|---|
| W1 | Record current authority and safe recovery context | Done: parent-supplied preservation; plan materialized | Parent / planner | Revision 3, roots/base, checkpoint identity, prohibitions, and pending evidence are resumable here. |
| W2 | Recover supported native test environment | Done; alias recovery and integrity/cleanup verified | Parent / supported environment owner | Supported isolated preparation passed on CPython 3.14.6 GIL Windows AMD64; pytest 9.2.0, gevent 26.9.0, greenlet 3.5.6 recorded. Earlier preparation failure remains in the log. |
| W3 | Align narrow startup validation and API/CLI contract | Done | Parent / implementer | Shared `validate_integration_options` rejects every supplied value not identical to Boolean false at broker/launcher/resident/PID-normalization callers; GUI checks and API/CLI unknown-property behavior remain unchanged; stale TODO removed. |
| W4 | Restore launcher environment ownership | Done | Parent / implementer | Only automatic `GEVENT_SUPPORT=True` synthesis removed; app/parent values, Windows case/delete precedence, and existing ownership preserved. |
| W5 | Extend existing regression coverage and real gevent fixtures | Done | Parent / implementer | Four approved existing test files cover both API/CLI Booleans, both DAP commands, direct boundaries, malformed/omitted/false values, noDebug, environment ownership and retry. Real gevent assertions/grouping retained; actual listen/connect completes before `patch_all`. |
| W6 | Update README contract/migration guidance | Done | Parent / implementer | Migration and initialization-order guidance added; shipped GUI section untouched. Parent's `artifact3` self-check satisfied within recorded empirical limits. |
| W7 | Verify behavior and configured gates | Done; scoped native evidence, not full-suite/matrix coverage | Parent / native validation owner | Successful focused/gevent/core receipts, integrity/cleanup, selected backend evidence, GUI skips, clean-base harness limitation, lint/import gates, and failed/terminated attempts recorded below. |
| W8 | Obtain source design/code review and address findings | Done; selected lightweight single-reviewer source profile | Parent / source review owner | Canonical `ReviewService.ai_review_local` completed with valid, approval-eligible, non-stale result and no actionable findings; candidate code hashes restored unchanged after baseline comparison. Failed earlier review is not a verdict. |
| W9 | Mark implementation ready and archive through native preparation | Done; trusted-host archive complete, active plan absent | Parent / trusted-host preparation owner; planner status only | Authorized untracked plan staged then archived to `.github/plans/archived/FIX_98_GEVENT_CONFIGURATION_PLAN.md` with identical Git blob at the move; no active duplicate. Subsequent updates use only this archived path. Planner does not move, stage, delete, or recreate it. |
| W10 | Validate exact candidate, commit/push, and prepare PR | In progress; final native/quality checks passed after archive; awaiting commit/rebase/push/PR | Parent / native publication owner | Candidate matches revision 3 and excludes historical wholesale patch; final gates, exact final SHA, successful commit/push and PR recorded. Include full source issue link and exactly one versioned Agent assessment at that SHA: Change confidence only for this feature, no bug-only metrics. Parent found no PR template and no existing branch PR. |
| W11 | Maintain one source Watcher through CI/review/conflicts | Pending; separate post-publication lifecycle | Parent / source PR Watcher | One persistent Watcher/detail canvas, material CI/review/conflict outcomes recorded, PR ready for human decision; no merge/auto-merge or assignee changes. |

## Investigation log

All engineering observations below were supplied by the parent unless explicitly described as planner file reads. Earlier checkpoints record their supplied artifact reads. This bounded update read the existing archived plan, complete fresh same-root policy, and installed plan conventions; it records supplied results without rerunning them. The planner performed no implementation, tests, Git commands, archival, publication, monitoring, or delegation.

| Checkpoint | Observation / actual result | Evidence or limitation |
|---|---|---|
| Accepted design | Artifact revision 3 supersedes historical Qt/GUI rejection; gevent-only alignment remains. | Local issue/artifact captures and authority links above. Design approval is not passing evidence. |
| Historical work preserved | Parent reports exact preservation of the 11-file patch plus old plan and verification of all 12 object hashes. | Checkpoint commit/ref and before/verified receipts above. Not candidate implementation or acceptance evidence. |
| Current source inspection | Parent found the remaining validation/environment/fixture/documentation gaps described in the handoff. | Source inspection only; no proven runtime root-cause block or new failing-test result supplied. No failing-before requirement added. |
| Initial provisioned selected runtime | Python `3.15.0b3` lacked pytest. | Historical preparation failure, not a passing test result or current blocker. Exact executable/command not supplied here. |
| Initial alternative provisioned GIL runtime | Python `3.14.6` also lacked pytest before isolated preparation. | Versioned executable: `C:\Users\hechang\AppData\Roaming\uv\python\cpython-3.14.6-windows-x86_64-none\python.exe`. Original environment preserved. |
| Initial native preparation attempt | Authorized isolated preparation failed: `uv changed the selected native interpreter base_prefix`. | Versioned-path/base-prefix alias mismatch; retained as failure. Later use of the observed provisioned uv alias recovered preparation, not this earlier attempt. |
| Policy/materialization | Supplied complete fresh policy and accepted artifact design body read; target plan and target plan README were absent. This file created using pack fallback conventions. | Policy receipt/hash above are caller supplied. No stale registry use, rebind, reconnect, or native execution claimed. |
| Supported environment recovery | Native isolated preparation passed using the selected uv alias above, without mutating the original environment. CPython 3.14.6 GIL, Windows AMD64; pytest 9.2.0, gevent 26.9.0, greenlet 3.5.6. | `validation\issue98-py314-alias-environment\environment.json`; caller-verified SHA256 `ce19d7fd6c18a51f294d78f1408dfa37588e8bdc3ccae7ead595434b6339901b`, integrity/cleanup verified. Preparation itself does not execute native tests. Candidate native calls use `require_clean:false`. |
| Implementation checkpoint | Gevent-only changes completed in README, common configuration, adapter clients, launcher handlers, resident `_core`, API, PID normalization, and the four approved existing test files. | No new runtime state/capability/control path. GUI #285 remains unchanged. No product commits/push/PR yet. |
| Inherited full-runner attempt | Setting inherited `DEBUGPY_TESTS_FULL=1` still executed only four gevent cases. | `validation\issue98-gevent-monitoring-full-runners\tests.json`; passed four, skipped zero, but **not** expanded/full-matrix evidence. |
| Overbroad regression attempts | Two whole-`test_run.py` selections terminated without a unique execution report. | `validation\issue98-settrace-real-regression` and `validation\issue98-monitoring-gui-ordinary`. Neither broad suite is passed; successful narrow replacements below do not change these outcomes. |
| Source-only noDebug failure | Integrated-terminal module helper could not import debugpy; parent did not assume baseline. Same exact selector, environment, and settrace configuration failed on clean exact `de0f1a71de971dc3a383c91b434dd6b8478a89b3` with the same `ModuleNotFoundError`. | Exact selector: `tests/debugpy/test_run.py::test_nodebug[module-launch(console=integratedTerminal)]`. Baseline `dirty:false`, source snapshot `bd3fc5c4b28e26e1b0e3d18a9d45549b9c891f9769cc3da8fa12fefefda7186a`; `validation\issue98-clean-base-nodebug-module\tests.json` and logs. Confirmed baseline/source-only harness coverage limit, not a candidate regression or passing broad suite. |
| Same-worktree baseline swap | Parent temporarily checkpointed its own candidate, verified the exact clean base, ran the exact failing selector, then restored all 12 candidate Git object hashes exactly. | `validation\issue98-candidate-baseline-swap.json`. Only the temporary candidate stash was dropped; original historical stash preserved. Reviewed/tested code restored unchanged. |
| Configured quality gates | `uvx ruff check .`; `PYTHONPATH=<workspace>\src; uvx --from import-linter lint-imports --config pyproject.toml` (all three contracts); and `git diff --check` passed. | Plain executables were initially missing; isolated uvx tools recovered the gates without manifest edits or shared-environment optional installs. `<workspace>` resolves to the resume identity above. |
| Initial source review failure | Stateless `debugpy_code_review` reached reviewers but failed in execution-context handling; the earlier checkpoint records missing `current_context`, while the final handoff specifies missing `execution_context`. Parent stopped only its owned shell/process tree. | `validation\issue98-source-review-context-failure.txt` and `review\debug.log`. Not counted as a review verdict. Coordinator/toolset owner informed; no pack edits, generic replacement review, duplicate controller, or MCP reconnect. |
| Canonical source review recovery | Dedicated installed-pack CLI completed one actual source reviewer through `debugpy_eng.review.review_service.ReviewService.ai_review_local`. | `review\issue98-canonical-cli-review.json`; selected lightweight profile completeness `full`, `result_valid:true`, `approval_eligible:true`, `stale:false`, `error:null`. No actionable findings; one INFO integration-validation explanation and one positive on API-order coverage. No multi-reviewer panel or posted GitHub review. |
| Ready-for-PR checkpoint, before archival | Parent's self-check against every `artifact3` acceptance criterion is satisfied within recorded empirical limits; repository search found no PR template. | At this earlier checkpoint, final candidate checks, archive, commit/push, PR, CI/feedback, and monitoring were not completed. Reviewer “Looks good to merge” is opinion, not merge permission. |
| Archive completion | Trusted host staged the authorized untracked active plan and used `git mv` to the archived path. Active plan verified absent, archived plan present with identical Git blob at the move, no duplicate active copy. | W9 complete. This subsequent editorial update modifies only the archived file. All 11 implementation files remain identical to the successful source review. |
| Final candidate checks after archive | Declared native matrix passed: monitoring-candidate 151 passed and settrace-candidate 5 passed; zero failures/skips in both. Final Ruff, import-linter, working-tree and cached diff checks passed without source changes. | Exact receipts, matrix hash, candidate fingerprint, commands, and coverage limits are recorded in the final-candidate subsection below. No full/performance matrix or blanket backend/version/platform attestation. |
| Publication inventory | Parent's actual `gh pr list` found no PR for `heejaechang-optional-integration-configuration`; no repository PR template found. | Commit, rebase/push, exact final-head Agent assessment, PR, and durable source Watcher/canvas remain parent-owned next work. No new commit, push, PR, CI, or merge result is supplied. |

### Implemented contract and regression record

- Shared `validate_integration_options` preserves the identical delivered GUI checks and rejects any supplied gevent value that is not **exact Boolean false**. Existing broker/launcher/resident/PID-normalization callers use it. API/CLI schema is unchanged: both gevent Booleans remain unknown; stale API TODO removed.
- Only automatic launcher `GEVENT_SUPPORT` synthesis was removed. Application/parent values and Windows case/delete precedence remain. Existing message-associated errors, single-response ownership, and valid pre-acquisition retry semantics are covered; no runtime recovery or new capability/state/control path was added.
- Existing regression files now cover API/CLI both-Boolean rejection, both DAP commands, direct launcher/resident wrong classes, omission/false, noDebug, environment ownership, and retry. Existing real gevent stops/continue/completed-work, reattach/native-reaper assertions, and grouping remain; legacy enable/environment setup was removed.
- Actual listen/connect API scenarios complete before `patch_all`; bare import is not counted. The patch-before-initialization attach-API exclusion remains. README migration/order guidance was added without changing the shipped GUI section.

### Recorded native validation

These are actual successful receipts, not planned commands. Paths are relative to the private artifact directory. Each directory contains `tests.json` with the exact native command/selectors and associated logs/JUnit; `validation\issue98-verified-results-summary.json` retains selectors, snapshots, JUnit hashes, and receipt hashes. All successful receipts have caller-verified integrity and cleanup. **Selections overlap; do not sum them as unique tests.**

| Receipt directory under `validation\` | Selected configuration / proof | Actual result | Receipt SHA256 recorded in summary |
|---|---|---|---|
| `issue98-focused-boundaries-monitoring-v2` | API/CLI, adapter/launcher/resident rejection/compatibility/retry, environment ownership, GUI defaults/parsing and PID normalization boundaries. | 147 passed, 0 skipped, 0 failed | `6976ba42d704fd63c2e1931bd513a867ed350d0ebed91afc7c6121bef24e5e61` |
| `issue98-gevent-monitoring-smoke` | Real gevent launch, API-connect/API-listen, CLI-reattach. | 4 passed, 0 skipped, 0 failed | `73d5d2e9888be2101fd84dc569302dbd12764828183f7b5fd986fa0bb4a08400` |
| `issue98-gevent-monitoring-full-runners` | Same four gevent cases despite inherited `DEBUGPY_TESTS_FULL=1`; duplicate scoped proof, not full runners/matrix. | 4 passed, 0 skipped, 0 failed | `1ffba9b0f491fd8b2c52b8a13bfbe52c0cfd6b8b01cfbf5be59781a5d5e219c4` |
| `issue98-settrace-core-acceptance` | Forced settrace: `tests/debugpy/test_gevent.py`, GUI integration/unit files, and `tests/debugpy/test_run.py::test_run`. | 31 passed, 18 skipped, 0 failed | `1ac4f840482be58f2b8ddcc3765ebdb9caf24462a73a48cbe2a26d394d63c5e7` |
| `issue98-monitoring-core-acceptance` | Monitoring selection: GUI integration/unit, ordinary `test_run::test_run`, and real `test_nodebug[program-launch(console=internalConsole)]`. | 28 passed, 18 skipped, 0 failed | `0da01bea31ec8c7a5c5ac7e49469d8ae27bd1416e7adb48251fa69db813c6b99` |

All five summary entries record source snapshot `911f9a32cd16c39f5313850f9be9062cbec40716dfce1160949b2db42556652b` and test snapshot `3efca4fd1010cd218cab81d5a7efa39f6c4bc6c4367a4eb675606549ca4322fd`. Environment preparation and clean-base evidence are distinct from these candidate snapshots.

**Backend evidence and limits:** native receipts explicitly retain `backend_execution_verified:false`; do not relabel that metadata. Retained actual monitoring gevent `debugpy.tracer` logs independently show sys.monitoring first LINE events. Real gevent scenarios also pass under the selected forced-settrace configuration. The GUI `tracing_backend` fixture independently exercises both selections. This is not a full interpreter/platform/backend matrix or a stronger receipt-level backend attestation.

**GUI and harness coverage limits:** each GUI core run skipped 18 missing PySide6/PyQt6/matplotlib cases. Tk event pumping and GUI parsing/default checks ran. Dedicated actual GUI CI installs the package plus offscreen optional dependencies; those local combinations await CI evidence. No shared-environment optional installs or manifest edits were made. The exact clean-base noDebug module failure above remains a source-only harness limit; the narrow real noDebug program case passes. Neither terminated broad run is passed.

### Selected-profile source review

The supplied executed command used the same installed `profile-plugin-953131fa` `run.py`:

```text
review --target-root <workspace> --target-python <selected alias> --artifacts-root <artifacts> --issue-repository microsoft/debugpy2 --base-ref origin/main --lightweight --output review/issue98-canonical-cli-review.json
```

Placeholders resolve to the exact workspace, selected interpreter base, and private artifact directory in the resume table. The report names `debugpy_eng.review.review_service.ReviewService.ai_review_local`; one single-agent reviewer completed. Completeness is **full for the selected lightweight single-reviewer profile only**, with `completed:true`, `result_valid:true`, `approval_eligible:true`, `stale:false`, and `error:null`. There are no actionable findings to fix; the one INFO explanation and API-order positive are not unresolved defects. Candidate code hashes were restored unchanged after the baseline comparison; the final handoff confirms all 11 implementation files remain identical to this successful review. The earlier failed stateless review is not counted. This is neither a full multi-reviewer panel, a posted GitHub review, an exact final committed-SHA review, nor permission to merge.

### Final candidate checkpoint after archival (2026-12-01)

The following actual results were supplied after trusted-host archival and before this bounded plan-only update. They do not represent a new committed head or a planner-run check. Paths below are relative to the private artifact directory in the resume table.

- Matrix: `validation\issue98-final-candidate\matrix.json`; supplied SHA256 `7361771db5bb38b22b2bc5538fc7a26a3e7b0b37451c2bcc95427586b5e269c9`.
- Candidate fingerprint: `b3fb411a417e6756ef8a2b95457a372174dfb152a5ff642c27f41988d9796071`.
- Exact arguments: `validation\issue98-final-matrix-arguments.json`; per-cell `percell\1` `tests.json` and JUnit retained.
- Both cells used the already recorded CPython 3.14.6 / gevent 26.9.0 / greenlet 3.5.6 native environment. Cleanup and integrity were verified.

| Declared cell | Actual selection | Actual result |
|---|---|---|
| `monitoring-candidate` | The 17 prior focused selectors plus the real gevent file. | 151 passed, 0 failed, 0 skipped |
| `settrace-candidate` | The gevent file plus the existing real noDebug program/internalConsole node. | 5 passed, 0 failed, 0 skipped |

One declared run per cell, **not** a full/performance matrix. The 156 passing final cases do not include the earlier optional-GUI skips or the clean-base-confirmed source-only noDebug module failure. Native `backend_execution_verified:false` remains unchanged; no blanket engine/version/platform attestation is made.

Final quality checks after archive also passed, with no source changes:

| Actual supplied check | Retained evidence / result |
|---|---|
| `uvx ruff check .` | `validation\issue98-final-ruff.txt`; passed. |
| `PYTHONPATH=<workspace>\src uvx --from import-linter lint-imports pyproject.toml` | `validation\issue98-final-imports.txt`; all three contracts kept. |
| `git diff --check` and cached `--check` | Both passed. |

The earlier 18 optional-GUI skips **per GUI run**, two terminated broad selections, and exact clean-base noDebug module failure remain limits, not passing final cases. Dedicated GUI CI remains pending. The successful selected-profile source review above is retained, not replaced by a claimed new review or a posted GitHub verdict. HEAD remains the supplied `de0f1a71de971dc3a383c91b434dd6b8478a89b3`; exact final-head assessment, commit/rebase/push/PR and downstream CI/review/conflict follow-up are not completed here. Merge/auto-merge and assignee edits remain forbidden.

## Decisions

| Date / authority | Decision | Rationale |
|---|---|---|
| 2026-11-20, accepted revision 3 | Remaining work is gevent only; preserve delivered #285 Qt/GUI behavior. | Historical blanket rejection is superseded by the shipped feature. |
| 2026-11-20, accepted revision 3 | Reject true-valued DAP gevent input immediately and actionably; accept omission/exact false only. | Avoid a misleading enable switch. A warned transition was an alternative, not approved parallel work. |
| 2026-11-20, accepted revision 3 | Keep API/CLI gevent unsupported and preserve application-owned environment values. | DAP compatibility is not an API toggle or authorization to mutate application configuration. |
| 2026-12-01 handoff | Preserve the foreign historical patch locally before validating the new candidate; do not apply/push it wholesale. | Retain recoverable work without importing obsolete policy or treating it as evidence. |
| 2026-12-01 handoff | Positive API-order proof requires completed listen/connect initialization before monkey-patching; retain patch-first attach-API exclusion. | Lazy public import is insufficient and no runtime recovery was approved. |
| 2026-12-01 materialization | Plan-only tracking; parent retains implementation, environment recovery, native review, publication, and Watcher ownership. | Bounded materialization must not start another engineering lifecycle or imply completed validation. |
| 2026-12-01 bounded update | Record W2–W8 complete and the implementation-ready-for-PR milestone within the stated empirical limits. | Supported alias environment, scoped native receipts, configured quality gates, canonical selected-profile source review, and parent `artifact3` self-check supplied; initial failures remain visible. |
| 2026-12-01 bounded update | Trusted host archives this plan to `.github/plans/archived/FIX_98_GEVENT_CONFIGURATION_PLAN.md` before final candidate validation/commit/push/PR/monitoring. All subsequent updates use that path. | Archival/publication remain with the entrusted preparation owner. Planner records readiness only and does not move, stage, delete, or recreate the artifact. |
| 2026-12-01 after-archive bounded update | Record W9 complete and W10 in progress after supplied final native/quality passes; W11 stays pending. Update only the archived plan, never recreate the active copy. | Trusted-host archival and final candidate receipts are actual supplied results; publication and downstream lifecycle remain unfinished and parent-owned. Preserve review recovery, coverage limits, historical checkpoint isolation, and the merge prohibition. |
| 2026-12-01 publication handoff | Full source issue link and exactly one versioned Agent assessment at the exact final SHA; Change confidence only for this feature, no bug-only metrics. | No PR template was found. Publication and CI/feedback/monitoring are pending; no merge/auto-merge or assignee edits are authorized. |

## Risks / unknowns

- Supported gevent/interpreter/backend combinations remain empirical: the recovered CPython 3.14.6 GIL Windows AMD64 environment is evidenced, not a complete compatibility matrix. Initial missing-pytest and alias-mismatch failures are historical, not current environment blockers.
- Bare import, patch-first API startup, optional-package skips, or a timeout could otherwise be mistaken for supported-order proof. Preserve explicit distinctions and exclusions.
- Truthiness/equality checks could accidentally admit zero or conflate malformed values with false. Acceptance requires exact Boolean false, not a generic false-like value.
- Direct launcher/resident and adapter validation/error/retry evidence and after-archive final candidate validation are recorded. The final matrix is only one declared run per cell; it does not attest an eventual committed SHA or a full/performance matrix.
- Removing automatic environment synthesis must not erase or override independently owned values, especially with Windows case behavior.
- Historical revision assumptions or the preserved foreign patch must not leak into the candidate. The active current-main base and accepted design are authoritative.
- Native receipt backend verification remains false despite independent monitoring logs and forced-settrace test evidence; do not overstate attestation or the four-case full-runner attempt.
- Missing PySide6/PyQt6/matplotlib combinations await actual dedicated GUI CI evidence. The two terminated broad selections and baseline-confirmed source-only noDebug module harness failure are not passes.
- Selected lightweight source review recovered successfully; its completeness does not imply a multi-reviewer panel, posted review, or final-SHA approval. After-archive final native/quality checks passed; successful commit/rebase/push, exact final-head assessment, PR, CI/feedback/conflict follow-up, and one persistent Watcher/canvas are still pending. No merge readiness or merge permission is claimed.

## Learnings

- Capture the evidenced distinction between importing the lazy public API and completing debugger initialization before monkey-patching; avoid unsupported universal gevent-safety guidance.
- Record environment ownership and exact-false compatibility as regression knowledge, not a new integration setting.
- Preserve the separation between accepted design, inspected code, actual native results, and historical recovery artifacts.
- The observed uv alias resolved the native base-prefix mismatch without changing original environments. Missing quality-tool executables were recovered with isolated uvx; optional GUI dependencies were not installed into shared environments.
- Exact same-worktree, same-environment, same-selector clean-base comparison distinguishes the noDebug source-only harness failure from candidate regressions; retain restoration receipts and the original historical stash.
- Dedicated canonical source CLI review recovered from a callback-context failure. Preserve failed attempts, selected-profile completeness, receipt backend metadata, optional-dependency skips, and the distinction between four actual cases and a claimed full matrix. No separate documentation/skill expansion is authorized by this plan.

## Next steps

**NEXT_STEP:** parent-owned commit/rebase/push, exact final-head Agent assessment, and PR preparation (W10). W9 archival and scoped final native/quality checks are complete. All subsequent updates use `.github/plans/archived/FIX_98_GEVENT_CONFIGURATION_PLAN.md`; never recreate the active plan.

1. **Parent / native publication owner (W10):** complete entrusted commit/rebase/push and PR preparation using accepted revision 3, the supplied final-candidate receipts, and their recorded limits. **Exit:** exact final SHA, successful commit/push and actual PR recorded; full `https://github.com/microsoft/debugpy2/issues/98` link and exactly one versioned Agent assessment tied to that head with Change confidence only, no bug-only metrics. No repository PR template or existing branch PR was found. Preserve the separate local-only recovery `1ce04d747e8b34bc88078011f44e07cfb5450019`; never push its raw stale patch/plan.
2. **Parent / source PR Watcher (W11), after publication:** establish and maintain one durable source Watcher and its detail canvas through CI/review/conflict follow-up, including actual optional-GUI CI evidence. **Exit:** material outcomes and remaining limits recorded in this archived plan for human decision. Human merge remains pending and outside agent authority; no merge/auto-merge or assignee edits.

Beads was not requested or probed; this plan is the source of truth.
