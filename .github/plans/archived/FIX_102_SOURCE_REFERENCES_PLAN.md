# Source references and loaded-source lifecycle — issues #102 and #35

## Context

- **Primary issue:** [microsoft/debugpy2#102](https://github.com/microsoft/debugpy2/issues/102).
- **Companion issue:** [microsoft/debugpy2#35](https://github.com/microsoft/debugpy2/issues/35).
- **Kind:** Feature/enhancement.
- **Goal:** Complete source-reference resolution, in-memory source retrieval, canonical path/reference breakpoint identity, and observable loaded-source lifecycle.
- **User impact:** Clients can retrieve available generated/in-memory source without a fabricated filesystem path, use references consistently for source and breakpoint requests, and observe the debugger's loaded-source catalogue.
- **Authority:** `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: human`; the supplied human handoff defines the strategy and facts below. No strategy discovery was requested or performed.
- **Entrusted lifecycle:** Investigation, implementation, tests, validation, commits, pushes, PR creation, and CI/review repair until ready to merge. **Do not merge.**
- **Original user request, as supplied:** “Handle this issue end to end in debugpy2. Investigate, implement, add tests, and validate. Commit and push, open a PR, and monitor and address CI failures and review feedback until it is ready to merge. Do not merge.”
- **Reported issue state:** Both issues are open enhancements with no comments and empty artifact lists at handoff.
- **Workspace:** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-102-complete-source-reference-suppor~~7e4cc782`.
- **Branch, supplied:** `heejaechang-source-reference-support`.
- **Baseline, supplied:** `820fdf5372ccdcee718183f94b7dbb541654972a`.
- **Private artifacts:** `C:\Users\hechang\.copilot\session-state\4fd99555-afb3-4888-819a-96a9393ad8fd\files`.
- **PR:** Published [microsoft/debugpy2#241](https://github.com/microsoft/debugpy2/pull/241).
- **Current status:** **Archived; published PR #241, CI/review continuation pending (2026-11-11). Not ready yet.** Supplied current head is `b50f0571752febd76e526712dd6edcc02d5c5c91`; actual PR base is `820fdf5372ccdcee718183f94b7dbb541654972a`. The original branch was initially clean/synchronized. A test-only autoreload oracle correction and this checkpoint still require the original owner's commit/push, followed by new-head CI and live review continuation. Frame-snapshot race follow-up [#245](https://github.com/microsoft/debugpy2/issues/245) and bounded rerun/disposition remain unresolved. The existing source monitor is alive at `http://127.0.0.1:50297/?pr=241`, with monitoring true/status asking; no second owner. Keep this exact plan archived, with no active copy. Historical preparation/archival-pending entries below are superseded by this checkpoint, not erased. No merge or release.
- **Non-goals:** Decompilation, invented source text, arbitrary loader callbacks, comprehensive instrumentation of loader/compile calls, public release, and merge.

## Constraints & policies

- Work only in the specified debugpy2 worktree. Preserve its instructions and existing environments; do not retarget inherited MCP roots.
- The planner writes this plan only. Implementation, execution, Git, publication, and monitoring belong to the original task's owners.
- Preserve canonical source equality, the `resolveSymlinks` policy, presentation spelling, path mapping, and source mapping.
- Preserve behavior under both monitoring and settrace where supported. Record actual interpreter/platform/backend combinations and unsupported combinations rather than claiming an unexecuted matrix.
- Use the target's native regression harness. The prepared isolated environment is available as reported below; environment preparation is not test evidence.
- Behavioral changes require actual evidence. Select focused tests/probes for the claim; inspect runtime state with the debugger when the causal question requires state, ordering, freshness, timing, concurrency, or competing-producer evidence. Reverify behavior without investigative instrumentation.
- Keep evidence distinctions explicit: unit, DAP, adapter/server, and tracing-backend observations do not establish editor or native-injection behavior.
- Keep private debugpy2 source and evidence out of public debugpy outputs.
- Use the source review and PR Watcher owners rather than creating a competing lifecycle. CI/review readiness does not authorize merge.
- The plan remains the source of truth. Beads was not requested; its availability has not been checked.

## Acceptance Contract

1. **Observable change:** Source references identify the same session-local source across stack traces, retrieval, and breakpoint operations; clients can obtain available in-memory text and observe loaded-source lifecycle changes.
2. **Success criteria:**
   - [x] Repeated observations of one source resolve consistently through positive references; source retrieval and breakpoint requests agree on its identity. An issued positive ID also remains serialized and resolves unchanged when materialized in-memory text moves to a real file.
   - [x] A valid positive reference supplied with a conflicting path selects the referenced source.
   - [x] An invalid or stale positive reference produces an explicit failure and never falls back to a simultaneously supplied path.
   - [x] Available materialized in-memory text can be retrieved without inventing a filesystem path; angle-bracket generated DAP sources omit a bogus path.
   - [x] Empty available text is handled as available text; decoded non-UTF8 Python file content is handled correctly; unavailable content produces an explicit error, never decompiled or invented text.
   - [x] Requests through path/reference aliases replace the same source's breakpoints rather than creating independent breakpoint sets.
   - [x] In-memory breakpoint line/column resolution uses the same source-text access as source retrieval.
   - [x] Reference lifetime, reuse, and invalid-reference behavior are explicit; a stale reference cannot alias a later attach session because DAP IDs are process-unique.
   - [x] A shared session-local catalogue serves stack traces, source requests, and breakpoints.
   - [x] The loaded-sources capability and `loadedSources` request expose the observed catalogue consistently.
   - [x] Newly observed sources emit `loadedSource` new notifications; changed content emits changed notifications while retaining identity; unchanged observations do not emit duplicate changes.
   - [x] Retired availability and later restoration produce removed/new notifications, with refresh and reopen semantics documented and tested.
   - [x] Catalogue refresh occurs at native inspection/`loadedSources` and auto-reload observation boundaries; notifications are sent outside tracing locks. The remaining auto-reload/non-retention acceptance proof is complete for the executed DAP reload-ordering assertion and catalogue discovery's non-retention of an application `ModuleType` after `sys.modules` removal; this is not a general frame/module retention audit.
3. **Regression guard:**
   - [x] Existing path mapping, source mapping, and unmapped-file retrieval remain intact.
   - [x] Canonical source equality, presentation spelling, and `resolveSymlinks` behavior remain intact.
   - [x] Existing column resolution and file-backed breakpoint behavior remain intact.
   - [x] Relevant native scenarios retain parity under applicable monitoring and settrace backends.
   - [x] Source lookup does not invoke arbitrary linecache loader callbacks.
4. **Scope boundary:** Server source registry; DAP source, `loadedSources`, stack, and breakpoint integration; capabilities; direct native regression tests; related documentation. No decompilation, arbitrary loader callbacks, public release, merge, or editor/native-injection claims.

**Evidence scope:** Checked criteria reflect the supplied Windows AMD64 / Python 3.14.6 native selections below: the earlier clean 110/332 selections, the additional 70-case selection, applicable monitoring/settrace fixtures, and the 13 selected existing DAP mapping/symlink/source-map cases. These are separate selections, not a claimed count of unique tests or a full-version/platform matrix. Source-request refresh after initially unavailable content materializes is proven by focused unit and live DAP tests. The original autoreload whole-session exact-one oracle was invalidated by Linux 3.9 CI: rejected edits can produce distinct legitimate changed events. The corrected oracle requires exactly one worker-file `loadedSource` changed event in a **received-transition-fenced successful reload interval**, checked at reload and the final done stop; its focused local proof and pending new-head CI are recorded below. The retention unit specifically proves catalogue discovery does not retain an application `ModuleType` after removal from `sys.modules`. Outside-tracing-lock publication remains reported implemented. No dedicated frame-retention proof or generalized lifetime audit is claimed; the separate frame-snapshot interleaving follow-up remains unresolved.

## Strategy

The following is the owner's approved strategy, not a planner-generated implementation design. Baseline file names in the investigation log are supplied observations and edit-location hypotheses to verify, not directives to modify those files.

### Phase 1 — Direct evidence and native test readiness

- Use the supplied baseline observations to establish focused, retained evidence for the acceptance contract before claiming a fix.
- Use the prepared isolated native interpreter for the planned native checks; retain actual commands, results, and artifact paths when the execution owner supplies them.
- Distinguish the existing environment-recovery receipt from behavioral reproduction, failing tests, and passing validation.

### Phase 2 — Shared identity and source-text access

- Implement one session-local registry for source identity, presentation, references, and availability/change observations.
- Keep internal `Source.path` as the canonical runtime filename and `Source.logical_path` as presentation spelling; omit bogus paths for angle-bracket generated DAP sources.
- Use materialized linecache text or decoded Python files only. Reuse shared source-text access for in-memory breakpoint line/column resolution.
- Make positive references authoritative and invalid references terminal rather than path-fallback requests.
- Use process-unique DAP IDs while keeping catalogue state session-local so stale references cannot alias a later attach session.
- Make path/reference aliases share breakpoint replacement identity while preserving existing mapping and symlink policies.

### Phase 3 — DAP integration and observed lifecycle

- Serve stack traces, source requests, and breakpoints through the shared catalogue.
- Add the loaded-sources capability and `loadedSources` request, plus new/changed/removed `loadedSource` notifications.
- Refresh at native inspection/`loadedSources` and auto-reload observation boundaries, not arbitrary loader/compile instrumentation.
- Keep source identity across content changes; deduplicate unchanged observations; retire/restore availability with removed/new events.
- Send events outside tracing locks and avoid retaining application frames/modules.
- Document that the catalogue reflects observed sources at these boundaries rather than claiming exhaustive detection of every source creation.

### Phase 4 — Regression proof, documentation, and source review

- Add focused unit coverage for references, aliases, precedence, stale references, empty/non-UTF8/unavailable text, and new/changed/removed events.
- Add real DAP generated-source and unmapped-file breakpoint scenarios using launch and socket attach under applicable tracing backends.
- Preserve and exercise relevant mapping, symlink, and column regressions.
- Document reference lifetime/reuse/errors, generated-source presentation, refresh/reopen behavior, content availability, and observation limits.
- Run lint/format and source review before PR preparation. Record real results and remaining limits without editor/native-injection claims.

### Phase 5 — Plan closeout and entrusted PR lifecycle

- At implementation readiness, submit a bounded planner `UPDATE` with actual outcomes, evidence, remaining limits, and ready-for-PR status.
- The planner records the bounded closeout without moving the artifact. The trusted host/source publication owner follows `debugpy-pr-preparation`, respecting the existing explicit authorization and its confirmation gate, and performs final archival with `git mv`.
- Complete implementation-plan closeout before handing the PR to monitoring. Follow-ups use the archived `PLAN_PATH`; do not recreate an active copy for CI/review.
- The original owner commits and pushes, prepares/opens the PR, and uses the source PR Watcher to address CI and review until ready to merge. Merge and release remain unauthorized.

## Work items

Statuses below reflect the supplied 2026-11-11 closeout and subsequent PR #241 CI checkpoint, not independent execution by the planner. Historical passing evidence remains bounded by its executed scope; published PR status does not establish CI/review readiness.

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| ENV | Isolated native test environment | reported complete | Original implementation owner / source environment owner | Supplied preparation receipt retained; unchanged target requirements used; no implication that tests ran. |
| EVIDENCE | Direct baseline and post-change behavioral evidence | retained; CI checkpoint with baseline/platform limits | Original implementation owner | Retain generated-stop baseline limits, historical 110/332/70 results, rejected RCA proposal, revised gate/adversary outcomes, and corrected local focused proof. New-head CI remains required; baseline/head failure-preserving snapshot probe is not a full historical macOS repro or total PR exoneration. |
| REGISTRY | Shared source identity/reference/text registry | complete | Implementation owner | Shared `SourceRegistry`, process-unique positive references, reset/reattach stale-ID isolation, materialized/decoded text, and lazy-loader avoidance are reported implemented and covered. An issued positive reference stays serialized/resolvable through the materialized-memory-to-real-file content-backend transition. |
| DAP | Stack/source/breakpoint integration | complete | Implementation owner | Shared consumer IDs, reference precedence, alias replacement in both directions, invalid-reference atomicity, generated path omission, and memory-backed line/column resolution are implemented and covered by the final selections. |
| LIFECYCLE | Loaded-source capability, catalogue, and events | complete | Implementation owner | Capability/request, discovery, metadata/text refresh, and deduplicated new/changed/removed/restored events retain identity. State/publication locks are separate and publication is outside tracing locks. Initially unavailable source-request refresh is fixed and covered. The additional 70-case proof closes auto-reload event ordering and catalogue-discovery ModuleType non-retention within the exact acceptance scope above; optional-registry handling preserves standalone autoreload handler compatibility. |
| UNIT | Focused native unit regressions | complete | Implementation owner | `source-reference-unit-regressions`: 332 passed, no failures/errors/skips; includes stale-reference isolation, alias replacement, invalid-reference atomicity, decoding, lazy-loader avoidance, memory positions, and lifecycle refresh. Added module non-retention and memory-to-file persistence units also passed in the separate 70-case mixed unit/DAP selection. |
| DAP-TESTS | Launch and socket-attach native regressions | historical proof retained; oracle correction locally validated | Implementation owner | Retain the 110-case selection and historical 70-case result. Corrected received-transition-fenced reload oracle preserves rejected inputs, reference identity, breakpoint relocation, stepping/recovery; current focused 7-case selection passes locally, with new-head CI pending. |
| REGRESSION | Existing mapping/symlink/column guards | complete | Implementation owner | Final 332-case unit selection is clean; all 13 selected existing DAP mapping/symlink/source-map cases passed in the earlier mixed-result run. That earlier 356-case run is not a passing suite. Existing ordinary-file/template/mapping behavior remains covered by the earlier 332/110 selections and added 70-case proof. |
| DOCS | Related source-reference/lifecycle documentation | complete | Implementation owner | README/CONTEXT document session lifetime, invalid references, content lookup, and observation limits rather than comprehensive compile/import watching. DAP test file added to all four CI core selections; actual CI failures and continuation are recorded below. |
| VALIDATION | Native validation and lint/format | corrected focused local proof complete; new-head CI pending | Implementation owner | Retain historical 110/332/70 Windows AMD64 / Python 3.14.6 evidence and its limits. Corrected focused selection: 7 passed in 45.45s; unchanged original: 7 passed in 40.96s, supporting local nonreproduction. Scoped Ruff, range format 130–205, and diff hygiene passed. No local Linux/macOS 3.9/3.15 acceptance or full-project typecheck claim. |
| REVIEW | Source-owned local review | complete | Original owner / source review owner | One accepted initially-unavailable-text refresh finding was fixed and covered by unit/live DAP proof. Follow-up review has no actionable findings, full completeness, and `approval_eligible=true`; this is not PR approval. |
| CLOSEOUT | Implementation-plan closeout and archive | archived; bounded CI checkpoint recorded | Planner for bounded status updates | Maintain `.github/plans/archived/FIX_102_SOURCE_REFERENCES_PLAN.md` in place; no active copy, move, or re-archive. Preserve historical evidence and current unresolved follow-up. |
| COMMIT-PUSH | Entrusted commits and remote push | published head recorded; correction/checkpoint push pending | Original implementation/publication owner | Commit/push the test-only correction and checkpoint; verify new head and remote synchronization. No claim that this correction is already committed/pushed. |
| PR | Entrusted PR preparation/creation | published #241 | Original owner / source publication owner | Actual PR URL recorded above; continue the existing PR rather than creating another. |
| CI-REVIEW | CI/review shepherding to readiness | in progress; not ready | Original owner / existing source PR Watcher and repair owners | Existing monitor owns new-head CI/live feedback and bounded rerun/disposition. Address in-scope failures and record actual readiness; no second monitor, merge, or release. |
| SNAPSHOT-FOLLOWUP | Frame-snapshot interleaving disposition | unresolved; private issue #245 filed | Original owner / existing source monitor | Record bounded rerun/disposition and follow-up against #245 without claiming the historical invalidation actor is proven, converting disconnects into success, or rewriting threading. |

## Investigation log

### 2026-11-11 — Supplied baseline and environment handoff

All observations in this subsection are the historical initial caller-supplied handoff, before implementation/execution. Its then-pending statements are superseded by the closeout below. The planner did not research product code, reproduce behavior, run tests, inspect debugger runtime state, or operate Git.

| Evidence area | Supplied observation | Status / limits |
| --- | --- | --- |
| Baseline | HEAD `820fdf5372ccdcee718183f94b7dbb541654972a`. | Context for the supplied investigation; no product edits reported. |
| Stack references | `adapters/_inspection.py` owns a path-only reference dictionary and allocates new references on repeated unmapped stacks. | Supplied baseline observation; edit location is for the implementer to verify. |
| Symlink policy | `source_paths.py` has a second reference dictionary for `resolveSymlinks=false`. | Supplied baseline observation; preserve policy while unifying identity. |
| Breakpoints | `setBreakpoints` requires `source.path`. | Supplied baseline observation; native reference-only proof still pending. |
| Source identity | Equality uses canonical runtime path; `Source.logical_path` carries presentation spelling. | Supplied invariant to preserve. |
| Source text / positions | `source_code.py` compiles files; `source_positions.py` already avoids arbitrary linecache loader callbacks. | Supplied baseline observations; do not infer additional implementation details. |
| Generated names | Non-`.py` names are currently classified as templates, including generated Python names. | Supplied observation relevant to generated-source behavior; no runtime proof supplied. |
| Platform | Python 3.14.6 on Windows AMD64 is available. | Supplied environment fact; no broader interpreter/platform validation claimed. |
| Initial collection | Existing check interpreter initially failed native pytest collection because `pytest_timeout` was missing. | Environment/collection failure, not an acceptance-regression failure. Exact invocation/log not supplied. |
| Environment recovery | Source-owned `debugpy_test_environment` successfully prepared an isolated environment from unchanged target requirements. | Reported complete; not native test execution. |
| Prepared interpreter | `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-86fa828982bfe954\Scripts\python.exe`. | Supplied native interpreter for planned validation; execution still pending. |
| Preparation receipt | Session-relative `files\native-environment\environment.json`; artifact-root-relative `native-environment\environment.json`. | Supplied SHA256: `b433855d1248ccc761c3704ce689995854a866e764f5c3a3c1a9a911a1c3d3c1`; not independently reverified by planner. |
| Native behavioral evidence | No native tests yet. | No failing/passing acceptance evidence, backend results, or instrumentation-free verification supplied. |

### Original planned execution evidence — historical

- Focused units: reference stability/precedence/errors, path/reference alias replacement, stale attach-session references, empty/non-UTF8/unavailable source text, and lifecycle event transitions/deduplication.
- Native DAP: generated-source retrieval and breakpoints, plus unmapped-file breakpoint behavior, through launch and socket attach.
- Regression/native matrix: relevant source mapping, path mapping, symlink, and column behavior under applicable monitoring and settrace.
- Quality gates: lint/format and source review before PR; later actual CI/review results.
- Execution owners must supply exact invocations, selected interpreter/platform/backend, outcomes, artifact paths, unsupported combinations, and remaining limits in bounded updates. No commands or outcomes are fabricated here.

### 2026-11-11 — Ready-for-PR implementation checkpoint

The following implementation facts and results were supplied in the bounded `UPDATE`. The planner records them without independently executing or re-verifying the product. Native file selections and artifact references are retained as supplied; no missing runner invocation is reconstructed.

- **Identity/text registry:** Implemented `SourceRegistry` in `server/sources.py`; removed duplicate path-only reference ownership from `source_paths` and inspection. Source serialization registers shared stable canonical sources; source and breakpoint consumers use the same positive IDs. IDs invert the process-unique negative server DAP ID allocator, so previous-session references cannot alias fresh IDs. Reset closes and clears the old registry.
- **Retrieval and breakpoints:** Materialized linecache text, including empty text, or tokenize-based Python file decoding supplies content; lazy loaders are not invoked. Generated DAP sources omit `path`. Reference-only breakpoints work; a reference overrides a conflicting path; invalid references fail before replacing breakpoint state. Source-code helpers support memory-backed line/column resolution. Cached generated Python is traceable under both engines; existing frozen exclusions remain.
- **Observed lifecycle:** Implemented the `loadedSources` capability/request; discovery from loaded Python modules, materialized caches, and observations; metadata/text refresh; deduplicated new/changed/removed/restored events. Registry reference identity persists through availability changes. State locking is separate from event-publication locking, and events are emitted outside the tracing lock.
- **Documentation/CI selection:** README and CONTEXT document session lifetime, invalid references, content lookup, and observation boundaries, not comprehensive compile/import watching. The DAP test file is included in all four CI core selections; adding a selection does not establish a CI result.

### 2026-11-11 — Retained native evidence and quality gates

Artifact paths beginning with `files\` are session-relative; strip that prefix when resolving against the private artifact root in Context. Hashes below are caller-supplied, not independently recomputed by the planner.

| Evidence | Actual supplied result | Boundary / retained limits |
| --- | --- | --- |
| `files\baseline-generated-sources` | Native baseline timed out waiting for an initial stop in cached `<source-reference-cell>` generated code. Logs show an API breakpoint request followed by normal exit; direct source trace classified unknown generated origins as internal. | Actual failing native evidence for the generated-stop path, **not** a clean failing source-request assertion. No baseline reference-only DAP assertion was reached. |
| `files\source-reference-final\tests.json` | **110 passed; 0 failures/errors/skips.** SHA256 `04bbf0dc85fc25e681962ab307d9a2c232764d26ce19030bb847e17dc826bfc6`. | Selection: `tests/tests/test_breakpoint_validation.py`, `tests/tests/test_source_references.py`, `tests/debugpy/test_source_references.py`. Includes 12 real DAP generated/unavailable/unmapped-file/lifecycle cases; launch plus CLI socket attach where parameterized; both native monitoring/settrace fixtures. |
| Live backend assertions in the final generated-stop tests | The live target evaluates actual engine class, loaded debugpy path, and active tracing hook/local LINE events. | The native owner's generic `backend_execution_verified` field remains **false** because that report does not inspect these test assertions. Do not silently promote that field or claim generic backend attestation. |
| `files\source-reference-unit-regressions\tests.json` | **332 passed; 0 failures/errors/skips.** SHA256 `daf2389cb0e17d56f5c47dbc3937e6175b4c913400343a08915e971c8ec43d6c`. | Exact file selections as supplied: `tests/tests/test_source_references.py`, `test_source_paths.py`, `test_path_mapping.py`, `test_source_mapping.py`, `test_source_positions.py`, `test_frame_classification.py`, `test_breakpoint_validation.py`, `test_stack_snapshots.py`. Includes reset/reattach stale-reference isolation, path/reference alias replacement in both directions, invalid-reference atomicity, encoding, lazy-loader avoidance, memory line/column resolution, and lifecycle refresh. |
| `files\source-reference-reload-retention\tests.json` | **70 passed; 0 failures/errors/skips**, Windows AMD64 / Python 3.14.6. SHA256 `e16d0a34ad25f95fe168a75ad7dd05a63b9f46b6934c4af89d44e49bf692c82e`. | Selected `tests/tests/test_source_references.py`, `tests/tests/test_autoreload.py`, and `tests/debugpy/test_autoreload.py::test_body_reload_references_breakpoints_steps_and_recovery`; launch/socket-attach and monitoring/settrace fixtures ran. This historical local pass used the original whole-session changed-event oracle, subsequently invalidated by Linux CI; it does not prove a fenced successful-reload exact-one interval. Units verify catalogue discovery does not retain an application `ModuleType` after `sys.modules` removal and that the same positive ID is serialized/resolved when materialized in-memory text moves to a real file. |
| Earlier `source-reference-regressions` | Retained **356-case mixed-result run**. All 13 selected existing DAP mapping/symlink/source-map cases passed. Its 39 failures were 38 incomplete unit stubs and one asynchronous lifecycle assertion. | Those issues were fixed/rerun in the later clean 110- and 332-case selections. **Do not describe the 356-case run as a passing suite.** First/second/regression/fix intermediate failing runs remain retained. |
| `files\native-environment\environment.json` | Actual selected interpreter **Python 3.14.6, Windows AMD64**. SHA256 `b433855d1248ccc761c3704ce689995854a866e764f5c3a3c1a9a911a1c3d3c1`. | Source-owned native runner reports result-integrity and owned cleanup verified. No local Linux/macOS, other interpreter, editor, or native-injection proof; downstream CI remains pending. |
| Local quality gates | `ruff check .` and `git diff --check` passed after the additions. New code/tests formatted with the pack `check.py` PEP 723 launcher. | Execution belongs to the caller, not the planner. Final trusted-host checks after staging/archival remain pending. |
| Pylance observations | After source synchronization and the explicit `dict[str, object]` fix, current diagnostics are empty for `server/sources.py` and `server/source_code.py`, superseding the earlier stale helper diagnostics. | Current-file observations only; no full-project typecheck claim. |

### 2026-11-11 — Final source-owned review disposition

- **Initial full review:** `source-reference-review` identified that initially unavailable text was not rechecked by source-request refresh.
- **Disposition:** Accepted and fixed by observing all entries while preserving the initially unavailable loaded state. Focused unit and live DAP tests prove content can materialize and a source request emits `changed` without intervening stack/`loadedSources` observations.
- **Follow-up:** `source-reference-review-followup` returned no actionable findings, full completeness, and `approval_eligible=true`. No unfinished implementation follow-up has been identified. This local review result does not establish PR approval, CI completion, or permission to merge.
- **Preparation facts:** No PR template was found at `.github/*PULL*` or `.github/PULL_REQUEST_TEMPLATE/*`. No product version/locks changed because this is debugger source work, not a pack or distribution release.
- **Milestone:** Implementation ready for PR preparation; plan archival is host-owned and not yet performed. Commit/push, PR creation referencing both issues, and original source PR Watcher CI/review to readiness remain pending. Merge is explicitly prohibited.

### 2026-11-11 — Additional acceptance proof and corrected toolset attribution

The following is the caller-supplied bounded follow-up, not planner execution or new strategy.

- **Additional acceptance proof (historical; oracle claim corrected below):** The separate 70-case result passed locally with the original whole-session changed-event assertion and catalogue-discovery non-retention of a removed application `ModuleType`. The later CI checkpoint supersedes the successful-reload exact-one interpretation with a received-transition-fenced interval. No dedicated frame-retention test, exhaustive compile/import observation, or generalized retention audit is claimed.
- **Content-backend persistence:** `SourceRegistry` now keeps an issued positive reference in serialized state through a content-backend transition. The added source-reference unit verifies that the same positive ID remains serialized and resolves when materialized in-memory text moves to a real file.
- **Optional handler compatibility:** `_BreakpointsHandlers._on_source_changed` checks the optional registry consistently with standalone handler tests, preserving autoreload native tests without inventing a registry for adapterless stubs. Existing ordinary-file/template/mapping behavior remains covered by the earlier final 332/110 selections and added 70-case proof.
- **Final local observations:** Ruff and diff checks passed after the additions. Source synchronization and the explicit `dict[str, object]` fix leave current Pylance diagnostics empty for `server/sources.py` and `server/source_code.py`; no full-project typecheck result is implied.
- **Toolset-identity correction:** The parent owner actually called `debugpy_toolset_identity` successfully earlier: `files\toolset-identity.json`, SHA256 `1290d18371e982b5afc762d497b055d21308727e71d03c5c2284d6b98cfa9bb1`. Source pack **0.2.39**, fingerprint `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`, matched the running MCP's recorded import source snapshot; disk drift was false. A delegated planner's capture failure was a separate attempt and must not be attributed to the parent or used to negate this retained successful capture. The installed-copy fingerprint differs because that scope includes generated/export files; no explicit export was supplied. Fingerprints from different scopes are not equivalent, host-loaded agent/skill content remains unknown, and neither this receipt nor version/disk agreement establishes whole-toolset readiness.
- **Unchanged disposition and handoff:** The prior accepted/fixed source-review finding and approval-eligible follow-up remain as recorded. No pending implementation follow-up is identified. Original workspace, branch, issue scope, platform/baseline limits, and no-merge permissions are unchanged. The plan stays ready for trusted-host archive; archival, commit/rebase/push, PR creation, and the original source watcher's CI/review-to-readiness lifecycle remain pending. The planner has not moved the plan or performed those operations.

### 2026-11-11 — Published PR #241: bounded CI evidence checkpoint and unresolved follow-up

All facts below are supplied by the caller; the planner did not reacquire evidence, run tests, operate Git, publish, or start monitor/repair owners. This checkpoint supersedes historical preparation/archival-pending status and the original autoreload exact-one interpretation while preserving prior results and failed proposals.

- **Published state and ownership:** PR [#241](https://github.com/microsoft/debugpy2/pull/241) addresses [#102](https://github.com/microsoft/debugpy2/issues/102) and [#35](https://github.com/microsoft/debugpy2/issues/35). Current head `b50f0571752febd76e526712dd6edcc02d5c5c91`; actual base `820fdf5372ccdcee718183f94b7dbb541654972a`. Original branch initially clean/synchronized. The same source monitor remains alive at `http://127.0.0.1:50297/?pr=241`, monitoring true/status asking; no second owner. Original implementation/CI/review/commit/push authority continues until readiness, without merge or release.
- **Linux 3.9 settrace-launch CI:** Run `43113250954`, job `130834655397`, fails the original autoreload whole-session changed-source count of 2 versus 1. Server changed event seq 26 at t=1.170 follows the SyntaxError-rejected input and predates structural rejection at t=1.383 and the successful write; seq 31 at t=1.626 belongs to successful reload. These are distinct content/metadata phases, not duplicate successful-reload notifications. Exact stat tuples were not logged.
- **Rejected synchronization proposal:** Initial RCA gate passed, but the independent adversary **REFUTED** response-only `loadedSources` synchronization: the response can overtake an earlier forwarded event. That proposal was discarded and its failures retained.
- **Revised causal boundary:** **RCA_GATE PASS; RCA_ADVERSARY SURVIVED.** Receive the initial worker `new` event. After **each** rejected edit/evaluation, explicitly refresh via `stackTrace` and wait for the received worker `changed` event. Mark after both received transitions; write the successful edit only afterward. Await successful reload output, require a post-mark changed event, and assert exactly one post-mark changed event both at reload and the final done stop. This is a received-transition-fenced successful reload interval, not a whole-session count or response-only barrier. The complete unchanged evidence protocol is `files\ci-241-current-head\rca-evidence.txt`.
- **Independent probe evidence:** Revised artifact-native probe: **1 passed in 14.12s**, receiving rejected events 48/54, mark 55, successful event 57 (global count 3, post-mark count 1). The independent successful challenge includes final-stop exact-one verification: **1 passed in 14.39s**.
- **Correction scope:** Actual correction is test-only in `tests/debugpy/test_autoreload.py`, preserving all rejected inputs, reference identity, breakpoint relocation, stepping, and recovery. No product/threading edits, success-shaped disconnection fallback, or threading rewrite. No added review panel after the RCA/native independent challenge for this test-only oracle repair; this is not whole-product approval. No project version/locks changed for debugger-test CI repair, not pack/release content.
- **Uninstrumented focused verification:** Corrected selection **7 passed in 45.45s**, Windows AMD64 / Python 3.14.6: four autoreload cells (monitoring/settrace × launch/CLI attach) and three supported thread cells (launch-monitoring, CLI-attach-monitoring, launch-settrace). Original unchanged same selection: **7 passed in 40.96s**, supporting local nonreproduction. Scoped Ruff check, range format 130–205, and diff hygiene passed. No local Linux/macOS 3.9/3.15 acceptance claim; new-head CI is required.
- **macOS 3.15 failure:** Monitoring-launch job `130834655426` records actual server `stackTrace` #11 at t=0.512, worker frame at 0.519, suspension at 0.520, and `None.f_code` AttributeError at 0.535, before Source construction/new registry. Channel closes; launcher exits 1 at 0.641. This is **not** normal pre-probe debuggee exit. Newly completed ARM 3.15 core job `130834655474`, monitoring-CLI-attach, has the same stack/order.
- **Baseline/head mechanism probe and limits:** Actual baseline git-archive copy `820fdf5` and current head both execute the retained pytest mechanism probe. The real `current_frame` setter in `finally`, after the return expression, clears the cache; actual cleanup retires the returned snapshot; `__getstate__` raises the same `None.f_code`. Both pass by asserting that failure. Their `get_stack_trace` bytecode SHA256 is identical: `2c2704201bf43bae17d817a86c39c0990f77c9c77d2ab45e1e81c2af3e6fc3ae`. This proves an existing failure-preserving interleaving, **not** the exact historical macOS/ARM invalidation actor, a full uninstrumented macOS baseline reproduction, or total PR exoneration.
- **Retained evidence:** `files\ci-241-current-head` contains CI Linux/macOS logs (`linux39.log`, `mac315.log`, `arm315.log`), `before/after.txt` and XML, `receiver_probe.py`, `receiver-probe.txt` and logs, `test_snapshot_interleaving.py`, `snapshot-baseline/head.txt` and XML, and `snapshot-followup.txt`. First rejected proposal: `files\rca-adversary-241-probe` and its `*-retry2` evidence; successful independent challenge: `files\rca-adversary-241-received-barrier-native-retry`.
- **Unresolved handoff:** Private target follow-up [#245](https://github.com/microsoft/debugpy2/issues/245) tracks the frame-snapshot race. The original owner must still commit/push this correction plus checkpoint, monitor **new-head** CI/live feedback until readiness, and complete bounded frame-race rerun/disposition/follow-up through the existing source monitor. None of those pending actions is claimed complete; the plan remains archived and the PR is not ready yet.

## Decisions

Dates below are handoff recording dates, not claims about when the owner originally made each decision.

| Recorded | Approved decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-11 | Use one session-local registry for identity, presentation, references, and availability/change observations. | Owner strategy for the shared catalogue required by #102/#35. |
| 2026-11-11 | Preserve canonical internal runtime filenames and presentation spelling; omit bogus generated DAP paths. | Owner strategy and supplied canonical-equality invariant. |
| 2026-11-11 | Read materialized linecache text or decoded Python files only; share text access with in-memory breakpoint resolution. | Owner strategy; unavailable content must fail rather than be invented/decompiled or obtained through arbitrary callbacks. |
| 2026-11-11 | Positive references win; invalid ones never fall back; allocate process-unique DAP IDs. | Owner strategy for consistent resolution and stale-reference isolation across attach sessions. |
| 2026-11-11 | Refresh observed sources at native inspection/`loadedSources` and auto-reload boundaries, without retaining application frames/modules. | Owner strategy; arbitrary loader/compile instrumentation is outside scope. |
| 2026-11-11 | Deduplicate unchanged observations, keep identity on content changes, retire/restore availability with removed/new events, and send events outside tracing locks. | Owner lifecycle strategy; explicit notifications and refresh/reopen behavior are required. |
| 2026-11-11 | Use focused unit/native DAP proof, launch and socket attach, applicable tracing backends, regression guards, lint/format, and source review. | Owner validation plan; no editor/native-injection claims. |
| 2026-11-11 | Continue through commits/push/PR/CI/review to readiness; do not merge or release. | Original human delegation and explicit scope boundary. |
| 2026-11-11 | Accept and correct the initially unavailable source-request refresh finding; preserve initially unavailable loaded state while observing all entries. | Supplied source-owned review disposition; focused unit/live DAP proof and clean approval-eligible follow-up retained. |
| 2026-11-11 | Record implementation/EVIDENCE readiness with the actual generated-stop baseline limitation and selected-platform native results, not a fabricated baseline source-request failure or full-matrix pass. | Supplied 110/332 and additional 70-case clean selections, retained earlier failures, and explicit observation/backend-report limits. |
| 2026-11-11 | Close the remaining auto-reload/module non-retention acceptance proof within the added selection's exact scope; retain ready-for-PR status without moving the plan. | Supplied reload event-ordering, removed-ModuleType non-retention, and memory-to-file identity proof; no general frame-retention audit, publication, CI, or merge claim. |
| 2026-11-11 | Hand the ready plan to the trusted host for staging/archival and the already entrusted commit/push/PR/CI-review lifecycle; do not merge. | User explicitly authorized commits, push, PR, and CI/review to ready; only the trusted host moves the exact plan. |
| 2026-11-11 | Leave product version/locks unchanged for this debugger-source change. | Supplied distinction from a pack release or distribution release; no release is entrusted. |
| 2026-11-11 | Replace the whole-session autoreload exact-one oracle with the received-transition-fenced successful reload interval; discard the response-only proposal. | Linux CI distinguishes rejected-input and successful-reload events; initial gate was followed by adversary REFUTED, then revised RCA_GATE PASS / RCA_ADVERSARY SURVIVED and native independent challenge. Test-only repair; no product/threading changes. |
| 2026-11-11 | Keep this plan archived and continue published PR #241 with the existing source monitor; do not claim readiness yet. | Correction/checkpoint commit/push, new-head CI/live review, and bounded frame-race disposition remain pending. No new active plan, second monitor, merge, or release. |
| 2026-11-11 | Retain frame-snapshot follow-up #245 with explicit baseline/platform limits. | Baseline/head mechanism probes establish an existing failure-preserving interleaving, not the historical invalidation actor, full uninstrumented macOS baseline repro, or total PR exoneration. |

## Risks / unknowns

- The retained baseline is a native generated-stop timeout/normal exit, not a clean failing source-request assertion; no baseline reference-only DAP assertion was reached. EVIDENCE completion does not erase this limitation or any intermediate failures.
- Local native proof is Windows AMD64 / Python 3.14.6 only, using the supplied monitoring/settrace selections. Actual Linux 3.9/macOS 3.15/ARM 3.15 CI failures are retained; they are not passing platform acceptance. No local Linux/macOS 3.9/3.15, editor, or native-injection acceptance is claimed; new-head CI remains required.
- Live target assertions establish the selected engine/path/hook observations; the generic runner's `backend_execution_verified=false` remains unchanged. Do not conflate the two evidence layers.
- The catalogue reflects documented observation boundaries, not comprehensive compile/import watching. The historical 70-case pass does not validate the original whole-session exact-one interpretation across rejected inputs. Corrected focused evidence is limited to the received-transition-fenced successful reload interval, with exact-one assertions at reload and final done stop. Module non-retention proof concerns an application `ModuleType` after `sys.modules` removal, not a dedicated frame-retention proof or generalized lifetime audit.
- Earlier `source-reference-regressions` is a mixed-result run, not a passing suite. Only its 13 selected existing DAP cases and the later clean selections are reported passing.
- No full-project typecheck result is claimed. PR #241 is published and this plan is archived, but the test correction/checkpoint commit/push, new-head CI/live review, and readiness remain pending.
- The parent's successful toolset-identity capture establishes the recorded source/import-snapshot comparison, not equivalence across source/installed/export scopes or verified host-loaded agent/skill definitions. Host-loaded content remains unknown; whole-toolset readiness is not established.
- Frame-snapshot follow-up #245 and bounded rerun/disposition remain unresolved. Identical baseline/head mechanism failure and bytecode do not establish the exact historical invalidation actor or exonerate the whole PR. No success-shaped disconnect fallback or threading rewrite is authorized by this checkpoint. Public release and merge remain outside scope.

## Learnings

- Preserve the distinction between environment/collection recovery and actual native behavioral evidence in later checkpoints.
- README/CONTEXT now capture reference lifetime/errors, generated-source content lookup, and observation limits; do not recast these as exhaustive compile/import instrumentation.
- Initially unavailable entries must be reobserved by source requests so content materialization can produce a changed event without an intervening stack/`loadedSources` request; preserving initially unavailable loaded state is part of the accepted lifecycle fix.
- Keep assertion-level live backend observations distinct from a generic owner's `backend_execution_verified` field, and keep selected passing regressions distinct from a mixed-result parent run.
- A response-only barrier can overtake an earlier forwarded event. Fence the successful reload assertion on actually received rejected-input transitions; distinguish whole-session events from the post-mark interval.
- A failure-preserving baseline/head mechanism probe can establish an existing interleaving without proving the exact historical platform actor or full uninstrumented baseline reproduction.

## Next steps

1. **Original implementation/publication owner — commit/push correction and checkpoint:** Commit/push the test-only oracle correction and this archived checkpoint to existing PR #241. **Exit:** New head and remote synchronization verified; do not claim this is already done. Keep this exact archived plan in place, without an active duplicate.
2. **Original owner / existing source PR Watcher — new-head CI and live feedback:** Continue the existing monitor at `http://127.0.0.1:50297/?pr=241`; address actual CI/review feedback within the entrusted scope. **Exit:** Actual new-head results and feedback dispositions retained; no second monitor or unsupported local platform acceptance claim.
3. **Original owner / existing source monitor — bounded frame-race disposition:** Complete bounded rerun/disposition/follow-up for [#245](https://github.com/microsoft/debugpy2/issues/245). **Exit:** Disposition recorded with historical-actor and baseline/platform limits intact; no success-shaped disconnect fallback or threading rewrite.
4. **Original owner — readiness handoff:** Record actual CI/review readiness and remaining follow-up only when established, using this archived `PLAN_PATH`. **Exit:** Evidence-backed readiness state, with **no merge or release**. Current state remains not ready.
