# Issue 197: Template-aware stepping

## Context

- **Issue / authority reference:** https://github.com/microsoft/debugpy2/issues/197 — Add template-aware stepping for upstream debugpy parity.
- **Authority:** Initially `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: approved_handoff`; the parent-approved handoff and its supplied evidence define the preserved feature strategy and acceptance contract. This bounded update records the completed independently native-host replay/readiness, PR publication, and source PR Watcher handoff for issue 197, plus the active watcher lifecycle. No external technical approval is claimed.
- **Workflow / active owner:** ONE full source PR Watcher now owns review/CI repair and monitoring for published PR https://github.com/microsoft/debugpy2/pull/217. The entrusted native host completed current fenced replay/readiness, guarded publication, and watcher handoff within the original task's scope. This is not preparation-only, cold pipeline publication, or reconstruction of the closed IssuePipeline/controller. Earlier controller-only ownership statements are historical and superseded for this continuation; the plan remains active and unarchived.
- **Worktree:** `C:\Users\hechang\.copilot\session-state\ac9ef438-47d1-434a-89ba-07d2c55251f1\files\debugpy-workflow-pilot-197\.worktrees_8765\fix197`.
- **Status:** Implementation, AC1–AC9 acceptance, configured Ruff, review dispositions, fresh complete serial native replay/readiness, guarded publication, and source PR Watcher handoff are complete. At the publication checkpoint `9775d43352144f0d6bd6e6e8ef63ada583340961`, monitoring and settrace each passed the 298-test selection, configured Ruff passed, and source readiness returned `verified` with `evidence_is_current: true`; this later plan-only feedback correction does not relabel or rerun that native evidence. Historical failed replay and bounded recovery evidence remain recorded below rather than being relabeled as passing. PR monitoring remains active; no parent-idle monitor durability, merge, auto-merge, release, or new implementation is claimed.
- **Goal / user impact:** After stopping in a supported Jinja or Django template, stepping presents meaningful executable template locations, fresh inspectable template state, and intentional transitions to user Python rather than generated implementation details.
- **In scope:** The preserved shared logical-template stepping feature, existing Jinja/Django integrations and mappings, both monitoring and settrace consumers, regression coverage, and the narrowly approved monitoring eager-return-repr prerequisite; current lifecycle work is source PR Watcher review/CI repair and monitoring for published PR 217 under the original task.
- **Non-goals:** Universal template engines, a general-purpose source map, importing pydevd, adapter-only relabeling, smart step-in targets, backend rewrites, unrelated logging cleanup, new implementation/discovery/research, plan archival, merge/auto-merge, release, bulk/other issue work, or public debugpy output.

## Constraints & policies

- Reuse shared stepping ownership and existing framework bindings/synthetic-frame infrastructure; keep backend dispatches thin and behaviorally aligned.
- Preserve ordinary physical Python stepping, integration-disabled behavior, existing template breakpoints, filtering, and normal stop/resume invalidation.
- Use the target's native regression harness. Keep failing characterization distinct from feature acceptance; retain real failing and passing evidence.
- Runtime investigation is already supplied. Further runtime inspection is warranted only for a remaining causal question that focused tests cannot settle; verify resulting behavior without investigative instrumentation.
- All manual edits use `apply_patch` with absolute paths inside the worktree.
- Plan changes remain editorial: do not alter implementation or tests, reconstruct the closed owner, or treat historical `fix-loop/state.json` as current readiness or a live owner. The original task entrusts the current source watcher with relevant commits/push, review/CI repair, and monitoring.
- Preserve retained recovery/native-complete-before-controller-correction reports and the publication-checkpoint candidate tree. The later review-requested plan correction records completed lifecycle state without relabeling historical failed evidence or claiming a second native replay for the documentation-only commit.
- Do not add target version/lock changes for the pack-only version rule.
- Preserve the completed schema-1 validation contract mapping every acceptance criterion to real executable argv and including configured nonmodifying Ruff. The final native requests used inline JSON or files inside disjoint artifact root `A`, short fresh output directories, null timeouts, and serial monitoring then settrace execution. Historical 1200-second owner timeouts and unexecuted handoff requests are not final passing evidence.
- Preserve the publication-checkpoint result from current source `readiness.validate_candidate` / `evidence_is_current` with the exact target-bound `execution_context`: status `verified` and `evidence_is_current: true`. Never manually set or broaden that result. Source pack `C:\dd\pyrx4\python-eng\debugpy` at 0.2.32 remains unchanged.
- Guarded publication completed as PR 217 from exact `fix197` to intended `main`, with candidate/request/tree guards and required Copilot App co-author preserved. Keep private debugpy2 source/evidence out of public debugpy output.
- Actual published worktree/PR/interpreter/artifacts and original review/CI-repair scope were handed to ONE full source PR Watcher. The watcher owns current review/CI repair and monitoring; its startup does not prove post-parent-idle durability. Monitor success is only `MERGED`; approval plus green CI means ready for human merge. Never merge, enable auto-merge, release, touch historical PR206/207/208/211 owners, or stop the monitor on completion of this task. Keep the plan active and unarchived.
- Local review must use the source review owner with `base_ref: origin/main`, `include_uncommitted: true`, and `include_untracked: true`; baseline selection is through the shared immutable merge-base owner only.
- No target `.github/plans/README.md` was present when materializing. The pack fallback README was read; it supplies general plan conventions, not an enumerated canonical required-work-item list. No additional missing-item list has been inferred.

