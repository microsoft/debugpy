# Issue #383: Python connect deadline

**Status:** Implementation and local verification complete; ready for PR preparation. No PR yet; CI, review feedback, and protected merge are pending.

## Context

- Source: [microsoft/debugpy2#383](https://github.com/microsoft/debugpy2/issues/383). No PR is recorded at this checkpoint.
- Authority: Direct feature implementation for #383; the coordinator owns protected merge.
- Goal: make the public Python `debugpy.connect()` call support a documented deadline for a pending TCP connection. On expiry, the caller gets a bounded failure without an active debug session or connection and can retry.
- Baseline supplied by the caller: branch HEAD and `origin/main` both contain `9c24a3b6db786f6cff9253a9e51be86496ca0731` (#564); merge-base verified in the prior work.
- Non-goals: #380, #405, a separate cancellation API, CLI changes, new threads or policies, and changes to resolver, DAP authentication, IDE, or subprocess wait behavior.

## Acceptance Contract

1. **Observable change:** `debugpy.connect(..., timeout=seconds)` accepts a keyword-only positive finite timeout in seconds for TCP establishment. Omitting it or supplying `None` preserves the default. Document the timeout's scope and `TimeoutError` outcome.
2. **Success criteria:**
   - [x] A pending TCP attempt against an owned, saturated loopback listener raises native `TimeoutError` with a 0.25 s timeout, within the test's 0.20–1.25 s elapsed-time bound.
   - [x] The timed-out attempt's actual socket has `fileno() == -1`. No endpoint, client, `Adapter` instance, or pending credentials are left; the timeout happens before channel startup, and the successful same-process retry confirms release of the startup reservation.
   - [x] A retry to a fresh owned listener authenticates successfully and uses a blocking DAP socket.
3. **Regression guards:**
   - [x] Ordinary omitted-timeout attach and endpoint lifecycle pass. Explicit `None` shares the omitted branch by inspection; it is not an independently named test case. Tokens and parent association are still set after TCP succeeds and before channel startup.
   - [x] The TCP timeout remains outside IDE attachment, DAP authentication, and internal subprocess configuration waits. The configuration-wait, disconnected-subprocess, independent attach-port, and subprocess credential regression cases pass.
4. **Scope boundary:** The timeout covers TCP establishment only. It does not bound name resolution, local startup, DAP authentication, IDE attachment, or internal subprocess configuration waits.

## Constraints & policies

- This planner request authorizes the plan artifact only: no implementation, tests, Git, publication, monitoring, issue comments, or issue artifacts.
- For subsequent work under the original lifecycle authority: direct lifecycle, one justified PR, and one persistent source PR Watcher as sole monitor; the coordinator owns protected merge. No Agent merge, Agent assessment, scratch refs, workflow runs, releases, or bypasses.
- Preserve the repository's debugger layer and import boundaries and Python 3.10+ runtime compatibility. Use the native harness: focused internal coverage for socket and startup invariants, and DAP scenarios for observable session behavior where applicable. Keep unrelated changes out of the PR.

## Strategy

1. Deliver and document the public timeout contract, using the existing connection and startup owners. Apply the timeout only to the attempt socket. Preserve the existing blocking transport after establishment.
2. Keep timed-out attempts from crossing the channel creation boundary and let existing startup cleanup release the reservation. Preserve auth/access-token/parent data by assigning adapter class attributes after successful TCP establishment and before the channel starts.
3. Verify with a real, owned pending loopback connection and a successful retry, then check existing default endpoint, auth, and subprocess guards. Run the relevant native selection in editable and installed layouts, under monitoring and forced settrace as applicable. Record interpreter, OS, layout, backend, and actual outcome for each run, as well as any limits or unsupported combinations. If focused evidence cannot establish socket closure or startup/channel ordering, use runtime inspection for that gap, then verify behavior again without investigative instrumentation.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Materialize approved plan | Done | Planner | Contract, prior observation, pending evidence, and lifecycle limits recorded. |
| Add and document the public timeout | Done | Implementer | Keyword-only timeout implemented; README and public API docs record the default, timeout outcome, and exclusions. Invalid-timeout coverage passes. |
| Preserve startup, transport, and auth invariants | Done | Implementer | Timeout closes the attempt before channel startup or adapter metadata publication; same-process retry restores the expected authenticated, blocking transport. |
| Prove the pending timeout and retry | Done | Implementer | Native regression proves bounded `TimeoutError`, actual socket closure, no published session state, and successful retry. The raw-socket baseline is recorded separately below. |
| Run regression guards and record coverage | Done | Implementer | Source-native and installed-wheel selections pass on both backend settings; evidence and limits are recorded below. |
| Prepare PR after verified implementation | Ready | Original coordinator / source PR-preparation owner | Trusted owner confirms the preparation sequence and handles plan archival and any justified PR and sole Watcher handoff. No PR exists yet. |
| Complete PR CI and address review feedback | Pending | Original coordinator / source PR Watcher | Applicable PR checks pass and actionable review feedback is addressed. |
| Protected merge | Pending | Original coordinator | Required checks and review are satisfied; the coordinator handles protected merge. |

## Investigation log

**Supplied baseline observation (not a product regression result):** On Windows x64, CPython 3.13.12, an owned loopback listener with `listen(1)` queued one successful filler connection. Across five runs, the next real `socket.connect` with a 0.18 s timeout raised `TimeoutError` after 0.180–0.187 s. No command transcript or evidence artifact was supplied. This establishes that the fixture can produce pending TCP on that setup, not that debugpy enforces or cleans up a deadline.

**Implemented behavior:** The public timeout is keyword-only and accepts finite positive seconds; `None` or omission retains socket defaults. It does not impose a deadline on DNS, local setup, DAP authentication, IDE attachment, or subprocess configuration. On timeout, the actual attempt socket closes before channel startup or adapter metadata publication. Existing startup cleanup releases the reservation. Tokens and parent association are set after TCP succeeds and before the channel starts. README and public API docs were updated.

**Direct native proof:** An owned loopback listener with a saturated queue held a real connection attempt pending. With a 0.25 s timeout, the regression asserts 0.20–1.25 s elapsed, including startup and scheduler overhead. Source debuggee logs report approximately 0.271 s and 0.270 s from the connection-start log to `TimeoutError`. The test verifies the actual socket's `fileno() == -1` and no endpoint, client, `Adapter` instance, or pending credentials, then authenticates on a fresh listener in the same process with a blocking DAP socket.

**Local validation:** Windows x64, CPython 3.13.12.

| Layout | Monitoring configuration | Forced settrace configuration | Relative evidence |
| --- | --- | --- | --- |
| Source-native | 24 passed, 0 skipped | 24 passed, 0 skipped | `connect-deadline-final-native/matrix.json` |
| Non-editable wheel, installed with uv in an isolated environment; import verified from `site-packages` | 24 passed (8.63 s) | 24 passed (8.36 s) | `connect-deadline-packaged-monitoring.xml`, `connect-deadline-packaged-settrace.xml` |

The same native selection was used in both layouts, from `tests/debugpy/test_api.py`, `tests/debugpy/test_attach.py`, and `tests/tests/test_subprocess_environment.py`:

- `test_connect_rejects_invalid_timeout`
- `test_connect_tcp_timeout_allows_retry`
- `test_get_debugger_endpoint_connect_lifecycle`
- `test_connect_arms_callers_after_configuration_wait`
- `test_subprocess_startup_abandons_disconnected_channel`
- `test_attach_connect_uses_independent_published_ports`
- `test_subprocess_environment_replaces_stale_credentials`

Ruff lint on changed Python files, the diff whitespace check, and all three import contracts passed. Direct scoped source review found no remaining actionable concern.

## Decisions

- 2026-12-17 — Use a per-attempt TCP timeout instead of adding a cancellation thread or changing the broader attach lifecycle. `None` retains default behavior; timeout leaves the caller free to retry.
- 2026-12-17 — Delay assigning adapter auth/access-token/parent class data until the socket connects, but do so before the channel starts, so a failed attempt does not publish that state and a successful channel still sees it.
- 2026-12-17 — Use an owned loopback fixture for native pending-TCP proof; keep its baseline observation separate from evidence of debugpy behavior.

## Risks / unknowns

- Local behavior and timing evidence is limited to Windows x64 on CPython 3.13.12. Other platforms and interpreters were not tested locally.
- Both backend settings were covered; there is no separate engine execution attestation. Explicit `None` is supported by inspection of the shared omitted-timeout branch, not by an independently named case.

## Learnings

- Keep the raw TCP fixture result distinct from proof of the public API contract. Capture any platform or timing limits discovered by native validation alongside the resulting evidence.

## Next steps

1. **Original coordinator / source PR-preparation owner:** Confirm the scoped preparation sequence and use the trusted owner for archival and any justified PR and sole Watcher handoff. Exit when the scoped handoff is complete.
2. **Original coordinator / source PR Watcher:** Once a PR exists, track applicable CI and address actionable feedback. Exit when required checks and review are satisfied.
3. **Original coordinator:** Handle protected merge under the existing authority. Exit when merge is confirmed.
