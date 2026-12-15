# Fix #519: Launcher exit status in the test harness

**Status:** Implementation and local validation complete; ready for PR preparation. PR CI, approval, and merge are pending.

## Context

- Source: [microsoft/debugpy2 #519](https://github.com/microsoft/debugpy2/issues/519). Authority: approved coordinator handoff for a test-harness fix, one PR, and plan archival by the parent.
- [Failing CI job](https://github.com/microsoft/debugpy2/actions/runs/49233205544/job/151461783717): packaged Windows Python 3.13.17 with observed `sys.monitoring` failed with `assert 15 == 0`. The harness-killed `runInTerminal` supervisor (PID 6872) returned `15`; launcher PID 7556 reported an independent exit code of `0` for debuggee PID 5544 before the DAP `terminated` event.
- Goal: stop the harness from treating its own cleanup status as a contradictory debuggee exit result. Do not change debugger runtime behavior or timeout policy.

## Constraints & policies

- Limit changes to the test harness and focused regression coverage. Keep the existing native status expectations and independent DAP checks.
- Use platform-specific raw kill status, not a normalized number that could also be an ordinary exit code. Keep the existing Windows access-violation exception narrow.
- This planner only records the handoff. The parent owns PR preparation, confirmation, archival, and any authorized publication.

## Acceptance Contract

1. **Observable change:** If the harness successfully kills and reaps the launcher with the raw platform kill status, the native/DAP cross-check no longer rejects the independently observed DAP debuggee exit code solely because of that cleanup status.
2. **Success criteria:**
   - [x] Windows: a DAP exit event arriving during kill or while waiting for `terminated` is retained; the regression scenario returns DAP exit code `0`.
   - [x] POSIX model: the raw signal status qualifies for the waiver; ordinary exit `247` does not.
   - [x] Cleanup failure propagates; an unreaped launcher remains registered with the watchdog.
3. **Regression guard:**
   - [x] A concrete native exit expectation still fails on mismatch; independent DAP checks and the existing access-violation exception remain intact.
4. **Scope boundary:** No debugger runtime or timeout changes; resolving the spontaneous CI stall is out of scope.

## Strategy

1. Establish that the two statuses have different producers using the CI event record and the deterministic `Session`/`Timeline` probe.
2. Restrict the harness waiver to successful kill and reap with the raw platform kill status, preserving every independent check and cleanup failure.
3. Validate with focused before/after regressions, the native exit harness suite and exact Django multiprocess launch, and source review. Record what was modeled versus exercised natively.

## Work items

| Work item | Status | Owner | Exit criterion |
| --- | --- | --- | --- |
| Reproduce and verify root cause | Done | Investigation | Verify separate status producers; actual probe fails on `e51979d5` and returns DAP `0` on candidate. RCA gate passed; RCA adversary survived. |
| Implement harness-only fix and regression coverage | Done | Implementer | Meet acceptance contract without changing runtime or timeouts; three positive regressions fail before the fix. |
| Verify behavior and hygiene | Done | Validation | Focused regressions and exact Django multiprocess launch pass on both selected Windows interpreters; Ruff and whitespace checks pass. |
| Complete source review | Done | Source reviewer | Resolve the Windows raw-status question with an owned native child. |
| Prepare one PR and archive the plan | Ready | Parent/controller | Complete the confirmed PR-preparation sequence, archive this plan, and retain the one PR reference. |
| Track PR checks and human decisions | Pending | Parent / authorized PR lifecycle owner | Record actual CI, approval, and merge outcomes separately; do not treat local validation as any of these. |

## Investigation log

Results below were supplied in the approved handoff; the planner did not rerun them.

| Evidence | Observed result | Private artifact (logical name) |
| --- | --- | --- |
| Packaged CI event sequence | Windows 3.13.17, observed `sys.monitoring`; native supervisor status `15`, separate DAP debuggee exit `0`. | `incident-519-events.txt` |
| Deterministic actual `Session`/`Timeline` probe | Fails on `e51979d5`; candidate returns DAP `0`. `RCA_GATE PASS`; `RCA_ADVERSARY SURVIVED`. | `repro-519-before.log`, `repro-519-after.log` |
| Baseline regressions | Three positive regression cases failed before the fix. | `regression-before-519/tests.json` |
| Native exit harness suite and exact Django multiprocess launch | 38 passed on Windows Python 3.13.14; 38 passed on Windows Python 3.14.6. Ruff and whitespace checks passed. | `after-519-313/tests.json`, `after-519-314/tests.json` |
| Source-review follow-up | Owned child under psutil 7.2.2 on Windows 3.13.14: timeout/kill/reap returned `wait=15`, `returncode=15`, and `SIGTERM=15`, resolving the Windows raw-status warning. | `windows-kill-review-519.log` |

## Decisions

- **2026-12-14 (handoff recorded):** Waive only the native/DAP cross-check for the successfully harness-killed and reaped launcher with raw platform kill status. The cleanup status and debuggee exit have different producers.
- **2026-12-14 (handoff recorded):** Propagate kill or reap failures and preserve watchdog ownership of unreaped launchers. A cleanup failure is not grounds to suppress validation.
- **2026-12-14 (handoff recorded):** Hand off at ready-for-PR preparation. Parent owns archival and publication; CI, approval, and merge remain separate milestones.

## Risks / unknowns

- The spontaneous CI stall did not reproduce locally. The deterministic probe exercises the mismatch, not the cause or frequency of the original stall.
- POSIX was modeled, not exercised natively in the supplied results. The local Windows interpreter versions differ from the packaged CI interpreter; the only explicitly observed tracing backend in the handoff is that of the failing CI job. Do not claim a broader platform or tracing matrix.

## Learnings

- Treat an OS exit status from harness-owned cleanup and the DAP `exited` event as observations of different processes. Keep process ownership, raw status, and successful reaping explicit when deciding whether they can be compared.

## Next steps

1. **Parent/controller:** Follow the confirmed PR-preparation sequence for the one entrusted PR. Exit when the plan is archived and the PR reference is recorded.
2. **Authorized PR lifecycle owner:** Track CI and approval through the source PR lifecycle. Exit when outcomes are recorded against the archived plan; merge requires separate authorization.
