# Issue 253: Watchdog completion independent of parent logging

## Context

- **Source issue:** microsoft/debugpy2 #253 — https://github.com/microsoft/debugpy2/issues/253.
- **Goal:** Keep valid watchdog protocol completion independent of contended parent diagnostic logging without weakening real hang detection; retain actionable phase/thread timeout diagnostics and guardian cleanup.
- **Authority:** `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: approved_handoff`. The original user selected the direct native DebugpyFix end-to-end entry for issue 253. The supplied surviving technical decision is in private artifact `issue-253/rca-evidence.md`, with `RCA_GATE: PASS` in `issue-253/rca-gate.txt` and `RCA_ADVERSARY: SURVIVED` in `issue-253/rca-adversary.txt`. The caller's `HANDOFF_CONTEXT` supplies the approved acceptance, scope, pending milestones, and permissions.
- **User impact:** A responsive real watchdog worker can be declared hung and killed even after its valid acknowledgement has been decoded, because parent protocol logging waits for a contended diagnostic lock.
- **Current phase:** Archived and final candidate validated; ready for entrusted commit/base synchronization/push/PR. Implementation/regression, evidence verification, source-owned local review, focused adjacent validation, and applicable quality gates are complete on supplied evidence; bounded RCA remains PASS/SURVIVED.
- **PR state:** No publication has occurred and no PR URL or creation receipt is supplied. Commit/push/PR, CI, and persistent monitoring remain pending; readiness is not merge or workflow terminal success. Merge/release are not authorized.
- **Checkpoint authority:** `issue-253/publication-readiness.md`, supplied for this bounded `PLAN_REQUEST: UPDATE`; the earlier implementation/review checkpoint remains historical context. Final results, hashes, archival, and limits are recorded below without new investigation or test execution.
- **Artifact:** This is the same single issue-253 implementation plan, now archived by the trusted host. The former active path is absent, this archive is present, and no active `*253*` duplicate exists on supplied host evidence. Do not recreate an active copy; ongoing handoffs use only the archived `PLAN_PATH` below.

### Bound continuation context

| Item | Supplied/current value |
| --- | --- |
| Repository | `microsoft/debugpy2` |
| Worktree | `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-special-disco` |
| Existing App-owned branch | `heejaechang-debugpy-end-to-end-trial` |
| Baseline revision | `8d71d3db66c6885d9fde390856e8c5739b5566a5`; supplied clean before this plan was created |
| App-selected base | `origin/main`; fetch succeeded, HEAD and fetched base both remain the baseline revision, with no incoming commits |
| Current candidate | Authorized dirty source on the same baseline/worktree/branch; no new commit or publication is asserted |
| Canonical PLAN_PATH | `.github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md` |
| Private artifact root | `C:\Users\hechang\.copilot\session-state\51d10272-1f95-4c17-a338-bbec73551fcf\files` |
| Bound policy artifact | `native-sessions/8613028178364240802fc256c96431ac/root-policy.txt` |
| Installed pack | `C:\Users\hechang\.copilot\installed-plugins\_direct\profile-plugin-f0073a02` |
| Plan writer | `_DebugpyPlanner`; downstream owners supply bounded facts and requested edits |

Artifact paths below are relative to the private artifact root unless explicitly identified as repository paths. Keep those artifacts private and available when handing off. Their private paths are evidence references, not files to commit.

### Scope and entrusted lifecycle

- **In scope:** Watchdog/test-harness-only failing native regression, bounded causal spike/fix, direct native verification, applicable focused adjacent validation, source-owned review and dispositions, quality gates, then entrusted commit/push/PR and persistent source PR Watcher CI/review/conflict handling until human merge readiness.
- **Out of scope:** Changes to shared DAP messaging behavior, unrelated issues, merge, release, claims about the cause of the original historical CI failure, new coordinators/sessions/branches, another issue pipeline/publication controller, or a competing PR monitor.
- **Permissions:** The original end-to-end task already entrusts investigation, implementation, native validation/review, commit/push/PR, and source watcher handling. Do not request repeated approval for those already entrusted actions. Merge and release remain excluded.
- **Planner boundary:** This bounded update only records the supplied checkpoint and requested status/decision edits. The planner does not implement, run tests, operate Git, publish, archive, or start monitoring.

## Acceptance Contract

1. **Observable change:** A responsive real watchdog worker with a promptly decoded valid acknowledgement is not timed out or killed merely because parent info logging is blocked. Genuine worker unresponsiveness still produces the existing timeout and cleanup.
2. **Success criteria:**
   - [x] Real worker/guardian/pipes/child and contended parent logging, with valid acknowledgement promptly decoded -> registration completes successfully and the responsive worker is not retired as hung.
   - [x] Same-lock logging-disabled control -> registration also succeeds.
   - [x] Parent outgoing protocol and startup timed-stream paths under diagnostic contention -> valid protocol progress is not gated by blocking synchronous parent diagnostics; an acknowledgement-read-only fix is insufficient.
   - [x] Same reported harness boundary and discriminating control confirm the correction; an independent run without investigative instrumentation confirms the fixed behavior.
   - [x] A future genuine timeout retains useful per-operation phase timing and initiating/I/O thread facts without reintroducing a blocking logging dependency into liveness completion.
