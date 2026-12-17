# Fix #410: same-PID exec handoff

## Context

- Source: [microsoft/debugpy2#410](https://github.com/microsoft/debugpy2/issues/410).
- Authority: approved handoff from coordinator session `23f36cb1-a056-4ffe-b1fd-5d21768c4cc6`.
- Status: **Archived; implementation, exact final pre-publication validation, and open-PR overlap check complete.** Publication, remote CI, reviews, and merge remain pending; merge is not authorized.
- User impact: offering a replacement debug session after a same-PID `exec` does not prove it attached. Keep the old DAP session alive until the exact replacement attaches successfully, and do not leave the old session stranded when the replacement cannot attach.
- Scope: adapter exact-connection handoff and focused native DAP regression. No #396 work or broad launch changes. This handoff authorizes plan writing only in the planner session.

## Constraints & policies

- Keep the existing 30-second bound. Do not wait in accept or DAP handlers and do not nest old and new `Session` locks.
- Hook the client response only after the outbound offer. Observe readiness near `configurationDone` and keep the change disjoint from the #559 and #561 configuration hunks; recheck before publication.
- Use the native DAP integration harness and retain failing and passing evidence. Verify on WSL CPython 3.13.5 with both `sys.monitoring` and forced `sys.settrace`, covering the source and installed portable-wheel layouts after the fix. Do not infer other platform or interpreter coverage from those runs.
- Preserve the adapter's existing ownership boundary and the target's Python 3.10+ compatibility. Keep unrelated changes out.

## Acceptance Contract

1. **Observable change:** The old DAP session remains alive while the exact marked same-PID replacement is merely connected or offered. The old session ends on a successful handoff only after that replacement is configured and its attach response succeeds.
2. **Success criteria:**
   - [ ] Delay completion after an outbound offer; verify the old DAP session has not ended. Complete attach on the exact replacement and verify the old session then ends and the replacement remains usable.
   - [ ] Refuse or disconnect before successful attach; verify the old session is not stranded. Verify replacement death and expiry also resolve the handoff within the 30-second bound.
   - [ ] On an unsuccessful handoff, stage orphan-bootstrap release atomically only if still unclaimed; never disrupt a claimed or ready replacement. An unrelated connection must not satisfy readiness for the marked replacement.
3. **Regression guards:**
   - [ ] A late rejection after completed attach does not undo the successful handoff or disrupt the replacement.
   - [ ] Distinct-child behavior from #408 and existing replacement scenarios still pass.
4. **Scope boundary:** Adapter handoff plus focused native DAP regression only; no #396 or broad launch changes.

## Strategy

1. Add the focused native DAP regression and capture the unfixed failure before changing product code.
2. Link the handoff to the exact marked replacement connection. Resolve it on successful configuration and attach response, or on rejection, disconnect, replacement death, or timeout. Keep the wait outside accept/DAP handlers and avoid cross-session lock nesting. Stage orphan-bootstrap release atomically only while unclaimed.
3. Run the focused regression and guards on WSL CPython 3.13.5 for both engines, from source and from an installed portable wheel. Record the actual results and diagnostic limits. Recheck #559/#561 overlap before any publication handoff.

## Work items

| ID | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| 410-1 | Complete | Implementer | The unchanged native DAP regression failed against the unfixed adapter for the expected handoff-ordering defect. |
| 410-2 | Complete (implementation) | Implementer | Exact-connection handoff implemented with configuration and attach-response readiness, bounded cancellation, atomic unclaimed-orphan release, and obsolete back-link disposal on server disconnect. Exact-candidate verification is tracked in 410-3. |
| 410-3 | Complete | Implementer | The exact final product bytes passed post-archive source and installed portable-wheel runs on Ubuntu WSL CPython 3.13.5 with both backends. The supplemental monitoring probes passed; evidence and coverage limits are recorded below. |
| 410-4 | Archival and overlap check complete; publication pending | Coordinator | Stage the updated archived plan and publish the authorized PR. The refreshed check confirmed disjoint `clients.py` hunks at the recorded #559/#561 revisions. Remote CI and reviews remain pending; merge requires separate authorization. |

## Investigation log

- Approved handoff reports that the RCA gate returned **PASS** and the independent adversary returned **SURVIVED**. The actual adapter confirmed that sending the offer does not establish replacement readiness.
- Private RCA references (relative to the supplying session's artifacts root): `issue-410/RCA-evidence.txt` and `issue-410/RCA-debugger-evidence-20261217-yZRBHB.txt`.
- The unchanged native regression failed because the old session terminated during delayed same-PID attach. The live adapter showed that the offer was registered while the exact replacement had `server=None` and `_was_attached=False`; the original session terminated 2.010 seconds before attach.
- Implementation pairs the exact registry entries and waits for DAP configuration and a successful attach response. Rejection, disconnect, replacement death, and expiry at the unchanged 30-second deadline cancel the handoff. Orphan release is staged atomically only while unclaimed. The final change drops the obsolete back-link on server disconnect so exec chains do not retain old sessions.
- Immediately before the final back-link change, WSL CPython 3.13.5 source testing recorded **314 passed, 8 skipped per backend** (`sys.monitoring` and forced `sys.settrace`). The installed wheel recorded **8 passed per backend**, with the import confirmed in isolated `site-packages`. The source and wheel cases covered #408 distinct-child behavior and both replacement paths.
- On that same prior candidate, supplemental native monitoring death/expiry probes recorded **2 passed**: the old session terminated 0.005 seconds and 29.739 seconds after the offer, respectively. Retained private evidence under `issue-410/`: `final-source-*-output.txt`, `final-wheel-*-output.txt`, and `bound-probe-recheck-output.txt`. Source local review found no actionable comments before the final back-link change.
- Post-archive validation on Ubuntu WSL / CPython 3.13.5 reran the exact final product bytes with `DEBUGPY_USE_SETTRACE=0` (`sys.monitoring`) and `1` (forced `sys.settrace`). Source: **314 passed, 8 skipped per backend** (native multiproc selection plus all of `test_adapter_clients.py`). Installed portable wheel: **8 passed per backend** (native multiproc selection); the import resolved to `site-packages`. The only subsequent test edit wrapped a decorator and was verified to produce the same Python AST.
- Final cases included delayed same-PID attach with an early successful offer acknowledgement, late rejection after completed attach, early rejection and disconnect with safe release, existing replacement scenarios, and the #408 controls.
- Supplemental native monitoring death and expiry probes both passed: 0.005s and 29.739s from the offer, respectively; expiry was more than 30s from start. Private logs relative to the evidence root: `issue-410/archive-source-*-output.txt`, `issue-410/archive-wheel-*-output.txt`, and `issue-410/archive-bound-output.txt`.
- Ruff lint and all three import contracts passed. Remaining Ruff format proposals affect only unrelated baseline lines.
- The refreshed check of all open PR file matches found only #559 at `7c173f36992ff05805849c7093ae85206350296a` and #561 at `865bd2f6341a0d06891e89242d60472951e44d29` touching changed files; their `clients.py` hunks are disjoint from this fix. No commit, push, PR, or Watcher yet. The planner ran no tests.

## Decisions

- 2026-12-17 — Use the successful configuration and attach response of the exact marked connection as readiness; an outbound offer alone is not evidence of attach.
- 2026-12-17 — Keep handoff resolution bounded and clean up an orphan bootstrap only when unclaimed, so a refusal or disconnect does not strand the old session and a late result does not disrupt an active replacement.
- 2026-12-17 — Keep the fix disjoint from the #559/#561 configuration hunks and preserve #408 distinct-child behavior.

## Risks / unknowns

- Readiness, rejection, disconnect, death, timeout, and session claim can race. The terminal outcome must preserve any claimed/ready replacement and keep the old session from waiting indefinitely.
- The refreshed overlap result is limited to the checked #559/#561 revisions.
- The post-archive runs establish local coverage on Ubuntu WSL / CPython 3.13.5 only; they do not establish broader platform or interpreter coverage. Remote CI and reviews are still pending.

## Learnings

- The outbound adapter offer and replacement readiness are separate lifecycle events. Retain that distinction in the regression and validation evidence.

## Next steps

1. **Coordinator / PR-preparation owner:** Stage this archived plan update and publish the authorized PR. Use this archived path for subsequent plan updates.
2. **Coordinator / source PR Watcher owner:** After publication, attach the one authorized persistent source Watcher and track remote CI and reviews. Merge remains pending and requires separate authorization.
