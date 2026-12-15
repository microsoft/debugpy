# Conditional raised exception breakpoints (issue #323)

**Status:** Archived, validated, and ready for exact-branch publication. Implementation, existing-file DAP/protocol coverage, repository docs, focused native source-layout proof, full source SDK review, and final packaged-install validation are complete. No remote branch or PR yet; not published or ready to merge.

## Context

- **Source:** [microsoft/debugpy2#323](https://github.com/microsoft/debugpy2/issues/323). The handoff reports no issue comments, artifacts, or competing PR at the start.
- **Authority:** Verified direct App user authorization for the issue-bound nested DebugpyCode run. The session may archive, commit, push, publish the PR, and hand it off to one persistent source SDK Watcher. The coordinator retains merge authority; no App Agent merge.
- **Baseline:** The run started clean from live `main` at `3ffb64d71f150a35a0e92b38b09169bf49537d58` on branch `heejaechang-conditional-exception-breakpoints`, with Windows CPython `3.15.0b3` and `debugpy-eng` `0.2.71`.
- **Current integration base:** Live `main` remains at `0792b90c94ad51652b124594c543480709f7ae72`. The fast-forward added only `AGENTS.md` and did not overlap product changes. The final integrated candidate passed its packaged-install gate.
- **Goal and user impact:** A DAP client can restrict raised-exception stops with a Python condition, while existing exception breakpoint modes keep their behavior.

## Constraints & policies

- Work in the bound `microsoft/debugpy2` worktree only. No fix loop, shared-checkout changes, toolset changes, new test files, or workflow edits. Coverage is in existing exception test modules; documentation changes are limited to `README.md` and the directly related `LESSONS.md` entry.
- Keep real `sys.monitoring` and `sys.settrace` behavior in parity. Use the existing native regression harness; preserve the distinction between Python event observations and end-to-end DAP behavior.
- This checkpoint updates only the archived plan. Archival and final packaged-install validation are complete. Exact-branch publication and persistent source SDK Watcher setup remain with the entrusted owners. No App Agent merge and no merge by this session.

## Acceptance Contract

1. **Observable change:** `initialize` advertises `supportsExceptionFilterOptions`, and only the `raised` exception filter advertises `supportsCondition`. A raised condition is evaluated in the Python frame that executed the raise.
2. **Success criteria:**
   - [x] With `raised` selected through `filterOptions`, a false condition skips the stop and a true condition stops once in the raising frame; continuation reaches exit code `0`. Verified by native DAP fixtures on real monitoring and forced settrace.
   - [x] A syntactically invalid condition returns an unverified entry. Native DAP covers invalid replacement without a stale conditional stop or unconditional fallback. Per-entry protocol verification preserves request order and leaves unsupported options unverified.
   - [x] Focused protocol and internal predicate coverage supports OR semantics and unconditional `raised` for omitted or empty conditions. Empty-condition normalization has a focused protocol case. Conditions use actual raising-frame locals and globals with tracing suppressed. The existing reused-exception DAP variant checks `important` diagnostic output for two runtime `ZeroDivisionError` evaluations while still stopping only at the true raise. There is no separate standalone diagnostics test.
   - [x] Native DAP covers a new raise of an exception with existing history and direct generator injection at the matching leaf without a false delegation-frame stop. Actual callback frame and event traceback distinguish new raises from propagation and bare rethrows. Recursive propagation has supporting event evidence, not a separate DAP pass.
3. **Regression guard:**
   - [x] Focused checks include existing unconditional stops, precedence, and verification. Nonempty `exceptionOptions` still take precedence over `filters` and `filterOptions`.
   - Conditional state is replaced or cleared through the shared exception configuration lifecycle, and a separately selected unconditional `raised` is not gated by conditions. Native DAP evidence covers invalid replacement, not separate direct-reset or unconditional-plus-conditions variants. Both engines reuse the existing suppression, filtering, deduplication, stop, and cleanup paths.
4. **Scope boundary:** Conditions are supported only for `raised`. No new exception modes, test files, workflows, or merge work.

## Strategy

1. **DAP capability and configuration:** Keep broker and resident adapter capability reporting consistent. Accept only the approved `raised` filter option semantics, compile conditions with the existing breakpoint `Condition`, report errors per entry, and keep conditional state in the exception configuration lifecycle without changing precedence.
2. **Shared raise handling:** Use `ExceptionHandler` and the existing exception stop path shared by both tracing backends. Evaluate an applicable condition against the original raising frame's globals and locals under existing tracing suppression. Distinguish a new raise from propagation or bare rethrow; do not reject a new raise merely because an exception already has a traceback.
3. **Native proof and documentation:** Keep DAP coverage in `tests/debugpy/test_exception.py` and protocol regression coverage in `tests/tests/test_exception_breakpoints.py`. Use real monitoring and settrace, and retain the interpreter, platform, actual backends, results, and untested combinations. Use a debugger if the focused proof and supplied event evidence cannot distinguish the relevant behavior; confirm the behavior without investigative instrumentation. A failing-before run is not required for this feature. Document the supported scope in the README and the directly related runtime lesson in `LESSONS.md`.
4. **Review and handoff:** The full source SDK review, plan archival, and final packaged-install validation are complete. The entrusted publication owner verifies the commit, push, and PR from the exact authorized worktree and branch with the App assessment. After publication, hand off the PR URL, exact head, and readiness evidence through one persistent source SDK PR Watcher. Merge remains with the coordinator.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Materialize approved plan | Done | Planner | Issue-numbered plan records the approved scope, acceptance, and evidence limits. |
| Add raised condition configuration and behavior | Done | DebugpyCode implementer | `supportsExceptionFilterOptions` is advertised; condition capability is for `raised` only. Ordered verification, compilation with existing `Condition`, precedence, and the shared raise-frame and configuration lifecycles are implemented. |
| Add existing-file coverage and update docs | Done | DebugpyCode implementer | DAP/protocol coverage is in the existing modules, README and the directly related LESSONS entry are updated, and no new test file or workflow edit was made. |
| Capture focused native source-layout proof | Done | DebugpyCode | Retained the Windows CPython 3.15 monitoring and settrace results and the 3.10 settrace feature DAP results, with coverage limits below. |
| Complete full source SDK review | Done | DebugpyCode / source SDK review owner | Initial findings resolved; final non-stale four-reviewer review and synthesis have zero actionable or inline findings. |
| Archive plan | Done | Trusted PR-preparation host | The archived plan is the continuation record. The supplied Git and filesystem checks confirmed that this file exists and the original active path is absent. |
| Validate integrated packaged candidate | Done | Trusted PR-preparation validation owner | The non-editable Windows `py315` run passed all 171 cases from the same 11 selectors. The layout, backends, results, and scoped quality checks are recorded below. |
| Publish exact branch | Pending | Trusted publication owner | After the final gate, verify the commit, push, and PR for the authorized branch and intended base with the App assessment. |
| Start source Watcher and hand off | Pending | Source SDK PR Watcher owner | Exactly one persistent source Watcher tracks the PR; hand off the PR URL, exact head, and readiness evidence without App Agent merge or merging. |

## Investigation log

- **2026-12-03 — Supplied pre-implementation source inspection:** `src/debugpy/common/capabilities.py` is shared by broker and resident adapter. `src/debugpy/server/adapters/_breakpoints.py` returned ordered unverified `filterOptions` entries; nonempty `exceptionOptions` superseded filters. `DebugExecution` and `Tracer` configure state; `ExceptionHandler` owns the raise-event gate, engine convergence, deduplication, and exception-stop semantics. These were navigation leads, not prescribed edit locations.
- **2026-12-03 — Supplied read-only CPython 3.15.0b3 probe:** Both `sys.monitoring` `RAISE` and `sys.settrace` exception events appeared for the actual raise and propagating callers. Frame identity plus traceback distinguished them, even for recursive activations of the same code. Explicit `raise exc` with history emitted a new raise at `RAISE_VARARGS` despite a longer traceback. A bare reraise emitted monitoring `RERAISE` but no distinct settrace event. The handoff identifies the settrace callback tuple as the reliable event traceback source on earlier Python versions.
- **2026-12-03 — Native publication candidate, Windows CPython `3.15.0b3`:** 171 focused source-layout cases. Real monitoring and forced settrace DAP variants covered stop count, raising frame, continuation and exit, invalid replacement, a reused exception, and direct generator injection/delegation. The selection also included existing unconditional stops, precedence, verification, internal predicates, and tracing decisions. Private report: `issue-323/native-py315-publication-candidate/tests.json` (SHA-256 `5b352fc6610b30883e88e26d1d8d6af691a89195c8844b7fda76471fe4fc7d7c`).
- **2026-12-03 — Native publication candidate, Windows CPython `3.10.19`:** All four feature DAP variants passed on settrace in the source layout. Private report: `issue-323/native-py310-publication-candidate/tests.json` (SHA-256 `8ca4bd82d2bc68d3b02edc449ea69632fcb93545812f05d14af775be9339b6c8`).
- **2026-12-03 — Full source SDK review:** The initial empty-condition finding was fixed by normalizing empty conditions to unconditional `raised`, with a focused protocol case. The later finding for `generator.throw()` with existing traceback history was fixed after native event probes; native DAP covers the matching leaf versus a nonmatching delegate. The final four-reviewer review and synthesis were non-stale and reported zero actionable or inline findings. Private report: `issue-323/full-sdk-review-publication-candidate.json` (SHA-256 `3c6f1a903000607bbec6b238e6151250faaba66cd29f4481381f90ba86d527a9`).
- **2026-12-03 — Final packaged-install validation, Windows CPython `3.15.0b3`:** `tox run -e py315 --` used the same 11 focused test selectors as `issue-323/native-py315-publication-candidate/tests.json` (17 focused DAP and 154 related internal cases). The runner used an explicitly selected installed interpreter, a private tox workdir, and no `--develop`. Tox built `debugpy-2.tar.gz` and installed it non-editably from the sdist. The harness reported `debugpy.__file__` in the tox environment's `Lib\site-packages`; a separate isolated import confirmed that layout. The native DAP variant fixtures exercised real monitoring and forced settrace. Result: 171 passed, 0 failed (54.24 s pytest time). Private report: `issue-323/packaged-py315-results.json` (SHA-256 `8033ba78ec495dcca7706675759db0d7069a12d2eba679d5d14b6549b58e270b`).
- **2026-12-03 — Final quality checks:** Scoped Ruff formatting completed without changing product logic. Repository-wide `uvx ruff check .`: all checks passed. `PYTHONPATH=src lint-imports --no-cache`: 3 contracts kept, 0 broken. `git diff --check HEAD`: clean.
- **2026-12-03 — Review-side probe limit:** The optional review-side probe could not invoke pytest; the separately retained native and packaged runs are the test evidence.

## Decisions

| Date | Approved decision | Rationale |
| --- | --- | --- |
| 2026-12-03 | Enrich only `raised` and preserve unconditional modes and `exceptionOptions` precedence. | Add conditional stops without changing how existing exception requests behave. |
| 2026-12-03 | Compile with existing `Condition` support and evaluate in the shared raise path in the original Python frame. | Reuse existing exception-stop behavior and keep backend semantics consistent. |
| 2026-12-03 | Normalize omitted and empty conditions to unconditional `raised`; leave invalid conditions unverified. | Resolve the empty-condition finding without treating a malformed replacement as unconditional. |
| 2026-12-03 | Use the actual callback frame and event traceback to distinguish a new raise or direct injection from propagation and bare rethrow. | Native events and the leaf/delegate DAP regression distinguish real new raises even with existing exception history. |
| 2026-12-03 | Apply the packaged-install gate to the integrated candidate after archival, then publish only from the authorized branch and hand off to one source SDK Watcher. | Updated target guidance requires packaged proof beyond the earlier source-layout runs. The coordinator retains merge. |

## Risks / unknowns

- The final packaged run covers targeted cases on Windows CPython `3.15.0b3`. The earlier `3.10.19` settrace checks were source-layout only. The full OS, Python-version, and free-threaded matrix was not run locally; the GitHub CI matrix has not run.
- The recursion/provenance probe is supporting event evidence. No separate DAP pass was supplied for recursive propagation, direct reset, or unconditional-plus-conditions.
- No remote branch or PR yet. GitHub CI, GitHub review, the persistent Watcher, and merge are not complete; the completed source SDK review is separate from GitHub review.

## Learnings

- Use actual callback frame identity, event traceback, and raise kind together. Code identity alone does not distinguish recursive activations, and traceback history alone does not disqualify an explicit raise or direct generator injection.
- Keep provenance probes distinct from the native DAP stop/frame/exit evidence, and keep source-layout proof distinct from packaged-install validation.

## Next steps

1. **Trusted publication owner:** Commit, push, and open the PR from the exact authorized branch using the validated candidate. Exit when the authorized remote branch and PR head match the validated candidate and the intended base is verified.
2. **Source SDK PR Watcher owner:** Start one persistent Watcher for the verified PR. Exit with the Watcher active and the PR URL, exact head, and readiness evidence handed to the coordinator. Do not enable App Agent merge.
3. **Coordinator:** Own the separate merge decision after required GitHub CI and review. Neither is complete at this checkpoint.