## Acceptance Contract

1. **Observable change:** Supported template stepping stays at useful source-level locations with fresh inspectable template frames, except for intentional transitions into ordinary user Python.
2. **Success criteria:**
   - [x] **AC1 — Jinja next:** The issue's four-line template, stopped at line 1, advances with `next` to a meaningful executable template location rather than generated `root:13`.
   - [x] **AC2 — Source validity:** Every reported template step location belongs to the displayed template source and an actual executable template anchor.
   - [x] **AC3 — Fresh state:** Template step stops reconstruct a fresh synthetic frame and expose current template variables through scopes/variables.
   - [x] **AC4 — Boundary policy:** Document and exercise step-over, step-in, and step-out across template/Python boundaries. Over skips deeper calls; in permits executable child templates and real user Python; out leaves the logical invocation, not a generator yield or transient Django hook.
   - [x] **AC5 — Execution occurrences:** Repeated generated pseudo-events do not cause duplicate stops, while real loop revisits and distinct nested invocations remain observable. Cover loops and supported includes/inheritance.
   - [x] **AC6 — Independent Django:** The independently reproduced Django node sequence receives its own regression coverage and clean source-level stepping journey.
   - [x] **AC7 — Backend parity:** Real DAP acceptance exercises both monitoring and settrace for both frameworks; a result on one backend is not evidence for the other.
3. **Regression guard:**
   - [x] **AC8 — Existing behavior:** Ordinary Python stepping, integration-disabled behavior, and existing template breakpoints remain unchanged.
   - [x] **AC9 — Reference lifetime:** Frame/variable references follow normal stop/resume lifetimes; stale synthetic frames are not retained to simulate success.
4. **Scope boundary:** Existing Jinja/Django source-level stepping only, plus the explicitly approved narrow eager-repr prerequisite needed for clean Django monitoring acceptance. No unrelated cleanup or publication.

## Strategy

The following phases materialize the approved handoff; named source locations below are evidence anchors, not unverified instructions about exact edit sites.

1. **Acceptance regressions before source behavior edits.** Convert or supplement the existing characterization with executable assertions for the acceptance contract, preserving baseline evidence and distinguishing expected failures from successful feature behavior.
2. **Coherent shared/framework implementation.** Capture logical origin before resume invalidates synthetic state; qualify exact executable template candidates before consuming a step; reconstruct fresh synthetic state at new stops. Apply the approved in/over/out and occurrence-deduplication policies through both framework integrations and both backend consumers.
3. **Bounded prerequisite.** Address the observed eager return-value representation failure only as necessary to enable clean monitoring acceptance; keep it separate from the template-feature causal explanation.
4. **Direct acceptance and regression proof.** Run real DAP acceptance for Jinja/Django and both engines, relevant existing Python/template tests, and configured ruff checks. Preserve commands, results, environment identity, artifacts, and any remaining limits.
5. **Source review and parent handoff.** Use the approved source review owner and shared merge-base baseline. Record disposition and evidence in a bounded plan update; active commit/lifecycle ownership is now the entrusted native host described in Context and Constraints, not the stopped parent/controller. Do not archive this plan.

### Approved logical stepping policy

- Capture the template execution origin before ordinary resume cleanup removes synthetic frames; preserve cleanup and invalidation.
- Map candidates through exact executable bindings before completing/removing the pending step. A nearest-previous-line cosmetic mapping is not the approved solution.
- **Over:** Advance within the same logical invocation, skipping deeper template/Python calls unless a real breakpoint intervenes; on completion, reach the parent template's next executable location or ordinary user Python.
- **In:** Allow entered executable child templates/blocks/macros/includes and legitimate user Python under existing filtering; otherwise advance within the current template. Do not stop merely in framework plumbing.
- **Out:** Leave the current logical template invocation, preserving ancestry across generator yield/resume and nested execution; do not confuse a Django hook return with template completion.
- Deduplicate pseudo-events belonging to one execution occurrence without globally excluding a line that a real loop or distinct invocation revisits.
- Reuse existing materialization without faking breakpoint hits or hit counts. Keep framework observation/reentrancy guards and normal reference lifetime behavior.

