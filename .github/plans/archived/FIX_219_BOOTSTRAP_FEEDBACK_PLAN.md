# Issue #219: Bounded PID-attach bootstrap feedback

## Context

- **Source issue:** microsoft/debugpy2 #219 - https://github.com/microsoft/debugpy2/issues/219.
- **Goal:** Complete the entrusted native Copilot App issue-219 pilot: reliable bounded PID-attach bootstrap feedback independent of sender EOF, faithful native evidence, regression/fix, validation/review, committed and pushed PR, and the actual source PR Watcher. Final merge stays with the user.
- **Authority:** `PLAN_REQUEST: MATERIALIZE`; `AUTHORITY_SOURCE: approved_handoff`. The supplied issue-219 pilot handoff, gated RCA, passing causal spike, and private `issue-219-rca-evidence.txt` / `issue-219-rca-verdicts.txt` define the strategy. This is not a discovery request.
- **Original user request, verbatim:** "alright, let's try another issue and see whether it works end to end this time".
- **Entrusted closeout:** The caller confirmed approval through fix, validation, commit/push, PR creation, and watcher, with final merge left to the user. The user's condition was: "yes, but make sure to assign the issue to me first if it is not already assigned to me".
- **Issue checkpoint supplied by caller:** OPEN; assignees independently read back as `heejaechang` and `finnagin`, preserving the existing assignee; no comments, zero artifacts from a successful API list, and no images. These are handoff observations, not a fresh issue query by the planner.
- **Execution identity:** Reuse the supplied, natively bound worktree and feature branch `heejaechang-pid-attach-feedback`. Base/current committed revision at handoff: `43151df63abbfce0fc8b6ad3c9c0fa992e264276`. Do not retarget the session or replace the worktree.
- **Existing edited files, reported and validated by caller:** `src/debugpy/adapter/_bootstrap.py` and `tests/tests/test_attach_pid_bootstrap.py`. Preserve these causal-spike edits; they are supplied implementation facts, not guessed fix locations.
- **User impact:** A complete initialization exception can otherwise disappear before normal injection diagnostics and stderr output, even though its authenticated bytes already arrived.
- **Non-goals:** Other issues; the previous PR221 service/canvas; toolset changes; duplicate controllers; merge; release; public debugpy disclosure; establishing the cited macOS CI cause; unobserved interpreter/backend/editor behavior.
- **Recorded:** 2026-11-10.
- **PLAN_PATH:** `.github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md`. Trusted-host archive is complete; no duplicate active issue-219 plan remains. All subsequent plan updates address this archived path.
- **Current phase:** Implementation plan **archived / ready for authorized publication** within original authority; W12 is complete. Implementation/direct acceptance and configured Ruff remain complete as supplied. Review disposition remains **SOURCE REVIEWSERVICE FAILURE / native pilot limit**, with bounded direct diff review as the separate actual fallback. The entire pilot is not successful or complete. W13-W16 remain pending: final candidate validation, commit/push, PR creation, source watcher ownership/start, CI/feedback handling, and after-App-idle lifetime proof.

This file is the source of truth. No target `.github/plans/README.md` or existing target plan was present when materializing it, so the installed pack's plan conventions were used. This bounded planner operation records authority and evidence; it does not implement, run checks, use Git, launch agents, publish, or monitor.

## Acceptance Contract

The checked items below record caller-supplied causal-spike and final direct acceptance evidence on the selected Windows environment, configured Ruff after explicit recovery, and completed review disposition. They do not imply source ReviewService success, completion of publication/lifecycle work, or new execution by the planner.

1. **Observable change:** A complete authenticated, bounded bootstrap exception reaches normal `InjectionDiagnostics` and the stderr callback before sender EOF, including when socket close is delayed by 400 ms.
2. **Success criteria:**
   - [x] Actual generated reporter, real TCP, normal diagnostics/output consumer, and 400-ms delayed close -> complete exception delivered before EOF.
   - [x] Fragmented header/body transfer lasting longer than listener polling, but within the finite whole-message deadline -> accepted complete feedback.
   - [x] Expired, partial, empty, oversized, malformed, and stale-token messages -> rejected without consuming the valid attempt.
