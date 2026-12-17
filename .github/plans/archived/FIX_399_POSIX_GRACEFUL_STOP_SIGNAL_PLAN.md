# Issue #399: POSIX graceful Stop with SIGTERM

**Status:** Ready for PR preparation. Implementation, focused coverage, native validation, and source review are complete. Archival, publication, Watcher handoff, hosted CI, and human merge are pending.

**Checkpoint:** 2026-12-16 — implementation evidence and source review recorded before archival.

## Context

- Source issue: [microsoft/debugpy2#399](https://github.com/microsoft/debugpy2/issues/399). The handoff reports that it is open, with no assignee, comments, attached artifacts, or open PR claiming it.
- Goal and user impact: A POSIX debug launch can set `onTerminate` to `SIGTERM`. Stop delivers a real SIGTERM even if the debuggee is stopped at a breakpoint, giving an installed handler a chance to clean up and choose the exit status reported to the client.
- Scope: Shared `onTerminate` startup validation and terminator, the existing native main-thread interruption helper, focused native tests, and docs. Non-goals: arbitrary signals and changes to #559 target/argument or entry hunks.
- Starting point, per handoff: `043ebcb0fa947b0853a122b99344a839d6708d67`.

## Acceptance Contract

1. **Observable change**: Stop on a POSIX debug launch configured with `onTerminate: SIGTERM` delivers process-directed POSIX SIGTERM; the installed handler runs and the client receives the handler-selected exit status.
2. **Success criteria**:
   - [x] With the debuggee running, DAP Stop runs the installed SIGTERM handler on the main thread and reports its chosen exit status, 23, on both tracing backends.
   - [x] With the debuggee stopped at a breakpoint, DAP Stop lets the installed SIGTERM handler run on the main thread and reports exit status 23 on both tracing backends.
   - [x] Explicit SIGTERM is rejected for Windows, attach (including PID attach), and `noDebug`; unsupported values are also rejected. The Windows guard was tested with a substituted platform, not Windows DAP.
   - [x] Automatically generated subprocess attach configuration strips SIGTERM and retains `KeyboardInterrupt` when configured; explicit attach requests still reject SIGTERM.
3. **Regression guard**:
   - [x] Omitted `onTerminate` and `kill` retain forceful Stop behavior.
   - [x] `KeyboardInterrupt` retains the existing native SIGINT path and behavior.
   - [x] SIGTERM reuses server acknowledgement and trace-safe main-thread interrupt/resume; the running and breakpoint-stopped DAP cases exercise that flow.
   - [x] The shared forceful second-Stop fallback is unchanged and covered by the existing `KeyboardInterrupt` regression.
   - [ ] Dedicated SIGTERM second-Stop case: not run; shared fallback coverage is not a direct SIGTERM second-Stop result.
4. **Scope boundary**: No arbitrary-signal support or #559 target/argument or entry edits. Subprocess stripping is limited to automatically generated attach configuration.

## Constraints & policies

- Keep shared termination behavior in its existing owner and preserve adapter/launcher/server import boundaries and Python 3.10+ runtime compatibility.
- Use owned Ubuntu WSL for direct debugpy2 DAP proof with `sys.monitoring` and `sys.settrace`. Include proof against a packaged, non-editable installation. Record platform, interpreter, backend, layout, exact selection, outcome, and any unverified combinations rather than inferring coverage.
- Put observable behavior in the native DAP harness and isolated checks in the internal harness where appropriate. Use owned environments and identity-safe process cleanup. No shared Podman, shared Windows PID teardown, hosted scratch, or hosted reruns.
- No merge, approval, Agent merge, or assessment. This plan records the original direct task's lifecycle scope only; it grants no new publication authority.

## Strategy

1. Implement SIGTERM within the existing shared startup validation and graceful terminator. Keep explicit rejections distinct from the generated subprocess attach normalization. Preserve the existing native SIGINT path.
2. At the existing pending-callback boundary, deliver process-directed POSIX SIGTERM to the debuggee itself (`kill(getpid(), SIGTERM)`), not a simulated Python exception. Reuse server acknowledgement, trace-safe main-thread interrupt/resume, and forceful fallback on a second Stop.
3. Add focused native acceptance and regression tests and document the supported configuration and exclusions. Retain direct result evidence, including handler execution and the DAP exit status for both running and stopped targets. Inspect runtime state if focused evidence cannot distinguish the relevant delivery or resume ordering, and verify behavior again without investigative instrumentation.
4. Review the validated diff for conformance and #559 disjointness. At the PR-preparation handoff, the trusted host or source publication owner archives the plan through the source closeout, publishes one PR within the original authority, and retains one persistent source PR Watcher after validation, review, and archival. Subsequent plan updates use the archived path.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Materialize approved plan | Done | Planner | Issue, scope, acceptance and evidence state recorded in this artifact. |
| Implement graceful SIGTERM | Done | Direct native host | Supported launch behavior and explicit rejection/implicit stripping match the acceptance contract; existing Stop behavior remains intact. |
| Add focused tests and docs | Done | Direct native host | Running and breakpoint-stopped DAP cases, focused validation and regression coverage, and README update recorded. Second-Stop coverage is shared, not SIGTERM-specific. |
| Verify native behavior | Done | Direct native host | Direct Ubuntu WSL DAP results retained for monitoring and settrace, with packaged proof and coverage limits recorded. |
| Review and hand off to PR preparation | Done | Direct native host | Exact candidate reviewed with no actionable findings and final #559 disjointness recorded; ready for source closeout. |
| Archive, publish and hand off to monitoring | Pending | Trusted host/source publication owner | Plan archived via PR preparation, one PR confirmed, and one persistent source Watcher retained; no merge or approval. |
| Hosted CI and human merge | Pending | Source Watcher / authorized human | Hosted checks reported on the published candidate; any approval or merge remains a separate human decision. |

## Investigation log

- Implemented POSIX debug launch only. SIGTERM is process-directed, not process-group-directed, and uses the existing native trace-safe interruption flow. Explicit Windows, attach/PID attach, `noDebug`, and unsupported values reject; generated subprocess attach offers strip SIGTERM and retain `KeyboardInterrupt` when configured. README updated.
- Editable (`issue399-linux-candidate.log`): 4/4 DAP acceptance cases passed on isolated Ubuntu WSL x86_64, CPython 3.13.5 (`sys.monitoring` and `sys.settrace`, each running and breakpoint-stopped).
- Clean wheel (`issue399-clean-wheel.log`): 26/26 DAP cases passed (the same four SIGTERM cases plus existing forceful/default and `KeyboardInterrupt` Stop regressions), and 70/70 focused internal cases passed (including the substituted Windows guard, unsupported configurations, subprocess normalization, and native interrupt contract). Verified that candidate Python code and the updated native helper loaded from `site-packages`. The SIGTERM handler asserted the actual signum and main-thread execution, printed its marker, and DAP reported exit code 23.
- An earlier incremental wheel reused a stale C object. It was discarded in favor of a clean build; this was not a product failure.
- Ruff changed-file lint passed; import-linter kept 3/3 contracts (`issue399-import-contracts.log`). No hosted reruns or shared process cleanup were performed.
- Source ReviewService reviewed the exact candidate before archival and found no actionable findings (`issue399-source-review.json`). Final product hunks were disjoint from #559 at `7c173f36992ff05805849c7093ae85206350296a` against the same base `043ebcb0fa947b0853a122b99344a839d6708d67`. No competing assignment was identified.

## Decisions

- **2026-12-16 — Real process-directed POSIX SIGTERM.** An installed handler must see an actual signal and be able to choose the reported exit status. Preserve native SIGINT for the existing option.
- **2026-12-16 — Reuse the graceful Stop lifecycle.** Keep acknowledgement, trace-safe main-thread interruption/resume, and second-Stop escalation shared rather than introducing a separate termination lifecycle.
- **2026-12-16 — Restrict SIGTERM to POSIX debug launch.** Reject explicit unsupported requests; strip the setting only from automatically generated subprocess attach configuration to avoid carrying a launch-only option into attach.

## Risks / unknowns

- No Windows DAP or macOS execution. The substituted Windows guard is not native Windows proof, and the Ubuntu WSL run does not establish a broader platform or Python-version matrix.
- Forceful second-Stop fallback is covered by the existing `KeyboardInterrupt` regression on the unchanged shared path. No dedicated SIGTERM second-Stop run.
- Hosted CI is pending. No approval or merge is authorized by this handoff.

## Learnings

- An incremental wheel can reuse a stale native object. The clean-wheel run confirmed that both the candidate Python code and updated native helper were loaded from the packaged installation.

## Next steps

1. **Trusted host/source publication owner:** Follow source PR preparation within original authority. **Exit:** Archive this plan through the source closeout and confirm one published PR. Use the archived plan path for subsequent updates.
2. **Source publication owner:** Hand off the published PR. **Exit:** One persistent source Watcher is confirmed.
3. **Source Watcher / authorized human:** Report hosted CI on the published candidate. **Exit:** CI disposition is known; any approval or merge occurs only under separate human authority.
