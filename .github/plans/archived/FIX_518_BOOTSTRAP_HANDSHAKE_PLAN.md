# Fix #518: Require a completed bootstrap handshake before publishing endpoints

**Status:** Implementation ready for PR preparation — focused source and packaged verification complete; local code review found no actionable issues. Trusted-host archival and candidate validation are next.

## Context

- Source: [microsoft/debugpy2#518](https://github.com/microsoft/debugpy2/issues/518).
- Goal: prevent the adapter from publishing endpoints and remaining alive when the debug server's one-shot bootstrap accept has already failed. A stale endpoints file can lead to a secondary attach timeout instead of surfacing the startup failure.
- Authority: approved DebugpyFix handoff. This plan records the supplied candidate and evidence; it does not authorize or record Git, publication, or merge actions.

## Constraints & policies

- Limit the change to the private adapter/server bootstrap exchange. Do not change #426 startup claims, adapter argument or child preparation, the ownership tracker, public APIs, or DAP.
- Reuse the common timeout, preserve adapter/server layering and Python 3.10+ runtime compatibility, and preserve behavior under both monitoring and settrace.
- Retain failing-before/passing-after evidence with the native focused and DAP harnesses. Run the relevant runtime selection against a packaged installation (without `--develop`) before PR preparation. The Windows source runs below do not establish packaged or full-matrix coverage.
- Keep raw logs, absolute private paths, and credentials out of the plan. Evidence references below are labels only.

## Acceptance Contract

1. **Observable change:** An expired bootstrap does not publish an endpoints file, and the adapter exits naturally with code 1 rather than remaining alive and leaving a secondary attach to time out.
2. **Success criteria:**
   - [x] Late bootstrap: no endpoint publication and natural adapter exit with code 1 in the Windows source replay, under both tracing configurations.
   - [x] Missing acknowledgement: the adapter must not publish the endpoints file. Retain the focused regression that failed before the fix.
   - [x] Expired accept: the one-shot listener is not left open. Retain the focused regression that failed before the fix.
   - [x] Packaged runtime selection: 16 passed, 0 failed on Windows CPython 3.12.12 with default monitoring. Pytest confirmed debugpy loaded from the packaged installation in `site-packages`.
3. **Regression guard:**
   - [x] Within-budget and normal control sessions still attach and execute code in the Windows source replay, under both tracing configurations.
4. **Scope boundary:** No changes to #426 startup claims, adapter argument or child preparation, the ownership tracker, public APIs, or DAP.

## Strategy

1. Establish the causal distinction between an expired accept and a successfully received bootstrap payload using native Windows evidence. The root-cause gate passed and the independent challenge did not overturn the result.
2. Apply the approved narrow candidate: `_create_endpoints_listener` uses the common timeout; the server closes the one-shot bootstrap listener before logging and acknowledges receipt of the JSON on the same socket. The adapter bounds the handshake, half-closes its write side, and requires acknowledgement before publishing the endpoints file.
3. Verify late failure, within-budget attach, and normal attach in the real CLI/adapter/DAP flow, and retain focused red/green regression evidence for missing acknowledgement and an expired listener left open. Distinguish source evidence, local review, lint, and packaged verification.
4. Once packaged validation is recorded and any actionable failures are resolved, hand the active plan to the original workflow controller for its authorized PR-preparation and archival sequence.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Establish and challenge root cause | Done | DebugpyFix investigation | Native evidence distinguishes listener lifetime from successful bootstrap; gate passes and challenge survives. |
| Implement the bounded bootstrap correction, document the timeout, and retain focused regressions | Done | Issue implementer | Candidate follows the approved scope; the README documents the timeout; failing-before evidence is retained for missing ACK and the expired listener left open. |
| Verify Windows source behavior and backend parity | Done | Native validation owner | Both tracing configurations cover late failure, within-budget attach, and normal attach; focused checks pass per backend. |
| Run local candidate review and hygiene checks | Done | Issue workflow | Source ReviewService reports no actionable findings; all three layering contracts and lint on changed files pass; format differences are limited to pre-existing unrelated formatting. |
| Verify packaged runtime behavior | Done | Issue workflow validation owner | Relevant non-editable selection completed: 16 passed, 0 failed. Packaged import and coverage limits are recorded. |
| Archive the plan and prepare the PR | Ready for trusted-host handoff | Original workflow controller / trusted host | Archive this plan first, then validate the candidate and proceed with the entrusted commit, push, and PR preparation. |

## Investigation log

| Evidence label | Supplied observation |
| --- | --- |
| `rca-518` | `RCA_GATE PASS`; `RCA_ADVERSARY SURVIVED`. Unscaled Windows challenge: with a configured timeout of 15 s, the observed wait was 10.01 s. With the listener still open after failed accept, the adapter published endpoints and stayed alive; closing the listener before connect led to exit code 1. |
| `baseline-518-monitoring`, `baseline-518-settrace` | Windows CPython 3.12.12, real CLI and adapter with real DAP under both tracing configurations. The baseline published endpoints and left an orphan after failed accept; secondary attach timed out. Normal attach succeeded. |
| `natural-exit-518-monitoring`, `natural-exit-518-settrace` | Candidate replay on Windows CPython 3.12.12 with the real CLI, adapter, and DAP under both configurations. Late bootstrap did not publish endpoints and the adapter exited naturally with code 1; within-budget and control sessions attached and executed code. |
| Focused native suite | Windows CPython 3.14.6 source run: 16 passed per backend. Failing-before regressions retained for missing ACK and for the expired listener left open. |
| Source ReviewService | Review completed against the candidate with no actionable findings and one informational confirmation of accept cleanup. This was not GitHub approval. |
| Local hygiene | Import-linter passed all three layering contracts. Ruff lint passed on all changed files. The format diff showed only pre-existing unrelated formatting differences. |
| `tox-518-monitoring.json` | `uvx tox run -e py312 --discover <CPython 3.12> --workdir <isolated workdir> -- <seven focused selectors>` ran without `--develop` on Windows CPython 3.12.12 with default monitoring: 16 passed, 0 failed. Pytest confirmed the packaged `site-packages` import. Coverage included the missing-ACK and expired-listener regressions, allocation and collision failures, occupied-port diagnostic, #476 readiness-check regression, and the exact reported conditional-breakpoint CLI node. |

## Decisions

- 2026-12-14 — Use the common timeout and close the one-shot listener before logging. A failed accept must not leave the bootstrap listener available while diagnostics run.
- 2026-12-14 — Require the server's acknowledgement before publishing endpoints. A successful socket connection alone does not establish that the server received the bootstrap JSON.
- 2026-12-14 — Keep scope within the private bootstrap exchange and retain both tracing configurations as regression guards.

## Risks / unknowns

- Packaged verification covered Windows CPython 3.12.12 with default monitoring only. Windows source verification covered both monitoring and settrace. POSIX daemon coverage was not run locally, and the original CI contention was not recreated.
- External CI, GitHub review, PR creation, and merge are not recorded as complete.
- The single observed Windows wait is evidence for the challenged case, not a general timing guarantee.

## Learnings

- Endpoint publication must reflect completed server receipt, not just successful connection to the listener.
- Treat natural process exit and endpoint-file absence as separate observable guards; both matter for ruling out the false-success path.

## Next steps

1. **Trusted host:** Archive this active plan before candidate validation, commit, push, or PR creation. Exit: the archived plan is the single continuation artifact.
2. **Original workflow controller / trusted host:** Validate the candidate, then proceed with the entrusted commit, push, and PR creation. Record actual outcomes separately; local review is not GitHub review, and merge is not part of this handoff.
