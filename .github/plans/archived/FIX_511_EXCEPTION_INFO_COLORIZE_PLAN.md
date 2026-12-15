# Fix #511: Cold `_colorize` import in DAP `exceptionInfo`

**Status:** Ready for PR preparation. Implementation, focused regression evidence, paired measurements, and local source review are complete. Archival, publication, CI, independent approval, and merge are pending.

## Context

- Source: [microsoft/debugpy2#511](https://github.com/microsoft/debugpy2/issues/511).
- Goal: Avoid the cold `_colorize` import when formatting DAP `exceptionInfo` on the recognized CPython 3.15 path, and measure the impact on cold DAP request latency.
- Scope: `ExceptionInfo` traceback formatting and focused regression coverage. Chained causes (#388) are out of scope. The downstream target is one PR against `main`.

## Acceptance Contract

1. **Observable change:** The first `exceptionInfo` traceback on the supported CPython 3.15 path does not pull in `_colorize` when it was absent beforehand. The user sees the same plain-text traceback.
2. **Success criteria:**
   - [x] Observe `_colorize` in a fresh subprocess exercising actual `ExceptionInfo` formatting before using the stock stdlib comparison. The baseline loaded it; the candidate kept it unloaded on both 3.15 beta builds tested.
   - [x] Match stdlib text exactly in a separate fresh-process regression covering multiline/carets, stdin, repetition, override traceback, and signed/zero limits. The focused harness also exercises excluded callers and historical traceback locations.
   - [x] Measure paired baseline/candidate latency in the existing fresh-session DAP exceptions scenario on Windows x64 CPython 3.15.0b3 and 3.15.0b3t. The benchmark guards expected exception type and message, not exact traceback text. Report results and limits separately from the formatter diagnostic.
3. **Regression guard:**
   - [x] Keep stock formatting for other versions and unrecognized CPython 3.15 formatter variants. The implementation uses isolated formatter state without mutating shared formatter/module globals or debugger state; the 3.10 exact parity guard passes.
   - [x] Run focused selections from the four requested files in representative editable and packaged cells with monitoring and forced settrace. Record skips and pending cells without claiming a full matrix.
4. **Scope boundary:** Caller filtering, frame limits, and chained exception causes (#388) remain unchanged.

## Constraints & policies

- Preserve the Python 3.10+ runtime baseline and existing package import boundaries. Keep the formatter change shared rather than duplicating it by tracing backend.
- Use the repository's native harness for focused internal coverage and DAP behavior. Validate both tracing backends and representative install layouts; do not generalize Windows evidence to untested operating systems or versions.
- No PR assessment or Agent merge. Downstream archival and publication belong to the authorized source owners, followed by exactly one persistent source Watcher. Protected merge-gate evidence goes to the coordinator. Keep merge pending.

## Strategy

1. Add the approved gated CPython 3.15 shim: reuse the installed stdlib formatter in private globals with the stdlib no-color theme, preserving stdlib extraction, caret rendering, and collapse. Use stock formatting for unrecognized variants and other versions.
2. Obtain focused behavioral evidence: a fresh-process import guard and exact text parity, then the requested native test selection across representative editable/packaged and monitoring/settrace cells.
3. Compare paired cold DAP exception scenario results before and after the change on Windows x64 3.15.0b3 and 3.15.0b3t. Report the measurements and coverage limits without treating the original single diagnostics as a benchmark.
4. After validation, complete source review. The authorized PR-preparation owner archives the plan, then the source publication owner publishes the one PR against `main`. Hand monitoring to one persistent source Watcher and report protected merge-gate status to the coordinator.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Record approved strategy and pre-change evidence | Done | Planner | Pre-change diagnostics are distinct from candidate validation. |
| Implement gated formatting change | Done | Implementer | CPython 3.15-only cold `StackSummary` formatter isolation with stock fallback; filtering and limits unchanged. |
| Add and validate focused regression coverage | Done for reported cells | Implementer / native validation owner | Baseline failure, candidate import guard and exact parity, and four-file focused coverage recorded, including packaged 3.10 and 3.15t. |
| Measure cold DAP request latency | Done | Performance validation owner | Paired before/after DAP data, exception type/message guards, and coverage limits recorded for both Windows x64 beta builds. |
| Local source review | Done | Source review owner | Lone warning disproved by 3.10.19 stdlib evidence; no other actionable changes. This is not GitHub approval. |
| Archive and publish one PR against `main` | Pending | Authorized PR owners | Authorized owner archives the plan and source publication owner publishes the PR. |
| Monitor and report protected merge gates | Pending | Source Watcher owner / coordinator | Exactly one persistent source Watcher; required CI, independent approval, relevant QAbot status, and current-main evidence reported to the coordinator. |
| Merge | Pending | Coordinator | Await protected merge gates and the coordinator's decision. |

## Investigation log

- **Pre-change diagnostics:** Windows x64 CPython 3.15.0b2 and b3 first actual `ExceptionInfo` formatting changed `_colorize` from absent to present. Single diagnostics were 16.4 ms and 18.0 ms, respectively; these are not paired DAP request measurements. An isolated clone of the installed stdlib formatter with only the theme lookup redirected to the stdlib no-color theme matched prior text and left `_colorize` unloaded, without mutating shared state. Python 3.10 has no `_colorize`; Python 3.14 uses an eager startup path.
- **Fresh-process regression:** Baseline failed on CPython 3.15.0b3 and 3.15.0b3t by loading `_colorize`. The candidate passed on both and on 3.10, matching stdlib for multiline/carets, stdin, repetition, override traceback, and signed/zero limits.
- **Paired DAP benchmark:** Windows x64, stock `main` vs candidate, `python -m benchmarks.sessions --scenarios exceptions --samples 7 --warmups 0`. Seven measured fresh-process pairs per shape per interpreter, zero retries, all 56 samples successful. The scenario guards expected exception type and message; exact traceback parity comes from the separate fresh subprocess.

  | Interpreter | Cold request shape | Baseline median (ms) | Candidate median (ms) |
  | --- | --- | ---: | ---: |
  | CPython 3.15.0b3 | Uncaught | 38.150 | 9.163 |
  | CPython 3.15.0b3 | Raised, round zero | 30.173 | 4.698 |
  | CPython 3.15.0b3t | Uncaught | 38.869 | 10.133 |
  | CPython 3.15.0b3t | Raised, round zero | 36.236 | 5.492 |

- **Focused native harness:** Selections from `tests/debugpy/test_exception.py`, `tests/debugpy/test_trigger_exception_handler.py`, `tests/debugpy/test_source_paths.py`, and `tests/tests/test_tracer_stop_state.py` cover the exact formatting/import guard, signed limits, excluded caller, historical traceback locations, source identity, and stop-state. CPython 3.14.6 source/editable and CPython 3.15.0b3 packaged each ran with monitoring and forced settrace. Each of the four cells returned 9 passed, 1 symlink case skipped. The full source wrapper suite timed out. Focused source wrapper pytest passed, but the wrapper rejected its own input stability proof; the repository harness was independently run directly in a verified environment. Ruff lint and import contracts passed. Changed files had no additional formatter or Pyright diagnostics vs baseline.
- **Local source review:** The full lightweight source ReviewService review's lone warning alleged 3.10 did not collapse repeated frames. An explicit CPython 3.10.19 stdlib run and the passing exact guard disproved it. No other actionable review changes. This is not an independent GitHub approval.
- **Additional focused packaged runs (Windows x64):** The same six selected test nodes across the four files ran on CPython 3.10.19 with settrace only: 8 passed, 2 skipped (monitoring unavailable and symlink case). On CPython 3.15.0b3t, with `Py_GIL_DISABLED=1` and the installed package path verified, default monitoring and forced settrace each returned 9 passed, 1 symlink case skipped. The broad sequential tox run was stopped during 3.10; only focused results are claimed locally. No new code changes.

## Decisions

- 2026-12-14 — Use a version- and shape-gated stdlib formatter shim with private globals rather than reimplementing traceback rendering or mutating shared state. The supplied isolated proof matched text and avoided the import.
- 2026-12-14 — Keep #388 out of scope and leave stock formatting in place for other versions and unrecognized variants, preserving existing behavior outside the targeted path.
- 2026-12-14 — Use one source-managed PR and one persistent source Watcher; provide merge-gate evidence to the coordinator without enabling Agent merge or adding an assessment.
- 2026-12-14 — Record the ready-for-PR milestone on focused regression, measured latency, and local review evidence. Do not equate it with full-matrix coverage, independent approval, or merge readiness.

## Risks / unknowns

- Private stdlib internals can change across builds; unrecognized variants use stock formatting.
- The issue's 1.5–3 ms absolute latency target was not reproduced on this host. Local timing evidence is Windows x64 only, with no non-Windows or ARM timing and no full-version matrix.
- The completed Windows x64 cells are focused selections, not full runs of all four files. The symlink case was skipped in each reported cell; monitoring is unavailable on 3.10.

## Learnings

- The import-state and exact-text subprocess regression proves behavior separately from the request-latency benchmark, whose guard is exception type and message. Report both kinds of evidence and their limits.

## Next steps

1. **Authorized PR-preparation and publication owners:** Archive the plan and publish one PR against `main`. Exit when its archived path and PR are available; subsequent updates use the archived path.
2. **Source Watcher owner / coordinator:** Start exactly one persistent source Watcher after publication and report required CI, independent approval, relevant QAbot status, and current-main evidence. Keep merge pending for the coordinator.