3. **Regression guard:**
   - [x] Healthy bootstrap remains silent.
   - [x] Both tokens remain redacted.
   - [x] Declared payload remains bounded to 64 KiB; exactly maximum-sized valid payload remains supported.
   - [x] Unusable-stderr behavior is preserved.
   - [x] Close remains prompt and idempotent, with owned workers and sockets cleaned up.
   - [x] Direct caller/native attach behavior validated: final native selection 58/58 passed, zero failures/errors/skips; results and selected execution limits retained.
   - [x] Configured Ruff formatting/checks completed after isolated-tool recovery; `git diff --check` passed.
   - [x] Review disposition completed: **SOURCE REVIEWSERVICE FAILURE / native pilot limit**, followed by bounded direct diff review with no actionable defect. No source findings were returned to accept/disprove/defer; no source-engine success or approval is claimed.
4. **Scope boundary:** Only issue #219's private bootstrap feedback protocol/tests, direct callers, and approved publication/monitoring in `microsoft/debugpy2`. No merge, release, toolset work, unrelated fixes, public debugpy disclosure, invented macOS cause, or unsupported execution claims.

**Acceptance/pilot limitation:** The selected 0.2.38 source ReviewService failed before findings. Its failure remains explicit while entrusted PR publication proceeds; completed direct review is not a successful source ReviewService run or a wholly successful native pilot.

## Constraints & policies

- Preserve the existing native binding, selected feature branch, existing environments, and validated product edits.
- Keep target debugger execution separate from automation Python. Use the target's native regression harness and configured checks for remaining validation; keep planned checks distinct from executed results.
- Supplied execution was **Windows AMD64, ordinary GIL CPython 3.14.6**, importing `debugpy` from the bound target's `src/debugpy`, not automation Python.
- The feedback-protocol causal proof concerns adapter feedback before engine startup. Final caller/attach checks used default configuration only; they do not attest monitoring/settrace callback parity or a backend-specific execution matrix.
- Actual DAP remote-exec attach, cleanup, and adapter/CLI stepping through interpreter/Windows launcher PIDs are covered by the final selected native checks. No alternate platform/version, full DAP matrix, editor end-to-end execution, or original macOS CI cause is claimed. The two real `sys.remote_exec` import-failure cases passed unskipped, but the delayed-EOF fixture was not injected into a real remote-exec target.
- Evidence verification is required. Existing runtime probes, causal controls, native regression, gate, and adversarial result are retained as the supplied proof; do not relabel them as debugger inspection or editor proof.
- Use the source ReviewService and source PR Watcher rather than another review or monitoring controller. The actual source ReviewService attempt failed before findings; the supplied bounded direct diff review is the fallback, not a replacement controller or source-engine success. Do not revive the previous PR221 service/canvas.
- Private evidence stays in the already bound session artifact store. This repository plan uses only evidence handles/basenames and run labels, deliberately omitting absolute private host paths. Do not place private paths or evidence contents in public debugpy output.
- No target dependencies or toolset content changed in the supplied implementation/validation; no release is authorized. The selected toolset/runtime version is 0.2.38.
- Cleanup stays with actual creation owners. Supplied probe workers joined and sockets closed; a future lifecycle receipt must not be inferred from that earlier cleanup.
- The planner alone maintains the plan through bounded requests and does not move, archive, or stage it. The trusted host completed the `git mv` archive to `.github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md` before final candidate validation, commit/push, PR creation, and monitor start; those remaining steps have not occurred.
- All subsequent plan updates address `.github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md`. CI/review work does not create another active implementation plan. Final merge remains exclusively with the user.

## Strategy

The following phases materialize the approved handoff; they do not introduce a new implementation strategy.

