# #563: Linux LLDB attach diagnostics

**Status:** Diagnostic implementation and local validation complete. Ready for PR preparation; latest-base checks, review, faithful Linux PR CI, and protected merge are pending.

## Context

- Source: [microsoft/debugpy2#563](https://github.com/microsoft/debugpy2/issues/563).
- Scope: diagnostic-only closeout under the approved handoff. Make failures in the Linux LLDB PID-attach breakpoint test easier to interpret by showing the owned child's state and how far the attach progressed.
- Non-goals: fix the underlying intermittent attach failure, change product behavior or test outcomes, or close #563. No PR is recorded at this checkpoint.

## Constraints & policies

- Keep test timeouts, assertions, and ownership of cleanup unchanged. Observe child termination without reaping, leaving teardown responsible for reaping.
- Keep the diagnostics in the existing native test scope. No tracing-backend changes are in scope; no separate monitoring/settrace parity result was supplied.
- Normal PR CI is the first faithful packaged Linux x64 CPython 3.14 LLDB run of the diagnostic patch. Windows checks and the WSL probe are not substitutes.
- The parent owns archival, Git, publication, monitoring, and the protected merge gate. Use a non-closing reference to #563.

## Acceptance Contract

1. **Observable change:** A failure log makes it possible to distinguish what was observed before teardown from what happened during cleanup.
2. **Success criteria:**
   - [x] The implemented patch reports the owned child's exit status or terminating signal before teardown without reaping.
   - [x] The implemented patch reports failed retained identity checks and the observed worker, admission, and receipt state together with the remaining budget.
   - [x] The implemented patch distinguishes worker cancellation from the cleanup budget cutoff.
   - [ ] Run the exact selector through normal packaged Linux x64 CPython 3.14 LLDB PR CI and record the result; if it fails, retain the diagnostic output.
3. **Regression guard:** Timeouts, assertions, and cleanup ownership remain unchanged in the supplied patch.
4. **Scope boundary:** Diagnostic test changes only; passing runs do not demonstrate a fix for #563.

## Strategy

1. Compare the historical failure stages and retain links to the failing and passing evidence.
2. Add observability to the existing test without changing test semantics or ownership. Record the local source, installed-wheel, and process-observation evidence, with their limits.
3. Hand off for PR preparation. Complete latest-base checks and review, use normal PR CI for the first faithful packaged Linux run, then proceed only through the protected merge gate.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Record historical evidence | Complete | Parent | Distinguish the two failure stages from the passing same-run rerun. |
| Implement test diagnostics | Complete | Parent | Record child termination, identity checks, attach progress, remaining budget, and cleanup outcome without changing timeouts, assertions, or cleanup ownership. |
| Record native local evidence | Complete, with limits | Parent | Preserve Windows source and installed-wheel results, hygiene checks, and the WSL observation and attach limitation. |
| Prepare and archive the PR plan | Ready | Parent | Complete latest-base checks and archive this plan through the normal preparation process; use a non-closing reference to #563. |
| Review the PR | Pending | Parent / reviewers | Complete review of the diagnostic-only diff. |
| Run faithful normal PR CI | Pending | PR CI / parent | Capture the exact selector result on packaged Linux x64 CPython 3.14 with LLDB and retain failure logs if applicable. |
| Protected merge | Pending | Parent / protected merge process | Satisfy required checks and review; leave #563 open. |

## Investigation log

Exact selector: `tests/debugpy/test_remote_exec_attach.py::test_attach_pid_linux_lldb_breakpoint[program-adapter]`.

| Evidence | Observed result |
| --- | --- |
| [CI failure before admission](https://github.com/microsoft/debugpy2/actions/runs/49986578181/job/154080127286) | The selector failed before admission. |
| [CI failure after admission and LLDB detach](https://github.com/microsoft/debugpy2/actions/runs/50015528301/job/154175601806) | The selector failed after admission and LLDB detach. |
| [Same-run rerun](https://github.com/microsoft/debugpy2/actions/runs/50015528301/job/154204719284) | The selector passed on rerun. |
| Later first attempts | 20 of 21 passed; this is not proof of a fix. |
| Windows x64 CPython 3.13.12, source | 84 passed; the Linux selector was skipped. |
| Windows x64 CPython 3.13.12, separately installed wheel | 84 passed; the Linux selector was skipped. |
| Hygiene | Ruff and `git diff --check` passed. |
| Linux WSL `waitid` probe | Confirmed observation of normal exit and signal termination without reaping. Sibling attach was denied with `EPERM` under `ptrace_scope=1`. |
| Packaged Linux x64 CPython 3.14 LLDB, normal PR CI | Pending; this is the first faithful run of the diagnostic patch. |

## Decisions

- **2026-12-17 — Keep the patch diagnostic-only.** The historical failures occurred at different stages, and the passing rerun and later pass count do not establish that the underlying failure is fixed. Keep #563 open.
- **2026-12-17 — Use normal PR CI for the first faithful Linux run.** Windows skips the selector, and WSL could exercise the child-status observation but not sibling attach.

## Risks / unknowns

- The cause of the intermittent attach failures remains unresolved. A passing normal PR run will not establish a fix or exercise the new failure output.
- Local results do not establish how the diagnostic patch behaves in the faithful packaged Linux LLDB scenario. Latest-base checks and review are still pending.

## Learnings

- Failures before admission and failures after admission and LLDB detach must be recorded separately; the same selector can fail at either stage.
- Non-reaping child-status observation can be verified separately from attach; the WSL result supports only that narrower claim.

## Next steps

1. **Parent:** Run latest-base checks and complete PR preparation and archival. Exit: the diagnostic-only PR is prepared with a non-closing reference to #563.
2. **Parent, reviewers, and PR CI:** Complete review and capture the faithful normal CI selector result. Exit: review and CI outcomes are recorded, with any failure output retained.
3. **Parent:** Continue through the protected merge process. Exit: required review and checks are satisfied and #563 remains open.

## Follow-up milestone — 2026-12-17: Adapter fixture lifetime

**Current state:** Ready for normal CI on existing [PR #580](https://github.com/microsoft/debugpy2/pull/580), not a verified native fix. The PR references [issue #563](https://github.com/microsoft/debugpy2/issues/563) without closing it; the issue remains open.

- **Diagnostic head `618e0f8`:** The exact Linux native LLDB adapter selector passed on x64 CPython 3.14.11 and failed on x64 3.12, 3.15, and 3.15t, and ARM64 3.13 and 3.14. All five owned processes exited 0 after ~10.2–10.4 s, before any worker result, admission, or receipt. About 5 s of attach budget remained before the owner cancelled the worker. Two earlier unchanged attach-path cases on `main` showed the same pre-admission DAP error. The cause of LLDB latency remains unknown.
- **Authorized test-only change:** Set `wait=True` for the adapter case and reuse the existing ready/release marker. The barrier uses only `os`, `sys`, `threading`, and `time`, and observes `sys.modules` without importing `debugpy`. Release follows breakpoint registration, `configurationDone`, a successful attach response, and the process event. The CLI case, deadlines, cleanup, and attach mechanism are unchanged (`DEBUGPY_USE_INJECTION=1`, LLDB-only `PATH`, and `linuxAttachPreferLldb`).
- **Local evidence and limits:** The isolated Windows run reported 84 passed and one Linux skip. With a real owned child, the exact target and runner, and a simulated request boundary, the original exited 0 before 11.5 s; the corrected fixture stayed alive and entered its loop only after release. A simulated 15 s failure did not release it. This does not prove behavior with real delayed or hung LLDB. Local Ubuntu WSL denied owned sibling `PTRACE_SEIZE` with `EPERM` under `ptrace_scope=1` and lacks LLDB and CPython 3.14.
- **Remaining same-PR gates:** Normal PR CI must record fresh packaged Linux results for the exact selector on all five former failure cells plus x64 3.14. The coordinator and reviewers must obtain fresh review of the exact PR head and confirm protected gates. No new PR or Watcher, no manual reruns, no merge, and no issue closure.
