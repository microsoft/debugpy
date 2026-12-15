# Fix #348: Restore raised exception caller details

**Status:** Implementation, scoped final validation, focused source review, and archival are complete for the unpublished #348 publication candidate per the trusted-host checkpoint. The candidate base `9292bc27eab56bca3dcd152eee8a17cf43b92866` contains provider-confirmed merged #346. This archived file is the only plan. Exact-branch publication, #348 provider CI and approval, Watcher handoff, and protected merge remain pending; this checkpoint does not clear a merge.

## Context

- **Source:** [microsoft/debugpy2#348](https://github.com/microsoft/debugpy2/issues/348). No issue comments or issue artifacts are in scope.
- **Goal and user impact:** At a live raised-only DAP stop for the reported handled `ValueError`, the exception details should show the visible module caller above the raising line. In the reported baseline, the ordinary call stack showed both frames, but the exception details omitted the caller.
- **Related evidence:** The Windows x64 v1 comparison from [#337](https://github.com/microsoft/debugpy2/issues/337) / [PR #349](https://github.com/microsoft/debugpy2/pull/349) supports the expected behavior. That comparison is not being changed or rerun. Full v1 formatting and other parity gaps are out of scope.
- **Handoff scope:** The trusted host archived this plan and owns verification, commit, push, and publication of the exact issue-linked candidate, followed by handoff to one persistent source PR Watcher. [PR #346](https://github.com/microsoft/debugpy2/pull/346) landed on `main` first; any separately entrusted protected merge of #348 still depends on normal provider gates.

## Constraints & policies

- Keep the change in the shared resident exception-details path for both tracing backends. Do not change trace callbacks, exception history, the selected frame, or the ordinary DAP stack.
- Reuse ordinary stack visibility (user/internal classification, Just My Code, and path filtering). Apply the existing signed `maxExceptionStackFrames` selection to details only. Do not publish frame handles when assembling the exception details.
- Use the existing exception test file and native DAP harness. Keep Python 3.10+ compatibility and repo import boundaries. Exercise monitoring and settrace with both source and packaged installs; record the actual interpreter, platform, backend, layout, and outcomes rather than inferring wider coverage.
- Retain exact-config evidence privately. The safe summary can be referenced by its session-relative path; native raw logs are not publishable.

## Acceptance Contract

1. **Observable change**: When a raised-only stop catches the handled `ValueError`, `exceptionInfo.details.stackTrace` includes the visible module caller above the raising line.
2. **Success criteria**:
   - [x] Both `MonitoringEngine` and `SettraceEngine` show the visible caller in live raised-only exception details. The earlier exact reporter replay showed `<module>:8` above `raise_it:3` in unlimited details.
   - [x] Unlimited, positive, and negative frame limits and the exclusion case preserve the existing signed selection and visibility rules in the details on both backends.
3. **Regression guard**:
   - [x] Ordinary DAP `stackTrace` remains top-first (`raise_it:3`, then `<module>:8` in the earlier exact replay) and is unaffected by `maxExceptionStackFrames`.
   - [x] Existing exception-policy guards pass; in the earlier exact reporter replay, resume printed `handled` and exited zero.
   - [x] Uncaught and `userUnhandled` retain the saved-traceback behavior in the scoped selection.
   - [x] The final focused audit probe returned the expected response with zero `tb_frame` audit callbacks under the tracing lock.
   - Summary text must not change, and synthetic and post-mortem cases must still use the saved traceback. The earlier source evidence includes saved/post-mortem coverage; no separate final replay of these cases or summary text is claimed.
4. **Scope boundary**: Live raised-only caller context in exception details, focused regression coverage, and README documentation. No full v1 formatting parity, other parity fixes, or changes to exception-stop behavior.

## Strategy

1. **Preserve the exact repro and RCA.** Keep the corrected launch settings, same-stop wire and resident observations, and baseline evidence for both backends.
2. **Keep the correction focused.** The final shared resident details path enriches only live raised stops. It snapshots paused caller links and locations under the tracing lock, then checks traceback frame identities, filters, and formats outside it. Focused regression coverage and README documentation preserve the agreed exception-details and frame-limit scope.
3. **Validate and review.** The final source and required noneditable packaged selections exercise both backends. The final checkpoint records scoped quality, native DAP, audit-probe, and source review results separately from the earlier exact reporter replay.
4. **Hand off to the trusted host.** The host has archived this plan. Next, verify and publish the exact worktree branch, then track normal CI and review through one persistent source PR Watcher. #346 is already merged and contained in the candidate base; #348's protected merge remains gated.

## Work items

| ID | Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W1 | Preserve exact repro and RCA | Recorded from handoff | DebugpyFix | Corrected config, baseline DAP comparisons, same-stop probes, and RCA gate results are recorded with the private evidence reference below. |
| W2 | Finalize correction, tests, and docs | Complete | DebugpyFix | Five tracked product/test/doc files implement the agreed scope. The dispatch mock checks the outside-lock request boundary. W3 records proof for the final candidate, including the late regression refinements and exact ordinary filtered-stack assertion. |
| W3 | Run final native and quality validation | Complete (scoped) | DebugpyFix | The final checkpoint records the passing source subset, required noneditable packaged run on both backends, focused audit probe, scoped quality checks, and coverage limits. |
| W4 | Resolve source review | Complete; no actionable findings | Source review owner / DebugpyFix | Final Source ReviewService completed all stages and synthesis with no error. Its probe was not the full DAP test. This is not a provider review or a GitHub approval. |
| W5 | Archive the active plan | Complete | Trusted host (PR preparation) | The host staged and moved the exact plan. The active path is absent, and the archive is the only plan; use it for all subsequent updates. |
| W6 | Commit, push, and publish | Pending; candidate unpublished | Trusted host (source publication) | Verify the exact validated candidate and base, commit and push without rewriting the branch, and publish one issue-linked PR. Verify the provider PR identity and exact pushed head. |
| W7 | Monitor CI and PR review | Pending; Watcher, provider CI, and approval unverified | Source PR Watcher owner | One persistent source Watcher tracks the verified PR, with pushes limited to fast-forward and no remote protection changes. Required provider CI and review must be valid at the exact current head. |
| W8 | Perform and verify protected merge | Pending; #346 prerequisite met, #348 not cleared | Trusted host | Confirm any separately authorized #348 merge through normal protections only, after required CI and approval at the exact head, without force push or bypass. Record the exact PR, base, provider-reported merge SHAs, and confirmed order. |

### 2026-12-03 checkpoint: earlier W2–W4 evidence (historical)

These are supplied results for the candidates actually exercised, not results from this plan update. The earlier reproduction, independent RCA, and negative controls are retained unchanged.

- **W3 — Exact DAP reporter replay:** Passed on Windows 11 build 26300 AMD64, CPython 3.14.6, with actual `MonitoringEngine` and `SettraceEngine`. The raised-only exception details showed the module caller (`<module>:8`) above `raise_it:3`; ordinary `stackTrace` retained `raise_it:3` then `<module>:8`. Resume printed `handled` and exited zero.
- **W3 — Integrated source and quality checks:** The clean Windows CPython 3.14.6 source run on `a22e9bfda18e849141e82ed31333d3b5e4402ac7` (disjoint #338 integration) passed **96 cases**, with no skips or errors and verified owned cleanup. It covered frame-limit and exclusion variants, ordinary stack, conditional raised and `userUnhandled`, uncaught/saved/post-mortem, request dispatch, and trace/position guards. Ruff, configured import contracts, and `git diff --check` passed on that source candidate. Private evidence: `issue-348/native-integrated/tests.json` (SHA-256 `d42da7deb1b6c34ae3a6614daa15c063dfc75ba7b40218fca611a644a28d9f6c`).
- **W4 — Source review:** Standalone Source ReviewService, using supported SDK execution, completed all stages and synthesis with no actionable findings. Its isolated probe verified ordering, signed frame limits, and traceback preservation. The one verified informational note called for real DAP on both backends; the native run supplied that proof for the runtime diff reviewed at that checkpoint. Earlier API rate-limit attempts produced no findings. Private evidence: `issue-348/standalone-review.json` (SHA-256 `1ba283c36ab85f9148d7ba393ee64e07e6312aa7d5f237a6ff8dd6f913d266fc`).
- **W3 — Limits at that checkpoint:** The earlier source result did not cover the late refinements, including the exact ordinary filtered-stack assertion, or the required noneditable packaged run. The final checkpoint below records those scoped results for the final candidate.

### 2026-12-03 checkpoint: exact #348 publication candidate

These are trusted-host handoff results for the unpublished candidate, not checks run during this plan update.

- **Candidate base and W5 — Archival:** The provider confirmed that #346 merged into `main` at `9292bc27eab56bca3dcd152eee8a17cf43b92866`. The host fast-forwarded the unpublished worktree using fetched `main` over the disjoint #346 change; that merge commit is the supplied candidate base. The host staged and moved this exact plan with `git mv`. At handoff the active path was absent, no duplicate existed, and Git status showed one archived plan addition.
- **W3 — Final runtime scope and audit probe:** Only live raised stops get caller enrichment. The final candidate snapshots paused caller links and locations under the tracing lock; audited traceback frame identity checks, filtering, and formatting happen outside it. The pre-adjustment probe observed **2 locked** `tb_frame` audit callbacks. The final repeat returned the correct response with **0 locked and 6 unlocked** callbacks, preserving the existing outside-lock request boundary.
- **W3 — Final source regression subset:** **14 passed**, including caller inclusion and exclusion on both backends and all six request dispatch cases.
- **W3 — Required final packaged validation:** Noneditable Windows x64 CPython 3.14.6: **96 passed, 0 skipped, 0 failures, 0 errors**. The selection includes all eight new DAP cases on monitoring and forced settrace and the existing signed-limit, stack, uncaught, `userUnhandled`, conditional, dispatch, and tracing guards. Import was verified from tox `Lib/site-packages`, with installed `frames.py` matching the final candidate. Private JUnit: `issue-348/tox-packaged/py314/issue-348-final.xml` (SHA-256 `9dd94926bfc33e49d803ef81f6ab97ea72b58a0f8e73b0cf71e0cbfbeaebb33a`).
- **W3 — Final scoped quality:** Ruff, all three import contracts, and `git diff --check` passed. Pyright reported no diagnostics on changed lines; pre-existing errors in analyzed files remain.
- **W4 — Final focused source review:** Source ReviewService completed all stages and synthesis with no actionable findings and no error. Its own probe was not the full DAP test, and this result is not a GitHub approval. Private evidence: `issue-348/final-source-review.json` (SHA-256 `7a7b72d1f0264fdc31c441bab8b79b929173a3f4fdbc5054b8c2fa3c7f4bc956`).
- **Remaining limits:** Optional CPython 3.10 and 3.14t runs were underway at handoff and are not included in the stated results. No full OS or interpreter/backend matrix is claimed. #348 publication, exact-head provider CI and approval, Watcher handoff, and protected merge are not verified.

## Investigation log

These are historical handoff results, not runs performed during plan drafting. Candidate validation and review are recorded in the checkpoints above.

- **Exact baseline:** Remote-main revision `ce4e0febe4bafc40cf98a452378fb1f68e263812`, after #335. Windows 11 build 26300 AMD64, CPython 3.14.6, `internalConsole`, explicit `justMyCode=true`, explicit `subProcess=false`, and raised-only exception filtering.
- **Native DAP reproduction:** One failing boundary case per backend. On both, ordinary `stackTrace` returned `raise_it:3` then `<module>:8`; `exceptionInfo.details.stackTrace` returned only `raise_it:3`. In each case the debuggee printed `handled` and exited zero.
- **Causal evidence:** Two separate successful same-stop probes observed only `raise_it:3` in the raw saved traceback, `<module>:8` via live `f_back`, and identical direct resident and wire details. The evidence locates the omission in details assembly, not in the live stack or DAP transport. The RCA adversary caught the initial attempt's missing explicit `subProcess` setting; the corrected exact-config evidence superseded that attempt. `RCA_GATE PASS`; `RCA_ADVERSARY SURVIVED`.
- **Private safe evidence:** `issue-348/rca-evidence-explicit-config.txt` (relative to the bound session's files directory). Do not publish native raw logs.
- **Regression cells:** Baseline: 6 of 8 failed as expected for the missing caller; 2 innermost-limit cases passed. After the product spike, all 8 passed, as did all 4 exact replay/causal probe cells.
- **Early combined source run:** 43 passed; one old dispatch mock lacked the new request interface. The handoff reported that the mock was then updated. The later checkpoints record clean source evidence, packaged validation, and source review.

## Decisions

| Recorded | Decision | Rationale |
| --- | --- | --- |
| 2026-12-03 | Use the corrected explicit-config reproduction as the baseline. | It matches the report, including `subProcess=false`, and survived the RCA challenge. The v1 comparison is supporting evidence only. |
| 2026-12-03 | Restore visible live callers in exception details only. | The caller is already available in the ordinary live stack, and the resident and wire responses agree on the omission. The saved traceback and other stop modes need no change. |
| 2026-12-03 | Keep the spike results provisional at that stage and defer archival and publication to the trusted host. | Final validation and review were not yet recorded. The final checkpoint supersedes that provisional status and records host archival; it does not clear provider merge. |
| 2026-12-03 | Preserve the outside-lock request boundary for live raised details. | Snapshot paused caller links and locations under the lock; check audited traceback frame identities, filter, and format outside it. The final audit repeat returned the correct response with no locked callbacks. |
| 2026-12-03 | Publish only the exact validated candidate and retain the archive as the sole plan. | #346 is provider-confirmed merged into the candidate base; #348 publication, Watcher, exact-head CI and approval, and protected merge are separate pending gates. |

## Risks / unknowns

- The final noneditable packaged result is specific to Windows x64 CPython 3.14.6 and the exercised monitoring and forced settrace cases, not the full OS or interpreter matrix. Optional 3.10 and 3.14t results are not part of this checkpoint.
- Caller traversal can change what details show if visibility or signed-limit behavior diverges from the existing rules. The exclusion cases and ordinary-stack control guard this boundary.
- The #346 prerequisite is satisfied, but #348 provider readiness and exact PR head are not established. Do not treat local validation, focused source review, or Watcher activity as proof of approval or protected merge.

## Learnings

- At this exact stop the saved traceback and the live call stack answer different questions. Comparing both at the same stop, then comparing resident and wire details, distinguished a details-assembly omission from transport loss.
- Record explicit launch flags when replaying the report. A zero debuggee exit does not establish that the DAP details assertion passed.

## Next steps

1. **Trusted host (W6):** Verify the exact candidate against the validated change and base, commit and push the branch without a force push, and publish one issue-linked PR. Exit when the provider confirms the PR identity and its head matches the exact pushed candidate.
2. **Trusted host / source Watcher owner (W7):** Hand the verified PR to one persistent source Watcher scoped to fast-forward pushes without changing remote protections. Exit when the Watcher handoff is recorded and required provider CI and review are valid at the exact current head. Keep follow-ups in this archive.
3. **Trusted host (W8):** Keep protected merge pending. #346 has landed first, but #348 is not cleared by this checkpoint. W8 closes only with separately authorized, provider-confirmed merge through normal protections at the exact eligible head, without force push or bypass, and with the merge SHA and order recorded.