3. **Regression guard:**
   - [x] The unchanged three-second timeout still detects a genuinely unresponsive worker.
   - [x] Synchronized `completed`/`timed_out` ownership remains correct; a late completion does not take retirement ownership back from a timeout.
   - [x] Durable registration ledger and guardian orphan cleanup continue passing, with owned child/worker/guardian cleanup verified.
   - [x] Normal shared messaging defaults and DAP messaging behavior are unchanged.
   - [x] Current native watchdog suite passes on ordinary CPython and actual GIL-disabled free-threaded CPython; applicable focused messaging and debugger registration smoke results are recorded separately.
4. **Scope boundary:** Watchdog/test-harness liveness and diagnostics only. No increased timeout as a substitute for correcting the dependency, no shared DAP semantic change, no historical CI-cause assertion, no merge/release, and no broad tracing-backend or release-readiness claim.

Checked boxes record supplied implementation/native evidence, not tests run by this planner. Eight real-worker logging/control cases cover write, acknowledgement read, guardian startup, and worker startup. Final post-archive ordinary watchdog validation is 32 passed; the prior complete current actual GIL-disabled suite remains 32 passed in one cell/repetition. Independent uninstrumented confirmation remains valid in all four interpreter/logging cells, including owned cleanup. Shared DAP implementation/defaults are unchanged in the supplied complete-diff reading; final focused messaging adds 27 passed and 23 platform skips, and four real breakpoint/continue/disconnect sessions pass. Final native totals are 63 passed, 23 skipped, zero failures/errors. These close the two combined regression guards without claiming full-platform/backend parity or release readiness. Original reporter bug-characterization assertions do not count as passing fixed-behavior tests.

## Constraints & policies

- Target `.github/plans/README.md` was absent when materializing this plan. The installed pack's `.github/plans/README.md` supplies the fallback conventions. It specifies the required plan contents and closeout but no separate enumerated canonical work-item list; the table below materializes the applicable milestones explicitly supplied in the handoff.
- Keep `.github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md` as the one authoritative issue-253 plan. Do not recreate the former active plan, write plans into the pack or another checkout, or overwrite target instructions or definitions.
- Inherit the existing workspace/artifact/interpreter binding; do not retarget this server. Preserve the selected debugger and automation environments. Native environment recovery uses the canonical source preparation owner rather than weakened checks or manual dependency installation.
- Use the target's native regression harness. The supplied existing watchdog selector is repository path `tests/tests/test_watchdog.py`; any implementation/test placement remains for the implementation owner to verify, not a directive inferred from this plan.
- Behavioral changes require actual failing and passing evidence. Select the smallest faithful proof; use debugger inspection if unresolved runtime state, ordering, concurrency, or competing producers require it. The completed RCA gate does not require additional debugger evidence for the already established cause. Verify the changed behavior again without investigative instrumentation.
- Keep IPC, DAP, adapter/server, tracing-callback, editor, and native-code observations distinct. A configured/default backend is not evidence that a tracing callback ran.
- Preserve ownership of processes, tasks, sessions, and cleanup. Join actual owned work before removing its resources; never infer orphan cleanup from counts or terminate processes by executable name.
- Keep private debugpy2 source/evidence out of public debugpy replies. Publication remains in the originally entrusted private target scope.
- Downstream implementation/publication owners retain repository quality-gate and successful-push responsibilities; the planner performs neither Git operations nor publication.
- Trusted-host archival under `debugpy-pr-preparation` and final post-archive candidate validation are now complete on supplied evidence. The planner records these results only; it performs no move or lifecycle execution. All ongoing updates use `.github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md`, with no active copy.
- Monitoring belongs to the source WatchManager/PrMonitor and its persistent UI. PR creation and ready-for-merge are not monitor completion; human merge remains a separate excluded action.
- Beads was not requested or used. Availability was not probed in this editorial operation; the plan is the source of truth.

## Strategy

This is the supplied approved direction, not a new discovery result. Implementation APIs remain the implementer's choice within the bounded scope.

1. **Native red regression:** First write and run a faithful native fixed-behavior regression against the current buggy behavior. Preserve real watchdog registration, logging contention and its control, unchanged deadline, and cleanup. Retain the actual failing result.
2. **Watchdog-specific correction:** Remove blocking synchronous parent protocol diagnostics from watchdog timed operations while retaining lightweight phase/thread facts for timeout diagnosis. Cover parent outgoing/startup timed-stream dependencies, not just acknowledgement reading. Preserve shared messaging defaults, real timeout behavior, terminal state ownership, ledger, and guardian ownership.
3. **Direct behavioral proof:** Verify the same mechanism, logging control, and original reported harness boundary, plus independent uninstrumented confirmation. Record outgoing/startup coverage separately because those forced-contention cases were not independently executed during RCA.
4. **Native regression and adjacent validation:** Run the current watchdog suite on ordinary and actual GIL-disabled free-threaded CPython, then applicable focused messaging and debugger registration smoke. Record actual environments, revision, results, unsupported combinations, and remaining limits without inferring a wider backend matrix.
5. **Review and quality closeout:** Obtain source-owned review and evidence-based dispositions; finish applicable quality gates. Update this plan with actual results and explicitly mark readiness for PR preparation only when the implementation milestones are met.
6. **Entrusted publication and persistent monitoring:** Continue from completed trusted-host archival and final candidate validation to commit/base synchronization/push/PR on the existing branch and App-selected base. Preserve the actual PR URL/receipt and establish one persistent source monitor owner. Continue entrusted CI/review/conflict handling, retaining monitoring while waiting for human merge. Use only the canonical archived `PLAN_PATH`; do not mark unfinished lifecycle work complete.

