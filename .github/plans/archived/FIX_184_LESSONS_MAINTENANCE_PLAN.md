# Issue 184: LESSONS.md maintenance

Status: **Ready for Git publication — documentation implementation, direct documentation validation, local review, and trusted-host archival complete.** Final post-archival documentation checks passed per the parent. Git publication, actual PR CI, and PR review feedback remain pending; merge remains prohibited.
Authority: `MATERIALIZE` / `approved_handoff`; parent-approved decisions and explicit checklist supplied on 2026-11-10. This plan records that handoff, not independent investigation by the planner.
Latest checkpoint: bounded archival/link `UPDATE`, 2026-11-11, based solely on parent-supplied outcomes. Actual archived location and all subsequent follow-up `PLAN_PATH`: `.github/plans/archived/FIX_184_LESSONS_MAINTENANCE_PLAN.md`. Parent verified the original active path `.github/plans/FIX_184_LESSONS_MAINTENANCE_PLAN.md` is absent and no duplicate active plan exists. The trusted host performed archival; the planner only updates this archived artifact and does not run Git or stage its edits.

## Context

- Source: [microsoft/debugpy2#184](https://github.com/microsoft/debugpy2/issues/184), **Make sure LESSONS.md is up to date**. Parent reports OPEN, documentation label, empty body, no comments, and a successful artifact listing with no entries. No runtime symptom or image was reported; a runtime repro is not applicable.
- Goal: keep [LESSONS.md](../../../LESSONS.md) current without changing debugger behavior. Readers should find current maintenance guidance, reusable lessons from recent fixes, and explicit corrections to superseded advice while retaining useful history.
- Original user delegation: “Handle this issue end to end in debugpy2. Investigate, implement, add tests, and validate. Commit and push, open a PR, and monitor and address CI failures and review feedback until it is ready to merge. Do not merge.”
- Worktree: `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-184-make-sure-lessons-md-is-up-to-date-db8c88`; branch: `heejaechang-lessons-maintenance`.
- Private artifacts: `C:\Users\hechang\.copilot\session-state\2a1d8106-618c-470c-a36c-58d5d40f36ae\files`.
- Parent-reported starting state: clean worktree, no stashes; HEAD equals fetched `origin/main`, `4a26b14a22216b134712454c414466fd290ede10`. Last LESSONS.md edit: `4d7e7e5`, 2026-09-23. Parent read all 1207 lines plus current architecture, README, CI, and history; many October/November fixes lack lessons.

## Constraints & policies

- Delivery scope is LESSONS.md plus this required source plan. This planner task creates only the plan; it does not edit LESSONS.md, research, delegate, run Git/tests, or publish.
- No product edits, unrelated refactors, version/dependency changes, or new text-assertion tests. Runtime behavior and tracing-backend parity remain unchanged.
- Parent-supplied runtime context: Python 3.9–3.11 uses settrace; 3.12+ uses monitoring. CI smoke covers 3.9 and 3.15, with other/full/free-threaded coverage. No runtime backend was executed or claimed in this documentation audit.
- Validate documentation claims against source and existing regression definitions, then check whitespace and new local paths/anchors/symbols and perform local review. New runtime tests and the full runtime suite are not needed for this documentation-only scope; actual PR CI remains a later parent-owned gate.
- Target `.github/plans/README.md` is absent per handoff. The installed fallback supplies structure but no canonical checklist. The parent explicitly authorizes the work items below; this plan makes no claim of canonical completeness. Beads was not requested, probed, or used.
- Parent retains lifecycle authority: commit/push its branch, open a PR against `main` referencing issue 184, and use the source PR Watcher through ready-to-merge. Never merge; no release or public upstream output.
- The planner alone maintains this artifact through bounded `UPDATE` requests. At ready-for-PR, it records status/outcomes only; the trusted host performs archival through `debugpy-pr-preparation`. Do not create a replacement active plan during CI/review follow-ups.

## Acceptance Contract

1. **Observable change**: LESSONS.md provides a visible reviewed baseline and maintenance guidance, accurate current advice, and concise reusable lessons from high-impact recent fixes.
2. **Success criteria**:
   - [x] A short reviewed-baseline/maintenance note is visible.
   - [x] Windows transport selection, native fallback, and venv-launcher PID advice match current source.
   - [x] High-impact recent fixes have concise reusable lessons with resolving source/regression links and test symbols.
   - [x] Known superseded advice is corrected inline and corrupted identifiers are repaired without discarding useful history.
   - [x] Newly introduced paths, anchors, and symbols are verified.
3. **Regression guard**:
   - [x] Only documentation/plan files change; debugger behavior is preserved.
   - [x] Validation claims distinguish existing regression evidence from checks actually executed; no fabricated runtime repro or test outcomes.
4. **Scope boundary**: documentation maintenance only; no runtime implementation, new runtime regression tests, unrelated cleanup, dependency/version work, merge, or release.

## Strategy

1. Preserve the completed issue/guidance investigation and approved acceptance/technical decisions.
2. Parent finishes bounded source verification and updates LESSONS.md: add the baseline/maintenance note and concise source-linked lessons, and correct conflicting historical advice inline.
3. Parent validates exact claims, links, anchors, and symbols, checks whitespace, and completes local review. Record actual outcomes and remaining limits rather than predicted passes.
4. Planner records the resulting ready-for-PR checkpoint on a bounded update; trusted host archives the plan. Parent then commits, pushes, opens the PR, and monitors actual CI/review through the source PR Watcher without merging.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Source issue/guidance investigation | Done, parent-reported | Parent | Issue scope, document baseline, current guidance, and supplied evidence captured below. |
| Acceptance contract and technical decisions | Done, parent-approved | Parent | Documentation-only scope, acceptance, and validation approach recorded. |
| Source-linked LESSONS.md corrections/additions | Done, parent-reported | Parent | Reviewed baseline, 14 source-linked current lessons, inline supersession corrections, and identifier repairs complete; useful chronology retained. |
| Exact documentation validation and local review | Done, parent-reported | Parent | Private validator and whitespace check passed after correcting seven historical citations; direct source/regression assessment and actual-diff review complete, with no unresolved local findings. Final post-archival validator and cached/worktree whitespace checks also passed. Evidence and limits recorded below. |
| Runtime behavior change and new runtime regression tests | Not applicable | Parent | Documentation-only boundary retained; no runtime implementation or new runtime tests introduced. |
| Source-plan ready-for-PR handoff and trusted-host archival | Done, parent-reported | Planner / trusted host | Ready-for-PR outcomes recorded; trusted host archived the plan at `.github/plans/archived/FIX_184_LESSONS_MAINTENANCE_PLAN.md` and verified the active path is absent, with no duplicate. All subsequent follow-ups use this archived path. Planner made no move or staging operation. |
| Commit/push/open PR | Pending | Parent | Own branch committed/pushed; PR against `main` references issue 184. |
| Source PR Watcher CI and review feedback | Pending | Parent | Actual CI and review feedback addressed until ready to merge; no merge performed. |

## Investigation log

### Initial handoff — 2026-11-10

The following technical evidence is **parent-verified and supplied**, not re-investigated by the planner. Source/test pointers are evidence references, not product-edit directives; exact link/symbol verification was pending at materialization and is completed in the checkpoint below.

- **Attach selection and bootstrap:** `adapter/servers.py::_should_use_remote_exec` prefers available `sys.remote_exec` on all platforms unless `DEBUGPY_USE_INJECTION=1`. Windows resolves the venv-launcher PID first; failures retain native fallback. Native `attach.c` still has loader-lock `Sleep(200)`, not a session-readiness handshake. Current native bootstrap executes on an owned worker and validates completion results; `attach_pid_injected.py` repairs main-thread identity if `threading` is first imported there.
- **Thread registry and tracing:** `frames.py` registers without probing other threads, logs/publishes outside `_cvar`, prunes liveness outside `_cvar` from a tracing-suppressed debugger context, and revalidates both snapshot identities. `tracer.py` enumerates outside `_cvar` and suppresses housekeeping tracing before stdlib `_bootstrap` registry locks. Supplied regression pointers: `tests/tests/test_thread_registry.py` and `test_tracer_pause.py`.
- **Messaging, bootstrap framing, and stdio:** `messaging.send_request` publishes request ownership and optional `on_before_send` state before bytes. `adapter/_bootstrap.py` uses a bounded authenticated length-prefixed failure message and full-transfer deadline, not EOF. `tests/tests/test_attach_pid_bootstrap.py` covers open-writer, malformed framing, fragmentation, deadlines, and token redaction. Recent stdio fixes own/cancel active reads and drain handlers before transport/session cleanup; supplied evidence includes `tests/tests/test_stdio_teardown.py` and `tests/debugpy/common/test_messaging.py`.
- **Recent history identified for the parent's remaining bounded verification:** startup readiness and same-thread caller rearming (#225); startup defaults/session reset (#214); safe-path CLI (#185); descriptor reuse/Windows stdio (#189/#208); nested fork/forkserver cleanup (#150); watchdog timeout ownership (#152); cross-OS and symlink source identity (#205/#211); template stepping (#217); generated-source maps (#221); formatting/inspection hooks (#207); UTF-16 column breakpoints/bytecode stepping (#206).
- **Known historical corrections:** bare exit 1 without a pytest summary is not proof of a native crash; other entries identify `os._exit(1)`. Early shared-pipe subprocess-hang analysis was later refuted by packaging/reverse-request evidence. Skipped-exception-ID retention was superseded by traceback-based checks. Old `remote_exec` platform exclusions are stale. Corrupted inline identifiers near the April stepping/SystemExit notes need repair.
- **Execution state at materialization:** no runtime repro, backend execution, failing/passing runtime test result, or documentation-validation pass was claimed. Parent's exact documentation checks and local review were pending. A previous synchronous planner refused only over the checklist concern and wrote no files; the parent then supplied the explicit authorized checklist.
- **Planner bootstrap:** supplied target/artifact roots were bound without retargeting and complete target policy read. Installed pack is 0.2.39; identity reports no MCP disk drift, export not supplied, and host-loaded definitions unknown. This is not debugger execution proof. Private receipt: `planner-184-materialization-identity.json` under the artifact root above.

### Ready-for-PR checkpoint — 2026-11-11

All changes, commands, results, and review outcomes below are supplied by the parent; the planner did not rerun checks or inspect product files.

- **Implemented documentation:** LESSONS.md now records reviewed baseline `4a26b14` (2026-11-10), maintenance/evidence guidance, and 14 source-linked current lessons: thread callback/bootstrap locking; configured attach readiness and caller rearming; PID backend/result/readiness ownership; length-framed bootstrap diagnostics; stdio/watchdog cleanup; asynchronous responses; forkserver ordering; startup defaults; exception verification/SystemExit selection; source identity/mapping; fine-grained execution; template invocation lifetimes; public inspection callbacks; and CLI/import/exit ownership.
- **Historical corrections:** inline updates cover Windows `remote_exec` selection, the current ready/release file handshake, instruction versus line stepOut, per-thread settrace, the canonical frame-classification owner, unsafe exception-ID tracking, obsolete client path resolution, private-threading assumptions, speculative subprocess cause, unknown local environment limits, and corrupted identifiers/replacement characters. Useful incident chronology is retained.
- **Preliminary validator correction:** the private validator detected seven historical test citations without linked regression files. The documentation now links those real regression files. No validation failure was ignored; no runtime product defect was discovered or changed.
- **Exact successful command, executed by the parent:**

  ```powershell
  & 'C:\Users\hechang\AppData\Local\uv\cache\environments-v2\check-21cafaea6fbad110\Scripts\python.exe' 'C:\Users\hechang\.copilot\session-state\2a1d8106-618c-470c-a36c-58d5d40f36ae\files\validate_lessons.py' (Get-Location).Path
  ```

- **Result:** `PASS: 56 local links, 17 named regressions, 31 linked Python test files; clean text and fences.` The validator checks local destinations, test symbols via AST, replacement/control characters, balanced fences, and known superseded directives. It is a private session artifact, not new repository tooling; these counts do not claim runtime test execution.
- **Whitespace and scope:** parent reports `git --no-pager diff --check` passed. LESSONS.md diff is 362 insertions/75 deletions; the only other worktree file is this required untracked source plan. No runtime source, tests, dependencies, or CI files changed.
- **Local review:** parent directly assessed new claims against current implementation and existing regression bodies/definitions, and reviewed the actual diff including corrected historical guidance. `docs/review-rules.md` was read. No additional local ReviewService pass was selected for documentation-only risk; no unresolved local findings remain. Source PR reviews will be monitored as entrusted.
- **Evidence limits:** no runtime backend or native suite was executed or claimed. Static documentation validation is the exact acceptance proof for this documentation-only change, not a runtime-suite result. Actual PR CI and human/reviewer feedback remain pending.
- **Publication handoff:** target PR-template search found none. Intended base remains `main`, on own branch `heejaechang-lessons-maintenance`. Parent must archive/stage only the exact plan, rerun final documentation checks, commit with the required coauthor trailer, rebase/push, open the PR referencing the full source issue URL, update in-progress issue status, and use the actual source PR Watcher until ready to merge without merging. No remaining implementation follow-up issue is known; none is manufactured.

### Trusted-host archival and final documentation checks — 2026-11-11

This checkpoint supersedes the earlier pending archival/final-check state; prior checkpoint history is retained. Commands and filesystem/status observations are parent-supplied, not executed or independently checked by the planner.

- **Actual archival:** parent/trusted host ran `git add -- .github\plans\FIX_184_LESSONS_MAINTENANCE_PLAN.md`, then `git mv -- .github\plans\FIX_184_LESSONS_MAINTENANCE_PLAN.md .github\plans\archived\FIX_184_LESSONS_MAINTENANCE_PLAN.md`.
- **Location verification:** explicit parent filesystem verification confirmed the original active path is absent and `.github/plans/archived/FIX_184_LESSONS_MAINTENANCE_PLAN.md` exists. Scoped Git status at that checkpoint showed only `A .github/plans/archived/FIX_184_LESSONS_MAINTENANCE_PLAN.md`; no duplicate active plan exists.
- **Final post-archival checks:** parent reports `git --no-pager diff --cached --check` and final `git --no-pager diff --check` passed. The same private validator was rerun after archival: `PASS: 56 local links, 17 named regressions, 31 linked Python test files; clean text and fences.`
- **Bounded link correction:** this planner UPDATE changes the archived plan's LESSONS.md link from `../../LESSONS.md` to `../../../LESSONS.md` and updates current self/handoff references and next steps to the archived path. The parent-reported checks above precede this bounded content update; the planner did not rerun checks or stage this edit.
- **Scope and remaining work:** LESSONS.md and this archived plan remain the only delivery files. No runtime backend/native suite was executed or claimed; no remaining local findings or implementation follow-up issues are known. PR-template search found none, and the renamed branch has no existing PR. Git publication and actual downstream CI/review have not started; intended base `main` and the no-merge boundary are unchanged.

## Decisions

| Recorded date | Approved decision | Rationale |
| --- | --- | --- |
| 2026-11-10 | Documentation-only LESSONS.md maintenance plus required plan; retain useful history and correct contradictions inline. | The source issue requests current lessons and reports no runtime symptom. |
| 2026-11-10 | Use existing source/regression evidence, exact documentation checks, and local review; no new text-assertion/runtime tests or full runtime suite for this scope. | Validate documentation accuracy without introducing unrelated behavior or claiming unobserved tests. |
| 2026-11-10 | Use the parent's explicit checklist without claiming canonical completeness; retain parent-owned archival/publication/monitoring. | Resolves the narrow checklist omission while preserving bounded planner authority and the original no-merge delegation. |

## Risks / unknowns

- Documentation implementation, direct validation, local review, trusted-host archival, and post-archival documentation checks are complete per the parent. Git publication and actual downstream PR CI/review have not started; no merge is authorized.
- Static link/symbol/text checks and direct source/regression review do not establish runtime-suite health. Runtime tests remain not applicable to this documentation-only change; no backend/native execution is claimed.
- Host-loaded tool definitions remain unknown and do not establish native execution. No remaining implementation follow-up issue is known.

## Learnings

- Capture the reviewed baseline and maintenance guidance in LESSONS.md, with concise lessons anchored to resolving source and regression symbols.
- Preserve useful history while labeling/correcting superseded explanations; distinguish verified source behavior, historical hypotheses, and execution evidence.

## Next steps

1. **Parent:** include this bounded archived-plan correction with LESSONS.md in the commit with the required coauthor trailer, then rebase/push own branch `heejaechang-lessons-maintenance`. Exit: the exact archived plan `.github/plans/archived/FIX_184_LESSONS_MAINTENANCE_PLAN.md` and LESSONS.md are committed/pushed, with no duplicate active plan.
2. **Parent:** open the PR against `main` referencing `https://github.com/microsoft/debugpy2/issues/184` and update in-progress issue status. Exit: the actual PR and issue-status update are recorded.
3. **Parent:** use the actual source PR Watcher to address CI failures and PR review feedback. Exit: PR is ready to merge; no merge or release performed. All subsequent bounded planner updates use `.github/plans/archived/FIX_184_LESSONS_MAINTENANCE_PLAN.md`; do not recreate an active plan.