## Work items

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W1 | Issue scope and acceptance contract | Recorded | Parent / planner | Approved issue and handoff are represented without added strategy. |
| W2 | Executed baseline and insertion evidence | Complete per supplied evidence | Investigation owner | Four real DAP characterization cells and causal observations retained; failures and limits explicit. |
| W3 | Feature gate and adversarial challenge | Complete per handoff | Parent / gate / adversary | `RCA_GATE: PASS (feature)` and `RCA_ADVERSARY: SURVIVED`; fidelity correction retained. |
| W4 | Acceptance regressions | Complete per executed evidence | Implementer | Pre-product `197redm` / `197reds` retained genuine failures; acceptance and subsequent review regressions cover AC1–AC9. |
| W5 | Shared logical-template stepping and framework/backend wiring | Complete per executed evidence | Implementer | Shared logical policy, exact qualification, stable Django invocation, fresh frames, both consumers, and documented boundaries pass the selected journeys. |
| W6 | Narrow monitoring eager-repr prerequisite | Complete per executed evidence | Implementer | Eager return repr removed without changing captured return values; hostile-repr regression and clean Django monitoring acceptance pass. |
| W7 | Real DAP acceptance and relevant native regressions | Complete per executed evidence | Implementer / native validation owner | Final identical combined selection: 298 passed on each engine, zero failure/error/skip; integrity and owned cleanup verified. Scope limits below remain explicit. |
| W8 | Configured Ruff, validation contract, and current fenced native replay | Complete — publication-checkpoint replay/readiness verified | Entrusted native host / native validation owner | Final monitoring and settrace runs each passed the unchanged 298-test selection, configured nonmodifying Ruff passed, and current source readiness returned `verified` with `evidence_is_current: true` for publication checkpoint `9775d43352144f0d6bd6e6e8ef63ada583340961`. The later plan-only feedback correction does not relabel or rerun that evidence; historical failed full replay and two-case recovery proof remain retained separately. |
| W9 | Source-owner review | Complete — findings assessed and repaired | Source review owner / parent / implementer | Source Copilot review recovered via `adversarial_review`; all findings dispositioned and repairs revalidated. No second source review claimed. |
| W10 | Guarded native-host publication and source PR Watcher handoff | Complete — PR 217 published and handed off | Entrusted native host → ONE full source PR Watcher | Exact `fix197` was published to intended `main` as PR 217, with publication checkpoint `9775d43352144f0d6bd6e6e8ef63ada583340961`, and the actual published identities/scope were handed to the source watcher. Monitoring remains active without claiming parent-idle durability or monitor completion. Plan stays active and unarchived; no merge/auto-merge/release. |

## Investigation log

### 2026-11-05 — Supplied baseline and approved handoff

- Read the complete source issue `.generated/fix-loop/issue197.md` and verbatim `.generated/fix-loop/RCA_EVIDENCE_REPORT.txt` for materialization. The planner did not execute tests, inspect product code, operate Git, or independently re-verify the reported runtime facts.
- **Pinned evidence source:** HEAD `95a13979bcb4b140df5325acb7b69bab6aa33fb1`; unchanged product snapshot SHA256 `9cf35f8500dcb3ade7fea755a6e4e00696eaaea16adf52c2a484248ec6080af3` across the retained investigation runs.
- **Executed environment reported:** Windows AMD64, CPython 3.13.12, Jinja2 3.1.6, Django 6.1.2. The report retains original and isolated interpreter paths and native environment receipt/hash.
- **Native evidence index:** `.generated/fix-loop/native197/index.json`; complete exact argv, environment, receipts and results are in that index and each retained `tests.json`, not newly invented here.
- **Reported tool chain:** `debugpy_requirements`, `debugpy_test_environment`, and `debugpy_native_tests`. Final characterization runs `197m4` (monitoring) and `197s2` (settrace) each passed two characterization cases, with result-integrity and cleanup verified. The native-call timeout was 300 seconds; that historical value is not the controller validation manifest's required null timeout.
- **Executed selectors:** `tests/debugpy/test_template_step_baseline197.py::test_template_next_baseline[jinja]` and `tests/debugpy/test_template_step_baseline197.py::test_template_next_baseline[django]`, on each engine. This file is currently characterization only, not a product edit or acceptance test.
- **Jinja, both engines:** Verified template line-1 breakpoint and synthetic frame; after `next`, generated `root:13` is displayed under the same four-line template source, with template locals lost/replaced by generated locals. The debuggee exits zero; this does not establish feature correctness.
- **Django settrace:** Independent four-node template reproduces loss of synthetic context; `next` skips remaining template nodes and reaches user Python after render.
- **Django monitoring:** Synthetic context is lost and the debuggee exits 1 with an eager-return-repr traceback involving an incompletely initialized `WindowsPath`. The report does not claim clean parity with settrace or successful feature acceptance.
- Raw wire logs, decoded stack/scopes/variables, exact programs/templates, terminal output, and evaluated server owner state are retained in `.generated/fix-loop/baseline197/` and the indexed native artifacts.
- **Observed insertion seam:** Shared stepping tracks physical origin/completion; Jinja synthetic materialization is breakpoint-only in both consumers; Django's node hook returns early without a breakpoint. Existing breakpoint mappings/materialization were actually executed and provide the approved analogy. Ordinary physical `StepOver` and resume invalidation are not themselves defects to remove.
- **Evidence anchors, to verify while implementing:** Shared `step_manager.py` and `stepping.py`; framework Jinja/Django integration; monitoring `tracer.py` and `settrace_engine.py`. Exact edit locations remain the implementer's responsibility.
- **Gate per handoff:** `RCA_GATE: PASS (feature)`; journey, insertion, analogous implementation, consumer, characterization, and bounded-scope hard checks passed.
- **Challenge per handoff:** `RCA_ADVERSARY_ACTION: run` because the initial challenge was missing; `RCA_ADVERSARY: SURVIVED`. Fresh native `197adv1` / `197adv2` runs covered four characterization cases and independently rejected an adapter-only rendering explanation.
- **Fidelity correction:** The report's LF assertion is superseded by the handoff: actual baseline files use CRLF. Executed Jinja compilation comparison found identical generated code and `debug_info` for LF and CRLF.
- **Limits:** These are native DAP journeys and read-only server-state evaluations, not editor acceptance or an outer debugger stepping through callbacks. No feature acceptance, local review, complete Python/platform matrix, or upstream comparison has been completed.