### Verified bounded root cause

- **Observed mechanism:** The supplied RCA establishes that watchdog `_invoke_locked.exchange` / `_run_operation` include blocking diagnostic logging from `JsonIOStream.read_json` -> `_log_message` -> `log.write` in worker-liveness completion. The decoder already holds the correct `['ok']`; operation completion waits for a diagnostic side effect.
- **Producer/consumer distinction:** The watchdog caller selects the wrong dependency boundary for liveness. Shared decoding is correct. The correction belongs in watchdog-specific stream/caller dependency selection, not global DAP messaging semantics or a longer timeout.
- **Consumer contract:** The exchange requires exactly `['ok']`; completion is published only after the exchange returns. A real timeout must retain synchronized terminal ownership and retirement.
- **Evidence status:** `EVIDENCE_KIND: runtime-probe`, `HYPOTHESIS_RESULT: CONFIRMED`, `RCA_GATE: PASS`, `EVIDENCE_REQUIRED: none`, `RCA_ADVERSARY: SURVIVED`. These are supplied completed RCA results, not fix-validation results.
- **Boundary:** Real harness registration -> durable ledger -> timed exchange -> real encoded command/pipe -> worker -> valid acknowledgement -> parent decoder -> synchronous diagnostic wait -> timeout. This proves the controlled current-checkout mechanism, not the cause of historical CI.
- **Location references:** The names above are supplied observed RCA locations. They do not prescribe a particular implementation API or require editing the shared messaging module.

## Work items

`Done (supplied)` means completed evidence from prior owners, not work executed by this planner. Implementation closure is grounded in the supplied implementation checkpoint, not inferred from RCA completion. Final candidate, publication, and monitoring results remain separate.

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W01 | Source issue, original scope, permissions, acceptance | Done (supplied; recorded here) | Original DebugpyFix owner / planner | Issue URL, entrusted boundaries, acceptance, and continuation context preserved |
| W02 | Faithful bounded RCA and discriminating controls | Done (supplied) | Investigation owner | Exact reporter journey, live wire/decoded/frame evidence, ordinary/free-threaded failure/control, and limits retained |
| W03 | RCA gate and independent challenge | Done (supplied) | RCA gate/adversary owners | Gate PASS, no further evidence prerequisite, adversary SURVIVED; no claim that a fix was validated |
| W04 | Canonical preparations and prior ordinary watchdog baseline | Done (supplied) | Native validation owner | Both preparations retained with hashes; prior ordinary baseline recorded as 23 passed; modified-source results recorded separately in W08 |
| W05 | Failing faithful native regression | Done (supplied) | Implementation owner | Before product edits: two enabled-logging failures and two passing controls retained, with real mechanism and owned cleanup |
| W06 | Bounded causal spike/fix and timeout diagnostics | Done (supplied) | Implementation owner | Four-case causal spike passed; watchdog-only stream suppresses successful parent protocol info diagnostics, retains errors and lightweight phase/thread facts, and preserves timeout/terminal/guardian ownership |
| W07 | Evidence verification after change | Done (supplied) | Implementation / native evidence owner | Exact reporter now prints success/worker killed False in four cells; independent uninstrumented confirmation exits zero in all four, with exact-identity cleanup checks; characterization assertion inversions retained accurately |
| W08 | Watchdog native regression suite | Done (supplied) | Native validation owner | Eight real-worker logging/control cases; final post-archive ordinary suite 32 passed; prior complete current actual GIL-disabled suite 32 passed, one cell/repetition; earlier 31 + 1 separate runs retained in history |
| W09 | Applicable focused adjacent validation | Done (supplied) | Native validation owner | Focused shared messaging 27 passed plus 23 platform skips; four real breakpoint/continue/disconnect sessions passed; no individual tracing-callback or backend-parity attestation |
| W10 | Source-owned review and dispositions | Done (supplied) | Source review owner / implementation owner | Full single-reviewer completeness, no concrete defects; informational finding be8ae8c51c30d611 satisfied by independent canonical native/uninstrumented proofs, not a reviewer test pass; no actionable unresolved finding or required code edit |
| W11 | Applicable quality gates | Done (supplied) | Implementation / native validation owner | Full-target Ruff passed through locked isolated check.py; changed-file formatting passed (2 already formatted); git diff --check passed; complete diff read and no PR template found in enumerated target inventory |
| W12 | Ready-for-PR planner checkpoint | Done — final publication-readiness recorded | Original owner supplies facts; planner writes | Supplied implementation, evidence, regression, review, acceptance, quality, archival, and final candidate state recorded; publication and lifecycle work not marked complete |
| W13 | Archive same plan and validate final candidate | Done (supplied) | Trusted host / source publication owner | Trusted host moved this same plan to the canonical archived path; active absent/archive present/no active issue-253 duplicate; subsequent native gate 63 passed, 23 platform skips, zero failures/errors, with integrity/stable source/owned cleanup and quality gates verified |
| W14 | Entrusted commit, base synchronization, push, and actual PR | Pending | Original publication owner | Only the two validated Python files and this archived plan committed on the existing branch, synchronized with App-selected origin/main, and successfully pushed; actual commit/PR URL and creation receipt retained; no merge/release |
| W15 | Persistent source monitor ownership | Pending | Source WatchManager/PrMonitor owner | One actual published-PR monitor/UI bound to the published branch/worktree, selected ordinary debugger Python, original issue repository, and private artifacts; same creation-owned monitor survives worker return with ownership/liveness evidence; archived plan is the continuation path |
| W16 | CI/review/conflict handling and human merge readiness | Pending | Original owner through source PR Watcher | Actual CI/review/conflict state and readiness reported; monitor persists waiting for human merge; unfinished work not marked complete |

