# Issue 411: Non-Latin path CI smoke coverage

## Context

- Source: [microsoft/debugpy2#411](https://github.com/microsoft/debugpy2/issues/411). The caller read the full issue and reported no comments or attached artifacts. The caller also reported that the worktree matched `main` at fetch time.
- Goal: demonstrate that the installed portable-wheel debugger can start, bind and hit a breakpoint, and shut down when both the checkout and installation are under real non-Latin paths.
- Status: **Ready for PR preparation**. Implementation, local validation, and local source review are complete (caller-reported). Hosted CI, independent approval, and merge are pending. No PR is recorded.
- Non-goals: pseudolocale coverage, changes to existing portable-wheel smoke cells, and a broader platform, Python-version, or tracing-backend expansion.

## Constraints & policies

- Extend the existing portable-wheel smoke job. Keep its baseline cells unchanged. Add representative Python 3.14 launch coverage on Linux, macOS, Windows x64, and Windows ARM64.
- In CI, use an actual `actions/checkout` into a nested directory with a non-Latin path component. Install the portable wheel in a separate, isolated venv with a non-Latin path component. Do not substitute an editable install or a source-tree debugger import.
- Reuse the native DAP Session and breakpoint harness. Record the platform, architecture, interpreter, and tracing backend actually exercised. The Python 3.14 smoke cells target the normal backend (`sys.monitoring`); do not claim forced `sys.settrace` coverage from these cells.
- Preserve ownership of spawned processes during cleanup. Verify the exit of the specific session-owned processes rather than inferring it from a process count or terminating processes by name.
- The parent owns any later publication: one PR against `main` and the same persistent source PR Watcher. A protected merge, if required, is a separate coordinator readiness handoff. This plan-writing request authorizes no Git or publication work.

## Acceptance Contract

1. **Observable change**: Portable-wheel CI exercises a real non-Latin checkout and debugger installation and proves a complete `internalConsole` launch session on all four selected hosts.
2. **Success criteria**:
   - [ ] Each new cell uses its nested non-Latin checkout and the interpreter from its isolated non-Latin wheel venv. Runtime evidence confirms the exact debugger and adapter locations are from the installed wheel and the debuggee cwd and source path are the intended ones in the checkout.
   - [ ] The DAP session starts, binds a breakpoint to the intended source and line, stops there, and completes with the expected debuggee exit and session termination. Lifecycle evidence shows the owned debugger processes have exited.
   - [x] The same smoke scenario passes locally on Windows with the portable wheel installed in a non-Latin venv and a real non-Latin clone. Hosted CI evidence is tracked separately below.
3. **Regression guard**:
   - [x] All three existing portable-wheel smoke cells and the baseline Linux PID-attach sysctl behavior are preserved in the implementation. Hosted execution remains pending.
4. **Scope boundary**: No pseudolocale checks or additional host/version cells beyond the approved matrix.

## Strategy

1. Add the four bounded cells and provision the actual checkout and wheel installation paths. Keep the existing matrix entries intact.
2. Exercise an `internalConsole` launch through the existing DAP and breakpoint harness. Preserve direct path, breakpoint, exit, and owned-process cleanup evidence so a source-tree fallback or a leaked process cannot count as success.
3. Run the focused Windows proof with the portable wheel and retain actual results. If the scenario cannot distinguish a path or process-lifecycle failure, inspect runtime state to resolve it and rerun the focused proof without investigative instrumentation. Use CI for the remaining host evidence.
4. Once ready, hand off to the parent for the existing PR-preparation and archival sequence; carry outstanding CI checks into the single source Watcher workflow.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Extend portable-wheel smoke CI | Complete | Implementation owner | Four Python 3.14 cells (Linux x64, macOS ARM64, Windows x64, Windows ARM64) use real non-Latin roots; baseline cells and the Linux PID-attach sysctl behavior are unchanged. |
| Add DAP smoke evidence | Complete | Implementation owner | Native scenario proves installed debugger and adapter paths, checkout cwd/source, breakpoint bind/hit, exit, and owned-process cleanup. |
| Verify the packaged scenario locally | Complete | Implementation owner | Windows x64 Python 3.14.6 proof is recorded below, including both tracing backends. |
| Run local source review | Complete | Implementation owner | ReviewService lightweight review returned zero actionable findings; this is not GitHub approval. |
| Hand off for PR preparation | Ready | Parent / PR-preparation owner | Local evidence and remaining limits are recorded; the parent owns archival and PR preparation. |
| Verify the CI host matrix | Pending | Parent / source Watcher | Actual outcomes for all four added cells are recorded; unresolved failures or unavailable coverage remain visible. |
| Obtain independent approval | Pending | Independent reviewer | Required GitHub approval is recorded separately from local source review. |
| Merge | Pending | Parent / coordinator | Hosted checks and independent approval are confirmed; protected merge follows the coordinator readiness handoff if required. |

## Investigation log

- 2026-12-14 — Caller supplied the issue snapshot, reported no comments or issue artifacts, and provided the approved implementation decision.
- 2026-12-14 — Caller reported all four new cells implemented with no locale, runtime, or tracing-backend changes. The DAP test checks the exact non-ASCII checkout and venv names, the wheel import from `site-packages`, the loaded module in the debuggee, the script path and cwd, and the target directory of the actual stdio adapter executable. It verifies and hits the breakpoint, observes zero DAP exit and adapter status, and verifies that the debuggee is not running after harness cleanup.
- 2026-12-14 — Windows x64, Python 3.14.6: real clone under a Japanese name and portable wheel installed in a Korean-named venv. Exact smoke selector: **1 passed** (JUnit). Related breakpoint scenarios: **9 passed** with monitoring and **9 passed** with forced settrace using `python -I -Xfrozen_modules=off -m pytest -q <checkout>/tests/debugpy/test_breakpoints.py -k 'non_latin_install_paths or path_with_unicode or path_with_ampersand'`.
- 2026-12-14 — Ruff check and touched-range format passed; pre-existing formatting differences outside the touched range were left alone. YAML matrix and Bash syntax were verified. Source ReviewService lightweight review completed with zero actionable findings (private `issue-411-review.json`); no independent GitHub approval is recorded.

## Decisions

- 2026-12-14 — Extend the existing portable-wheel smoke job and retain its baseline matrix. The added cells provide bounded cross-host filename coverage without broadening the existing matrix beyond the approved selection.
- 2026-12-14 — Require real checkout and installation paths and prove them from the running session. An environment label or a passing import alone would not demonstrate that the debugger used those paths.
- 2026-12-14 — Verify locally on Windows and rely on CI for the remaining host coverage. Keep future PR preparation and monitoring with the parent.

## Risks / unknowns

- A passing launch is insufficient if a child resolves debugpy from the source tree or runs outside the intended checkout.
- A DAP termination event alone does not establish that the specific owned processes exited.
- All four hosted CI results remain pending. The local Windows x64 proof does not establish a hosted result.

## Learnings

- No findings yet. Record platform-specific path or shutdown behavior only after it is observed.

## Next steps

1. **Parent / PR-preparation owner**: use this active path for the source archival and single-PR preparation sequence against `main`. Exit when preparation is complete and the PR is handed to the persistent source Watcher.
2. **Parent / source Watcher**: record outcomes for all four hosted cells and track independent approval separately from local review.
3. **Parent / coordinator**: leave merge pending until the required checks and approval are confirmed and the protected-merge readiness handoff is complete, if required.
