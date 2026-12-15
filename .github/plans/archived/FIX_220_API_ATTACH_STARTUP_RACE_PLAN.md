# Issue #220: API attach startup race

## Context

- **Source issue:** [microsoft/debugpy2#220](https://github.com/microsoft/debugpy2/issues/220).
- **Kind:** Bugfix.
- **Goal / user impact:** Enabled, registered breakpoints in existing user caller code must stop before the next executable breakpoint line after API configuration waits, even when the startup frame scan races a generator return.
- **Authority:** `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: approved_handoff`. The entrusted issue-specific native DebugpyFix kickoff records the user's approval: “Yes—full fix-to-PR workflow and watcher; I’ll merge (Recommended)”. The supplied handoff includes source RCA evidence and completed `PASS` / `SURVIVED` results in the original private artifacts root.
- **Issue snapshot supplied by caller:** OPEN; assigned to `heejaechang` and `finnagin`; complete current body read; `comments=[]`; artifact list empty; no issue images. This is a supplied snapshot, not a fresh issue read by the planner.
- **Worktree:** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-220-api-attach-can-miss-initial-breakpoints-6cc9bd`.
- **App-managed branch:** `heejaechang-attach-startup-race`.
- **Supplied clean baseline HEAD:** `59bc6a2726098fe9a8f21bca7a49410c276a7e98`.
- **Original private artifacts root:** `C:\Users\hechang\.copilot\session-state\8f56ad9e-329a-42fa-bd81-c9f0f83cd93d\files`.
- **Plan state / canonical path:** **ARCHIVED** — `.github/plans/archived/FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md`. All subsequent bounded updates use this file only; do not recreate the former active plan.
- **In scope:** Reproduce, fix, and validate #220; commit/push; full actual native source review; source PR preparation and implementation-plan archival; PR publication; then source watcher ownership of CI/review through user-only merge.
- **Out of scope:** Releases, implementation for other issues, toolset repairs in parent `pyrx`, installed-plugin/cache edits, and any general nonwaiting or free-threaded attach safety promise.
- **Current status:** W10 host-owned preparation/archive is complete; this existing archived file is now authoritative. W11 final focused native acceptance/lint, Git, and PR publication are in progress and next, with no result or completion pre-counted. Product/test candidate is unchanged and no product edits have occurred since full source review. W09 remains complete with its informational independent-reproduction limitation; earlier evidence, baseline-only #223/#224 tracking, and conservative backend flags are unchanged. No commit/push/PR/watcher exists yet; downstream CI/feedback work, after-idle persistence, and user-only merge remain pending. Source issue #220 remains open.
- **Current phase:** W11 — final focused native acceptance and lint after archival, then entrusted commit/push/PR publication.
- **Plan conventions:** Target `.github/plans/README.md` was absent at materialization. The installed pack's `.github/plans/README.md` supplies the fallback structure. The work items below cover its required categories and the explicitly entrusted lifecycle.
- **Created / latest checkpoint:** Created 2026-11-10 by approved-handoff materialization; latest checkpoint 2026-11-10 is a bounded host-preparation/archive-completion and canonical-path/status `UPDATE` to this same, now-archived plan. The planner did not rerun evidence/review or perform archival/Git.

## Acceptance Contract

1. **Observable change:** After API configuration waits finish, existing user caller code with enabled, registered breakpoints is armed before control returns, so its next executable breakpoint line is not missed because a startup scan lost the caller chain.
2. **Success criteria:**
   - [ ] Real API socket attach with `wait_for_client` and a registered breakpoint in existing caller code → caller tracing is armed after configuration and before the wait returns; the expected breakpoint stop occurs.
   - [ ] Equivalent internal `connect(_wait_for_configuration=True)` → the same post-configuration existing-caller guarantee holds before returning.
   - [ ] Faithful deterministic generator-return native regression → fails against unchanged behavior before product edits and passes after the correction, receiving exactly one expected DAP breakpoint stop.
   - [ ] Installed before/after proof → a source-built wheel, installed only into a separate private artifact target, demonstrates the same causal failure/correction without modifying original environments.
   - [ ] Original shutdown journey → verified again without investigative instrumentation.
3. **Regression guard:**
   - [ ] Preserve existing per-thread `SettraceEngine` installation.
   - [ ] Preserve existing breakpoint, stepping, and filter selection rather than indiscriminately enabling code.
   - [ ] Preserve cancelled wait behavior, attach directions, and no-wait behavior.
   - [ ] Exercise applicable monitoring and settrace cases, the smallest related unit/attach tests, and repository lint; record actual results and unsupported combinations.
4. **Scope boundary:** Correct the calling-thread configuration boundary for the entrusted waiting paths. Assess other existing-frame paths only to document bounded coverage and limitations, not to broaden the repair. Historical Windows ARM64 / Python 3.15.1 exact failures and frequency, nonwaiting attach guarantees, and free-threaded guarantees are not established here.

Agreement on this contract is complete. The caller-supplied checkpoints below record implementation, focused behavior evidence, full review, and PR readiness with their limits; readiness is not an all-tests-pass, CI-completion, posted GitHub approval, or merge claim.

## Constraints & policies

- `_DebugpyPlanner` is the only plan writer. This materialization creates only this issue plan; it does not implement, run tests, operate Git, invoke discovery/other agents, publish, or archive. Subsequent factual checkpoints use bounded `UPDATE` requests against the same authoritative plan.
- Keep supplied facts distinct from historical report assertions and from future results. The source issue's historical assertions alone are not proof.
- Use the target's native regression harness and supported interpreter/backend combinations. Preserve actual failing and passing evidence, then verify the behavior again without investigative instrumentation.
- The selected debugger interpreter is the supplied **CPython 3.14.6, ordinary/GIL-enabled, Windows AMD64** environment:
  - Native interpreter: `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-f8752aaa8b336fda\Scripts\python.exe`.
  - Environment receipt: `native-setup\environment\environment.json`.
  - Receipt SHA-256: `78913e3be13f7f518f7d156a8de2f7fe506818e589a94bca75bd2af02ad3fdc5`.
  - No baseline preparation receipt was provided. Source `test_environment` created the isolated environment without modifying originals. Bootstrap defaults are not evidence of which interpreter executed the supplied tests.
- Keep automation dependencies separate from selected debugger interpreters and preserve original environments. Installed before/after proof uses a separate private artifact target, not an installed-plugin/cache modification.
- Use existing backend/breakpoint selection and shared existing-frame activation. Preserve settrace parity and the narrower waiting-path contract; do not repair unrelated existing-frame paths.
- Full source review is expressly required: actual native `debugpy_code_review(lightweight=false)` over the complete real candidate, including new files, with outputs under the original artifacts root. Retain the exact request, result, and artifacts, assess actual findings, and preserve a genuine failure separately from any scoped recovery.
- Do not replace source review/publication/watcher owners, start a parallel native registry, enable App Agent merge, relocate artifacts, or rebind to hide a failure. Toolset repairs in parent `pyrx` are not this assignment.
- Source PR preparation and implementation-plan archival are mandatory before final publication/monitoring. A ready-for-PR `UPDATE` changes status/work items only. The trusted host/source publication owner performs the required archival sequence; this planner does not move, delete, or archive the plan. Follow-ups now use `.github/plans/archived/FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md`, without creating an active duplicate.
- The original task already entrusts commit/push, PR preparation/publication, and watcher work; those remain the host/source owners' responsibility. Preserve applicable target completion/quality-gate and successful-push requirements without claiming this editorial handoff completes implementation.
- Existing hook preference: `SKIP_PRECOMMIT=1` is saved at Windows User scope. The Git owner must explicitly set the process environment when needed; do not edit hooks or configuration.
- The source watcher must retain the original published worktree and artifacts. If actual MCP ownership does not persist beyond turns, use the documented standalone source `monitor-pr` through host asynchronous execution with `detach:true`; do not run a second monitor.
- Keep process/task/session/worktree cleanup creation-owned. Preserve exact owner identity and join actual owned work before resource removal; never terminate by executable name.
- Merge belongs to the user only. A watcher request is not merge authorization. No release is authorized.
- Keep private debugpy2 source and evidence private; artifact references here are for private continuation, not public replies or external publication.

## Strategy

This is the approved strategy, not new discovery. Source symbols mentioned in the diagnosis identify the evidenced mechanism; exact implementation symbols/interfaces are **hypotheses to verify**, not mandated edit locations.

| Phase | Approved deliverable | Verification / exit |
| --- | --- | --- |
| 1. Admission and acceptance | Preserve the selected environment, authority, scope, and acceptance contract. | Supplied admission and agreed contract recorded; no claim that behavioral criteria have passed. |
| 2. Investigation | Preserve the demonstrated generator-return race and completed source RCA checks. | Supplied runtime failure/control, RCA gate `PASS`, and independent adversary `SURVIVED` retained. |
| 3. Failing native regression | Establish the faithful deterministic generator-return case in the native regression harness before behavioral edits. | Unchanged behavior fails for the intended missing-stop cause, with actual output retained. |
| 4. Smallest producer correction | Correct activation at the calling-thread configuration boundary using its stable live caller chain and existing backend/breakpoint selection; reuse shared existing-frame activation. | Waiting APIs arm registered existing caller code before returning, without a new broad startup scan or indiscriminate enabling. Preserve `SettraceEngine` behavior. |
| 5. Spike and native validation | Repeat the same causal spike; obtain installed before/after proof in a separate private target; rerun the original uninstrumented boundary and applicable focused backend/unit/attach/lint checks. | Actual before/after results meet the acceptance contract; unsupported combinations and coverage limits remain explicit. |
| 6. Full source review | Review the complete real candidate through the required native full-review owner; assess findings and preserve any failure/recovery. | Actual full-review request/result/artifacts retained and findings disposition recorded; affected native verification rerun for accepted fixes. |
| 7. Source PR preparation and archival | Finish implementation closeout, prepare the PR through the source owner, and have the trusted host archive the implementation plan. | Required preparation/archive complete before final publication/monitoring; subsequent updates use the archived path. |
| 8. Publication and watcher | Complete entrusted commit/push/publication and hand the actual PR to the one source watcher. | Published PR identity/head and successful push recorded; watcher owner, responsiveness, and independent after-idle verification retained. CI/review continue under that owner; merge remains user-only. |

Review of other existing-frame paths is a bounded documentation/coverage assessment only. It must not expand the fix into nonwaiting or free-threaded safety work.

## Work items

`completed` below means the supplied handoff or bounded checkpoint reports that milestone complete within its stated scope. W07 records completed focused validation with retained baseline-only limitations, not a fully green broader suite. W09 has an actual completed full-review result and disposition; W10 now has caller-supplied host preparation/archive completion. W11 is the next in-progress work, not a claim that final checks, commit/push, or publication have completed. No status here completes CI, actual feedback repair, after-idle persistence, or human merge; a plan entry is not execution evidence.

| ID | Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W01 | Admission and isolated native environment | completed | Original native DebugpyFix host | Supplied clean baseline, pack admission, selected interpreter, and environment receipt preserved; host-loaded definition equality remains unknown. |
| W02 | Acceptance contract and entrusted scope | completed | User / original DebugpyFix host | Approved observable behavior, regression guards, full fix-to-PR/watcher scope, and user-only merge recorded. Behavioral criteria remain unchecked. |
| W03 | Runtime investigation, RCA gate, and initial independent challenge | completed | Source investigation / RCA gate / adversary owners | Actual failure/control and cleanup evidence retained; `PASS`, `EVIDENCE_REQUIRED:none`, `block_implementation:no`, and `SURVIVED` recorded. Invalid initial instrumentation retained separately. |
| W04 | Establish the failing native regression | completed | Entrusted DebugpyFix implementer | Faithful deterministic generator-return regression fails on unchanged product behavior before behavioral edits, for the intended missing-stop cause; exact invocation/output retained. Supplied checkpoint: two valid intended failures in `validation\regression-before-2\tests.json`; invalid extra internal-connect cell excluded. |
| W05 | Apply the bounded producer correction | completed | Entrusted DebugpyFix implementer | Stable calling-thread post-configuration activation arms registered existing caller code using shared activation and current selection; no broad rescan/indiscriminate enabling; settrace behavior preserved. Supplied implemented API/engine change is recorded below. |
| W06 | Post-fix causal spike and installed before/after proof | completed | Entrusted DebugpyFix implementer | Same causal spike passes after correction; faithful native case receives exactly one expected DAP breakpoint stop; source wheel proof uses only a separate private artifact target and retains before/after evidence. Supplied checkpoint: spike passed 7, installed forced rescue and four uninstrumented checks pass; no wheel-build provenance receipt is added by this UPDATE. |
| W07 | Direct native behavior and regression validation | completed — focused scope, baseline-only limitations retained | Original DebugpyFix host / implementer | Both waiting paths, original shutdown journey without instrumentation, applicable monitoring/settrace cases, smallest related unit/attach checks, and repository lint have actual recorded outcomes; no unsupported claim. Supplied results: monitoring 94 passed; valid broader settrace 79 passed / 1 baseline-reproduced host failure; separate settrace breakpoint acceptance 30 passed with native execution/integrity/cleanup verified. Invalid/aborted attempts remain explicit; no all-tests-pass or native backend-flag override. |
| W08 | Document bounded coverage and limitations | completed — supplied bounded scope | Entrusted DebugpyFix implementer | Other existing-frame paths assessed only for coverage/limitations; selected-host evidence distinguished from ARM64/3.15.1, nonwaiting, and free-threaded unknowns; no broader repair. Supplied waiting/no-wait contract coverage, actual backend/path observations, and baseline-only limitations are recorded below. |
| W09 | Full actual native source review and findings disposition | completed | Source native review owner / original DebugpyFix host | Actual `debugpy_code_review(lightweight=false)` covered all seven candidate files, including untracked files; full completeness / `result_valid=true`, all five stages completed without errors. Exact request/result/input/disposition artifacts retained below. No actionable defect or applicable rule violation; one truthful informational causality-reproduction limitation accepted, with no code fix requested and no actual finding-repair cycle exercised. |
| W10 | Ready-for-PR closeout, source preparation, and plan archival | completed | Original host / source PR-preparation and publication owner; planner for bounded status updates only | Host examined target diff/template locations, retained `publication\pr-body.md`, and successfully staged/moved the exact existing plan. Host verified active absent / archive present, with no active duplicate. Canonical path is `.github/plans/archived/FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md`; evidence/limits unchanged. Planner did not stage, move, or archive files. |
| W11 | Final focused validation, commit, push, and PR publication | in progress — next work; final checks and publication not yet complete | Original host / source publication owner | Post-archive focused native acceptance and lint have actual recorded outcomes on the unchanged product/test candidate; entrusted candidate and prepared/archive closeout committed/pushed successfully; source publication produces the actual PR URL, number, and head. No final-check result, commit/push, or PR exists yet; no future commit identity is inferred. No release or merge. |
| W12 | Start and prove the single source watcher | pending | Source PR Watcher / original host | Watcher owns original published worktree/artifacts; exact URL, PR/head, PID/birth/command/run_id and owner receipt retained, with startup responsiveness/source-state evidence; report to parent and end active turn for independent after-idle verification. No parallel monitor or App Agent merge. |
| W13 | CI/review follow-through and user handoff | pending | Source watcher / entrusted repair owners; user for merge | Source watcher handles entrusted CI/review follow-through and records status/remaining blockers; after-idle liveness independently verified; user receives the PR for their merge decision. Agent never merges. |

## Investigation log

### Supplied investigation checkpoint — 2026-11-10 materialization

All behavioral observations in this subsection are attributed to the approved handoff; the planner did not execute them. Artifact references are relative to the original private artifacts root unless explicitly described as a supplied basename. Exact historical commands are not supplied inline; do not invent invocations from these summaries.

| Evidence / artifact | Supplied observation | Interpretation / limit |
| --- | --- | --- |
| `reproduction\rca-evidence.txt` | Complete actual runtime evidence. Original native uninstrumented shutdown selection passed once. Installed unchanged baseline forced original test failed with `done` + `terminated` and no `stopped`; `module_events=0`; enabled/verified line-4 breakpoint hits `0`. Ordering-only real-scanner control passed with `44` events and one actual hit. | The original program/test was not modified; hooks controlled scheduling and observed behavior. API/monitoring installed source hashes matched unchanged target. These results establish the demonstrated monitoring race, not a completed post-fix regression. |
| `reproduction\forced-before-2` | Corrected probe uses `__main__.__file__`; actual forced failure evidence. | Use this actual failure, not the invalid first instrumentation attempt, for the causal comparison. |
| `reproduction\stable-chain-control` | Ordering-only real-scanner control. | Control preserves the caller chain long enough for real scanning; its passing stop distinguishes the demonstrated ordering mechanism. |
| `reproduction\rca-gate.txt` | `RCA_GATE: PASS`; `EVIDENCE_REQUIRED:none`; `block_implementation:no`. | Reuse the completed supplied gate; no new planner RCA or discovery. |
| `reproduction\rca-adversary.txt` | `RCA_ADVERSARY_ACTION:run`; initial independent challenge required and completed; `RCA_ADVERSARY:SURVIVED`. Failure/control independently executed with the same result and verified cleanup. | Independent challenge is complete, not merely requested. |
| `reproduction\adversary-failure`; `reproduction\adversary-control` | Fresh independently executed adversary outputs. | Retain alongside the gate/adversary result for continuation. |
| `reproduction\forced-before.log`; `force_startup_race-v1.py` (caller-supplied basename) | Initial instrumentation used runpy's temporary `sys.argv[0]`, asserted the wrong target during configuration, and timed out. | Invalid instrumentation attempt; preserve separately. It is not proof of the product race and must not replace corrected failure/control evidence. |

### Verified root cause — supplied source evidence

Pre-fix mechanism: `MonitoringEngine.enable_breakpointed_code_tracing` walks a cross-thread `f_back` chain that is not snapshotted transitively. MainThread's real `_send_message` generator returns after top-frame capture and truncates the captured chain before traversal, so the scanner never enables already-running user-module LINE events. `wait_for_client.__call__` lacks stable calling-thread post-configuration arming.

The supplied gate and adversary accept this causal account for the demonstrated case. The bounded correction is now recorded in the implementation checkpoint below; the root-cause decision remains unchanged and is not generalized to other attach guarantees.

### Admission receipts and editorial bootstrap

- Original pack admission: installed `0.2.39`, canonical `635`-file fingerprint `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`; matched current source and MCP disk-at-import, with no drift. Host-loaded agent/skill equality remains unknown.
- Original identity artifact: `pilot-admission\toolset-identity.json`, SHA-256 `b52dd72b92cf900f90fefa3e75d7b8ddaf7a495475834afd7731ce16f88f3d89`.
- This planner bound the exact supplied worktree and original artifacts root. Binding receipt: `native-sessions/08f7789ce9da4c599be11f6d848270da/binding.json`; complete captured policy read from `native-sessions/08f7789ce9da4c599be11f6d848270da/root-policy.txt`. Binding is not debugger-execution evidence.
- Fresh editorial identity artifact: `planning/issue-220-materialization-toolset-identity.json`, SHA-256 `b52dd72b92cf900f90fefa3e75d7b8ddaf7a495475834afd7731ce16f88f3d89`. Canonical source and MCP disk-at-import match the supplied `635`-file fingerprint, with no drift. The separately scoped full installed-copy observation contains `792` files, fingerprint `c613209b7e92dc798ad75a63e4a32f822a1c84b2c1a67ca1e869e9d14e4c7a97`; it is not the canonical source fingerprint. No export report was supplied to this call, and host-loaded equality remains unknown.
- The requested target plan and target `.github/plans/README.md` did not exist when read. Installed pack planner definition and fallback plan conventions were read before creation.
- No tests, Git operations, debugger investigation, product edits, discovery, child-agent work, publication, or archival were performed by this planner.

### Supplied implementation and focused-validation checkpoint — 2026-11-10 UPDATE

The following implementation and execution facts are supplied by the caller, not rerun or independently audited by the planner. Artifact references remain relative to the original private artifacts root. Exact invocations not supplied here must be recovered from the retained artifacts rather than invented.

#### Implemented API/engine change and native coverage

- `api._ensure_tracing_on_this_thread` preserves the original `_ensure_settrace_on_this_thread` installation, then invokes `engine.enable_breakpointed_code_tracing(sys._getframe(1))` only after `tracer._started`. API `wait_for_client` and internal `connect(_wait_for_configuration=True)` invoke the helper after their wait.
- The engine contract and monitoring/settrace implementations accept an optional frame. An explicit frame scans only the stable caller chain. No-argument startup/source-map scanning and breakpoint selection are unchanged; there are no step-state changes.
- New `tests\debugpy\test_attach_startup.py` retains the real generator-return interleaving in both API socket directions, the original four-line program, the actual DAP missing-stop assertion, the startup `mask=0` precondition, caller LINE events, and exactly one expected stop/output.
- Unit coverage proves that an explicit caller-chain scan does not call `sys._current_frames` and arms only breakpointed frames on either backend. `test_api` covers helper ordering/the started guard and the internal-connect wait/no-wait contract.

#### Valid failing-before and passing-after evidence

| Evidence / artifact | Supplied result | Interpretation / limit |
| --- | --- | --- |
| `validation\regression-before-2\tests.json` | Before product edits: two intended missing-stop failures; `native_tests_executed=true`, `result_integrity_verified=true`, `cleanup_verified=true`. | Faithful failing native regression is complete. These intended failures, not the invalid initial extra cell below, are the before-fix proof. |
| `validation\causal-spike\tests.json` | Passed 7; SHA-256 `ac672d09e198673f6e79fc95deb94cfedee0bea689f58cb76aa132e8d3f4a9ae`. | Completed post-fix causal spike. |
| `validation\focused-monitoring\tests.json` | Passed 94: startup regression/unit, full `test_api`, original shutdown sockets, terminate-on-disconnect attach, cancellation, and `attach_api`; SHA-256 `e2747ffabaccaf2d0531fc79502471a2ffbe0f0843bf96524b3502fa926c61cc`. | Completed focused monitoring validation, not a statement that every broader native selection passed. Native-operation `backend_execution_verified` remains false; configured backend selection alone does not override that flag. |
| `validation\candidate-installed\site-packages`; `validation\installed-forced-after.log`; `observations.jsonl` (caller-supplied basename) | Separate installed candidate preserves the unchanged baseline. Identical external forced original test now passes: initial scan still misses, then MainThread arms module events `44` before the wait returns, followed by one actual hit/output/exit. | Installed rescue demonstrates the bounded post-wait correction rather than claiming the original startup scan can no longer race. No wheel-build provenance receipt is supplied by this UPDATE. |
| `validation\uninstrumented-monitoring`; `validation\uninstrumented-settrace`; `validation\configuration-wait-monitoring`; `validation\configuration-wait-settrace` | All four installed DAP checks pass **without startup instrumentation**. Their `live-identity.json` observations record the actual installed path, CPython 3.14.6, and the live expected engine at the original line-4 breakpoint stop. | Actual backend/path execution observations are separate from conservative native-operation flags. The internal-configuration checks use real `api.connect(_wait_for_configuration=True)`, not `wait_for_client`; no blanket backend-verification flag is inferred. |
| Locked installed-pack `check.py` ruff check; supplied `git diff --check` result | Ruff passed all six changed Python files; diff whitespace check passed. Native environment lacked ruff, so the source isolated `check.py` environment was used; original environments were unchanged. | Caller-executed quality results only. The planner ran neither tests/lint nor Git. |

#### Retained failed attempts and baseline-only limitations

| Evidence / artifact | Supplied result | Treatment |
| --- | --- | --- |
| Initial `regression-before` attempt (caller-supplied label), extra forced internal-connect cell | Timed out: the internal wait blocks indefinitely, unlike polling `wait_for_client`, so MainThread never announces. Source error: “Native pytest returned 1 without a unique execution report”; retained report has false integrity/cleanup. | Invalid cell is not evidence and is not counted. It was removed rather than faking scheduling. Equivalent internal-path evidence uses the order unit and actual uninstrumented installed DAP attach. Retain the failed attempt. |
| `validation\focused-settrace` | Broader attempt aborted after 90 seconds waiting for existing `test_api.py::test_startup_configuration_reaches_debug_session[attach_connect(api)]`; source reported no unique execution report. | Do not count this aborted operation as a valid passing native run. |
| `validation\settrace-exception-baseline.log`; `validation\settrace-exception-candidate.log` | The **same** existing exception scenario timed out after 30 seconds on both unchanged installed baseline and installed candidate using the identical native harness. | Baseline-reproduced exception limitation; not repaired and not counted passing. Preserve both comparison results and the failed broader operation. |
| `validation\focused-settrace-2\tests.json` | Valid result integrity/cleanup: **79 passed / 1 failed**. Sole failure: existing `tests\tests\test_settrace_engine.py::test_stdlib_exclusion_matches_normal_execution_skip` raises `TypeError` because the exclusion reason for `os.__file__` is `None` on the selected host. | Actual valid native failure remains visible; no related code changed. It is a baseline-only host limitation, not an all-tests-pass result. |
| `validation\settrace-stdlib-baseline.log`; associated `junit.xml` and `runner-identity.json` | The same stdlib-exclusion failure was independently reproduced on the unchanged installed baseline. | Baseline attribution has separate retained execution evidence. |

- At this implementation checkpoint, remaining settrace breakpoint-focused selectors had no supplied result. The subsequent ready-for-PR checkpoint below records the separate 30-pass operation; it does not erase the retained failures or reopen unrelated baseline behaviors as issue #220 repairs.
- Evidence remains limited to ordinary/GIL-enabled CPython 3.14.6 on Windows AMD64. Historical ARM64/Python 3.15.1, free-threaded safety, and general nonwaiting guarantees remain unproven/out of scope.

#### Bounded planner maintenance receipt

- This is maintenance by the same designated source planner writer against the existing issue #220 plan, not discovery or a new plan. The caller reports that the original synchronous planner instance could not accept `write_agent` follow-ups because the tool explicitly refused.
- The exact original target/artifacts roots remain bound. Installed pack remains `0.2.39`. Fresh editorial identity artifact: `native-sessions/08f7789ce9da4c599be11f6d848270da/planner-issue220-toolset-identity.json`, SHA-256 `b52dd72b92cf900f90fefa3e75d7b8ddaf7a495475834afd7731ce16f88f3d89`; canonical source/MCP disk-at-import match without drift, export report is not supplied, and host-loaded definition equality remains unknown.
- Target `.github/plans/README.md` is still absent; installed pack conventions were used. This planner's only repository edit is the existing plan, without tests, Git, product edits, delegation, publication, archival, or file moves.

### Supplied full-review, settrace-acceptance, and ready-for-PR checkpoint — 2026-11-10 UPDATE

These are caller-supplied outcomes and dispositions. The planner did not run review, tests, Git, or publication. Artifact references remain in the original private artifacts root, and historical failed operations above remain retained.

#### Completed full actual native source review — W09

- **Actual request:** `debugpy_code_review` with `base_ref=59bc6a2726098fe9a8f21bca7a49410c276a7e98`, `include_committed=true`, `include_uncommitted=true`, `include_untracked=true`, and `lightweight=false`. Exact request: `review\full-native-review-1.request.json`, SHA-256 `19083ee3f0c4835296ced5449ffd437ee829979b273073e75043021dce572bf3`.
- **Actual source result:** `ReviewService.ai_review_local`, retained at `review\full-native-review-1.json`, SHA-256 `6e3326df5c5b570fa6b42527621c94a931cf9ac7aaeaa4433eb1f94fa19b048f`. Review completeness is **full** and `result_valid=true`.
- **Input coverage:** `manifest.json` and `diff.patch` under `review\review-input\20261111T002736555592Z-local-full-review-fb5558fcebe3\`. Caller inspected retained diff headers and reports all **seven** candidate files included: five tracked edits, the new plan, and the new test.
- **Stages:** Advocate, skeptic, architect, rules, and synthesizer all completed without stage errors. The review found no actionable defect or applicable rule violation. No code fixes were requested.
- **Informational comment:** Fingerprint `14fbfefb01a0d246`, `api.py` lines 43–51, says the panel did not verify the RCA. The exact underlying limitation is retained: Skeptic's attempted pytest collection could not import `debugpy`, so the panel did not independently reproduce causality. This was accepted as a truthful informational limitation, requiring no product change. The independent native RCA/adversary and before/after DAP proof remain separate evidence; the panel result does not replace them.
- **Disposition:** `review\full-native-review-1.disposition.json`. Approval eligibility is not a posted GitHub approval or merge authority. No actual review-finding repair was exercised, because no product change was required. The parent has the actual native result/hash and limitation.
- **Owner/scope preservation:** No alternate reviewer, relocated artifacts, plugin/cache edits, or different-root binding was used.

#### Separate passing settrace acceptance and baseline follow-up tracking

- `validation\settrace-breakpoint-acceptance\tests.json`: **30 passed**, SHA-256 `d2c8fc68dfc227c09528cd949a189c0ca4d40871cc8caf8f1865f69312b7e909`. `native_tests_executed=true`, `result_integrity_verified=true`, and `cleanup_verified=true`; **`backend_execution_verified=false` remains unchanged**.
- Selection covers the new API helper/order cases, subprocess-disconnect-before-wait unit, original shutdown socket cells, terminate-on-disconnect attach, cancel-wait, and `attach_api`. This is a separate actual native operation, not a proxy backend claim; the earlier four installed live-engine confirmations remain distinct.
- Baseline-only settrace exception timeout: tracked at [microsoft/debugpy2#223](https://github.com/microsoft/debugpy2/issues/223).
- Baseline-only stdlib-exclusion unit failure: tracked at [microsoft/debugpy2#224](https://github.com/microsoft/debugpy2/issues/224).
- These issues provide **tracking only**. The earlier timeout, invalid/aborted attempts, and valid 79-pass/1-fail operation remain visible; neither other behavior was repaired or counted passing, and their implementation remains outside the entrusted issue #220 scope.

#### Implementation ready for PR preparation — W10 handoff

- The caller declares implementation ready for PR preparation after the completed full review and separate settrace acceptance. Host-owned archival of this exact existing plan is the immediate next step, through the loaded source preparation skill and its required sequence. This is a status/work-item handoff, not archival by the planner.
- Caller found no conventional root or `.github` pull-request template. The host's source preparation skill is loaded and will preserve target policy, archive this existing plan through Git stage/move, validate the final candidate, commit/push the current App-managed branch `heejaechang-attach-startup-race`, and create the actual entrusted PR. These are future host actions, not completed receipts. Follow-up plan updates must use the archived path supplied by that owner; do not create an active duplicate or guess that path.
- No commits, push, PR, or watcher exist yet. CI, actual feedback repair, after-idle persistence, and human merge are not marked complete. Source issue [microsoft/debugpy2#220](https://github.com/microsoft/debugpy2/issues/220) stays open pending user-only merge. No release authority exists.
- On caller context resume, the **same explicit roots** were rebound. Refreshed policy SHA-256 remains `d8a55a8429fca22f3d84ef33597b8e00232de3a64b16fa6ab6aded3b54cd8f24`. Caller receipt `pilot-admission\resume-toolset-identity.json` has SHA-256 `b52dd72b92cf900f90fefa3e75d7b8ddaf7a495475834afd7731ce16f88f3d89`: canonical 635-file fingerprint `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`, pack `0.2.39`, running MCP PID `42856`, no canonical drift, host-loaded definitions still unknown.
- This planner also rebound the same roots and read the complete refreshed policy. Fresh editorial identity artifact: `native-sessions/08f7789ce9da4c599be11f6d848270da/planner-issue220-ready-for-pr-toolset-identity.json`, SHA-256 `5a14ebcd5fa30519bc1e814d4938fad7d703018954a9c99bc91fb9ca357d5032`. Canonical source/MCP disk-at-import still match without drift; host-loaded equality remains unknown. This is editorial bootstrap evidence, not debugger execution or lifecycle completion.
- The only repository edit by this planner is this bounded update to the existing plan. No files were staged, moved, archived, or published; no tests, review, product implementation, Git, or delegation were performed.

### Supplied host preparation/archive completion — 2026-11-10 UPDATE

This subsequent caller-supplied checkpoint supersedes earlier pending preparation/archive status, without changing historical evidence or scope. The planner updates this archived file only; it did not execute the host actions.

- Host/source preparation owner loaded the preparation/lifecycle skills, examined the target diff and conventional PR template locations, and found no template. PR body is retained privately at `publication\pr-body.md` under the original artifacts root.
- Actual host commands succeeded with `SKIP_PRECOMMIT=1`: `git add -- .github\plans\FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md`, followed by `git mv -- .github\plans\FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md .github\plans\archived\FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md`.
- At the host's verified archival checkpoint, filesystem invariants were `active_exists=false` and `archived_exists=true`; scoped Git status showed `A` only at the archived path, with no active duplicate. This records the supplied host observation, not a fresh Git-status claim after this editorial update.
- **Canonical `PLAN_PATH`:** `.github/plans/archived/FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md`. W10 preparation/archive is complete; no further move, archival, staging, or active-plan recreation is requested from the planner.
- W11 final focused native acceptance and lint will run after this archive on the unchanged product/test candidate. No product edits have occurred since full source review. Final validation/Git/publication are the next in-progress host work, not completed results.
- No commit, push, PR, or watcher exists yet. Historical artifacts, failures/limits, conservative backend flags, #223/#224 tracking-only scope, original worktree/artifacts roots, and user-only merge remain unchanged. This is a bounded factual path/status update, not a new plan or lifecycle.

### Pending execution evidence

W09 full review, separate settrace acceptance, and W10 host-owned preparation/archive now have supplied completion evidence. **In progress / next — W11:** final post-archive focused native acceptance/lint and entrusted commit/push/publication, with their actual results/identities still pending. **Downstream pending:** source watcher ownership/startup proof, CI/review follow-through, and independent after-idle persistence verification. No actual feedback-repair cycle has been exercised; human merge remains a separate user action. No future commit or PR identity is inferred. Archived status does not convert invalid attempts, tracked baseline-only failures, or conservative backend flags into passes or approvals.

## Decisions

Dates below are recording dates for supplied decisions, not invented dates of the original approval or experiments. Earlier entries retain their checkpoint-local state; subsequent full-review and host-archive checkpoints supersede their earlier pending-review/selector/preparation/archive status.

| Recorded date | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-10 | Reuse the supplied proven RCA, gate `PASS`, and adversary `SURVIVED`; do not rediscover strategy. | Approved handoff supplies actual failure/control and independent challenge. This is bounded materialization. |
| 2026-11-10 | Correct the calling-thread configuration boundary with its stable live caller chain and existing backend/breakpoint selection; reuse shared existing-frame activation. | Supplied strategy targets the demonstrated producer/arming gap without another broad startup scan or indiscriminate code enabling. Exact interfaces are implementation hypotheses. |
| 2026-11-10 | Preserve settrace installation and current selection/cancellation/direction/no-wait behavior; assess other paths only to document limits. | Supplied acceptance and scope exclude a broader attach-safety repair. |
| 2026-11-10 | Establish the failing native regression before behavioral edits, then repeat the same causal spike and uninstrumented journey. | Supplied verification sequence requires actual before/after proof rather than extrapolation from the instrumented control. |
| 2026-11-10 | Require the full actual native review, not lightweight review or an alternate owner. | Explicit entrusted requirement covers the complete real candidate and preserves genuine failures and scoped recovery. |
| 2026-11-10 | Require source PR preparation and host-owned plan archival before final publication/monitoring; keep one source watcher on original resources. | Supplied lifecycle scope and fallback conventions separate implementation closeout from CI/review and prohibit competing lifecycle owners. |
| 2026-11-10 | Merge is user-only; no release or unrelated implementation. | Original approved workflow and explicit scope boundary. |
| 2026-11-10 | Record the implemented optional-frame correction without changing the bounded RCA or no-argument scan/selection/step semantics. | Caller-supplied implementation preserves initial settrace installation and arms the stable caller chain only after tracer startup and the entrusted configuration waits. The installed forced case still misses during the initial scan and is rescued before wait return. |
| 2026-11-10 | Exclude the invalid deterministic internal-connect cell; retain order-unit and actual installed internal-wait DAP proof instead. | The blocking internal wait could not announce under that forced scheduling. Its integrity/cleanup were false, so it cannot substitute for the two valid intended before-fix failures. |
| 2026-11-10 | Close focused validation with explicit baseline-only limitations, not a blanket all-tests-pass or backend-flag claim. | Caller supplies monitoring 94 passes, valid settrace 79 passes / 1 baseline-reproduced failure, a separately baseline-reproduced exception timeout, and four actual uninstrumented installed backend/path checks. Native-operation backend verification remains conservative; remaining selectors have no result yet. |
| 2026-11-10 | Make full actual native source review the next in-progress work; keep preparation/archive/publication/watcher pending. | Required full review has not run. This bounded maintenance does not authorize planner execution, archival, Git, publication, or another lifecycle owner. |
| 2026-11-10 | Complete W09 from the actual full native review and accept its one informational reproduction limitation without a product change. | Full/result-valid review included all seven files and all five stages completed without errors; no actionable defect or applicable rule violation. Skeptic could not import `debugpy` during attempted pytest collection, so panel-independent causality remains unverified. Separate native RCA/DAP evidence is preserved; no actual finding-repair cycle or GitHub approval is claimed. |
| 2026-11-10 | Record separate 30-pass settrace acceptance and track unrelated baseline behaviors in #223/#224 without expanding scope. | Native execution/integrity/cleanup are verified, but backend verification remains false. Original failures stay retained; issue creation is tracking, not repair. |
| 2026-11-10 | Record implementation ready for PR preparation and hand immediate archival to the host/source preparation owner. | User's entrusted lifecycle remains with its original owner. Planner updates this existing plan only; host archival/final validation, commit/push/publication, source watcher, CI/feedback work, after-idle proof, and human merge are not completed by this milestone. |
| 2026-11-10 | Record W10 host preparation/archive complete and use only `.github/plans/archived/FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md` for further updates. | Caller supplies successful host stage/move and active-absent/archive-present verification. W11 final focused validation/Git/publication is in progress and next; downstream work remains pending. No new plan, repeated archival, staging, or execution by the planner. |

## Risks / unknowns

- Focused implementation/validation milestones are complete only within the supplied evidence scope. The native regression has two valid intended before-fix failures and a passing causal spike; invalid earlier attempts remain excluded.
- The broad settrace exception selection times out on unchanged baseline and candidate; the valid broader settrace operation still has one host-specific stdlib-exclusion failure reproduced on unchanged baseline. They are tracked in [#223](https://github.com/microsoft/debugpy2/issues/223) and [#224](https://github.com/microsoft/debugpy2/issues/224), respectively. Neither baseline-only limitation is repaired or counted passing; their implementation is outside this task.
- Separate settrace breakpoint acceptance passed 30 with native execution/integrity/cleanup verified. Do not extrapolate that selected operation to the complete settrace suite or erase the retained earlier failures.
- Four uninstrumented installed DAP checks observe the expected live monitoring/settrace engine and both waiting paths. These observations do not change native-operation `backend_execution_verified=false` or establish general backend/platform coverage.
- Exact historical Windows ARM64 / Python 3.15.1 failures and frequency are not established on this selected CPython 3.14.6 / Windows AMD64 host.
- General nonwaiting and free-threaded attach guarantees remain unproven and out of scope. Preserving no-wait behavior is a regression guard, not a new guarantee.
- Host-loaded agent/skill definition equality remains unknown despite canonical disk/MCP-source identity. Do not equate admission receipts or binding with debugger execution.
- Full native review is complete with no actionable defect, but the panel did not independently reproduce causality: Skeptic's attempted pytest collection could not import `debugpy`. Retain that informational limitation and the separate native RCA/adversary/before-after DAP evidence; do not describe the panel as an independent runtime confirmation.
- Review approval eligibility is not a posted GitHub approval or merge authority. No actual review-finding repair was exercised, and no CI/feedback-repair completion follows from the clean review.
- Host-owned preparation/archive is complete and the canonical path is `.github/plans/archived/FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md`. Final post-archive native acceptance/lint, successful commit/push/publication, and downstream lifecycle receipts remain pending; do not pre-count them, stage/move/archive through the planner, or recreate an active plan.
- Watcher after-idle ownership/liveness has not been established. Startup alone is insufficient; preserve the original published resources and independently verify after the initiating turn ends.
- No PR URL, number, head, watcher PID/birth/command/run_id, or owner receipt exists in the supplied handoff. Publication/monitoring are not complete.
- Beads availability was not probed in this bounded request; no Beads integration is used. This plan is the source of truth.

## Learnings

- **Supplied finding to retain:** Capturing a top frame does not transitively snapshot the cross-thread caller chain; a generator return can truncate traversal before existing user code is reached.
- **Supplied evidence distinction:** An ordering-only real-scanner control and an independent failure/control challenge support the demonstrated mechanism. The invalid `sys.argv[0]` instrumentation attempt must remain visibly separate.
- **Supplied instrumentation correction:** The corrected probe identifies the target with `__main__.__file__`; the original user program/test remains unchanged.
- **Captured implementation checkpoint:** The bounded post-configuration activation guarantee, actual monitoring/settrace observations, uninstrumented results, and remaining platform/attach limitations are recorded above. The initial scan may still miss; the explicit stable caller-chain activation supplies the rescue before the wait returns.
- **Supplied validation distinction:** Actual installed path/live-engine observations and conservative native-operation backend flags are different evidence. Baseline-reproduced failures and invalid/aborted native operations must remain visible alongside passing focused checks.
- **Captured review/acceptance checkpoint:** Full review, the accepted informational independent-reproduction limitation, separate 30-pass settrace acceptance, and baseline-only tracking issues are recorded above. A completed review panel is not itself independent runtime proof, a repair exercise, a posted GitHub approval, or merge authority.
- **Captured archival checkpoint:** Host preparation/archive completion and the no-active-duplicate invariant are recorded above. The existing archived plan, `.github/plans/archived/FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md`, remains the sole authoritative plan.
- **Pending closeout capture:** Record final post-archive validation, actual Git/publication/watcher identity, CI/feedback outcomes, and independent after-idle liveness through bounded updates to `.github/plans/archived/FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md`. No additional documentation change or broader strategy is authorized by these learning entries.

## Next steps

1. **Original host / source publication owner — W11, in progress / next:** Run final focused native acceptance and lint on the unchanged product/test candidate after the completed archive, then complete entrusted commit/push on current App branch `heejaechang-attach-startup-race` and create the actual PR using the prepared private body. **Exit:** Actual final validation outcome, successful push, published PR URL/number/head, and canonical archived plan path retained. No final-check pass, future commit, PR, push, CI success, approval, or merge is pre-counted; source issue #220 remains open pending user-only merge.
2. **Original host / source watcher — W12, pending:** After publication, start only the source watcher on the original published worktree/artifacts; retain URL, PR/head, PID/birth/command/run_id, owner receipt, and responsiveness/source-state proof. Report to the parent and end the active turn for independent after-idle verification. **Exit:** Single source owner with actual startup and independent after-idle persistence evidence, not merely a requested monitor.
3. **Source watcher / entrusted repair owners / user — W13, pending:** Continue entrusted CI/review follow-through and hand the actual PR to the user for merge. **Exit:** Real CI/feedback outcomes and any actually needed repair results recorded; no claim that a feedback-repair cycle has already occurred. Baseline-only #223/#224 remain tracking outside this implementation scope. Merge is the user's separate action; no agent merge or release.

Send milestone facts back to the same `_DebugpyPlanner` writer in bounded `UPDATE` requests with `PLAN_PATH: .github/plans/archived/FIX_220_API_ATTACH_STARTUP_RACE_PLAN.md` only. This checkpoint records completed full review and host-owned preparation/archive, not completed final validation, Git/publication, watcher/CI/feedback work, after-idle persistence, or human merge. Do not recreate the former active plan.