1. **Retain established cause and acceptance - complete.** Preserve the actual reporter/consumer reproduction, independent causal controls, `RCA_GATE: PASS`, `RCA_ADVERSARY: SURVIVED`, and the acceptance contract.
2. **Retain regression and producer correction - implementation complete.** Preserve the failing-before regression unchanged after the fix, the approved private framing/deadline correction, the protocol docstring, and passing focused/final native results. No behavioral product changes followed the final 58-case proof.
3. **Relevant validation and review disposition - complete with source-engine failure retained.** Final direct caller/native attach selection passed 58/58; configured Ruff passed after explicit isolated-tool recovery. Source ReviewService failed before findings; bounded direct diff review found no actionable defect. This is disposition completion, not source ReviewService success.
4. **Close implementation and prepare publication - plan archived / ready for authorized publication.** Actual target template absence is verified; use a freeform issue-linked body with accurate tests/results/limits. The trusted host completed archive to `.github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md` before final candidate validation, commit/push, PR creation, and monitor start. Final candidate validation and those publication/lifecycle steps remain pending.
5. **Publish and exercise the owned lifecycle - pending.** Commit/push the entrusted branch, create the PR with a closing reference to #219, retain the canonical URL, and start the actual source PR Watcher with the published-worktree owner. Retain watcher URL/owner receipts, CI/feedback handling evidence, and separate after-App-idle lifetime proof. Do not merge.

### Verified root cause

- **Defect:** The old receiver required EOF before decoding a complete payload and used a 250-ms whole-read deadline while waiting for that EOF. A timeout discarded the feedback before the normal consumer could receive it.
- **Boundary:** The actual generated reporter sent the authenticated exception over real TCP to the real receiver and normal `InjectionDiagnostics`/stderr callback. This is a shared private framing/completion producer correction, not downstream output suppression.
- **Causal evidence:** All 244 receiver bytes arrived at 2.63 ms; the next read timed out at 254.51 ms while the receiver remained open. Immediate EOF and half-close controls delivered. A receiver-only one-second deadline restored delivery. The earlier whole-timeout control also delivered but still waited for close.
- **Gate:** `RCA_GATE: PASS` from native `_RootCauseGate`.
- **Independent challenge:** `RCA_ADVERSARY_ACTION: run` because the initial challenge was missing; `RCA_ADVERSARY: SURVIVED` from native `_RootCauseAdversary`. No gate or challenge request remains pending.
- **Limits:** This establishes the controlled adapter feedback defect, not the separate macOS CI cause or delayed-EOF execution inside a real remote-exec target.

### Approved causal-spike decisions

- Use a four-byte big-endian payload length before the existing token/newline/summary/newline/traceback payload.
- Bound the declared payload to 64 KiB before body allocation/read.
- Read exactly the header and body against one shared monotonic one-second transfer deadline, independent of 250-ms listener polling.
- Keep the generated reporter standalone and send the matching prefix with bounded one-second connect/send operations.
- Do not wait for EOF and do not accept buffered incomplete data on timeout.
- Preserve authentication, both-token redaction, invalid-message rejection without consuming a valid attempt, healthy silence, unusable-stderr behavior, and owned shutdown.

## Work items

Statuses reflect supplied facts unless the row explicitly concerns this plan's editorial maintenance. Completed implementation/direct acceptance and review disposition do not mean successful source ReviewService execution or completed publication/lifecycle.

