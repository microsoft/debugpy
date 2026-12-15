# Fix #304: Preserve function breakpoints on invalid replacement

**Status (2026-12-01):** Implementation ready for PR preparation. The scoped handler correction, native acceptance and regression runs (six red → six green), and scoped review and quality gates are complete. Archival, the final commit and exact committed-candidate replay, publication, and source Watcher handoff remain pending.

## Context

- Source: [microsoft/debugpy2#304](https://github.com/microsoft/debugpy2/issues/304). Authority: approved DebugpyFix handoff, with [tracking clearance](https://github.com/microsoft/debugpy2/issues/304#issuecomment-7305495764) and the coordinator lifting the checkout hold.
- User impact: a rejected `setFunctionBreakpoints` request currently discards active function breakpoints, so execution can skip a stop the debugger had already installed.
- Goal: a request that fails existing entry validation must leave active function breakpoints intact and install none of the submitted entries. Successful replacement, explicit clearing, breakpoint ID behavior, and the DAP response shape stay unchanged.
- Scope: the shared debugpy2 DAP server function-breakpoint replacement handler and the focused regression in the existing `tests/debugpy/test_breakpoints.py`. No constructor, tracing-engine, stop-behavior, other-handler, or #6 refactor changes.

## Acceptance Contract

1. **Observable change:** After a rejected function-breakpoint replacement, continuing still hits the original breakpoint and does not hit a breakpoint from the rejected request.
2. **Success criteria:**
   - [x] With an original breakpoint already hit, submit a valid replacement entry followed by an entry missing its `name` or with an invalid condition. Each request fails with the existing DAP failure shape; continuing hits the original breakpoint again with its existing ID, and the valid prefix never produces a breakpoint hit.
3. **Regression guard:**
   - [x] A valid nonempty request replaces the old list: the new breakpoint hits and the old one no longer does; successful response and ID behavior stay as before.
   - [x] A valid empty list succeeds and clears the active function breakpoints. Subsequent execution reaches the expected source-line stop without another function-breakpoint hit.
   - [x] The focused cases and related breakpoint file pass in the selected native scope: CPython 3.15.0b3 on Windows AMD64, using repository fixtures for monitoring launch, monitoring CLI attach, and settrace launch.
4. **Scope boundary:** Correct rejected replacement in the shared handler; do not change validation rules, constructors, tracing engines, stop handling, other DAP requests, ID semantics, successful or failed response shape, or the #6 refactor.

## Constraints & policies

- Keep this as the single active plan in the existing App-assigned worktree. The planner records supplied facts and decisions only: no product edits, test runs, Git, archival, or publication by the planner. No new strategy discovery.
- Use the repository's existing native DAP harness and fixtures. Retain the actual red and green results separately, compare observed responses and stop identities, and verify behavior without investigative instrumentation. Preserve creation-owned cleanup. Evidence identifiers below are private and relative to the session artifact root; do not publish their contents or use them as public links.
- At PR preparation the trusted host archives this plan before final commit, validation, and publication under the entrusted sequence. Use only the existing source PR Watcher and verify it beyond the initiating turn. Review and CI remain separate follow-up; merge is human-owned, and release is not authorized.

## Strategy

1. **Proven starting point:** Keep the existing red regression and the accepted root-cause evidence as the comparison baseline. No further RCA is required by the handoff.
2. **Correct the mutation order:** Leave the current inputs, validation, and installation behavior intact. Defer the existing clear until the full submitted list has passed validation, then clear before installing the validated replacement. An empty validated list must still clear. This is a correction to the original registry mutation, not a downstream stop guard.
3. **Verify and close out:** Rerun the identical native cases and the related breakpoint file in the same prepared scope. Compare the failure response and stop sequence against the red proof and check successful replacement and empty clearing. Review the scoped diff and applicable quality gates, then checkpoint verified results before the trusted host's PR-preparation sequence.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Record scope and acceptance | Done | DebugpyFix coordinator / planner | Approved observable behavior, regression guards, and non-goals recorded. |
| Capture unchanged native baseline and environment | Done | DebugpyFix worker | Related file passed on the unchanged product base; prepared environment and baseline reports retained. |
| Add and demonstrate native red regression | Done | DebugpyFix worker | Same validation failure on all six cases; red is the missing second original stop, with no setup failures and owned cleanup verified. |
| Establish and challenge root cause | Done | RCA gate and adversary | Native handler ordering and independent registry observations agree; `RCA_GATE: PASS`, `RCA_ADVERSARY: SURVIVED`. |
| Correct the shared handler | Done | Implementer | Full validation precedes the existing clear; installation, clearing, and unrelated paths retain existing behavior. |
| Verify native behavior and regressions | Done | Implementer | Identical focused cases and `tests/debugpy/test_breakpoints.py` pass without investigative instrumentation; compare failure response and stops; retain actual results, cleanup, and fixture limits. |
| Review scope and quality gates | Done | DebugpyFix coordinator | Review confirms the approved handler/test scope and no response, ID, or unrelated behavior drift; applicable quality gates and their outcomes are recorded. |
| Record ready-for-PR checkpoint | Done | Planner via coordinator-supplied `UPDATE` | Plan reflects actual verification/review results, remaining limits, and readiness; no archival by the planner. |
| Prepare and publish entrusted PR | Pending | Trusted PR-preparation host | Archive and verify the plan, commit the exact scope, reconcile with remote `main`, and run the related native file in a clean source-bound environment on the exact committed candidate before pushing and publishing the PR. Verify the pushed branch and PR. |
| Verify Watcher handoff | Pending (post-publication) | DebugpyFix coordinator / source PR Watcher owner | Hand off the published PR to exactly one retained source Monitor (PR Watcher) and verify activity after the initiating turn. CI, formal PR review, and human merge remain pending separately. |

## Investigation log

Supplied evidence as of the handoff; no tests or probes were run by the planner.

| Check | Observed result | Private artifact identifier |
| --- | --- | --- |
| Baseline | Product base `de0f1a71de971dc3a383c91b434dd6b8478a89b3` matched live `origin/main` at the handoff's check. Unchanged native breakpoint file: **130 passed**. Installed and running debugpy-eng MCP **0.2.64** verified in the handoff. | `issue-304/main-breakpoint-file-baseline/tests.json` — SHA-256 `8c385a9c7b30c889ffd271322d559876a4153d5885f8160750a1f7f8af25bc0a` |
| Native red | `tests/debugpy/test_breakpoints.py::test_invalid_function_breakpoint_replacement`: six failures at the intended second original stop, no setup failures, owned cleanup verified. The original breakpoint hit, the ordered mixed replacement was rejected, and continuing reached only the final source-line stop on unchanged product code. The regression also checks normal replacement and empty clearing once the second original stop is restored. | `issue-304/red-dap-regression/tests.json` — SHA-256 `08ba8a798687448e73f8372bedbbb46a459d234552608c9fb22e2ca8a8b391ce` |
| Prepared environment | Same clean source-bound environment. A mirror 404 was recovered through source `run.py call` with a process-local upload cutoff against the same approved feed, with no dependency change. | `issue-304/main-environment-cutoff/environment.json` — SHA-256 `a5034c15a23bea5a542066841d24555c1349a087db961156bad05ab2d503c69e` |
| Producer correction and scoped diff review | The existing clear now follows full name, condition, and hit-condition validation and precedes construction. The red regression is unchanged. Direct review found no other mutation or response changes. Validation, registry implementation, engines, return shape, source and exception handlers, and the #6 refactor are unchanged. This corrects the producer, not the tracing cache or reporting. | Coordinator-supplied diff review. |
| Native green: focused | Original and new function-breakpoint tests: **12/12 passed**, with all **six red cases now green**. Windows AMD64, CPython 3.15.0b3; fixtures cover monitoring launch, CLI attach with monitoring configuration, and settrace launch. Installed MCP **0.2.64**, cleanup verified, no investigative instrumentation. | `issue-304/green-dap-regression/tests.json` — SHA-256 `7c7ee8d6608bf48fa52bed7de0265a10859d611e4609129ea977d260594a1846` |
| Native green: related file | `tests/debugpy/test_breakpoints.py`: **136/136 passed** in the same interpreter/platform scope via installed MCP **0.2.64**, with cleanup verified and no investigative instrumentation. | `issue-304/green-breakpoint-file/tests.json` — SHA-256 `d778ab33a1151ab8d9f532df4b64795f1ac84c7fe6a71fe929bb4e540b8b7a55` |
| Green DAP transcript comparison | All six transcripts matched expected metadata and received DAP values. Each rejection returned its unchanged expected invalid-request message; original ID `-1` hit again with no valid-prefix stop; valid replacement ID `-11` stopped next; empty replacement succeeded with `breakpoints: []`; then only source sentinel `-2` stopped execution. No change in stop reason, ID behavior, or failure formatting. | Six retained green server transcripts from the focused run. |
| Scoped quality gates | `git diff --check` and the repository Ruff check on changed source and test passed. The existing test file required no workflow list edit. | Coordinator-supplied gate results. |
| Local source review | Lightweight source ReviewService completed with a valid result through its documented CLI route after the App MCP could not obtain a unique native adapter before PR start. One informational observation confirmed that mutation moved after validation; no actionable findings. The separate review environment lacked pytest and did not supply the native proof above. No GitHub review or approval was posted, and no Watcher was started for local review. | `issue-304/source-review-cli.json` — SHA-256 `cbf73af34ac46088f36b7102b3ab841642c4831b751cb9b8e43536b7d5c4c4cd` |
| Remote base recheck | Remote `main` was rechecked at `de0f1a71de971dc3a383c91b434dd6b8478a89b3`. The assigned branch is not yet remotely published. | Coordinator-supplied recheck. |

- **Verified root cause (`RCA_GATE: PASS`):** `_BreakpointsHandlers.setFunctionBreakpoints_request` calls `FunctionBreakpoint.clear()` before name, condition, and hit-condition validation. The shared registry clears `_all` and `_by_name` before engine invalidation. The unchanged native wire trace captured the live handler stack and matched ordered input: original breakpoint ID `-1`, expected rejection, then source sentinel `-2` after continue, with no intervening reset or other request.
- **Independent challenge (`RCA_ADVERSARY_ACTION: run`; `RCA_ADVERSARY: SURVIVED`):** The adversary matched six live transcripts and exercised the real handler and serializer with tracing inactive. Both malformed inner requests emptied both registry maps. An invalid outer list left both maps unchanged; normal replacement and empty clearing passed. This isolates the mutation to the authoritative registry, not downstream caches or teardown. No open RCA falsifier was reported.
- **Pending validation:** Replay the related native file in a clean source-bound environment on the exact committed candidate. The green results above are worktree evidence, not committed-candidate or CI evidence.

## Decisions

| Recorded | Decision | Rationale |
| --- | --- | --- |
| 2026-12-01 | Complete existing validation before clearing the registry; clear before installing the validated list. | Both independent evidence paths identify the premature clear. Moving the mutation preserves existing entries on rejection without installing a prefix or changing valid replacement and clearing. |
| 2026-12-01 | Use the same native DAP scenarios in the prepared fixture scope for green verification. | Stop identity and order distinguish a preserved original from an installed prefix or a source-line sentinel; the failed response alone does not establish that. |
| 2026-12-01 | Keep archival and publication with the trusted host, and hand off to one source Watcher. | The original task entrusts PR preparation and monitoring, not planner Git actions, merge, or release. |

## Risks / unknowns

- Keep the 130-pass baseline separate from the worktree green runs. Exact committed-candidate validation remains pending.
- Native evidence is bounded to CPython 3.15.0b3 on Windows AMD64 and the specified fixture variants. It establishes DAP behavior, not independent inspection of callback registration or coverage of a broader Python, platform, or fixture matrix.
- The scoped local review is not formal PR review or approval. Archival, commit, push, PR publication, source Watcher handoff and cross-turn evidence, CI, formal PR review, and human merge remain pending.

## Learnings

- For rejected replacement, check the existing breakpoint's next stop and the absence of a valid-prefix hit, not just the error response. A handler-plus-serializer check with tracing inactive can distinguish registry mutation from tracing-cache or teardown effects.

## Next steps

1. **Trusted PR-preparation host:** Archive and verify this checkpoint under `.github/plans/archived/` before the final commit. Exit: the archived plan preserves this checkpoint and is the path for later updates.
2. **Trusted PR-preparation host:** Commit the exact scope, reconcile remote `main` before publication, and replay the clean source-bound environment and `tests/debugpy/test_breakpoints.py` on the exact committed candidate SHA. Exit: the final candidate SHA and passing native replay are retained.
3. **Trusted PR-preparation host / DebugpyFix coordinator:** Push the validated candidate, publish the entrusted PR, and transfer to the single retained source Monitor. Exit: published branch and PR are verified, with one source Monitor owning follow-up.
4. **DebugpyFix coordinator / source PR Watcher owner:** Verify continued Watcher activity beyond the initiating turn. Exit: cross-turn evidence is retained; CI and formal PR review remain separate source lifecycle work, and merge remains human-owned.
