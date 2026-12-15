# Open Issue Status

## Refresh: 2026-12-04

The upstream inventory is the 2026-12-04 19:47 UTC snapshot of the public [microsoft/debugpy issues](https://github.com/microsoft/debugpy/issues) reconciled with the [June 2026 audit](#june-2026-audit-snapshot). Dispositions incorporate [later debugpy2 runs](#additional-verification-2026-12-08) without taking a new inventory. The June text is kept as recorded apart from clickable links and status notes.

| Status | Meaning |
|---|---|
| ✅ Done | Verified in debugpy2 for the stated scope. Runtime checks, CI runs, and source or documentation checks are labeled separately. |
| ➖ Not applicable | Doesn't apply to debugpy2; the note says why. |
| ⬜ Not done yet | A confirmed debugpy2 defect, capability gap or coverage gap with a debugpy2 tracking issue. |
| ❔ Unverified | No verdict for the reported behavior. The note identifies partial evidence, a blocker or a scenario that wasn't run. |

A run or a filed issue can be ✅ while the fix it calls for is still ⬜.
If debugpy2 fails before the reported symptom, the row links the confirmed failure and says which behavior still needs a test.

| Evidence | Meaning |
|---|---|
| Runtime-verified | A real debugpy2 run, including CI execution for CI reports. It can verify a fix, reproduce a failure, or cover only the stated part of a report. |
| Source-backed | Checked in current debugpy2 source or docs; not run. |
| Inventory-only | Upstream state checked; the disposition comes from the June record or isn't triaged yet; not run. |
| Blocked | A required environment was unavailable, or a run did not reach the reported behavior. The note says which condition is missing. |

References: `gh-N` links to a microsoft/debugpy issue, `debugpy#N` to a microsoft/debugpy pull request, and `#N` to a debugpy2 issue or pull request.

**Tracking:** Every **Not done yet** report has a debugpy2 issue beside it or in its group status note. **Unverified** reports are tracked upstream; any related debugpy2 link is not a verdict on the original behavior.

### Progress

225 distinct reports, each counted once: the 164 the June audit named, 17 opened since (6 still open, 11 closed), and 44 older reports June didn't name (42 open, 2 closed since June). Together they include every issue open upstream at the snapshot (207).

| Reports | ✅ Done | ➖ Not applicable | ⬜ Not done yet | ❔ Unverified | Total |
|---|---:|---:|---:|---:|---:|
| In the June audit | 66 | 57 | 38 | 3 | 164 |
| Opened after June | 12 | 1 | 3 | 1 | 17 |
| Older, not in the June audit | 23 | 6 | 14 | 1 | 44 |
| **All reports** | **101** | **64** | **55** | **5** | **225** |

The same reports by upstream state at the snapshot:

| Upstream state | ✅ Done | ➖ Not applicable | ⬜ Not done yet | ❔ Unverified | Total |
|---|---:|---:|---:|---:|---:|
| Open | 88 | 61 | 53 | 5 | 207 |
| Closed | 13 | 3 | 2 | 0 | 18 |

Of the 101 Done dispositions, 96 are backed by runtime or CI evidence for the stated scope and five by source or documentation checks. The 55 inventory-only Not applicable dispositions are unchanged from June. A partial run is not a verdict on the original report.

### What's left

| Report group | ⬜ Confirmed gaps | ❔ Unverified | Tracking and missing conditions |
|---|---:|---:|---|
| June §§1–4 | 6 | 0 | [Product fixes](#1-product-code-fixes-debugpy2-source-changed), [subprocess and legacy attach](#3-already-correct-by-design--new-regression-test-added), and [existing coverage](#4-already-correct--covered-by-existing-tests--architecture). |
| June §6 needs-repro | 1 | 3 | [Per-report results](#6-not-actionable-client-side--environment--needs-repro), including the Streamlit auto-attach gap. |
| June §7 feature requests | 28 | 0 | [Per-report evidence and tracking](#7-feature-deferred-genuine-new-feature-asks). |
| June §8 infrastructure | 3 | 0 | [CI and regression coverage](#8-infra-deferred). |
| Older reports June didn't name | 14 | 1 | [Per-report results](#older-reports-the-june-audit-didnt-name). |
| Reports opened after June | 3 | 1 | [Per-report results](#reports-opened-after-june); WSL2 networking remains. |
| **Total** | **55** | **5** | |

Five reports still have no verdict: [gh-1382](https://github.com/microsoft/debugpy/issues/1382) (Apple Silicon Poetry), [gh-1497](https://github.com/microsoft/debugpy/issues/1497) (OrbStack Flask attach), [gh-1710](https://github.com/microsoft/debugpy/issues/1710) (authenticated Azure CLI), [gh-1749](https://github.com/microsoft/debugpy/issues/1749) (Kubernetes/Bazel listener startup), and [gh-2071](https://github.com/microsoft/debugpy/issues/2071) (WSL2 networking mode). A passing control did not verify the reported behavior. None of these reports is counted as a confirmed debugpy2 defect or a fix.

### Refresh actions

| Action | Status | Notes |
|---|---|---|
| Reconcile the June audit with the upstream backlog | ✅ Done | 225 reports as of 2026-12-04 19:47 UTC. |
| Verify every applicable report | ❔ Incomplete | Five remain Unverified. The [remaining conditions](#whats-left) are separate from confirmed gaps. |
| Link or file debugpy2 issues for confirmed gaps | ✅ Done | All 55 confirmed report gaps link to an open counterpart. The [56 issues filed during the audit](#debugpy2-issues-filed-from-these-runs) also include findings from PR and harness checks. Of those 56, 54 are open. [#355](https://github.com/microsoft/debugpy2/issues/355) and [#356](https://github.com/microsoft/debugpy2/issues/356) were fixed and re-run. |
| Decide the intentional-difference questions | ⬜ Not done yet | [#353](https://github.com/microsoft/debugpy2/issues/353) (no `TCP_NODELAY`) is labeled `needs-decision`. [#356](https://github.com/microsoft/debugpy2/issues/356) (exit-code sign) was too, and has since been settled by its fix. |
| Randomized DAP performance workloads | Outside this refresh | [#336](https://github.com/microsoft/debugpy2/issues/336) |
| Side-by-side behavior parity scenarios | Outside this refresh | [#337](https://github.com/microsoft/debugpy2/issues/337) |
| Investigate the [gh-2104](https://github.com/microsoft/debugpy/issues/2104) scenario cell that failed once | ❔ Cause unverified | The settrace case at [`33b8995`](https://github.com/microsoft/debugpy2/commit/33b89958c37dfb270251178995119f927feb32fe) timed out before the second attach was attempted. It passed in two reruns. No separate debugpy2 defect was established. |

### Verification follow-up: 2026-12-07

Windows 11 x64 (build 26300), CPython 3.13.12, pytest 9.2.0, source checkout with the same debugger code as `main` at [`c3fd4e3`](https://github.com/microsoft/debugpy2/commit/c3fd4e35758a7598cb76d38cc63cfb170e2dfe1d). These are debugpy2 DAP/CLI checks, not a re-run of the full inventory or a VS Code/PyCharm UI check.

| Report | Disposition | Runtime evidence and limit |
|---|---|---|
| [gh-2102](https://github.com/microsoft/debugpy/issues/2102) → [#356](https://github.com/microsoft/debugpy2/issues/356) | ✅ Done — fix verified | `test_exit_status`: `exited.exitCode` was `-1` and `-1073741510` in launch, CLI listen attach and CLI connect attach on both backends (12 cases). |
| [gh-2088](https://github.com/microsoft/debugpy/issues/2088) | ✅ Done — debugger and docs verified | `test_stop_all_threads_on_suspend_false`: another thread stayed live at stops and across a step with both options disabled (6 launch cases across both backends). [Defaults and options are documented](docs/onboarding.md#per-thread-execution). The VS Code schema is separate and wasn't checked. |
| [gh-1306](https://github.com/microsoft/debugpy/issues/1306) → [#178](https://github.com/microsoft/debugpy2/issues/178) | ✅ Done — verified on monitoring | With `breakOnSystemExit: []`, a nonzero integer exit didn't stop with the `uncaught` filter (launch and both CLI attach modes); selected codes still stopped. `test_systemexit_selection_uncaught` passed 15 cases. Uncaught behavior on settrace wasn't run; non-integer errors stay eligible. |
| [gh-1857](https://github.com/microsoft/debugpy/issues/1857) | ✅ Done — DAP behavior verified | `setVariable` on the Globals reference changed the actual global without changing the same-named local. The native test and its API socket-attach variant passed on monitoring and settrace. |
| [gh-1672](https://github.com/microsoft/debugpy/issues/1672) → [#31](https://github.com/microsoft/debugpy2/issues/31) | ✅ Done — DataFrame column behavior verified | `test_pandas_variables`: DAP column children returned `evaluateName` expressions that re-evaluated to the displayed Series, even for duplicate labels (4 launch cases on both backends). Other object types mentioned in the report weren't checked. |
| [gh-1479](https://github.com/microsoft/debugpy/issues/1479) | ✅ Done — DAP behavior verified | Added a temporary watch-context scenario: evaluating a NumPy array returned an expandable reference and the subsequent `variables` requests returned its elements (2 launch cases, both backends). The Variables-scope test also passed. |
| [gh-342](https://github.com/microsoft/debugpy/issues/342) → [#378](https://github.com/microsoft/debugpy2/issues/378) | ⬜ Not done yet — reproduced | The `noDebug` module test outside tox failed twice in `integratedTerminal`: the child couldn't import `debugpy` from the source checkout and exited with `1`. Its `internalConsole` control passed. |
| [gh-2079](https://github.com/microsoft/debugpy/issues/2079) → [#354](https://github.com/microsoft/debugpy2/issues/354) | ⬜ Not done yet — reproduced again | A CLI `-c` target printed `builtins`, not `__main__`. The launch variant was already reproduced in the initial runs. |
| [gh-1331](https://github.com/microsoft/debugpy/issues/1331) → [#382](https://github.com/microsoft/debugpy2/issues/382) | ⬜ Not done yet — reproduced | `test_exceptions_and_partial_exclude_rules` passed 4 cases for path exclusions and exception stops. The [additional stepping check](#additional-verification-2026-12-07) found that include rules don't let Step In enter the selected library with `justMyCode` enabled. |
| [gh-1503](https://github.com/microsoft/debugpy/issues/1503) | ✅ Done for a CLI-started parent | The initial test supplied the connection details explicitly. The [follow-through](#follow-through-verification) verified that the parent can obtain its endpoint with `get_cli_options()` and an indirect Python child can attach with `connect(parent_session_pid=...)`. |
| [gh-2053](https://github.com/microsoft/debugpy/issues/2053) | ✅ Done for the reported object | The earlier blocking-property control passed five cases. The [follow-through](#follow-through-verification) also expanded the actual LanceDB connection. |

### Follow-through verification

The runs below supersede earlier partial results for the same case. Windows checks used the debugpy2 source at [`0727ce9`](https://github.com/microsoft/debugpy2/commit/0727ce9a9e895423de4d1c92faa07a3b970ede26), Windows 11 x64, and CPython 3.13.12 unless noted. The VS Code, Jupyter, pybind11 and standalone `breakpoint()` checks used [`9699dd0`](https://github.com/microsoft/debugpy2/commit/9699dd0c89d2e1cbe3aea955905ccc0d3a531f45). The editor ran VS Code 1.148.0 with Python Debugger 2026.6.0 and used the checked-out adapter for Python launches. Linux checks used [`ad9e721`](https://github.com/microsoft/debugpy2/commit/ad9e721ec13db6a5a30ef1b84b1f2aef5f55d7a6), Ubuntu 24.04 on WSL2, and CPython 3.13.5 unless noted.

| Report | Disposition | What the run established |
|---|---|---|
| [gh-2048](https://github.com/microsoft/debugpy/issues/2048) | ✅ Done on the reported Python version | Windows CPython 3.11.9 settrace completed 16 cycles, 32 stops across two threads and 64 Continue replies. On 3.13.12 monitoring, 16 cycles produced 16 stops and 32 replies. The 3.13.12 settrace run completed the cycles without a hang but teardown flagged an extra unobserved stop; it is not a clean pass. |
| [gh-2053](https://github.com/microsoft/debugpy/issues/2053) | ✅ Done for the reported object | Expanded the actual `lancedb==0.26.1` connection and read `read_consistency_interval=None` on both Windows backends and on Linux. Linux matched the reported Python 3.13.5 but used Ubuntu rather than Debian. |
| [gh-1968](https://github.com/microsoft/debugpy/issues/1968) | ✅ Done for DAP inspection | Expanded `serial_objs[0] → all_children → [0]` on the real `ciscoconfparse2==0.8.34` `IOSCfgLine` and read its `text` on both backends. VS Code rendering was not part of the run. |
| [gh-1155](https://github.com/microsoft/debugpy/issues/1155) | ✅ Done | Both backends skipped the caught exception in the decorated context manager with the user-unhandled and uncaught filters enabled; the uncaught controls stopped in the context manager. |
| [gh-1250](https://github.com/microsoft/debugpy/issues/1250) | ✅ Done for the reported multi-second stall | On Linux, five `pexpect.spawn` calls per run had median durations of 4.83 ms direct versus 16.79 ms on monitoring and 5.03 ms direct versus 23.69 ms on settrace. There was overhead but no five-second delay. This is not a performance bound for Python 3.10 or all subprocesses. |
| [gh-1134](https://github.com/microsoft/debugpy/issues/1134) | ✅ Done for Step Over in the tested coroutine | With two other asyncio tasks live, Step Over at `await asyncio.sleep(0)` stopped on the next statement in the same coroutine on both backends. This does not cover all awaitables or stepping commands. |
| [gh-1245](https://github.com/microsoft/debugpy/issues/1245) | ✅ Done for the reported nested value | Both backends showed all five nested tokens in the preview and exposed the children on expansion. No claim about arbitrary depth or a disable-truncation option. The assertions were reached before a later, unrelated fixture error. |
| [gh-1527](https://github.com/microsoft/debugpy/issues/1527) | ✅ Done for the DAP target-selection option | On both backends, a selected `stepInTargets` entry entered the outer function directly in both an ordinary assignment and an array-element assignment (8 cases including controls). Ordinary Step In still entered the argument helper. This did not check how an editor exposes the option. |
| [gh-1503](https://github.com/microsoft/debugpy/issues/1503) | ✅ Done for a CLI-started parent | The parent used its real `get_cli_options()` endpoint. A Python child behind a non-Python shell used `connect(parent_session_pid=...)`, attached to the correct parent session and hit its breakpoint on both backends. The API-started control had no CLI options; an authenticated session was not exercised. |
| [gh-1463](https://github.com/microsoft/debugpy/issues/1463) | ✅ Done for Windows PID attach | A real .NET 8 host embedded CPython 3.11.9 through pythonnet 3.0.3. PID attach reached the Python source breakpoint, Continue returned, and the script wrote its completion marker. The host later failed in pythonnet shutdown because .NET disabled `BinaryFormatter`; this check does not verify clean host shutdown. |
| [gh-1308](https://github.com/microsoft/debugpy/issues/1308) → [#417](https://github.com/microsoft/debugpy2/issues/417) | ⬜ Not done yet — CLI listen after readiness check | The real Windows DAP client got WinError 10054 before initialization; the adapter log showed an uninitialized session finalizing and the adapter exiting. Native CLI and API attach controls without the readiness check passed. The failed run did not produce JUnit; the later timing-dependent upstream report was not evaluated. |
| [gh-1342](https://github.com/microsoft/debugpy/issues/1342) → [#416](https://github.com/microsoft/debugpy2/issues/416) | ⬜ Not done yet — auto-attach stall reproduced | On Ubuntu WSL2, CPython 3.10.18, Streamlit 1.65.0 and no breakpoints, all five Pool worker sessions configured but the page did not render its result within 35 seconds. Both the direct run and the DAP launch with `subProcess: false` rendered `[1, 4, 9]`. The audit did not test the breakpoint workaround. |
| [gh-1529](https://github.com/microsoft/debugpy/issues/1529), [debugpy#1540](https://github.com/microsoft/debugpy/pull/1540) → [#404](https://github.com/microsoft/debugpy2/issues/404) | ⬜ Not done yet — endpoint discovery gap | A real API `listen(0)` returned its assigned TCP endpoint. If the caller did not retain that return value, there was no public active-endpoint getter and `get_cli_options()` returned `None`. Credential retrieval was not evaluated. |
| [gh-1501](https://github.com/microsoft/debugpy/issues/1501) → [#405](https://github.com/microsoft/debugpy2/issues/405) | ⬜ Not done yet — same-listener gap | On Linux a second independent debuggee connected to the same listener while the first was stopped. It got no second DAP session, and the first client received no child notification. |
| [gh-1172](https://github.com/microsoft/debugpy/issues/1172) | ✅ Done for the tested POSIX launch | With `subProcess` on and off, a `Popen` child waited for the parent's DAP `terminated` event, delayed registering its `atexit` handler and then wrote the exit marker. Ubuntu 24.04/3.13.5, not the original Ubuntu 20.04/3.10.4. |
| [gh-43](https://github.com/microsoft/debugpy/issues/43) → [#408](https://github.com/microsoft/debugpy2/issues/408) | ⬜ Not done yet — reproduced | On Linux, the shell released the child only after the parent's `terminated` event. Adapter logs showed parent finalization before child acceptance. The child did not reach user code during the six-second observation period with the DAP transport open. |
| [gh-1912](https://github.com/microsoft/debugpy/issues/1912) | ❔ Unverified — partial | All 20 short-lived nonexistent-module children exited with code 1 and were observed by DAP on Ubuntu WSL2. The [later Windows VS Code attach](#additional-verification-2026-12-08) also passed; the original Debian WSL2 Remote launch remains untested. |
| [gh-1285](https://github.com/microsoft/debugpy/issues/1285) | ✅ Done for the tested VS Code integrated terminal | After one print of 100,000 lines, the Windows terminal displayed the final marker after complete ten-digit lines, not a truncated line. The DAP `redirectOutput` controls also received all 100,000 lines and the marker on both backends. The original editor version and Python 3.11.3 were not run. |
| [gh-1616](https://github.com/microsoft/debugpy/issues/1616) | ✅ Done for the long import stall in DAP launch | `pypinyin==0.51.0` imported in 1.34 s, hit the next breakpoint and completed on Windows CPython 3.12.3 on monitoring, within the reported 3.10–3.12 range. The pytest execution log recorded a passing call; the runner did not produce a unique JUnit report for that run. Windows 3.13.12 also passed. No claim about the editor's overhead. |
| [gh-1561](https://github.com/microsoft/debugpy/issues/1561) | ✅ Done for Windows DAP module launch | On CPython 3.12.3, real AkShare 1.20.74 imported, hit the next breakpoint and completed (5.48 s debugged, 2.24 s direct). The original Conda 3.12.2/VS Code environment wasn't exercised. |
| [gh-1891](https://github.com/microsoft/debugpy/issues/1891) | ✅ Done for DAP queue delivery while stopped | A real `multiprocessing` spawn child received a message sent through DAP REPL evaluation while the parent remained stopped. It received the message before Continue in all four Windows cases, with both backends and with `stopAllThreadsOnSuspend` on and off. Graphics and VS Code tunneling weren't exercised. |
| [gh-712](https://github.com/microsoft/debugpy/issues/712) | ✅ Done for DAP Pool worker attach | On Windows, both spawned Pool workers attached, the Pool returned all 1,000 expected results and both workers joined on each backend. The VS Code notification itself wasn't exercised. |
| [gh-1679](https://github.com/microsoft/debugpy/issues/1679) | ✅ Done for the standalone reloader on Windows | Werkzeug 2.2.3 `run_simple` served two different generations, hit the request breakpoint in each reloader process, and did not report `WinError 10038`. Both tracing backends on CPython 3.13.12; the report used 3.10. |
| [gh-1592](https://github.com/microsoft/debugpy/issues/1592) | ✅ Done on supported Windows Python | The VS Code Python extension selected a fresh CPython 3.13.12 `venv`. The editor stopped in the file, and the resumed debuggee confirmed the venv executable and debugpy2 import path. Separate DAP controls passed on both backends. The original Python 3.8 is unsupported. |
| [gh-1336](https://github.com/microsoft/debugpy/issues/1336) | ✅ Done for the tested embedded Windows process | A C++ executable embedded CPython 3.13.12 with pybind11 2.13.6. Each backend handled 48 alternating breakpoint and Continue cycles over DAP. A separate VS Code attach also accepted F5 at all 48 stops and displayed all 24 completion markers. The original Python 3.9.12 is unsupported. |
| [gh-1593](https://github.com/microsoft/debugpy/issues/1593) → [#420](https://github.com/microsoft/debugpy2/issues/420) | ⬜ Not done yet — Jupyter Debug Cell cannot start | An ordinary VS Code notebook cell imported debugpy2. Debug Cell started in the editor but did not pause at an executable breakpoint. `ipykernel` 7.2.0 requires private pydevd modules and disables its debugger when they are absent. Its `debugInfo` reply succeeded with public debugpy 1.8.20 and did not succeed with debugpy2. The run did not reach the original breakpoint placement behavior. |
| [gh-165](https://github.com/microsoft/debugpy/issues/165) | ✅ Done for package entry-point discovery under pytest | A real `storage_managers` entry point from owned `.dist-info` resolved to its class, the test hit the breakpoint after instantiation and pytest reported success. This uses `importlib.metadata`, not the original `pkg_resources`/Conda editor invocation. |
| [gh-1985](https://github.com/microsoft/debugpy/issues/1985) | ✅ Done for the reported teardown symptom | PySide6 6.10.1 `QThread` read and closed a loopback HTTP response with requests 2.34.2, hit its breakpoint and joined on both backends. Thread inspection found no `_DummyThread` at the stop or after join, and the reported teardown diagnostic did not appear. Python 3.13.12 rather than 3.13.4. |
| [gh-1967](https://github.com/microsoft/debugpy/issues/1967) | ✅ Done for the Python 3.14 DAP launch | On Windows CPython 3.14.4, `PYTHONPATH` resolved the owned schema, Pydantic 2.14.4 imported and validated the model, and both backends hit the post-import breakpoint. No editor integration was exercised. |
| [gh-1951](https://github.com/microsoft/debugpy/issues/1951) → [#419](https://github.com/microsoft/debugpy2/issues/419) | ⬜ Not done yet — adapter startup failure reproduced | On WSL2 Ubuntu 24.04 and CPython 3.12.3, the parent imported stdlib `dataclasses`. During pytest collection, the adapter loaded `dataclasses==0.6` from `site-packages` and raised the reported `typing._ClassVar` error before it could connect. Both public debugpy 1.8.16 and debugpy2 in an installed-style layout failed. Debugpy2 without the backport started the adapter and passed. |
| [gh-1410](https://github.com/microsoft/debugpy/issues/1410) | ✅ Done for the tested custom frame evaluator | On Linux CPython 3.12.3, `torch.compile` used its custom evaluator across a graph break. The direct run and both debugpy2 backends compiled three graphs and invoked them four times with the correct outputs. Both debugger runs hit the post-computation breakpoint. This does not cover the original macOS/Python 3.10 `depyf` session. |
| [gh-1340](https://github.com/microsoft/debugpy/issues/1340) | ➖ Not applicable to supported Python | The reported `ParamSpec` backport path is for Python 3.8 and 3.9. With `typing_extensions==4.15.0`, CPython 3.12.3, `justMyCode: false` and User Uncaught Exceptions enabled, the class definition completed and hit the next breakpoint on both backends. |
| [gh-1913](https://github.com/microsoft/debugpy/issues/1913) | ✅ Done on the reported Python version | Linux CPython 3.10.18 settrace caught the alarm after Pause, a newly set breakpoint and a preset breakpoint. All six CPython 3.13.5 cells also caught it across both backends. |
| [gh-73](https://github.com/microsoft/debugpy/issues/73) → [#409](https://github.com/microsoft/debugpy2/issues/409) | ⬜ Not done yet — regression coverage gap | On Linux the launcher wait helper showed its prompt and waited for Enter on a real PTY; with non-TTY stdin it completed without prompting. This was an audit probe, not a tracked regression test. |

#### Platform and editor boundaries

- [Wheel validation](https://github.com/microsoft/debugpy2/actions/runs/47912830804) and [all 155 full-test jobs](https://github.com/microsoft/debugpy2/actions/runs/47912830811) passed for the [#347](https://github.com/microsoft/debugpy2/pull/347) validation tree. The merge used the same tree. This includes Windows and macOS ARM64 full-test jobs, Linux ARM64 installed-wheel/PID-attach smoke, and ARMv7 helper verification under QEMU, not full ARMv7 coverage. The [post-merge run](https://github.com/microsoft/debugpy2/actions/runs/47917261480) failed a separate Windows Python 3.10 GUI job.
- For [gh-1220](https://github.com/microsoft/debugpy/issues/1220), native macOS ARM64 attach-by-PID hit the smoke breakpoint using the installed wheel on supported CPython 3.14.10. The original Docker/CPython 3.8.12 setup is outside debugpy2's support range and was not tested.
- For [gh-2047](https://github.com/microsoft/debugpy/issues/2047), a VS Code integrated-terminal launch of `api.main` stopped in the correct package. After Continue, the debuggee confirmed the requested `cwd`, preserved the package's `src` on `PYTHONPATH` and completed. Discovery of nested `.vscode` files is separate from the DAP launch and was not exercised. For [gh-2090](https://github.com/microsoft/debugpy/issues/2090), Windows could spawn the selected venv Python with and without `.exe`; the reported extension resolver was not used. See the [separate cold-terminal run](#additional-verification-2026-12-08) for [gh-1579](https://github.com/microsoft/debugpy/issues/1579).
- The [gh-2071](https://github.com/microsoft/debugpy/issues/2071) Windows/WSL NAT control did not use VirtioProxy or `hostAddressLoopback`. The host configuration was left unchanged.

### Additional verification: 2026-12-08

Windows runs used the debugpy2 source at [`121508a`](https://github.com/microsoft/debugpy2/commit/121508a1d6d4dcf1b6c45098103b48a3fe107956), Windows 11 x64 and CPython 3.13.12 unless noted. The editor checks used VS Code 1.148.0 and Python Debugger 2026.6.0. Linux runs used [`ad9e721`](https://github.com/microsoft/debugpy2/commit/ad9e721ec13db6a5a30ef1b84b1f2aef5f55d7a6) on Ubuntu 24.04 WSL2.

| Report | Disposition | What the run established |
|---|---|---|
| [gh-246](https://github.com/microsoft/debugpy/issues/246) → [#423](https://github.com/microsoft/debugpy2/issues/423) | ⬜ Not done yet — reproduced | In a real Win32 external console, `cls` with `redirectOutput: true` left the screen-buffer marker in place. DAP received a form feed. With redirection off, the same launcher cleared the cells and reset the cursor to `(0, 0)`. This did not exercise the Visual Studio UI. |
| [gh-1579](https://github.com/microsoft/debugpy/issues/1579) → [#424](https://github.com/microsoft/debugpy2/issues/424) | ⬜ Not done yet — reproduced on Windows | With a private PowerShell profile delayed by 120 seconds, VS Code reported `Timed out waiting for launcher to connect`. The terminal ran the queued launcher after startup, but the adapter had closed the listener. Repeating in the ready terminal ran the same debuggee. This confirms a cold-start timeout, not the reported macOS/WSL command loss. |
| [gh-1604](https://github.com/microsoft/debugpy/issues/1604) | ✅ Done for the tested stdio interrupt | With stdin open, sent `SIGINT` after the first three DAP events. Public debugpy 1.8.1 hit the reported fatal `_enter_buffered_busy` lock on `<stdin>` in 12 of 12 runs. Debugpy2 exited on `SIGINT` without the fatal error in 12 of 12 on the same CPython 3.12.3 host. macOS/Homebrew and the separate nvim-dap normal-exit path were not tested. |
| [gh-1413](https://github.com/microsoft/debugpy/issues/1413) | ✅ Done for the tested Linux PID attach | With GDB 15.1 and CPython 3.10.18, `--listen ... --pid` injected into an owned process that explicitly permitted its debugger. A DAP client hit its breakpoint, read the target PID and module path, and continued to normal exit. Without that opt-in, the control was denied before injection. Global permissions were not changed. Ubuntu 22.04 and repeated attach were not tested. |
| [gh-1685](https://github.com/microsoft/debugpy/issues/1685) | ✅ Done for the tested local Functions worker | The reported Azure Functions Core Tools 4.0.6280 ran a real local HTTP-trigger worker on CPython 3.11.9. A DAP session hit 12 breakpoints, returned locals and evaluations, stepped, continued, and returned 12 HTTP 200 responses. A separate [VS Code prelaunch run](#remote-wsl-linux-and-editor-follow-up) exercised the same worker through the editor. |
| [gh-1788](https://github.com/microsoft/debugpy/issues/1788) | Partial Windows control | In a real VS Code launch with wxPython 4.2.3 MSW, pixel captures of the native controls matched the direct run at both sizes. See the [separate Ubuntu result](#remote-wsl-linux-and-editor-follow-up). |
| [gh-1912](https://github.com/microsoft/debugpy/issues/1912) | Windows TCP control | Windows VS Code attached by TCP to CPython 3.13.5 on Ubuntu WSL2. All 20 missing-module child sessions attached and exited with code 1. See the [separate Remote WSL result](#remote-wsl-linux-and-editor-follow-up). |

#### Remote WSL, Linux and editor follow-up

The Debian 12 WSL2 runs and the Windows Azure runs used debugpy2 source at [`ef0b130`](https://github.com/microsoft/debugpy2/commit/ef0b130a1a23b0bd6c43ee48df0d795d8e142e66). The other Linux runs used [`ad9e721`](https://github.com/microsoft/debugpy2/commit/ad9e721ec13db6a5a30ef1b84b1f2aef5f55d7a6), with the same debugger source as `main` at [`a4656e3`](https://github.com/microsoft/debugpy2/commit/a4656e36bb6983c2d819af4b44821ce3e5e332d9).

On the newer `main` revision [`59cb31c`](https://github.com/microsoft/debugpy2/commit/59cb31c58a660f309461b6ec8d81ce65cdb624ac), the Odoo worker and both Flask scenarios gave the same results. The recursion diagnostic gap also persisted on both backends. Monitoring logged ten stop-publication errors per run on that revision instead of eight.

| Report | What the run established |
|---|---|
| [gh-1365](https://github.com/microsoft/debugpy/issues/1365) | On Debian 12 with GDB 13.1 and Cinder `3.10.5+cinder` (`1aeff325`), `-L` enabled PEP 690 lazy imports. Public debugpy 1.6.7.post1 failed PID injection with `No module named 'attach_pid_injected'` in all three lazy runs. Public eager and both debugpy2 modes passed three runs each: PID injection, breakpoint, evaluation of identity, Continue and exit 0. The reporter's exact Python 3.10.12 fork was not identified. |
| [gh-1912](https://github.com/microsoft/debugpy/issues/1912) | Real VS Code 1.101.0 with Remote WSL 0.99.0, Debian 12, CPython 3.11.2, Python Debugger 2025.8.0 and `subProcess: true`. With 20 missing-module children per launch, bundled debugpy 1.8.13 produced 9 and 13 dialog-triggering child attach failures. Debugpy2 completed four launches: all 80 child attaches succeeded, all 80 children exited 1, and none produced that dialog path. Some `threads` requests still failed after their children had exited. |
| [gh-1465](https://github.com/microsoft/debugpy/issues/1465) | In a Debian 12 container with an isolated shared host network, a real `ThreadPoolExecutor` worker called `listen()` and hit its breakpoint. Public debugpy 1.8.22 and both debugpy2 backends on CPython 3.13.5 mapped `/src` to the client path, read `2` and `3`, returned `6` and exited 0. The debugpy2 socket reached EOF on container exit rather than yielding `terminated`. This was not Docker via VS Code Remote SSH or Python 3.9.10. |
| [gh-1685](https://github.com/microsoft/debugpy/issues/1685) | On Windows, real VS Code 1.148.0 and Python Debugger 2026.6.0 attached after a local `preLaunchTask` started Core Tools 4.0.6280. Two HTTP requests paused at the handler; Variables showed the input, Step Over advanced one line, and Continue returned HTTP 200 with the expected values. This used an owned Functions app on CPython 3.11.9 and a workspace task, not the reporter's app, Azure Functions extension task, or unsupported Python 3.9.7. |
| [gh-1710](https://github.com/microsoft/debugpy/issues/1710) | On Windows CPython 3.12.3, Azure Identity 1.19.0 invoked Azure CLI 2.93.0 with an empty profile. The SDK got a login-required error in 3.56 s without the debugger, 2.02 s with monitoring, and 1.97 s with settrace. No account or token was used, so this does not test the timeout during authenticated token retrieval. |
| [gh-1497](https://github.com/microsoft/debugpy/issues/1497) | A Linux loopback attach to Flask 3.1.2 and Werkzeug 3.1.3 on CPython 3.13.5 paused at the route breakpoint with `justMyCode: false` and separate mapped source roots. On both backends, the client read the frame and the locals `7` and `14`; Continue returned HTTP 200 and the debuggee exited 0. The original OrbStack port mapping on Apple Silicon was not exercised. |
| [gh-1788](https://github.com/microsoft/debugpy/issues/1788) | The official wxPython 4.2.1 GTK3 demo failed before drawing when started by the reported CLI file command on Ubuntu 24.04 WSL2 with CPython 3.12.3: [#351](https://github.com/microsoft/debugpy2/issues/351). A module wrapper ran the same demo. Direct, public 1.8.7/1.8.8 and both debugpy2 backends matched pixel captures at both sizes under Xvfb. The public 1.8.8 control did not reproduce the graphics defect, and this did not exercise the original desktop compositor or VS Code attach on Ubuntu. |
| [gh-1820](https://github.com/microsoft/debugpy/issues/1820) | Official Zed 1.31.0 on Linux stopped and continued against the existing `--listen` socket in both debuggers. Both also rejected the extra `connect` CLI arguments Zed passed to a separate adapter; the direct TCP session still worked. Replaying the report's two-adapter DAP request made both debuggers wait on the wrong adapter without an `attach` reply for 12 seconds. Connect to the existing listener as [documented](docs/onboarding.md#smoke-test-that-it-works). Zed's macOS ARM64 PID flow was not tested; [gh-1220](https://github.com/microsoft/debugpy/issues/1220) covers native PID attach separately. |
| [gh-814](https://github.com/microsoft/debugpy/issues/814) | Three natural asyncio recursion-limit runs on CPython 3.13.5 per backend: monitoring logged eight stop-publication errors per run before a stop at a different frame depth from the innermost caught traceback; settrace never stopped. Both backends stopped on the shallow explicit `RecursionError` control. The [diagnostic issue](https://github.com/microsoft/debugpy2/issues/425) is separate from the unverified Python 3.9/pydevd fatal crash. |
| [gh-807](https://github.com/microsoft/debugpy/issues/807) | In Flask 3.1.2 and Werkzeug 3.1.3 on CPython 3.13.5, the auto-attached reloader child called `listen()` again and exited 1 on both backends. Restricting `listen()` to the initial process let the child stop in the route and return HTTP 200 after Continue. [#426](https://github.com/microsoft/debugpy2/issues/426) tracks this reloader failure, not the VS Code window freeze over Minikube. |
| [gh-1277](https://github.com/microsoft/debugpy/issues/1277) | In Odoo 17 on Ubuntu 22.04 with CPython 3.10.12 and gevent 21.8.0, both ordinary HTTP workers attached, hit breakpoints, and returned HTTP 200 after Continue. The separately exec'd evented worker completed DAP configuration but refused connections for the 30-second listener check, including a run without breakpoints. The evented listener returned HTTP 200 with `subProcess: false` and without a debugger. The legacy `gevent: true` option was omitted for these comparisons; debugpy2 rejects it by design ([#98](https://github.com/microsoft/debugpy2/issues/98)). [#427](https://github.com/microsoft/debugpy2/issues/427) tracks the worker startup failure, not the original macOS breakpoint or shutdown symptoms. |

### Additional verification: 2026-12-07

Unless noted, these checks used the debugpy2 source at [`bdc7798`](https://github.com/microsoft/debugpy2/commit/bdc7798c90693fc42d5e7dbbd606130772f20c98), Windows 11 x64 (build 26300), and python.org CPython 3.13.12. DAP checks used the repository's test client, not VS Code or Jupyter.

| Report | Disposition | Runtime evidence and limit |
|---|---|---|
| [gh-1656](https://github.com/microsoft/debugpy/issues/1656) → [#379](https://github.com/microsoft/debugpy2/issues/379) | ⬜ Not done yet — endpoint failure reproduced | A real `listen(0, in_process_debug_adapter=True)` raised WinError 10049 on Windows and errno 111 on WSL2 Ubuntu 24.04 (CPython 3.12.3). An unused nonzero port raised WinError 10061 on Windows. Default separate-adapter `listen(0)` succeeded on both. The earlier mocked test verified the return value only, not a reachable endpoint. |
| [gh-2011](https://github.com/microsoft/debugpy/issues/2011) → [#379](https://github.com/microsoft/debugpy2/issues/379) | ⬜ Not done yet — in-process workflow fails at startup | With `subProcess=False`, the in-process API call failed with WinError 10049 on Windows. The reported workflow cannot reach Continue until #379 is fixed. This does not show that debugpy2 resumes only one thread. |
| [gh-1607](https://github.com/microsoft/debugpy/issues/1607) → [#380](https://github.com/microsoft/debugpy2/issues/380) | ⬜ Not done yet — capability absent | On WSL2 Ubuntu 24.04, CPython 3.12.3, a plain `AF_UNIX` socket bound a filesystem path, but the public `debugpy.listen(path)` rejected it and created no endpoint. Ordinary TCP listen worked. |
| [gh-549](https://github.com/microsoft/debugpy/issues/549) → [#383](https://github.com/microsoft/debugpy2/issues/383) | ⬜ Not done yet — capability absent | The public `connect(..., timeout=0.2)` call rejected the timeout keyword, and `connect.cancel` isn't available, unlike `wait_for_client.cancel`. An ordinary `connect` to an owned, silent loopback peer returned; no hang was reproduced. |
| [gh-1331](https://github.com/microsoft/debugpy/issues/1331), [gh-1553](https://github.com/microsoft/debugpy/issues/1553) → [#382](https://github.com/microsoft/debugpy2/issues/382) | ⬜ Not done yet — debugger-side gap reproduced | In `internalConsole` launch, Step In skipped `textwrap.dedent` with `justMyCode: true`, even with an exact path or module include rule (4 failures across both backends). It entered `dedent` with `justMyCode: false`; without the rule, `true` skipped it as expected (4 controls passed). Jupyter settings were not exercised. |
| [gh-1291](https://github.com/microsoft/debugpy/issues/1291) → [#385](https://github.com/microsoft/debugpy2/issues/385) | ⬜ Not done yet — broader watch support is missing | On monitoring, DAP `variables` displayed the global's value, but `dataBreakpointInfo` returned `dataId: null` and `A live Locals scope is required.` A local write breakpoint verified, fired with its own ID, and was cleared in the control. |
| [gh-1328](https://github.com/microsoft/debugpy/issues/1328) | ✅ Done — DAP behavior verified | CLI `--listen` attach: `threads`, `stackTrace`, `scopes`, and `variables` showed a live worker's local update from `731` to `732` without a `stopped` event. Passed on monitoring and settrace with the GIL enabled. VS Code's UI and free-threaded Python were not checked. |
| [gh-1754](https://github.com/microsoft/debugpy/issues/1754) | ✅ Done — DAP behavior verified | Expanding a NumPy `ndarray` subclass showed its instance attribute and property directly, not inside `__internals__`. Passed in `internalConsole` launch on both backends. |
| [gh-1777](https://github.com/microsoft/debugpy/issues/1777) | ✅ Done — debugger launch behavior verified | In both terminal launch modes on default monitoring, `sys._xoptions["frozen_modules"]` was `off` without a user override and `os` loaded from `os.py`, not a frozen module. The reporter's editor command and Conda project were not run. |
| [gh-2095](https://github.com/microsoft/debugpy/issues/2095) → [#355](https://github.com/microsoft/debugpy2/issues/355) | ✅ Done — fix verified | Re-ran the original PTY probe at [`c28036e`](https://github.com/microsoft/debugpy2/commit/c28036ebc30496c849f7e25ff4b242bf2ea65416) ([#372](https://github.com/microsoft/debugpy2/pull/372)). On WSL2 Ubuntu 24.04, CPython 3.12.3, default tracing configuration, the foreground process group returned to the shell and its next terminal read succeeded in all 3 runs and both sets of 3 controls. |

### How debugpy2 was run

The conditions below describe the initial runs, not the follow-up checks above.

- **debugpy2 revisions:** `main` at [`2da3f0e`](https://github.com/microsoft/debugpy2/commit/2da3f0eea0aecf1835247dd44d856dca8ae2fa0b) and [`33b8995`](https://github.com/microsoft/debugpy2/commit/33b89958c37dfb270251178995119f927feb32fe). Each runtime result held at both unless noted.
- **Windows:** Windows 11 x64 (build 26300), python.org CPython 3.13.12, pytest 9.2.0. Lazy-import tests used CPython 3.15.0b2 at [`836c01a`](https://github.com/microsoft/debugpy2/commit/836c01abc5cf3b11160d543d57bf677b6e114abe) (only docs and perf changes after [`2da3f0e`](https://github.com/microsoft/debugpy2/commit/2da3f0eea0aecf1835247dd44d856dca8ae2fa0b)) and at [`33b8995`](https://github.com/microsoft/debugpy2/commit/33b89958c37dfb270251178995119f927feb32fe).
- **Linux:** WSL2 Ubuntu 24.04. [gh-1929](https://github.com/microsoft/debugpy/issues/1929) ran on CPython 3.10.20 and free-threaded CPython 3.14.10t (sys.monitoring and settrace). [gh-2095](https://github.com/microsoft/debugpy/issues/2095) ran on CPython 3.12.3.
- **Tracing backend:** existing tests ran on the default backend (sys.monitoring on 3.13), except tests that already cover both backends: `test_terminate_runs_application_cleanup`, `test_breakpoint_locations`, `test_breakpoint_locations_round_trip`, `test_step_generator_and_coroutine`, `test_hit_breakpoint_ids_reported` and `test_inspecting_lazy_import_does_not_resolve_it`. Scenario tests ran on both sys.monitoring and settrace.
- **Scenario tests:** temporary DAP tests written for this refresh on the repo's test harness (not committed). Standalone repro scripts were also run for [gh-2054](https://github.com/microsoft/debugpy/issues/2054), [gh-2079](https://github.com/microsoft/debugpy/issues/2079), [gh-2095](https://github.com/microsoft/debugpy/issues/2095), [gh-2098](https://github.com/microsoft/debugpy/issues/2098) and [gh-2102](https://github.com/microsoft/debugpy/issues/2102). No reporter-supplied code was run.

| Revision | Existing tests (excluding lazy imports) | Lazy-import tests | Scenario cells completed | Data breakpoint tests |
|---|---|---|---|---|
| [`2da3f0e`](https://github.com/microsoft/debugpy2/commit/2da3f0eea0aecf1835247dd44d856dca8ae2fa0b) | 187: 184 passed, 3 skipped | 20 passed (at [`836c01a`](https://github.com/microsoft/debugpy2/commit/836c01abc5cf3b11160d543d57bf677b6e114abe)) | 54 of 54 | not run |
| [`33b8995`](https://github.com/microsoft/debugpy2/commit/33b89958c37dfb270251178995119f927feb32fe) | 187: 184 passed, 3 skipped | 20 passed | 53 of 54 (1 [gh-2104](https://github.com/microsoft/debugpy/issues/2104) cell failed) | 6 passed, 6 skipped |

The 3 skips are the [gh-1929](https://github.com/microsoft/debugpy/issues/1929) tests, which skip on Windows. Scenario cells per revision: [gh-2054](https://github.com/microsoft/debugpy/issues/2054) ×3, [gh-2058](https://github.com/microsoft/debugpy/issues/2058) ×12, [gh-2079](https://github.com/microsoft/debugpy/issues/2079) ×3, [gh-2100](https://github.com/microsoft/debugpy/issues/2100) ×24, [gh-2104](https://github.com/microsoft/debugpy/issues/2104) ×12. Cells record what debugpy2 did; for a defect report, what they recorded is the defect (see below).

### Scenario results

| Report | Status | Conditions and outcome |
|---|---|---|
| [gh-2100](https://github.com/microsoft/debugpy/issues/2100) | ✅ Done | Launch, `justMyCode`, conditional breakpoint `i == 1`, exception filters `["uncaught"]` and `[]`, both backends. From the `raise` line, `stepOut`, `next` and `stepIn` stop in `finally`; from `finally`, `next` and `stepOut` stop in `except`; from the call line, two `next` requests stop in `finally` and then in `except`. `i == 1` at every stop; all 24 cells passed at each revision. Upstream fix [debugpy#2101](https://github.com/microsoft/debugpy/pull/2101) is still open; debugpy2's [#287](https://github.com/microsoft/debugpy2/pull/287) regression test covers only `next` out of a failing generator or coroutine (`test_step_generator_and_coroutine`, 16 passed). Limits: launch only; Windows, CPython 3.13. |
| [gh-2104](https://github.com/microsoft/debugpy/issues/2104) | ✅ Done | `--listen` CLI and a raw DAP client: `attach`, `configurationDone`, `disconnect` with `terminateDebuggee: false`, then close the socket. Six close orderings on both backends, including one where the debuggee holds the GIL so the close provably happens 2.1–3.3 s before the response. In every passing cell, a second client attached to the same process, the adapter and debuggee stayed alive, and in the 4 early-close orderings the adapter logged the failed disconnect response as a warning ([source](https://github.com/microsoft/debugpy2/blob/33b89958c37dfb270251178995119f927feb32fe/src/debugpy/adapter/clients.py#L771-L779)). All 12 cells passed at [`2da3f0e`](https://github.com/microsoft/debugpy2/commit/2da3f0eea0aecf1835247dd44d856dca8ae2fa0b) and 11 at [`33b8995`](https://github.com/microsoft/debugpy2/commit/33b89958c37dfb270251178995119f927feb32fe) (the failure is listed under [Refresh actions](#refresh-actions)). `test_reattach` passed (8). Upstream fix [debugpy#2105](https://github.com/microsoft/debugpy/pull/2105) is open. |
| [gh-2058](https://github.com/microsoft/debugpy/issues/2058) | ✅ Done | 3 runner variants × `justMyCode` on and off × both backends, with raised and uncaught exception filters: only the control exception stopped, never the internal `AttributeError`. Upstream fix [debugpy#2059](https://github.com/microsoft/debugpy/pull/2059) (v1.8.22). |
| [gh-2098](https://github.com/microsoft/debugpy/issues/2098) | ✅ Done | Attach: debugpy2 advertises `supportTerminateDebuggee: true`, and the misspelled `supportsTerminateDebuggee` is absent. `disconnect` with `terminateDebuggee: true` ends the debuggee; `false` or omitted leaves it running. Tests passed: capability (3), attach terminate (4), application cleanup (12). Upstream fix [debugpy#2099](https://github.com/microsoft/debugpy/pull/2099) (merged, unreleased). |
| [gh-2079](https://github.com/microsoft/debugpy/issues/2079) | ⬜ Not done yet ([#354](https://github.com/microsoft/debugpy2/issues/354)) | `--listen -c` and a launch with `code` run the code with `__name__ == "builtins"`, so an `if __name__ == "__main__":` block is skipped and pickling a function defined in the code raises `PicklingError`, on both backends. Plain `python -c` gives `"__main__"`. Upstream fix [debugpy#2080](https://github.com/microsoft/debugpy/pull/2080) (merged, unreleased). |
| [gh-2102](https://github.com/microsoft/debugpy/issues/2102) | ✅ Done — fix verified ([#356](https://github.com/microsoft/debugpy2/issues/356)) | Before the fix, Windows `sys.exit(-1)` was reported as 4294967295 and -1073741510 as 3221225786 in all four exit-code fields checked. The old shutdown tests expected the unsigned value ([L99](https://github.com/microsoft/debugpy2/blob/33b89958c37dfb270251178995119f927feb32fe/tests/debugpy/test_shutdown.py#L99), [L143](https://github.com/microsoft/debugpy2/blob/33b89958c37dfb270251178995119f927feb32fe/tests/debugpy/test_shutdown.py#L143)). Fixed by [`47f1cde`](https://github.com/microsoft/debugpy2/commit/47f1cde67aeea53d1146fe964d33d2e1f51d33f7) and [verified on both backends](#verification-follow-up-2026-12-07). Upstream fix [debugpy#2103](https://github.com/microsoft/debugpy/pull/2103) (merged, unreleased). |
| [gh-2095](https://github.com/microsoft/debugpy/issues/2095) | ✅ Done — fix verified ([#355](https://github.com/microsoft/debugpy2/issues/355)) | Before the fix, the WSL2 terminal's foreground process group stayed on the exited debuggee and the shell's next read failed with `EIO` in 3 of 3 runs. The [same PTY probe passed after the fix](#additional-verification-2026-12-07). Upstream fix [debugpy#2096](https://github.com/microsoft/debugpy/pull/2096) (merged, unreleased). |
| [gh-2054](https://github.com/microsoft/debugpy/issues/2054) | ⬜ Not done yet ([#353](https://github.com/microsoft/debugpy2/issues/353)) | debugpy2's product code never sets `TCP_NODELAY`; only test helpers do ([comms.py](https://github.com/microsoft/debugpy2/blob/33b89958c37dfb270251178995119f927feb32fe/tests/debug/comms.py#L232), [backchannel.py](https://github.com/microsoft/debugpy2/blob/33b89958c37dfb270251178995119f927feb32fe/tests/DEBUGGEE_PYTHONPATH/debuggee/backchannel.py#L63)). On Windows loopback, a message sent as two writes took 0.118 ms versus 0.088 ms as one write at [`2da3f0e`](https://github.com/microsoft/debugpy2/commit/2da3f0eea0aecf1835247dd44d856dca8ae2fa0b) (0.117 versus 0.084 ms at [`33b8995`](https://github.com/microsoft/debugpy2/commit/33b89958c37dfb270251178995119f927feb32fe)), and `next` → `stopped` always took under 20 ms (max 16.59 ms). On WSL2 Linux, the same pattern stalled about 40 ms; the measurements are in [#353](https://github.com/microsoft/debugpy2/issues/353). Upstream fix [debugpy#2066](https://github.com/microsoft/debugpy/pull/2066) is open. |

### Existing tests run for reports

Each report's tests passed at both revisions with the case count shown, except where noted. All are runtime-verified. This table is evidence only: a passing test doesn't by itself make a report ✅. Each report's status is in its [June section](#june-2026-audit-snapshot), [Reports opened after June](#reports-opened-after-june) or [Older reports the June audit didn't name](#older-reports-the-june-audit-didnt-name).

| Report | Tests (cases passed) | File |
|---|---|---|
| [gh-286](https://github.com/microsoft/debugpy/issues/286) | `test_native_library_preserves_architecture_selection` (8) | `tests/debugpy/server/test_attach_to_pid.py` |
| [gh-460](https://github.com/microsoft/debugpy/issues/460) | `test_configure_after_debugging_started_raises`, `test_connect_after_listen_raises`, `test_second_listen_raises` (1 each) | `tests/debugpy/test_api.py` |
| [gh-1085](https://github.com/microsoft/debugpy/issues/1085) | `test_scope_source_metadata` (1) | `tests/debugpy/test_evaluate.py` |
| [gh-1101](https://github.com/microsoft/debugpy/issues/1101) | `test_breakpoint_locations` (4), `test_breakpoint_locations_round_trip` (6) | `tests/debugpy/test_fine_grained_execution.py` |
| [gh-1193](https://github.com/microsoft/debugpy/issues/1193) | `test_subprocess_bootstrap_version_boundary` (3) | `tests/debugpy/test_multiproc.py` |
| [gh-1236](https://github.com/microsoft/debugpy/issues/1236) | `test_evaluate_comprehension_sees_locals` (1) | `tests/debugpy/test_evaluate.py` |
| [gh-1242](https://github.com/microsoft/debugpy/issues/1242) | `test_custom_python_args` (36) | `tests/debugpy/test_run.py` |
| [gh-1248](https://github.com/microsoft/debugpy/issues/1248) | `test_user_uncaught_caught_by_outer_import` (1) | `tests/debugpy/test_exception.py` |
| [gh-1291](https://github.com/microsoft/debugpy/issues/1291) | data breakpoint tests at [`33b8995`](https://github.com/microsoft/debugpy2/commit/33b89958c37dfb270251178995119f927feb32fe) only: 6 passed, 6 skipped | `tests/debugpy/test_data_breakpoints.py` |
| [gh-1310](https://github.com/microsoft/debugpy/issues/1310), [gh-1494](https://github.com/microsoft/debugpy/issues/1494), [gh-1660](https://github.com/microsoft/debugpy/issues/1660), [gh-1968](https://github.com/microsoft/debugpy/issues/1968) | `test_large_ndarray_is_paged_not_dumped` (1) | `tests/debugpy/test_numpy.py` |
| [gh-1326](https://github.com/microsoft/debugpy/issues/1326) | `test_log_point_self_documenting_expression` (4) | `tests/debugpy/test_breakpoints.py` |
| [gh-1365](https://github.com/microsoft/debugpy/issues/1365) | `test_inspecting_lazy_import_does_not_resolve_it` (4), `test_lazy_imports_all` (16), on CPython 3.15.0b2; not the original PID-attach path | `tests/debugpy/test_lazy_imports.py` |
| [gh-1366](https://github.com/microsoft/debugpy/issues/1366) | `test_hit_breakpoint_ids_reported` (6) | `tests/debugpy/test_breakpoints.py` |
| [gh-1377](https://github.com/microsoft/debugpy/issues/1377) | `test_debugpySystemInfo` (1) | `tests/debugpy/test_system_info.py` |
| [gh-1406](https://github.com/microsoft/debugpy/issues/1406) | `test_output_redirect_supports_context_manager` (1) | `tests/debugpy/server/test_output_redirect.py` |
| [gh-1486](https://github.com/microsoft/debugpy/issues/1486) | `test_step_over_nested_comprehension` (1) | `tests/debugpy/test_step.py` |
| [gh-1499](https://github.com/microsoft/debugpy/issues/1499) | `test_run_relative_path_file_is_absolute` (1) | `tests/debugpy/test_run.py` |
| [gh-1521](https://github.com/microsoft/debugpy/issues/1521) | `test_environment_description_enumerates_packages` (1) | `tests/debugpy/common/test_log.py` |
| [gh-1529](https://github.com/microsoft/debugpy/issues/1529) | `test_connect_returns_address` (1) | `tests/debugpy/test_api.py` |
| [gh-1530](https://github.com/microsoft/debugpy/issues/1530), [gh-1970](https://github.com/microsoft/debugpy/issues/1970) | all 9 test functions (12) | `tests/debugpy/test_trigger_exception_handler.py` |
| [gh-1656](https://github.com/microsoft/debugpy/issues/1656) | `test_listen_in_process_debug_adapter_returns_address` (1, mocked); [real listen failed](#additional-verification-2026-12-07) | `tests/debugpy/test_api.py` |
| [gh-1819](https://github.com/microsoft/debugpy/issues/1819) | `test_evaluate_clipboard_not_truncated` (1) | `tests/debugpy/test_evaluate.py` |
| [gh-1854](https://github.com/microsoft/debugpy/issues/1854) | `test_inspection_does_not_retain_refs_after_resume` (1) | `tests/debugpy/test_evaluate.py` |
| [gh-1866](https://github.com/microsoft/debugpy/issues/1866) | `test_invalid_adapter_endpoints_reports_error` (1) | `tests/debugpy/adapter/test_endpoints.py` |
| [gh-1884](https://github.com/microsoft/debugpy/issues/1884) | `test_terminated_threads_are_not_retained` (1) | `tests/debugpy/test_threads.py` |
| [gh-1886](https://github.com/microsoft/debugpy/issues/1886) | `test_configure_justMyCode` (2) | `tests/debugpy/server/test_cli.py` |
| [gh-1887](https://github.com/microsoft/debugpy/issues/1887) | `test_breakpoint_in_user_module_shadowing_stdlib` (4) | `tests/debugpy/test_breakpoints.py` |
| [gh-1916](https://github.com/microsoft/debugpy/issues/1916) | `test_cli_restricted_import_path_startup` (8) | `tests/debugpy/test_run.py` |
| [gh-1929](https://github.com/microsoft/debugpy/issues/1929) | `test_subprocess_shebang_script`: 3 skipped on Windows; on WSL2, 3 passed on each of CPython 3.10.20, 3.14.10t with sys.monitoring and 3.14.10t with settrace | `tests/debugpy/test_multiproc.py` |
| [gh-1959](https://github.com/microsoft/debugpy/issues/1959) | `test_inspect_children_dispatches_on_abc_not_concrete_type` (1) | `tests/debugpy/server/inspect/test_numeric.py` |
| [gh-1964](https://github.com/microsoft/debugpy/issues/1964) | `test_breakpoint_in_path_with_zip_segment` (4) | `tests/debugpy/test_breakpoints.py` |
| [gh-1997](https://github.com/microsoft/debugpy/issues/1997), [gh-2002](https://github.com/microsoft/debugpy/issues/2002) | `test_subprocess_module_launch` (3) | `tests/debugpy/test_multiproc.py` |
| [gh-2016](https://github.com/microsoft/debugpy/issues/2016) | both test functions (2) | `tests/tests/test_foreign_thread.py` |
| [gh-2072](https://github.com/microsoft/debugpy/issues/2072) | `test_partial_header_eof` (2) | `tests/debugpy/common/test_messaging.py` |
| [gh-2074](https://github.com/microsoft/debugpy/issues/2074) | `test_termination_policy_is_shared_by_launch_and_attach` (6) | `tests/tests/test_adapter_clients.py` |
| [gh-2098](https://github.com/microsoft/debugpy/issues/2098) | `test_terminate_debuggee_capability_advertised` (3), `test_terminate_debuggee_on_disconnect_for_attach` (4) | `tests/debugpy/test_disconnect.py` |
| [gh-2098](https://github.com/microsoft/debugpy/issues/2098) | `test_terminate_runs_application_cleanup` (12) | `tests/debugpy/test_terminate.py` |
| [gh-2100](https://github.com/microsoft/debugpy/issues/2100) | `test_step_generator_and_coroutine` (16) | `tests/debugpy/test_step.py` |
| [gh-2102](https://github.com/microsoft/debugpy/issues/2102) | `test_exit_status` (9), `test_systemexit_selection_preserves_exit_status` (3); these passed in the initial runs because they expected the unsigned value; see the [post-fix checks](#verification-follow-up-2026-12-07) | `tests/debugpy/test_shutdown.py` |
| [gh-2104](https://github.com/microsoft/debugpy/issues/2104) | `test_reattach` (8) | `tests/debugpy/test_attach.py` |

### debugpy2 issues filed from these runs

These issues record observed defects, capability gaps, or specific coverage gaps confirmed during the runs. Unverified reports were not filed as debugpy2 defects.

| Issue | Title | Found by | Status as of 2026-12-08 |
|---|---|---|---|
| [#351](https://github.com/microsoft/debugpy2/issues/351) | File targets crash with TypeError on CPython 3.12.0–3.12.5 (`runpy._get_code_from_file` signature changed in 3.12.6) | WSL2 run on CPython 3.12.3 | ⬜ Not done yet — open |
| [#352](https://github.com/microsoft/debugpy2/issues/352) | Test collection fails when test_attach_to_pid.py is collected first: importing tests.test_data.attach_import replaces tests.test_data | Running the existing tests | ⬜ Not done yet — open |
| [#353](https://github.com/microsoft/debugpy2/issues/353) | DAP sockets don't set TCP_NODELAY: ~40 ms stall between back-to-back messages on Linux (e.g. every `next` response → `stopped`) | [gh-2054](https://github.com/microsoft/debugpy/issues/2054) | ⬜ Not done yet — open, `needs-decision` |
| [#354](https://github.com/microsoft/debugpy2/issues/354) | `-c` and launch "code" targets run with `__name__ == "builtins"` instead of `"__main__"` (main block skipped, pickling fails) | [gh-2079](https://github.com/microsoft/debugpy/issues/2079) | ⬜ Not done yet — open, CLI failure re-confirmed |
| [#355](https://github.com/microsoft/debugpy2/issues/355) | POSIX launcher leaves the terminal's foreground process group on the exited debuggee (shell's terminal read fails with EIO) | [gh-2095](https://github.com/microsoft/debugpy/issues/2095) | ✅ Done — merged [#372](https://github.com/microsoft/debugpy2/pull/372), [fix verified](#additional-verification-2026-12-07) |
| [#356](https://github.com/microsoft/debugpy2/issues/356) | Windows: `exited` event's exitCode is unsigned 32-bit (4294967295 for sys.exit(-1)), outside DAP's int32 range | [gh-2102](https://github.com/microsoft/debugpy/issues/2102) | ✅ Done — fix [`47f1cde`](https://github.com/microsoft/debugpy2/commit/47f1cde67aeea53d1146fe964d33d2e1f51d33f7) [runtime-verified](#verification-follow-up-2026-12-07) |
| [#359](https://github.com/microsoft/debugpy2/issues/359) | Stdio adapter still logs to stderr and stops answering requests when the client doesn't read stderr | Found during the runs; upstream debugpy 1.8.22 behaves the same | ⬜ Not done yet — open |
| [#360](https://github.com/microsoft/debugpy2/issues/360) | `--wait-for-client` / `debugpy.wait_for_client()` can stay blocked when the client disconnects right after configurationDone | Found during the runs; debugpy2 only | ⬜ Not done yet — open |
| [#378](https://github.com/microsoft/debugpy2/issues/378) | Source-only `noDebug` module test can't import debugpy in `integratedTerminal` | [gh-342](https://github.com/microsoft/debugpy/issues/342), verified in the follow-up | ⬜ Not done yet — open |
| [#379](https://github.com/microsoft/debugpy2/issues/379) | In-process `debugpy.listen` fails instead of listening on unused loopback ports | [gh-1656](https://github.com/microsoft/debugpy/issues/1656); also blocks the [gh-2011](https://github.com/microsoft/debugpy/issues/2011) comparison | ⬜ Not done yet — open |
| [#380](https://github.com/microsoft/debugpy2/issues/380) | Support DAP attachment over a Unix-domain socket | [gh-1607](https://github.com/microsoft/debugpy/issues/1607) | ⬜ Not done yet — open |
| [#381](https://github.com/microsoft/debugpy2/issues/381) | Include the required `cwd` in terminal launch DAP requests | [debugpy#1915](https://github.com/microsoft/debugpy/pull/1915) | ⬜ Not done yet — open |
| [#382](https://github.com/microsoft/debugpy2/issues/382) | Allow stepping into a selected library with `justMyCode` enabled | [gh-1331](https://github.com/microsoft/debugpy/issues/1331), [gh-1553](https://github.com/microsoft/debugpy/issues/1553) (DAP only) | ⬜ Not done yet — open |
| [#383](https://github.com/microsoft/debugpy2/issues/383) | Provide a caller-controlled deadline or cancellation for `debugpy.connect` | [gh-549](https://github.com/microsoft/debugpy/issues/549) | ⬜ Not done yet — open |
| [#385](https://github.com/microsoft/debugpy2/issues/385) | Extend data breakpoints to module-global bindings | [gh-1291](https://github.com/microsoft/debugpy/issues/1291) | ⬜ Not done yet — open |
| [#386](https://github.com/microsoft/debugpy2/issues/386) | Expose live asyncio tasks and their stacks to DAP clients | [gh-1114](https://github.com/microsoft/debugpy/issues/1114): two named tasks were live in the evaluation but neither appeared in DAP `threads`, on either backend. | ⬜ Not done yet — open |
| [#387](https://github.com/microsoft/debugpy2/issues/387) | Track public release availability for validated ARM wheels | [gh-2082](https://github.com/microsoft/debugpy/issues/2082), [gh-1395](https://github.com/microsoft/debugpy/issues/1395): ARM wheels built and passed CI; public release availability is separate from [#24](https://github.com/microsoft/debugpy2/issues/24). | ⬜ Not done yet — open |
| [#388](https://github.com/microsoft/debugpy2/issues/388) | Expose chained exception causes in DAP `exceptionInfo` | [gh-1675](https://github.com/microsoft/debugpy/issues/1675): both backends omitted the cause from the DAP stack and exception response, although stderr displayed both exceptions. | ⬜ Not done yet — open |
| [#389](https://github.com/microsoft/debugpy2/issues/389) | Provide an exact-line option for line breakpoints | [gh-1367](https://github.com/microsoft/debugpy/issues/1367): the non-executable line was relocated on both backends; the exploratory `adjustLine: false` field is not a supported option. | ⬜ Not done yet — open |
| [#390](https://github.com/microsoft/debugpy2/issues/390) | Support opting into breakpoints during Debug Console evaluation | [gh-510](https://github.com/microsoft/debugpy/issues/510): REPL evaluation returned the helper's value without stopping; an ordinary call hit the same breakpoint on both backends. | ⬜ Not done yet — open |
| [#391](https://github.com/microsoft/debugpy2/issues/391) | Let variable presentation hide synthetic length and default object addresses | [gh-1581](https://github.com/microsoft/debugpy/issues/1581), [gh-1332](https://github.com/microsoft/debugpy/issues/1332): both values were still shown on both backends with the tested presentation settings. | ⬜ Not done yet — open |
| [#392](https://github.com/microsoft/debugpy2/issues/392) | Support opt-in rich representation for Debug Console results | [gh-1563](https://github.com/microsoft/debugpy/issues/1563): both backends used ordinary `repr`, not `_repr_html_` or `_repr_markdown_`. This did not test [gh-1346](https://github.com/microsoft/debugpy/issues/1346)'s `rich.print` substitution or editor rendering. | ⬜ Not done yet — open |
| [#393](https://github.com/microsoft/debugpy2/issues/393) | Avoid implicit dynamic attribute reads during variable inspection | [gh-1167](https://github.com/microsoft/debugpy/issues/1167): reading and expanding Locals caused two early `__getattr__` calls on each backend. The stand-in raised instead of blocking, so the original hang was not reproduced. | ⬜ Not done yet — open |
| [#394](https://github.com/microsoft/debugpy2/issues/394) | Honor DAP initialize locale for debugger diagnostics | [gh-727](https://github.com/microsoft/debugpy/issues/727): `en-US` and `ja-JP` received the same English diagnostic; a valid request still succeeded. | ⬜ Not done yet — open |
| [#395](https://github.com/microsoft/debugpy2/issues/395) | Allow selecting LLDB as the Linux legacy PID-attach backend | [debugpy#2052](https://github.com/microsoft/debugpy/pull/2052): public 1.8.22 accepted the option; debugpy2 rejected it before attaching. | ⬜ Not done yet — open |
| [#396](https://github.com/microsoft/debugpy2/issues/396) | Explicitly mark auto-attached child sessions as lifecycle-managed by the parent | [gh-1320](https://github.com/microsoft/debugpy/issues/1320): a real child attached and stopped on both backends, but `startDebugging` omitted `lifecycleManagedByParent`. | ⬜ Not done yet — open |
| [#397](https://github.com/microsoft/debugpy2/issues/397) | Allow a debug server to declare its source root independently of cwd | [gh-1130](https://github.com/microsoft/debugpy/issues/1130): server `configure(pathMappings=...)` was rejected; client-side path mapping hit the breakpoint. | ⬜ Not done yet — open |
| [#398](https://github.com/microsoft/debugpy2/issues/398) | Allow dictionary key ordering to be configured in Variables | [gh-317](https://github.com/microsoft/debugpy/issues/317): both backends returned insertion order; no supported override was found. | ⬜ Not done yet — open |
| [#399](https://github.com/microsoft/debugpy2/issues/399) | Support a configurable graceful stop signal for POSIX debug sessions | [gh-1818](https://github.com/microsoft/debugpy/issues/1818): real DAP launches rejected `onTerminate: "SIGTERM"` on Windows and Linux; default controls stopped normally. | ⬜ Not done yet — open |
| [#400](https://github.com/microsoft/debugpy2/issues/400) | Rank public properties ahead of private members in debugger completions | [gh-1303](https://github.com/microsoft/debugpy/issues/1303): `_private` preceded `bar`, with no `sortText` from either backend. | ⬜ Not done yet — open |
| [#401](https://github.com/microsoft/debugpy2/issues/401) | Support stopping at pytest failures without stopping for ordinary caught exceptions | [gh-1873](https://github.com/microsoft/debugpy/issues/1873): both backends finished a failing pytest run without stopping, including with `userUnhandled`. | ⬜ Not done yet — open |
| [#402](https://github.com/microsoft/debugpy2/issues/402) | Warn when pytest-cov disables settrace breakpoints | [gh-1304](https://github.com/microsoft/debugpy/issues/1304): a verified breakpoint was missed only on settrace with `--cov`; without coverage and on monitoring it was hit. | ⬜ Not done yet — open |
| [#403](https://github.com/microsoft/debugpy2/issues/403) | Provide or document a standalone terminal debugger client | [gh-1568](https://github.com/microsoft/debugpy/issues/1568): the CLI required a DAP endpoint and no terminal debugger prompt was available. | ⬜ Not done yet — open |
| [#404](https://github.com/microsoft/debugpy2/issues/404) | Expose the active debugger endpoint after API-based startup | [gh-1529](https://github.com/microsoft/debugpy/issues/1529), [debugpy#1540](https://github.com/microsoft/debugpy/pull/1540): the startup return value worked, but no public getter exposed the active endpoint afterward. | ⬜ Not done yet — open |
| [#405](https://github.com/microsoft/debugpy2/issues/405) | Support multiple independent debuggees on one DAP listen configuration | [gh-1501](https://github.com/microsoft/debugpy/issues/1501): the second independent debuggee got no DAP session. | ⬜ Not done yet — open |
| [#406](https://github.com/microsoft/debugpy2/issues/406) | Expose a compact array summary during Debug Console inspection | [gh-1409](https://github.com/microsoft/debugpy/issues/1409): a 100-by-100 NumPy array returned a 1,024-character preview without shape, dtype or min/max. | ⬜ Not done yet — open |
| [#407](https://github.com/microsoft/debugpy2/issues/407) | Provide configurable `rich.print` formatting for Debug Console results | [gh-1346](https://github.com/microsoft/debugpy/issues/1346): explicit `rich.print` wrote to stdout, but importing it did not change ordinary DAP expression results. | ⬜ Not done yet — open |
| [#408](https://github.com/microsoft/debugpy2/issues/408) | Unattached subprocess waits after its parent session has finalized | [gh-43](https://github.com/microsoft/debugpy/issues/43): the adapter accepted the late child, which did not reach user code within the observation window. | ⬜ Not done yet — open |
| [#409](https://github.com/microsoft/debugpy2/issues/409) | Add tracked PTY regression coverage for launcher wait-on-exit | [gh-73](https://github.com/microsoft/debugpy/issues/73): the prompt and non-TTY control worked in an audit-only probe. | ⬜ Not done yet — open |
| [#410](https://github.com/microsoft/debugpy2/issues/410) | Keep an exec-replaced debug session alive until its replacement attaches | [debugpy#2111](https://github.com/microsoft/debugpy/pull/2111): the parent terminated before `startDebugging`; the delayed replacement still hit its breakpoint when the test client accepted it explicitly. | ⬜ Not done yet — open |
| [#411](https://github.com/microsoft/debugpy2/issues/411) | Exercise debugpy2 CI from non-Latin checkout and installation paths | [gh-519](https://github.com/microsoft/debugpy/issues/519): 16 Unicode source-path cases passed, but the CI checkout or installation path itself was not varied. | ⬜ Not done yet — open |
| [#412](https://github.com/microsoft/debugpy2/issues/412) | Resolve installed console-script names in DAP launch | [gh-1311](https://github.com/microsoft/debugpy/issues/1311): the installed console entry point ran by name through `uv`, but DAP launch still required a file, module, or code target. | ⬜ Not done yet — open |
| [#413](https://github.com/microsoft/debugpy2/issues/413) | Follow Python console scripts started through `uv tool run` | [gh-1894](https://github.com/microsoft/debugpy/issues/1894): the isolated tool ran, but its debugged parent received no child attach notice. `pipx` was not tested. | ⬜ Not done yet — open |
| [#414](https://github.com/microsoft/debugpy2/issues/414) | Add full-suite CI coverage on Linux ARM64 | [gh-181](https://github.com/microsoft/debugpy/issues/181), [gh-182](https://github.com/microsoft/debugpy/issues/182): Linux wheel smoke and ARMv7 helper checks ran, not the full Linux ARM suite. | ⬜ Not done yet — open |
| [#415](https://github.com/microsoft/debugpy2/issues/415) | Let users prioritize tensor shape in Variables | [gh-1525](https://github.com/microsoft/debugpy/issues/1525): a real tensor's `shape` was last among 50 returned variables on both backends. | ⬜ Not done yet — open |
| [#416](https://github.com/microsoft/debugpy2/issues/416) | Streamlit Pool does not finish with subprocess auto-attach enabled | [gh-1342](https://github.com/microsoft/debugpy/issues/1342): all five worker sessions configured; the result rendered only in the controls. | ⬜ Not done yet — open |
| [#417](https://github.com/microsoft/debugpy2/issues/417) | Keep CLI listen attach usable after a port-readiness check | [gh-1308](https://github.com/microsoft/debugpy/issues/1308): a valid DAP client reset before initialization; normal attach controls passed. | ⬜ Not done yet — open |
| [#419](https://github.com/microsoft/debugpy2/issues/419) | Adapter startup fails when an obsolete `dataclasses` backport shadows the standard library | [gh-1951](https://github.com/microsoft/debugpy/issues/1951): exact startup error in both debuggers; debugpy2 passed without the backport. | ⬜ Not done yet — open |
| [#420](https://github.com/microsoft/debugpy2/issues/420) | Support Jupyter Debug Cell with debugpy2 in ipykernel | [gh-1593](https://github.com/microsoft/debugpy/issues/1593): a real notebook could run cells but could not initialize its debugger with debugpy2. | ⬜ Not done yet — open |
| [#421](https://github.com/microsoft/debugpy2/issues/421) | Allow a standalone Python breakpoint to start an editor debug session | [gh-1344](https://github.com/microsoft/debugpy/issues/1344): `PYTHONBREAKPOINT=debugpy.breakpoint` returned without attaching, as designed today. | ⬜ Not done yet — open |
| [#422](https://github.com/microsoft/debugpy2/issues/422) | Support Debug Console await for Playwright objects on the paused application's event loop | [gh-1355](https://github.com/microsoft/debugpy/issues/1355): Debug Console returned an explicit event-loop error while the async pytest test was stopped. The test continued and completed. | ⬜ Not done yet — open |
| [#423](https://github.com/microsoft/debugpy2/issues/423) | Windows external console does not clear with cls when redirectOutput is enabled | [gh-246](https://github.com/microsoft/debugpy/issues/246): redirected `cls` sent a form feed without erasing the buffer; the nonredirected control cleared it. | ⬜ Not done yet — open |
| [#424](https://github.com/microsoft/debugpy2/issues/424) | Integrated-terminal launch times out before a slow shell can start the launcher | [gh-1579](https://github.com/microsoft/debugpy/issues/1579): the Windows launcher reached the listener after it closed; the ready-terminal control completed. | ⬜ Not done yet — open |
| [#425](https://github.com/microsoft/debugpy2/issues/425) | Report the origin of a RecursionError when an asyncio stack reaches its limit | [gh-814](https://github.com/microsoft/debugpy/issues/814): monitoring logged stop-publication errors; settrace did not stop at the natural recursion limit. | ⬜ Not done yet — open |
| [#426](https://github.com/microsoft/debugpy2/issues/426) | Flask auto-attached reloader exits when startup calls debugpy.listen again | [gh-807](https://github.com/microsoft/debugpy/issues/807): the second `listen()` aborted the child on both backends; the guarded control reached its breakpoint and returned HTTP 200. | ⬜ Not done yet — open |
| [#427](https://github.com/microsoft/debugpy2/issues/427) | Odoo gevent worker does not open its listener under subprocess debugging | [gh-1277](https://github.com/microsoft/debugpy/issues/1277): the evented port refused connections after DAP configuration, with or without breakpoints. With auto-attach off, the same route returned HTTP 200. | ⬜ Not done yet — open |

### Reports opened after June

| Report | Title | Upstream | Status | Evidence and notes |
|---|---|---|---|---|
| [gh-2047](https://github.com/microsoft/debugpy/issues/2047) | No support for per-subpackage launch.json + in monorepo: debugger breaks imports that terminal run resolves | Open | ✅ Done for the explicit launch configuration | [Runtime-verified in VS Code](#platform-and-editor-boundaries): `api.main` stopped and ran with the requested `cwd` and `PYTHONPATH`. Nested configuration discovery was not tested. |
| [gh-2054](https://github.com/microsoft/debugpy/issues/2054) | pydevd_comm.py start_client() does not set TCP_NODELAY on the connections it opens | Open; fix [debugpy#2066](https://github.com/microsoft/debugpy/pull/2066) open | ⬜ Not done yet | Runtime-verified: [#353](https://github.com/microsoft/debugpy2/issues/353). |
| [gh-2071](https://github.com/microsoft/debugpy/issues/2071) | Adapter bootstrap fails with ConnectionRefusedError on WSL2 VirtioProxy or hostAddressLoopback | Open; fix [debugpy#2078](https://github.com/microsoft/debugpy/pull/2078) open | ❔ Unverified | The WSL2 NAT control passed. The reported callback failure needs a host with VirtioProxy or `hostAddressLoopback` enabled; WSL settings weren't changed. |
| [gh-2082](https://github.com/microsoft/debugpy/issues/2082) | Add Windows ARM64 wheels to the release pipeline | Open; [debugpy#2083](https://github.com/microsoft/debugpy/pull/2083) merged, unreleased | ⬜ Not done yet | Runtime-verified in CI: [#347](https://github.com/microsoft/debugpy2/pull/347) merged the wheel build and install checks ([#24](https://github.com/microsoft/debugpy2/issues/24)); public distribution remains [#387](https://github.com/microsoft/debugpy2/issues/387). |
| [gh-2100](https://github.com/microsoft/debugpy/issues/2100) | Step Out / Step Over never stops when the stepped function is left by an exception (sys.monitoring tracer, Python 3.12+) | Open; fix [debugpy#2101](https://github.com/microsoft/debugpy/pull/2101) open | ✅ Done | Runtime-verified; see [Scenario results](#scenario-results). |
| [gh-2104](https://github.com/microsoft/debugpy/issues/2104) | Adapter started by `--listen` exits when a client closes its socket before the `disconnect` response; the program can then never be attached to again | Open; fix [debugpy#2105](https://github.com/microsoft/debugpy/pull/2105) open | ✅ Done | Runtime-verified; see [Scenario results](#scenario-results). |
| [gh-2102](https://github.com/microsoft/debugpy/issues/2102) | `exited` event reports Windows exit codes as uint32, outside the int32 range of the DAP schema | Closed 2026-11-30 ([debugpy#2103](https://github.com/microsoft/debugpy/pull/2103), unreleased) | ✅ Done | [#356](https://github.com/microsoft/debugpy2/issues/356) fixed and [runtime-verified](#verification-follow-up-2026-12-07). |
| [gh-2098](https://github.com/microsoft/debugpy/issues/2098) | Bug: Stop action missing when attaching to debugpy (e.g. in VSCode) | Closed 2026-11-23 ([debugpy#2099](https://github.com/microsoft/debugpy/pull/2099), unreleased) | ✅ Done | Runtime-verified; see [Scenario results](#scenario-results). |
| [gh-2095](https://github.com/microsoft/debugpy/issues/2095) | Debugging to the end of a file causes the debug terminal to be killed | Closed 2026-11-24 ([debugpy#2096](https://github.com/microsoft/debugpy/pull/2096), unreleased) | ✅ Done | [#355](https://github.com/microsoft/debugpy2/issues/355) fixed by [#372](https://github.com/microsoft/debugpy2/pull/372) and [runtime-verified on WSL2](#additional-verification-2026-12-07). |
| [gh-2090](https://github.com/microsoft/debugpy/issues/2090) | [Bug] Windows test debugging fails with `Python Environments` extension disabled: legacy resolver drops `.exe` suffix from interpreter path | Closed 2026-11-02 as a duplicate | ➖ Not applicable | The report is about the VS Code extension's interpreter resolver, before debugpy starts. The reporter moved it to [microsoft/vscode-python-debugger#1136](https://github.com/microsoft/vscode-python-debugger/issues/1136). The Windows spawn control did not exercise that resolver. |
| [gh-2088](https://github.com/microsoft/debugpy/issues/2088) | Document stopAllThreadsOnSuspend launch option | Closed 2026-10-30 ([debugpy#2089](https://github.com/microsoft/debugpy/pull/2089), unreleased) | ✅ Done | [Runtime-verified in debugpy2](#verification-follow-up-2026-12-07) and [documented](docs/onboarding.md#per-thread-execution). VS Code's launch schema wasn't checked. |
| [gh-2079](https://github.com/microsoft/debugpy/issues/2079) | Code run with -c or a "code" launch gets \_\_name\_\_ == "builtins" instead of "\_\_main\_\_" | Closed 2026-10-06 ([debugpy#2080](https://github.com/microsoft/debugpy/pull/2080), unreleased) | ⬜ Not done yet | Reproduced at runtime: [#354](https://github.com/microsoft/debugpy2/issues/354); CLI re-run in the follow-up. |
| [gh-2074](https://github.com/microsoft/debugpy/issues/2074) | "onTerminate": "KeyboardInterrupt" is ignored on attach sessions | Closed 2026-09-22 ([debugpy#2075](https://github.com/microsoft/debugpy/pull/2075), unreleased) | ✅ Done | Runtime-verified: `test_termination_policy_is_shared_by_launch_and_attach` passed. |
| [gh-2072](https://github.com/microsoft/debugpy/issues/2072) | Adapter spins at 100% CPU when a peer disconnects in the middle of a message header | Closed 2026-09-21 ([debugpy#2073](https://github.com/microsoft/debugpy/pull/2073), unreleased) | ✅ Done | Runtime-verified: `test_partial_header_eof` passed. |
| [gh-2058](https://github.com/microsoft/debugpy/issues/2058) | Debugger breaks on internal `AttributeError: module 'sys' has no attribute 'real_prefix'` with "Raised Exceptions" enabled | Closed 2026-08-07 ([debugpy#2059](https://github.com/microsoft/debugpy/pull/2059), v1.8.22) | ✅ Done | Runtime-verified; see [Scenario results](#scenario-results). |
| [gh-2053](https://github.com/microsoft/debugpy/issues/2053) | Debugger hangs when inspecting LanceDBConnection object on Python 3.13 | Closed 2026-08-06 ([debugpy#2055](https://github.com/microsoft/debugpy/pull/2055), v1.8.22) | ✅ Done | [Runtime-verified](#follow-through-verification): expanded the real `LanceDBConnection` on CPython 3.13. |
| [gh-2048](https://github.com/microsoft/debugpy/issues/2048) | #debugpy becomes unresponsive after rapid breakpoint suspend/resume cycles in multithreaded Python programs | Closed 2026-10-08 ([debugpy#2081](https://github.com/microsoft/debugpy/pull/2081), unreleased) | ✅ Done on the reported version | [Runtime-verified](#follow-through-verification): CPython 3.11.9 on Windows completed rapid suspend/resume on two threads without hanging. See the separate 3.13.12 settrace limit. |

### Older reports the June audit didn't name

| Report | Title | Upstream | Status | Evidence and notes |
|---|---|---|---|---|
| [gh-1101](https://github.com/microsoft/debugpy/issues/1101) | Improve inline breakpoint experience to be similar to TypeScript's | Open | ✅ Done | Runtime-verified: DAP `breakpointLocations` ([#311](https://github.com/microsoft/debugpy2/pull/311)) tests passed. VS Code's inline-breakpoint UI wasn't checked. |
| [gh-1916](https://github.com/microsoft/debugpy/issues/1916) | debugpy ignores isolated mode (-I) | Closed 2026-08-12 ([debugpy#2050](https://github.com/microsoft/debugpy/pull/2050), v1.8.22) | ✅ Done | Runtime-verified: `test_cli_restricted_import_path_startup` passed (8). |
| [gh-1659](https://github.com/microsoft/debugpy/issues/1659) | `distutils` is deprecated and removed in Python 3.12 | Closed 2026-12-04 ([debugpy#2112](https://github.com/microsoft/debugpy/pull/2112)) | ➖ Not applicable | Source-backed: debugpy2 doesn't use `distutils`. |
| [gh-1968](https://github.com/microsoft/debugpy/issues/1968) | VS Code freezes during debug when trying to expand ciscoconfpase2 objects | Open | ✅ Done for DAP inspection | [Runtime-verified](#follow-through-verification): the reported nested `IOSCfgLine` expansion succeeded on both backends. |
| [gh-1479](https://github.com/microsoft/debugpy/issues/1479) | Can't expand Numpy array to view its elements | Open | ✅ Done | [Runtime-verified](#verification-follow-up-2026-12-07): DAP watch results expand; editor UI not checked. |
| [gh-1672](https://github.com/microsoft/debugpy/issues/1672) | Support 'evaluateName' for dataframe columns | Open | ✅ Done | [Runtime-verified](#verification-follow-up-2026-12-07) for DataFrame columns, via [#31](https://github.com/microsoft/debugpy2/issues/31). The other object types in the report weren't checked. |
| [gh-1857](https://github.com/microsoft/debugpy/issues/1857) | Allow modifying global variables from the variables panel | Open | ✅ Done | [Runtime-verified](#verification-follow-up-2026-12-07): setting a variable in the DAP Globals scope edits the actual global in launch and attach. |
| [gh-1331](https://github.com/microsoft/debugpy/issues/1331) | `justMyCode` is too broad, allow some chosen libraries and hide the rest | Open | ⬜ Not done yet | [Runtime-verified gap](#additional-verification-2026-12-07): Step In skipped the included library. [#382](https://github.com/microsoft/debugpy2/issues/382). |
| [gh-1328](https://github.com/microsoft/debugpy/issues/1328) | View thread state in debugger without breakpoints | Open | ✅ Done | [Runtime-verified](#additional-verification-2026-12-07): DAP returned a live worker's changing locals without stopping; editor UI not checked. |
| [gh-1754](https://github.com/microsoft/debugpy/issues/1754) | Visibility of user defined attributes in numpy ndarray subclasses | Open | ✅ Done | [Runtime-verified](#additional-verification-2026-12-07): DAP returned subclass attributes as direct children. |
| [gh-1777](https://github.com/microsoft/debugpy/issues/1777) | Please pass -Xfrozen_modules=off when debuging | Open | ✅ Done | [Runtime-verified](#additional-verification-2026-12-07) for terminal launch: `frozen_modules=off` took effect in the debuggee. Editor command not checked. |
| [gh-2011](https://github.com/microsoft/debugpy/issues/2011) | Problems resuming multiple threads if in_process_debug_adapter is True | Open | ⬜ Not done yet — workflow unavailable | [Runtime-verified](#additional-verification-2026-12-07): in-process startup failed. [#379](https://github.com/microsoft/debugpy2/issues/379) tracks the failure that prevents the resume check. |

The remaining 32 rows in this section were all open upstream at the snapshot.

| Report | Status | Verification and tracking |
|---|---|---|
| [gh-181](https://github.com/microsoft/debugpy/issues/181) — ARM64 CI and tests | ⬜ Not done yet — coverage gap | [#414](https://github.com/microsoft/debugpy2/issues/414): Windows/macOS ARM64 full tests and Linux ARM64 wheel smoke passed; the full suite had no Linux ARM64 job. |
| [gh-182](https://github.com/microsoft/debugpy/issues/182) — ARM CI and tests | ⬜ Not done yet — coverage gap | The ARMv7 helper passed under QEMU in [wheel CI](https://github.com/microsoft/debugpy2/actions/runs/47912830804). [#414](https://github.com/microsoft/debugpy2/issues/414) tracks Linux ARM64 full-suite coverage and the ARMv7 validation boundary; [#24](https://github.com/microsoft/debugpy2/issues/24) owns wheel validation. |
| [gh-183](https://github.com/microsoft/debugpy/issues/183) — Azure build for ARM64 | ✅ Done for CI builds | ARM64 builds and installed-wheel checks passed for Windows, Linux and macOS under [#347](https://github.com/microsoft/debugpy2/pull/347) and [#24](https://github.com/microsoft/debugpy2/issues/24). This is the GitHub Actions replacement for Azure CI, not evidence of a production release. |
| [gh-184](https://github.com/microsoft/debugpy/issues/184) — Azure build for ARM | ⬜ Not done yet — coverage gap | The ARMv7 helper is built and checked in GitHub Actions, but the verified run didn't build or install an ARMv7 wheel. [#24](https://github.com/microsoft/debugpy2/issues/24) owns wheel coverage and which combinations are supported. |
| [gh-1155](https://github.com/microsoft/debugpy/issues/1155) — caught exception in a decorator and context manager | ✅ Done | [Runtime-verified](#follow-through-verification) on both backends with an uncaught positive control. |
| [gh-1250](https://github.com/microsoft/debugpy/issues/1250) — `pexpect.spawn` delay | ✅ Done for the five-second symptom | [Runtime-verified](#follow-through-verification) on both Linux backends; small incremental cost remained. |
| [gh-1277](https://github.com/microsoft/debugpy/issues/1277) — Odoo/gevent worker breakpoints | ⬜ Not done yet | [Runtime-verified](#remote-wsl-linux-and-editor-follow-up): the Odoo 17 evented listener did not start with child auto-attach. [#427](https://github.com/microsoft/debugpy2/issues/427) tracks this failure. The original macOS devcontainer was not tested. |
| [gh-1340](https://github.com/microsoft/debugpy/issues/1340) — ParamSpec exception | ➖ Not applicable | The failing `typing_extensions` code path is for Python 3.8–3.9, below debugpy2's minimum. The [supported-Python control](#follow-through-verification) passed on both backends. |
| [gh-1346](https://github.com/microsoft/debugpy/issues/1346) — `rich.print` in Debug Console | ⬜ Not done yet — verified gap | [#407](https://github.com/microsoft/debugpy2/issues/407): ordinary REPL evaluation of a dictionary was unchanged after loading `rich`; calling `rich.print` explicitly wrote to stdout. [#392](https://github.com/microsoft/debugpy2/issues/392) covers a separate `_repr_*_` request. |
| [gh-1355](https://github.com/microsoft/debugpy/issues/1355) — VS Code, pytest and Playwright | ⬜ Not done yet — verified evaluation gap | [#422](https://github.com/microsoft/debugpy2/issues/422): on Windows, VS Code stopped a real async pytest/Firefox test at its navigation line. In Debug Console, `await page.goto(...)` returned an event-loop error instead of a result. Continue let the test record navigation events and pass. That is a capability gap, not a reproduction of the original macOS deadlock. |
| [gh-1396](https://github.com/microsoft/debugpy/issues/1396) — VS Code proposed API on Apple Silicon | ➖ Not applicable | The reported `portsAttributes` diagnostic comes from the VS Code extension host's proposed API check, not the Python debugger. The original macOS extension build was not run. |
| [gh-1410](https://github.com/microsoft/debugpy/issues/1410) — custom frame evaluation | ✅ Done for the tested evaluator | [Runtime-verified](#follow-through-verification): real PyTorch graph compilation and execution agreed with the direct control on both backends. The original `depyf` debugging setup was not tested. |
| [gh-1463](https://github.com/microsoft/debugpy/issues/1463) — attach to pythonnet host | ✅ Done for Windows PID attach | A real [embedded pythonnet host](#follow-through-verification) hit its breakpoint and completed the Python script. The later managed host shutdown was not clean. |
| [gh-1568](https://github.com/microsoft/debugpy/issues/1568) — pdb-style command-line debugging | ⬜ Not done yet — verified gap | [#403](https://github.com/microsoft/debugpy2/issues/403): the CLI requires `--listen` or `--connect`; the listen control ran without an interactive debugger prompt. |
| [gh-1579](https://github.com/microsoft/debugpy/issues/1579) — slow terminal startup | ⬜ Not done yet | [Runtime-verified on Windows](#additional-verification-2026-12-08): [#424](https://github.com/microsoft/debugpy2/issues/424). The cold launcher timed out; a launch in the ready terminal completed. The original macOS/WSL command-loss path remains untested. |
| [gh-1627](https://github.com/microsoft/debugpy/issues/1627) — standard library stepping | ✅ Done for the Python `datetime` source | On Linux CPython 3.12.3, with `justMyCode: false` and a cold import without test-environment import hooks, Step In stopped in the actual `datetime.py` module on both backends. This does not make native `math` functions Python-step targets. |
| [gh-1675](https://github.com/microsoft/debugpy/issues/1675) — chained exception stack | ⬜ Not done yet — reproduced | [#388](https://github.com/microsoft/debugpy2/issues/388): missing cause in DAP on both backends. |
| [gh-1679](https://github.com/microsoft/debugpy/issues/1679) — Werkzeug socket reload | ✅ Done for the standalone reloader on Windows | [Runtime-verified](#follow-through-verification): both backends served two generations with standalone Werkzeug 2.2.3 and no reported socket error. |
| [gh-1685](https://github.com/microsoft/debugpy/issues/1685) — Azure Functions breakpoint hang | ✅ Done for the tested local Functions app | [VS Code prelaunch, breakpoint, Variables, Step Over and Continue](#remote-wsl-linux-and-editor-follow-up) worked on supported Python. The reporter's app and Azure Functions extension task were not tested. |
| [gh-1749](https://github.com/microsoft/debugpy/issues/1749) — `listen` silently crashes | ❔ Unverified — blocked | The [isolated container control](#remote-wsl-linux-and-editor-follow-up) started a default `listen()` listener. It did not reproduce the reported Kubernetes/Bazel environment on unsupported Python 3.9. The in-process endpoint failure [#379](https://github.com/microsoft/debugpy2/issues/379) is separate. |
| [gh-1762](https://github.com/microsoft/debugpy/issues/1762) — pytest test fails under the debugger | ✅ Done for the tested Poetry project | Ran `poetry install`, selected its CPython 3.13.12 environment in VS Code and ran **Debug Test at Cursor**. It stopped in the test, confirmed the selected interpreter and debugpy2 import path after Continue, and passed. This used Windows and an isolated project, not the reporter's CrewAI project. |
| [gh-1788](https://github.com/microsoft/debugpy/issues/1788) — wxPython GTK3 rendering | ⬜ Not done yet for the reported CLI workflow | [#351](https://github.com/microsoft/debugpy2/issues/351) stops the demo before drawing on the reported Python 3.12.3. [The real demo matched both controls](#remote-wsl-linux-and-editor-follow-up) when launched as a module under Xvfb; the original compositor symptom remains unverified. |
| [gh-1820](https://github.com/microsoft/debugpy/issues/1820) — Zed PID and socket attach | ✅ Done for supported TCP attach | [Real Zed verified on Linux](#remote-wsl-linux-and-editor-follow-up). Direct TCP works; a second adapter does not forward TCP attach requests. Zed-specific PID attach on macOS ARM64 remains untested. |
| [gh-1853](https://github.com/microsoft/debugpy/issues/1853) — Nushell launch | ➖ Not applicable to debugpy2 | Reproduced in VS Code with Nushell 0.117.0 and a selected venv: the editor rendered a `cmd /C` command from the adapter's plain DAP argument array. Nushell rejected the Windows path escape before the launcher started. The same launch passed in PowerShell. [microsoft/vscode-python-debugger#647](https://github.com/microsoft/vscode-python-debugger/issues/647) tracks no-config Nushell integration. |
| [gh-1901](https://github.com/microsoft/debugpy/issues/1901) — wx event-loop warning | ➖ Not applicable | Source-backed: the warning is from the vendored pydevd `wx.EventLoop` input hook, which debugpy2 doesn't have. This does not establish wx GUI support ([gh-1788](https://github.com/microsoft/debugpy/issues/1788)). |
| [gh-1913](https://github.com/microsoft/debugpy/issues/1913) — alarm exception while stopped | ✅ Done on the reported Python version | [Runtime-verified](#follow-through-verification): all three CPython 3.10.18 modes and all six CPython 3.13.5 cells caught the alarm on Linux. |
| [gh-1951](https://github.com/microsoft/debugpy/issues/1951) — pytest attach at collection | ⬜ Not done yet — reproduced | [#419](https://github.com/microsoft/debugpy2/issues/419): the adapter hit the [same legacy `dataclasses` error](#follow-through-verification) as public debugpy 1.8.16 on CPython 3.12.3. |
| [gh-1952](https://github.com/microsoft/debugpy/issues/1952) — frozen-module warning and early exit | ⬜ Not done yet for the Python 3.12.3 workflow | The real Poky BitBake client exited with code 1 under debugpy2 before starting BitBake: [#351](https://github.com/microsoft/debugpy2/issues/351), not a frozen-module warning. On CPython 3.13.5 it parsed all 920 recipes and exited with code 0. A clean repeat started a daemon, but DAP saw only the client. A public 1.8.16 control attached to children but timed out; this does not establish the daemon's failure mode. |
| [gh-1967](https://github.com/microsoft/debugpy/issues/1967) — `PYTHONPATH` and Pydantic hang | ✅ Done for DAP launch | [Runtime-verified](#follow-through-verification) on Windows CPython 3.14.4: both backends ran the real import and validation and hit the breakpoint. |
| [gh-1969](https://github.com/microsoft/debugpy/issues/1969) — `npm:watch` types | ➖ Not applicable | Source-backed: the failing TypeScript test belongs to [microsoft/vscode-python-debugger](https://github.com/microsoft/vscode-python-debugger). An upstream maintainer confirmed it is an extension build error, not a Python debugger error. |
| [gh-1985](https://github.com/microsoft/debugpy/issues/1985) — PySide6 QThread dummy-thread teardown | ✅ Done for the teardown symptom | [Runtime-verified](#follow-through-verification): real QThread breakpoint, closed HTTP response and clean join on both backends. |
| [gh-2022](https://github.com/microsoft/debugpy/issues/2022) — debugger not working | ✅ Done for a plain Windows file launch | VS Code 1.148.0 with the debugpy2 adapter stopped on the one-line `print`, continued and displayed the expected output without a timeout. The report did not give a launch configuration or adapter log, so this verifies only the plain launch. |

### Upstream pull requests

The 21 open microsoft/debugpy pull requests and the 33 merged since the June audit (17 released in v1.8.22, 16 unreleased). They aren't counted in the report totals above. Totals: ✅ 29 Done for the stated scope, ➖ 17 Not applicable, ⬜ 7 confirmed gaps, ❔ 1 unverified.

| Pull request | State | Title | Status | Notes |
|---|---|---|---|---|
| [debugpy#2112](https://github.com/microsoft/debugpy/pull/2112) | Merged 2026-12-04, unreleased | Stop importing distutils, which Python 3.12 removed | ➖ Not applicable | Closes [gh-1659](https://github.com/microsoft/debugpy/issues/1659); debugpy2 doesn't use `distutils`. |
| [debugpy#2111](https://github.com/microsoft/debugpy/pull/2111) | Open | Keep a replaced process's session until its replacement attaches | ⬜ Not done yet | [#410](https://github.com/microsoft/debugpy2/issues/410): Linux sent `terminated` before `startDebugging` and before the delayed replacement attach. A test client that explicitly accepted the replacement reached its breakpoint in the same PID. This did not run [gh-1952](https://github.com/microsoft/debugpy/issues/1952)'s BitBake case. |
| [debugpy#2109](https://github.com/microsoft/debugpy/pull/2109) | Open | Warn instead of exiting when the adapter endpoints file can't be written | ✅ Done | [gh-1866](https://github.com/microsoft/debugpy/issues/1866) |
| [debugpy#2108](https://github.com/microsoft/debugpy/pull/2108) | Merged, unreleased | Move PR validation from Azure Pipelines to GitHub Actions | ➖ Not applicable | Upstream CI (compare [gh-1350](https://github.com/microsoft/debugpy/issues/1350)). |
| [debugpy#2107](https://github.com/microsoft/debugpy/pull/2107) | Merged, unreleased | Fix frame evaluator function-pointer types | ➖ Not applicable | debugpy2 has no frame evaluator. |
| [debugpy#2106](https://github.com/microsoft/debugpy/pull/2106) | Open | Fix subprocess patching for scripts run through a python shebang | ✅ Done | [gh-1929](https://github.com/microsoft/debugpy/issues/1929) |
| [debugpy#2105](https://github.com/microsoft/debugpy/pull/2105) | Open | Handle clients that close before the disconnect response | ✅ Done | [gh-2104](https://github.com/microsoft/debugpy/issues/2104) |
| [debugpy#2103](https://github.com/microsoft/debugpy/pull/2103) | Merged, unreleased | Report Windows exit codes as int32 in the "exited" event | ✅ Done | [#356](https://github.com/microsoft/debugpy2/issues/356) fixed and [runtime-verified](#verification-follow-up-2026-12-07) for [gh-2102](https://github.com/microsoft/debugpy/issues/2102). |
| [debugpy#2101](https://github.com/microsoft/debugpy/pull/2101) | Open | Stop a step whose frame is left by an exception (sys.monitoring) | ✅ Done | [gh-2100](https://github.com/microsoft/debugpy/issues/2100) |
| [debugpy#2099](https://github.com/microsoft/debugpy/pull/2099) | Merged, unreleased | Fix the `supportTerminateDebuggee` capability advertised by debugpy | ✅ Done | [gh-2098](https://github.com/microsoft/debugpy/issues/2098) |
| [debugpy#2097](https://github.com/microsoft/debugpy/pull/2097) | Open | Don't apply debugpy.configure() properties when the call fails | ✅ Done | Runtime-verified at [`bdc7798`](https://github.com/microsoft/debugpy2/commit/bdc7798c90693fc42d5e7dbbd606130772f20c98), Windows CPython 3.13.12: invalid `subProcess` rejected the whole call, leaving `qt` and `subProcess` unchanged; the valid control applied both. |
| [debugpy#2096](https://github.com/microsoft/debugpy/pull/2096) | Merged, unreleased | Restore foreground process group when the debuggee exits | ✅ Done | [gh-2095](https://github.com/microsoft/debugpy/issues/2095), [#355](https://github.com/microsoft/debugpy2/issues/355), [fix verified](#additional-verification-2026-12-07). |
| [debugpy#2094](https://github.com/microsoft/debugpy/pull/2094) | Merged, unreleased | Support PEP 810 lazy imports (Python 3.15) | ✅ Done | [#292](https://github.com/microsoft/debugpy2/issues/292) ported the relevant coverage; debugpy2's lazy-import tests passed on CPython 3.15.0b2. |
| [debugpy#2092](https://github.com/microsoft/debugpy/pull/2092) | Open | Bump the python-test-dependencies group across 1 directory with 2 updates | ➖ Not applicable | Upstream dependency update. |
| [debugpy#2089](https://github.com/microsoft/debugpy/pull/2089) | Merged, unreleased | Document thread suspension and stepping options | ✅ Done | [gh-2088](https://github.com/microsoft/debugpy/issues/2088): the debugpy2 options are documented and [runtime-verified](#verification-follow-up-2026-12-07). |
| [debugpy#2086](https://github.com/microsoft/debugpy/pull/2086) | Merged, unreleased | Don't treat directories such as archive.zip_ as zip files | ✅ Done | [gh-1964](https://github.com/microsoft/debugpy/issues/1964) |
| [debugpy#2085](https://github.com/microsoft/debugpy/pull/2085) | Open | Restore process creation functions in pydevd.stoptrace() | ✅ Done for the post-detach launch behavior | [gh-2014](https://github.com/microsoft/debugpy/issues/2014): after a real Windows socket detach the same process started a Python child and collected its stdout. debugpy2 does not provide `pydevd.stoptrace()`. |
| [debugpy#2084](https://github.com/microsoft/debugpy/pull/2084) | Merged, unreleased | Bump the python-test-dependencies group across 1 directory with 4 updates | ➖ Not applicable | Upstream dependency update. |
| [debugpy#2083](https://github.com/microsoft/debugpy/pull/2083) | Merged, unreleased | Add Windows ARM64 wheel builds and native debugger helpers | ✅ Done for CI builds | [#347](https://github.com/microsoft/debugpy2/pull/347) merged; the Windows ARM64 binary, wheel and install jobs passed. [#387](https://github.com/microsoft/debugpy2/issues/387) tracks public availability separately. |
| [debugpy#2081](https://github.com/microsoft/debugpy/pull/2081) | Merged, unreleased | Fix hang after rapid continue with multiple threads | ✅ Done on the reported version | [gh-2048](https://github.com/microsoft/debugpy/issues/2048): 3.11.9 settrace completed all 16 cycles; see the [3.13.12 caveat](#follow-through-verification). |
| [debugpy#2080](https://github.com/microsoft/debugpy/pull/2080) | Merged, unreleased | Run -c code as the \_\_main\_\_ module | ⬜ Not done yet | [gh-2079](https://github.com/microsoft/debugpy/issues/2079), [#354](https://github.com/microsoft/debugpy2/issues/354) |
| [debugpy#2078](https://github.com/microsoft/debugpy/pull/2078) | Open | Retry refused adapter callback connections | ❔ Unverified | [gh-2071](https://github.com/microsoft/debugpy/issues/2071) (blocked here). |
| [debugpy#2077](https://github.com/microsoft/debugpy/pull/2077) | Merged, unreleased | Skip the value of an overridden DEBUGPY_EXTRA_ARGV switch | ✅ Done | Runtime-verified at [`bdc7798`](https://github.com/microsoft/debugpy2/commit/bdc7798c90693fc42d5e7dbbd606130772f20c98), Windows CPython 3.13.12, default monitoring: CLI `--connect` and `--listen` overrode the same switch in `DEBUGPY_EXTRA_ARGV`, ran the intended `-m` module as `__main__`, and preserved its argv. Base feature: [#193](https://github.com/microsoft/debugpy2/issues/193). |
| [debugpy#2075](https://github.com/microsoft/debugpy/pull/2075) | Merged, unreleased | Fix onTerminate being ignored on attach sessions | ✅ Done | [gh-2074](https://github.com/microsoft/debugpy/issues/2074) |
| [debugpy#2073](https://github.com/microsoft/debugpy/pull/2073) | Merged, unreleased | Fix busy loop when a peer disconnects in the middle of a message header | ✅ Done | [gh-2072](https://github.com/microsoft/debugpy/issues/2072) |
| [debugpy#2070](https://github.com/microsoft/debugpy/pull/2070) | Open | Use non-deprecated wx GUI event loop | ➖ Not applicable | Changes a vendored pydevd input hook that debugpy2 doesn't have. [gh-1901](https://github.com/microsoft/debugpy/issues/1901). |
| [debugpy#2069](https://github.com/microsoft/debugpy/pull/2069) | Merged, v1.8.22 | Add python 3.15 to tests | ➖ Not applicable | Upstream test matrix. |
| [debugpy#2068](https://github.com/microsoft/debugpy/pull/2068) | Open | Document Python configuration for embedded hosts | ✅ Done | [gh-1097](https://github.com/microsoft/debugpy/issues/1097) (source-backed, June §2). |
| [debugpy#2067](https://github.com/microsoft/debugpy/pull/2067) | Open | Bump the github-actions group across 1 directory with 6 updates | ➖ Not applicable | Upstream CI update. |
| [debugpy#2066](https://github.com/microsoft/debugpy/pull/2066) | Open | Set TCP_NODELAY on pydevd client connections | ⬜ Not done yet | [gh-2054](https://github.com/microsoft/debugpy/issues/2054), [#353](https://github.com/microsoft/debugpy2/issues/353) |
| [debugpy#2065](https://github.com/microsoft/debugpy/pull/2065) | Open | Check against sys.executable when determining if we should instrument subprocess | ✅ Done for the tested invocation | On Linux, the parent and child both ran through a Python symlink named `owned-interpreter`. The subprocess attached automatically and hit its breakpoint. |
| [debugpy#2063](https://github.com/microsoft/debugpy/pull/2063) | Merged, v1.8.22 | Pin GitHub Actions to full-length commit SHAs | ➖ Not applicable | Upstream CI. |
| [debugpy#2062](https://github.com/microsoft/debugpy/pull/2062) | Merged, v1.8.22 | Add debugpy release agent | ➖ Not applicable | Upstream tooling. |
| [debugpy#2061](https://github.com/microsoft/debugpy/pull/2061) | Merged, v1.8.22 | Fix thread identity when the first traced call is another thread's is_alive() | ✅ Done | `test_cross_thread_is_alive_identity` verified the calling thread's identity in three DAP cases across both backends. |
| [debugpy#2060](https://github.com/microsoft/debugpy/pull/2060) | Merged, v1.8.22 | Populate hitBreakpointIds in the DAP stopped event | ✅ Done | [gh-1366](https://github.com/microsoft/debugpy/issues/1366): 12 line cases verified IDs and no reuse on later stops. Six function cases verified IDs on both backends; six Django/Jinja cases verified template IDs on monitoring. |
| [debugpy#2059](https://github.com/microsoft/debugpy/pull/2059) | Merged, v1.8.22 | Avoid exceptions in environment diagnostics | ✅ Done | [gh-2058](https://github.com/microsoft/debugpy/issues/2058) |
| [debugpy#2056](https://github.com/microsoft/debugpy/pull/2056) | Merged, v1.8.22 | Fix duplicate stopped event when two threads hit a breakpoint at once | ✅ Done | `test_concurrent_breakpoint_single_stop` passed three launch/attach cases across both backends. |
| [debugpy#2055](https://github.com/microsoft/debugpy/pull/2055) | Merged, v1.8.22 | Fix debugger hang when expanding objects with blocking property getters ([#2053](https://github.com/microsoft/debugpy/issues/2053)) | ✅ Done | [gh-2053](https://github.com/microsoft/debugpy/issues/2053): the blocking stand-ins and actual LanceDB expansion passed on Python 3.13. |
| [debugpy#2052](https://github.com/microsoft/debugpy/pull/2052) | Merged, v1.8.22 | Add lldb attach-to-PID option for debugpy on Linux | ⬜ Not done yet | [#395](https://github.com/microsoft/debugpy2/issues/395): public 1.8.22 accepted `--linux-attach-prefer-lldb`; debugpy2 rejected it with exit 2. No live LLDB/GDB comparison was run. |
| [debugpy#2051](https://github.com/microsoft/debugpy/pull/2051) | Merged, v1.8.22 | Return the endpoint from listen() with the in-process adapter | ⬜ Not done yet | [gh-1656](https://github.com/microsoft/debugpy/issues/1656): [#379](https://github.com/microsoft/debugpy2/issues/379) records the [real endpoint failure](#additional-verification-2026-12-07). |
| [debugpy#2050](https://github.com/microsoft/debugpy/pull/2050) | Merged, v1.8.22 | Respect isolated mode when patching sys.path | ✅ Done | [gh-1916](https://github.com/microsoft/debugpy/issues/1916) |
| [debugpy#2049](https://github.com/microsoft/debugpy/pull/2049) | Merged, v1.8.22 | Fix race between adapter connection publication and session attachment | ✅ Done for the tested adapter ordering | The internal adapter race test attached just after connection publication and verified that classification did not close the live channel. A paired end-to-end DAP race was not run. |
| [debugpy#2045](https://github.com/microsoft/debugpy/pull/2045) | Merged, v1.8.22 | Pin secure test dependency floors and drop EOL Python 3.9/3.8 | ➖ Not applicable | Upstream dependencies. |
| [debugpy#2044](https://github.com/microsoft/debugpy/pull/2044) | Merged, v1.8.22 | Update vendored pydevd 3.4.1 -> 3.5.0 (maintenance refresh) | ➖ Not applicable | debugpy2 doesn't vendor pydevd. |
| [debugpy#2041](https://github.com/microsoft/debugpy/pull/2041) | Merged, v1.8.22 | Add Dependabot configuration for pip and GitHub Actions | ➖ Not applicable | Upstream repository configuration. |
| [debugpy#1996](https://github.com/microsoft/debugpy/pull/1996) | Merged, v1.8.22 | Add trigger_exception_handler() for post-mortem debugging of caught exceptions | ✅ Done | debugpy2's post-mortem API [#29](https://github.com/microsoft/debugpy2/issues/29) passed its DAP tests for [gh-1970](https://github.com/microsoft/debugpy/issues/1970) and [gh-1530](https://github.com/microsoft/debugpy/issues/1530). |
| [debugpy#1961](https://github.com/microsoft/debugpy/pull/1961) | Open | Resolve generic collections | ✅ Done | [gh-1959](https://github.com/microsoft/debugpy/issues/1959) |
| [debugpy#1915](https://github.com/microsoft/debugpy/pull/1915) | Open | dap: Ensure cwd is present in runInTerminal request | ⬜ Not done yet | Runtime-verified at [`bdc7798`](https://github.com/microsoft/debugpy2/commit/bdc7798c90693fc42d5e7dbbd606130772f20c98), Windows CPython 3.13.12, default monitoring: module launch without a `cwd` omitted `runInTerminal.cwd` in both terminal modes; both explicit-path controls passed. [#381](https://github.com/microsoft/debugpy2/issues/381). |
| [debugpy#1892](https://github.com/microsoft/debugpy/pull/1892) | Open | Do not write to stdout on debugging | ➖ Not applicable | Source-backed: this changes a vendored pydevd Matplotlib interactivity print; debugpy2's GUI event pump has no corresponding toggle or print. |
| [debugpy#1637](https://github.com/microsoft/debugpy/pull/1637) | Merged, v1.8.22 | Add more typing to debugpy and switch to 'standard' type checking mode | ➖ Not applicable | Upstream typing. |
| [debugpy#1586](https://github.com/microsoft/debugpy/pull/1586) | Open | Allow using pydevd as a regular dependency. | ➖ Not applicable | debugpy2 doesn't use pydevd. |
| [debugpy#1555](https://github.com/microsoft/debugpy/pull/1555) | Open | fixed 'PathDistribution' object has no attribute 'name' | ✅ Done | A real launch with nameless distribution metadata on `PYTHONPATH` hit its breakpoint without the `.name` diagnostic. Related: [gh-1521](https://github.com/microsoft/debugpy/issues/1521). |
| [debugpy#1540](https://github.com/microsoft/debugpy/pull/1540) | Open | Add connected_endpoint() and listenin_endpoint() api methods | ⬜ Not done yet | [#404](https://github.com/microsoft/debugpy2/issues/404): [real API startup](#follow-through-verification) returned its endpoint, but there was no public getter afterward. Related to [gh-1529](https://github.com/microsoft/debugpy/issues/1529). |
| [debugpy#1515](https://github.com/microsoft/debugpy/pull/1515) | Open | Spelling | ➖ Not applicable | Upstream text changes. |

### Reconciliation notes

- Open upstream issues: 208 on 2026-12-03 and 207 at this snapshot; [gh-1659](https://github.com/microsoft/debugpy/issues/1659) closed on 2026-12-04 ([debugpy#2112](https://github.com/microsoft/debugpy/pull/2112)).
- Of the 164 reports the June audit named, 159 are still open. Five were closed as completed: [gh-1220](https://github.com/microsoft/debugpy/issues/1220) (2026-10-08), [gh-1521](https://github.com/microsoft/debugpy/issues/1521) (2026-08-12), [gh-1656](https://github.com/microsoft/debugpy/issues/1656) (2026-08-10), [gh-1958](https://github.com/microsoft/debugpy/issues/1958) (2026-11-18) and [gh-1964](https://github.com/microsoft/debugpy/issues/1964) (2026-10-19).
- Ten June-named reports have a reopen event in their history (11 events; [gh-1767](https://github.com/microsoft/debugpy/issues/1767) was reopened twice). All of them predate the June audit.
- Upstream debugpy v1.8.22 was released on 2026-09-15. 16 of the merged pull requests above are unreleased.
- June's own counts are kept as recorded: its summary says 18 product fixes while §1 lists 19, §5 lists [gh-1271](https://github.com/microsoft/debugpy/issues/1271) twice (24 distinct reports), and §7 lists 38 reports while the summary says 37. This refresh counts distinct reports.

---

## June 2026 audit (snapshot)

_Recorded on 2026-06-24 in [`72d0fab`](https://github.com/microsoft/debugpy2/commit/72d0fabb98a7f5921321facf08caede9c5db9de7). The text is as recorded apart from clickable GitHub references and dated status notes._

We went through all the open issues on debugpy, and looked at them through the lens of debugpy2. Here is the result.


### Summary

> **2026-12-04 status:** These are June's counts, kept as recorded. For current totals, see [Progress](#progress).

| Resolution | Count | What it means |
|---|---|---|
| **Product code fix** | 18 | Actual change to debugpy2 source (most with RED/GREEN regression test) |
| **Documentation fix** | 4 | Doc/typo corrections committed in-repo |
| **Already-correct + new regression test** | ~10 | debugpy2 was already correct by design; locked it in with a test |
| **Already-correct (existing coverage / by design)** | ~15 | No change needed; existing tests/architecture already cover it |
| **N/A — pydevd-internal** | ~20 | Bug lives in pydevd internals debugpy2 doesn't use; architecturally immune |
| **Not-actionable** | ~31 | Client-side (VS Code/VS2022), environment/network, or needs-repro |
| **Feature-deferred** | 37 | Genuine new-feature requests, out of scope for triage |
| **Infra-deferred** | 5 | CI/pipeline work (ADO→GHA, path-locale matrix) |

All 153 leaves + 11 sub-epics + the top-level epic are **closed**, committed, and pushed (HEAD [`60b2fb7`](https://github.com/microsoft/debugpy2/commit/60b2fb760976f8ab9f013f97fcf79c169ea8f1d3)).

---

### 1. Product code fixes (debugpy2 source changed)

> **Refresh status:** ⬜ Not done yet: [gh-1656](https://github.com/microsoft/debugpy/issues/1656) → [#379](https://github.com/microsoft/debugpy2/issues/379) ([real in-process startup failed](#additional-verification-2026-12-07) despite the mocked pass), and [gh-1529](https://github.com/microsoft/debugpy/issues/1529) → [#404](https://github.com/microsoft/debugpy2/issues/404) (the [API startup return value](#follow-through-verification) does not let another caller discover the active endpoint). ✅ Done: the other 17 reports for the scope of their checks. For [gh-1365](https://github.com/microsoft/debugpy/issues/1365), real [PID attach with PEP 690 enabled](#remote-wsl-linux-and-editor-follow-up) passed on Cinder. For [gh-1521](https://github.com/microsoft/debugpy/issues/1521), a real launch with nameless package metadata produced no `.name` diagnostic on supported Python; the original 3.9 wasn't run. Both [gh-1656](https://github.com/microsoft/debugpy/issues/1656) and [gh-1521](https://github.com/microsoft/debugpy/issues/1521) were closed upstream in August.

| GH | Title | How it was fixed |
|---|---|---|
| [gh-1499](https://github.com/microsoft/debugpy/issues/1499) | `__file__` is relative with relative `program`+`cwd` | cli.py `run_file()` now `os.path.abspath()`-es the target before `runpy.run_path` (matches CPython CLI). Regression test in test_run.py. |
| [gh-1310](https://github.com/microsoft/debugpy/issues/1310) | Variables pane freezes on high-dim numpy arrays | inspect/repr.py builds reprs incrementally via `ReprBuilder` and truncates at `max_length`; arrays exposed as paged `indexedVariables`. |
| [gh-1494](https://github.com/microsoft/debugpy/issues/1494) | Locals hang for large tensors | Same fix as [gh-1310](https://github.com/microsoft/debugpy/issues/1310) (bounded array repr + indexed paging). |
| [gh-1193](https://github.com/microsoft/debugpy/issues/1193) | py2 subprocess crashes with SyntaxError | Injected bootstrap no longer breaks an inherited-PYTHONPATH py2 child (3.9+ only); robustness fix + regression test. |
| [gh-1242](https://github.com/microsoft/debugpy/issues/1242) | pytest collection ImportError in package matrix | Structurally gone (no vendored pydevd); test-isolation fix. |
| [gh-1656](https://github.com/microsoft/debugpy/issues/1656) | `listen(in_process_debug_adapter=True)` returned `None` | Now returns the `(host, port)` `Endpoint`. |
| [gh-1529](https://github.com/microsoft/debugpy/issues/1529) | No API to get active endpoint for reconnect | `connect()` now returns its `Endpoint` (api.py), parallel to the [gh-1656](https://github.com/microsoft/debugpy/issues/1656) fix. |
| [gh-1886](https://github.com/microsoft/debugpy/issues/1886) | No CLI flag for `justMyCode` | Added `justMyCode` to the canonical `_config` schema in server/api.py so `--configure-justMyCode` flows end-to-end. |
| [gh-1819](https://github.com/microsoft/debugpy/issues/1819) | Copy-Value truncates large values | `evaluate_request` (_inspection.py) uses a 1 MB `max_length` for `context==clipboard`. |
| [gh-2016](https://github.com/microsoft/debugpy/issues/2016) | `_DummyThread` teardown crash on 3.13+ | Added `frames._current_python_thread()` (non-dummy `_ForeignThread` stand-in); regression test test_foreign_thread.py. |
| [gh-1884](https://github.com/microsoft/debugpy/issues/1884) | Memory leak with `asyncio.create_subprocess_shell` | `Thread._all` registry now prunes terminated threads. |
| [gh-1521](https://github.com/microsoft/debugpy/issues/1521) | `AttributeError` log noise on 3.9 (`Distribution.name`) | common/log.py switched to `pkg.metadata['Name']`. |
| [gh-1406](https://github.com/microsoft/debugpy/issues/1406) | `IORedirector` not IOBase-compatible (`with sys.stdout:`) | `_RedirectToOutputEvent` (server/adapters/_core.py) gained context-manager/IOBase methods. |
| [gh-1365](https://github.com/microsoft/debugpy/issues/1365) | attach-to-pid fails with PEP 690 lazy imports | Injection no longer removes `script_dir` before the deferred import resolves. |
| [gh-1236](https://github.com/microsoft/debugpy/issues/1236) | Comprehensions in debug console can't see locals | `StackFrame.evaluate` (frames.py) merges locals into eval globals so nested scopes resolve. |
| [gh-1377](https://github.com/microsoft/debugpy/issues/1377) | Show process names in debugger | `debugpyServerInfo` reports `processName`; adapter labels children `Name [pid]`. |
| [gh-1085](https://github.com/microsoft/debugpy/issues/1085) | Scopes response lacks source/line metadata | `Scope.__getstate__` (server/eval.py) adds `source`/`line`/`endLine` for the local scope. |
| [gh-460](https://github.com/microsoft/debugpy/issues/460) | | Added 3 regression tests in test_api.py confirming the @_starts_debugging guard raises RuntimeError on a second listen()/connect()/configure(). |
| [gh-286](https://github.com/microsoft/debugpy/issues/286) | | Added arch-selection tests in test_attach_to_pid.py verifying _get_native_library() picks the host-correct injection lib and never an i386/x86 lib for 64-bit hosts. |

### 2. Documentation fixes

> **2026-12-04 status:** ✅ Done, all 4, source-backed (checked in current source, not run): CONTRIBUTING.md says `tox --develop`, public_api.py documents `configure(python=...)`, CONTEXT.md has the two mermaid sequence diagrams, and cli.py documents directory and zip targets.

- **[gh-1898](https://github.com/microsoft/debugpy/issues/1898)** — corrected `tox --developer` → `tox --develop` in CONTRIBUTING.md.
- **[gh-1097](https://github.com/microsoft/debugpy/issues/1097)** — documented the `configure(python=...)` property in public_api.py.
- **[gh-176](https://github.com/microsoft/debugpy/issues/176)** — Added two mermaid sequence diagrams (launch handshake + attach-by-pid) to CONTEXT.md.
- **[gh-268](https://github.com/microsoft/debugpy/issues/268)** — Documented directory/zip-target support in cli.py.

### 3. Already-correct by design — new regression test added

> **Refresh status:** ✅ Done: the 10 reports in the first bullet, runtime-verified (their tests passed), and [gh-165](https://github.com/microsoft/debugpy/issues/165) for [modern package-entry-point discovery under pytest](#follow-through-verification). [gh-1929](https://github.com/microsoft/debugpy/issues/1929)'s test skipped on Windows but passed on WSL2. Upstream closed [gh-1964](https://github.com/microsoft/debugpy/issues/1964) on 2026-10-19 ([debugpy#2086](https://github.com/microsoft/debugpy/pull/2086)). ⬜ Not done yet: [gh-43](https://github.com/microsoft/debugpy/issues/43) → [#408](https://github.com/microsoft/debugpy2/issues/408) ([reproduced after parent finalization](#follow-through-verification)). ➖ Not applicable: [gh-171](https://github.com/microsoft/debugpy/issues/171) concerns legacy `ptvsd` attach on Python 2.7/3.7 and a background `pydevd` thread. debugpy2 does not ship that code or support those interpreters. This is not a verdict on modern Ctrl+C handling.

These behaviors were already right in debugpy2 (no pydevd defect); a test was added to lock them in:

- **[gh-1964](https://github.com/microsoft/debugpy/issues/1964)** (`.zip_` path segment), **[gh-1929](https://github.com/microsoft/debugpy/issues/1929)** (shebang subprocess), **[gh-1887](https://github.com/microsoft/debugpy/issues/1887)** (user `io.py` shadowing stdlib), **[gh-1854](https://github.com/microsoft/debugpy/issues/1854)** (refcount inflation), **[gh-1866](https://github.com/microsoft/debugpy/issues/1866)** (stale `DEBUGPY_ADAPTER_ENDPOINTS` reported clearly), **[gh-1366](https://github.com/microsoft/debugpy/issues/1366)** (`hitBreakpointIds`), **[gh-1326](https://github.com/microsoft/debugpy/issues/1326)** (logpoint `{x=}` f-string form), **[gh-1959](https://github.com/microsoft/debugpy/issues/1959)** (`collections.abc`-based resolver), **[gh-1486](https://github.com/microsoft/debugpy/issues/1486)** (comprehension stepping — immune, test only), **[gh-1248](https://github.com/microsoft/debugpy/issues/1248)** (User Uncaught false positive on caught import — immune, test only).
- **[gh-43](https://github.com/microsoft/debugpy/issues/43)**
- **[gh-165](https://github.com/microsoft/debugpy/issues/165)**
- **[gh-171](https://github.com/microsoft/debugpy/issues/171)**

### 4. Already-correct — covered by existing tests / architecture

> **Refresh status:** ✅ Done for the scope below: 12 reports. ⬜ Not done yet: [gh-1553](https://github.com/microsoft/debugpy/issues/1553) → [#382](https://github.com/microsoft/debugpy2/issues/382) ([DAP library-include gap](#additional-verification-2026-12-07)), [gh-1308](https://github.com/microsoft/debugpy/issues/1308) → [#417](https://github.com/microsoft/debugpy2/issues/417) ([CLI listen startup reset after a readiness check](#follow-through-verification)), and [gh-1593](https://github.com/microsoft/debugpy/issues/1593) → [#420](https://github.com/microsoft/debugpy2/issues/420) ([Jupyter Debug Cell startup](#follow-through-verification), before breakpoint handling).

| Verified report | Scope |
|---|---|
| [gh-1660](https://github.com/microsoft/debugpy/issues/1660), [gh-1997](https://github.com/microsoft/debugpy/issues/1997), [gh-2002](https://github.com/microsoft/debugpy/issues/2002) | Runtime: large-array paging and module subprocess launch [regressions](#existing-tests-run-for-reports). |
| [gh-2014](https://github.com/microsoft/debugpy/issues/2014) | Runtime: the same process launched a Python child and collected its output after a Windows socket detach. No claim about the upstream `stoptrace()` API. |
| [gh-1963](https://github.com/microsoft/debugpy/issues/1963) | Runtime: a thread started after API `listen()` and client attach hit its breakpoint, on both backends. |
| [gh-1252](https://github.com/microsoft/debugpy/issues/1252) | Runtime: Windows IPv6-loopback CLI connect attached and hit its breakpoint; no claim about remote IPv6 routing. |
| [gh-1179](https://github.com/microsoft/debugpy/issues/1179) | Runtime: `test_variable_paging` passed on Windows, including DAP range requests. |
| [gh-1084](https://github.com/microsoft/debugpy/issues/1084) | Runtime: DAP REPL evaluation returned a dictionary key with 100 repeated characters intact. This does not remove all preview limits or test editor layout. |
| [gh-1914](https://github.com/microsoft/debugpy/issues/1914) | Runtime: `test_exceptions_and_partial_exclude_rules` passed four path-exclusion/exception cases across both backends. |
| [gh-1393](https://github.com/microsoft/debugpy/issues/1393) | CI: [wheel artifacts](https://github.com/microsoft/debugpy2/actions/runs/47912830804) carry CPython and platform tags, not the old `py2` tag. |
| [gh-1333](https://github.com/microsoft/debugpy/issues/1333) | Runtime: a build at `ad9e721` produced an actual gzip-compressed tar source distribution. |
| [gh-1620](https://github.com/microsoft/debugpy/issues/1620) | Source-backed: `tests/logs.py` guards calls to `write_title()` and doesn't depend on `dump_stacks()`'s old signature. Native runs used pytest-timeout 2.5.0, not the original 2.3.0. |

No change needed:

- **[gh-2014](https://github.com/microsoft/debugpy/issues/2014)** (CreateProcess unpatch), **[gh-1997](https://github.com/microsoft/debugpy/issues/1997)**/**[gh-2002](https://github.com/microsoft/debugpy/issues/2002)** (`-m` module subprocess), **[gh-1963](https://github.com/microsoft/debugpy/issues/1963)** (threads after `listen()`), **[gh-1308](https://github.com/microsoft/debugpy/issues/1308)** (half-open port probe), **[gh-1660](https://github.com/microsoft/debugpy/issues/1660)** (variable paging), **[gh-1620](https://github.com/microsoft/debugpy/issues/1620)** (pytest-timeout API), **[gh-1593](https://github.com/microsoft/debugpy/issues/1593)** (breakpoint line slide), **[gh-1252](https://github.com/microsoft/debugpy/issues/1252)** (IPv6), **[gh-1179](https://github.com/microsoft/debugpy/issues/1179)** (DAP paging), **[gh-1084](https://github.com/microsoft/debugpy/issues/1084)** (console truncation), **[gh-1914](https://github.com/microsoft/debugpy/issues/1914)** (path-glob exclude rules), **[gh-1393](https://github.com/microsoft/debugpy/issues/1393)** (wheel tag — modern build config), **[gh-1333](https://github.com/microsoft/debugpy/issues/1333)** (tar.gz sdist — default), **[gh-1553](https://github.com/microsoft/debugpy/issues/1553)** (selective justMyCode via `rules`).

### 5. N/A — pydevd-internal (debugpy2 architecturally immune)

> **2026-12-04 status:** ➖ Not applicable, all 24 distinct reports ([gh-1271](https://github.com/microsoft/debugpy/issues/1271) is listed twice); inventory-only.

The bug is in pydevd code paths debugpy2 doesn't have (gdb/cython injection, `pydev_monkey`, `pydev_ipython`, pydevd path translation, f_locals writeback):

[gh-1973](https://github.com/microsoft/debugpy/issues/1973), [gh-1587](https://github.com/microsoft/debugpy/issues/1587), [gh-1538](https://github.com/microsoft/debugpy/issues/1538), [gh-1206](https://github.com/microsoft/debugpy/issues/1206), [gh-1041](https://github.com/microsoft/debugpy/issues/1041), [gh-1522](https://github.com/microsoft/debugpy/issues/1522), [gh-1384](https://github.com/microsoft/debugpy/issues/1384), [gh-1257](https://github.com/microsoft/debugpy/issues/1257), [gh-1570](https://github.com/microsoft/debugpy/issues/1570), [gh-1462](https://github.com/microsoft/debugpy/issues/1462), [gh-1323](https://github.com/microsoft/debugpy/issues/1323), [gh-1782](https://github.com/microsoft/debugpy/issues/1782), [gh-1652](https://github.com/microsoft/debugpy/issues/1652), [gh-1283](https://github.com/microsoft/debugpy/issues/1283), [gh-1271](https://github.com/microsoft/debugpy/issues/1271), [gh-772](https://github.com/microsoft/debugpy/issues/772), [gh-1488](https://github.com/microsoft/debugpy/issues/1488), [gh-1908](https://github.com/microsoft/debugpy/issues/1908), [gh-1757](https://github.com/microsoft/debugpy/issues/1757), [gh-1583](https://github.com/microsoft/debugpy/issues/1583), [gh-1541](https://github.com/microsoft/debugpy/issues/1541), [gh-1519](https://github.com/microsoft/debugpy/issues/1519), [gh-1284](https://github.com/microsoft/debugpy/issues/1284), [gh-1767](https://github.com/microsoft/debugpy/issues/1767), [gh-1271](https://github.com/microsoft/debugpy/issues/1271).

### 6. Not-actionable (client-side / environment / needs-repro)

> **Refresh status:** ➖ Not applicable: the 31 reports before "plus needs-repro" (client-side or environment); upstream closed [gh-1958](https://github.com/microsoft/debugpy/issues/1958) as completed on 2026-11-18. The 15 needs-repro reports are classified individually below; a partial result isn't a pass or a confirmed debugpy2 defect.

| Needs-repro report | Verification and remaining condition |
|---|---|
| [gh-1912](https://github.com/microsoft/debugpy/issues/1912) | ✅ Done for [the Debian 12 Remote WSL launch](#remote-wsl-linux-and-editor-follow-up): all 80 child sessions attached, with no dialog-triggering `attach` error. Some post-exit `threads` requests still failed. |
| [gh-1891](https://github.com/microsoft/debugpy/issues/1891) | ✅ Done for DAP queue delivery: the [real spawn child](#follow-through-verification) received work from the REPL before the parent's breakpoint resumed, with both pause policies and tracing backends. |
| [gh-1465](https://github.com/microsoft/debugpy/issues/1465) | ✅ Done for [the host-network container worker](#remote-wsl-linux-and-editor-follow-up): the future's breakpoint hit, its locals resolved and the calculation finished. Docker/VS Code Remote SSH and the unsupported Python 3.9.10 target were not tested. |
| [gh-1342](https://github.com/microsoft/debugpy/issues/1342) | ⬜ Not done yet: [#416](https://github.com/microsoft/debugpy2/issues/416). The [real Streamlit Pool](#follow-through-verification) did not return its result with auto-attach enabled and no worker breakpoints; both controls rendered the result. |
| [gh-1336](https://github.com/microsoft/debugpy/issues/1336) | ✅ Done for the [embedded Windows tests](#follow-through-verification): 48 stops per backend over DAP and 48 F5 resumes in VS Code on supported Python. |
| [gh-712](https://github.com/microsoft/debugpy/issues/712) | ✅ Done for DAP Pool worker attach: [both spawned workers](#follow-through-verification) attached and joined on both Windows backends; the VS Code notification wasn't tested. |
| [gh-1413](https://github.com/microsoft/debugpy/issues/1413) | ✅ Done for [the tested Linux PID attach](#additional-verification-2026-12-08): native GDB injection and a DAP breakpoint worked on an explicitly consenting CPython 3.10.18 process. The original Ubuntu 22.04 setup and repeated attach were not tested. |
| [gh-1710](https://github.com/microsoft/debugpy/issues/1710) | ❔ Unverified for authenticated token retrieval. The [real Azure CLI control](#remote-wsl-linux-and-editor-follow-up) returned a login-required error without timing out on either backend. A signed-in test account and the reporter's managed-laptop conditions were not available. |
| [gh-1616](https://github.com/microsoft/debugpy/issues/1616) | ✅ Done for the reported stall in DAP launch: [real `pypinyin` import](#follow-through-verification) reached the next breakpoint on Windows 3.12.3. |
| [gh-1604](https://github.com/microsoft/debugpy/issues/1604) | ✅ Done for [SIGINT with stdio still open](#additional-verification-2026-12-08): the fatal error occurred in 12 public debugpy runs and in none of 12 debugpy2 runs. macOS/Homebrew and nvim-dap normal exit were not tested. |
| [gh-1592](https://github.com/microsoft/debugpy/issues/1592) | ✅ Done on supported Windows Python: [VS Code selected the venv and stopped](#follow-through-verification). Python 3.8 was not run. |
| [gh-1561](https://github.com/microsoft/debugpy/issues/1561) | ✅ Done for Windows DAP launch: [real AkShare import](#follow-through-verification) reached the next breakpoint on CPython 3.12.3. The Conda environment was not verified. |
| [gh-1497](https://github.com/microsoft/debugpy/issues/1497) | ❔ Unverified for OrbStack remote Flask attach on Apple Silicon with the reported Python 3.8.18, which debugpy2 does not support. The [supported Linux control](#remote-wsl-linux-and-editor-follow-up) read Variables and continued on both backends. |
| [gh-1382](https://github.com/microsoft/debugpy/issues/1382) | ❔ Unverified — blocked: the freeze was reported on one Apple Silicon Mac with a Python 3.10.6 Poetry environment. No reproducible project or debugger log identifies where launch stopped. |
| [gh-1285](https://github.com/microsoft/debugpy/issues/1285) | ✅ Done for the tested [Windows VS Code integrated terminal](#follow-through-verification): the final output lines were complete. |

VS Code/VS2022 client limitations, container networking, embedded-Python attach, or vague/obsolete reports with no repro:

[gh-1783](https://github.com/microsoft/debugpy/issues/1783), [gh-1739](https://github.com/microsoft/debugpy/issues/1739), [gh-1615](https://github.com/microsoft/debugpy/issues/1615), [gh-1584](https://github.com/microsoft/debugpy/issues/1584), [gh-1582](https://github.com/microsoft/debugpy/issues/1582), [gh-1536](https://github.com/microsoft/debugpy/issues/1536), [gh-1533](https://github.com/microsoft/debugpy/issues/1533), [gh-1699](https://github.com/microsoft/debugpy/issues/1699), [gh-1599](https://github.com/microsoft/debugpy/issues/1599), [gh-1491](https://github.com/microsoft/debugpy/issues/1491), [gh-1272](https://github.com/microsoft/debugpy/issues/1272), [gh-1809](https://github.com/microsoft/debugpy/issues/1809), [gh-1671](https://github.com/microsoft/debugpy/issues/1671), [gh-1288](https://github.com/microsoft/debugpy/issues/1288), [gh-1464](https://github.com/microsoft/debugpy/issues/1464), [gh-1678](https://github.com/microsoft/debugpy/issues/1678), [gh-1669](https://github.com/microsoft/debugpy/issues/1669), [gh-1572](https://github.com/microsoft/debugpy/issues/1572), [gh-1511](https://github.com/microsoft/debugpy/issues/1511), [gh-1495](https://github.com/microsoft/debugpy/issues/1495), [gh-1397](https://github.com/microsoft/debugpy/issues/1397), [gh-1338](https://github.com/microsoft/debugpy/issues/1338), [gh-1315](https://github.com/microsoft/debugpy/issues/1315), [gh-764](https://github.com/microsoft/debugpy/issues/764), [gh-750](https://github.com/microsoft/debugpy/issues/750), [gh-1405](https://github.com/microsoft/debugpy/issues/1405), [gh-1400](https://github.com/microsoft/debugpy/issues/1400), [gh-1480](https://github.com/microsoft/debugpy/issues/1480), [gh-1169](https://github.com/microsoft/debugpy/issues/1169), [gh-1958](https://github.com/microsoft/debugpy/issues/1958), [gh-1629](https://github.com/microsoft/debugpy/issues/1629), plus needs-repro: [gh-1912](https://github.com/microsoft/debugpy/issues/1912), [gh-1891](https://github.com/microsoft/debugpy/issues/1891), [gh-1465](https://github.com/microsoft/debugpy/issues/1465), [gh-1342](https://github.com/microsoft/debugpy/issues/1342), [gh-1336](https://github.com/microsoft/debugpy/issues/1336), [gh-712](https://github.com/microsoft/debugpy/issues/712), [gh-1413](https://github.com/microsoft/debugpy/issues/1413), [gh-1710](https://github.com/microsoft/debugpy/issues/1710), [gh-1616](https://github.com/microsoft/debugpy/issues/1616), [gh-1604](https://github.com/microsoft/debugpy/issues/1604), [gh-1592](https://github.com/microsoft/debugpy/issues/1592), [gh-1561](https://github.com/microsoft/debugpy/issues/1561), [gh-1497](https://github.com/microsoft/debugpy/issues/1497), [gh-1382](https://github.com/microsoft/debugpy/issues/1382), [gh-1285](https://github.com/microsoft/debugpy/issues/1285).

### 7. Feature-deferred (genuine new-feature asks)

> **Refresh status:** 38 reports (June's summary says 37); nine Done for the stated scope, one Not applicable, 26 Not done yet, and two Unverified.
>
> - ✅ Done: [gh-1970](https://github.com/microsoft/debugpy/issues/1970) and [gh-1530](https://github.com/microsoft/debugpy/issues/1530), runtime-verified. debugpy2 has a post-mortem API ([#79](https://github.com/microsoft/debugpy2/pull/79)), and `test_trigger_exception_handler.py` passed (9 test functions, 12 cases).
> - ✅ Done for integer exit codes on monitoring: [gh-1306](https://github.com/microsoft/debugpy/issues/1306) → [#178](https://github.com/microsoft/debugpy2/issues/178), [runtime-verified](#verification-follow-up-2026-12-07).
> - ✅ Done for the tested Step Over and preview cases: [gh-1134](https://github.com/microsoft/debugpy/issues/1134) and [gh-1245](https://github.com/microsoft/debugpy/issues/1245), [runtime-verified on both backends](#follow-through-verification).
> - ✅ Done for macOS ARM64 PID attach on supported Python: [gh-1220](https://github.com/microsoft/debugpy/issues/1220), [verified with an installed wheel in CI](#platform-and-editor-boundaries). The old Docker/3.8 case was not rerun.
> - ✅ Done for delayed child `atexit` registration after the parent exits: [gh-1172](https://github.com/microsoft/debugpy/issues/1172), [runtime-verified on Linux](#follow-through-verification).
> - ✅ Done for public CLI session context and indirect child attach: [gh-1503](https://github.com/microsoft/debugpy/issues/1503), [runtime-verified on both backends](#follow-through-verification).
> - ✅ Done for the DAP option to skip an argument helper: [gh-1527](https://github.com/microsoft/debugpy/issues/1527), [runtime-verified in ordinary and array-element assignments](#follow-through-verification); ordinary Step In is unchanged.
> - ➖ Not applicable, source-backed: [gh-1394](https://github.com/microsoft/debugpy/issues/1394)'s smaller pure-Python wheel request. The [wheel matrix](https://github.com/microsoft/debugpy2/actions/runs/47912830804) produces platform wheels with native code, not an equivalent pure-Python artifact.
> - ⬜ Not done yet, partial: [gh-1291](https://github.com/microsoft/debugpy/issues/1291). [#314](https://github.com/microsoft/debugpy2/issues/314) shipped local-variable write breakpoints via [#320](https://github.com/microsoft/debugpy2/pull/320) on CPython 3.12–3.15 with `sys.monitoring`. The [DAP check](#additional-verification-2026-12-07) confirmed the local control works and global writes cannot yet be watched ([#385](https://github.com/microsoft/debugpy2/issues/385)).
> - ⬜ Not done yet, verified capability gaps: [gh-1607](https://github.com/microsoft/debugpy/issues/1607) → [#380](https://github.com/microsoft/debugpy2/issues/380) (Unix sockets) and [gh-549](https://github.com/microsoft/debugpy/issues/549) → [#383](https://github.com/microsoft/debugpy2/issues/383) (`connect()` deadline or cancellation).

| Other outstanding feature | Verification and tracking |
|---|---|
| [gh-1320](https://github.com/microsoft/debugpy/issues/1320) | Runtime-verified gap: [#396](https://github.com/microsoft/debugpy2/issues/396). A real child hit its breakpoint; `startDebugging` omitted `lifecycleManagedByParent`. |
| [gh-1501](https://github.com/microsoft/debugpy/issues/1501) | [Runtime-verified gap](#follow-through-verification): [#405](https://github.com/microsoft/debugpy2/issues/405), the same listener did not start a session for a second independent debuggee. |
| [gh-1409](https://github.com/microsoft/debugpy/issues/1409) | Runtime-verified gap: [#406](https://github.com/microsoft/debugpy2/issues/406), a real NumPy array evaluation showed a truncated preview, not the requested shape/dtype/statistics summary. |
| [gh-1395](https://github.com/microsoft/debugpy/issues/1395) | CI ARM wheels passed; public distribution remains [#387](https://github.com/microsoft/debugpy2/issues/387), separate from wheel CI [#24](https://github.com/microsoft/debugpy2/issues/24). |
| [gh-1367](https://github.com/microsoft/debugpy/issues/1367) | Runtime-verified gap: [#389](https://github.com/microsoft/debugpy2/issues/389), no supported exact-line opt-out. |
| [gh-1344](https://github.com/microsoft/debugpy/issues/1344) | Runtime-verified gap: [#421](https://github.com/microsoft/debugpy2/issues/421). In a fresh Python process with `PYTHONBREAKPOINT=debugpy.breakpoint`, the call logged that no debugger was attached, returned, and left the process disconnected. |
| [gh-1332](https://github.com/microsoft/debugpy/issues/1332) | Runtime-verified gap: [#391](https://github.com/microsoft/debugpy2/issues/391), no tested setting suppressed default addresses. |
| [gh-1311](https://github.com/microsoft/debugpy/issues/1311) | Runtime-verified gap: [#412](https://github.com/microsoft/debugpy2/issues/412). A real locally installed entry point ran by name through `uv`; DAP launch did not accept a console entry-point name as a target. An explicit wrapper path is separate. |
| [gh-1304](https://github.com/microsoft/debugpy/issues/1304) | Runtime-verified gap: [#402](https://github.com/microsoft/debugpy2/issues/402). Linux pytest `--cov` missed a verified breakpoint on settrace; the no-coverage control and both monitoring cells hit it. |
| [gh-1303](https://github.com/microsoft/debugpy/issues/1303) | Runtime-verified gap: [#400](https://github.com/microsoft/debugpy2/issues/400). Both backends placed `_private` ahead of the public property and supplied no `sortText`. |
| [gh-1167](https://github.com/microsoft/debugpy/issues/1167) | Runtime-verified premature attribute reads: [#393](https://github.com/microsoft/debugpy2/issues/393). |
| [gh-1130](https://github.com/microsoft/debugpy/issues/1130) | Runtime-verified gap: [#397](https://github.com/microsoft/debugpy2/issues/397). Server-side `configure(pathMappings=...)` was rejected; two existing client-mapping DAP cases passed. |
| [gh-1114](https://github.com/microsoft/debugpy/issues/1114) | Runtime-verified gap: [#386](https://github.com/microsoft/debugpy2/issues/386), named live tasks and their frames aren't surfaced as DAP tasks. |
| [gh-814](https://github.com/microsoft/debugpy/issues/814) | ⬜ Not done yet — [#425](https://github.com/microsoft/debugpy2/issues/425): [runtime-verified diagnostic gap](#remote-wsl-linux-and-editor-follow-up) at the recursion limit. The original intermittent Conda/Python 3.9 fatal crash remains unverified. |
| [gh-807](https://github.com/microsoft/debugpy/issues/807) | ⬜ Not done yet — [#426](https://github.com/microsoft/debugpy2/issues/426): [runtime-verified](#remote-wsl-linux-and-editor-follow-up) failure when the auto-attached Flask reloader child calls `listen()` again. The VS Code freeze over Minikube port-forwarding remains unverified. |
| [gh-727](https://github.com/microsoft/debugpy/issues/727) | Runtime-verified gap: [#394](https://github.com/microsoft/debugpy2/issues/394), a DAP diagnostic did not honor the selected locale. |
| [gh-1894](https://github.com/microsoft/debugpy/issues/1894) | Runtime-verified gap: [#413](https://github.com/microsoft/debugpy2/issues/413). A real isolated `uv tool run` (`uvx`) ran its local entry point, but subprocess debugging didn't report a child session. `pipx` and manual attach were not tested. |
| [gh-1873](https://github.com/microsoft/debugpy/issues/1873) | Runtime-verified gap: [#401](https://github.com/microsoft/debugpy2/issues/401). The passing control was an expected locally caught exception; the failing assertion did not stop pytest, even with `userUnhandled`, on either backend. |
| [gh-1818](https://github.com/microsoft/debugpy/issues/1818) | Runtime-verified gap: [#399](https://github.com/microsoft/debugpy2/issues/399). `onTerminate: "SIGTERM"` was rejected in real Windows and Linux DAP launches, before a signal could be delivered. |
| [gh-1581](https://github.com/microsoft/debugpy/issues/1581) | Runtime-verified gap: [#391](https://github.com/microsoft/debugpy2/issues/391), synthetic `len()` remained visible. |
| [gh-1563](https://github.com/microsoft/debugpy/issues/1563) | Runtime-verified gap: [#392](https://github.com/microsoft/debugpy2/issues/392), `_repr_*_` was not used by DAP evaluate. |
| [gh-1525](https://github.com/microsoft/debugpy/issues/1525) | Runtime-verified gap: [#415](https://github.com/microsoft/debugpy2/issues/415). On Linux CPython 3.12.3 with CPU PyTorch 2.15.0, the tensor had shape `(2, 3, 4)`, but `shape` was last among 50 returned children on both backends. `variablePresentation` groups or hides categories; it doesn't prioritize individual properties. |
| [gh-510](https://github.com/microsoft/debugpy/issues/510) | Runtime-verified opt-in gap: [#390](https://github.com/microsoft/debugpy2/issues/390). |
| [gh-317](https://github.com/microsoft/debugpy/issues/317) | Runtime-verified gap: [#398](https://github.com/microsoft/debugpy2/issues/398). Both backends returned insertion order, unchanged by the exploratory `sort: true` field; it is not a supported option. |
| [gh-246](https://github.com/microsoft/debugpy/issues/246) | ⬜ Not done yet — [runtime-verified](#additional-verification-2026-12-08): [#423](https://github.com/microsoft/debugpy2/issues/423). Redirected `cls` left text in the actual Win32 console buffer; the no-redirection control cleared it. |

[gh-1320](https://github.com/microsoft/debugpy/issues/1320), [gh-1503](https://github.com/microsoft/debugpy/issues/1503), [gh-1501](https://github.com/microsoft/debugpy/issues/1501), [gh-1409](https://github.com/microsoft/debugpy/issues/1409), [gh-1395](https://github.com/microsoft/debugpy/issues/1395), [gh-1394](https://github.com/microsoft/debugpy/issues/1394), [gh-1367](https://github.com/microsoft/debugpy/issues/1367), [gh-1344](https://github.com/microsoft/debugpy/issues/1344), [gh-1332](https://github.com/microsoft/debugpy/issues/1332), [gh-1311](https://github.com/microsoft/debugpy/issues/1311), [gh-1306](https://github.com/microsoft/debugpy/issues/1306), [gh-1304](https://github.com/microsoft/debugpy/issues/1304), [gh-1303](https://github.com/microsoft/debugpy/issues/1303), [gh-1291](https://github.com/microsoft/debugpy/issues/1291) (data breakpoints), [gh-1245](https://github.com/microsoft/debugpy/issues/1245), [gh-1220](https://github.com/microsoft/debugpy/issues/1220) (arm64 attach — largely addressed via PEP 768), [gh-1172](https://github.com/microsoft/debugpy/issues/1172), [gh-1167](https://github.com/microsoft/debugpy/issues/1167), [gh-1134](https://github.com/microsoft/debugpy/issues/1134) (async step), [gh-1130](https://github.com/microsoft/debugpy/issues/1130), [gh-1114](https://github.com/microsoft/debugpy/issues/1114) (asyncio tasks in stack), [gh-814](https://github.com/microsoft/debugpy/issues/814), [gh-807](https://github.com/microsoft/debugpy/issues/807), [gh-727](https://github.com/microsoft/debugpy/issues/727) (i18n), [gh-1970](https://github.com/microsoft/debugpy/issues/1970)/[gh-1530](https://github.com/microsoft/debugpy/issues/1530) (post-mortem API), [gh-1894](https://github.com/microsoft/debugpy/issues/1894) (uvx/pipx), [gh-1873](https://github.com/microsoft/debugpy/issues/1873), [gh-1818](https://github.com/microsoft/debugpy/issues/1818) (configurable stop signal), [gh-1607](https://github.com/microsoft/debugpy/issues/1607) (unix sockets), [gh-1581](https://github.com/microsoft/debugpy/issues/1581), [gh-1563](https://github.com/microsoft/debugpy/issues/1563) (rich `_repr_*_`), [gh-1527](https://github.com/microsoft/debugpy/issues/1527), [gh-1525](https://github.com/microsoft/debugpy/issues/1525), [gh-549](https://github.com/microsoft/debugpy/issues/549), [gh-510](https://github.com/microsoft/debugpy/issues/510), [gh-317](https://github.com/microsoft/debugpy/issues/317), [gh-246](https://github.com/microsoft/debugpy/issues/246)

### 8. Infra-deferred

> **Refresh status:** ✅ Done: [gh-1350](https://github.com/microsoft/debugpy/issues/1350) (public-build migration behavior) and [gh-17](https://github.com/microsoft/debugpy/issues/17) (full test jobs run without the old `DEBUGPY_TESTS_FULL` opt-in), verified in the [GitHub Actions runs](#platform-and-editor-boundaries) for [#347](https://github.com/microsoft/debugpy2/pull/347). Wheel CI tracking remains [#24](https://github.com/microsoft/debugpy2/issues/24). ⬜ Not done yet: [gh-342](https://github.com/microsoft/debugpy/issues/342) → [#378](https://github.com/microsoft/debugpy2/issues/378) (reproduced outside tox); [gh-519](https://github.com/microsoft/debugpy/issues/519) → [#411](https://github.com/microsoft/debugpy2/issues/411) (16 Unicode breakpoint-path cases passed across Linux, macOS and Windows, not an entire non-Latin checkout or pseudolocale); [gh-73](https://github.com/microsoft/debugpy/issues/73) → [#409](https://github.com/microsoft/debugpy2/issues/409) ([real PTY behavior verified](#follow-through-verification), tracked regression still missing).

- **[gh-1350](https://github.com/microsoft/debugpy/issues/1350)** — migrate Azure DevOps pipelines to GitHub Actions.
- **[gh-519](https://github.com/microsoft/debugpy/issues/519)** — broaden CI to non-latin / pseudo-loc path coverage.
- **[gh-342](https://github.com/microsoft/debugpy/issues/342)** -
- **[gh-73](https://github.com/microsoft/debugpy/issues/73)**
- **[gh-17](https://github.com/microsoft/debugpy/issues/17)**


## Feature Request Buckets

> **2026-12-04 status:** The buckets regroup §7's reports, so they aren't counted again. Some reports appear in more than one bucket, and [gh-1320](https://github.com/microsoft/debugpy/issues/1320) and [gh-1344](https://github.com/microsoft/debugpy/issues/1344) aren't in any.


## 1) **Debugging Semantics & Stepping Behavior**

> **Refresh status:** ✅ Done: [gh-1306](https://github.com/microsoft/debugpy/issues/1306) for integer exit codes on monitoring ([#178](https://github.com/microsoft/debugpy2/issues/178)), [gh-1134](https://github.com/microsoft/debugpy/issues/1134) for the tested Step Over, and [gh-1527](https://github.com/microsoft/debugpy/issues/1527) for the target-selection option. See the [runtime results](#follow-through-verification). ⬜ Not done yet: the other four, with [verification and tracking in §7](#7-feature-deferred-genuine-new-feature-asks).

**Issues:**  
- [gh-1134](https://github.com/microsoft/debugpy/issues/1134) (async step)
- [gh-1527](https://github.com/microsoft/debugpy/issues/1527)
- [gh-1306](https://github.com/microsoft/debugpy/issues/1306)
- [gh-510](https://github.com/microsoft/debugpy/issues/510)
- [gh-1167](https://github.com/microsoft/debugpy/issues/1167)
- [gh-1291](https://github.com/microsoft/debugpy/issues/1291) (data breakpoints)
- [gh-1367](https://github.com/microsoft/debugpy/issues/1367)

**Theme:** “How stepping/breaking should behave” rather than transport or UI.

**Summary:**  
Requests in this bucket aim to make stepping and break behavior more predictable and less noisy:
- Better async stepping ergonomics (don’t repeatedly stop on await/resume internals unless desired).
- More control over what counts as a “real” uncaught break (e.g., `SystemExit` handling).
- Support/clarify recursive/evaluate-time break behavior.
- Add data breakpoints/watchpoint-style behavior.
- Make breakpoint line-adjustment behavior configurable.
- Better lazy/debug variable behavior where object evaluation may be expensive or side-effecty.

---

## 2) **Process / Subprocess / Session Lifecycle**

> **Refresh status:** ✅ Done: [gh-1172](https://github.com/microsoft/debugpy/issues/1172) for delayed child `atexit` on Linux and [gh-1503](https://github.com/microsoft/debugpy/issues/1503) for explicit indirect-child attach using public CLI context, both [runtime-verified](#follow-through-verification). The other requests and their verification or follow-up issues are listed [in §7](#7-feature-deferred-genuine-new-feature-asks).

**Issues:**  
- [gh-1503](https://github.com/microsoft/debugpy/issues/1503)
- [gh-1172](https://github.com/microsoft/debugpy/issues/1172)
- [gh-807](https://github.com/microsoft/debugpy/issues/807)
- [gh-1818](https://github.com/microsoft/debugpy/issues/1818) (configurable stop signal)
- [gh-549](https://github.com/microsoft/debugpy/issues/549)
- [gh-1311](https://github.com/microsoft/debugpy/issues/1311)
- [gh-1894](https://github.com/microsoft/debugpy/issues/1894) (uvx/pipx)
- [gh-1130](https://github.com/microsoft/debugpy/issues/1130)
- [gh-1501](https://github.com/microsoft/debugpy/issues/1501)

**Theme:** Process topology, attach/launch plumbing, and lifecycle controls.

**Summary:**  
This group asks for stronger support for modern process graphs and execution wrappers:
- Better indirect child-process debugging (not just direct Python children).
- Safer subprocess behavior on debugger shutdown (`atexit`, signals, graceful termination).
- Ability to configure stop semantics (e.g., SIGTERM vs hard stop).
- Timeout/cancel support for `debugpy.connect`.
- Easier console-script and `uvx/pipx` launched debugging.
- Better server-side root/path model for nonstandard launch environments.
- Multi-connection/listen use cases (single IDE config handling multiple inbound connections).

---

## 3) **Async / Concurrency Introspection**

> **Refresh status:** ✅ Done: [gh-1134](https://github.com/microsoft/debugpy/issues/1134) for [Step Over in the tested coroutine](#follow-through-verification). ⬜ Not done yet: [gh-1114](https://github.com/microsoft/debugpy/issues/1114) → [#386](https://github.com/microsoft/debugpy2/issues/386) and [gh-1525](https://github.com/microsoft/debugpy/issues/1525) → [#415](https://github.com/microsoft/debugpy2/issues/415).

**Issues:**  
- [gh-1114](https://github.com/microsoft/debugpy/issues/1114) (asyncio tasks in stack)
- [gh-1134](https://github.com/microsoft/debugpy/issues/1134) (also belongs here)
- [gh-1525](https://github.com/microsoft/debugpy/issues/1525) (tensor property ordering has overlap with inspection ergonomics)

**Theme:** Make concurrency state visible and navigable.

**Summary:**  
Users want debugger views to expose async runtime state as first-class:
- Show asyncio tasks alongside threads/processes in call stack.
- Make async stepping feel linear/intentional.
- Improve visibility of high-value fields for data-heavy workflows.

---

## 4) **Variable/Value Presentation UX**

> **Refresh status:** ✅ Done: [gh-1245](https://github.com/microsoft/debugpy/issues/1245) for [the tested nested preview](#follow-through-verification). See [§7](#7-feature-deferred-genuine-new-feature-asks) for the other reports' verification and tracking.

**Issues:**  
- [gh-1409](https://github.com/microsoft/debugpy/issues/1409)
- [gh-1332](https://github.com/microsoft/debugpy/issues/1332)
- [gh-1303](https://github.com/microsoft/debugpy/issues/1303)
- [gh-1245](https://github.com/microsoft/debugpy/issues/1245)
- [gh-1525](https://github.com/microsoft/debugpy/issues/1525)
- [gh-1581](https://github.com/microsoft/debugpy/issues/1581)
- [gh-1563](https://github.com/microsoft/debugpy/issues/1563) (`_repr_*_`)
- [gh-317](https://github.com/microsoft/debugpy/issues/317)

**Theme:** “What you see in Variables/Debug Console and in what order/format.”

**Summary:**  
This bucket is about reducing cognitive load and improving data readability:
- Less verbose/default clutter in variable views.
- Better ordering (properties before internals; key ordering configurability).
- Avoid aggressive collapsing/truncation of nested structures.
- Better tensor/array-oriented presentation (shape/metadata prominence).
- Configurable handling of implicit helper values like `len()`.
- Rich representation support (`_repr_*_`, rich/text/html-ish object displays).

---

## 5) **Post-mortem & Failure-first Workflows**

> **Refresh status:** ✅ Done: [gh-1970](https://github.com/microsoft/debugpy/issues/1970) / [gh-1530](https://github.com/microsoft/debugpy/issues/1530) (debugpy2 [#79](https://github.com/microsoft/debugpy2/pull/79); tests passed). ⬜ Not done yet: [gh-1873](https://github.com/microsoft/debugpy/issues/1873) → [#401](https://github.com/microsoft/debugpy2/issues/401) (verified pytest failure-stop gap).

**Issues:**  
- [gh-1970](https://github.com/microsoft/debugpy/issues/1970) / [gh-1530](https://github.com/microsoft/debugpy/issues/1530) (post-mortem API)
- [gh-1873](https://github.com/microsoft/debugpy/issues/1873)

**Theme:** Improve debugging after failure, especially tests.

**Summary:**  
These requests push toward a smoother “debug on failure” loop:
- Provide a straightforward post-mortem API in debugpy itself.
- Better pytest integration for stopping exactly on failing test context.
- Reduce boilerplate/hacks users currently maintain for post-failure attach/inspect.

---

## 6) **Transport & Connectivity Features**

> **Refresh status:** ⬜ Not done yet, both. [gh-1607](https://github.com/microsoft/debugpy/issues/1607) → [#380](https://github.com/microsoft/debugpy2/issues/380): `listen()` rejected a Unix socket path in a real run. [gh-1501](https://github.com/microsoft/debugpy/issues/1501) → [#405](https://github.com/microsoft/debugpy2/issues/405): the second independent debuggee did not get a DAP session on the same listener.

**Issues:**  
- [gh-1607](https://github.com/microsoft/debugpy/issues/1607) (unix sockets)
- [gh-1501](https://github.com/microsoft/debugpy/issues/1501) (same-port/multi-connection asks also partially transport-level)

**Theme:** Beyond plain TCP localhost assumptions.

**Summary:**  
Users want more secure/flexible transport models:
- Unix domain sockets for environments where TCP sockets are restricted or undesirable.
- Better support for multi-client or multi-session attachment patterns.

---

## 7) **Platform / Distribution / Packaging**

> **Refresh status:** ✅ Done: [gh-1220](https://github.com/microsoft/debugpy/issues/1220) for [installed-wheel PID attach on macOS ARM64 with supported Python](#platform-and-editor-boundaries). ⬜ Not done yet: [gh-1395](https://github.com/microsoft/debugpy/issues/1395) → [#387](https://github.com/microsoft/debugpy2/issues/387) (public availability; wheel CI is separate). ➖ Not applicable: [gh-1394](https://github.com/microsoft/debugpy/issues/1394) concerns the upstream pure-Python wheel, not debugpy2's platform artifacts.

**Issues:**  
- [gh-1220](https://github.com/microsoft/debugpy/issues/1220) (arm64 attach; mostly addressed by newer platform mechanisms/PEP 768 note)
- [gh-1395](https://github.com/microsoft/debugpy/issues/1395)
- [gh-1394](https://github.com/microsoft/debugpy/issues/1394)

**Theme:** Build/distribution support and architecture parity.

**Summary:**  
Requests target smoother availability/performance on newer hardware and cleaner package footprint:
- ARM build availability and parity.
- Reduce pure-Python wheel size and packaging inefficiencies.
- Improve attach support story on ARM platforms (some progress noted by you).

---

## 8) **Diagnostics, Errors, and Developer Guidance**

> **Refresh status:** ⬜ Not done yet: [gh-1304](https://github.com/microsoft/debugpy/issues/1304) → [#402](https://github.com/microsoft/debugpy2/issues/402), [gh-727](https://github.com/microsoft/debugpy/issues/727) → [#394](https://github.com/microsoft/debugpy2/issues/394), and [gh-814](https://github.com/microsoft/debugpy/issues/814) → [#425](https://github.com/microsoft/debugpy2/issues/425) (recursion diagnostics on supported Python). The original Python 3.9 crash in gh-814 remains unverified.

**Issues:**  
- [gh-814](https://github.com/microsoft/debugpy/issues/814)
- [gh-1304](https://github.com/microsoft/debugpy/issues/1304)
- [gh-727](https://github.com/microsoft/debugpy/issues/727) (i18n)

**Theme:** Better messages, warnings, and localization.

**Summary:**  
These requests improve discoverability and trust:
- More actionable recursion/stack-overflow diagnostics.
- Explicit warnings for known debugger-incompatible test configurations (`pytest --cov` etc.).
- Internationalization of debugger strings/events/UI-facing output.

---

## 9) **Misc behavior polish / terminal compatibility**

> **Refresh status:** ⬜ Not done yet: [gh-246](https://github.com/microsoft/debugpy/issues/246) → [#423](https://github.com/microsoft/debugpy2/issues/423). [Reproduced in a real Win32 external console](#additional-verification-2026-12-08) on supported Python; Visual Studio itself was not tested.

**Issues:**  
- [gh-246](https://github.com/microsoft/debugpy/issues/246)

**Theme:** Shell/console behavior fidelity.

**Summary:**  
Improve compatibility of debugger redirection layer with expected terminal commands (`cls` behavior under redirect).

-