### 2026-11-05 — Implementation, post-review repair, and controller-ready checkpoint

- **Authority / attribution:** Bounded parent update and the supplied `.generated/fix-loop/IMPLEMENTATION_REPORT.md` and `.generated/fix-loop/POST_REVIEW_REPAIR_REPORT.md`, both read for this update. The planner records reported execution, not independent test, source, Git, or schema verification. The historical baseline above is unchanged.
- **Artifact root `A`:** `C:\Users\hechang\.copilot\session-state\ac9ef438-47d1-434a-89ba-07d2c55251f1\files\debugpy-workflow-pilot-197\fb2ab7eff8e44796774cac13d57e4469c32c42c5e016b3d4b86f02e53df38d8f`.
- **Retained native preparation:** `A\issue197-investigation-environment\environment.json`, SHA256 `aa4a701f556703ac5cc156488b4fc3fb02ac5d92492a20311a334aeda4178e45`; original revision `95a13979bcb4b140df5325acb7b69bab6aa33fb1`. Native execution used `debugpy_native_tests`, not a direct pytest-owner substitute.
- **Delivered implementation:** Shared `TemplateLocation` / `TemplateStep` owns logical origin, candidates, completion, exact mapping, return-versus-yield and occurrence/backedge behavior. Both engine consumers and framework integrations freshly materialize synthetic frames; Django uses stable `NodeList` invocation identity. Ordinary physical Python stepping and normal resume invalidation remain intact. `docs/onboarding.md` documents the boundary/lifetime policy.
- **Bounded runtime repairs:** Removed eager return repr without changing captured return values; delivered the proved settrace live-invocation tracing seam needed to observe final return. Runtime evidence in the implementation report also distinguishes generated Jinja lexer plumbing from user Python and explains/removes throwaway intermediate-frame allocation. These are resolved reported causal questions, not new planner hypotheses.
- **Regression artifacts:** Permanent template DAP/policy regressions replace the transient untracked characterization test; original characterization evidence remains retained. Exact source/test/doc inventory and earlier intermediate failures are in the implementation report.

#### Executed red/green progression

| Output under `A` | Actual outcome | Evidence |
| --- | --- | --- |
| `197redm` / `197reds` | Before product edits: 3 monitoring failures / 2 settrace failures | Original acceptance red receipts and hashes retained in implementation report. |
| `197g7m` / `197g7s` | Initial feature green: 30 passed each, no skips | Feature DAP and focused policy tests; not the final repaired snapshot. |
| `197regunit2` | 239 related unit tests passed, no skips | Existing completion/framework/observation/lifetime tests. |
| `197regm` / `197regs` | 11 existing DAP regressions passed each, no skips | Existing Python stepping and template breakpoints/logpoints. |
| `197review-comment-red-monitoring` | 1 failed: comment line 2 instead of executable line 6 | SHA256 `f70bee55093348d704f53f0485d68bb14d0633e47a5a89e5dee00f983e22f653`. |
| `197review-comment-red-settrace` | 4 failed, 4 passed: comments, complete-negative candidate, undeclared property | SHA256 `cf254c072340f0f7f4cb3a5ef6131099b7f7e34e42250178e77448ede6deb4a7`. |
| `197review-green-combined-monitoring` | 297 passed, 1 failed: new fake-frame fixture lacked `f_lasti` | Retained, not overwritten; corrected only the test fixture. |
| `197review-green-combined-monitoring-2` | **298 passed; zero failure/error/skip** | `tests.json` SHA256 `da2c3ba9f8c8477980a28c6456fedb81c7551f04741c779f79c76c402b737da2`. |
| `197review-green-combined-settrace` | **298 passed; zero failure/error/skip** | `tests.json` SHA256 `71a4f015b7b10019cf1039a1ed6f12ca42c129ca04c9b8593d6b8407589addd7`. |

- **Final source identity:** Both final receipts report product snapshot SHA256 `736c8b79b110e0c2e47e24513498911ddbd2940c8378279657f5757ebee896f0` and tests snapshot SHA256 `71f29b956aec36953b2c6ef8337673059b8e41ce12a6946c8db32c255b0ebadb`. No product/test edits since final pass, including during parent manifest correction.
- **Final execution scope:** Windows AMD64, CPython 3.13.12, Jinja 3.1.6, Django 6.1.2; result integrity and creation-owned cleanup verified. Each final run used owner timeout 1200 seconds and the same combined selection below. Exact actor argv, identity, backend environment, logs, stdout/stderr and JUnit remain in the receipts. Existing `pytest_timeout` assertion-rewrite warning is retained; it is not a failure/error/skip.