| ID | Deliverable | Status | Owner | Exit criteria / retained result |
| --- | --- | --- | --- | --- |
| W01 | Issue selection, authority, assignment | Complete - supplied | Trusted host | Issue #219 and original scope retained; `heejaechang` assigned while preserving `finnagin`; merge excluded. |
| W02 | Source plan and Acceptance Contract | Complete - maintained | `_DebugpyPlanner` | This issue-numbered plan records scope, acceptance, decisions, evidence, limits, and remaining owners. |
| W03 | Faithful reproduction, causal evidence, RCA gate/challenge | Complete - supplied | Original investigation/gate/adversary owners | Actual reporter/TCP/consumer proof retained; gate PASS and adversary SURVIVED; no outstanding evidence request. |
| W04 | Failing-before native regression | Complete - supplied | Implementer / trusted host | `test_complete_bootstrap_failure_does_not_wait_for_eof` failed against unchanged product with `[False] != [True]`; same test unchanged after fix. |
| W05 | Private protocol correction and documentation | Complete - implementation | Implementer / trusted host | Approved framing/deadlines implemented in existing edits; `FailureReceiver` docstring documents the protocol; no target dependency/toolset change; no behavioral product changes after final 58-case proof. |
| W06 | Focused native acceptance and evidence verification | Complete - supplied | Implementer / trusted host | Baseline 29/29; post-spike bootstrap file 38/38; real import-failure cases unskipped; after-probe delivers at 2.10 ms before sender close; no investigative receiver instrumentation; cleanup retained. |
| W07 | Direct caller/native attach validation | Complete - supplied | Trusted host / implementer | Final native selection passed 58/58, zero failures/errors/skips, Windows AMD64 GIL CPython 3.14.6, default configuration only; exact selectors, retained tests receipt/hash, and limits recorded below. |
| W08 | Configured Ruff quality gate | Complete - recovered and passed | Trusted host / implementer | Initial native-environment `python -m ruff` failed `No module named ruff`; existing `uv tool run` recovered in an isolated tool environment; changed-file formatting/checks and `git diff --check` passed without changing debugger/automation environments. |
| W09 | Source ReviewService attempt and review disposition | Disposition complete - SOURCE REVIEWSERVICE FAILURE / native pilot limit | Source review owner / trusted host; direct fallback by trusted host | Full local source review failed before findings on artifact-root diff/installed-pack subpath rejection; `review/native-review-failure.json` retains the original request and exact tool result without altering the error. Separate `review/direct-review-disposition.json` retains bounded direct review findings/dispositions: no actionable defect. No returned source findings to accept/disprove/defer and no source success/approval. |
| W10 | Final implementation completion / ready-for-PR checkpoint | Complete - implementation ready for PR preparation | Trusted host supplies facts; `_DebugpyPlanner` records | W07/W08/W11 complete and W09 disposition complete with failed source engine retained as an acceptance/pilot limitation. Proceed within original publication authority; entire pilot is not successful or complete. |
| W11 | Actual target PR template verification | Complete - verified absent | Trusted host / publication owner | No tracked matching template paths, no applicable root or `.github` top-level files, and no `.github/PULL_REQUEST_TEMPLATE` directory. Use a freeform issue-linked PR body with accurate tests/results/limits. |
| W12 | Final implementation-plan archive | Complete - supplied trusted-host archive | Trusted host / publication owner | Trusted host staged only the exact authorized untracked plan, then used `git mv` to `.github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md` before final candidate validation, commit/push, PR creation, and monitor start. Supplied readback: `active_exists=False`, `archived_exists=True`; no duplicate active plan. All subsequent plan updates use the archived path. Planner did not move/archive/stage it. |
| W13 | Final candidate validation, commit and push entrusted fix | Pending | Trusted host / publication owner | After archive, final candidate validation completed and relevant fix/tests/docs plus archived plan committed and successfully pushed on the entrusted branch; actual validation/revision/push state retained. |
| W14 | PR creation and canonical URL | Pending | Source publication owner / trusted host | Freeform issue-linked PR body accurately records tests/results/limits, including source-engine failure, with closing reference to #219; canonical GitHub PR URL retained. |
| W15 | Actual source PR Watcher startup | Pending | Source PR Watcher / published-worktree owner | Actual watcher and UI started for the published PR; watcher URL, ownership, and startup receipts retained; no duplicate controller or merge enablement. |
| W16 | CI/feedback handling and after-App-idle lifetime proof | Pending | Source PR Watcher / trusted host | Actual CI/feedback handling exercised and state recorded; separate evidence demonstrates the owned watcher's lifetime after App idle. Startup alone is not that proof. |

Final merge is not a work item delegated to an agent; it remains a user decision.

## Investigation log

### Private evidence index

All entries below are **private artifact handles**, not repository files or public links. Resolve them only through the original trusted host's already bound artifact store. Absolute evidence paths are intentionally not reproduced here.