## Investigation log

### Supplied completed observations

These runs were completed by prior owners on the supplied unchanged baseline, not during materialization.

| Observation | Actual reported result | Evidence |
| --- | --- | --- |
| Complete source issue acquisition | Full acquired body/comments retained | `selection-readiness/issue-253/acquisition.json`; SHA-256 `18e70524ba5cdca9167b98ccc50c3f336163253572f538621d04375d0b90a67b` |
| Exact reporter replay | Script matches the full acquired issue code fence; real worker/guardian/pipes/child and logging lock; no mocked transport/reply/timeout | `issue-253/repro_watchdog_logging.py`; SHA-256 `ee3975d1a7083979ae565cc9ea80f28b9b8ee2050241064a82505fdb2f05492f` |
| Ordinary CPython, exact reporter | Decoded about 0.033s -> timeout 3.015s -> logging returned 3.016s -> responsive worker killed | `issue-253/rca-evidence.md`, exact repeat commands and `repro-baseline-logging` outputs |
| Ordinary same-lock `--no-log` control | Success about 0.030s; worker not killed | `issue-253/rca-evidence.md`, `repro-baseline-no-log` outputs |
| Ordinary frame-observed replay | Decoded 0.030s -> timeout 3.062s -> logging returned 3.063s | `issue-253/observed-baseline.json`; SHA-256 `79d528ad513bc71de94fbce222027c60b71589afef49c1db5ff6ad48796789a7` |
| Actual GIL-disabled CPython 3.14.6t | Decoded 0.0303912s -> timeout 3.0278748s -> logging returned 3.0280425s -> worker killed | `issue-253/observed-freethreaded.json`; SHA-256 `10a6cb533bf3069eba26654da606542fc803b13c9d311510bb157b8f862cc523` |
| Free-threaded same-lock `--no-log` control | Decoded 0.0302097s; completion/logging returned 0.0302804s; success; worker not killed; GIL disabled | `issue-253/observed-freethreaded-control.json`; SHA-256 `bfc7841ebdb254b6dbbe7f4666d4d5f8119ea64b2392b86b25bd19c9dfa2bc3f` |
| Independent adversarial free-threaded replay/control | Failure: decoded 0.026s -> timeout 3.043s -> killed. Control: success 0.030s, worker survives | `issue-253/adversary-freethreaded.json`, `issue-253/adversary-freethreaded-control.json`, and `issue-253/rca-adversary.txt` |
| Existing ordinary native suite | `debugpy_native_tests`, selector `tests/tests/test_watchdog.py`, backend default, expected baseline revision: 23 passed, 0 failures/errors/skips | `issue-253/baseline-native/tests.json`; SHA-256 `a863d2bd4392baa8376fc5b423fc6a2f4845108165259c090b5462fca881c4eb` |
| RCA gate | PASS; all hard checks affirmative; `EVIDENCE_REQUIRED: none`; historical CI cause/fix validation not established | `issue-253/rca-gate.txt` |
| Independent challenge | SURVIVED; parent write/startup dependency noted; forced outbound/startup contention not executed | `issue-253/rca-adversary.txt` |

The exit-0 reporter/observer/adversary characterization processes intentionally assert the existing bug. They are not successful fixed-behavior regressions. Exact previously executed PowerShell commands and environment setup are retained under **Exact repeat commands** in `issue-253/rca-evidence.md`; future replays need fresh output names and must be recorded as new results.

Live timeout snapshots retained the operation in `timed_out`, the contender holding the real logging lock, and the actual I/O thread blocked inside logging after decoding `['ok']`. Worker logs independently confirm the request and valid reply. Captures retain the actual 65-byte registration frame, decoded receiver values, and acknowledgement body `b'["ok"]'` with Content-Length 6. This distinguishes diagnostic waiting from incomplete protocol I/O or a necessary completion/timeout ownership race.

Prior owners checked guardian identities using PID plus creation time after the parent exited: none remained alive. The harmless child was terminated/reaped, worker kill/reap observed, and lock holder joined. These are baseline cleanup observations, not post-fix cleanup validation.

### Native execution context and preparation receipts