```text
tests/debugpy/test_template_step.py
tests/tests/test_template_stepping.py
tests/tests/test_step_completion.py
tests/tests/test_jinja_templates.py
tests/tests/test_django_templates.py
tests/tests/test_template_observation.py
tests/tests/test_step_target_lifetime.py
tests/debugpy/test_step.py::test_step_over_nested_comprehension
tests/debugpy/test_step.py::test_step_in_with_target
tests/debugpy/test_jinja.py::test_loop_hit_conditions_and_logpoint_locations
tests/debugpy/test_jinja.py::test_block_delegation_hits_once_per_invocation
tests/debugpy/test_django.py::test_django_template_executable_lines
```

#### Acceptance evidence mapping — final combined runs on both engines

| Contract | Executed coverage / observation |
| --- | --- |
| AC1 | Exact reported four-line Jinja `test_next_and_lifetimes[jinja]`: next reaches lines 2/3/4, value 40 then 42, clean zero exit. |
| AC2 / AC3 | `template_stop` checks exact source/line, valid bounds, synthetic frames/scopes/current variables; repaired Django comment and candidate controls additionally reject non-executable anchors. |
| AC4 | Includes, user-Python boundaries, inheritance, macros, and final step-out exercise documented in/over/out behavior. |
| AC5 | Loops, same-line loops, repeated includes, inheritance/macros, invocation-identity/backedge controls, and same-line comment regression distinguish real occurrences from pseudo-events. |
| AC6 | Independent Django parameters and node journeys, not inference from Jinja. |
| AC7 | Separate full monitoring and settrace native runs; fixtures assert live engine at DAP pause and registered hook at readiness. |
| AC8 | Disabled integration, breakpoint interruption in skipped include, hostile return repr, existing Python stepping, template breakpoints/logpoints. |
| AC9 | Fresh frame/reference IDs and current variables after next; old frame/scopes/variable handles rejected; ordinary teardown and invalidation preserved. |

#### Source review and dispositions

- **Owner recovery:** `debugpy_code_review` on exact local inputs (`origin/main`, `include_uncommitted: true`, `include_committed: true`, `include_untracked: true`) failed with generic `Tool execution error`. Parent recovered through `adversarial_review`, the same source Copilot engine, with exact worktree cwd and the same flags/base. Shared `git_diff` resolved immutable merge-base `95a13979bcb4b140df5325acb7b69bab6aa33fb1`.
- **Actual review:** 13 files; sound architecture and no confirmed blocker at review time. An unverified Django comment-anchor eligibility warning and undeclared synthetic-metadata information were assessed rather than counted as unresolved blockers.
- **Comment warning — confirmed and repaired:** Real DAP red on both backends showed comment-only line 2 versus 6 and same-line duplicate line 1 versus 3. Producer now rejects `CommentNode` events and authoritative complete-negative executable misses before step completion, while preserving missing/partial observations and runtime custom-node proofs. Candidate-control tests and final 298-per-engine runs pass.
- **Metadata information — accepted and repaired:** `SyntheticStackFrame` declares optional keyword-only `template_location` with a backwards-compatible default and typed read-only property; type import is under `TYPE_CHECKING`. Both producers and the consumer use the declared contract; tests cover absent and supplied metadata.
- **Parent-discovered Python 3.9 assumption — repaired:** Expected engine is inferred from actual debuggee monitoring capability and raw environment, with production-compatible `strip() == "1"` parsing. Ten selector controls cover capabilities/settings. Provisioned CPython 3.9.13 actually imported this checkout with no monitoring and default `SettraceEngine`; the stdlib-extracted exact selector helper also returned `SettraceEngine` for all five settings. This is not full Python 3.9 DAP acceptance.
- **Disposition boundary:** No unresolved actionable review finding remains per parent. No second source review, nor a fresh gate/adversary verdict on the repaired diff, is claimed. Changed behavior was revalidated by both final 298-test runs. Original feature gate PASS, initial adversary SURVIVED, and CRLF fidelity correction remain retained.

#### Configured checks and corrected validation-manifest handoff

- **Executed final Ruff:** From this worktree, `C:\Users\hechang\.local\bin\uv.exe tool run --isolated --from ruff==0.14.4 ruff check --no-cache .` passed after final changes (exit 0; repair report PowerShell receipt 107). Nonmodifying check only. No configured typecheck CI gate applies.
- **Parent correction, authoritative over earlier report:** `.generated/fix-loop/validation.json` now uses exact user schema: `schema_version: 1`, `issue_url`, `requirements[{description,source,checks}]`, and checks with `{name,argv,cwd,timeout_seconds}`. Checks have cwd `"."` and outer `timeout_seconds: null`; requirements explicitly cover AC1–AC9 and configured Ruff.
- Native-owner replay argv references `validate197-monitoring.json` and `validate197-settrace.json`, expanded to the **same combined 298-test selector set** above. Owner timeout is 1200 seconds. Fresh `197handoff-*` output requests have **not** been executed and are not passed evidence; any replay must retain fresh, non-overwriting outputs.
- The implementation report's prior manifest-correctness assertion and historical 600-second handoff description are superseded by this supplied parent correction. No product/test edits were made by the schema correction.
- **Lifecycle:** Pipeline owns worktree/branch and closeout. No manual commit/push/PR/sync/archive; original permissions permit commits, but parent leaves validated HEAD unchanged for receipt replay and pipeline candidate commit. No competing workflow, new release/version/lock work, or publication claim. Final handoff awaits controller rerun/publication, not another implementation step.