| Evidence handle / run label | Supplied observation |
| --- | --- |
| `issue-219-rca-evidence.txt` | Full unchanged failing reporter/consumer reproduction and causal report. |
| `issue-219-rca-verdicts.txt` | Native gate PASS, independent adversary SURVIVED, limits, and causal-spike outcomes. |
| `issue-219-repro-before.json` | Original reporter/consumer observations: immediate EOF delivers; 400-ms close delay loses feedback under the old deadline; one-second control delivers. |
| `issue-219-adversary-probe.json`, `issue-219-adversary-controls.json` | Independent received-byte timing, half-close, and receiver-only deadline controls; owned workers joined. |
| `tests.json`, `junit.xml` - `baseline-bootstrap` native-test run | Full unchanged bootstrap file: 29/29 pass, including both real `sys.remote_exec` import-failure cases unskipped. |
| `tests.json`, `junit.xml` - `delayed-eof-before` native-test run | New delayed-EOF regression failed first against unchanged product: `[False] != [True]`. |
| `tests.json` - `framed-feedback-spike` native-test run | Full changed bootstrap file: 38/38 pass, including both real import-failure cases unskipped. |
| `issue-219-repro-after.json` | Same real reporter/normal consumer probe after correction: delayed-EOF feedback delivered at 2.10 ms, before sender close. |
| `environment.json` - `native-environment` receipt | Selected Windows AMD64 GIL CPython 3.14.6 environment; SHA-256 `70582563360c05c2a15034ea027680ddb4b8f47caa731b719a6ff32089d76ea1`; target imports from bound `src/debugpy`. |
| Toolset identity and `host-observations.json` - `pilot-preflight` | Supplied source-635/current/MCP-import fingerprint `bd2393c40a9bbc8c313e86cd7a19c5d8fa79f79646a561df0d635eac23bbe065`, version 0.2.38; two host-loaded skill base paths explicitly observed; whole host-definition attestation unknown. |
| `native-tests/direct-attach-validation/tests.json` | Final direct caller/attach selection: 58/58 passed, zero failures/errors/skips; SHA-256 `ea27da0da389d8e9e83ee286f1d8aa71a6097500f47d808320ade05d16c37a64`; selected Windows AMD64 GIL CPython 3.14.6, default configuration only. |
| `review/native-review-failure.json` | Original failed native-review request and exact tool result, including the original error without alteration; source ReviewService failed before findings, not source success. |
| `review/direct-review-disposition.json` | Separate bounded direct review findings/dispositions; no actionable defect found. This is the actual fallback, not a successful source ReviewService result or approval. |
| Caller-supplied configured-check results | Initial missing-Ruff failure, isolated `uv tool run` recovery, changed-file formatting/check success, and passing `git diff --check`; not a hidden first-attempt success. |
| Caller-supplied actual target template check | No tracked `*PULL_REQUEST_TEMPLATE*`, `*pull_request_template*`, or `*pull-request-template*` paths; no applicable root/`.github` top-level files; `.github/PULL_REQUEST_TEMPLATE` absent. |

### Checkpoint: reproduction through causal spike - supplied, 2026-11-10

- The real generated reporter sent a complete 244-byte message. Under the old 250-ms whole-read deadline, only delayed EOF lost the message; immediate and one-second controls delivered.
- Independent controls observed all bytes at 2.63 ms, timeout at 254.51 ms with receiver still open, half-close delivery before socket close, and restoration from a receiver-only one-second deadline.
- The gate accepted the runtime-probe evidence and the independent challenge survived. This does not establish a macOS CI cause.
- The delayed-EOF native regression was added and failed before changing product code; its test remains unchanged after the fix.
- The corrected bootstrap file passed 38/38. Tests guard generated reporter delivery before EOF, fragmented header/body beyond polling, finite deadline rejection, malformed/partial/empty/oversized frames, stale authentication, exactly maximum-sized payload with both tokens redacted, healthy behavior, and owned shutdown.
- The post-fix original probe delivered at 2.10 ms before sender close. Final regression/probe used no investigative receiver instrumentation; workers and sockets were cleaned.
- Direct caller/native attach validation, configured Ruff, and ReviewService disposition were not yet completed at this earlier checkpoint; the final checkpoint below supersedes that pending state.