- **Platform:** Windows 11 build 26300 AMD64, as supplied by the RCA.
- **Selected debugger Python:** `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\check-21cafaea6fbad110\Scripts\python.exe` — ordinary CPython 3.14.6.
- **Ordinary canonical native Python:** `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-064d5e037eb5284b\Scripts\python.exe`.
- **Ordinary preparation:** `issue-253/preparation/environment.json`; SHA-256 `9ebf4d7f32e4af27e0b07a8c1ad534082cf27c252524c8c6d55f6944d9107a0a`.
- **Requested secondary interpreter:** `C:\Users\hechang\AppData\Roaming\uv\python\cpython-3.14+freethreaded-windows-x86_64-none\python.exe`.
- **Free-threaded canonical native Python:** `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-09b726efa191de83\Scripts\python.exe`.
- **Free-threaded preparation:** `issue-253/preparation-freethreaded-v2/environment.json`; SHA-256 `71ba994ea599a52d797459506e05d1f47b0e8fff04cdc522a1de6838eee72264`.
- **Readiness:** Both preparations include pytest-timeout and preserve selected/automation environments. Initial free-threaded preparation failed closed on uv's versioned/minor junction `base_prefix` alias. That failure was preserved; a fresh canonical preparation using the actually observed alias succeeded without weakening identity checks.
- **Loaded source/settings:** Selected checkout's `src/debugpy/__init__.py` and `tests/watchdog/__init__.py`; `DEBUGPY_TEST=1`, `DEBUGPY_DISABLE_NATIVE=1`, frozen modules off. Free-threaded GIL-disabled state was observed after real harness imports.
- **Backend applicability:** These observations exercise harness process/stdio registration, not a DAP journey or tracing callback. Monitoring/settrace callback parity is unproven and is not inferred from backend-default selection. Future validation must label what actually executed.

Preparation receipts were created for the supplied baseline. The implementation and final post-archive checkpoints below separately supply modified-source behavioral results and candidate freshness. The final evidence is baseline plus the authorized dirty candidate, not an uncreated commit-pinned receipt; a baseline preparation receipt alone does not validate modified source.

### Materialization checkpoint — 2026-11-12

- Reasserted the same supplied workspace/artifact binding and ordinary selected interpreter; read the current captured policy. No retargeting occurred.
- Read the supplied RCA report, gate and adversary. Used pack plan conventions because the target plan README was absent.
- Created this plan only; no tests, diagnosis, implementation, Git operations, archival, publication, or monitoring were performed by the planner.
- Read-only planner identity receipt: `issue-253/planner-toolset-identity.json`, SHA-256 `1444e979b3bd5dd123e22d4f47b47385328200dffd7efec3f64343965f74190d`. This check had no export report supplied and does not establish a new source/export/installed equality claim. Host-loaded agent/skill content remains unknown.

### Supplied implementation/evidence/review checkpoint — 2026-11-12

Authority: `C:\Users\hechang\.copilot\session-state\51d10272-1f95-4c17-a338-bbec73551fcf\files\issue-253\closeout-validation.md`. The planner read that supplied checkpoint and this plan only for task evidence; referenced artifacts and hashes below are recorded as supplied, not independently reread or recomputed. No investigation, test, Git, review, archival, publication, or monitoring execution was performed by the planner.

- Same issue/worktree/branch and baseline `8d71d3db66c6885d9fde390856e8c5739b5566a5`; candidate has authorized dirty source. No future commit or publication is asserted. Prior RCA gate/adversary remain PASS/SURVIVED.
- The supplied implementation uses a watchdog-only stream to suppress successful parent protocol info diagnostics while retaining errors, the original timeout/terminal ownership, and guardian cleanup. Failures retain lightweight operation phases and initiating/I/O thread identities. This does not claim that distinct error/close/spawn/failure-report logging paths are nonblocking.

| Supplied observation | Result / evidence |
| --- | --- |
| Native red regression before product edits | Two enabled-logging failures (write/read, about 3.009/3.008 seconds), two passing controls; `issue-253/regression-before/tests.json`, SHA-256 `891086807a1573be2f385019a4aa243181d841577553c8b5b29bd1633734c5ab` |
| Causal spike | Four cases passed |
| Expanded real-worker regression coverage | Eight logging/control cases cover write, acknowledgement read, guardian startup, and worker startup |
| Ordinary watchdog suite | 31 passed; later corrected error-contract case passed separately (1 passed), not a newly reported combined full-suite run |
| Retained test-design correction | Initial error-contract expectation was wrong because the debugger JSON encoder intentionally supports repr fallback; corrected test uses the standard JSON encoder. Failed attempt is retained, not hidden or characterized as a product defect |
| Complete current free-threaded watchdog suite | 32 passed, no failures/errors/skips; one cell/repetition; `issue-253/candidate-freethreaded/freethreaded-watchdog/1/tests.json`, SHA-256 `214fe3ff38bc623c145b6c451e1094eb4d1a041e31b3f25fd46d3a5e998d5f3e` |
| Unchanged original reporter on corrected source | Ordinary and actual GIL-disabled Python 3.14.6t, logging and --no-log: all four print success and worker killed: False, acknowledgement/logging return about 0.031s. Enabled-logging bug-characterization assertions intentionally invert (exit 1); controls exit zero. The inversions are neither product failures nor passing tests |
| Independent uninstrumented confirmation | `confirm_uninstrumented.py` changes no logging/protocol/timeout/latch/thread/state implementation; four fresh cells all exit zero. Registration and unregistration finish while the real parent log lock remains held; no failure, worker alive before release, holder joined without safety expiry, worker stop returns 0 |

Reporter/confirmation execution used each canonical native interpreter above with `PYTHONPATH=<workspace>\src;<workspace>`, `DEBUGPY_TEST=1`, `PYTHONDONTWRITEBYTECODE=1`, `DEBUGPY_DISABLE_NATIVE=1`, and `-Xfrozen_modules=off`. Raw reporter parent/worker logs are retained under `issue-253/original-after-ordinary`, `issue-253/original-after-ordinary-control`, `issue-253/original-after-freethreaded`, and `issue-253/original-after-freethreaded-control`.