### 2026-11-05 — Entrusted independent native-host continuation checkpoint

- **Authority / attribution:** This bounded caller-supplied update records the original user's already entrusted implementation, relevant commits/push, PR creation, review/CI repair, and monitoring for https://github.com/microsoft/debugpy2/issues/197. The current continuation is explicitly native-host PR preparation/publication and source PR Watcher handoff, not preparation-only, cold pipeline publication, or reconstruction of the closed owner. The planner records supplied observations; it did not independently run tests, inspect Git/GitHub, or publish. Earlier feature strategy, acceptance contract, executed investigation/review evidence, and ownership decisions remain historical records.
- **Bound roots / versions:** The actual target is the Context worktree and native artifacts remain `A` above; inherit that binding without retargeting. Source pack is `C:\dd\pyrx4\python-eng\debugpy`. Caller reports app-installed MCP/skills 0.2.31, explicitly read current source skills, and requires source 0.2.32 to remain unchanged.
- **Stopped unsupported owner:** Per the original user's retained Main evidence, unsupported raw CLI IssuePipeline was host-forcibly closed. At `2026-11-05T10:57:11.1089042Z`, all 7 captured original process identities were absent and all 14 candidate files byte-identical. This was not graceful SDK/source cancellation. Retained recovery/native-complete-before-controller-correction reports and candidate tree must remain unchanged; historical `fix-loop/state.json` is neither current readiness nor a live owner.
- **Failed fence handoff, not framework failure:** The failed validation request used `--arguments-file` in target `.generated/fix-loop`, outside disjoint `A`; failure occurred before pytest, not at a framework assertion. Request SHA256 `2d2f09b72aaa67ee6210c4473b6a17a4de251a3f53bd681868b816afc2b85c00` and tree `97c271241cc970922d442f3492a603f34d3d3ebc` are failed, not verified evidence.
- **Caller-observed remote eligibility:** Branch `fix197` and HEAD `95a13979bcb4b140df5325acb7b69bab6aa33fb1`; origin `https://github.com/microsoft/debugpy2.git`; live remote `main` equals the same SHA. The repository is private; authenticated `heejaechang` has admin/maintain/push rights; issue 197 remains open. Query of all PRs with head `microsoft:fix197` returned none, and live origin `refs/heads/fix197` is absent. No publication has occurred in this continuation. These observations must be refreshed before remote writes.
- **Retained execution, not current replay:** Caller read implementation/post-review reports and final native receipts. Prior final 298 passed on each backend and the three repaired findings remain retained, not independently replayed. Caller independently hashed `A\issue197-investigation-environment\environment.json` to `aa4a701f556703ac5cc156488b4fc3fb02ac5d92492a20311a334aeda4178e45`. Selected target interpreter `C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe` is reported as 3.13.12; UV is `C:\Users\hechang\.local\bin\uv.exe`.
- **Exact current replay constraints:** Native host corrects only the ignored validation carrier/request, preserving the same 12-selector combined selection recorded above, revision `95a13979bcb4b140df5325acb7b69bab6aa33fb1`, preparation, and dependencies. Use inline JSON or artifacts-inside-`A` files; allocate a new output directory on every execution; use null timeouts; run monitoring and then settrace serially, plus configured nonmodifying Ruff. Use current source `readiness.validate_candidate` / `evidence_is_current` and exact target-bound `execution_context`; status must actually be `verified`, not manually set/passed. Complete plan edits before final validation so the candidate tree is not made stale by later plan edits.
- **Guarded publication after verification:** Caller found no local target PR template among tracked files or filename search; use actual source fallback headings without claiming a target template. Preserve candidate/request/tree guards and required Copilot App co-author, inspect remote effects again before writes, and publish exact `fix197` to intended `main` without duplicate PR. No public debugpy output is authorized.
- **Source monitor handoff:** Pass the actual published worktree/head/PR/interpreter/artifacts and original review/CI-repair scope to ONE full source `run.py monitor-pr` process through supported PowerShell async with `detach: true`. Retain source shell/PID/birth/parent/command/start/readmodel/HTTP-listener receipt. Startup is not post-parent-idle durability; monitor success is only `MERGED`, while approval plus green CI means ready for human merge.
- **Remaining lifecycle boundaries:** Never merge, enable auto-merge, release, touch historical PR206/207/208/211 owners, or stop the monitor on completion of this task. No current validation/publication completion or parent-idle durability is claimed. This is the existing active, unarchived plan; no new plan, discovery, research, archival, or implementation is authorized by this update.

### 2026-11-05 — Failed full native replay, Windows cwd recovery, and passing bounded proof

