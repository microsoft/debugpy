# Issue #388: Explicit exception causes in DAP exceptionInfo

**Status:** Active — implementation and focused acceptance complete; ready for PR preparation. The implementation owner still needs to rebase and verify the candidate before publication.

## Context

- Source: [microsoft/debugpy2#388](https://github.com/microsoft/debugpy2/issues/388). Authority: issue and the coordinator's user-approved scoped assignment.
- Issue history, as supplied: both tracing backends can omit the historical `read_config` frame from the explicit `ValueError` cause of an uncaught wrapper. The debugger should report that cause without changing the stack available at the live exception stop.
- At materialization, the caller reported no attached plan or competing PR touching the exception test. The supplied baseline `e16225d8752f3ec1b6167d4c0bd7d28ef6c4c45c` contains [#524](https://github.com/microsoft/debugpy2/pull/524)'s `0ac38d7f22cd53ebdc0247091ca1775877b3a6b9`. At materialization the binding observed the worktree revision at `0ac38d7f22cd53ebdc0247091ca1775877b3a6b9`, distinct from the caller-reported base.

## Constraints & policies

- Scope is limited to shared DAP `exceptionInfo` details for explicit causes. Do not emit implicit context, change the outer wrapper or live DAP stack, undertake latency work, or change #511 or #526. Treat #526 as unrelated unless overlap emerges.
- Preserve parity between monitoring and settrace, the Python 3.10+ runtime baseline, and the project's import boundaries. Put DAP integration coverage in the native DAP harness and focused renderer/edge coverage in the internal tests.
- Preserve signed traceback limits and #524's cold `_colorize` behavior by reusing the existing renderer without changing its rendering policy. Use isolated native validation and distinguish editable from packaged runs.
- End-to-end publication is entrusted to the implementation workflow; this is a planning-only operation. Only the coordinator merges. Final plan archival belongs to the trusted PR-preparation owner, not the planner.

## Acceptance Contract

1. **Observable change:** DAP `exceptionInfo` shows nested explicit causes with each cause's type, message, and stack from its own historical traceback.
2. **Success criteria:**
   - [x] A real uncaught program launch under both monitoring and settrace reports the historical `ValueError` type, message, and `read_config` frame under the wrapper.
   - [x] Explicit-cause traversal is bounded for cycles and pathological depth; a cause with no saved traceback is handled without inventing frames; implicit context is not emitted.
3. **Regression guard:**
   - [x] Outer wrapper details and live DAP stack remain unchanged, including live callers when present. Continuation remains valid and the uncaught program exits nonzero (observed exit code 1).
   - [x] Cold-process traceback rendering matches the stdlib exactly for the covered cases, including cause rendering and signed limits; #524's cold `_colorize` behavior is preserved.
4. **Scope boundary:** No changes to live stack semantics, implicit exception context behavior outside the new details, or unrelated #511/#526 and latency work.

## Strategy

1. Establish focused native evidence for the reported gap with an uncaught program launch. Retain the observed failing and passing behavior; use debugger inspection if the focused scenario cannot distinguish historical from live traceback producers.
2. Enrich only the shared DAP details with explicit causes using each cause's saved traceback. The pre-change handoff identified `ExceptionInfo.__getstate__` in `src/debugpy/server/tracing/frames.py` as the shared serializer, `Thread.get_exception_info` as supplying optional live caller frames to the wrapper only, and `_format_exception_stack` as the renderer to reuse.
3. Run focused DAP and cold-process regression coverage using the native test harness. Cover both tracing backends and source and packaged layouts. Exercise the Python 3.15 cold path if available; otherwise record the coverage limit. Record actual interpreter, platform, backend, layout, and outcomes.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Establish failing DAP evidence | Complete | Implementer | Both backends reached the expected wrapper stop and failed specifically with `KeyError: innerException`. |
| Enrich shared exception details | Complete | Implementer | Explicit causes use saved traceback data, with bounded traversal; outer and live DAP stack behavior is preserved. README documents the behavior. |
| Add and prove regressions | Complete | Implementer | Both backends passed the real-launch DAP contract; cold rendering and cycle, depth, implicit-context, and no-traceback edge cases passed. |
| Verify installation layouts and version coverage | Complete (focused) | Implementer | Source and noneditable packaged CPython 3.14.6 passed 11 tests each; selected CPython 3.15.0b3 source tests passed 3. |
| Hand off for PR preparation | Ready | Implementation workflow | Focused proof and limits recorded. Rebase onto updated main and reverify the candidate before publication and owner archival. |
| Source PR review and approvals; full CI | Pending | PR workflow | Observe and record actual PR review, approval, and CI outcomes; direct source review is not PR approval. |
| Merge | Pending | Coordinator | Coordinator alone handles merge. |

## Investigation log

- **Baseline (caller-supplied native results):** Windows AMD64, CPython 3.14.6, source layout, base `e16225d8752f3ec1b6167d4c0bd7d28ef6c4c45c` plus regression test only. The uncaught monitoring and settrace cases both reached the expected wrapper live stop and failed specifically with `KeyError: innerException`. Owned cleanup verified. Artifact: `issue-388/native-baseline/tests.json`.
- **Implementation (caller-supplied):** Shared `ExceptionInfo` now traverses explicit causes only, uses the saved traceback and existing cold-safe renderer with unchanged signed limits, and emits no source or stack handles on inner details. It stops before a repeated exception and caps traversal at 64 for JSON encoding. Outer wrapper/source/prefix and live DAP stack are unchanged. README documents the behavior. No #526 overlap and no #511 latency work.
- **Candidate, source:** Windows AMD64, CPython 3.14.6, 11 passed. Two real uncaught launches verified wrapper type/message/live stack, valid continue and exit code 1, plus the historical `ValueError` and `read_config` frame. The existing raised-exception live-caller proof passed under both backends. Cycle, no traceback, implicit context, deep serialization, signed limits, and exact formatting checks passed. Artifacts: `issue-388/native-candidate/tests.json` and `issue-388/native-candidate/junit.xml`.
- **Candidate, packaged:** Isolated CPython 3.14.6, noneditable `uv install .`, import confirmed from `site-packages`; the same 11 passed. Artifact: `issue-388/packaged314.xml`.
- **Candidate, Python 3.15 cold path:** Windows AMD64, source CPython 3.15.0b3; both DAP cases plus isolated cold exact-stdlib formatting test passed (3 total). The cold test confirmed `_colorize` remained absent before and after serializing the wrapper and cause, and matched exact stdlib output including signed limits and repeated lines. Artifact: `issue-388/source315.xml`.
- **Focused quality checks:** Ruff format/lint and Git whitespace checks passed; all three import contracts were kept. Direct source review found no issues remaining. These results were supplied by the implementation owner; the planner did not rerun checks or inspect artifacts.

## Decisions

- 2026-12-14 (approved handoff): Add explicit causes only. Historical cause frames and live wrapper frames represent different execution state and must remain separate.
- 2026-12-14 (approved handoff): Reuse the current renderer to preserve signed-limit and cold behavior; guard cause traversal against cycles and pathological depth.

## Risks / unknowns

- Main advanced independently with #525. The supplied validation is for the pre-rebase candidate; verification after rebase is pending.
- Full CI, source PR review and approvals, and merge are pending. No full matrix or editor verification is claimed. Python 3.15 results cover only the selected source tests, not the packaged layout or a full 3.15 suite.
- No #526 overlap was found. If overlap emerges, relay it to the coordinator rather than expanding scope.

## Learnings

- The two-backend baseline isolated the missing `innerException` after a valid wrapper stop. The same launch coverage on the candidate established the historical cause and preserved the live stop and continuation separately.

## Next steps

1. Implementation owner: rebase onto updated main and verify the rebased candidate before publishing. Record post-rebase results separately from the evidence above.
2. Trusted PR-preparation owner: handle publication and active-plan archival under the existing authorization. Do not treat focused acceptance or direct source review as full CI or PR approval.
3. PR workflow and coordinator: record actual CI and review outcomes; leave merge to the coordinator alone.