| Uninstrumented cell | Registration seconds | Registration + unregistration seconds | Actual post-import GIL | Supplied result.json SHA-256 |
| --- | --- | --- | --- | --- |
| Ordinary logging | 0.030686 | 0.065823 | enabled | `a3333f6623c282e4124a43a1cae4af7fbf93d80bdc8c6b687d3b754b90da4efd` |
| Ordinary control | 0.027730 | 0.062115 | enabled | `1902b9fb15d56007863104b88583def71c7f9b89e9772649587ed18ca5611582` |
| Free-threaded logging | 0.027575 | 0.062510 | disabled | `4a50325fd1bab17e2db811051df3c5517019878190264d5a1937f7c50becffa1` |
| Free-threaded control | 0.031875 | 0.067077 | disabled | `ba16d36ce7283d56fefc85f11fb237ed378fdd71e0f8aa79b2508b901dae076e` |

The supplied confirmation script SHA-256 is `c23e5b2b13aa2418022d722a18cec4620fa853a74fb4d07fe89ac15ff0e68147`. Post-parent psutil checks compared exact PID plus creation-time identities from every result: all four guardians (21544, 48488, 54744, 58988) and all four workers (20928, 38552, 46076, 47808) were absent naturally. No process was killed by that check. Owned holders/children/workers were joined; harmless children were intentionally terminated and waited by their owning script (Windows exit 1), not watchdog casualties.

### Supplied pre-archive source-review disposition and quality checkpoint

- Source owner: `debugpy_eng.review.review_service.ReviewService.ai_review_local`; complete result `issue-253/local-review`, reviewed at `2026-11-13T04:30:12.738666Z`, full single-reviewer completeness.
- No concrete defect was reported and no GitHub review was submitted. Single informational finding `be8ae8c51c30d611` requested native regression execution because pytest was unavailable in the reviewer's environment.
- **Disposition:** The verification request is satisfied independently by canonical native failure/pass evidence, the complete free-threaded suite, and final uninstrumented confirmation. No code change is required and no actionable unresolved finding remains. The reviewer itself did not run passing tests; its missing-pytest limitation is preserved. Its missing-PR-description comment was pre-publication context, not a finding on an actual published PR; approval eligibility does not authorize merge.
- Supplied executed quality commands, from this workspace, with `<pack>` denoting the installed pack path above:
  - `uv run --locked --no-project --script <pack>\check.py ruff check tests/watchdog/__init__.py tests/tests/test_watchdog.py` — passed.
  - Same launcher: `uv run --locked --no-project --script <pack>\check.py ruff format --check tests/watchdog/__init__.py tests/tests/test_watchdog.py` — two files already formatted.
  - `git diff --check` — passed.
- Complete target diff was read by the prior owner. Scoped .github/root listing and tracked template-name enumeration found no tracked PR template; none will be invented. Full repository Ruff was pending at that checkpoint and passed in the final post-archive checkpoint below.

### Supplied trusted-host archival and final publication-readiness checkpoint — 2026-11-12

Authority: `C:\Users\hechang\.copilot\session-state\51d10272-1f95-4c17-a338-bbec73551fcf\files\issue-253\publication-readiness.md` and the caller's bounded supplied facts. The planner read this checkpoint and the existing archived plan for task evidence; receipt references/hashes are recorded as supplied, not independently reread or recomputed. No tests, Git, new investigation, child agents, publication, or monitoring were performed by the planner. Issue, scope, strategy, and entrusted permissions are unchanged.

- **Archival:** The trusted native host staged only the untracked exact active plan, then git-moved that same plan to `.github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md`. Former active path absent, archive present, scoped active `*253*` inventory empty. Initial archived SHA-256 before this planner update was `d4545b4aa655c1f3bc2ed95cb6a7d2939f75910a95b29ba2a31c7b87aefc23b3`, not a hash of the updated plan. Every subsequent plan request uses the canonical archived path; no active plan is recreated.
- **Timing and environment:** Final native validation occurred after archival, through source-owned `debugpy_native_tests` in the selected native CPython 3.14.6 environment, not automation Python. Default backend configured with `DEBUGPY_USE_SETTRACE=0`; the native owner does not attest individual backend callback execution.

| Final native selector | Supplied result |
| --- | --- |
| `tests/tests/test_watchdog.py` | 32 passed |
| `tests/debugpy/common/test_messaging.py` | 27 passed, 23 platform skips |
| `tests/debugpy/test_disconnect.py::test_continue_on_disconnect_for_attach` | 4 passed in real breakpoint/continue/disconnect sessions |
| Total | 86 collected; 63 passed, 23 skipped, zero failures/errors |

- **Platform limits:** The 23 skips are 11 POSIX pipe-cancellation cases and 12 Linux `/proc` x86-64 syscall-inspection cases, not skipped Windows debugger smokes. These results do not establish parity, a full platform/version/backend matrix, or release readiness.
- **Integrity and freshness:** Native result integrity, unchanged source, and creation-owned cleanup were verified by the supplied owner. The final receipt is reported as `final-post-archive-native/tests.json` in the checkpoint, SHA-256 `2475c3635cede59abbe75146c19cff5c3e0dfff6e24fa078b29fce66018dccb3`; JUnit SHA-256 `5ffee4b88f8c6920c32e1080fa21004163eb9c4195dd96aca793ada9f722b281`. Ordinary preparation remains SHA-256 `9ebf4d7f32e4af27e0b07a8c1ad534082cf27c252524c8c6d55f6944d9107a0a`. Evidence is explicitly full baseline revision `8d71d3db66c6885d9fde390856e8c5739b5566a5` plus the authorized dirty candidate, not a future commit-pinned receipt. Actual actor/pytest command, configuration, and source snapshot are retained in the native receipt.
- **Quality and review:** Full-target Ruff check passed through locked isolated `check.py`; changed-file formatting passed (2 already formatted), and `git diff --check` passed. Prior review remains without actionable defects; actual native evidence satisfies the reviewer's environmental verification limitation without claiming that the reviewer ran tests. Prior actual GIL-disabled complete watchdog suite remains 32 passed and the independent uninstrumented four-cell confirmation remains valid.