- **Authority / attribution:** This single bounded checkpoint records caller-supplied native-host observations, not tests, artifact verification, Git operations, or publication performed by the planner. Preserve prior source/feature/review evidence and strategy. The actual target remains the Context worktree and native artifacts remain `A`; inherit that binding without retargeting. Caller reports source pack `C:\dd\pyrx4\python-eng\debugpy` unchanged at 0.2.32.
- **Readiness driver recovery before pytest:** The first source readiness driver used an existing project environment lacking `requests` and failed before pytest. Retain `A\issue197-native-publication\readiness-driver-attempt-1.txt`. The native host recovered with the already-existing PEP 723 automation interpreter from the native binding, without dependency installation or source changes.
- **Actual corrected-fence full monitoring replay — failed:** Current source `debugpy_native_tests` ran all 298 cases using inline JSON and timeout null: **264 passed, 34 failed, zero errors/skips**. All 34 DAP launch cases failed before template stepping with `Timed out waiting for launcher to connect`. Native result integrity and cleanup were true; this is not passing acceptance. Readiness correctly stopped at this first required failure, so settrace and configured Ruff were not reached.
- **Retained failed identities:** Native artifact `A\197native-handoff-monitoring-79e1d8a416a2441397ff226fd363b88b\tests.json` remains intact. Exact failed readiness is `A\issue197-native-publication\readiness-attempt2-long-output-failed.json`; failed request `validation-request-attempt2-long-output.json` has SHA256 `beac4c33daa77f2e4a0eb1f1f7bb59cccddbff1c0d640e81e49802e4539a2078`. Failed candidate tree was `5d18ae6fea93d0b916fefc96e2565f4f7822a960`; original HEAD remains `95a13979bcb4b140df5325acb7b69bab6aa33fb1`. Neither is currently verified.
- **Concrete Windows cwd recovery:** The actual first-case adapter log shows `runInTerminal` returned WinError 267, directory name invalid. A direct uninstrumented subprocess probe reproduced WinError 267 with the existing 280-character native test cwd; the same selected target interpreter launched successfully from a 202-character cwd under `A`. Evidence: `A\issue197-native-publication\windows-cwd-boundary-probe.json`. This is validation-carrier/environment recovery, not a feature RCA restart.
- **Bounded carrier-only correction:** Only ignored carrier output allocation was shortened to `197{backend-initial}{8 UUID hex characters}`, still a new directory for every execution inside `A`. No fence, native assertion timeout, product/test file, prepared environment, dependency, selector set, or target revision was weakened or changed. The request SHA-pins its carrier, and the carrier verifies the exact original selection-file hashes.
- **Actual short-output monitoring proof — passed, not complete replay:** `A\197peed0551b\tests.json` records both `test_next_and_lifetimes[jinja]` and `[django]` passed: **2 passed, zero failures/errors/skips**, with native execution, result integrity, and cleanup true. `tests.json` SHA256 is `1b1fa6aa4fd68e451307e61116ac8d197d6920fde5642c9590992cc6fdd5dc8f`. This proves recovered real DAP launch/journeys, not the full current 298-case selection per backend.
- **Host display failure distinguished from native result:** The proof host command exited 1 only because its own display assertion looked for `junit` at top level; the current source CLI intentionally projects JUnit under `results.junit`. The caller independently read the full retained native artifact and confirmed the two passes. Carrier result reading was corrected to `results.junit`, with no source API changes. The native proof was not rerun or relabeled.
- **Pending gates / unchanged lifecycle:** Complete fresh serial monitoring/settrace replay, configured nonmodifying Ruff, and source readiness validation are planned after this plan edit so the final candidate tree includes this checkpoint; they have not been completed here. Status must actually be `verified` and `evidence_is_current` true before commit/push/PR. W8 remains pending that complete proof; W10 remains pending guarded publication and ONE source PR Watcher handoff. No publication or monitor has happened. Original full entrusted repair/monitor scope, exact branch `fix197` / base `main`, human-only merge, no other-owner work, and the active unarchived plan remain unchanged.

## Decisions

| Date | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-05 | Proceed with bounded feature implementation after the executed baseline, gate, and adversarial challenge. | Approved parent handoff; no prior external technical approval claimed. |
| 2026-11-05 | Own template stepping in shared logical policy, with existing framework mapping/materialization and both backend consumers. | Supplied evidence identifies a server-side producer gap, not an adapter-only rendering problem. |
| 2026-11-05 | Capture origin before resume and reconstruct synthetic frames at new stops; preserve invalidation. | Normal reference lifetime is part of the acceptance contract, not a workaround to remove. |
| 2026-11-05 | Use exact executable anchors, logical invocation boundaries, and occurrence-sensitive deduplication. | Avoid generated-only stops, false generator/hook completion, and suppression of real loop revisits. |
| 2026-11-05 | Permit a narrow eager-repr prerequisite for Django monitoring. | Actual traceback establishes a separate blocker; authority does not extend to unrelated cleanup. |
| 2026-11-05 | Write acceptance regressions first, then implement and validate. | Characterization passes establish the baseline failure, not the requested feature. |
| 2026-11-05 | Keep controller lifecycle and publication outside this handoff; leave plan active. | Explicit fix-loop ownership and no-push/no-PR/no-archive boundary. |
| 2026-11-05 | Close AC1–AC9 and W4–W9 against final supplied executed evidence; mark W10 ready for controller handoff. | Both final combined runs pass 298 tests with no failure/error/skip; configured Ruff passes; review findings repaired and revalidated. |
| 2026-11-05 | Retain review-owner recovery and distinguish repair validation from a second source review. | Initial tool failure is visible; recovered source review and each disposition are recorded; no unexecuted re-review is claimed. |
| 2026-11-05 | Treat parent schema correction as the current validation-manifest state, superseding the implementation report assertion. | Exact schema and combined-selector replay requests are supplied by parent; requested fresh outputs are not executed proof. |
| 2026-11-05 | Preserve validated HEAD and leave candidate commit, replay, and publication to the existing pipeline. | Parent/controller ownership; no manual lifecycle operation or plan archival authorized in this checkpoint. |
| 2026-11-05 | Supersede historical controller-only replay/publication ownership for this explicitly entrusted independent native-host continuation: W8 pending current fenced replay; W10 pending verified replay, guarded publication, and ONE source PR Watcher handoff. Keep this plan active and unarchived. | Original task scope and caller-supplied continuation checkpoint: unsupported raw CLI owner was host-forcibly closed; failed out-of-`A` argument-file handoff never reached pytest; caller observed eligible private remote with no `fix197` branch/PR. Exact same selectors/revision/preparation, reused dependencies, inside-`A`/inline requests, fresh outputs, null timeouts, serial monitoring→settrace, configured nonmodifying Ruff, and actual source readiness verification govern replay. Historical evidence/decisions remain; startup does not prove parent-idle monitor durability. |
| 2026-11-06 | Mark W8 and the publication/handoff portion of W10 complete at published PR 217 head `9775d43352144f0d6bd6e6e8ef63ada583340961`; leave watcher monitoring and human merge outstanding. | The published PR records the final 298-per-backend replay, configured Ruff pass, and current verified readiness; the live PR state confirms publication and active source-watcher ownership. Historical failures remain preserved in their dated checkpoints. |

