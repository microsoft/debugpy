# #309: DAP `breakpointLocations` for file-backed Python

**Status (2026-12-02): Ready for PR preparation.** Implementation, documentation, isolated environment preparation, focused native and quality validation, and fresh local source SDK review are complete for tracked raw diff SHA-256 `60622b1e56f23432016086f78d252cbd2709020486135d359ebfa0b59346b7f8` against `8e8e774aac29be083ecd450d8d012935358d60e8`. This is a local readiness milestone only; trusted archival, publication, required CI, GitHub review, and Watcher continuity remain unfinished. Merge is not authorized.

## Context

- **Source:** [microsoft/debugpy2#309](https://github.com/microsoft/debugpy2/issues/309). At the fresh handoff the issue was open, its body supplied the requirements, and there were no comments, issue artifacts, or PR.
- **Goal and user impact:** A DAP client can discover where breakpoints can be placed in a bounded source range without setting, replacing, or clearing breakpoints.
- **Current worktree:** The user resumed the DebugpyCode end-to-end attempt on `heejaechang-support-breakpoint-locations-309`. The supplied live `main`, clean initial HEAD, and reviewed base are `8e8e774aac29be083ecd450d8d012935358d60e8`. No other shared worktree or prior owner is inherited. No existing PR or Watcher was present at the pre-publication checkpoint.
- **Scope:** Only the dedicated #309 feature. Leave umbrella issue #15, the previous session, and the engineering toolset untouched. No additional issue worktree, issue session, or release. The planner owns this artifact only; DebugpyCode owns the resumed attempt and its gated handoffs. This handoff does not authorize merge.

## Acceptance Contract

1. **Observable change:** `initialize` advertises `supportsBreakpointLocationsRequest`. A `breakpointLocations` request for file-backed Python returns executable source positions without modifying configured breakpoints.
2. **Success criteria:**
   - [x] One-file discovery returns executable line/column positions and deduplicates them.
   - [x] One-file results match the expected sorted order, and the asserted mixed range excludes blank and comment-only lines.
   - [x] The search uses UTF-16 column bounds and negotiated zero-/one-based coordinates in the asserted cases.
   - [x] Starts exactly at equal column bounds are included. In the asserted default-bound cases, omitted `endLine` uses `line`, and omitted columns default to the first/last positions as applicable.
   - [x] Discovery returns the exact position when both coordinates are zero-based, when only lines are zero-based, and when only columns are zero-based. Passing the returned position to `setBreakpoints` verifies placement at that exact position (including column bounds when available), and the program stops on the breakpoint ID returned by `setBreakpoints`.
   - [x] When detailed source columns are unavailable, executable positions are reported by line only and can be placed at the exact discovered line. The floor-interpreter proof includes a comment-only file to guard against a synthetic breakpoint location.
   - [ ] The line-only fallback excludes blank and comment-only text from mixed ranges. The supplied mixed-range and floor-interpreter results do not separately establish this combination.
   - [x] The tested invalid columns and unavailable files produce normal DAP request failures, not empty successes.
   - [x] The tested valid range with no executable locations succeeds with an empty `breakpoints` array.
   - [ ] Other malformed requests and unsupported sources produce normal DAP request failures, not empty successes. Native coverage is incomplete for these variants.
3. **Regression guard:**
   - [x] A breakpoint configured before discovery still hits afterward with the same breakpoint ID.
   - [x] Focused regression cases for existing breakpoint behavior, execution, and source aliases pass; the checkpoint records the tested areas and limits.
4. **Scope boundary:** File-backed Python only. No extension to templates or generated source; discovery does not execute source or invoke application loaders.

The checkboxes track directly demonstrated behavior in this run only. Unchecked means not yet evidenced, not failed. The previous attempt's results are retained under the historical investigation log.

## Constraints & policies

- Put native regression coverage in the existing CI-listed `tests/debugpy/test_fine_grained_execution.py`; no new test file. Document the capability in `README.md`.
- Use the isolated source native pytest owner, keeping automation and debugger interpreters separate. Record the actual interpreter, platform, applicable tracing backends, DAP results, relevant regression checks, and any unverified or unsupported combinations. Fixture/backend selection is not by itself proof of runtime engine execution.
- Before publication, retain a fresh full local source ReviewService result for the exact current candidate with explicit `session_backend: sdk`, no model override, and evidence of actual reviewer and synthesis execution and model use. This is new review work, not a fallback or replay. No App bridge, old-owner recovery, or substitution of an old review receipt.
- PR preparation, archival, and publication stay with the trusted host/source owners and are conditional on verified current native evidence, current candidate checks and review, and the original preparation and publication gates. Record the exact PR identity and creation path if published. Only after a verified PR, hand off to one persistent SDK source PR Watcher and retain evidence of ownership and continuity across idle. Required CI, reviews, and branch protection are separate; readiness or green status is not permission to merge.

## Strategy

1. **Capability and source lookup.** Use the shared capability and existing forwarding to the server's breakpoint handler layer. Reuse path mapping or file-backed source-reference resolution without registering or mutating breakpoint state.
2. **Location discovery.** Read and compile one source snapshot without executing it or invoking application loaders. Reuse existing executable-line and instruction-column extraction. Filter the reported starts using inclusive bounds, then return sorted, deduplicated locations. Use line-only positions with non-code text excluded when detailed positions are unavailable.
3. **Native proof and documentation.** Retain the existing test-file coverage and README update. On the fresh base, run the bound CPython 3.15 native DAP cases under monitoring and settrace, including both coordinate bases, and the fine-grained execution, breakpoint validation, source references, unmapped-file, and path-mapping/goto regressions. Rerun the CPython 3.10 floor native DAP cases with settrace via the documented isolated CLI interpreter route. Record actual behavior results and relevant candidate checks.
4. **Review and gated handoff.** Retain verified full local SDK source review evidence. When the current candidate meets the native and review gates, send a bounded planner `UPDATE` marking PR-preparation readiness. After applicable confirmation, the trusted host archives this plan via `debugpy-pr-preparation` before Watcher handoff. Use the archived path for follow-ups; do not create another active plan for CI or review.

## Work items

| Item | Status for fresh attempt | Owner | Exit criteria |
| --- | --- | --- | --- |
| Confirm #309 requirements and acceptance | Done (supplied) | DebugpyCode | Dedicated issue and scope verified by the coordinator; acceptance recorded from the approved handoff. |
| Record investigation and materialize the plan | Done | `_DebugpyPlanner` | One plan restored at the designated path, with historical and current evidence separated. No bug RCA or synthetic failing baseline asserted. |
| Implement DAP discovery and negotiated placement | Done | DebugpyCode | Shared capability and server handling demonstrate bounded file-backed discovery without changing configured breakpoints; the returned positions round-trip to verified placement and a real hit on the fresh base. |
| Add native coverage and update documentation | Done | DebugpyCode | Coverage stays in the existing `test_fine_grained_execution.py` and capability documentation in `README.md`; current assertions and evidence limits are recorded. |
| Prepare isolated native validation | Done | DebugpyCode | Bound CPython 3.15 and isolated CPython 3.10 floor native environments were used, with actual interpreters and tracing selections recorded. |
| Verify behavior and run relevant checks | Done (focused) | DebugpyCode | Retain fresh native 3.15 DAP and regression evidence, isolated floor settrace DAP results, relevant candidate checks, and proof limits. |
| Run and join source review | Done (fresh local SDK result) | DebugpyCode / SDK ReviewService | Retain the completed exact-candidate full local `session_backend: sdk` result with no model override and actual reviewer, synthesis, and model evidence. No historical join or GitHub approval is claimed. |
| Prepare and archive the plan for PR | Pending (readiness recorded) | DebugpyCode / trusted PR-preparation owner | Complete trusted archival after applicable confirmation and verify the corresponding final product diff against the retained evidence. |
| Publish the PR and verify final publication | Pending (gated) | Source publication owner | After preparation and publication gates pass, use the permitted commit, push, and PR publication path; retain the exact verified PR identity and creation path. |
| Hand off to the source PR Watcher if published | Pending (after verified PR) | DebugpyCode / SDK source PR Watcher | Verify and retain ownership and continuity across idle of one persistent SDK Watcher for the exact verified PR. |
| Track required CI and branch protection | Pending (after publication) | SDK source PR Watcher / DebugpyCode | Record actual required checks and branch-protection state for the published PR. |
| Obtain required GitHub review | Pending (after publication) | GitHub reviewers / SDK source PR Watcher for feedback | Record actual GitHub review status and any required feedback resolution; local SDK review is not approval. |
| Merge | Unfinished; not authorized | User / separately authorized merge owner | No merge on this authority. Require separate user authorization and satisfied CI, review, and branch-protection requirements. |

## Investigation log

### Current attempt — 2026-12-02 exact-candidate readiness checkpoint

The following observations were supplied by the owning attempt. Receipt paths are relative to its private files directory; receipt hashes are SHA-256.

- **Interruption and recovery:** The 0.2.69 SDK attempt in this worktree was interrupted after four reviewers were admitted; no joined result exists. On serving 0.2.70, the prefix review completed all reviewers and synthesis, with owned process exits observed, and left a zero-based placement warning: `restart-review/sdk-review-0270-product.json` (`77cfa20828ffa9aed82dad4d607014e6c0b9efa1d1f6003fde65ef3bd602d879`). The current 0.2.70 binding observed the expected import fingerprint `864e34fdf9679e11d6c85d05c2b68ac670b15aadc07150b8c351c5c5c3209a6a` with no drift: `end-to-end/toolset-identity.json` (`9c92bad984451c4f7f1d49603ad74c4477ba4c9afc7aaa60496f6715eb2c4603`).
- **Verified warning and correction:** The failing-before native DAP case `test_breakpoint_locations_round_trip[settrace-zero-based]` on CPython 3.15 settrace passed discovery but failed placement with `Breakpoint columns must be positive.` Owned cleanup was verified: `end-to-end/round-trip-before/tests.json` (`78cb1d2f9ad50b9046ef7477e38b0709613925a8516baafc93dbdb9dd5d11377`). This reproduces the one confirmed warning, not a failing-before baseline for the feature as a whole. Breakpoint storage and source maps remain one-based. `setBreakpoints` normalizes the negotiated line and column bases on ingress; response and breakpoint `changed` event serialization project back to the captured client bases. Invalid coordinates remain request failures and existing one-based clients retain one-based positions. Added same-file native tests for both zero-based dimensions and their independently negotiated mixed combinations, checking exact discovery, verified placement and column bounds when available, and a real stop with the returned ID. The existing read-only discovery test retains the prior-breakpoint hit assertion. Updated `README.md`.
- **Exact candidate:** Tracked raw Git diff SHA-256 `60622b1e56f23432016086f78d252cbd2709020486135d359ebfa0b59346b7f8` matches both final source native receipts and the equivalent captured SDK review diff.
- **Native DAP and focused regressions (Windows x64):**
  - CPython **3.15.0b3**: **217 passed**, no skips, errors, or failures. Both monitoring and settrace fixture configurations and all six new round-trip cases were selected. Focused regressions include fine-grained execution, breakpoint validation, source references and unmapped files, path mapping and goto, source maps, and source positions. `end-to-end/final-315/tests.json` (`cdae31e3520356d0b36b0fce7d57c947d1cc5292a9c9ffcd75dec2de625e3a17`).
  - CPython **3.10.19**: **five named feature/round-trip cases passed** under settrace, including line-only discovery and exact line-only placement. `end-to-end/final-310/tests.json` (`dbb574c8dad35ae38c17c1694b0381ead02b60a511459a600972af3736457f55`).
  - Both owners verified owned cleanup; the receipts do not provide independent engine-observation flags. Assertions cover the capability, sorted and deduplicated executable starts, mixed-range filtering, inclusive equal column bounds, omitted `endLine` and default columns in the asserted cases, a valid empty range and comment-only file, tested invalid-column and unavailable-file failures, negotiated UTF-16 columns, retention of the previous breakpoint ID, verified placement, and actual stop. No local Linux, macOS, Windows ARM64, or full CI result, nor coverage of every malformed input type or unsupported-source form.
- **Quality evidence:** Ruff, three import-linter contracts, and `git diff --check` passed. Targeted Pyright comparison against an isolated archive of exact `main` found no added diagnostics: baseline 64 errors and 3 warnings; candidate 57 errors and 3 warnings. This is not a clean repository baseline or a broad formatting check. Intentional same-line fixtures and older baseline formatting were preserved.
- **Final source SDK review:** Fresh full local ReviewService run with `session_backend: sdk` and no model override completed in `173.2724188` s. `end-to-end/final-sdk-review.json` (`28813dec4301160f35b05a3a8ca79c414c86125257c64a3398135e09470ab07e`) is complete and valid; `native-mcp-traces/87c1bb969c994e64945335287e648fb9.json`, sequence 15/request 30, returned no error. Four model-backed reviewers (advocate, architect, skeptic, rules) and synthesis completed. No actionable findings and no separate verifier call was needed. Some reviewers could not read the rule document directly; the owning agent read it and separately retained actual native behavior evidence. `end-to-end/final-sdk-processes.json` (`89fd0ca3242ef41b8f0fc09721350b2502a7be08b817be46e42bed272ca28a6b`) records observed exits of SDK-owned descendants, not joins reconstructed for the interrupted attempt. This local review is not GitHub approval.

### Earlier in this attempt — 2026-12-02 restart preflight

| Supplied observation | Result / limit |
| --- | --- |
| Fresh base and restored candidate | The original base is an ancestor of the new base. Unrelated base advances touch `README.md` and capabilities outside the patch hunks. The five-file candidate applied after `git apply --check`; reverse applicability and `git diff --check` passed. No source changes beyond the preserved patch were reported. These are preflight checks, not native behavior or review evidence. |
| Native session and toolset | Binding retained the supplied target and private artifact roots, with Python 3.15 selected. The handoff reports installed/running `debugpy-eng` 0.2.69 matching source at import (supplied fingerprint `121a2d6808699635efe343df8382d668eb523818021982cda9301c9652943`) and a live `session_backend` schema. Binding and toolset identity do not prove debugger or reviewer execution. |
| Native validation, review, and lifecycle | No native results or SDK source review result yet for the fresh candidate/base. No verified PR or inherited Watcher. Old private evidence does not satisfy current gates. |

The coordinator hash-verified these owned inputs (SHA-256, relative to the current session's private files directory):

- `restart-input/candidate.patch` — `c56f3f6c804f0bdc782f300a6278c679ef3a297478eb2da7b27a3ad4f9f26cf6`
- `restart-input/implementation-plan.md` — `2c12c64d2c1c5e85ca6f9dbefc101fd56d230a4845b1ca11a5b6830ecd5d3a10`
- `restart-input/candidate-manifest.json` — `35688115186c29c16767932bd9b9c8afcedcf1c438b681ef14abc510bf514b4e`

Preflight private receipts: `native-sessions/b77d2ba16e414b2aa9f0f3891785b13d/binding.json`, `native-sessions/b77d2ba16e414b2aa9f0f3891785b13d/root-policy.txt`, and `restart-preflight/toolset-identity.json`.

### Historical only — 2026-12-01 verified coordinator handoff

The original App-native DebugpyCode attempt used `heejaechang-support-dap-breakpoint-locations`. Its initial live base and clean HEAD were `0a90adb1547c4933830b671bd0c910ef07ad76ab`. The #309 issue body supplied the requirements; the coordinator observed no comments, issue artifacts, or images.

| Observed | Result / limit |
| --- | --- |
| Existing adapter and server paths | Adapter initialization uses the shared capability dictionary and generic post-start delegation; the server owns path mapping and source references. |
| Existing column breakpoint path | Uses instruction positions and converts UTF-8 byte columns to UTF-16. |
| Official DAP schema | Defaults omitted `endLine` to `line`, defaults omitted columns to the first/last search positions, and documents zero-/one-based coordinate negotiation. |
| Disassembly using provisioned CPython 3.10.19 and 3.15.0b3 | CPython 3.10 lacks rich instruction positions; a comment-only module can receive synthetic line 1 there. These were disassembly observations, not native debugger acceptance results. |
| Native App bootstrap | The App-selected DebugpyCode agent and skill were observed. Running MCP and source-at-import matched; a byte-level receipt for host-loaded definitions was unavailable. Bootstrap was not source review worker proof. |

Original private bootstrap receipts: `native-sessions/9cc10d2fe8964a5c88b41ed54ed2958c/binding.json`, `native-sessions/9cc10d2fe8964a5c88b41ed54ed2958c/root-policy.txt`, and `bootstrap/toolset-identity.json`. At that initial handoff there were no product changes, native test or check results, source review worker evidence, publication, or Watcher continuity to record. This was a feature, not a bug RCA or failing-before reproduction.

### Historical only — 2026-12-01 implementation and resumption checkpoint

| Supplied observation | Result / limit |
| --- | --- |
| #309-only implementation | Shared DAP capability and file-backed Python discovery used executable line/column positions, negotiated coordinate bases and UTF-16 bounds, deduplication, and a line-only fallback. Discovery did not mutate breakpoints. Updated `README.md` and `tests/debugpy/test_fine_grained_execution.py`. Native tests rejected invalid columns and unavailable files, and verified that the same breakpoint ID still hit. |
| Windows x64, CPython 3.15.0b3 | The native owner ran 135 cases from `test_fine_grained_execution.py`, `test_breakpoint_validation.py`, and `test_source_references.py`, with zero failures and zero skips. The new DAP case ran under both `tracing_backend` fixture configurations and both coordinate bases. Fixture selection did not prove that the separate runtime engine-verification flag was set. Private evidence: `issue309/tests-315/tests.json` and `issue309/tests-315/junit.xml`. |
| Windows x64, CPython 3.10.19 | The native owner verified both settrace-selected DAP cases, covering unavailable detailed columns and a comment-only file. Private evidence: `issue309/tests-310/tests.json`. No Linux, macOS, or complete CI proof. |
| Focused checks | `uv tool run ruff check .` and `git diff --check` passed for the original preserved candidate. |
| Source review attempt 1 | `issue309/review-1.json`: failed before admission because there was no native adapter. Then one empty pre-PR owner was established: ID `6f777e32f3a348a9ada82447d045b77a`, PID `28520`, no selected PR. The source review parent authenticated; that was not native worker initialization. |
| Source review attempt 2 | `issue309/review-2.json`: App worker startup failed with `Pending response rejected since connection got disposed`. Subsequent stages refused dispatch and admission was stopped. Both native-session-adapter JSON records had null App/native IDs and no verified native/callback join. No structured review or approval existed. The original attempt stopped retries after uncertain admission and did not accept SDK review as App-native evidence. |
| Host at original resumption | The original empty owner's PID was gone, but cleanup was not proven. The newly bound MCP (PID `54248`) reported the same loaded pack `0.2.66` source/import fingerprint; recent separate App controls also failed at model-session creation. No recovery of the original review route was verified. The engineering toolset coordinator was asked for a verified fix; toolset work stayed outside #309. |
| Exact originally preserved candidate | `issue309/candidate.patch` (SHA-256 `81c719b0891cc727673248f5bf6c3d082cda23768fad3b3d411150be04debab5`) matched the original worktree diffs at that checkpoint. The tested/review-submitted candidate was based on `0a90adb1547c4933830b671bd0c910ef07ad76ab`; remote `main` at original resumption was `421e81df2b3059c8a07fcec30a950a0c10b00ecb`. No exact-branch PR or pending source pyfixer publication existed. No Git writes or code changes were made at that resumption. |

The original acceptance checkpoint marked executable one-file positions and deduplication; UTF-16 and both coordinate bases; the line-only and comment-only-file floor cases; invalid-column and unavailable-file failures; and the same configured breakpoint ID still hitting. It did not separately evidence deterministic sorting and mixed-range filtering, inclusive/default bounds, line-only mixed-range filtering, empty valid ranges and other malformed or unsupported sources, or unchanged existing behavior beyond the focused regressions. A clause without explicit evidence was not a recorded failure.

All historical paths identify private files of the original App session only. The original plan was not ready for PR preparation or publication. None of its test or review results are evidence for the fresh base.

## Decisions

| Date | Applicability | Decision | Rationale |
| --- | --- | --- | --- |
| 2026-12-01 | Retained | Use the dedicated #309 issue and the approved handoff as authority. | Preserve the selected task and avoid carrying over the umbrella attempt. |
| 2026-12-01 | Retained | Keep discovery separate from breakpoint registration and use a single compiled file snapshot. | Return executable positions without executing application source or changing existing breakpoints. |
| 2026-12-01 | Retained | Use line-only fallback where rich positions are unavailable and exclude non-code text. | Floor-interpreter disassembly showed unavailable detailed positions and synthetic line 1 for a comment-only module. |
| 2026-12-01 | Historical only for review route | Validate both requested 3.15 backends and the supported floor, then require joined App-native source review before publication in that attempt. | Coordinate behavior and floor fallback need executable evidence; bootstrap alone does not demonstrate backend execution or review. |
| 2026-12-01 | Historical only | Keep the old plan active and not ready for PR; stop App-native review dispatch pending verification of that route. | The original attempts did not produce worker initialization, `debugpy_source_tool` execution with a verified native/callback join, or a structured review; PID disappearance did not prove cleanup. |
| 2026-12-01 | Historical only; not transferable | In the original attempt, the user's resumption superseded its initial no-merge scope for the exact eventual #309 PR only. No release. | Its stated conditions were verified local source review and new-base candidate checks, trusted archival and publication, verified continuity of the one selected source PR Watcher, and required CI, reviews, and branch protection. This did not carry to the fresh attempt. |
| 2026-12-02 | Current | Restore the authoritative plan and the preserved candidate without changing strategy, and rerun native validation against the fresh base. | Preflight established applicability, not behavior; historical native results do not carry over. |
| 2026-12-02 | Current | Use a fresh full local SDK source review with explicit `session_backend: sdk`, no model override, and actual reviewer and synthesis/model evidence. The original App-only condition does not apply to this attempt. | The handoff authorizes new SDK review work, not an App fallback, replay, or old-owner recovery. |
| 2026-12-02 | Current | Keep publication gated and use only one persistent SDK source PR Watcher after a verified PR. No merge authorization comes from this handoff or a green state. | Current evidence and original preparation/publication controls still apply; merge is a separately authorized action. |
| 2026-12-02 | Current readiness checkpoint | Record the exact candidate as ready for PR preparation. The direct user resumed this end-to-end #309 session to finish the issue through normal trusted publication and one persistent source SDK PR Watcher, not merge or release. | Focused native and quality evidence and fresh full local SDK review are complete for the same diff. Trusted archival and final product diff verification, gated publication, and verified Watcher continuity remain next; CI, GitHub review, and branch protection are separate. |

## Risks / unknowns

- Local native proof is focused on Windows x64. No local Linux, macOS, Windows ARM64, or full CI result. Backend fixture selection does not independently establish engine execution.
- The asserted request failures do not cover every malformed input type or unsupported-source form. Line-only filtering of mixed blank/comment-only text is not separately evidenced by the supplied cases.
- Targeted Pyright found no added diagnostics, not a clean baseline. The quality checks do not establish broad formatting.
- The 0.2.69 interruption still has no joined result; the older App-native failure and unproven cleanup remain historical. The fresh SDK result is complete despite the noted rule-document access limit; it does not establish GitHub approval.
- Archival and verification that the final product diff still matches the reviewed candidate remain with the trusted host. Publication verification, required CI, GitHub review, branch protection, and Watcher continuity remain unfinished. Merge is outside this authorization.

## Learnings

- Older Python can attach a synthetic line to a comment-only module; bytecode line information alone is not evidence that the source line is executable.
- Instruction columns and DAP columns use different units. Native proofs should distinguish correct UTF-16 bounds from correct byte-offset filtering.

## Next steps

1. **DebugpyCode / trusted PR-preparation owner:** After applicable confirmation, archive via `debugpy-pr-preparation`; the intended destination is `.github/plans/archived/FIX_309_BREAKPOINT_LOCATIONS_PLAN.md`. Exit with the archive completed by the trusted host and the corresponding final product diff verified against the retained native and SDK evidence.
2. **Source publication owner:** After trusted preparation and applicable publication gates, complete the permitted commit, push, and publication. Exit with the exact PR identity and verified creation path.
3. **DebugpyCode / SDK source PR Watcher:** After verifying the PR, hand off to one persistent source SDK Watcher. Exit with retained evidence of its ownership of the exact PR and continuity across idle.
4. **SDK source PR Watcher / DebugpyCode:** Track required CI and branch protection for the published PR. Exit with actual results and required-check state recorded.
5. **GitHub reviewers / SDK source PR Watcher for feedback:** Track required GitHub reviews and any required feedback resolution. Exit with actual review status recorded, separate from the local SDK result.
6. **User / separately authorized merge owner:** Leave merge unfinished. It is not part of this run; it requires separate explicit authorization and satisfied requirements for CI, review, and branch protection.