| Validated Python file | Supplied SHA-256 |
| --- | --- |
| `tests/watchdog/__init__.py` | `69b6d46eee66df9bf692eb464d49951a22575e8b73a94b856fe0d571f5c62a62` |
| `tests/tests/test_watchdog.py` | `b7617df629f53aba1ce8d22ce1fa4f45313661b2083525313498ea67c72c2584` |

- **Base and publication selection:** App identifies `origin/main` as the intended base. Fetch succeeded; HEAD and fetched `origin/main` both remain `8d71d3db66c6885d9fde390856e8c5739b5566a5`, with no incoming commits. Exact existing branch is `heejaechang-debugpy-end-to-end-trial`, with no prior upstream. Only the two validated Python files above and `.github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md` are selected for publication. No PR template exists in the enumerated target template inventory.
- **Remote/lifecycle effects:** No commit, push, PR, or monitor has occurred; no future commit or PR number is asserted. Commit/base synchronization/push/PR and one persistent source watcher are entrusted next. CI, monitoring, human merge, and release are unfinished; merge/release remain unauthorized.

### Remaining evidence / closeout

Archival and final candidate/quality gates are complete on supplied evidence. Entrusted commit/base synchronization/push/actual PR remain next, followed by exactly one persistent source PR Watcher on the actual published branch/worktree, selected ordinary debugger interpreter, original issue repository, and private artifacts. Retain the monitor's real URL/creation identity and verify that the same owner survives worker return. Startup/readiness are not human merge or terminal workflow success. No publication, CI, monitoring, merge, or release completion is claimed. Preserve all earlier evidence and limits; every ongoing handoff uses only `.github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md`.

## Decisions

| Date | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-12 (recorded from handoff) | Proceed from the completed bounded RCA; do not repeat discovery or add an RCA prerequisite | Gate PASS and independent adversary SURVIVED establish the current-checkout diagnostic-dependency mechanism |
| 2026-11-12 (recorded from handoff) | First produce the faithful failing native regression, then correct watchdog-specific dependency selection | Retain a true regression and causal proof rather than treating characterization exit 0 as success |
| 2026-11-12 (recorded from handoff) | Keep the three-second deadline and shared messaging defaults; include outgoing/startup timed paths and phase/thread diagnostics | Correct false liveness attribution without weakening genuine hang detection or changing DAP behavior |
| 2026-11-12 (recorded from handoff) | Preserve synchronized terminal ownership, durable ledger and guardian cleanup | These guards are already passing on baseline and must not regress |
| 2026-11-12 (recorded from handoff) | Continue the original entrusted publication and persistent source watcher lifecycle, without another coordinator or merge authority | Original end-to-end scope already includes commit/push/PR and CI/review/conflict handling; merge/release excluded |
| 2026-11-12 | Keep this single plan active through implementation, then have the trusted host archive it before final candidate publication | Pack fallback closeout and supplied handoff; planner updates readiness only and later updates use the actual archived path |
| 2026-11-12 (implementation checkpoint) | Record implementation/regression and independent evidence verification complete for the bounded successful-protocol logging correction | Supplied red regression, causal spike, eight real-worker logging/control cases, ordinary 31 + 1 separately, complete free-threaded 32, exact-reporter behavior, and four uninstrumented passing cells; historical CI cause and broader matrices remain unproved |
| 2026-11-12 (implementation checkpoint) | Retain the failed initial error-contract test design and its standard-JSON-encoder correction | Debugger encoder intentionally supports repr fallback; preserve the real failed attempt rather than misattribute it to the product |
| 2026-11-12 (review checkpoint) | Close source local review with informational finding be8ae8c51c30d611 satisfied independently; no code change or GitHub review submission required | ReviewService reports full completeness and no concrete defect; native proofs satisfy the execution request while reviewer pytest unavailability remains explicit |
| 2026-11-12 (readiness checkpoint) | Ready for PR preparation only; trusted host owns archival and final post-archive validation before entrusted publication and one persistent source watcher | Supplied checkpoint authorizes this readiness record, not planner archival or lifecycle execution; final quality/smoke gates and actual PR/monitor receipts remain pending; merge/release excluded |
| 2026-11-12 (post-archive checkpoint) | Record trusted-host archival complete; canonical continuation is .github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md only | Same issue and same plan, staged/moved by trusted host; active absent/archive present/no active issue-253 duplicate; no scope/strategy change or active recreation |
| 2026-11-12 (final-gate checkpoint) | Close final candidate, focused adjacent validation, and applicable quality work items on supplied evidence | Post-archive native gate: 63 passed, 23 platform skips, zero failures/errors; integrity/stable source/owned cleanup verified; full-target Ruff, changed-file formatting, and diff check passed; earlier pending gate state is superseded, not erased |
| 2026-11-12 (publication handoff) | Next is entrusted commit/base synchronization/push/PR, then one persistent source watcher; do not predeclare lifecycle success | App-selected origin/main has no incoming commits; same branch and only the two validated Python files plus archived plan selected; actual commit/PR/monitor receipts do not yet exist; merge/release remain unauthorized |