## Risks / unknowns

- Logical invocation, exact anchors, yield/final-return behavior, occurrence handling, fresh-state/lifetime behavior, and the narrow repr prerequisite are implemented and covered within the declared final selection; historical baseline failures are not current unresolved acceptance gaps.
- Fresh complete serial native replay/readiness is complete for publication checkpoint `9775d43352144f0d6bd6e6e8ef63ada583340961`: monitoring and settrace each passed 298 tests, configured Ruff passed, and exact target-bound source readiness returned `verified` with `evidence_is_current` true. The later plan-only feedback correction is not described as a second native replay. Historical failed artifacts remain retained: the failed out-of-`A` handoff, corrected-fence monitoring result of 264 passed / 34 pre-stepping launch failures, and recovered two-case monitoring proof are recovery evidence, not the final passing result.
- Full acceptance is limited to Windows AMD64 / CPython 3.13.12 / Jinja 3.1.6 / Django 6.1.2. The real Python 3.9.13 selector/source-import probe is not a full 3.9 Django/DAP run.
- Native DAP is not editor acceptance. No complete Python/platform matrix, reference comparison, universal tracing-callback coverage, release readiness, or production publication is claimed; publication is limited to PR 217.
- Generic native-owner `backend_execution_verified` remains false; explicit fixture engine/hook assertions are separate, bounded observations.
- No second source review or fresh final-diff RCA gate/adversary verdict was executed; original verdicts and subsequent repair evidence are distinguished.
- Native-host guarded commit/publication and source PR Watcher handoff completed for PR 217, with publication checkpoint `9775d43352144f0d6bd6e6e8ef63ada583340961`. Historical `fix-loop/state.json` and the stopped owner remain noncurrent and are not used as readiness evidence.
- The active watcher handoff does not establish post-parent-idle durability or monitor success. Approval plus green CI is ready for human merge; only `MERGED` is monitor success. Leave the authorized monitor running, do not touch historical PR206/207/208/211 owners, and keep the plan active and unarchived; no merge/auto-merge/release or public debugpy output.

## Learnings

- Retain the distinction between synthetic display frames and the real suspended owner when diagnosing template stepping.
- Passing characterization may deliberately preserve an abnormal debuggee exit; always state that separately from feature acceptance.
- Evidence fidelity corrections must supersede earlier claims without discarding the original report.
- Capture useful implementation, validation, and review learnings in later bounded updates; no speculative documentation changes are authorized here.
- Qualify Django executable candidates before logical step completion: comment nodes and complete-negative observations differ from absent/partial evidence and runtime custom-node confirmation.
- Test backend expectations must use actual debuggee capability/environment, not host assumptions; a no-monitoring selector probe is useful but does not replace DAP acceptance.
- Keep executed receipts, source-review dispositions, and corrected-manifest replay requests distinct. Repairing a manifest does not retroactively execute it.

## Next steps

1. **ONE full source PR Watcher — active review/CI monitoring:** Continue monitoring the current published head of PR 217; address attributable review feedback or CI failures within the original scope and preserve actual remote effects. Do not stop the monitor on task completion, interfere with historical owners, merge, enable auto-merge, release, or claim post-parent-idle durability.
2. **Human maintainer — merge decision:** After required review and CI state is acceptable, perform any separately authorized human merge. Approval plus green CI is readiness for that decision, not monitor success; only `MERGED` completes monitoring.
3. **Entrusted native host / planner — subsequent bounded checkpoint:** Record actual monitor or merge observations only when supplied. Exit: truthful, resumable current state; historical replay failures and final passing evidence preserved, and this same plan active and unarchived until lifecycle completion.
