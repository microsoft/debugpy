# Issue #224: Preserve configured stdlib aliases in lexical classification

## Context

- **Source issue:** [microsoft/debugpy2#224](https://github.com/microsoft/debugpy2/issues/224).
- **Kind:** Bugfix.
- **Goal / user impact:** Recognize configured and canonical stdlib spellings carried by real filenames without falsely excluding sibling directories with the same textual prefix. The unchanged SettraceEngine stdlib-exclusion / normal-line-fast-path test must succeed for `os.__file__`.
- **Original entrusted request:** "Handle this issue end to end in debugpy2. Investigate, implement, add tests, and validate. Commit and push, open a PR, and monitor and address CI failures and review feedback until it is ready to merge. Do not merge."
- **Authority:** Human end-to-end request and bounded caller-supplied checkpoints.
- **Latest checkpoint:** 2026-11-11. Trusted native host completed same-plan archival; all prior final validation/review outcomes remain unchanged. Results below are caller-supplied, not rerun by the planner.
- **Target worktree:** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-224-stdlib-exclusion-unit-test-fails-for-os-ce8488`.
- **Private artifact root:** `C:\Users\hechang\.copilot\session-state\3beeeabe-d061-4701-99c9-a35fc9fd2ff2\files`. Evidence paths below are relative to this root unless stated otherwise.
- **Branch:** `heejaechang-stdlib-exclusion-paths`.
- **Selected baseline:** `4a26b14a22216b134712454c414466fd290ede10`.
- **Historical report reference:** `59bc6a2726098fe9a8f21bca7a49410c276a7e98`. This historical revision was not replayed; the selected current baseline reproduces the same unchanged unit boundary.
- **Issue intake:** Caller reports complete issue/comments retrieval, with no comments, artifacts, or images.
- **Current phase:** Archival complete; publication pending, not ready-to-merge. Final cleanup/candidate commit, push, PR creation, CI, PR-review feedback, and ready-to-merge handoff remain pending.
- **Plan ownership:** One designated writer. Same-plan archival is complete; use only `.github/plans/archived/FIX_224_STDLIB_ALIAS_CLASSIFICATION_PLAN.md` for future references and updates. No duplicate active copy exists.
- **Plan conventions:** Target `.github/plans/README.md` was absent when read; source-compatible fallback conventions were used.

### Scope and non-goals

In scope: the shared lexical stdlib classifier, configured and canonical `stdlib` and `platstdlib` coverage, and the tightly coupled directory-prefix safety correction exposed by adding alias roots. Also in scope are directly relevant native checks, configured lint, source-owned local review, and the entrusted PR lifecycle through ready-to-merge.

Out of scope: arbitrary filesystem-alias discovery, a general prefix-helper redesign, engine-specific workarounds, changes to resolved frame roots, unrelated package/version metadata, a release, a second publication or monitoring controller, merging, and manually closing the unmerged source issue.

## Acceptance Contract

Checked items reflect the supplied local tests and final candidate judgment, not all-platform or blanket active-backend certification.

1. **Observable change:** The configured uv stdlib alias used by the real `os` filename receives the same stdlib exclusion classification as the canonical spelling; the original SettraceEngine exclusion / normal-line-fast-path test passes unchanged.
2. **Success criteria:**
   - [x] Original unchanged test with `os.__file__` -> expected exclusion / normal-line-fast-path behavior in the native unit selection.
   - [x] Controlled configured and canonical `stdlib` spellings -> lexical stdlib classification succeeds.
   - [x] Controlled configured and canonical `platstdlib` spellings -> lexical stdlib classification succeeds.
   - [x] Real configured alias and canonical spelling in the post-fix probe -> filename classification true, frame classification true, expected exclusion, callback returned.
   - [x] `Library` and `Lib-user` sibling negatives under both configured and canonical roots -> not classified as stdlib. Both regression parameters failed before the separator correction and pass afterward.
   - [x] Native synthetic-source checks and DAP launch stepping through stdlib/user callback plus raised-exception filtering -> expected behavior in the final configured selections.
3. **Regression guard:**
   - [x] `STDLIB_ROOTS` remains resolved; the directory-prefix correction is limited to lexical classification.
   - [x] User-code, site-packages, dist-packages, frozen-origin, and Windows-case semantics accepted for the final candidate through local tests and scope review; other environments remain evidence limits.
   - [x] Final candidate retains configured and resolved lexical roots once, normcases/deduplicates them, and appends the native path separator without per-event filesystem resolution.
   - [x] Original reported test remains unchanged; no investigative product instrumentation or unrelated candidate paths.
4. **Scope boundary:** Directory-prefix safety for the newly retained roots is included. Arbitrary-alias discovery, a general prefix-helper redesign, and engine-specific workarounds remain excluded. DAP results and observed callbacks do not establish every active backend or editor scenario.

## Constraints & policies

- This planner writes only this plan. Implementation, execution, Git, archival, and publication stay with their entrusted owners.
- Correct the shared root producer rather than add an engine-specific workaround. Retain configured and canonical lexical spellings with directory-safe prefixes while preserving resolved frame-root behavior.
- Use the target's native regression harness and configured quality gates. Preserve actual failing/passing artifacts and verify result integrity and creation-owned cleanup.
- Supported Python range supplied by the caller is `>=3.9`, with setup classifiers 3.9-3.15. Report only combinations actually exercised.
- Current supplied environment is native Windows AMD64, uv-managed ordinary CPython 3.14.6, pytest 9.2.0, frozen modules disabled.
- Keep interpreter/platform selection separate from tracing-backend execution. A backend flag does not establish an active tracing backend.
- Preserve the RCA, gate, adversarial checks, and failing/passing native evidence. Planner maintenance is not another RCA or debugger run.
- Preserve test placement in the target harness. The supplied regression is in `tests\tests\test_frame_classification.py`; no symlink privileges are required.
- Caller records that target versioning is Versioneer-derived and there are no target project locks. Engineering-pack/version metadata edits do not belong to this task.
- Configured Ruff lint is the mandatory target lint gate; no separate mandatory formatting CI gate exists. Preserve existing file style without unrelated whole-file formatter churn. No release/native artifact build is needed for this pure Python classifier change.
- Keep private debugpy2 source and evidence out of public debugpy outputs.
- Publication must use the required coauthor trailer and the entrusted pull/rebase, push, and clean remote-sync workflow. Do not declare lifecycle completion while changes remain unpushed.
- Source PR preparation owns archival; the planner must not move, delete, or archive the plan. Subsequent CI/review updates address the returned archived path only.
- Source PR Watcher and its UI own monitoring and repair coordination. Do not start agent-merge, a second watch loop, or another controller. Do not merge or manually close the unmerged issue.
- The plan is the source of truth. Beads was not requested or probed; no secondary tracker is used.

## Strategy

This records the supplied strategy and its current progress, not a new implementation prescription.

1. **Establish the current failing boundary — reported complete.** Reproduce the original unit behavior on the selected current baseline; distinguish this from historical revision replay and DAP/editor coverage.
2. **Establish and challenge the producer cause — reported complete.** Retain the source-bound RCA, gate, and independent live-frame / same-file comparison. The configured alias is lost during shared root initialization, not introduced by a deeper producer identified in the supplied challenge.
3. **Protect and correct the shared behavior - complete (reported).** Retain both alias regressions and the sibling-prefix failing/passing coverage. The final producer correction preserves configured plus canonical lexical spellings and directory boundaries without changing resolved frame roots.
4. **Finish candidate validation and judgment - complete (reported).** Final native selections pass 91/91 and 41/41, the accepted prefix warning is fixed and covered, source re-review has no actionable findings, configured Ruff passes, and final candidate/scope verification is complete. Keep evidence limits explicit.
5. **Prepare and publish through the existing owner - current; publication pending.** The ready-for-PR milestone and same-plan archival are complete. Final cleanup/candidate commit, synchronization/push, and issue-linked PR creation remain pending.
6. **Monitor and repair through ready-to-merge — pending.** Use the source PR Watcher and UI for CI/review handling. Update only the archived plan, return truthful readiness and remaining limits, and leave merging to the human.

## Work items

“Done (reported)” means supplied as completed by the caller. It does not imply the planner reran or independently reviewed that work.

| ID | Deliverable | Status | Owner | Exit criteria / retained evidence |
| --- | --- | --- | --- | --- |
| W1 | Issue intake, scope, and acceptance | Done (reported) | Entrusted fix owner | Complete source report read; current baseline, scope, and contract recorded. |
| W2 | Current-boundary reproduction and challenged RCA | Done (reported) | Entrusted fix owner | Baseline 2 failures / 30 passes retained; RCA gate PASS and adversary SURVIVED with independent live-frame / same-file evidence. |
| W3 | Regression before product correction | Done (reported) | Entrusted fix owner | Both stdlib/platstdlib parameters fail at the intended alias-classification assertion on unchanged product. |
| W4 | Shared producer and directory-prefix correction | Done (reported) | Entrusted fix owner | Configured/canonical roots retained once, normcased/deduplicated, and separator-terminated; resolved frame roots unchanged; no per-event resolution. |
| W5 | Focused native suite and real-path recheck | Done (reported; bounded coverage) | Entrusted fix owner | Both selected modules pass 83/83 with zero failures/errors/skips; integrity/cleanup verified; real spellings pass the post-fix probe without investigative product instrumentation. |
| W6 | Final shared native and DAP acceptance | Done (reported) | Entrusted fix owner | Settrace-configured 91/91 and monitoring-configured 41/41 pass, zero failures/errors/skips; integrity/cleanup true; selectors, hashes, callback evidence, and limits retained below. |
| W7 | Configured lint and style gate | Done (reported) | Entrusted fix owner | Ruff passes on both touched Python files; `git diff --check` passes; no separate mandatory format gate, manual installs, or unrelated formatter churn. |
| W8 | Source local diff judgment | Done (reported) | Source ReviewService, coordinated by fix owner | Initial warning accepted and fixed with failing/passing coverage; valid final single-reviewer result has no actionable findings. Reviewer interpreter limit recorded. |
| W9 | Final candidate / acceptance / scope verification | Done (reported) | Entrusted fix owner | Actual product/test diff read: 2 Python files, 62 insertions/10 deletions, plus this plan; local contract complete, original test unchanged, no hidden failing check, coverage limits retained. |
| W10 | Ready-for-PR checkpoint and same-plan archive | Done (reported) | Designated planner for readiness; trusted native host for archive | Host staged the exact authorized untracked plan, then successfully used `git mv` to this archived path. Scoped Git status shows the archived file added; filesystem verification confirms it exists and the original active path is absent, with no duplicate active copy. |
| W11 | Commit, remote sync, and issue-linked PR | Pending | Source PR-preparation/publication owner | Required coauthor trailer present; pull/rebase and push succeed; clean/up-to-date remote sync established; actual PR URL and closing reference to #224 retained. |
| W12 | CI and review repair through ready-to-merge | Pending | Source PR Watcher and UI, with entrusted repair owners | Actual CI/review outcomes and repairs recorded against archived plan; readiness established without a second controller or merge. |
| W13 | Ready-to-merge handoff | Pending | Entrusted fix owner | Commit/PR/sync state, actual evidence, remaining limits, and monitoring outcome handed back; no merge or manual unmerged-issue closure. |

## Investigation log

### Supplied RCA and causal observations

- Full private RCA: `stdlib_rca_evidence.txt`.
- Root-cause gate: `stdlib_rca_gate.txt` — **PASS**.
- Adversarial challenge: `stdlib_rca_adversary.txt` — **SURVIVED**.
- Independent live-frame and same-file checks: `stdlib_adversary_checks.txt`.
- `RCA_ADVERSARY_ACTION`: run; reason: initial claim / no prior challenge.
- Supplied producer: `frame_classification.py` root initialization resolves away uv's configured unversioned Python alias, although real `co_filename` carries that spelling.
- Observed alias: filename classification **False**, frame classification **True**, reason **None**.
- Same physical file under canonical spelling: filename classification **True**, frame classification **True**, expected reason.
- Actual helper recognizes the alias when given configured prefixes. No deeper producer or approach change survived the supplied independent challenge.
- `ROOT_CAUSE_ASSESSMENT`: root-cause producer correction; no known deeper cause/follow-up or surface waiver.

### Supplied execution ledger

The initial baseline/spike handoff did not supply exact invocations or execution timestamps. Final native commands are retained verbatim in their `tests.json` files; do not reconstruct an alternative as executed.

| Stage | Supplied selection / observation | Actual reported result | Private artifacts |
| --- | --- | --- | --- |
| Baseline | Original current unit boundary on unchanged selected baseline | 32 cases: 2 failed, 30 passed; result integrity and owned cleanup verified | `validation\baseline-stdlib\tests.json`, `stdout.txt`, `junit.xml` in the same directory |
| Regression before fix | `test_stdlib_filename_keeps_configured_and_resolved_roots` in `tests\tests\test_frame_classification.py`; controlled sysconfig roots / alias resolution; independent real-module load; stdlib and platstdlib parameters | Both parameters fail at the intended alias classification assertion on unchanged product; no symlink privileges required | `validation\regression-before-fix\tests.json`, `stdout.txt` in the same directory |
| Producer-correction spike | Full `test_frame_classification.py` and `test_settrace_engine.py` native selections | **83/83 PASS**, zero failures/errors/skips; integrity and owned cleanup verified; original reported test unchanged | `validation\fix-spike-settrace\tests.json` |
| Post-fix real-path probe | Same runtime; real configured alias and canonical spelling | Both spellings classified True; frame True; expected exclusion; callback returned; no investigative product instrumentation present | `validation\fix-spike-settrace\path-probe.json` |
| Sibling-prefix regression before separator correction | `Library` and `Lib-user` negatives for configured/canonical roots, both regression parameters | Both parameters fail at the intended `True is False` assertion before correction; pass afterward | `validation\sibling-regression-before-fix\tests.json`, `stdout.txt` in the same directory |
| Final settrace-configured selection | Full classifier/settrace unit modules plus shared synthetic-source and DAP caller/exception selectors below | **91/91 PASS**, zero failures/errors/skips; result integrity and owned cleanup true | `validation\final-settrace\tests.json` |
| Final monitoring-configured selection | Same selectors excluding the settrace-specific unit module | **41/41 PASS**, zero failures/errors/skips; result integrity and owned cleanup true | `validation\final-monitoring\tests.json` |

Retained SHA256 for `validation\fix-spike-settrace\tests.json`:
`c2b4ee56f95b0feb2c81e3e3333d9148d41d3c135fcc88cc80e57b38190ffcad`.

### Final native selections and provenance

Actual `debugpy_native_tests` selectors for the settrace-configured run:

- Full `tests\tests\test_frame_classification.py`.
- Full `tests\tests\test_settrace_engine.py`.
- `tests\tests\test_source_mapping.py::test_only_registered_synthetic_sources_are_user_code`.
- `tests\debugpy\test_justmycode.py::test_justmycode_frames`.
- `tests\debugpy\test_justmycode.py::test_justmycode_step_into_callback`.
- `tests\debugpy\test_exception.py::test_exception_in_stdlib_not_reported`.

The monitoring-configured run used the same selectors except `test_settrace_engine.py`. Both actual calls used `expected_revision=4a26b14a22216b134712454c414466fd290ede10`, `require_clean=false`, and the prepared environment below.

| Retained artifact | SHA256 |
| --- | --- |
| `validation\final-settrace\tests.json` | `364dcc3c9f6ee1c5a8a354bd4fb2fc65ce110296fd071536440e5b26b2550889` |
| `validation\final-monitoring\tests.json` | `d3d2fec679721e454ec734ca64b0dc65fa8c9068622da1c3fe0650e425bf91d1` |
| `validation\native-environment\environment.json` | `0f222a09a4db6e87fa062f9331e456d27c384f7afe6a7ded8c15594d86ba3725` |

These runs include actual DAP launch stepping through stdlib/user callback and raised-exception filtering, plus unit/classifier/synthetic-source tests. The monitoring tracer/server log independently observes first `LINE` and actual `RAISE` callbacks at lines 64, 139, and 141 of:

`validation\final-monitoring\logs\tests\debugpy\test_exception.py\test_exception_in_stdlib_not_reported[program-launch]\Session[1]\debugpy.tracer-38124.log`

Both tools still report `backend_execution_verified=false`. The settrace-configured DAP run passed with `env1` recorded; no explicit engine-type inspection was performed. Keep configured selection, actual observed callbacks, and uninspected engine type distinct.

### Final producer correction and local review

The final shared producer correction retains configured and resolved roots once, normcases/deduplicates them, and appends the native path separator to directory prefixes. `STDLIB_ROOTS` remains resolved. No per-event filesystem resolution or engine-specific workaround is introduced; the original reported test remains unchanged.

- Initial source ReviewService result: `review\local-review.json`, one warning about a configured prefix falsely matching a `Library` sibling.
- Native probe: `review\sibling-path-probe.json` observed candidate filename=True/frame=False for `alias\Library\user.py`, while the baseline resolved-only prefix returned False.
- Disposition: **accepted and addressed**. Adding configured alias roots newly exposed this false match; separator termination is tightly coupled safety, not a general prefix-helper redesign. `Library` and `Lib-user` negatives cover both configured/canonical roots, with the failing/passing regression retained above.
- Final re-review: `review\final-review.json`, complete valid single-reviewer result with no actionable findings, only informational producer-correction acknowledgement. Local judgment chose lightweight/source single review, not a panel.
- Reviewer environment limit: the reviewer's active interpreter lacked pytest, so it could not independently run pytest. This is not a failure of the selected native runs.
- Final actual product/test diff read and scope verified: `src\debugpy\server\tracing\frame_classification.py` and `tests\tests\test_frame_classification.py`, 62 insertions/10 deletions, plus this plan. No investigative product instrumentation or unrelated candidate paths.

### Configured quality gates and PR readiness

Configured Ruff check **PASSED** on both touched Python files. Exact executed PowerShell command supplied by the fix owner:

```powershell
uv run --no-project --no-config --no-env-file --locked --no-python-downloads --no-progress --script 'C:\Users\hechang\.copilot\installed-plugins\_direct\debugpy-eng-0.2.39-plugin\check.py' ruff check --no-cache 'src\debugpy\server\tracing\frame_classification.py' 'tests\tests\test_frame_classification.py'
```

No manual installs. `git diff --check` **PASSED**. No separate mandatory target formatting CI gate exists beyond configured Ruff lint; existing style is preserved without unrelated formatter churn. No hidden failing build/test check remains, and no release/native artifact build is needed for this pure Python classifier change.

No target PR template was found under `.github`. All local implementation and direct acceptance gates remain complete. **Same-plan archival complete.** Final publication candidate consists only of shared classifier source, its regression tests, and this archived plan. Final cleanup/candidate commit/push/open PR, CI, PR-review feedback, and ready-to-merge handoff remain pending.

### Evidence boundaries

- Current original unit boundary reproduced; historical referenced revision not replayed.
- Final evidence includes unit/helper/synthetic-source tests and actual DAP launch stepping/exception scenarios, not editor acceptance.
- Backend configuration alone is not active callback proof. Monitoring `LINE`/`RAISE` observations are retained, but the tool verification flag remains false and settrace engine type was not explicitly inspected.
- Local platform remains Windows AMD64 uv CPython 3.14.6 / pytest 9.2.0. Other platforms/Python await actual PR CI; unobserved backend combinations remain limits.
- The planner did not rerun tests, inspect product code, challenge RCA, operate Git, or publish.

## Decisions

Dates below are checkpoint recording dates, not claims about when each underlying action occurred.

| Recorded | Supplied decision | Rationale / effect |
| --- | --- | --- |
| 2026-11-11 | Use the selected current baseline rather than replay the historical report revision | The unchanged current unit boundary fails identically; historical replay is not claimed. |
| 2026-11-11 | Correct shared root initialization, preserving configured and canonical lexical spellings | The challenged producer cause is loss of the real configured alias during resolution. |
| 2026-11-11 | Keep resolved frame roots and existing classification semantics | Retain configured/canonical stdlib/platstdlib lexical recognition, with tightly coupled directory-prefix safety; no general prefix-helper redesign. |
| 2026-11-11 | Accept and correct the alias sibling-prefix warning | Native probe proved a newly exposed `Library` false match. Separator termination and configured/canonical `Library`/`Lib-user` negatives fail before correction and pass afterward. |
| 2026-11-11 | Use controlled regression parameters without symlink privileges | Both root types fail before the product edit and can be exercised in the native Windows environment. |
| 2026-11-11 | Keep normalization in initialization, not event callbacks | No per-event filesystem resolution or engine-specific workaround belongs to the fix. |
| 2026-11-11 | No target lock or engineering-pack/version metadata edits | Caller reports Versioneer-derived target versioning and no target project locks. |
| 2026-11-11 | Local validation/review complete; ready-for-PR milestone reached | Final native selections pass 91/91 and 41/41, Ruff and diff checks pass, final single-source review has no actionable findings, and candidate scope is verified. Broader coverage remains limited. |
| 2026-11-11 | Use configured Ruff plus existing file style, not unrelated formatter/build work | No separate mandatory formatting CI gate or release/native artifact build is required for this pure Python change. |
| 2026-11-11 | Retain a single plan writer and source lifecycle owners | Trusted native host completed same-plan archival. Use only `.github/plans/archived/FIX_224_STDLIB_ALIAS_CLASSIFICATION_PLAN.md` for future references and updates; do not archive again or recreate an active copy. |
| 2026-11-11 | Continue entrusted publication and repair scope, but do not merge | Original permission includes commit/push/PR/CI/review handling through ready-to-merge, not merge or manual closure of the unmerged issue. |

## Risks / unknowns

- Other supported Python versions/platforms await actual PR CI; local acceptance is not blanket cross-platform certification.
- Tool `backend_execution_verified` remains false. Monitoring callbacks were actually observed, but unobserved combinations and explicit settrace engine-type inspection are not claimed.
- Final reviewer could not run pytest in its own active interpreter because pytest was missing. Selected native runs passed independently; no local acceptance gate remains open for that reviewer limitation.
- Required coauthor identity, actual publication result, and PR URL are not supplied yet; publication owner records the actual values.
- Final cleanup/candidate commit, push, PR creation, CI/PR-review feedback, and ready-to-merge handoff remain incomplete. No merge is authorized.

## Learnings

- A configured stdlib alias can be carried by a real `co_filename` even when frame-root logic correctly recognizes the same physical file.
- Canonicalizing away configured spellings can cause lexical classification to disagree with resolved frame classification.
- Controlled root/alias regression setup can cover both stdlib and platstdlib without filesystem symlink privileges.
- Newly retained aliases can expose textual sibling-prefix false matches; directory prefixes need the native separator, with configured/canonical sibling negatives guarding the correction.
- Keep filename, frame, exclusion-reason, DAP assertions, configured backend selection, and actual callback observations distinct. A tool verification flag or reviewer's interpreter limitation must not erase separately observed evidence.
- Preserve the challenged RCA and before/after artifacts across archival and follow-ups. No separate documentation or skill change is part of this candidate.

## Next steps

1. **Source PR-preparation/publication owner:** Complete final cleanup, commit with the required coauthor trailer, pull/rebase, push, verify clean/up-to-date remote sync, and open the PR with a closing reference to #224. **Exit:** actual commit/sync state and PR URL retained; all later bounded plan updates address only `.github/plans/archived/FIX_224_STDLIB_ALIAS_CLASSIFICATION_PLAN.md`.
2. **Source PR Watcher and UI / entrusted fix owner:** Monitor and address actual CI and PR-review feedback through ready-to-merge. **Exit:** readiness evidence and remaining limits handed back, with no second controller, no merge, and no manual closure of the unmerged source issue.