### Checkpoint: plan materialization - 2026-11-10

- Recorded the approved handoff and private reports without researching another strategy or changing product edits.
- This planner operation ran no tests, Git, review, publication, monitoring, or child agents.
- No command proposed in the remaining work is an executed result. PR URL, watcher URL/owner receipts, and after-App-idle lifetime evidence have not been supplied.

### Checkpoint: final direct acceptance, review disposition, and PR-preparation handoff - pre-archive, supplied, 2026-11-10

- Final native direct caller/attach selection passed 58/58 with zero failures/errors/skips on Windows AMD64 GIL CPython 3.14.6. The retained receipt and SHA-256 are indexed above.
- Exact supplied selectors:
  - Full `tests/tests/test_attach_pid_bootstrap.py`.
  - `test_adapter_clients.py::test_pid_attach_always_closes_bootstrap_feedback`.
  - `tests/debugpy/server/test_attach_to_pid.py::test_remote_exec_bootstrap_explicit_path`.
  - `tests/debugpy/test_remote_exec_attach.py::test_attach_pid_uses_remote_exec`.
  - `tests/debugpy/test_remote_exec_attach.py::test_attach_pid_remote_exec_cleanup_with_raised_exceptions`.
  - `tests/debugpy/test_remote_exec_attach.py::test_attach_pid_remote_exec_stepping`.
- These include actual DAP remote-exec attach, cleanup, and adapter/CLI stepping through interpreter/Windows launcher PIDs in default configuration only. They are not monitoring/settrace callback parity attestation, alternate platform/version evidence, or proof of the original macOS CI cause.
- Initial configured lint using the native test environment's `python -m ruff` correctly failed `No module named ruff`. Recovery used existing `uv tool run` in an isolated tool environment while preserving original debugger and automation environments. Ruff formatted only the changed Python files (one reformatted, one unchanged), then `ruff check` on both passed. `git diff --check` passed. This is explicit tool/dependency recovery, not first-attempt success.
- Native `debugpy_code_review` attempted full local ReviewService with `base_ref=HEAD`, `include_committed=false`, `include_uncommitted=true`, `include_untracked=false`, and `lightweight=false`. It **FAILED before findings**: its own artifact-root review-input `diff.patch` was rejected as not a subpath of the installed pack root. The original request and exact tool result, including the unaltered private error and complete parameters, are retained separately in `review/native-review-failure.json`, not this committed plan.
- This is a genuine selected 0.2.38 **SOURCE REVIEWSERVICE FAILURE / native pilot limit**, reported to the coordinating session. It is not toolset work in this product issue. No pack/registration/cache edits, artifact relocation, SDK coordinator, or second review controller were used.
- The actual fallback was bounded direct review of the exact product/test diff and tightly coupled `InjectionDiagnostics`/attach callers using the loaded source `docs/review-rules.md`. No actionable defect was found: exact header/body reads, shared monotonic receive deadline, matching standalone reporter frame, bound before body read, constant-time authentication, both-token redaction, invalid/incomplete rejection with a subsequent valid attempt, callback/close ownership, and test teardown agree with actual native evidence. Separate findings/dispositions are retained in `review/direct-review-disposition.json`.
- Native source review result remains unavailable. Disposition is failed source engine plus completed direct review, not unaddressed product findings. No source findings exist to accept/disprove/defer, and no source ReviewService success or approval is claimed. Proceed with entrusted PR publication while explicitly retaining this acceptance-run limitation; do not label the entire pilot successful.
- Actual target template verification found no tracked `*PULL_REQUEST_TEMPLATE*`, `*pull_request_template*`, or `*pull-request-template*` paths, no applicable files in root or `.github` top-level, and no `.github/PULL_REQUEST_TEMPLATE` directory. Use a freeform issue-linked PR body with accurate tests/results/limits.
- Existing gate PASS, independent adversary SURVIVED, unchanged failing-before delayed-EOF regression, and passing uninstrumented causal spike remain valid. No behavioral product changes followed final 58-case proof. No target dependencies or toolset content changed; no release.
- GitHub authenticated identity was independently confirmed by the caller as `heejaechang`. The existing feature branch/worktree remain selected. Publication and watcher have not started; final candidate validation/archive, commit/push, PR creation, source watcher ownership/start, CI/feedback handling, and after-App-idle lifetime proof remain pending with their original owners.
- W07/W08/W11 are complete, W09 disposition is complete with source-engine failure retained, and W10 records implementation ready for PR preparation within original authority. The trusted host must archive to `.github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md` before final candidate validation, commit/push, PR creation, and monitor start. Subsequent plan updates use that archived path after the move.
- This bounded planner update changed only plan content, including ASCII punctuation normalization. The planner did not move/archive/stage the plan, run tests/Git/review, publish, or start monitoring.

