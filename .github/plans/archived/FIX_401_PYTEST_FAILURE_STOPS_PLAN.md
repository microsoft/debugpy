# Issue #401 — Opt-in pytest failure stops

**Status:** Scoped implementation and native acceptance complete; ready for PR preparation. Publication, CI, Watcher, and merge are not complete.

## Context

- Source: [microsoft/debugpy2#401](https://github.com/microsoft/debugpy2/issues/401). The caller reports no issue comments or attached artifacts.
- Authority: the user directly selected issue #401 for end-to-end DebugpyCode work, with confirmed scope in the caller handoff. Direct DebugpyCode entry, not fix-loop. Caller reports work is owned by branch `heejaechang-pytest-failure-stops`.
- Goal: let a user explicitly opt in to debugging a pytest failure at its original location while retaining pytest's normal reporting and exit behavior after continuing.
- Non-goals: pytest entry-point autoload or a runtime pytest dependency; global exception-filter changes; editor integration changes; shared runtime, harness, or CI edits.

## Constraints & policies

- Validate an isolated, packaged installation using the native DAP regression harness. Exercise both `sys.monitoring` and `sys.settrace`; record the actual interpreter, platform, backend selection, and any unsupported combinations. Retain direct failing and passing evidence and verify behavior without investigative instrumentation.
- The caller reports checking the exact protected hunks in #557, #558, #559, #561, #562, and #564. The post-mortem README insertion shares the README file but no hunk; no shared runtime, harness, or CI edits are needed. The regression is in an already-listed post-mortem test module.
- The original task authorizes one justified PR and one persistent source PR Watcher. No approval, merge, Agent merge, assessment, unrelated hosted refs, or unauthorized reruns. This plan-only operation does not implement, publish, archive, or start monitoring.

## Strategy

1. Package the opt-in pytest plugin and document explicit loading with `-p debugpy.pytest_plugin` in the README post-mortem section. Do not register autoload or require pytest when using debugpy normally.
2. In `pytest_exception_interact`, act only on failed reports and pass the saved exception to the existing `debugpy.trigger_exception_handler(as_uncaught=False)` path. Reuse shared post-mortem behavior without modifying the shared implementation.
3. Prove the acceptance contract in an isolated packaged pytest launch over DAP, using the existing post-mortem regression module and both tracing backends. Inspect runtime state if the focused proof cannot settle stop location or ordering.
4. Once evidence and scope checks are complete and a PR is justified, hand off to the trusted PR-preparation owner for archival and the one authorized PR. Then use the existing source PR Watcher owner for persistent monitoring; no merge authority is implied.

## Acceptance Contract

1. **Observable change:** With the packaged plugin explicitly enabled, a pytest failure triggers a debugpy post-mortem stop at the original failing user frame and line.
2. **Success criteria:**
   - [x] In a native packaged DAP launch, assert the original frame and line, expected scoped locals, and no earlier or later stops around the intended failure stop.
   - [x] Continue from the post-mortem stop; pytest reports the failure and exits with its normal failure code. A passing run retains its normal report and success code and does not stop.
   - [x] Run the focused scenarios under `sys.monitoring` and `sys.settrace` and retain the results for each backend.
3. **Regression guard:**
   - [x] Ordinary caught exceptions that do not produce a failed pytest report never reach the plugin hook and do not cause extra stops.
   - [x] The plugin is not autoloaded; ordinary debugpy usage does not acquire a pytest runtime dependency.
4. **Scope boundary:** No global exception-filter, editor, shared runtime, shared harness, or CI changes; preserve protected PR hunks.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Confirm scope and decision | Done (caller handoff) | DebugpyCode | Opt-in plugin contract, overlap boundaries, and publication limits recorded. |
| Deliver plugin, docs, and focused regression | Done (caller handoff) | DebugpyCode | Explicitly loadable packaged plugin and README usage; three native DAP cases in the existing `test_trigger_exception_handler.py` module; no known protected-hunk overlap. |
| Verify native behavior and record evidence | Done (caller evidence) | DebugpyCode | Packaged DAP acceptance passed on both backends, with environment and limits recorded below. |
| Prepare the authorized PR and hand off monitoring | Ready for PR preparation; not published or monitored | Trusted PR-preparation and source Watcher owners | Archive by the trusted host, open only the justified PR, then establish one persistent source Watcher. CI and merge are separate. |

## Investigation log

- 2026-12-17 — Caller supplied the scope decision and protected-hunk check. No commands, native test results, repro evidence, or debugger observations were supplied or run by the planner.
- 2026-12-17 — DebugpyCode confirmed the explicit plugin calls `debugpy.trigger_exception_handler(exc, as_uncaught=False)` from `pytest_exception_interact` for failed reports only. README usage and three native DAP cases were added in the existing module. No known shared hunk with protected PRs.
- 2026-12-17 — Caller-reported packaged validation on Windows, CPython 3.13.14, pytest 9.2.0: `uvx --python 3.13 tox --workdir <private>/tox -e py313 -- tests/debugpy/test_trigger_exception_handler.py -k pytest_failure_stop -q --timeout=90` built and installed the sdist; **3 passed**. Both `debugpy` and its plugin imported from tox site-packages. Distribution metadata had no `pytest11` entry point or pytest dependency.
- 2026-12-17 — From the same non-editable tox environment, `python -Xfrozen_modules=off -m pytest tests/debugpy/test_trigger_exception_handler.py -q --timeout=90` passed **15 cases with `DEBUGPY_USE_SETTRACE=1`** and **15 with it unset (`sys.monitoring`)**. Private session JUnit evidence: `dap-settrace.xml` and `dap-monitoring.xml`. Real DAP module launches verified the original frame and line, scoped local, no caught/xfail or default stop, and preserved pytest summaries and exit codes (`1` for failure, `0` for success).
- 2026-12-17 — Caller reports `uvx ruff check .` and `git diff --check` passed. Ruff format reported the same three untouched pre-existing locations in the existing test file; new lines were clean. Source lightweight review had no code findings and requested both packaged checks, now satisfied. No review was posted.

## Decisions

- 2026-12-17 — Opt in by explicitly loading the plugin; this keeps existing users unaffected and avoids autoload and a new runtime dependency.
- 2026-12-17 — Reuse the existing caught-exception post-mortem API for failed reports only; pytest retains ownership of reporting and exit behavior.
- 2026-12-17 — Use the existing post-mortem regression module and a non-overlapping README insertion; do not edit shared harness or CI.

## Risks / unknowns

- Native evidence covers Windows CPython 3.13.14 with pytest 9.2.0 only. No editor, other Python versions, or other operating-system matrix coverage is claimed. CI has not been run as part of this handoff.

## Learnings

- The packaged-layout and backend evidence, including its platform and Python limits, is recorded above.

## Next steps

1. **Trusted PR-preparation owner:** Archive the plan and publish the one justified PR under the original authority; exit when the archived path and PR are recorded.
2. **Source Watcher owner:** After publication, start one persistent source PR Watcher; exit when its ownership is recorded. Do not approve or merge the PR.
