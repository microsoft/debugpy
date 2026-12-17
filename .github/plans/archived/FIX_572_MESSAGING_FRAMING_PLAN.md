# Fix #572: Synchronize the malformed messaging framing test

**Status (2026-12-17): Ready for PR preparation.** Implementation, local validation, and scoped review are complete per the DebugpyFix handoff. Archival, publication, PR CI, source PR Watcher handoff, and protected merge are pending.

## Context

- Source: [microsoft/debugpy2 #572](https://github.com/microsoft/debugpy2/issues/572). PR: not yet published.
- Base: `9c24a3b6db786f6cff9253a9e51be86496ca0731` (#564 squash and remote `main`, per handoff).
- Goal: Eliminate the timing-dependent failure in the existing malformed-framing unit test by waiting for the channel to finish, without changing production behavior. The impact is more reliable CI, not a change to debugger users' runtime behavior.
- Authority: Human selection for the direct DebugpyFix lifecycle, with one justified PR and the source PR Watcher.

## Constraints & policies

- Only the existing malformed-framing case in `test_messaging.py` changes. No runtime, TCP, adapter, or startup changes.
- Retain the existing harness timeout and pending-request error and cause assertions. No tracing backend applies to this test.
- The caller owns archival and publication handoff. Use the source PR Watcher; protected merge remains coordinator-owned.

## Acceptance Contract

1. **Observable change**: When malformed framing delays parser completion, the test waits for channel completion rather than checking too early.
2. **Success criteria**:
   - [x] Use the public `channel.wait()` under the existing harness timeout; assert the channel closed and the disconnect callback ran before cleanup.
   - [x] Under the same controlled parser delay, the old test fails prematurely and the candidate passes after natural disconnect, before cleanup.
   - [x] All three parametrizations pass in repeated native runs without the diagnostic delay; the full messaging test file passes in the native runner and packaged tox environment.
3. **Regression guard**:
   - [x] Preserve the pending-request error and cause checks and the existing harness timeout.
4. **Scope boundary**: Existing test synchronization only; no runtime, TCP, adapter, startup, or tracing changes.

## Strategy

1. Compare the hosted failure and same-head pass; use a controlled parser-delay diagnostic to distinguish a premature assertion from missing local disconnect behavior.
2. Synchronize on the channel's public completion wait, then verify closure and callback delivery before cleanup while retaining the existing error checks.
3. Compare old and candidate behavior under the same diagnostic delay, verify without instrumentation, run the full messaging file in both environments, and record scoped review and hygiene results.
4. Hand off to the caller for archive and publication. Track PR CI and source Watcher separately from implementation completion.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Confirm issue scope and acceptance | Done | DebugpyFix | Existing malformed-framing test and no runtime changes recorded in the acceptance contract. |
| Reproduce and verify root cause | Done | DebugpyFix | Hosted evidence and controlled old-test failure retained; `RCA_GATE PASS`, `RCA_ADVERSARY SURVIVED`; hosted unknowns documented. |
| Implement focused fix | Done | DebugpyFix | Only `test_messaging.py` changes; public completion wait and pre-cleanup assertions added while preserving timeout and pending-request checks. |
| Verify behavior and regression coverage | Done | DebugpyFix | Matched delay probe, uninstrumented repetitions, and full native and packaged messaging tests pass as recorded below. |
| Review and quality checks | Done | DebugpyFix | Direct scoped review finds no blocker; Ruff lint, format, and diff whitespace checks pass. |
| Prepare, archive, and publish | Pending | Caller / source PR preparation owner | Archive this plan through the source closeout and publish the one entrusted PR. |
| Verify PR CI | Pending | PR lifecycle owner | Record required check outcomes for the published PR head. |
| Hand off source PR Watcher | Pending | Caller / source Watcher owner | Confirm the source Watcher is attached to the published PR. |
| Protected merge | Pending | Coordinator | Coordinator handles merge under the protected process once applicable requirements are met. |

## Investigation log

Results below were supplied by the DebugpyFix handoff; the planner did not rerun checks.

- [Failed hosted job](https://github.com/microsoft/debugpy2/actions/runs/50092910643/job/154443835803): wait failed; cleanup at +1.015 s; parser exited at +1.984 s before enqueue, with `JSONDecodeError` as cause. [Passing hosted job](https://github.com/microsoft/debugpy2/actions/runs/50092910643/job/154485574348) ran on the same head.
- Controlled diagnostic on Windows x64, CPython 3.12.10, with a 1.25 s parser delay: the old assertion failed at +1.125 s and actual disconnect followed at +1.390 s. Under the same diagnostic, the candidate passed with natural closure and callback at +1.359 s, before cleanup.
- Eight uninstrumented native repetitions passed all three parametrizations. Full `test_messaging.py` passed in the source-owned native runner and the packaged tox environment: **60 passed, 24 skipped in each**. No tracing backend was involved.
- Ruff lint, Ruff format, and diff whitespace checks passed. Direct scoped review found no blocker. Private evidence is retained under the session artifact key `issue-572`.

## Decisions

- **2026-12-17:** Use the public `channel.wait()` with the existing harness timeout. The controlled comparison supports a premature test assertion, not a runtime change.
- **2026-12-17:** Mark implementation ready for PR preparation based on the supplied validation and scoped review. Leave archival and publication to the caller and do not mark any PR lifecycle work complete.

## Risks / unknowns

- The cause of the hosted parser delay and whether the disconnect callback eventually ran in that job were not observed; the controlled local probe does not establish either fact.
- Local evidence does not establish PR CI results. Publication, CI, Watcher handoff, and protected merge remain pending.

## Learnings

- For an asynchronous channel shutdown test, wait on the channel's completion and assert callback delivery before cleanup so cleanup cannot substitute for the behavior under test.

## Next steps

1. **Caller / source PR preparation owner:** Archive this plan and publish the single entrusted PR. Exit: archived plan path and PR URL are recorded.
2. **PR lifecycle owner:** Reconcile required CI on the published head and confirm the source Watcher is attached. Exit: check outcomes and Watcher state are recorded.
3. **Coordinator:** Handle protected merge separately. Exit: protected merge disposition is recorded.