### Checkpoint: trusted-host archive and separate review evidence - supplied, 2026-11-10

- The trusted host staged only the exact authorized untracked issue-219 plan, then used `git mv` to `.github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md`. Supplied archive readback: `active_exists=False`, `archived_exists=True`; scoped Git status at that checkpoint was `A .github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md`; the host's `git diff --check` passed. No duplicate active issue-219 plan remains. These are supplied host observations, not Git operations or status checks by the planner.
- Archive completed before final candidate validation, commit/push, PR creation, or watcher start. W12 is complete and this implementation plan is archived / ready for authorized publication. W13-W16 remain pending; all subsequent plan updates address the archived PLAN_PATH.
- `review/native-review-failure.json` retains the original failed native-review request and exact tool result without changing the original error. `review/direct-review-disposition.json` separately retains bounded direct review findings/dispositions. Failed source ReviewService execution and completed direct fallback remain distinct outcomes; no source-review success is claimed.
- No retry or plugin/binding modification was made. The user separately directed the tool-owner session to remove the incorrect plugin-root-only review-input assumption. That separate request does not retroactively repair or erase the 0.2.38 pilot failure and does not authorize toolset edits in this product worktree.

## Decisions

Dates below are recording dates for the supplied decisions, not invented timestamps for earlier approvals.

| Recorded | Decision | Supplied rationale |
| --- | --- | --- |
| 2026-11-10 | Reuse the entrusted issue, binding, branch, and validated causal spike. | The original pilot already entrusts fix through publication/watcher; materialization does not reopen strategy or retarget work. |
| 2026-11-10 | Correct the shared framing/completion producer rather than suppress output loss downstream. | Actual complete receiver bytes are discarded while awaiting EOF; independent controls isolate that mechanism. |
| 2026-11-10 | Adopt bounded length framing and independent listener/transfer deadlines. | Complete feedback must not depend on close; slow valid fragments may finish within a finite whole-message bound. |
| 2026-11-10 | Never accept arbitrary buffered incomplete data after timeout. | An expired or incomplete transfer is not a complete authenticated message; invalid attempts must not consume the valid attempt. |
| 2026-11-10 | Retain gated RCA and failing-before/passing-after native evidence. | Gate PASS, adversary SURVIVED, unchanged regression, real reporter/consumer probe, and uninstrumented final proof support the correction. |
| 2026-11-10 | At initial handoff, leave caller validation, Ruff, source review, publication, and monitoring pending. | That handoff did not yet contain completion evidence; final direct validation/Ruff/review disposition are now recorded in the later checkpoint without claiming source-engine success. |
| 2026-11-10 | Record W07/W08/W11 complete and W09 disposition complete; W10 implementation ready for PR preparation. | Final native selection passed 58/58, configured Ruff passed after explicit recovery, actual template absence was verified, and bounded direct review found no actionable defect. |
| 2026-11-10 | Retain SOURCE REVIEWSERVICE FAILURE / native pilot limit while proceeding with entrusted publication. | Source engine failed before findings; exact failure/parameters are private, no returned findings require disposition, and completed direct review is not source success or full pilot success. |
| 2026-11-10 | Use a freeform issue-linked PR body with accurate tests/results/limits. | Actual target template check verified absence rather than relying on the initial negative glob. |
| 2026-11-10 | Trusted-host archive to `.github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md` is complete; use that PLAN_PATH for all follow-ups. | Host supplied archive/readback evidence before final candidate validation, commit/push, PR creation, and monitor start. Planner ownership remains editorial; W13-W16 remain pending. |
| 2026-11-10 | Keep merge with the user and make no release/toolset changes. | Those actions are outside the entrusted issue-219 pilot. |

