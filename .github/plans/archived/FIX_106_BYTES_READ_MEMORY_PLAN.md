# Issue 106: bounded read-only memory for exact bytes

## Context

- **Kind:** feature, not a bug-fix diagnosis.
- **Issue:** [microsoft/debugpy2#106](https://github.com/microsoft/debugpy2/issues/106).
- **Review reference:** [Finn review](https://github.com/microsoft/debugpy2/issues/106#issuecomment-6820202514).
- **Authority:** `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: approved_handoff`; user decision forwarded as `890700c1-a8f6-46d8-bd7e-8fef8682d8c9`, revision 19, and the supplied `HANDOFF_CONTEXT`. Links are retained as supplied authority references; the planner did not research their contents.
- **Latest approved compatibility decision:** use actual bytes followed by a positive `unreadableBytes` suffix when a bounded request extends past the finite object, following the supplied [JavaScript debugger reference](https://github.com/microsoft/vscode-js-debug/blob/00d15efb746104a802eaa2a6fc41b588ac9be8fe/src/adapter/debugAdapter.ts#L486-L501). This supersedes the earlier no-suffix EOF proposal.
- **Requirement synchronization, supplied 2026-12-01:** the earlier Revision3 [artifact 1](https://github.com/microsoft/debugpy2/issues/106/artifacts/1) synchronization is preserved in the historical checkpoints. Latest [artifact 3](https://github.com/microsoft/debugpy2/issues/106/artifacts/3) records the approved contract, actual-product acceptance, native counts, quality, lightweight review, and limits; the issue front status links it. Original requirements/assignments remain intact and issue 106 remains open pending PR merge. Historical failed artifact 2 is unchanged.
- **Goal / user impact:** let a memory-capable DAP client inspect exact built-in `bytes`, including empty values, through bounded read-only requests without fabricated payload, native-address exposure, or references surviving their owning inspection lifetime.
- **Status:** implementation/selected acceptance, native/quality evidence, and lightweight source review are complete within the retained limits. Trusted parent archival and subsequent same-source final native/Ruff/import/whitespace checks passed. Actual-product MonitoringEngine PASS resolves warning `70a071389189ae21`; no full-review verdict or verified cooperative SDK cleanup is claimed. **Publication-ready, not merge-ready**: commit/push/PR, source final-head review/approval/CI, Watcher, and explicit merge remain unfinished.
- **Current phase:** publication-ready handoff after trusted archival and final candidate checks.
- **PR:** none created; no candidate commit, push, Watcher, final-head approval/CI, or merge reported.
- **PLAN_PATH / single source of truth:** `.github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md`. Trusted parent reports the former active file absent and this archived file present, with no duplicate. Use only this archived path for future plan updates; do not recreate an active copy.
- **Plan-writer handoff:** this bounded archived-path update completes the publication-ready handoff. Pause writing until the next material source publication/Watcher report; subsequent updates use `.github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md`. Archival was performed by the trusted parent, not the planner. No future commit SHA is required or invented.

### Entrusted lifecycle and boundaries

The supplied user instruction is: “그럼 106 진행해. 이번엔 다른 session들 처럼 merge 까지 하는거 잊지 말고.” The latest decision, “우리도 이렇게 해 그럼,” approves the real-five-bytes plus 4,091-unreadable response to a 4,096-byte request. Preserve the entrusted implementation, publication, and explicit merge scope; do not reinterpret monitoring as merge authorization or ask again for authority already granted.

In scope: exact built-in `bytes`; all eligible value producers; client `supportsMemoryReferences`; `readMemory`; bounded reference resources and lifecycle; native regression evidence; real-client fixture and product acceptance; documentation; applicable CI test-file lists; source review, PR preparation, publication, Watcher, and gated explicit merge.

Out of scope: mutable buffers, arbitrary/native memory, disassembly, bytecode capture, a new memory viewer, VS Code edits, auto-merge, a duplicate pipeline or PR monitor, and any release.

### Bound continuation context

| Item | Supplied or observed context |
| --- | --- |
| Target / issue repository | `microsoft/debugpy2` |
| Worktree | `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-106-define-a-coherent-dap-memory-and~~5c730158` |
| Branch / baseline | Original handoff reported clean `heejaechang-dap-memory-design`, fast-forwarded 35 commits to `origin/main` at `88668c25ccefe3a6756e22f6ab612d0a1243d7be`. Latest caller fetched intended `origin/main`; HEAD and origin/main both remain that SHA, 0 ahead / 0 behind before the candidate commit. This is branch ancestry, not a clean-working-tree claim. Product candidate is unchanged; no candidate commit/push performed. Planner did not operate Git. |
| Current plan / archival | `.github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md`; parent staged the exact formerly untracked plan, then used trusted-host git mv. Parent verified no active copy; archival preceded all final checks below. |
| Pack | `C:\Users\hechang\.copilot\installed-plugins\_direct\profile-plugin-953131fa` |
| Private artifacts root | `C:\Users\hechang\.copilot\session-state\1b23abe5-5d90-4c21-afa0-42c52ad51f8e\files` |
| Selected target Python | `C:\Users\hechang\AppData\Roaming\uv\python\cpython-3.15-windows-x86_64-none\python.exe` |
| Platform / supported range | Windows; handoff reports Python 3.10–3.15 support, including applicable free-threaded configurations. This is not a completed test matrix. |
| Parent policy capture | `native-sessions\df6f90394cde42a5b805df321b0adf97\root-policy.txt` |
| Planner fresh policy capture | `native-sessions/2edc1621805845ec9e73e925748e6b37/root-policy.txt`, read completely; same roots and selected interpreter |
| Policy SHA-256 | `df5d98829dfbf3d55341812c138c5375f7f36aab0d6cb2c68b6756879d1d8990` for both captures |
| Toolset identity receipt | `native-sessions/2edc1621805845ec9e73e925748e6b37/issue106-planner-toolset-identity.json`; diagnostic only, not host-loaded-definition or debugger-execution proof |
| Revision3 checkpoint identity receipt | `native/issue106-planner-checkpoint-r3/toolset-identity.json`, SHA-256 `726203a595bd20f5bfdaaf37119771cbcf2ef586bf5c816d00cd254750ff4ae4`; diagnostic only, no host-loaded-definition or debugger-execution claim |
| Editor owner / result | Existing source editor owner `3f090365-5163-445b-958b-5196aac803ef` returned actual-product acceptance PASS at `ui/issue106-readmemory-client-gate/product-r2/gate-result.json`; product files remained unchanged during its window. Editor role made no product/plan/Git/PR edits; owned process absence is recorded below. |
| Candidate source review | Generic full review shell `116` was forcibly contained with observed process absence verified; no full verdict or cooperative SDK cleanup proof. Subsequent same-context lightweight source review `review/issue106-lightweight-r1` returned `result_valid=true`; its sole warning `70a071389189ae21` is resolved by the supplied actual-product evidence. Not full or final-head review. |
| Tracking | Plan-only; Beads not requested or used, availability not probed |

Keep these roots on resume; do not retarget another checkout or shared artifacts directory. The handoff reports a documented fresh same-root `run.py call debugpy_session_policy` route for stale App MCP policy after the fast-forward. This planner's normal binding/read route succeeded; no stale-policy bypass was used.

## Acceptance Contract

1. **Observable change:** a client declaring `supportsMemoryReferences` can obtain opaque references for eligible suspended-frame exact `bytes` values and read their actual immutable payload with truthful unreadable extents. Local capability/client-flag integration now has the supplied actual-product editor PASS for the MonitoringEngine profile below; that pass does not itself establish release, final-head CI/approval, or merge readiness.

Checked items below record supported implementation/acceptance evidence from the supplied unit/native/product/quality/lightweight-review checkpoints and unchanged-source final reruns. They are not final-head CI/review approval. Unchecked composite items are not promoted to comprehensive proof where the supplied summaries do not establish every exclusion, reassignment/identity, permission-ordering, teardown-fault, or coordinator-architecture clause; retain these evidence limits without inventing a new test or review workstream.

2. **Success criteria:**
   - [x] Exact `type(value) is bytes`, including empty bytes, is eligible only in a valid suspended Python frame. `variables`, `evaluate`, `setVariable`, and `setExpression` expose consistent results through the shared value-serialization boundary.
   - [ ] Frame-less, synthetic, or live-snapshot values do not receive references; bytes subclasses and other value kinds remain outside exact-bytes eligibility. Existing `variablesReference` behavior is independent.
   - [ ] A reference represents the captured immutable value, not a binding that follows later assignment. References and virtual addresses expose no native address or internal identity.
   - [x] A valid nonnegative-offset read returns only the actual requested bytes. When fewer bytes exist than requested, it additionally returns positive `unreadableBytes = count - actual_length`; it never pads the payload.
   - [x] `ABCDE`, offset 0, count 4,096 returns five actual bytes plus `unreadableBytes: 4091`. A crossing request containing a real embedded zero preserves that byte as data rather than confusing it with the unreadable suffix.
   - [x] Empty values and reads at or beyond EOF with positive count return empty data plus `unreadableBytes: count`.
   - [x] Zero count still validates the reference and returns empty data with no positive unreadable extent. It does not turn an invalid or expired reference into success.
   - [x] A negative-offset prefix returns empty data plus `min(count, -offset)` unreadable bytes when positive, without shifting a later readable payload into that response.
   - [x] Numeric validation enforces the signed JavaScript-safe offset range and integer count from 0 through 65,536. Boolean/float misuse, invalid offsets, and negative or oversized counts fail.
   - [x] Invalid, expired, wrong-kind, or wrong-session references fail; none are disguised as successful unreadable-memory responses.
   - [x] No more than 512 live records or 32 MiB retained bytes are admitted. Same-owner/payload references are deduplicated; no silent live eviction occurs. Any optional ineligibility/budget diagnostic is rate limited. A page operation is proportional to bounded count.
   - [ ] Still-stopped peer threads retain references. Actual resume and temporary peer unblocking revoke the affected references before those threads can run; re-suspension does not revive tokens.
   - [ ] Frame/thread retirement, failed stop, reset, disconnect, transport loss, reattach, and fork clear their proper reference scope through authoritative lifecycle owners.
   - [x] An in-flight read whose immutable lookup wins the race with revocation may complete; no read dereferences a resumed frame.
   - [x] Revised fixture EOF assertions and separate actual-product acceptance pass with retained wire and rendered evidence; declared range/error-UI and editor-profile limits remain explicit. Neither fixture success nor native tests alone substitutes for product-client proof.
   - [x] Focused native tests, selected tracing/free-threaded evidence, configured quality checks, documentation/CI-list updates, and lightweight source review/warning disposition are recorded. Post-archive final candidate checks passed; publication/final-head review/CI/merge remain separate.
3. **Regression guard:**
   - [x] Existing value rendering, assignment/evaluation, variable expansion, and `variablesReference` behavior remain intact, including clients that do not declare memory-reference support.
   - [ ] The reference registry does not duplicate the stop coordinator's state machine or revoke unrelated still-stopped owners.
   - [x] No synthetic data, client-ID-specific branch, mutable-memory capability, or native/internal ID leakage is introduced.
4. **Scope boundary:** only bounded read-only exact-bytes memory; all exclusions in Context remain excluded. This feature has no invented failing-before bug diagnosis.

## Constraints & policies

- The planner writes only this plan; product edits, test execution, Git, archival, and publication belong to the responsible parent/source owners. The canonical template was read from the pack's `.github/plans/README.md`; the handoff reports no target template.
- Preserve the target's actual instructions and definitions. Use its native regression harness, actual supported interpreter/backend combinations, and configured lint, type, and import-layer checks. Record actual results and unsupported combinations rather than assuming matrix coverage.
- For each new test file, add the appropriate explicit entry in every applicable `full-tests*.yml` workflow, or record the deliberate exclusion reason. Consider the smoke-test group in `.github/workflows/ci.yml`.
- The existing stop coordinator and frame/thread lifetime are authoritative. Revoke before actual execution permission, including temporary unblocking; the memory registry must not become a second stop state machine.
- Keep reference identity opaque and scoped by session/frame/thread generation. Keep immutable captures, independent variable references, resource limits, deduplication, and bounded page cost.
- Preserve actual failed and passing evidence. Use runtime debugger inspection when focused native tests/probes cannot distinguish the relevant state, ordering, freshness, concurrency, or competing producers. Verify behavior again without investigative instrumentation.
- Keep fixture, DAP wire, rendered client, adapter/server, tracing-backend, and actual product observations distinct. A receipt, code observation, or provisioned interpreter is not execution evidence.
- Preserve creation-owned cleanup. Join/cancel actual owned work before removing its resources; the assigned editor owner retains its own session/process cleanup responsibilities.
- Trusted parent/source PR-preparation owner completed archival to `.github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md` before final candidate validation. Keep that ordering for commit/push/PR/Watcher handoff; the planner did not move/delete the artifact and must not recreate an active duplicate.
- Use the actual repository PR requirements and template if present, intended `main` target, closing reference to issue 106, required commit trailer, and exact-head feature Agent assessment. The caller's tracked `.github` search found no PR template; this is not a claim about untracked or external templates. Preserve target-required final-head approval, CI, QA, and branch gates.
- Use one persistent source PR Watcher and its detail canvas, with source CI/review/conflict repair ownership. Do not enable app auto-merge or create another controller. Explicit merge is entrusted only after applicable gates pass.
- Supplied GitHub rules: active Protect main rejects deletion/non-fast-forward updates; active Require CI requires 23 specific CI contexts and a strictly up-to-date base. No bypass is authorized. These are future actual-final-head/Watcher gates, not satisfied by the local candidate evidence.
- GitHub `MERGED`, merge SHA, issue 106 closed, and source terminal success must all be verified before reporting lifecycle completion. No release is authorized.

## Strategy

This is the supplied strategy organized into deliverables, not new discovery.

1. **Revised client compatibility gate:** retain the historical failed no-suffix fixture and the qualified replacement EOF result from the already assigned source editor role using the same provisioned VS Code/official Hex extension and proven official persistent MCP client route. Distinguish the passed EOF/embedded-zero/empty rendering from protocol-only zero-count/negative/beyond-boundary probes and unverified settled error UI. Local capability/client-flag integration after the fixture EOF pass permits actual-product validation only; it does not establish shipping or release/product acceptance.
2. **Bounded feature implementation:** deliver exact-bytes eligibility and shared serialization, validated finite-object `readMemory`, bounded opaque references, and authoritative per-thread pre-resume/temporary-unblock invalidation. The client gate does not substitute for implementation proof.
3. **Native and product verification:** retain focused native evidence for payload, request errors, producers, budgets, owner lifetime, and resume ordering; cover applicable monitoring/settrace/free-threaded combinations. Retain the separately completed actual-product real-client acceptance with its MonitoringEngine-only editor profile and explicit limits. Do not equate native attach/backend fixtures with editor attach/Settrace coverage.
4. **Quality and review:** update documentation and applicable CI lists, run configured checks, and complete source ReviewService review with accepted repairs and renewed relevant evidence.
5. **Source closeout and publication:** parent marks readiness through a bounded planner update, completes source plan archival, then final candidate checks and the authorized commit/push/templated PR sequence with feature assessment.
6. **Single Watcher through explicit merge:** retain source monitoring and repair ownership, satisfy final-head approval/CI/QA/branch gates, perform the already entrusted explicit merge, verify all terminal facts, and complete owned cleanup/handoff.

### Supplied source observations: navigation hypotheses only

The handoff reports a `Value` TODO in `eval.py`, shared serialization for variables/evaluation/assignment, empty `Adapter.Capabilities.PROPERTIES` requiring the client flag, owner validity from `Tracer.inspection_stop_tokens`, and `StackFrame.invalidate` retiring variables under `_cvar` before actual resume on main paths. Temporary peer permissions reportedly need explicit pre-unblock invalidation. These are caller-supplied source observations, not runtime evidence, verified edit locations, or a prescribed implementation. The implementer must verify the relevant boundaries without treating these names as proof.

## Work items

Implementation/selected acceptance, focused native/quality work, lightweight source review, and actual-product editor acceptance are complete within the retained limits. The sole lightweight warning is evidence-resolved. Trusted archival and the specified post-archive final candidate checks are complete; no full-review success, complete supported matrix, final-head CI/review approval, publication, or merge readiness is claimed. This archived plan is the only plan copy; writing pauses after the publication-ready handoff until a material publication/Watcher report.

| ID | Deliverable | Status | Owner | Exit criteria / dependency |
| --- | --- | --- | --- | --- |
| W00 | Materialize the approved contract and resumable plan | Done | `_DebugpyPlanner` | This single issue-numbered artifact records authority, scope, evidence limits, work, and next actions. |
| W01 | Revised real-client fixture gate | EOF assertions passed — UI limits; not release/product acceptance | Existing source editor role `3f090365-5163-445b-958b-5196aac803ef`, coordinated by parent | Actual Variables/View Binary Data/Hex rendered exactly five real bytes, preserved embedded zero, and showed no cells for empty; 19/19 supplementary protocol probes passed. Range-URI attempts did not establish beyond/negative/zero rendered boundaries; invalid/expired DAP failures were correct but settled error UI is unverified. Retain qualified evidence and independently confirmed owned-PID cleanup, not a blanket gate pass. |
| W02 | Eligible exact-bytes producer integration | Complete — unchanged candidate implementation/native/client checkpoint | Parent / source implementer | Shared Value callback/resident producer and common supportsReadMemoryRequest/resident supportsMemoryReferences parsing integrated. Selected actual launch/attach producer tests and separate MonitoringEngine product-editor acceptance passed. Preserve all-four-producer eligibility/client support and independent variable behavior; unchanged-source final reruns passed in W11. |
| W03 | Bounded readMemory response/validation | Complete — focused native and actual-product evidence retained | Parent / source implementer | Actual product returned five bytes plus 4,091 unreadable bytes for a 4,096-byte read, without fabrication; native EOF/argument-failure evidence retained. Preserve numeric/reference failures, opaque addressing, immutable captures, and no client-specific branches. Unknown/expired/malformed references still fail; JS fallback-to-unreadable behavior is not adopted. |
| W04 | Reference lifetime and resource bounds | Complete — candidate proof with declared coverage limits | Parent / source implementer | Reset/fork/frame invalidation, pre-permission revocation, deduplication/bounds, and immutable completion have recorded unit/synthetic-state coverage; native DAP covers old references after resume/reattach and independent single-thread continues; actual-product probes reject old references after resume, including count zero. No independent callback instrumentation or complete matrix is claimed. W11 reruns passed without extending that coverage. |
| W05 | Focused native regression and backend evidence | Complete — selected candidate and post-archive final runs passed | Parent / native test owner | 3.15 positive DAP file and seven-selector 3.15/3.10/3.14t candidate runs passed; original counts/skips/receipts retained. All three earlier candidate owners reported passed/executed/cleanup verified; all three post-archive final outcomes passed on the same source/selection. No new final counts or engine coverage inferred. Native backend/attach evidence remains separate from editor-profile coverage. |
| W06 | Real-client acceptance against product | PASS — actual-product MonitoringEngine profile; limits retained | Parent / source editor owner `3f090365-5163-445b-958b-5196aac803ef` | product-r2 receipt and associated hashes retained below: actual bytes/embedded zero/empty/EOF, 14/14 product probes, 23 requests/responses, stdout/exit/ack/owned-PID cleanup. Stock invalid/expired LOADING and post-disconnect transport diagnostic remain explicit; editor Settrace/attach not exercised. This is product acceptance, not release/CI/merge proof. |
| W07 | Documentation and CI test-file integration | Complete — implementation/documentation checkpoint; no final-head claim | Parent / source implementer | Earlier reported README exact-bytes contract/limits and test-list edits retained: new debugpy file in all four explicit full-tests workflows and all five corresponding ci.yml smoke lists; unit file included through tests/tests/ selectors. Post-archive quality checks passed; this plan/documentation checkpoint adds no native-engine coverage and does not establish final-head CI. |
| W08 | Configured implementation quality checks | Complete — post-archive Ruff/import/staged and unstaged whitespace checks passed | Parent / quality-check owner | Final full Ruff, all three import contracts, and staged/unstaged Git diff whitespace checks passed after archival. Earlier import analysis: 93 files/404 dependencies. Existing broader Pyright diagnostics remain; zero new-module/added-method diagnostics does not imply a repository-wide clean typecheck. Final-head CI/review approval remains separate. |
| W09 | Source ReviewService review and repair | Complete — LIGHTWEIGHT disposition; sole warning resolved; no full verdict | Parent / source review owner | Same-context ReviewService.ai_review_local returned result_valid=true, exit 0, single-agent lightweight review; no product-code finding. Warning 70a071389189ae21 solely awaited actual-product acceptance and is now resolved by product-r2 evidence. Interrupted generic full review and unverified cooperative SDK cleanup remain profile limits; not equivalent to full or final-head review. |
| W10 | Ready-for-PR milestone and source plan archival | Complete — trusted parent archived; no active copy | Parent trusted host / source PR-preparation owner | Parent staged the exact formerly untracked plan and git mv archived it before W11. Current PLAN_PATH is .github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md; parent verified archived file present and active file absent. Planner updated only the archived file. |
| W11 | Final candidate validation | Complete — supported same-source post-archive checks passed | Parent / native quality owners | Final 3.15/3.10/3.14t native outcomes passed for the same seven selectors/current source; final Ruff, three import contracts, and staged/unstaged whitespace checks passed. Product source unchanged since actual UI/lightweight review; hashes below identify these final runs without a future commit SHA. Does not complete publication or final-head CI/review/approval. |
| W12 | Commit, push, and actual intended-main PR | Pending — publication-ready handoff | Parent / source publication owner | W10–W11 supported checks complete. Parent will publish with required trailer, successful push, intended-main base, Fixes #106, and one exact-head feature Agent assessment; no tracked GitHub PR template found. No bug-only diagnosis/evidence-fit assertions. Record actual head SHA/PR URL only after publication; neither is invented or required to complete this handoff. |
| W13 | Persistent source Watcher and final-head gates | Pending | Parent / source PR Watcher with CI/review/conflict owners | One persistent Watcher and detail canvas attached after publication; source owners handle feedback/CI/conflicts. Actual final-head approval/CI/QA/branch gates include 23 required CI contexts and strict up-to-date base; Protect main rejects deletion/non-fast-forward updates, no bypass authorized. Changed heads must not inherit stale candidate success. |
| W14 | Authorized explicit merge and terminal verification | Pending | Parent / source lifecycle owner | W13 gates pass, then explicit merge under the original user authorization; verify GitHub `MERGED`, actual merge SHA, issue 106 closed, and source terminal success. |
| W15 | Owned cleanup and durable handoff | Pending | Parent and each creation owner | Owned client/test/runtime work is joined or cleaned appropriately; final plan path, exact evidence, PR/merge facts, and any genuine remaining limits handed off. No release or unrelated cleanup. |

## Investigation log

### 2026-12-01 — approved handoff and materialization

- **Baseline, supplied:** clean existing branch fast-forwarded 35 commits to revision `88668c25ccefe3a6756e22f6ab612d0a1243d7be`; no source implementation or PR yet. This is not a planner Git inspection.
- **Historical fixture result, supplied — FAILED:** no-suffix short EOF response caused synthetic zeros beyond `ABCDE` in VS Code **1.148.0**, commit `661626d0e72f97806550790a98fb87116c9db825`, with official `ms-vscode.hexeditor` **1.11.1**.
  - Report: https://github.com/microsoft/debugpy2/issues/106/artifacts/2
  - Private artifact directory: `ui\issue106-readmemory-client-gate` under the bound artifacts root.
  - Reported `gate-result.json` SHA-256: `6af7d79a074c9d2bc84d9e7b450e641df156d272599727534158233516f5c54e`.
  - This exercised a controlled DAP client fixture, **not the debugpy2 product**. Retain the failure; do not relabel it as a product reproduction or as passing evidence.
- **Approved change, supplied:** replace no-suffix finite EOF with actual data plus positive trailing unreadable bytes. No synthetic data and no client-ID branch.
- **Revised gate, supplied — PENDING:** assigned to one existing source editor role on the same provisioned VS Code/Hex environment and proven official persistent MCP route. No passing result was supplied.
- **Planner infrastructure, observed:** same-root binding succeeded; returned complete fresh policy and pack planner/template were read; target plan path did not exist before creation. Toolset identity was diagnostic only. No product/source research, tests, debugger execution, Git, archival, or publication was performed by the planner.

### 2026-12-01 — Revision3 synchronization and preliminary candidate checkpoint

The following implementation and execution facts are supplied by the caller, not independently researched or rerun by the planner. They do not supersede the original authority, scope, explicit merge grant, historical failed gate, or remaining mandatory steps.

- **Writer continuity:** same designated source planner role. The materialization agent `agent619889eb-4d3a-4452-9494-3130b75d59e9` was synchronous; `write_agent` refused follow-up with `only supports background agents`. This bounded native `UPDATE` continues the same active plan; it is not discovery or a new strategy/lifecycle.
- **Requirements:** artifact 1 is Revision3 (2026-12-01), synchronized to the issue body with all eight unchecked acceptance items and assignments preserved. Actual data plus trailing out-of-object unreadable bytes is approved; no capability/metadata success is claimed. Artifact 2's historical no-suffix failure is unchanged.
- **Candidate implementation:** reported `server/memory.py` finite exact-bytes records, 64-KiB read limit, 512-record/32-MiB limits, opaque per-session references/virtual addresses; shared Value callback and resident producer/readMemory handler; registry reset on initialize/session reset/fork; frame invalidation; per-thread revocation before temporary unblocking or manual execution permission. These are candidate changes, not completed acceptance.
- **Advertisement gate:** common capability and resident client-flag parsing are intentionally **not enabled** while W01 is pending. No positive-capability native or product-client success is inferred from preliminary passes.
- **Added coverage:** `tests/tests/test_memory.py` covers wire bounds, limits, deduplication, owner/session isolation, selective frame invalidation, one request-associated failure, temporary/manual/partial resume revocation, and immutable completion when lookup precedes revocation. Existing fork-reset tests now check inherited parent memory-reference invalidation. These unit/synthetic-state scenarios do not prove full engine callback behavior.
- **Product tests and integration:** new `tests/debugpy/test_memory.py` positive producer/boundary/reattach cases await the client gate; the no-client-capability regression was executed. The debugpy file was added to all four explicit full-tests workflows and all five corresponding `ci.yml` smoke lists; `tests/tests/` directory selectors include the unit file. README documents the approved exact-bytes contract/limits. These integration/documentation edits remain subject to verification.
- **Isolated interpreters:** source-native 3.15, 3.10, and 3.14t environments were provisioned with the receipts below. No base debugger environment was modified. Provisioning alone is not execution evidence.

All paths in the following tables are relative to the bound private artifacts root. SHA-256 values and results are caller-supplied; the planner did not verify artifact bytes or run commands.

| Environment | Receipt | SHA-256 |
| --- | --- | --- |
| Python 3.15 | `native/issue106-py315-env/environment.json` | `801ff6d505c31d04eb7f517ba5169842afd4dd6f3b0ee304e000de964b38519f` |
| Python 3.10 | `native/issue106-py310-env/environment.json` | `ee7527160674966b393ccd2ce3ff9c62e54a099aa62e46d050668c33306b2247` |
| Python 3.14t | `native/issue106-py314t-env/environment.json` | `a38e4f9bc593c35901a5cb4102ca255e1829c890d3a176d8dbca2cbe6d2a75ad` |

| Executed selection / result | Receipt | SHA-256 |
| --- | --- | --- |
| 3.15: `test_memory.py`, `test_tracer_stop_state.py`, `test_fork_reset.py`, `test_stack_snapshots.py` — passed | `native/issue106-lifetime-r1/tests.json` | `804c47ebf676fbd15394d5883fb8642851318657155a1bd637c154f5b46ddc23` |
| 3.10: same unit/lifetime selection — passed | `native/issue106-py310-lifetime-r1/tests.json` | `e5a5ff203a84a69a9284d2e2306ce4d0d691776bc0aba72dcb1b835d091d4fa0` |
| 3.14t: same unit/lifetime selection — passed | `native/issue106-py314t-lifetime-r1/tests.json` | `5070e29c228689de2b524d4efa0fc86623f90842f5bc346e2a08fcd4d0ae59f3` |
| 3.15: rerun after refined types, fork-reference, and selective-frame cases — passed | `native/issue106-lifetime-r2/tests.json` | `71918a6f7a19b0b95f95d397306e83d6bef3c82776a12dda51e64d8abe767f36` |
| 3.15 native launch/attach: `tests/debugpy/test_memory.py::test_client_without_memory_references` and `tests/debugpy/test_evaluate.py::test_evaluate` — passed | `native/issue106-no-capability-r1/tests.json` | `78b3ca698d37109a31b247cd0b2b127459338f1ae497fa2c9421ff00bf551788` |

- **Quality results:** full configured Ruff check and `git diff --check` passed, as reported by the caller; no such checks were run by this planner. Pyright reports zero diagnostics for the new module and added handler methods. The broader selected five existing files have baseline **147 errors / 13 warnings**; the integrated six-file selection has **142 errors / 13 warnings**. A repository-wide clean typecheck is **not** claimed. Pre-existing diagnostics remain a limit; no unrelated fixes.
- **Open owner / limits:** revised fixture editor owner `3f090365-5163-445b-958b-5196aac803ef` remains running as reported, with no result supplied. No positive-capability proof, product-client acceptance, source ReviewService review, archival, commit, push, PR, Watcher, or merge has been performed. Applicable backend/engine-callback proof remains pending; do not infer it from unit/synthetic-state or no-capability passes.
- **Planner maintenance only:** same-root binding/policy read and diagnostic identity check succeeded for this bounded update. Only this plan is edited; the planner did not research product code, execute tests, use Git, publish, or archive.

### 2026-12-01 — qualified fixture EOF pass, positive native validation, and source trace

All facts, results, source observations, and hashes in this checkpoint are supplied by the caller. The planner did not inspect the external sources, rerun tests, read review output, or independently verify evidence bytes. Earlier checkpoints retain their historical state.

- **Revised fixture:** `ui/issue106-readmemory-client-gate/approved-suffix-v4/gate-result.json`, SHA-256 `a6c94793e6bc8d0ea51465628f77289141c1b368d0f926c956108361b0138904`. Actual Variables / View Binary Data / official Hex Editor **1.11.1** on VS Code **1.148.0** rendered exactly five real bytes, preserved an embedded real zero, and showed no visible cells for empty data. These fixture EOF assertions passed; the original failed no-suffix report remains unchanged.
- **Fixture protocol scope:** **19/19** supplementary probes, **36** associated responses, and no repeats in the recorded **one-second** quiet windows. Range-URI attempts did **not** establish beyond-EOF, negative-offset, or zero-count rendered boundaries. Explicitly protocol-only probes are not UI proofs, and the bounded observation windows do not prove absence of all future retries.
- **Fixture error-presentation limit:** invalid/expired DAP requests correctly failed, but Hex Editor was **LOADING at capture**; settled error UI is unverified. This is not readable empty data, successful unreadable memory, or proof of a retry loop. The release/product gate remains **false**.
- **Fixture cleanup:** all **26 owned observed PIDs were independently confirmed gone**, as supplied; this is individual-PID evidence, not cleanup inferred from a count, and does not settle cleanup of the newly running product/review work.
- **Validation-only integration:** parent then locally enabled common `supportsReadMemoryRequest` and resident `supportsMemoryReferences` parsing to exercise the actual product after the fixture EOF pass. This is local product-validation integration, **not shipping or product acceptance**.

Receipts below are relative to the bound private artifacts root; all are supplied as passing selected native runs, not post-archive/final-head validation.

| Executed selection / result | Receipt | SHA-256 |
| --- | --- | --- |
| Python 3.15: full new `tests/debugpy/test_memory.py` passed; actual launch/attach producers, EOF, all argument failures, old references after resume/reattach, and both selected backend fixture variants | `native/issue106-positive-dap-r1/tests.json` | `4425fba022d88bdc3724f5cd2ed2bc44a91dc5cd38f9483f30663f0498fe2b05` |
| Python 3.15: seven-selector coherent candidate selection passed — 281 passed / 12 skipped / 293 cases; 0 failed / 0 errors | `native/issue106-py315-candidate-r1/tests.json` | `b67f49ec0ad772a4f4503808f65c383347c15f173728a5e311695f3255f6bce1` |
| Python 3.10: same coherent candidate selection passed — 270 passed / 22 skipped / 292 cases | `native/issue106-py310-candidate-r1/tests.json` | `4b10b025b9f255d2b9b75cf23d290bf5649f86f770f0b31914094b9694b07b00` |
| Python 3.14t: same coherent candidate selection passed — 277 passed / 16 skipped / 293 cases | `native/issue106-py314t-candidate-r1/tests.json` | `bd23cff12126c08968c0b06d3321c7ca18fc3d12d306e127128f845be083c4f3` |

- **Coherent candidate scope:** each seven-selector run selected the new unit/native memory files, existing tracer-stop/fork-reset/stack-snapshot files, `test_evaluate.py::test_evaluate`, and `test_threads.py::test_independent_single_thread_continues`. Product backend selection is exercised through actual DAP `tracing_backend` fixtures; no independent callback instrumentation is claimed.
- **Actual-product owner:** same-task follow-up assigned to editor owner `3f090365-5163-445b-958b-5196aac803ef`, reported running with no result. Parent is keeping product files stable for this run; do not substitute the fixture result for product acceptance or start a duplicate worker.
- **Candidate review owner:** actual source ReviewService call reported running in shell `116`, output `review/issue106-candidate-r1`; no result/readback yet. Final-head review remains pending.
- **User-requested direct TypeScript/VS Code source trace, supplied:** parent traced the pinned JS `readMemory.ts` template clamping `readStart`/`readCount`, `variableStore.readMemory` yielding real bytes, and `debugAdapter._onReadMemory` returning `count - memory.length`. VS Code `debugModel.ts` (793–826) partitions valid/unreadable extents and `debugMemory.ts` (161–192) returns only actual valid bytes. References: [pinned JS template](https://github.com/microsoft/vscode-js-debug/blob/00d15efb746104a802eaa2a6fc41b588ac9be8fe/src/adapter/templates/readMemory.ts), [pinned VS Code model](https://github.com/microsoft/vscode/blob/661626d0e72f97806550790a98fb87116c9db825/src/vs/workbench/contrib/debug/common/debugModel.ts#L793-L826). This is attributed source tracing, not additional rendered/runtime proof.
- **Stricter error contract preserved:** JS unknown references return unreadable memory, but that behavior is **not adopted**. Approved issue 106 unknown/expired/malformed-reference errors still fail; do not convert errors to success to accommodate client presentation.
- **Stock-client spinner provenance, supplied direct source inspection:** `rawDebugSession.ts` (757–788) rejects `success: false`; official Hex Editor v1.11.1 `hexEditorProvider.ts` (348–350) awaits `document.readBuffer`; `shared/protocol.ts` (344–353) replies only on a fulfilled promise. Record this as a stock-client error-presentation limit, not readable empty data or proof of a retry loop; settled error UI remains unverified.
- **Remaining lifecycle:** actual-product acceptance, completed/final-head review, archival, final checks, publication, Watcher, and explicit merge remain pending. No commits, PR, Watcher, or merge were performed. Original authority, exclusions, explicit merge grant, and historical failed gate remain unchanged.

### 2026-12-01 — full-review containment, lightweight disposition, and quality details

These are caller-supplied facts from the checkpoint preceding the actual-product PASS below. The planner did not execute recovery, review, checks, Git, process inspection, or publication.

- **Generic full review — no verdict:** shell `116` repeatedly raised SDK-callback `ConfigurationError` through `review/copilot_client.py` → `_log` → `review/logging_utils.py` → `current_context`. The toolset session identified the known generic full-review callback-context failure; no authentication diagnosis is claimed.
- **Owned containment, not cooperative cleanup:** the original one-shot CLI had no external cooperative cancellation. Parent forcibly contained exact creation-owned shell `116`; all **29 observed local review/SDK/MCP PIDs**, checked with birth/parent identity, were absent at **2026-12-01T21:15:59.4668871Z**. Receipt: `recovery/issue106-full-review-containment.json`; original **11-MB output retained**. Cooperative SDK cleanup is **unverified** and no full-review verdict exists. The separate source-editor service was untouched; no pack edits.
- **Documented same-context fallback only after verified absence:** `run.py review --base-ref origin/main --include-untracked --lightweight --output review\issue106-lightweight-r1` completed **exit 0**. Supplied receipt `review/issue106-lightweight-r1`, SHA-256 `6c5b05376e4af22aa6caa0dafdc6981529746d339a7bc29f1a0208df1c51f277`; source implementation `ReviewService.ai_review_local`, `result_valid=true`, single-agent reviewer completed. This is **LIGHTWEIGHT** source review, not equivalent to the interrupted multi-agent full review. Callback logging exceptions still occurred and are retained, but an actual verdict returned.
- **Lightweight disposition at that checkpoint:** no product-code finding; the only warning, fingerprint **`70a071389189ae21`**, concerned completing actual-product editor acceptance before merge readiness. Parent accepted it as a valid remaining gate, not completed by promise. Its later evidence-backed resolution is recorded in the next checkpoint.
- **Precise native results:** counts/skips are attached to the three existing candidate receipt rows above. All three native-owner outcomes were `passed`, `native_tests_executed=true`, and `cleanup_verified=true`. Skips remain skips, not passes or full supported-matrix coverage; these native cleanup flags do not attest cooperative cleanup of the interrupted full review.
- **Import and quality check:** `uvx --from import-linter lint-imports --config pyproject.toml` passed **3 kept / 0 broken contracts**, **93 files / 404 dependencies**. Full Ruff and Git diff whitespace checks also passed. Existing broader Pyright diagnostics remain a declared limit; no unrelated fixes or repository-wide clean typecheck claimed.
- **Publication observations, not completed gates:** caller's `git ls-files .github` search filtered for pull-request templates found none tracked. GitHub active Protect main rejects deletion/non-fast-forward updates; active Require CI requires **23 specific CI contexts** and a **strictly up-to-date base**, with no bypass authorized. Context names were not supplied here. Actual final-head checks and the source Watcher after publication remain required.
- **Historical state at this checkpoint:** actual-product editor owner was still running, product files unchanged, with no archive/commit/push/PR/Watcher/merge. The next checkpoint supersedes only that pending editor result and resulting readiness/warning disposition.

### 2026-12-01 — actual-product acceptance PASS and ready-for-PR-preparation handoff

All observations, completion dispositions, and hashes below are supplied by the caller, not rerun or independently verified by the planner. Native/source/DAP actual-product evidence is distinct from the earlier controlled fixture.

| Actual-product evidence | Supplied reference / SHA-256 |
| --- | --- |
| Gate result — **PASS** | `ui/issue106-readmemory-client-gate/product-r2/gate-result.json` — `c5ce3e38b22be6086365dc0dc12092fdedb3032029887a83fbb9b5e50566e779` |
| Associated manifest | `89ba4f479548969a87b88221ff9a0e568100f4de0f40b0c5d2593142738e0de0` |
| Associated identity | `e7fcd42ce79580d588d4746a3964aa46d4d3f3ff595d336a8b63e99f907e5844` |
| Actual traffic | `d41e530d27acb721486460d9bf743aab4877f4702dfea48d13aff66ebf134e58` |
| Owned cleanup | `5ac1bfe27c57a95727e167ca3cbe83cc17d0566911cdcc7e3794c3aa83fc3ab5` |
| Unchanged source snapshot | `a9874d7a92afbe21efd71c3ab7ddd41162532a67881b7be6ec8350bba8539f40` |
| Unchanged source diff | `2856a7e014ce9c10e471f95fa7d8322bbcd0343a10f52ecad80051596b6e83bb` |

Only the gate-result path was supplied explicitly; exact associated-evidence filenames are not invented.

- **Actual product/profile:** source editor owner `3f090365-5163-445b-958b-5196aac803ef` returned PASS using actual **CPython 3.15.0b3 / MonitoringEngine**, VS Code **1.148.0**, and official Hex Editor **1.11.1**. Bound source `workspace/product_memory.py`, breakpoints 45/48. Variables / View Binary Data rendered exactly **five real cells**, preserved a real embedded `00`, and fabricated no empty/EOF bytes; the actual 4,096-byte read returned **five bytes plus `unreadableBytes: 4091`**.
- **Supplementary actual-product evidence:** **14/14** probes, including old-reference rejection after resume/count zero and fresh-reference rendering; **23 requests / 23 associated responses**. No additional reads in the recorded **one-second** quiet windows; finite windows are not unbounded no-loop proof.
- **Product run/cleanup:** actual stdout matched, debuggee exit **0**, termination/disconnect acknowledged, adapter exit **0**, and **29 observed owned PIDs independently absent**. This is product-run cleanup, distinct from the earlier fixture and full-review process evidence.
- **Candidate stability/ownership:** source snapshot and diff hashes above remained unchanged. Editor role made **no product, plan, Git, or PR edits**. Caller confirms the previously supplied 3.15/3.10/3.14t native counts and Ruff/import-contract results remain passing on this unchanged product candidate.
- **Retained limits:** stock invalid/expired-reference **LOADING** presentation and a post-disconnect transport diagnostic remain explicit. No error was converted to success. Editor **Settrace/attach were not exercised**; native DAP backend fixtures and attach coverage are retained separately. The product-editor PASS does not itself establish release, CI, final-head approval, or merge.
- **Lightweight warning resolved by evidence:** warning **`70a071389189ae21`** was exclusively the pending actual-product acceptance gate. The supplied product-r2 PASS and retained evidence now resolve it; no other product finding was reported. This completes the selected lightweight source-review disposition, **not** the interrupted full-review profile. No full-review verdict or verified cooperative SDK cleanup is claimed.
- **Caller completion/readiness:** implementation, focused native evidence, configured candidate quality work, and lightweight review are complete with the declared limits; actual-product acceptance is now supplied. Mark **ready for PR preparation**, not archived, finally validated, published, approved, or merge-ready.
- **Writer handoff/freeze:** parent is preparing the required archival **before** final validation/commit/push/PR/Watcher. The planner does **not** move/archive this file. After this update, pause all plan writing until the parent supplies the archived `PLAN_PATH`; no subsequent active-path writes or duplicate active plan. No future commit SHA is invented. No PR exists; all final candidate/final-head/CI/approval/explicit-merge gates remain pending under the original entrusted scope.

### 2026-12-01 — trusted archival and final post-archive candidate checks

The following are caller-supplied actions/results; the planner did not operate Git, run checks, inspect external issue content, or initiate publication/Watcher/merge.

- **Trusted archival completed first:** parent staged the exact formerly untracked plan, then used trusted-host `git mv` to archive it. Parent verified the former active file absent, `.github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md` present, and no duplicate. All final checks below followed archival. This update writes only that archived path; it does not perform archival.
- **Final source-native runs:** all three outcomes passed on the same seven selectors/current product source as the earlier runs whose passing counts were 281 / 270 / 277. No new final case/pass/skip counts were supplied, so none are invented or projected from earlier receipts.

| Final run | Receipt, relative to bound private artifacts root | SHA-256 |
| --- | --- | --- |
| Python 3.15 — passed | `native/issue106-py315-final/tests.json` | `a22adbd80b02d0c61af6e68ba7716e4c538e062631f8468aed2de54c03bb5291` |
| Python 3.10 — passed | `native/issue106-py310-final/tests.json` | `fecf144ef2701beaae90d0861a0dcae6adfe0582cf8a93882ab90e8daaa02fdf` |
| Python 3.14t — passed | `native/issue106-py314t-final/tests.json` | `393957aaaf50e54e9535bbf3da5c102a8f36aee395e967abe5b3553270b4cb19` |

- **Final quality:** full Ruff, all three import-layer contracts, and staged/unstaged Git diff whitespace checks passed after archival. Active plan remained absent. These are supplied results, not checks executed by the planner.
- **Evidence continuity:** product files are unchanged since actual-product UI acceptance and lightweight review; warning `70a071389189ae21` remains resolved by product PASS. This documentation/plan checkpoint does not claim new native-engine coverage. All prior coverage, static-baseline, interrupted-full-review/cooperative-cleanup, stock error-UI, and finite-observation limits remain.
- **Issue checkpoint:** [artifact 3](https://github.com/microsoft/debugpy2/issues/106/artifacts/3) now records the approved contract, actual-product acceptance, native counts, quality, lightweight review, and limits; the issue front status links it. All original requirements/assignments are retained, issue remains open pending PR merge, and original artifact 2's failed no-suffix evidence is unchanged.
- **Publication baseline:** parent fetched intended `origin/main`; both HEAD and origin/main are `88668c25ccefe3a6756e22f6ab612d0a1243d7be`, **0 ahead / 0 behind before the candidate commit**. No tracked GitHub PR template found. This is not a future commit identity or a clean-working-tree claim.
- **Publication-ready handoff only:** parent will publish with **one exact-head feature Agent assessment** and **Fixes #106**, then one persistent actual source Watcher. Source final-head review/approval, the 23 required CI contexts/strict base freshness and other branch gates, and explicit merge remain unfinished. No PR exists. Planner starts/runs none of those actions and does not require/invent a future commit SHA.
- **Writer pause:** use `.github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md` for the next bounded update after a material publication/source Watcher report. Writing pauses after this handoff; no active copy is recreated. Earlier active-path handoff/freeze statements in dated checkpoints are historical and superseded by this archived-path checkpoint.

### Evidence dispositions and remaining gates

| Evidence | State | Required retained context |
| --- | --- | --- |
| Revised fixture compatibility result | Qualified EOF/rendering assertions passed; stock-client limits retained | approved-suffix-v4 receipt above; five real bytes, embedded zero, empty rendering; protocol-only beyond/negative/zero probes; invalid/expired DAP errors correct but settled error UI unverified; 26 owned PIDs individually confirmed gone; not release/product acceptance |
| Product native behavior and owner ordering | Supported focused proof and same-source post-archive final native checks complete | Original positive DAP/coherent-run counts/skips/cleanup flags retained separately from three final passed receipts above; no new final counts, independent callback instrumentation, or full-matrix coverage claimed |
| Actual product real-client acceptance | PASS — MonitoringEngine editor profile, limits retained | product-r2 gate/manifest/identity/traffic/cleanup and unchanged snapshot/diff hashes above; actual wire/rendered/stdout/exit evidence, 14 probes, 23 request/response pairs; stock error-UI/transport limits and no editor Settrace/attach claim |
| Lint/type/import-layer and CI-list verification | Supported candidate/final quality work complete; broader type limits retained | Final full Ruff, all three import contracts, and staged/unstaged whitespace checks passed after archival. Earlier import analysis: 93 files/404 dependencies. Baseline 147 errors/13 warnings vs integrated 142 errors/13 warnings retained; no repository-wide clean typecheck or final-head CI success claimed |
| Source ReviewService review and repairs | LIGHTWEIGHT review complete; sole warning resolved by actual-product evidence; no full verdict | review/issue106-lightweight-r1 SHA above, result_valid=true; warning 70a071389189ae21 resolved by product-r2. Generic full-review containment receipt/11-MB output retained, cooperative SDK cleanup unverified; final-head review/approval still pending |
| Archived final candidate / published head | Archived and supported final checks passed; publication pending | .github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md is the sole plan path; final receipts above identify same-source runs. Future commit/head SHA, PR URL and exact-head feature assessment remain unavailable until actual publication, not prerequisites invented for this handoff |
| Watcher, final gates, explicit merge | Pending | One source Watcher after publication; 23 required CI contexts, strict up-to-date base, final-head approval/QA/branch outcomes, no bypass; GitHub merge SHA/state, issue closure and source terminal success |

No commands in the future work items are represented as executed results. This feature plan does not require fabricating a failing-before bug explanation.

## Decisions

Dates below are recording dates for the supplied approved decisions, not newly inferred dates of their original adoption.

| Recorded | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-12-01 | Exact built-in bytes only, including empty, exposed only from valid suspended Python frames through eligible shared producers | Approved narrow read-only scope; preserve variable behavior and avoid live/synthetic references |
| 2026-12-01 | Finite nonnegative reads carry actual data plus positive unreadable suffix; negative prefix remains empty plus bounded prefix unreadable | Latest user approval supersedes no-suffix proposal after retained client fixture failure |
| 2026-12-01 | Invalid requests/references remain failed responses; no padding or client-specific exception | Approved truthful protocol and validation boundary |
| 2026-12-01 | Existing coordinator owns reference lifetime, including pre-unblock invalidation and peer independence | Approved authoritative per-thread semantics; no duplicate state machine |
| 2026-12-01 | Enforce opaque generation scope, 512 records, 32 MiB, deduplication, and bounded request/page costs | Approved identity/resource contract; no silent live eviction |
| 2026-12-01 | Preserve historical fixture failure and obtain revised fixture plus separate product-client evidence | Neither fixture nor source observation proves product acceptance; capability/metadata advertisement waits for passing revised gate |
| 2026-12-01 | One plan and one persistent source Watcher; trusted host archives before final candidate/publication sequence | Approved source lifecycle ownership; CI/review follow-ups use the archived path, not a new active copy |
| 2026-12-01 | Continue through gated explicit merge, not auto-merge or release | Original entrusted user scope includes merge; applicable final-head gates and terminal verification remain mandatory |
| 2026-12-01 | Record Revision3 requirement synchronization and preliminary candidate/evidence without completing the client gate or acceptance | Supplied bounded UPDATE; all eight issue acceptance items remain unchecked, advertisement/client-flag parsing stay disabled pending W01, and original authority/merge scope and historical failed gate are unchanged |
| 2026-12-01 | Record the revised fixture EOF pass and subsequent local capability/client-flag enablement for actual-product validation only | Later supplied checkpoint qualifies the earlier disabled state: rendered EOF assertions passed, other range probes are protocol-only, settled error UI is unverified, and release/product acceptance remains false |
| 2026-12-01 | Preserve failed responses for unknown/expired/malformed references despite JS fallback behavior and stock-client spinner limitations | Supplied direct source trace does not alter the stricter approved issue 106 error contract; never convert errors to successful empty/unreadable data |
| 2026-12-01 | Retain the interrupted generic full-review failure and verified owned containment; distinguish the successful lightweight source verdict | Known callback-context failure, not an auth diagnosis; full verdict/cooperative SDK cleanup absent. Documented same-context fallback ran only after observed process absence, returned result_valid=true, and is not equivalent to full multi-agent review |
| 2026-12-01 | Resolve lightweight warning 70a071389189ae21 with supplied actual-product acceptance evidence | The only warning exclusively awaited product acceptance; product-r2 PASS now supplies actual wire/rendered/run/cleanup evidence with profile limits. No other product finding and no invented full-review success |
| 2026-12-01 | Mark unchanged candidate ready for PR preparation and transfer archival ownership to trusted parent | Caller records implementation/native/quality/lightweight-review completion and product acceptance. Parent archives before final validation/publication; planner pauses after this update until archived PLAN_PATH is supplied. Final-head/CI/approval/merge remain separate unfinished gates |
| 2026-12-01 | Record completed trusted archival and supported post-archive final checks; use only .github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md | Parent performed staged-plan git mv and verified no active duplicate before final native/Ruff/import/whitespace checks. Same product source and coverage; only evidence-supported acceptance entries are checked. No invented final counts or future commit SHA |
| 2026-12-01 | Complete publication-ready handoff and pause archived-plan writing until material publication/Watcher facts | Parent owns commit/push/PR, one exact-head feature assessment with Fixes #106, one persistent source Watcher, and separately gated explicit merge. Issue 106 stays open until PR merge; source final-head review/approval/CI and merge are not completed by local proof |

## Risks / unknowns

- Qualified fixture EOF and separate actual-product editor acceptance passed. Range-URI attempts did not prove all rendered boundaries; stock invalid/expired settled error UI remains unverified, with LOADING and post-disconnect transport diagnostic retained as limits. The historical no-suffix failure is unchanged.
- Actual-product acceptance is specifically CPython 3.15.0b3 MonitoringEngine in the reported VS Code/Hex environment. Editor Settrace/attach were not exercised; native backend/attach evidence is separate. Neither lane independently establishes release, final-head CI/approval, or merge readiness.
- Lifetime/resource proof combines recorded unit/synthetic-state cases and selected native DAP paths; no independent callback instrumentation is claimed. Preserve that evidence boundary rather than describing every engine callback or supported configuration as independently observed.
- Exact candidate results are 3.15: 281 passed/12 skipped/293 cases; 3.10: 270 passed/22 skipped/292 cases; 3.14t: 277 passed/16 skipped/293 cases. All three owners report passed/executed/cleanup verified, but skips and unexercised matrix entries are not passes.
- Budget boundaries, owner-scoped deduplication, selective invalidation, and lookup-before-revocation retain their declared unit/native evidence. Supported same-source post-archive final checks passed; unchecked composite acceptance entries remain declared evidence limits rather than invented exhaustive exclusion/ordering/fault-path/architecture proof.
- The stock-client LOADING capture/source trace does not establish readable empty memory, a retry loop, or settled error presentation. Preserve failed invalid-reference responses rather than masking them.
- Broader selected Pyright diagnostics remain (baseline five files: 147 errors/13 warnings; integrated six files: 142 errors/13 warnings). Zero diagnostics in new module/added handler methods does not establish a repository-wide clean typecheck. Supplied post-archive Ruff/import/staged and unstaged whitespace checks passed; final-head CI/review approval remains pending.
- The generic full review has no verdict after callback-context failure and forced owned containment; cooperative SDK cleanup is unverified despite all observed review PIDs being absent. The valid lightweight source verdict and evidence-resolved warning do not establish full-review equivalence or final-head approval.
- Trusted archival and supplied final candidate checks are complete at `.github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md`. Candidate commit/trailer/push, PR/head, Watcher identity, 23 required CI contexts/strict base freshness, source final-head review/approval/QA/branch gates, and merge facts remain pending. No bypass or future SHA is authorized/invented; writing pauses until the next material publication/Watcher report.
- A stale App MCP policy was previously reported after fast-forward. Preserve same-context roots and the documented fresh route if encountered; do not interpret policy refusal as permission to bypass it.
- The planner did not inspect linked discussions or code. Any later conflict with these supplied approved decisions needs an explicit bounded decision/update, not silent strategy replacement.

## Learnings

- **Supplied observation to preserve:** a truthful short wire payload without an unreadable suffix did not imply truthful finite-object rendering in the tested VS Code/Hex client; the fixture displayed zeros beyond the real data.
- **Approved lesson:** retain wire and rendered evidence separately and preserve the failed proposal when changing compatibility contracts.
- **Supplied source/client lesson:** actual-data-plus-unreadable EOF handling can render truthful finite bytes while client error presentation remains unresolved. Separate protocol-only probes, bounded no-repeat windows, source tracing, fixture UI, and actual-product acceptance; do not weaken the approved failed-reference contract.
- **Supplied review/cleanup lesson:** verified observed process absence is not cooperative SDK cleanup, and a valid lightweight source verdict is not a full multi-agent verdict. Preserve both limits while resolving the actual product-acceptance warning with retained product evidence.
- **To capture after implementation:** actual lifecycle/pre-unblock proof, applicable backend/free-threaded results, documented finite-object semantics and resource limits, and product acceptance limitations. No unverified finding is promoted to repo guidance now.

## Next steps

1. **Parent / source publication owner:** use this publication-ready handoff with completed W10–W11 supported checks to perform W12 under the original entrusted scope: required trailer, successful push, intended-main PR, **Fixes #106**, and **one exact-head feature Agent assessment**. No tracked GitHub PR template was found. Exit: actual commit/head SHA and PR URL recorded after creation; no future SHA is required/invented here.
2. **Source Watcher / CI, review, and conflict owners:** after publication attach one persistent actual source Watcher and its detail canvas, then satisfy W13 source final-head review/approval/CI/QA/branch gates, including 23 required CI contexts and strict up-to-date base, without bypass. Exit: retained outcomes for the actual published head; local candidate checks/lightweight review do not substitute for those gates.
3. **Parent / lifecycle and creation owners:** perform the already authorized explicit merge only after W13, then complete W14–W15 terminal verification/cleanup/handoff. Exit: GitHub MERGED/actual merge SHA, issue 106 closed, source terminal success, and owned cleanup verified; no release or unrelated work.
4. **Planner / parent:** pause writing after this handoff until the next material publication/source Watcher report. Exit for resumption: a bounded UPDATE with new supplied facts and PLAN_PATH `.github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md`; no active copy or duplicate controller.

Batch future meaningful publication/source Watcher results into bounded `UPDATE` requests against `.github/plans/archived/FIX_106_BYTES_READ_MEMORY_PLAN.md`. Until such a material report, plan writing is paused. Do not recreate or write an active copy, and do not duplicate the publication/review/monitoring lifecycle.
