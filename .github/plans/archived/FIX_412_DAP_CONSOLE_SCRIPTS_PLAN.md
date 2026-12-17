# DAP console script launch — issue #412

**Status:** Implementation ready for PR archival — publication and Watcher handoff pending.

## Context

- Source: [microsoft/debugpy2#412](https://github.com/microsoft/debugpy2/issues/412). The handoff reports no comments or attached artifacts.
- The assigned worktree owns implementation, one PR publication, and handoff to the source PR Watcher.
- Starting branch: `heejaechang-resolve-dap-console-scripts`. The bound checkout was at `043ebcb0fa947b0853a122b99344a839d6708d67`, reported by the caller as equal to remote `main`.
- Goal: launch an installed console script by name from DAP without treating that name as a module or requiring an executable wrapper on `PATH`.
- Non-goals: uv-tool autoinjection, generic termination changes, locale or error-formatting changes, launcher/terminal/disconnect redesign, separate issue filing, merge, or release.

## Constraints & policies

- Preserve the adapter/launcher/server import boundaries and Python 3.10+ runtime compatibility. Use focused native DAP scenarios for observable session behavior and focused internal tests where appropriate.
- Run validation only in the owned Ubuntu WSL environment, using a private venv. Do not use shared Podman or execute the Windows launcher: the handoff identifies a termination-capable `OpenProcess` call that uses a bare PID without verified ownership. This is a validation constraint, not scope for a termination fix.
- Exercise the packaged installation with monitoring and settrace. Record interpreter, platform, installation layout, backend, actual results, and remaining coverage limits. Keep raw evidence in the bound session's private `files` directory, not in the repository.

## Acceptance Contract

1. **Observable change:** An explicit DAP `consoleScript` string launches the exactly named installed entry point in the selected Python interpreter, in both debug and `noDebug` sessions.
2. **Success criteria:**
   - [x] Exact `console_scripts` metadata resolution runs in the selected child after normal interpreter startup, with launch cwd, environment, and Python flags in effect. The fixture uses a private venv distinct from the adapter interpreter and a module name different from the script name.
   - [x] Only the unique match is loaded and called. Fixture stdout confirms exact `argv`, including the requested script name and flag-looking, empty, whitespace-containing, and quote-containing arguments. The callable's exit status (`7`) is propagated.
   - [x] Debug launch forwards the script name as data via a private CLI marker in launcher argv, ahead of the unchanged user arguments; the adapter retains the name on the request rather than the terminal shell command. The DAP process event reports the script name, and a breakpoint at module import (line 2) confirms tracing is active before the entry point is loaded.
   - [x] Integrated-terminal `noDebug` uses the same invocation helper directly, without debugger startup, with matching argument and exit behavior.
   - [x] Missing and ambiguous matches produce distinct errors (both exit `1`) without importing unrelated or ambiguous targets. Launch validation rejects `consoleScript` conflicts with each of `program`, `module`, and `code`, as well as missing or empty targets.
3. **Regression guard:**
   - [x] Nine existing `program`, `module`, and `code` launch controls pass across three consoles; launcher, terminal, and disconnect lifecycle redesign remains out of scope.
   - [x] Focused packaged tests pass with monitoring and settrace in the approved environment; coverage limits are recorded below.
4. **Scope boundary:** Only the explicit DAP launch target and its execution, documentation, and coverage are in scope. No implicit target inference or lifecycle redesign.

## Strategy

1. Deliver the explicit launch target, sharing metadata lookup and invocation between debug and `noDebug` in the selected child. Keep the debug transport private and leave existing lifecycle ownership in place.
2. Document the launch property, its exclusivity, and the requirement that the selected interpreter has a unique installed match.
3. Use focused native tests with real package metadata to prove the acceptance contract, including the packaged monitoring and settrace runs. Record direct evidence and limits before PR preparation.
4. When ready, hand the active plan to the trusted PR-preparation owner for archival before publication. Publish the scoped PR once, then hand that PR to the source PR Watcher; use the archived plan for subsequent updates.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Implement DAP target and child execution | Complete | Implementer | Debug and `noDebug` launch the same unique entry point with the expected arguments, exit status, and failure behavior; existing launch targets stay intact. |
| Add focused native coverage and documentation | Complete | Implementer | The acceptance scenarios are covered using installed metadata and a differently named module; the new launch option and its constraints are documented. |
| Verify behavior and capture evidence | Complete | Validation owner | Owned WSL private-venv runs record actual DAP behavior and packaged results for both tracing backends, plus any untested combinations. |
| Archive plan and publish | Pending | Trusted PR-preparation/publication owner | The ready plan is archived before the single authorized issue-linked PR publication. Record the archived path and PR identity. |
| Hand off to source PR Watcher | Pending | Lifecycle owner | The published PR is handed to the source Watcher. No merge or release action is taken. |

## Investigation log

- 2026-12-16: Materialized the approved handoff. No commands, tests, or debugger runs were performed to establish feature behavior. No failing-before result is asserted.
- 2026-12-16: Final native DAP runs used owned WSL2 Ubuntu 24.04, CPython 3.12.3, and a portable wheel verified to import from `site-packages`. Native attach binaries were not needed for these paths. Ran `python -Xfrozen_modules=off -m pytest -q -x --tb=short -o timeout=35 --debugpy-log-passed` on `tests/debugpy/test_run.py` selectors `test_console_script_launch`, `test_console_script_resolution_error`, `test_console_script_launch_validation`, and `test_run`, with `-k 'console_script or launch'`. Monitoring (`DEBUGPY_USE_SETTRACE=0`): 18 passed in 20.21s. Settrace (`=1`): 18 passed in 20.87s. Each run covered nine new cases and nine existing launch controls. Private evidence: `accept-monitoring.xml`, `accept-settrace.xml`, and corresponding `.log` files.
- `ruff check .`, all three import contracts, and `git diff --check` passed. Scoped Pyright comparison against the exact base archive found no new diagnostics (153 existing errors vs. 155 baseline; one warning each). This is not a clean global Pyright result.
- Initial red runs were corrected harness errors: a missing `DebugConfig` property and rejected-launch teardown waiting for a debuggee that was never started. No known product failure was observed.
- Local review disposition (`issue-412-local-review.json`, private): one unverified `argv` finding was disproved. `start_debugging(options.target)` sets `sys.argv[0]` before `run()`; both DAP backend runs confirmed exact arguments and tracing during entry-point import.

## Decisions

- 2026-12-16: Resolve by exact installed metadata in the selected child, not from the adapter or an executable found on `PATH`, so lookup reflects the launch environment.
- 2026-12-16: Share invocation between debug and `noDebug` while retaining the existing launch lifecycle. Debug must trace before importing the entry point; `noDebug` must not start debugging.
- 2026-12-16: Use owned Ubuntu WSL validation only; keep the Windows launcher and shared Podman out of execution scope.

## Risks / unknowns

- Native Windows and editor-extension tests were not run locally. The portable wheel runs do not cover native attach or establish broader platform/interpreter compatibility.
- New-PR CI and review have not run.

## Learnings

- None recorded yet. Capture evidence-backed compatibility or packaging findings with their validation limits.

## Next steps

1. **Trusted PR owner:** Archive this plan before publishing the issue-linked PR once; record the archived path and PR identity.
2. **Lifecycle owner:** Hand the published PR to the source Watcher for CI and review. Use the archived plan for subsequent updates; do not merge.