## Risks / unknowns

- The original historical CI failure was not reproduced and its cause remains unknown. Prompt decoded acknowledgement and logging contention explain only the demonstrated controlled current-checkout failure.
- Source activation is from the selected current checkout, not a historical installed-wheel replay. CPython 3.14.10t was not exercised.
- The final post-archive ordinary watchdog suite is 32 passed; the prior actual GIL-disabled complete suite remains 32 passed in one cell/repetition. Earlier ordinary 31 + 1 separate runs and the old 23-pass baseline remain historical evidence, not substitutes for the final candidate result. Final receipt identity is baseline plus authorized dirty source, not a future commit-pinned validation.
- Eight real-worker logging/control cases now cover outgoing write, acknowledgement read, guardian startup, and worker startup, closing the supplied outgoing/startup validation gap. They do not prove every possible logging-delay path.
- Distinct error/close/spawn/failure-report logging paths are not claimed nonblocking. Successful parent watchdog protocol info logging is corrected, not all diagnostic blocking; do not expand into unrelated shared logging changes. Retained error reporting and exact-identity cleanup evidence remain explicit.
- Timestamped acknowledgement logs are not proof of completion timing because timestamps are computed before lock acquisition. Preserve actual operation/decoded/thread evidence.
- Watchdog IPC and four passing real breakpoint/continue/disconnect sessions do not attest individual tracing-callback execution or monitoring/settrace parity. The 23 platform skips leave POSIX pipe and Linux /proc x86-64 cases unexecuted here. No broad platform/version/backend matrix or release readiness is claimed.
- The handoff reports prior pack identity/source-MCP comparisons matching version 0.2.46. Actual host-loaded agent/skill contents remain unknown; disk versions, catalogs and MCP receipts do not settle that limit.
- Archival and absence/duplicate checks are complete on trusted-host evidence; `.github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md` is the sole ongoing plan path. No actual commit/PR/monitor receipt exists. Neither publication nor persistent monitoring may be marked complete in advance.
- No additional RCA blocker or actionable unresolved local-review finding remains. Full-target Ruff, focused shared messaging, real debugger-session smoke, final post-archive candidate validation, and archival are complete. Publication, CI, persistent monitoring, human merge, and release remain unfinished; merge/release remain unauthorized.

## Learnings

- A correct decoded protocol value is not equivalent to completion when the caller includes synchronous diagnostics in its liveness boundary.
- A real logging-lock control and retained wire/frame evidence distinguish this caller dependency from slow workers, transport waits, or terminal ownership races.
- Ordinary and genuinely GIL-disabled runs both reproduce the bounded mechanism; free-threading is not a necessary condition.
- Preserve the canonical preparation alias failure/recovery and selected-source identity rather than editing receipts or weakening checks.
- The debugger JSON encoder's repr fallback matters when designing an error-contract test; the corrected supplied regression uses the standard JSON encoder and retains the initial failed design.
- An exact bug-characterization reporter can intentionally exit nonzero after a successful correction. Preserve its assertion inversion separately from passing native tests and independent uninstrumented confirmation.
- Carry these supplied learnings into later documentation only where the implementation owner finds it useful within the entrusted scope; no additional documentation/skill project is created here.

## Next steps

1. **Original publication owner — W14:** Complete entrusted commit/base synchronization/push/actual PR on the same worktree and exact branch `heejaechang-debugpy-end-to-end-trial`, using App-selected `origin/main`. The supplied fetch has no incoming commits and no prior upstream exists. **Exit:** Only `tests/watchdog/__init__.py`, `tests/tests/test_watchdog.py`, and `.github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md` selected for publication; actual commit, successful push/base state, PR URL, and creation receipt retained. No invented commit/PR number or template, new coordinator/session/branch, merge, or release.
2. **Source WatchManager/PrMonitor owner — W15:** After actual PR publication, establish exactly one persistent detached standalone source `run.py monitor-pr` owner on the actual published branch/worktree, selected ordinary debugger Python, original issue repository `microsoft/debugpy2`, and private artifact root above. **Exit:** Actual PR connection and persistent UI verified; real URL/creation identity retained; same creation-owned monitor remains live after worker return. Startup/readiness alone are not human merge or terminal workflow success.
3. **Original owner through that source PR Watcher — W16:** Continue entrusted CI/review/conflict follow-ups with that same monitor owner. **Exit:** Actual CI/review/conflict and human-merge-readiness state reported, with monitoring retained while waiting for human merge. Publication/monitor startup does not complete this work or authorize merge/release.
4. **Original owner -> planner:** Supply later bounded `UPDATE` facts using only `.github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md`. **Exit:** Publication/CI/monitor state updated from actual receipts with existing evidence and platform/backend limits preserved; no active copy, second lifecycle, or invented future result.

Future checkpoints use bounded `UPDATE` requests to the same writer with `PLAN_PATH: .github/plans/archived/FIX_253_WATCHDOG_LOGGING_PLAN.md`. Routine navigation is batched into meaningful evidence/implementation/validation/review/publication checkpoints. Do not create another active plan or lifecycle.