## Risks / unknowns

- **SOURCE REVIEWSERVICE FAILURE / native pilot limit:** The selected source engine failed before findings on its artifact-root diff/installed-pack subpath check. Its native review result remains unavailable. W09 disposition is complete via failure retention plus bounded direct fallback, not successful source ReviewService execution/approval or unaddressed source findings.
- Direct caller/attach evidence is limited to Windows AMD64 GIL CPython 3.14.6 and default configuration. Actual selected DAP attach/cleanup/stepping coverage does not attest monitoring/settrace callback parity, alternate platforms/versions, a full DAP matrix, or editor end-to-end behavior.
- The cited original macOS CI cause is not established.
- Real `sys.remote_exec` import-failure tests passed, but that is not proof of delayed EOF inside an actual remote-exec target.
- Whole host-loaded agent/skill attestation remains unknown despite observed skill paths and source/runtime fingerprint evidence.
- Trusted-host archive is complete, but final candidate validation remains pending before commit/push, PR creation, and monitor start. The planner has not moved, archived, or staged this plan; all subsequent updates use `.github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md`.
- The pilot is not end-to-end complete until actual publication, source watcher ownership, CI/feedback handling, and separate after-App-idle lifetime evidence exist. A startup receipt is not a lifetime proof.
- Absolute private evidence locations are deliberately absent from this repository artifact. Resume through the original trusted host/session binding; do not guess a private root or session identity.

## Learnings

- Listener polling and whole-message completion are distinct bounds; EOF is not a reliable completion signal for this bounded feedback contract.
- Complete delivery requires a shared sender/receiver contract, not accepting whatever bytes happen to be buffered at timeout.
- The actual generated reporter, real transport, normal consumer, and receiver-only controls distinguish a completion-producer defect from downstream diagnostic suppression.
- Passing focused tests, source identity, actual loaded host definitions, watcher startup, and after-App-idle lifetime are separate observations.
- A failed source review engine and a completed bounded direct fallback are distinct outcomes; retain the genuine native pilot failure rather than reconstructing source-review success.
- Explicit isolated-tool recovery can complete configured Ruff without changing debugger/automation environments; the initial missing-module failure remains part of the record.
- These learnings are captured in this plan and the supplied protocol docstring. No broader toolset/docs/skills work is authorized by this bounded plan maintenance.

## Next steps

1. **Trusted host / publication owner:** Continue from `.github/plans/archived/FIX_219_BOOTSTRAP_FEEDBACK_PLAN.md`; archive is complete. Perform final candidate validation, then commit/push the entrusted fix and archived plan on the existing feature branch. **Exit:** actual final candidate results, committed revision, and successful push state retained; source-engine failure remains an explicit acceptance/pilot limitation, not an alleged successful gate. Subsequent plan updates use this archived PLAN_PATH; do not create an active copy.
2. **Source publication owner / trusted host:** Create the PR using a freeform issue-linked body and closing reference to #219; no applicable target template exists. **Exit:** canonical GitHub PR URL retained; body accurately records 58/58 native proof, configured Ruff recovery/pass, failed source ReviewService plus completed direct fallback, and execution/lifecycle limits.
3. **Source PR Watcher / published-worktree owner:** Start the actual watcher/UI and retain watcher URL and ownership receipts. **Exit:** one source-owned watcher for the published PR; no duplicate controller and no merge authorization.
4. **Source PR Watcher / trusted host:** Exercise actual CI/feedback handling and separately establish after-App-idle lifetime. **Exit:** actual handling/state evidence and separate lifetime proof retained through bounded updates to the archived plan, with remaining limits explicit. Startup alone is not lifetime proof, the native pilot is not wholly successful, and final merge stays with the user.
