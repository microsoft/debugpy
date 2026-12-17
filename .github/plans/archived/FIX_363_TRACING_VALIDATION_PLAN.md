# #363 — Tracing validation and focused regression coverage

**Status:** Focused test change ready for scoped PR handoff. P1 is pending; PR CI and merge are not complete. Performance validation (V1) remains in progress.

## Context

- Source: [microsoft/debugpy2#363](https://github.com/microsoft/debugpy2/issues/363). Scope: validate the existing tracing implementation and add only missing, disjoint regression coverage. No product behavior change.
- [PR #299](https://github.com/microsoft/debugpy2/pull/299) merged as `9c3174d9526fbdd847f30603a41f2fcb00fb1049`. Focused validation used `043ebcb0fa947b0853a122b99344a839d6708d67` plus the test diff. The exact #299 parent, `3ce3da20dc59c202a01c4fa905ff65e051d7cedb`, is the pre-change benchmark control.

## Constraints & policies

- The only changed file is `tests/debugpy/test_step.py`. No runtime, shared harness, or child-session files changed. Keep clear of [PR #559](https://github.com/microsoft/debugpy2/pull/559) (tracer/settrace and shared harness), [PR #561](https://github.com/microsoft/debugpy2/pull/561) (tracer/adapter and stop tests), and [issue #396](https://github.com/microsoft/debugpy2/issues/396) (child-session lifecycle).
- Use the native regression harness. Distinguish focused candidate results by interpreter, GIL mode and backend from historical #299 CI evidence. Historical CI does not validate the new assertion or replace a current full run.
- Publication is separate from this handoff and belongs to the authorized PR owner: at most one scoped test-only PR and one source Watcher. No merge, approval, Agent merge, or assessment is authorized here.

## Acceptance Contract

1. **Observable change:** No product behavior change. The extended DAP test checks that the debugger enters and exits an explicitly selected warmed target and displays its return value.
2. **Success criteria:**
   - [x] `test_step_in_with_target` calls `bar` before stepping, asserts absence of idle local tracing where supported, explicitly selects `bar`, and asserts the expected step-in and step-out landings.
   - [x] With `showReturnValue` enabled, the test asserts that the Variables return entry contains `2`.
   - [ ] Separately record the calibrated current, 1.8.22, and exact pre-change comparisons where comparable, with any incomplete or non-equivalent controls identified. This is not a gate for the scoped test PR handoff.
3. **Regression guard:** Preserve targeted stepping, warmed late line/function coverage, and monitoring pause-to-step behavior. All four focused backend/GIL cells passed without skips; the archived #299 suites are historical context, not a current replay of the broader guards.
4. **Scope boundary:** Validation and the disjoint test extension only. No product changes or changes to excluded paths.

## Strategy

1. Hand off the focused, validated test-only change and its evidence to the authorized PR owner. Initial scoped publication need not close #363 while performance evidence is outstanding.
2. Finish the full default calibrated comparison on Windows x64 CPython 3.12.12 against 1.8.22, then use comparable settings for the exact #299 parent where possible. Record missing or non-equivalent controls explicitly; do not publish benchmark claims yet.
3. The validation owner reports the measured summary and limitations on #363 separately from the focused test PR.

## Work items

| ID | Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| V1 | Calibrated comparison and controls | In progress | Validation owner | Record current vs. 1.8.22 and comparable pre-change evidence, or name missing/non-equivalent controls and their effect on conclusions. Report the measured summary and limits separately on #363. |
| T1 | Identify distinct warmed coverage gaps and confirm disjointness | Complete | Test owner | Document the missing assertions and confirm the changed file is disjoint from open PR file lists before candidate validation. |
| T2 | Extend focused DAP regression coverage | Complete | Test owner | Add warmed targeted step-in/out and return-display assertions in `tests/debugpy/test_step.py` only. |
| V2 | Verify native behavior by backend and GIL mode | Complete — four focused cells passed | Validation owner | Record direct candidate results per combination and distinguish them from historical #299 CI. |
| P1 | Scoped PR and Watcher handoff | Pending — ready for scoped PR handoff | Authorized PR owner | Take the validated test-only change into scoped PR preparation. Keep #363 open while performance evidence is outstanding; CI and merge are separate. |

## Investigation log

- The existing targeted-step test covered a cold `bar`; the extension covers a prior call, no idle local tracing where supported, explicit target selection, step-in/out landings, and the displayed return value. `tests/debugpy/test_step.py` was disjoint from all open PR file lists when rechecked before candidate validation.
- **Focused candidate:** native source harness at `043ebcb0fa947b0853a122b99344a839d6708d67` plus the single test diff. Windows x64 CPython 3.13.12, GIL enabled: monitoring and settrace, 2 passed, 0 skipped (`junit.xml`, SHA-256 `4fb37ff489a2b0bbc9855da855654dd1b6a6c515b44a2b8db91caf75081cb86f`). Windows x64 CPython 3.14.6, free-threaded with `PYTHON_GIL=0`: monitoring and settrace, 2 passed, 0 skipped (`test314t-focused.xml`).
- **Historical broad coverage:** [#299 Full Tests run 45361815752](https://github.com/microsoft/debugpy2/actions/runs/45361815752) ran at PR head `c04abbb06dd25252884ee0c62898827012e1c9c0`. Archived Core JUnit: Ubuntu 3.10 settrace, 641 passed / 100 skipped; Ubuntu 3.15t, 795 passed / 4 skipped, with both parameterized instruction-step backends passing; Windows 3.12, 796 passed / 5 skipped, with both parameterized backends passing for instruction-step and trace-exclusion reactivation. These are broad suites run with defaults plus explicit backend-parameterized cases in the same configurations, not independent full forced-backend runs or a current four-way replay.
- **Performance:** the full default calibrated comparison on Windows x64 CPython 3.12.12 against 1.8.22 is still running. The exact #299 parent run is queued behind it. No benchmark conclusions yet.

## Decisions

- 2026-12-17 — Preserve #299's merged implementation. Extend one existing DAP test in a disjoint file rather than duplicating coverage or editing product code.
- 2026-12-17 — Treat incomplete or non-equivalent controls as limitations, not passing evidence. Do not treat historical broad CI as validation of the current candidate.
- 2026-12-17 — The focused validation supports scoped PR handoff; it does not imply PR CI or merge completion. Report performance evidence separately on #363.

## Risks / unknowns

- The current benchmark result and pre-change control comparability are outstanding. No performance claim is supported yet.
- All four focused cells passed, but there is no current full four-way replay or PR CI result. Historical CI does not cover the new assertions.
- File disjointness reflects the pre-validation recheck, not a guarantee about future PR changes.

## Learnings

- A cold targeted-step test does not prove behavior after a prior call. Keep the warm-up and idle-tracing assertion distinct from the target stop, step-out landing, and return-display assertions.

## Next steps

1. **Authorized PR owner (P1):** Take the test-only candidate and its four focused results into scoped PR preparation. Do not close #363 as part of initial publication while performance evidence is outstanding.
2. **Validation owner (V1):** Collect the in-flight comparison and exact-parent control, document comparability and limitations, and report the measured evidence separately on #363.
