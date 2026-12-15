# Fix #426: `debugpy.listen()` under the Flask stat reloader

## Context

- Source: [microsoft/debugpy2#426](https://github.com/microsoft/debugpy2/issues/426). **Ready for PR preparation:** implementation, acceptance validation, and local source review are complete. PR preparation and archival, commit and push, PR creation, external CI and review, Watcher handoff, and merge are pending.
- Before the fix, a Flask stat-reloader exec child rerunning application startup failed on an unguarded `debugpy.listen()` because subprocess bootstrap had already started debugging. An eligible child can now use the original client-facing listener without guarding the startup call.
- In scope: startup admission and listen provenance in `server/api.py`; `server/_subprocess_bootstrap/sitecustomize.py` if needed; public `listen()` documentation; and the existing Flask integration test.
- Out of scope: [#518](https://github.com/microsoft/debugpy2/issues/518) owns `_create_endpoints_listener`, accept/read/close, and the adapter handshake. Do not modify those paths. Do not introduce a second listener or broaden ordinary `listen()` repeat semantics.

## Constraints & policies

- Preserve Python 3.10+ compatibility and existing import boundaries. Exercise both `sys.monitoring` and `sys.settrace` in the native DAP harness, reusing the existing Flask test.
- Retain failing-first and passing evidence, distinguish source from installed-package results, and verify the behavior without investigative instrumentation. Portable-wheel evidence does not replace a standard Linux build result.
- The planner writes and updates this plan only. No Git or publication by the planner. The trusted PR-preparation owner archives the plan at the authorized closeout gate. The lifecycle is one PR targeting `main` and one persistent source PR Watcher, with no Agent merge or PR assessment. Merge requires a separate explicit gate; otherwise hand readiness back to the coordinator.

## Acceptance Contract

1. **Observable change:** The first matching `listen()` in each recognized Flask stat-reloader exec generation returns the original client-facing listener endpoint. The child route remains debuggable without guarding the startup call.
2. **Success criteria:**
   - [x] A matching child returns the actual endpoint from the original `listen()`, including when both calls request `port=0`. It does not return the subprocess server port or start another listener.
   - [x] A real DAP session stops in the announced reloader child PID, then the route returns HTTP 200 after Continue, with both tracing backends.
3. **Regression guards:**
   - [x] Same- and different-endpoint repeats, and an in-process request mismatch, still reject.
   - [x] An unrelated auto-attached child of the same parent with the same marker and requested endpoint but different original Python argv still rejects; ordinary subprocess attach and regular attach remain unchanged.
4. **Scope boundary:** Only the recognized first matching call is eligible. No adapter handshake or listener transport changes.

## Strategy

1. Extend the existing Flask test and capture the unguarded failure before modifying product code. Keep the guarded scenario and the supplied same-parent negative control as comparisons.
2. Implemented in `src/debugpy/server/api.py`: a successful parent `listen()` records the requested and effective client endpoints, parent PID, connected server endpoint, and a digest of the original Python invocation. Exec `sitecustomize` takes up the record only after successful bootstrap, validating it against the current adapter, process, and marker. The first compatible out-of-process child `listen()` with an exact request match consumes the admission and returns the actual client endpoint without binding. Unrelated children, mismatches, in-process attempts, and genuine duplicates retain ordinary errors. Public docs and the existing Flask integration test were updated; #518 handshake code was not changed.
3. Verify the acceptance contract in the native harness and installed portable wheel, run related native regressions, and document the narrow public behavior. Record standard Linux build coverage separately.
4. Review the diff and evidence against the acceptance contract. Update the plan through the planner; after authorized closeout, the trusted host archives it before the PR is handed to the source Watcher.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Reproduction and root-cause checkpoint | Done per handoff | Investigation owner | Native baseline, endpoint distinction, and same-parent negative control captured; scoped RCA gate and adversarial rerun complete. |
| Failing-first regression | Done | Implementer | The existing Flask test captures the startup-guard failures on unchanged source. |
| Admission change and public docs | Done | Implementer | Only the first eligible child call succeeds with the original client endpoint; docs describe the exception; #518 scope remains untouched. |
| Acceptance and native regression validation | Done | Implementer | Both tracing backends pass; focused source and installed portable-wheel results are recorded separately from the unvalidated standard build. |
| Local source review and ready-for-PR milestone | Done | Reviewer / planner | Source ReviewService has no actionable findings; plan records readiness, evidence, and limits. |
| PR preparation and archival | Pending | Trusted PR-preparation owner | Archive the plan at the authorized closeout gate. |
| Commit, push, and PR | Pending | Publication owner | Commit and push the approved change and open one PR to `main` when authorized. |
| Source Watcher, external CI and review | Pending | Publication owner / coordinator | Hand off the PR to one persistent source Watcher and record external results. |
| Merge | Pending | Coordinator | Stop at the separate explicit merge gate. |

## Investigation log

These results were supplied by the handoff; the planner did not rerun them.

- Baseline: `main` at `e51979d5c9e9d2d1f3d130aab80ad9a7a8bca6c1`, WSL Ubuntu, CPython 3.13.5, Flask 3.1.2, Werkzeug 3.1.3 stat reloader. Real DAP runs on both tracing backends showed unguarded exit 1 in `_starts_debugging`; the guarded case stopped in the announced child PID and returned HTTP 200 after Continue. Source and installed portable wheel each recorded two failed and two passed cases. Evidence: `issue426-ext4-baseline.txt`, `issue426-packaged-baseline.txt`.
- Live `pdb` with monitoring observed the adapter/writer startup in the parent and the startup guard in the exec child. Bootstrap received server port `37939`, distinct from client port `48757` returned by the parent in that run. A genuine independent repeat reached the same guard; the exception shape alone does not distinguish reloader reuse from an ordinary repeat.
- The native same-parent negative control distinguished a genuine reloader child matching `sys.orig_argv` from an unrelated auto-attached child with different argv and the same marker and endpoint. The unrelated call was verified to fail before the parent proceeded. Evidence: `issue426-negative-control.txt`.
- Scoped RCA gate: PASS. RCA adversarial review: SURVIVED, with an independent rerun and trace reads.
- Native regression on WSL Ubuntu (CPython 3.13.5, Flask 3.1.2, Werkzeug 3.1.3): `p0`/fixed × monitoring/settrace rejected all four cases at the startup guard on unchanged source (`issue426-regression-red.txt`); candidate source passed all four (`issue426-regression-green.txt`). The final related source gate passed 106 tests (`issue426-focused-final.txt`). Ruff passed on changed files; all three import contracts held.
- The installed portable wheel passed all four cases (`issue426-packaged-green.txt`), including the exact announced child PID in both generations. The real Flask stat reloader exercised two generations per test: each returned the endpoint once and then rejected a duplicate; a separately launched script with the same parent, port, and marker was rejected. The route returned HTTP 200 after the DAP stop and Continue.
- Source ReviewService completed with no actionable findings (`issue426-source-review.json`); no GitHub approval is asserted. Earlier isolated synthetic port clashes were addressed by selecting available loopback ports dynamically in the test, with no product adjustment.

## Decisions

| Recorded | Decision | Rationale |
| --- | --- | --- |
| 2026-12-14 | Require complete reloader provenance, successful exec bootstrap, immediate prior owner, invocation fingerprint, and matching request; consume the metadata in the child. | A marker, endpoint, or guard exception alone cannot distinguish an eligible reloader child from an unrelated or ordinary repeated call. |
| 2026-12-14 | Return the original client-facing endpoint without creating a listener; leave handshake and listener transport to #518. | The bootstrap server port is not the endpoint returned by the original `listen()` call. |
| 2026-12-14 | Validate both tracing backends from source and an installed portable wheel; record the standard Linux build limitation. | Source and packaged bootstrap are both relevant; `cc` is not currently available for a standard Linux build. |

## Risks / unknowns

- Coverage is limited to the recorded WSL environment; no external CI or GitHub review has run. The portable wheel was built, installed, and tested without WSL compiler or dependency changes. The standard Linux wheel was not validated because `cc` was unavailable.

## Learnings

- Record client and server endpoints separately. A matching failure message does not establish that a child is eligible for listener reuse.
- Keep the same-parent, different-invocation negative control alongside the positive DAP result.

## Next steps

1. **Trusted PR-preparation owner:** Prepare the change and archive this plan at the authorized closeout gate. Exit when the preparation checklist and archival are complete.
2. **Publication owner:** At the authorized publication gate, commit and push the change, open one PR to `main`, and hand it off to one persistent source Watcher. Exit when the PR and Watcher handoff are recorded.
3. **Coordinator:** Record external CI and review outcomes and stop at the separate merge gate unless explicitly authorized.
