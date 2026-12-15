# Fix #423: `cls` in redirected Windows external consoles

## Context

- Issue: [microsoft/debugpy2#423](https://github.com/microsoft/debugpy2/issues/423).
- Goal: `cls` visibly clears a Windows external console during a redirected debug launch, without changing the stdout reported through DAP.
- Baseline: current main at `e51979d5c9e9d2d1f3d130aab80ad9a7a8bca6c1`.
- Status: ready for PR preparation and archival. Implementation, focused native validation, packaged validation, and local source review are complete. Archival, publication, CI/checks, independent GitHub approval, Watcher handoff, and merge are pending.
- Non-goals: #409 PTY wait-on-exit, tracing changes, other console types, and unrelated work.

## Constraints & policies

- Preserve the existing stdout capture and DAP forwarding pipeline. Limit display handling to redirected stdout for a Windows external-console launch where the display destination is an actual Win32 console.
- Do not change stderr, non-console sinks, integrated/internal consoles, or non-redirected launches. Keep the fix in the launcher rather than a tracing backend.
- Use the native DAP harness for the visible behavior and exercise the relevant selection against a packaged install before PR preparation. The reported evidence is from Windows x64, CPython 3.13.12; it is not a full monitoring/settrace matrix or Visual Studio UI validation.
- Publication scope: one PR for #423 against current `main`, one persistent source PR Watcher, no Agent merge or assessment, and no merge unless all protected gates are satisfied. The publication owner handles archival and the PR.

## Acceptance Contract

1. **Observable change**: With redirection enabled in a real Windows external console, `cls` clears the visible screen and returns the cursor to `(0,0)`.
2. **Success criteria**:
   - [x] In the separate uninstrumented replay of the original report, check the visible console while the debuggee waits at `input()`: `cls` exits 0, erases all marker cells, and returns the cursor to `(0,0)`. Redirected DAP stdout retains the before marker, newline, raw form feed, after marker, and newline, in order.
   - [x] In the repository's native DAP regression, sample the actual console before the debuggee exits to verify marker erasure and cursor position, and check redirected DAP stdout for its marker and raw form feed. This test does not rely on `input()` or the replay's before/after DAP markers.
3. **Regression guard**:
   - [x] With redirection off, native `cls` still clears the console and emits no DAP stdout for the scenario.
   - [x] A non-console tee pipe still receives literal form feed bytes. Narrow scope is unchanged: no new display handling applies to stderr or integrated/internal consoles.
4. **Scope boundary**: Interpret stdout form feed as a native clear only on the real Win32 external-console display path during redirected launch. PTY wait-on-exit (#409) is out of scope.

## Strategy

1. Retain the native before-fix replay and instrumented evidence that isolate the problem to the redirected launcher display tee.
2. Handle form feed in that display branch only; preserve the original bytes for DAP and ordinary non-console output. Keep the native DAP screen-buffer regression and the non-console pipe tee expectation in the existing test coverage.
3. Validate the focused native regression and the packaged installation, then complete source review. Record outcomes before handing the plan to the publication owner for archival and the gated PR workflow.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Reproduce and verify root cause | Done (reported) | Investigation owner | Native baseline distinguishes the two redirection modes; instrumented evidence isolates the display tee; independent gate and adversary results recorded. |
| Implement scoped display handling and add coverage | Done | Implementation owner | Launcher display handling is limited to the approved branch; native DAP regression and non-console pipe expectation are in place. |
| Run focused formal validation | Done | Validation owner | Record actual native regression results for redirected and non-redirected controls and the non-console tee guard, including the interpreter/platform and any uncovered behavior. |
| Validate packaged installation | Done | Validation owner | Record outcomes of the relevant selection against the packaged installation, not only the editable source layout. |
| Complete source review | Done | Source review owner | Source ReviewService reported no actionable findings; the subsequent test-only assertion correction was validated without changing product code. |
| Finalize the plan | Done | Planner | Record review and validation outcomes and mark the plan ready for archival. |
| Archive the plan | Pending | PR preparation owner | Archive this same plan through the authorized PR-preparation sequence before publication. |
| Publish and hand off | Pending | Publication owner | Push the reviewed change and archived plan, open exactly one PR against current `main`, and hand it to one persistent source PR Watcher. |
| Satisfy protected merge gates | Pending | Publication owner and independent GitHub reviewer | Required CI/checks pass and independent GitHub approval is recorded on the current PR head. Local source review does not satisfy this gate. |
| Merge | Pending | Authorized merge owner | Merge only after all protected gates are satisfied and with merge authorization. |

## Investigation log

Evidence supplied by the handoff; the planner did not rerun tests.

- **Baseline, native Windows DAP replay (CPython 3.13.12 x64):** With redirection off, stdout was a character device, native `cls` exited 0, erased 21 cells, and left the cursor at `(0,0)`; no DAP stdout was emitted. With redirection on, stdout was a pipe and `cls` still exited 0. DAP received the unchanged raw form feed and print markers, but the console marker remained and the cursor moved from `(10,6)` to `(0,7)`.
- **Instrumented baseline:** The launcher tee flushed byte `0c` to a true console (`GetConsoleMode` succeeded and returned mode `7`). The screen snapshot was captured before releasing `input()`, confirming that writing the byte to that console did not clear it. Independent RCA gate: PASS; adversary result: SURVIVED.
- **Failing-before focused native pytest:** `test_external_console_cls` on CPython 3.13.12: one failure for the redirected marker/cursor assertions and one passing non-redirected control.
- **After change, separate uninstrumented boundary replay (CPython 3.13.12 x64):** The exact reported `print`/`os.system('cls')`/`input()` sequence ran in a visible Win32 console. In both redirection modes `cls` exited 0, all marker cells cleared, and the cursor returned to `(0,0)`. DAP behavior was unchanged: before marker, newline, raw form feed, after marker, and newline with redirection; no captured stdout without redirection.
- **Final source validation (CPython 3.13.12, Windows):** `python -Xfrozen_modules=off -m pytest -q tests/debugpy/test_output.py tests/tests/test_launcher_debuggee.py` returned 38 passed, 7 skipped under existing platform limits, and no failures. The native harness samples the real console before the debuggee exits and checks the DAP stdout marker plus raw form feed in the redirected case; it is not the `input()` replay. The suite also covered the non-redirected console control and preservation of literal form feed bytes in a non-console tee pipe.
- **Packaged validation (CPython 3.13.12, Windows):** Built and installed the package and confirmed `debugpy` imported from `site-packages`. The selection `tests/debugpy/test_output.py -k 'external_console_cls or launcher_output_ownership_with_startup_capture'` returned 6 passed. `ruff check .` and `git diff --check` passed. The test files were already selected in applicable workflows; no new file was added and #409 wait-on-exit coverage was unchanged.
- **Local source review:** Source ReviewService completed review of the source candidate with no actionable findings and one informational observation about the display tee. After review, the pipe assertion was corrected to compare raw bytes with CRLF normalized. Both applicable cases and the focused suite were verified afterward; the product diff was unchanged.
- **Supplemental CPython 3.14.6 exploration:** Pytest reported 6 passes, but the source wrapper reported an input-integrity failure while a separate broader test run was writing transient files. This is neither a passing official receipt nor evidence of a runtime regression. The required proof on reported CPython 3.13.12 passed.

## Decisions

- **2026-12-14:** Treat literal stdout form feeds as clears on the narrowly scoped display path. In the captured byte stream a literal form feed is indistinguishable from the byte emitted by `cls`, so filter by destination and launch mode rather than by presumed producer.
- **2026-12-14:** Correct the launcher display tee, not pipe capture, DAP forwarding, or tracing. The redirected pipe and DAP path preserve the original byte; the failure is that forwarding it to the real console does not clear the display.

## Risks / unknowns

- Literal stdout form feeds intentionally clear the display in the scoped case; DAP still receives them unchanged.
- No tracing backend code changed. No tracing-wide matrix or Visual Studio UI validation is claimed.
- Local source review does not replace independent GitHub approval on the current PR head. Required PR CI/checks and approval remain pending.

## Learnings

- For this behavior, command success and DAP output are insufficient proof of a clear. Inspect actual screen cells and cursor state while the debuggee is paused before subsequent output.

## Next steps

1. **PR preparation owner:** Archive this plan under `.github/plans/archived/` through the authorized PR-preparation sequence. Exit when the archived plan accompanies the reviewed change.
2. **Publication owner:** Push and open the one authorized PR against current `main`, then hand it to one persistent source PR Watcher. Exit when both the PR and Watcher handoff are confirmed.
3. **Publication owner and independent GitHub reviewer:** Confirm required CI/checks and independent approval on the current PR head. The authorized merge owner must not merge before all protected gates are satisfied.
