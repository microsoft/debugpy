# Issue #409: Cover launcher wait-on-exit with a PTY

**Status: Ready for PR preparation.** No publication yet. CI results, independent approval, and merge are pending.

## Context

- Source: [microsoft/debugpy2#409](https://github.com/microsoft/debugpy2/issues/409). No PR in this handoff. The coordinator reported no issue comments or images; the linked issue has no attached artifacts.
- Goal: cover the existing launcher wait-on-exit behavior on POSIX. This is a coverage gap, not a reported product bug.
- The coordinator identified `tests/tests/test_launcher_debuggee.py` as the existing focused harness: it uses the real `debuggee.spawn` path and observes exit events. The existing `exit_prompt` case prequeues `x\n`, so it proves that the prompt appears but not that the launcher waits for input.
- Base: `e51979d5c9e9d2d1f3d130aab80ad9a7a8bca6c1`, reported by the coordinator as matching `origin/main` on fetch, observed in the planner session binding, and reverified as current by the coordinator at closeout.

## Constraints & policies

- Extend the existing focused launcher tests. No product behavior changes, and leave the Windows behavior tracked in [#423](https://github.com/microsoft/debugpy2/issues/423) untouched.
- Exercise the real launcher path, not a mocked terminal decision. Use bounded waits and clean up only owned processes and resources on success and failure.
- Existing Ubuntu and macOS CI and full-suite jobs select `tests/tests/`; no workflow edits were needed.
- The parent owns implementation, validation, archival, and publication under the parent task's permissions. The planner records the handoff only; it is not authorized to commit, push, publish, or archive.

## Acceptance Contract

1. **Observable change**: The tests distinguish printing the wait-on-exit prompt from actually waiting for input, and cover the non-TTY bypass.
2. **Success criteria**:
   - [x] Start the driver with an empty foreground PTY. Observe the flushed wait prompt in the existing regular-file output capture before a monotonic deadline. Confirm that the driver remains alive through a short bounded interval with no input. Then send Enter and verify termination within a bounded wait.
   - [x] Exercise the same launcher behavior with non-TTY stdin. Keep the pipe writer open and send no input until the driver terminates. Verify bounded termination without the wait prompt, so EOF cannot account for the result.
3. **Regression guard**:
   - [x] Existing launcher coverage still passes; the test-only diff does not alter Windows behavior.
   - [x] Terminal and pipe descriptors, output resources, and owned processes are cleaned up even if an assertion fails or a deadline expires. Failure-path cleanup was reviewed by inspection, not fault injection.
4. **Scope boundary**: POSIX launcher coverage in the existing test module. No runtime, tracing, or Windows behavior changes; no workflow edits if current jobs already select both cases.

## Strategy

1. Extend the existing real-spawn harness with the foreground PTY case and the non-TTY open-pipe control. Keep prompt observation, the no-input interval, and termination after Enter as distinct assertions.
2. Run focused native validation in Ubuntu WSL with Python 3.12.3, then run the containing module. Record actual results, the platform and interpreter, and any unverified combinations. These launcher cases do not target tracing callbacks; no tracing-backend results have been established.
3. Confirm existing CI/full-suite selection and hand the implementation and evidence back to the parent for any separately authorized closeout.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Foreground PTY coverage | Complete | Parent / implementer | The real launcher prompts, stays alive without input through the bounded check, and terminates after Enter. |
| Non-TTY open-pipe control | Complete | Parent / implementer | The real launcher exits within the deadline without a prompt or input while the writer remains open. |
| Native behavior verification | Complete | Parent / validator | The containing module passes in Ubuntu WSL2 on CPython 3.12.3 from source and an installed portable wheel; cleanup inspection and validation limits are recorded below. |
| CI selection | Complete | Parent / validator | Applicable CI and full-suite jobs select the new cases without workflow edits. |
| CI results, independent approval, and merge | Pending | Parent / PR lifecycle owners | Check CI results and obtain independent approval after publication. Merge remains a separate decision and action. |

## Investigation log

- 2026-12-14 — Recorded the coordinator's account of the prequeued-input case and CI directory selection. The planner did not run tests or checks.
- 2026-12-14 — Coordinator closeout: the foreground driver starts with an empty PTY, observes the flushed prompt within a monotonic 10-second deadline, stays alive for 0.25 seconds without input, then exits successfully within a bounded wait after Enter. The dedicated non-TTY subprocess sends no input and holds the pipe writer open until it exits successfully within a bounded wait, without a prompt, through the same real spawn/event path. Owned PTY descriptors close and any still-live driver is killed and reaped in `finally`; cleanup was reviewed by inspection, not fault-injected.
- 2026-12-14 — On Ubuntu WSL2 with CPython 3.12.3, the entire `tests/tests/test_launcher_debuggee.py` module passed from source with `PYTHONPATH` (10 passed) and from an installed portable wheel (10 passed). The coordinator built the wheel with `DEBUGPY_BUILD_PORTABLE=1 uv build --wheel`, used `uv pip install --no-deps` in an isolated tox `py312` environment, confirmed the package loaded from `site-packages` with no `PYTHONPATH`, and ran pytest via `python -Xfrozen_modules=off -m pytest`. Standard tox packaging could not build native extensions because WSL lacked a compiler and headers. The portable wheel exercises the applicable Python-only launcher path.
- 2026-12-14 — Ruff lint, Ruff format check, and diff check passed. The lightweight local Source ReviewService review returned zero findings; it did not run tests and does not stand in for the POSIX runs or independent approval.
- 2026-12-14 — The Ubuntu and macOS CI jobs and `full-tests.yml`, `full-tests-linux.yml`, and `full-tests-macos.yml` already select `tests/tests/`. No workflow wiring gap or edits. CI execution results are still pending.

## Decisions

- 2026-12-14 — Treat #409 as coverage-only. Use the existing real-spawn harness so the assertions cover actual launcher behavior without changing product code.
- 2026-12-14 — Observe the PTY prompt before sending input, and keep the non-TTY pipe writer open until termination. These checks distinguish prompt emission from blocking and distinguish non-TTY bypass from EOF.
- 2026-12-14 — Leave #423 untouched. Avoid workflow changes if existing job selection covers the added cases.
- 2026-12-14 — Mark ready for PR preparation based on the test-only diff, local source and portable-wheel passes, and confirmed suite selection. No publication yet; the parent owns archival and publication.

## Risks / unknowns

- Slow scheduling can delay prompt observation. The prompt deadline must be monotonic, and the short liveness interval starts only after the prompt is visible.
- No local macOS proof, native-extension build proof, or fault-injected cleanup run. Windows behavior is unchanged, and the launcher cases have no tracing-backend dependency. Ubuntu WSL2 results do not establish the full platform or Python matrix.

## Learnings

- Prequeued input can show that a prompt was displayed but cannot show that the process waited. An open pipe makes the non-TTY control independent of EOF. These are test-design observations, not new execution results.

## Next steps

1. **Parent / PR preparation owner:** Prepare the PR and archive this plan under the parent task's permissions. Done when the preparation handoff includes the recorded checks and their limits and the plan is archived by the parent.
2. **Parent / PR lifecycle owners:** After publication, obtain CI results and independent approval. Merge remains pending as a separate action.
