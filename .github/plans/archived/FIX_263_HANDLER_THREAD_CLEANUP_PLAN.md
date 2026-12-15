# Issue 263: Stable handler-thread reference during test cleanup

**Status:** Implementation/review readiness and trusted-host archival complete; publication work in progress. Final staged hygiene, commit/rebase, exact committed-candidate validation, push/PR publication, and persistent-Watcher verification remain pending.
**Materialized:** 2026-11-16.
**Latest checkpoint:** 2026-11-16 — trusted-host archival completed; archived-only publication handoff recorded from supplied facts.
**PLAN_PATH:** `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`.
**Designated writer:** `_DebugpyPlanner`; reuse this writer and archived plan for bounded updates; do not recreate an active copy.

## Context

- **Source issue:** [microsoft/debugpy2#263](https://github.com/microsoft/debugpy2/issues/263).
- **Goal:** Correct the existing common-messaging test cleanup so concurrent handler termination cannot turn a later thread-reference read into a `None.join` failure, while preserving bounded joins and explicit nontermination assertions.
- **User impact:** Reliability of the existing tests on genuine Windows free-threaded Python; no production debugger behavior change is intended or claimed.
- **Authority:** `approved_handoff`, supplied in `C:\Users\hechang\.copilot\session-state\fa5981ed-3c2a-42ac-8ae0-ad7e3505cea6\files\handoff\plan-authority.txt`, together with the caller's `HANDOFF_CONTEXT` and bounded `UPDATE` facts recorded below.
- **Execution owner:** Native DebugpyFix session `fac7d39d-0f50-4129-9a84-135499ea3ef2`, under coordinator `ac9ef438-47d1-434a-89ba-07d2c55251f1`.
- **Original task scope:** The coordinator's supplied handoff entrusts selected-issue investigation, correction, native validation/review, commit/push/PR publication, and persistent source-Watcher ownership. Planner authority is bounded materialization/maintenance only; the planner performs none of those engineering or publication operations.
- **PR:** Not yet supplied. Do not equate an eventual PR URL, passing CI, or readiness for human merge with actual merge or terminal workflow success.

### Bound continuation context

| Field | Supplied value |
| --- | --- |
| Repository | `microsoft/debugpy2` |
| Archived PLAN_PATH | `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md` |
| Retired active path | `.github\plans\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md` — absent per trusted-host verification; do not recreate |
| Worktree | `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-fluffy-winner` |
| Branch | `heejaechang-debugpy-end-to-end-trial-0c8` |
| Base HEAD | `d556b5ab274ed0a5476b31ca5ac8c53b6dbf688a` |
| Private artifact root | `C:\Users\hechang\.copilot\session-state\fa5981ed-3c2a-42ac-8ae0-ad7e3505cea6\files` |
| Original selected Python | `C:\Users\hechang\AppData\Roaming\uv\python\cpython-3.14.6+freethreaded-windows-x86_64-none\python.exe` |
| Supplied complete policy receipt | `native-sessions\91e74da159484656b024c27f026ba87c\root-policy.txt` |
| Existing candidate location | `tests\debugpy\common\test_messaging.py` |
| Candidate SHA-256 | `def9cc97503141097997c7f5bf04b0b326df686289a5f35b456e731995ee2b41` |

All engineering results below are attributed to the approved handoff and subsequent caller-supplied checkpoint facts. The planner did not rerun them, inspect the candidate source, or independently re-verify their evidence artifacts.

## Constraints & policies

- Keep the minimal existing-test correction: one stable handler-thread reference used for both the existing join and existing liveness assertion. The supplied candidate changes only `tests\debugpy\common\test_messaging.py`; no production code, dependencies, or timeouts changed.
- Preserve the existing one-second closer/parser/handler join bounds, explicit still-alive assertions, release EOF, channel/reader closure, and creation-owned cleanup.
- No production handler-lifecycle changes, sleeps, increased timeouts, added skips, exception suppression, new abstractions, unrelated fixes, or large permanent test-of-test framework. Retain the private controlled native probes as the before/after regression evidence. Existing platform-specific/unexecuted skips remain skips, not passes.
- Use the already-selected genuine Windows free-threaded Python and supported isolated native environment. Actual runtime observations were `Py_GIL_DISABLED=1`, GIL disabled, and import of this checkout. Historical CI used 3.14.10; actual evidence uses 3.14.6 free-threaded, not an exact historical patch/OS-image replay.
- The affected layer is common messaging test cleanup. DAP, editor, production/backend behavior, and monitoring/settrace tracing-callback parity are not implicated or claimed. No mandatory full backend/version matrix is inferred.
- Preserve the initial environment failure separately from the successful supported process-local recovery. Do not reinstall prerequisites, re-export the pack, alter the original environments, or replace receipts.
- Available planning conventions are the installed pack's `.github\plans\README.md`. The caller reports the target planning README absent; the complete pack README contains no canonical DebugpyFix work-item list. The caller explicitly authorizes only the seven supplied work items below. No missing canonical list is invented.
- The plan is the source of truth. No Beads use was requested; availability was not probed in this bounded operation.
- Publication and monitoring remain with the original entrusted execution/controller owners. The planner may record ready-for-PR status through a bounded update but must not move, archive, delete, commit, push, publish, or monitor.
- Scoped `.github` and repository-wide `PULL_REQUEST` filename discovery found no target PR template. The publication owner uses a clear freeform body with the source issue link and actual validation scope, not an invented template.
- The trusted host completed staging of only the exact authorized untracked plan and git-moved it to `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`. Supplied filesystem verification observed `active_exists=false`, `archived_exists=true`, and no named active issue263 plan; scoped Git status showed the archived file staged as added at that checkpoint. Preserve active absence; do not recreate an active copy. All later planner/lifecycle references use this actual archived `PLAN_PATH`.
- The host's actual permission read reports `microsoft/debugpy2` private and authenticated `heejaechang` with admin/write permission. This supports the already-entrusted feature-branch publication, not additional merge or release authority.
- Do not require this plan to name its own future commit. Final committed validation/publication results and ongoing CI/review/human-merge observations may be retained in the source Watcher journal/handoff after this implementation-ready archival checkpoint.
- Merge, release, consequential App-wide stop/restart, changes to the old plugin directory, and interference with unrelated historical PR260's owner at port `61810` / PID `59156` are not authorized. Do not archive the execution session or delete its evidence.
- Keep private debugpy2 source and evidence private. Do not close the source issue before actual merge; preserve its future fixing link and in-progress status.

## Acceptance Contract

Completed checkboxes record supplied evidence, not new planner verification.

1. **Observable change:** Existing test cleanup tolerates the real handler clearing its mutable thread slot during cleanup by retaining one reference for join and liveness, without concealing nontermination.
2. **Success criteria:**
   - [x] Controlled captured-reference ordering: the real handler exits and clears its slot after the first cleanup read; the candidate passes all four buffered/unbuffered and shared/separate writer variants without `None.join` failures.
   - [x] Already-cleared reference: all four variants complete normally.
   - [x] Actual handler exit during cleanup is exercised through the real native harness and Windows pipes, not a synthesized thread or probe-assigned `None`.
   - [x] The original four-case scenario passes without investigative instrumentation on genuine Windows free-threaded 3.14.6: four passed, zero skipped.
   - [x] The complete related `tests\debugpy\common\test_messaging.py` selection passed without investigative instrumentation in the selected genuine Windows 3.14.6t isolated native environment: 50 collected, 27 passed, 23 skipped, zero failures/errors. All four changed Windows variants passed; the source native owner verified result integrity and cleanup. Skips are not executed passes or full-matrix proof.
3. **Regression guard:**
   - [x] A held-real-handler negative control intentionally reaches the final handler-liveness assertion in all four cases; actual one-second handler joins return after 1.001–1.014 seconds rather than hiding or indefinitely waiting for nontermination.
   - [x] The negative-control probe subsequently releases and joins its actual owned handler/parser threads.
   - [x] The supplied candidate retains existing closer/parser/handler join bounds and assertions, release EOF, channel/reader closure, and creation-owned cleanup. Source review and hygiene are complete; the supplied final code diff is only the stable handler reference for join and liveness, without timeout/dependency/production changes.
4. **Scope boundary:** Test cleanup only. No production lifecycle fix, tracing-backend/DAP/editor behavior change or execution claim, timeout relaxation, exception suppression, permanent test-of-test framework, unrelated change, merge, or release.

## Strategy

This is the supplied approved strategy, not a new discovery.

1. **Activation and causal proof — complete.** Preserve eligibility/assignment, the actual native runtime observations, the controlled original failure, and exact gate/adversary outcomes. Do not repeat discovery or investigation.
2. **Minimal correction and spike — complete.** Preserve the existing single-reference candidate and paired captured/already-cleared results, the uninstrumented four-case pass, and the bounded held-handler negative control.
3. **Wider native validation, source review, and hygiene — complete.** The full messaging selection passed with 27 passes and 23 skips from 50 collected, including all four changed Windows variants. The lightweight source ReviewService local route completed with zero actionable findings; its informational note was accepted as explanatory without corrective action. Target-configured Ruff, `git diff --check`, and final bounded-diff inspection passed. Additional broad caller/coverage panels and a tracing-engine matrix were judged unwarranted for this tiny common-test cleanup correction given direct normal, controlled, and negative-control evidence. No DAP/editor/settrace/monitoring callback execution, non-Windows compatibility, or full-matrix claim is made.
4. **Implementation-ready archival — complete; publication — in progress.** The trusted host staged only the exact authorized untracked plan and git-moved it to `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`; supplied verification records active absence, archive presence, and no named active issue263 plan. Remaining host actions are future work: final staged hygiene, commit of the bounded change, `pull --rebase` from explicitly selected `origin/main`, replay of the exact retained native dependency lock for the final committed candidate, its native messaging selection, then push and PR creation. No target PR template was found; use a clear freeform body with the source issue link and actual validation scope. The planner does not archive or use Git. All subsequent validation, publication, monitoring, and planner references use the actual archived `PLAN_PATH`; do not recreate an active copy or require this plan to name its own future commit.
5. **Persistent source-Watcher handoff and verification — pending.** Follow installed 0.2.47 `debugpy-pr-lifecycle` with one persistent source Watcher bound to the actual published worktree, branch, interpreter, private artifacts, `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`, and original task. Prefer a documented retained/detached source owner when a turn-scoped MCP cannot prove lifetime. Verify real owner/status/read model; retain CI/review/conflict handling and wait for separately authorized human merge. Do not create a competing monitor or dispatcher. Later final committed validation/publication and ongoing CI/review/human-merge observations may be retained in that source journal/handoff without requiring this plan to name its own future commit.

### Supplied verified root cause

The test cleanup assumes repeated reads of the concurrently mutable handler-thread slot are stable. The controlled original probe captures the actual live thread on the first cleanup read, releases the real disconnect handler after its real callback, and records the real `_run_handlers` clearing its own slot to `None`. Subsequent cleanup rereading then fails at `None.join`. Returning already-cleared `None` instead passes. The probe neither synthesizes a thread nor assigns `None`.

The source gate accepted this causal claim, and the independent adversary survived it with fresh execution. The approved correction is consumer ownership of one stable reference, not a surface exception guard, an incorrect-production-termination fix, or a recurrence of the pipe cancellation hang.

## Work items

Only the caller-authorized work list is represented here.

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W1 | Activation / eligibility / assignment | Done — supplied | DebugpyFix execution owner | Full issue and zero comments acquired; issue open; no fixing PR found through supplied timeline/searches; assigned to authenticated `heejaechang`; exact native context activated with runtime limits retained. |
| W2 | Acceptance and native RCA / gate / adversary | Done — supplied | DebugpyFix execution owner and completed source RCA owners | Acceptance recorded; unchanged actual native test fails all four captured-reference cases and passes all four already-cleared cases; gate `PASS`, `EVIDENCE_REQUIRED:none`, all hard checks pass; independent adversary `SURVIVED`; failures and evidence retained. |
| W3 | Controlled regression and fix spike | Done — supplied | DebugpyFix execution owner | Minimal candidate retained; captured and already-cleared modes each pass all four; uninstrumented four-case spike passes with zero skips; held-real-handler negative control preserves bounded assertion behavior and owned cleanup. |
| W4 | Wider native validation | Done — supplied | DebugpyFix execution owner | Complete messaging file selected without investigative instrumentation in genuine Windows 3.14.6t isolated native environment: 50 collected, 27 passed, 23 skipped, zero failures/errors; four changed Windows variants passed; source native owner verified integrity and cleanup; exact artifact/hash and skip limits recorded. |
| W5 | Source review and hygiene | Done — supplied | DebugpyFix execution owner using source skills | Lightweight source ReviewService review complete and valid/current/approval-eligible within that route; one informational explanation accepted without corrective action; zero actionable, deferred, or unresolved findings. Target-configured Ruff via locked PEP 723 `check.py` and `git diff --check` passed; final code diff inspected and remains the minimal test-only correction. No GitHub review or approval posted. |
| W6 | Ready-for-PR / archival / final exact committed-candidate validation / commit / push / PR publication | In progress — implementation/review readiness and host archival complete; remaining publication work pending | Trusted host / entrusted source publication owner; planner records supplied status only | Actual archived path is `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`; host staged only the authorized untracked plan and performed git-move, with active absence/archive presence/no named active issue263 plan verified. Final staged hygiene, commit, rebase from explicitly selected `origin/main`, exact retained native dependency-lock replay and native messaging validation of the final committed candidate, then push/PR publication remain future actions. Retain actual final results and PR/fixing link in source journal/handoff as applicable. Use freeform PR body with source issue link and actual validation scope; no premature issue closure, active copy, or requirement for this plan's own future commit. |
| W7 | Persistent source-Watcher handoff and waiting for separately authorized human merge | Pending — owner/lifetime/status/read-model verification not yet supplied | Persistent source Watcher under the original execution/controller owner; human for separately authorized merge | Exactly one persistent source owner bound to actual published context and `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`; real lifetime/status/read model verified; CI/review/conflicts entrusted; state truthfully remains waiting for human merge unless actual merge is observed. PR creation or passing CI alone is not terminal success. |

## Investigation log

Original handoff engineering event dates and exact command lines were not supplied. The following are the handed-off executed selections/results, supplemented by bounded validation/review and trusted-host archival checkpoints recorded on 2026-11-16. Only supplied invocations and results are recorded; future actions are labeled separately. No commands are reconstructed and no tests, checks, Git, or publication operations were run by this planner. Paths below are relative to the private artifact root unless stated otherwise.

| Checkpoint | Supplied actual result | Retained evidence |
| --- | --- | --- |
| Issue acquisition | Full issue and all zero comments acquired; open and no fixing PR found through timeline/searches at activation; assigned through REST to authenticated `heejaechang`. | `issue\snapshot.json\acquisition.json` |
| Native activation | Exact target/artifact roots and original interpreter bound; complete returned policy read. Supplied source-only resource fingerprint matched expected installed 0.2.47; no old owner/fallback observed. Host-loaded prompt/ancestry attestation remained unknown; no whole-toolset claim. | Authority artifact and supplied policy receipt above |
| Runtime | Selected Windows 3.14.6 free-threaded executable imported this checkout; `Py_GIL_DISABLED=1` and GIL disabled observed. Historical 3.14.10 patch/OS image not replayed. | `repro\rca-evidence.txt` and authority artifact |
| Initial environment preparation | Original interpreter lacked pytest. First isolated native preparation failed its exact `base_prefix` check because uv used a minor-version junction to the same patch-qualified installation. This failure remains preserved. | `native-environment` |
| Supported environment recovery | Fresh same-root source registry invocation with documented process-local `UV_PYTHON_INSTALL_DIR` and no Python downloads passed unchanged owner checks; source, original environments, and receipts were not altered. | `native-environment-local-uv\environment.json` |
| Uninstrumented original baseline | Original four-case native baseline passed. No spontaneous original failure is claimed. | `repro\native-baseline\tests.json` |
| Controlled original regression | Unchanged actual native test/harness, real Windows pipes and original channel methods: captured-reference mode produced four exact `None.join` failures; already-cleared mode produced four passes. Actual slot clearing was performed by the real handler. | `repro\controlled_cleanup.py`; `repro\rca-evidence.txt` |
| Mandatory source gate | Exact verdict `PASS`; `EVIDENCE_REQUIRED:none`; all hard checks pass. | `repro\rca-gate.txt` |
| Independent initial adversary | Exact verdict `SURVIVED`; independently executed captured/cleared pair, checked fresh reports/JUnit and clean unchanged source. | `repro\rca-adversary.txt`; `repro\adversary-captured`; `repro\adversary-cleared` |
| Minimal candidate | Existing finally-block cleanup reads the thread slot once and uses the local for existing join and liveness assertion; only the supplied test file changed. | Candidate SHA-256 above |
| Controlled candidate spike | Same unchanged controlled probe passed all four cases in captured-reference mode and all four in already-cleared mode; all actual owned threads stopped. | `repro\controlled-after`; `repro\controlled-cleared-after` |
| Uninstrumented candidate spike | Original native scenario passed again without the probe: four passed, zero skipped. | `validation\native-spike\tests.json` |
| Held-real-handler negative control | Intentional four final handler-liveness assertion failures; real `handler.join(timeout=1)` returned after 1.001–1.014 seconds while the held handler remained alive. Probe then released/joined its actual owned handler/parser. Expected exit 1 is not an unresolved candidate regression. | `validation\held-handler-after\report.json` |
| Planner continuity | Prior synchronous planner reported the missing canonical-list ambiguity and created no plan. Native `write_agent` refused a follow-up because synchronous tasks do not support it. Caller explicitly supplied the authorized seven-item list and transferred sole writing responsibility; no earlier writer remains active. | Caller `HANDOFF_CONTEXT`; updated authority artifact |
| Wider native messaging validation | Complete `tests\debugpy\common\test_messaging.py` selection passed without investigative instrumentation in the selected genuine Windows 3.14.6t isolated native environment: 50 collected, 27 passed, 23 skipped, zero failures/errors. Four changed Windows variants passed. Source native owner verified result integrity and cleanup. Platform-specific/unexecuted skips remain skips, not passes or full-matrix proof. | `validation\native-messaging\tests.json`; supplied SHA-256 below |
| Hygiene and final code diff | Direct target-configured Ruff check of the changed test file passed through the pack's locked PEP 723 `check.py`, with explicit automation Python, no Python downloads, and `--no-cache`. `git diff --check` passed. Actual final code diff is only the stable handler reference for join and liveness; no timeout/dependency/production changes. | Caller bounded `UPDATE`; separate hygiene-output artifact paths not supplied |
| Source local review | Execution owner read complete pack `docs\review-rules.md` and applicable target policy. Actual source ReviewService lightweight local review completed successfully; its single reviewer is complete, `result_valid=true`, `stale=false`, `approval_eligible=true` within that route. This is not GitHub approval or merge authorization. | `review\cleanup-review.json`; supplied invocation below |
| Review disposition | One informational source comment at test lines 336–341 accurately explains that the stable local survives normal channel-slot clearing and is used by final liveness checking. Accepted as explanatory; no corrective action required. Zero actionable findings, none deferred/unresolved. No review comments or approval posted to GitHub. | `review\cleanup-review.json`; caller bounded `UPDATE` |
| Additional review/coverage scope | Lightweight local source review selected because the change is tiny existing-test cleanup, not product/backend behavior. Additional broad caller/coverage panels and tracing-engine matrix not warranted: direct normal, controlled, and held-real-handler negative-control evidence covers the observable contract. No DAP/editor/settrace/monitoring callback execution or non-Windows compatibility claim. | Caller bounded `UPDATE` |
| PR preparation and archive handoff | No target PR template found by scoped `.github` and repository-wide `PULL_REQUEST` filename discovery. Implementation marked ready for host-owned archival; final archived-candidate validation, Git commit/push/PR publication, and persistent-Watcher handoff remain pending. Planner has not moved/archived the plan or operated Git. | Caller bounded `UPDATE`; this ready-status checkpoint |
| Trusted-host archival completed | Host staged only the exact authorized untracked plan, then used `git mv` to repository path `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`. Scoped Git status showed the archived file staged as added. Filesystem verification observed `active_exists=false`, `archived_exists=true`, and no named active issue263 plan. All later planner/lifecycle references use the archived path; no active copy is to be created. | Caller archival `UPDATE`; host Git/filesystem observations, not planner execution |
| Candidate/evidence continuity after archival | Behavioral test content remains SHA-256 `def9cc97503141097997c7f5bf04b0b326df686289a5f35b456e731995ee2b41`. Completed controlled/native/negative-control/review/hygiene evidence is unchanged. No final exact committed-candidate validation result is claimed. | Caller archival `UPDATE`; retained evidence above |
| Repository permission read | Actual repository permission read shows `microsoft/debugpy2` private and current account `heejaechang` with admin/write permission. Existing entrusted feature-branch publication remains in scope; merge/release authority is not added. | Caller archival `UPDATE` |
| Remaining publication sequence — planned, not executed | Host will complete final staged hygiene, commit the bounded change, pull/rebase from explicitly selected `origin/main`, replay the exact retained native dependency lock for the final committed candidate, run its native messaging selection, then push/create the PR. Persistent-Watcher verification also remains pending. | Caller archival `UPDATE`; future actions only |

Supplied executed review invocation: `debugpy_code_review(include_committed=false, include_uncommitted=true, include_untracked=false, lightweight=true, output=review\cleanup-review.json)`.

The checkpoint reconfirms the prior uninstrumented four-case spike pass, both unchanged private event-gated four-case passes, and the intentional four-case held-real-handler assertion failures after bounded joins, followed by owned cleanup. Those negative-control failures remain expected retained-failure-detection evidence, not unresolved candidate regressions.

### Supplied evidence fingerprints

| Artifact or source state | SHA-256 |
| --- | --- |
| `issue\snapshot.json\acquisition.json` | `7ee59c68ceff1a9ff670777dc147f99e3c515aca4ca80262f795ec86f9b9c5ce` |
| `native-environment-local-uv\environment.json` | `4f879e99dc05855cf57f9d671737780c1490df2fc9f236fb0ea4315b35dec717` |
| Original `test_messaging.py` | `19eeee7a1dee5bae9cc40314eabb1d33ea06bb194bb63e33762b55171d24ef44` |
| `repro\native-baseline\tests.json` | `e18866e4f4b14e0096763727da6ea2864cfdee70e28fa1b5d139edb1dde90e3c` |
| Candidate `test_messaging.py` | `def9cc97503141097997c7f5bf04b0b326df686289a5f35b456e731995ee2b41` |
| `validation\native-spike\tests.json` | `52421258dc040c4da887865a480e191c9d6815bbab4f4961b16a3f5d5b075b45` |
| `validation\native-messaging\tests.json` | `c45b2a27c1897db86b464a4f939ec8a754b562128450b39591e8c1af6233204f` |

## Decisions

The date below is the recording date; earlier decision timestamps were not supplied.

| Recorded | Supplied decision | Rationale |
| --- | --- | --- |
| 2026-11-16 | Retain the minimal stable-reference cleanup correction in the existing test. | Controlled real-handler ordering identifies the consumer's unstable reread assumption, not incorrect production termination. |
| 2026-11-16 | Treat RCA/gate/adversary and controlled fix spike as complete. | Original captured failures versus cleared passes, exact `PASS` gate, independent `SURVIVED` adversary, and paired passing candidate evidence are already retained. No repeat discovery is authorized. |
| 2026-11-16 | Retain private event-gated probes rather than add a large permanent test-of-test framework. | The supplied engineering authority explicitly selects the minimal existing-test correction and retained before/after native evidence. |
| 2026-11-16 | Preserve the negative control as expected failure, distinct from candidate regressions. | It proves the one-second join and final assertion still detect a real held handler, followed by owned cleanup. |
| 2026-11-16 | Record actual 3.14.6 free-threaded evidence and the historical 3.14.10 deviation separately. | Genuine GIL-disabled execution is supplied, but exact historical patch/OS-image reproduction is not. |
| 2026-11-16 | Use only the seven explicitly supplied work items and retain this sole writer. | Caller resolved the previous missing-README/canonical-list blocker without authorizing invented work or another diagnosis/implementation owner. |
| 2026-11-16 | Keep PR preparation, archival, publication, persistent monitoring, and human merge as distinct milestones. | Original publication/monitoring authority does not authorize planner execution, competing monitoring, merge, release, or terminal-success claims before actual merge. |
| 2026-11-16 | Complete W4/W5 and mark implementation ready for PR preparation/archive handoff. | Full native selection, lightweight source review, relevant hygiene, and final bounded code-diff inspection are supplied complete; archival, final archived-candidate validation, publication, and persistent-Watcher handoff are not yet complete. |
| 2026-11-16 | Keep additional review/coverage minimal: completed lightweight source ReviewService local review, no broad caller/coverage panels or tracing-engine matrix. | Only tiny common native test cleanup changed; direct normal, controlled, and negative-control evidence covers the observable contract without product/backend or non-Windows claims. |
| 2026-11-16 | Accept the single informational source explanation with no corrective action; no actionable findings deferred or unresolved. | The note accurately describes stable-reference lifetime and final liveness checking. Route-local approval eligibility is not a GitHub approval or merge authorization; nothing was posted to GitHub. |
| 2026-11-16 | Use a clear freeform PR body with source issue link and actual validation scope. | Scoped `.github` and repository-wide `PULL_REQUEST` filename discovery found no target PR template; do not invent one. |
| 2026-11-16 | Hand archival to the trusted host and retain the actual archived plan for final candidate validation/publication/monitoring. | Stage only the exact authorized untracked plan, verify active absence/archive presence/no duplicate after the host's git-move, and do not require the plan to name its own future commit. Planner remains a bounded status writer only. |
| 2026-11-16 | Record trusted-host archival complete and use `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md` exclusively for later planner/lifecycle references. | Host supplied exact staging/git-move observations and active absence/archive presence/no named active issue263 plan. Preserve absence rather than recreate or move any file. |
| 2026-11-16 | Keep implementation/review readiness complete and remaining publication work in progress, without inventing final results. | Final staged hygiene, commit/rebase, exact retained-lock final committed-candidate validation, push/PR publication, and persistent-Watcher verification are future actions. Permission to write the private repository does not authorize merge/release. |
| 2026-11-16 | Allow final committed validation/publication and ongoing CI/review/human-merge observations in the source Watcher journal/handoff after this archival checkpoint. | No requirement for the archived implementation-ready plan to name its own future commit or predeclare publication/monitoring results. |

## Risks / unknowns

- W1–W5 and trusted-host archival are supplied complete. Remaining publication work is in progress: final staged hygiene, commit/rebase, exact final committed-candidate validation with the retained native dependency lock, push/PR publication, and persistent-Watcher verification remain pending. Implementation readiness and archival are not lifecycle completion.
- The full native selection contains 23 skipped cases alongside 27 passes from 50 collected. Platform-specific/unexecuted cases remain skips, not passes; no full-matrix or non-Windows compatibility proof is inferred.
- Natural uninstrumented passes do not independently reproduce the rare ordering. Controlled native failures are the actual reported regression evidence.
- Evidence is genuine Windows free-threaded 3.14.6, not an exact replay of historical 3.14.10 or its OS image. Broader Python/backend/platform execution is not claimed.
- The initial isolated-environment failure remains part of the record; successful process-local recovery must not overwrite or be confused with that failed attempt.
- Supplied source-only identity observations do not attest host-loaded prompts or ancestry, and do not prove whole-toolset readiness.
- Archived `PLAN_PATH` is established as `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`, with active absence supplied as verified. Final committed validation/publication outcomes, PR identity, and persistent Watcher identity/lifetime/status/read model are not yet established.
- Issue openness and absence of a fixing PR are activation-time supplied facts, not a fresh live check by this planner.
- Beads availability was not established; no Beads operations were performed.

## Learnings

- A cleanup consumer needs a stable thread reference even when producer-side slot clearing is correct.
- Real-handler event gating can distinguish captured-reference and already-cleared states without fabricating the causal state; retain both failing and passing evidence.
- A held-real-handler negative control can show that a cleanup correction preserves bounded nontermination detection rather than merely suppressing an exception.
- Keep uv junction/base-prefix failures and documented process-local recovery separate and preserve original environments and receipts.
- Keep implementation readiness, plan archival, published PR, persistent monitoring, and actual human merge distinct. These are retained notes, not additional documentation work items.

## Next steps

1. **Trusted host / entrusted source publication owner — W6 remaining publication:** Continue from `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`; archival is already complete and the old active path must stay absent. Complete final staged hygiene, commit the bounded change, pull/rebase from explicitly selected `origin/main`, replay the exact retained native dependency lock for the final committed candidate, run its native messaging selection, then push/create the PR. **Exit:** actual final committed validation and publication results plus PR/fixing link retained in the source journal/handoff as applicable; freeform PR body links the source issue and states actual validation scope; issue stays in progress until actual merge. These actions are pending, not planner execution.
2. **Original execution/controller owner and one persistent source Watcher — W7:** Complete the source lifecycle handoff against the actual published context and `.github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`. **Exit:** real owner/lifetime/status/read model verified, CI/review/conflict ownership retained, and truthful waiting-for-separately-authorized-human-merge state. Later CI/review/human-merge observations may remain in the source journal/handoff. Do not report actual merge without observing it.

Future plan maintenance uses explicit bounded `UPDATE` requests with supplied facts and `PLAN_PATH: .github\plans\archived\FIX_263_HANDLER_THREAD_CLEANUP_PLAN.md`. Do not recreate an active copy or require this plan to name its own future commit. This bounded update stops after recording supplied host archival/publication-handoff facts; the planner does not move files, stage, commit, test, publish, or monitor.
