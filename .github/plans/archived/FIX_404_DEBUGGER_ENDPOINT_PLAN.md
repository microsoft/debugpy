# Issue #404: Expose the active debugger endpoint

**Status:** Implementation complete and plan archived. Focused native and packaged validation and local review are complete.

## Context

- Source: [microsoft/debugpy2#404](https://github.com/microsoft/debugpy2/issues/404).
- Goal: Let Python callers query the active debugger address with `debugpy.get_debugger_endpoint() -> Endpoint | None`, without relying on whether an IDE is attached.
- Non-goals: Change socket binding or authentication policy, expose authentication data, change DAP detach/reattach semantics, or run the fix-loop workflow.

## Acceptance Contract

1. **Observable change:** The public query returns the active endpoint, or `None` when no underlying listener or transport is active.
2. **Success criteria:**
   - [x] Before startup and after failed startup, the query returns `None`. The fixed-port in-process test checks this after trying to bind an occupied port.
   - [x] After a successful `listen()` on an owned ephemeral loopback port, the query returns the actual public address returned by `listen()`, including in-process adapter mode; it does not return the requested port `0`.
   - [x] After a successful `connect()` to an owned loopback peer on an ephemeral port, the query returns the destination address without authentication data.
   - [ ] After the underlying listener or transport ends, the query returns `None`. Native evidence covers inactive connect after transport EOF; no separate listener shutdown proof was supplied.
   - [ ] A forked child does not report the parent's endpoint as active. The reset was reviewed in source, not executed on Windows.
3. **Regression guard:**
   - [x] IDE attachment is not a prerequisite. DAP detach does not clear a still-active endpoint or prevent reattachment. Native evidence covers in-process detach/reattach.
   - [x] Preserve the existing Werkzeug startup replay result and lazy public API imports. Replay was exercised natively; the API uses the lazy bridge.
4. **Scope boundary:** Endpoint reporting only; no binding, authentication, or DAP behavior changes.

## Constraints & policies

- Keep server imports lazy through the public API bridge and preserve repository import boundaries and Python 3.10+ runtime compatibility.
- Use the target's native regression harness. Use focused internal coverage for isolated state and DAP scenarios for observable session behavior. Retain failing and passing evidence where applicable, including the actual platform, interpreter, layout, and applicable tracing backends. If the causal claim depends on runtime state or ordering that a focused test cannot distinguish, inspect it with the debugger and confirm the behavior again without investigative instrumentation.
- Exercise the focused cases in editable and packaged installations. Record coverage limits, including fork where unavailable; a single interpreter/layout does not establish full parity. For tracing changes, repository policy requires relevant monitoring and settrace cases; no tracing changes are in scope.
- Use creation-owned loopback endpoints and clean up only the processes and other resources created for validation. Keep private evidence private.

## Strategy

1. Add the public query via the existing lazy bridge. The approved direction is to store only the endpoint, then read the liveness of the owning listener or transport under the startup lock. Keep reporting separate from IDE attachment, preserve Werkzeug replay, and avoid carrying active state into a forked child.
2. Verify the acceptance contract using the native harness and owned real ephemeral loopback endpoints for listen and connect. Capture actual results for editable and packaged layouts before marking the behavior verified.
3. After implementation and validation, hand off to the trusted PR-preparation owner. That owner follows existing archival rules, then handles the authorized push and single PR. Hand off that PR to one persistent source PR Watcher. Protected merge remains with the coordinator.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Public API and lifecycle reporting | Complete | Implementer | Public query reflects successful startup and actual listener/transport liveness while preserving the regression guards. |
| Focused regression coverage and evidence verification | Focused native proofs complete; packaged tox gate passed | Implementer / validation owner | Acceptance scenarios exercised with real owned loopback endpoints; editable and packaged results plus platform/backend limits recorded. |
| PR preparation and source Watcher handoff | Plan archived; downstream lifecycle tracked by source Watcher | Trusted PR-preparation/publication owner | Branch pushed, one PR opened, and one persistent source Watcher confirmed. |

## Investigation log

- Source findings supplied by caller: the startup decorator serializes successful startup; `_startup_adapter` channel closure is independent of `Adapter.instance` during IDE disconnect; the in-process listener lifecycle is guarded by `_startup_lock`.
- Overlap assessment supplied by caller: #559's public API hunk is limited to `CliOptions`, plus early README changes; #562's server API hunk is limited to startup variable defaults, plus README NumPy and a `test_api.py` hunk near line 971. The implemented hunks are disjoint from #559 and #562.
- Implementation checkpoint: the lazy API bridge and serialized server startup publish only the client-facing `listen()` address or the outgoing `connect()` address. The query returns `None` before startup, after failed bind or transport EOF, and for automatic subprocess bootstrap alone. A still-available in-process listener or broker transport remains visible across IDE detach for reattach. Werkzeug replay publishes the original address. The fork hook clears the process-local snapshot. Binding and authentication behavior are unchanged.
- Native pytest on Windows CPython 3.13.12: 4 passed under monitoring and 4 passed under forced settrace for active/inactive connect, loopback ephemeral listen, and in-process detach/reattach. Separate Werkzeug replay selection: 4 passed across existing monitoring/settrace and fixed/ephemeral parametrization.
- Private native receipt and test-result names: `issue-404-native-monitoring-final.json/tests.json`, `issue-404-native-settrace.json/tests.json`, and `issue-404-native-reloader.json/tests.json`.
- The initial raw-peer scenario hit Session teardown waiting for a DAP `terminated` event that the raw peer does not send. The test now explicitly waits for the owned process to exit and passes.
- Source ReviewService lightweight local review completed with no actionable findings. Its default pytest environment lacked `pytest_timeout`; use the native-runner results above as test evidence. Ruff and diff check passed.
- Packaged tox on Windows CPython 3.13.12: `tox -e py313 -- tests/debugpy/test_api.py -k 'get_debugger_endpoint or listen_handshake_allocation or listen_in_process_debug_adapter or second_connect or listen_after_connect' -q` built and installed an sdist (without `--develop`); 10 tests passed.
- The isolated tox interpreter loaded `debugpy` from its `site-packages`. With `DEBUGPY_USE_SETTRACE=1` plus per-test backend parametrization, 8 focused endpoint and Werkzeug replay cases passed: `test_get_debugger_endpoint_connect_lifecycle`, dynamic IPv4 `test_listen_handshake_allocation`, `test_listen_in_process_debug_adapter`, and `test_flask_reloader_reuses_api_listener`.
- No PR, CI, Watcher handoff, approval, or merge has been completed. No approval or merge was delegated.

## Decisions

- 2026-12-16 — Report transport or listener liveness rather than IDE attachment so a DAP detach does not hide a still-active endpoint.
- 2026-12-16 — Store only the endpoint and check the matching lifecycle under the startup lock. Return the public listen address or the connect destination, never authentication data.
- 2026-12-16 — Preserve existing startup replay and do not inherit active endpoint state in a forked child. Keep PR preparation and monitoring separate from protected merge.

## Risks / unknowns

- The fork reset was reviewed in source but not executed on Windows. The native results are limited to Windows CPython 3.13.12 and do not establish coverage across the supported platform/interpreter matrix.
- Backend configuration identifies how each test run was configured; it does not itself prove tracing instrumentation ran.
- The packaged passes cover focused selections only; the full matrix was not run.

## Learnings

- The in-process detach/reattach test shows that IDE detach is distinct from listener shutdown. The raw-peer test must wait for owned process exit rather than a DAP termination event.

## Next steps

**Publication owner:** Push, open one PR, and hand it off to one persistent source Watcher. The coordinator retains protected merge ownership.
