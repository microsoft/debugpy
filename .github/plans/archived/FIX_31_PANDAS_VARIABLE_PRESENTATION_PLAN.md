# Issue 31: Pandas variable presentation

## Context

- **Issue:** microsoft/debugpy2#31 — https://github.com/microsoft/debugpy2/issues/31
- **Kind:** Feature/enhancement, not a bug with an established root cause.
- **Status / phase:** Implementation-ready / ready for PR preparation. P02–P09 are complete on the supplied final native evidence and resolved source review. P10 has reached the implementation-ready milestone, but trusted-host archival is still pending. Final commit/pull-rebase/push/PR (P11) and source PR Watcher CI/review shepherding (P12) remain uncompleted. Merge is explicitly forbidden.
- **Updated:** 2026-11-11 (request-local date).
- **Authority:** `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: human`; the entrusted request and supplied coordinator decisions below. No strategy discovery was performed.
- **Latest maintenance authority:** Bounded `PLAN_REQUEST: UPDATE` supplied this final implementation checkpoint: the directly coupled ExtensionDtype correction, final supported-version native results, full review disposition, remaining limits, and trusted-host handoff. No new investigation or lifecycle is authorized. Subsequent publication/CI/review records belong to the existing source PR Watcher journal, referencing this same plan after archival, not a new active plan.
- **Entrusted request:** “Handle this issue end to end in debugpy2. Investigate, implement, add tests, and validate. Commit and push, open a PR, and monitor and address CI failures and review feedback until it is ready to merge. Do not merge.”
- **Goal / user impact:** Informative, bounded DataFrame and Series previews and convenient safe metadata, with reliable expansion, paging, counts, and evaluable positional child expressions in debugger variables and evaluation.
- **In scope:** Optional pandas presentation in the existing server inspection infrastructure; directly coupled safe Index handling for axes metadata and safe ExtensionDtype metadata/formatting correction; native unit/DAP regression coverage; documentation; existing quality gates; source review; commit/push/PR; source PR Watcher CI and feedback ownership.
- **Out of scope:** Graphical table viewers, Styler/HTML rendering, advanced pandas editing, copying pydevd architecture, native injection builds, unrelated tracing-engine changes, releases, and merge.
- **Execution owner:** Parent coding agent. The planner owns this source plan only; it does not implement, test, use Git, publish, or delegate for this request.
- **PR:** Not yet created/reported.

### Resume anchors

- **Worktree:** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-31-add-pandas-variable-presentation-6e3119`
- **Branch:** `heejaechang-pandas-variable-presentation` (app-renamed, supplied by caller).
- **Initial HEAD:** `4a26b14a22216b134712454c414466fd290ede10`; worktree clean before this plan, according to caller.
- **Committed implementation checkpoints:** Original implementation `f5456e584c273ac98e89fbb3af7ad7db70384daf`; corrected-fixture/backend-selection checkpoint `a52974e7a7056960bc848446f0f8a1e66b5a3751`, both reported committed by the caller.
- **Final candidate / commit boundary:** At the supplied handoff, before this plan update, the only uncommitted changes were `README.md`, `src\debugpy\server\inspect\pandas.py`, `tests\debugpy\server\inspect\test_pandas.py`, and `tests\debugpy\test_pandas.py`, implementing the accepted dtype correction and regression coverage. Final native runs cover that candidate; the trusted host still must commit those changes and this finalized plan through the required archival/publication sequence. No final commit, push, or PR is claimed here.
- **Private artifacts:** `C:\Users\hechang\.copilot\session-state\c9e84d40-86bd-4515-9b1d-f53ccb386fdb\files`
- **Bound policy:** `native-sessions/8ce561d257c046588687b4eb70f5d4b7/root-policy.txt`, read in full. Planner binding returned the exact supplied worktree/artifact roots and initial revision.
- **Identity:** Caller retained `toolset-identity.json`; planner retained `planner-toolset-identity.json`. Current source matches the running MCP import-time source bytes. Host-loaded agents/skills remain unverified; no retained export was supplied to the planner identity check. These diagnostics are not debugger execution evidence.
- **Selected original debugger Python:** `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\check-21cafaea6fbad110\Scripts\python.exe` (caller observed Python 3.14.6).
- **Prepared isolated native Python 3.14:** `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-93c004ee4f9f4fca\Scripts\python.exe`, with pandas 3.1.0, NumPy 2.5.4, and pytest 9.2.0. The original Python 3.14.6 environment remained unchanged.
- **Selected original Python for completed settrace validation:** `C:\Program Files (x86)\Microsoft Visual Studio\Shared\Python39_64\python.exe`, Python 3.9.13. Source-owned isolated preparation passed; the original interpreter was neither modified nor downloaded.
- **Prepared isolated native Python 3.9:** `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-d318739c880720bc\Scripts\python.exe`, with pandas 2.3.3, NumPy 2.0.2, and pytest 8.4.2. Direct repository-harness validation recovered from the pack recorder incompatibility without patching installed-pack source.
- **Final evidence / review pointers:** `pandas-final-monitoring-validation\tests.json`, `pandas-python39-final\junit.xml`, `pandas-categorical-regression-before\junit.xml`, `pandas-local-review.json`, and `pandas-dtype-followup-review.json`. Exact results/hashes and the broader pre-dtype Python 3.9 run are retained in the final checkpoint below.
- **Separate startup follow-up:** https://github.com/microsoft/debugpy2/issues/233 retains the forced Python 3.14 settrace pandas-import timeout, observed stack, and missing historical-baseline/RCA proof; it does not block claiming the actually passing normal-backend combinations.
- **uv:** `C:\Users\hechang\.local\bin\uv.exe` (caller observed 0.11.24).
- **Template:** Target `.github/plans/README.md` and this plan did not exist when read. The installed pack's `.github/plans/README.md` supplies the fallback conventions. This file is the source of truth; Beads was not requested or checked.

## Acceptance Contract

1. **Observable change:** DataFrame/Series expansion and evaluation provide pandas-aware previews, safe metadata, positional children, and reliable paging rather than relying solely on generic iterable/reflection behavior.
2. **Success criteria:**
   - [x] DataFrame and Series previews convey dimensions; Series previews also convey name and dtype. Applicable shape/columns/index/dtypes/name metadata is conveniently inspectable through a small explicit read-only allowlist. Extension dtypes use compact names and expose only read-only `kind`, `name`, and `na_value` metadata.
   - [x] DataFrame indexed children are columns represented as Series; Series children are scalar positions displayed with their index labels. Axis Index children use positional subscription. Ordinal positions distinguish duplicate display labels.
   - [x] Named, indexed, and combined counts match the children actually exposed. Unfiltered/filtered pages and grouped presentation return the correct positional slice without whole-data materialization. DataFrame/Series/Index retain seven named children; ExtensionDtype metadata exposes three named and zero indexed children.
   - [x] Generated DataFrame/Series `evaluateName` expressions use parenthesized `.iloc` access and round-trip to the intended positional child for non-default integer indexes, duplicate labels, and MultiIndex.
   - [x] Empty frames/series, mixed values, missing/nullable values, duplicate labels, and MultiIndex have defined previews, metadata, children, and counts, covered using real pandas objects.
   - [x] Variables/watch/hover/default previews sample at most 10 rows and 10 columns, with explicit ellipses for omitted axes, while always respecting `ValueFormat.max_length`.
   - [x] Explicit repl/clipboard contexts may stream beyond the default sample, but remain constrained by the configured character budget. Unlimited pandas display options cannot bypass bounds.
   - [x] Measured cell access and deep-page work remain bounded: skipped positions and metadata counts do not compute data values; grouped paging does not eagerly realize all children.
   - [x] Inspection does not call pandas repr/to_string/to_numpy, eagerly convert the full dataset, enumerate arbitrary attributes, or mutate pandas contents/options, including on error paths. Four measured categorical regressions forbid `CategoricalDtype.__repr__` with 10,000 categories and unlimited `display.max_seq_items`.
   - [x] All pandas inspection children are read-only. `setVariable` rejects before evaluating a proposed RHS; explicit evaluate/setExpression remain available.
   - [x] Actual DAP variables and evaluate requests cover expansion, previews, paging, `evaluateName` round trips, and read-only rejection on the selected interpreters' normal backends: Python 3.14 monitoring and supported Python 3.9 settrace. Do not multiply every case by `tracing_backend` to force settrace on Python 3.14; retain actual results and remaining limits.
3. **Regression guard:**
   - [x] Detection uses actual already-loaded pandas base types, including subclasses and ExtensionDtype bases, without importing pandas. A subprocess import blocker verifies unavailable/import-lazy behavior.
   - [x] Registered custom providers retain precedence for children and formatting. Existing NumPy and generic inspection behavior remain protected by native regressions.
   - [x] Preview budget, hex formatting, and context behavior remain consistent with the existing incremental `ReprBuilder`.
   - [x] Python 3.9+ compatibility and applicable monitoring/settrace surfaces are preserved in the actual tested combinations. Record actual tested combinations and limits rather than claiming an unexecuted matrix.
   - [x] Inspection contents/options remain unchanged on normal and error paths; this inspection guarantee does not prohibit explicitly requested evaluate/setExpression operations.
4. **Scope boundary:** Only the approved optional pandas inspection/preview feature and directly coupled safe Index and ExtensionDtype metadata/formatting handling. No graphical viewer, Styler/HTML rendering, advanced editing, pydevd architectural port, native injection builds, unrelated tracing-engine change, release, or merge.

**Evidence boundary:** Completed checkboxes are supported by the caller's final Windows x64 native runs: Python 3.14.6 / pandas 3.1.0 / configured monitoring and Python 3.9.13 / pandas 2.3.3 / settrace. Other OS/Python combinations and CI are not claimed. A configured monitoring receipt is not independent observation of registered callbacks.

## Constraints & policies

- Preserve the existing inspection architecture and registered-provider precedence. pandas is optional at runtime; add it only to `tests/requirements-base.txt`, not runtime dependencies.
- Prepare a fresh isolated native test environment through the source PEP 723/uv test-environment owner. Do not install dependencies into or otherwise modify the original debugger Python.
- Use the native regression harness. Caller verified Python 3.9+ support, monitoring on 3.12+, selectable settrace, the `tracing_backend` fixture, and the real `debug.Session` DAP harness.
- The selected pandas DAP coverage follows each interpreter's normal backend: Python 3.14 monitoring and installed Python 3.9 settrace. Preserve the uninstrumented pandas import journey; tracing-engine optimization and a new investigation workflow are outside this checkpoint.
- Keep server inspection unit coverage in the existing native unit surface. Add `tests/debugpy/test_pandas.py` to the explicit Linux exceptions smoke group so its DAP coverage runs there; full-test discovery already covers the tree.
- Behavioral evidence is required. Select the smallest direct proof for each question; use debugger inspection when runtime state, control flow, ordering, freshness, timing, concurrency, or competing producers require it. Recheck behavior without investigative instrumentation.
- This is a new feature: do not invent an RCA or mandate failing-before evidence. Distinguish supplied static observations, actual executed probes, planned checks, and passing native evidence.
- Parent retains the original commit/push/PR and CI/review-feedback authority without repeated approval for already entrusted work. Repository completion/push duties remain with that owner, not the planner.
- Use the source review owner and source PR Watcher, not a competing review/publication/monitoring controller. Preserve owned cleanup and truthful failure reporting. Do not merge or release.
- Keep private debugpy2 source/evidence out of public debugpy outputs. Update this plan through bounded planner requests and batch meaningful checkpoints.
- At PR preparation, the planner records the readiness milestone and work-item state, not archival. The trusted host/source publication owner performs the required archival closeout under `debugpy-pr-preparation` before monitoring; the planner must not move/archive/delete this plan. This is the final implementation checkpoint. Subsequent lifecycle records belong to the existing source PR Watcher journal, reference the same archived plan, and must not create an active duplicate or second lifecycle.

## Strategy

The following is supplied authority, not newly researched strategy. Referenced source locations are caller-reported integration observations, not proof that any particular edit has already been implemented.

1. **Isolate native test dependencies.** Add only the approved test requirement and prepare a fresh environment using the source owner. Preserve the selected original interpreter; record the new interpreter and actual supported combinations.
2. **Deliver optional positional inspection.** Detect already-loaded real pandas base types/subclasses after registered custom providers, including real ExtensionDtype bases without importing pandas. Use a pandas inspector with a small explicit read-only metadata allowlist; never enumerate `T`, `style`, `values`, or all generic attributes. Expose column-Series, positional Series scalars, and safe positional Index children. The directly coupled dtype correction exposes only `kind`/`name`/`na_value` (three named, zero indexed children), without category-vocabulary rendering; existing DataFrame/Series/Index named counts remain seven. Align counts and bounded paging, including grouped presentation. Enforce read-only rejection before RHS evaluation.
3. **Deliver bounded streaming previews.** Stream positional scalars and labels through `ReprBuilder`, include dimensions and Series name/dtype, apply the approved 10-by-10 default sample and omitted-axis markers, and retain character budgets even for larger explicit repl/clipboard contexts. Format extension dtypes by compact name across Series/CategoricalIndex previews, DataFrame.dtypes values, and expanded metadata rather than invoking categorical repr. Do not use pandas rendering/conversion or display-option mutation.
4. **Prove the acceptance contract.** Retain focused native inspection tests and real DAP scenarios, including edge cases, optional imports, provider precedence, NumPy guards, budget/context/hex handling, immutable state/error paths, measured bounded access/deep paging, and forbidden-categorical-repr regressions. Use the actual supported-version normal backends: Python 3.14 monitoring and Python 3.9 settrace, not forced Python 3.14 settrace. The explicit smoke selection is configured; CI execution is a later claim.
5. **Validate, document, and review.** Retain direct native results, existing quality gates, README limits, full source review, and the bounded accepted-fix follow-up. Preserve the Python 3.9 pack-recorder failure separately from the successful direct native-harness recovery; no installed-pack patch is part of this feature. Optional impact/coverage assistance follows `debugpy-post-implementation-validation`; local review follows `debugpy-code-review`. Assistance does not substitute for direct behavioral evidence.
6. **Publish and shepherd without merging.** Implementation acceptance and source review are complete. The trusted host next archives this same tracked plan, verifies no active duplicate, completes final gates/commit/pull-rebase/push/PR, and hands downstream CI/review to the existing source PR Watcher and its journal. No new active plan or second lifecycle; merge remains excluded.

## Work items

Statuses below reflect the caller-supplied final implementation checkpoint of 2026-11-11. P02–P09 are complete; evidence and limits are retained below. P10 records readiness only, not archival; publication and downstream CI/review remain open.

| ID | Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| P01 | Capture authority, scope, acceptance, and resume context | Complete | Planner | This source plan preserves supplied decisions, evidence limits, owners, and remaining work. |
| P02 | Prepare isolated native test environment | Complete | Parent coding agent | Passing source-owner Python 3.14 replay and Python 3.9 isolated preparation receipts retained with exact interpreter/dependency versions; neither original interpreter modified or downloaded. pandas remains test-only. |
| P03 | Implement optional pandas/Index inspection | Complete | Parent coding agent | Approved metadata, positional children/expressions, accurate counts/paging/grouping, custom precedence, lazy detection, and read-only rejection delivered, including the directly coupled three-child ExtensionDtype allowlist. |
| P04 | Implement bounded pandas previews | Complete | Parent coding agent | Streaming dimensions/name/dtype/labels, sample, ellipses, budgets, contexts, and hex behavior meet the contract; compact extension-dtype names avoid category-vocabulary rendering. |
| P05 | Add focused native unit/regression coverage | Complete | Parent coding agent | All 42 pandas unit cases pass in final native validation. Four categorical regressions have retained 4/4 failing-before evidence and pass after correction in both pandas version families; existing edge/provider/import/budget/hex/deep-page guards remain covered. |
| P06 | Add real DAP coverage and CI smoke selection | Complete | Parent coding agent | All three actual uninstrumented DAP scenarios pass on Python 3.14 monitoring and Python 3.9 settrace, including categorical metadata assertions. Linux smoke wiring is present; completed CI/other-platform execution is not claimed. |
| P07 | Verify behavior and run existing quality gates | Complete | Parent coding agent | Final Python 3.14 seven-file native result: 185 passed / 1 skipped / zero failures/errors, with integrity and owned cleanup verified by the source owner. Final Python 3.9 focused recheck: 47 passed; earlier seven-file run: 182 passed. Final ruff, formatting, and diff checks passed; recorder/startup limits retained separately. |
| P08 | Document behavior, limits, and useful learnings | Complete | Parent coding agent | README documents the preview/inspection contract, optional dependency, limits, and compact ExtensionDtype metadata/formatting without advertising excluded features. |
| P09 | Complete source review and corrections | Complete | Parent/source review owner | Full source ReviewService review assessed; its one verified categorical-repr finding resolved with executable before/after coverage. Completed non-stale follow-up is approval-eligible, with zero file comments and no error. Other roles had no confirmed actionable issues; non-code pre-PR reference remark disposition retained. |
| P10 | Finalize implementation plan and PR preparation | Implementation-ready / ready for PR preparation; archival pending | Parent/trusted preparation owner; planner records bounded updates | Final implementation acceptance/gates/review documented here. Trusted host must archive this same tracked plan under the existing preparation procedure, retain the actual archived path, and verify no active duplicate before publication/monitoring. Planner has not moved, archived, or deleted it. |
| P11 | Commit, push, and open PR | Pending | Parent/source publication owner | Changes committed and pushed successfully; PR URL, revision, validation, and archived plan path recorded. No merge. |
| P12 | Shepherd CI and review to ready-to-merge | Pending | Parent/source PR Watcher | Attributable failures and feedback addressed with evidence; current PR state/checks/remaining blockers recorded; PR left unmerged. |

**Merge status:** Not performed and not authorized. The ready-for-PR-preparation milestone is not successful publication, completed CI, ready-to-merge status, or merge.

## Investigation log

### Supplied observations at materialization

These are caller-reported facts; the planner did not repeat repository research, import probes, tests, or Git commands.

- **Issue intake:** Full issue body/comments read using `gh issue view`; no comments, embedded images, or issue artifacts. Artifact listing succeeded with zero rows.
- **Static dispatch:** `src/debugpy/server/inspect/children.py` dispatches custom registrations first, then NumPy, then generic Mapping/Iterable. Generic `len(DataFrame)` counts rows while iteration yields labels. This is a source observation, not an executed pandas expansion result.
- **Static formatting:** `src/debugpy/server/inspect/repr.py` has incremental `ReprBuilder` enforcement of `ValueFormat.max_length`, custom-provider precedence, and NumPy-specific formatting.
- **Static counts/paging:** `eval.Value.__getstate__` computes named counts through generic getattr reflection; `Value.variables` slices generic iterators and materializes all data under variable grouping. These identify integration concerns, not a verified behavioral RCA.
- **Static native/CI surfaces:** Setup/README/tox support Python 3.9+; `tests/pytest_fixtures.py` supplies `tracing_backend` and real `debug.Session`; `tests/debugpy/test_numpy.py` covers grouped NumPy variables. The CI unit group includes server inspection, and the explicit Linux exceptions smoke group needs the new pandas DAP test.
- **Executed environment probe reported by caller:** Original selected Python observed as 3.14.6; a direct importlib probe found pandas and NumPy absent. uv 0.11.24 is available. No dependencies or product code had been changed/installed, and no native tests had run.

### Planner checkpoint — 2026-11-10

- Rebound the exact supplied roots, read the complete captured policy and installed planner definition, checked the target plan/template, and read the fallback pack plan conventions.
- Identity diagnostics reported current source matching running-MCP import bytes; host-loaded agent/skill content remains unknown. No debugger/native execution is asserted.
- Materialized only this target source plan from the supplied authority. No implementation, tests, Git, publication, child delegation, strategy discovery, or Beads probe was performed.
- **Reproduction/RCA:** Not claimed and not required as a fabricated failing-before gate for this enhancement.
- **Native evidence:** Pending. Future checkpoints must retain actual test/probe artifacts, selected isolated interpreter, platform, tracing backend, results, unsupported combinations, and remaining limits.

### Implementation and native-validation checkpoint — 2026-11-11

The following are caller-supplied execution facts, not tests, artifact-integrity checks, or Git operations repeated by the planner. Artifact paths are relative to the private artifacts root in the resume anchors.

- **Candidate implementation:** Commit `f5456e584c273ac98e89fbb3af7ad7db70384daf` includes `pandas.py` safe DataFrame/Series/Index inspection and previews, dispatch integration, read-only enforcement and bounded paging in eval, the README contract, a pandas test-only requirement, unit/DAP tests, and Linux exceptions smoke wiring. All-repository ruff check passed before this candidate commit. The corrected fixture and revised DAP backend selection described below still need a follow-up commit with this checkpoint.
- **DAP pagination integration:** `count=0` is normalized to all remaining children, and negative counts are rejected at the adapter boundary, as required by the protocol and covered by the new DAP cases. Existing evaluation tests were included in the regression selection.
- **Environment preparation and correction:** The first native environment preparation rejected dirty source. After the clean candidate was committed, `pandas-native-environment-candidate\environment.json` passed; SHA-256 `b31c2b8937008af28223129f9358577e1ccfc5b4db007f642ed7abd4615ea8fd`. The isolated native Python 3.14 path is recorded above, with pandas 3.1.0, NumPy 2.5.4, and pytest 9.2.0. Original Python 3.14.6 remained unchanged.
- **Initial broad run and fixture failure:** `pandas-native-validation-1` hit one unit fixture failure, then timed out before the forced Python 3.14 settrace DAP stop. There is no complete execution report for that fatal pytest timeout. The completed unit-only diagnostic `pandas-native-unit-diagnostic` reported **37 passed / 1 failed**. pandas 3.1 string inference converted `None` to `nan`; the fixture now explicitly uses object dtype to truly cover a `None` scalar. No product fix was needed for that fixture issue.
- **Completed native success:** `pandas-monitoring-and-regressions\tests.json`, SHA-256 `79c9514973acf73490ca3607aff374a60b4ee36ac505b0424e425c00b94956c2`, is a completed source-owned native success: **181 passed / 1 skipped / 0 failures or errors**. It covers all four inspection unit files, including all **38 pandas cases**, existing `test_numpy.py` and `test_evaluate.py`, and all three monitoring pandas DAP scenarios: grouped/ungrouped variables plus evaluated previews. Caller verified result integrity and owned cleanup. This native receipt does not claim independent registered-hook/callback observation or a full platform matrix.
- **Observed startup limit, not RCA:** A temporary faulthandler timer in the test debuggee observed the forced Python 3.14 settrace timeout while importing pandas, before reaching inspection. `pandas-settrace-startup-probe\stdout.txt` lines 1721–1737 show the main-thread stack in `ntpath.realpath` → `pathlib.resolve` → unchanged `server\tracing\frames.py:Source.__init__`. This is only an observed startup location, not a confirmed root cause or an executed historical baseline. The temporary instrumentation has already been removed; final uninstrumented confirmation remains pending.
- **Chosen native-backend coverage:** The pandas DAP tests now follow the selected interpreter's normal backend instead of multiplying every case by `tracing_backend` to force settrace on Python 3.14. Validate actual supported-version paths with Python 3.14 monitoring and installed Python 3.9 settrace. This preserves the uninstrumented import journey without expanding issue 31 into tracing-engine optimization. CI already selects the new DAP test on Linux Python 3.9 and 3.15; this is configuration evidence, not a claim of completed CI execution.
- **Read-only interpreter inventory:** uv found existing `C:\Program Files (x86)\Microsoft Visual Studio\Shared\Python39_64\python.exe`, observed as Python 3.9.13. No Python was downloaded or existing environment changed by the inventory. Source-owned isolated preparation and pandas/NumPy/evaluation execution on this interpreter remain pending.
- **Bounded continuation:** Commit the corrected fixture/backend-selection changes and this checkpoint, prepare the isolated Python 3.9 environment through the existing CLI with the exact roots/interpreter, run native pandas/NumPy/evaluation coverage there, and reconfirm the final Python 3.14 cases. Then proceed to source review, publication, and shepherding. Do not claim the forced-Python-3.14 startup limit resolved; report/file follow-up as warranted by the remaining evidence. No plan move/archive or new investigation workflow is authorized by this update.

### Final implementation / ready-for-PR-preparation checkpoint — 2026-11-11

The following are supplied execution facts and review dispositions. The planner did not repeat tests, inspect product code, verify artifact hashes, operate Git, or publish. Earlier pending instructions/results above are historical; this checkpoint supersedes their current-state implications. Paths below are relative to the same private artifacts root unless absolute.

#### Candidate and verified isolated environments

- **Committed checkpoints:** `f5456e584c273ac98e89fbb3af7ad7db70384daf` (original implementation) and `a52974e7a7056960bc848446f0f8a1e66b5a3751` (corrected fixture/backend selection). At the supplied handoff, the remaining four uncommitted product/doc/test paths were only `README.md`, `src\debugpy\server\inspect\pandas.py`, `tests\debugpy\server\inspect\test_pandas.py`, and `tests\debugpy\test_pandas.py`; they contain the accepted review correction and regressions. This plan edit is an additional editorial change, not a newly claimed implementation revision.
- **Python 3.14 replay:** `pandas-final-python314-environment\environment.json` passed at revision `a52974e7a7056960bc848446f0f8a1e66b5a3751`; receipt SHA-256 `c41de6c041628c4e9ee234c2791fdd4a6aa847fecce774d23b2beeef1a815a3d`. It preserves pandas 3.1.0 / NumPy 2.5.4 / pytest 9.2.0 and the original Python 3.14.6 environment.
- **Python 3.9 preparation:** `pandas-python39-environment\environment.json` passed through the same source-owner CLI with the exact workspace/private-artifact roots and existing `C:\Program Files (x86)\Microsoft Visual Studio\Shared\Python39_64\python.exe`; receipt SHA-256 `42d778adc8a262a54cdd861114844974c387193c137d63db22f0c5e14c96e5fc`. Selected isolated executable: `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-d318739c880720bc\Scripts\python.exe`; pandas 2.3.3 / NumPy 2.0.2 / pytest 8.4.2. Neither original interpreter was modified or downloaded.

#### Recorder limitation and faithful direct native recovery

- **Not a test pass or pandas failure:** The source native-matrix recorder failed before test collection on Python 3.9 because pytest 8.4.2 rejects its unhashable `_Execution` plugin. `pandas-supported-backend-validation\python39-settrace\1\stdout.txt`, lines 1–37, records `collected=0`, `executed=0`, and `TypeError: unhashable type: '_Execution'`. No JUnit was created. No installed-pack source was patched.
- **Recovered native invocation:** The execution owner used the actual repository pytest harness directly in the already verified isolated Python, without that recording plugin. It removed inherited DEBUGPY/PYDEVD/PYTEST controls, then set `DEBUGPY_TEST=1`, `DEBUGPY_USE_SETTRACE=1`, `DEBUGPY_USE_INJECTION=0`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONNOUSERSITE=1`, and `PYTHONPATH` to this exact workspace's `src` and root. Output printed the actual Python version and this checkout's loaded debugpy path. The supplied command core was the isolated Python with `-Xfrozen_modules=off -m pytest -q`; logs/cache/basetemp/JUnit were artifact-only. This is not a reconstructed verbatim command with unsupplied output-option values.
- **Exact seven-file selection for the broad direct run and final monitoring run:**
  - `tests\debugpy\server\inspect\test_pandas.py`
  - `tests\debugpy\server\inspect\test_plugins.py`
  - `tests\debugpy\server\inspect\test_numeric.py`
  - `tests\debugpy\server\inspect\test_hex_format.py`
  - `tests\debugpy\test_pandas.py`
  - `tests\debugpy\test_numpy.py`
  - `tests\debugpy\test_evaluate.py`
- **Broad Python 3.9 result before the later categorical correction:** `pandas-python39-direct\junit.xml` — **182 passed in 299.36s**. Retain its pre-correction boundary rather than describing it as the final dtype recheck.

#### Full source review and accepted directly coupled correction

- **Full review:** `pandas-local-review.json` retains the source ReviewService review. Its one verified actionable finding was unbounded `CategoricalDtype.__repr__` work for a one-element Series with 10,000 categories and `display.max_seq_items=None`: **156,050 intermediate characters before a 128-character final truncation**. All other review roles reported no confirmed actionable issues.
- **Non-code remark disposition:** The initial local review's missing-PR-issue-reference remark was not a code defect: no PR existed yet. The upcoming PR description will include the full source issue URL, https://github.com/microsoft/debugpy2/issues/31.
- **Accepted correction:** Detect already-loaded real pandas ExtensionDtype bases without importing pandas; format extension dtypes by their compact name and inspect only `kind`, `name`, and `na_value` (three read-only named children, zero indexed children). This covers Series/CategoricalIndex previews, DataFrame.dtypes values, and expanded dtype metadata without rendering the category vocabulary. Existing DataFrame/Series/Index named counts remain seven. README documents the correction. Four measured no-`CategoricalDtype.__repr__` regressions and actual DAP categorical metadata assertions were added.
- **Executed failing-before evidence:** `pandas-categorical-regression-before\junit.xml` — **4 tests / 4 failures** before the dtype correction. Each test forbids `CategoricalDtype.__repr__`, uses 10,000 categories with unlimited `max_seq_items`, and checks preview/metadata rendering. After the correction these cases pass in both actual pandas version families below. This is a review-found defect in the new feature, not an invented RCA for original issue 31.
- **Completed bounded follow-up:** `pandas-dtype-followup-review.json` is complete and not stale, with `approval_eligible=true`, **zero file comments**, and **no error**. It explicitly found the compact dtype correction focused and the forbidden-repr regression valuable. The original verified finding is resolved with executable before/after coverage; there is no outstanding confirmed actionable local-review finding in the supplied disposition.

#### Final native behavior and quality gates

| Executed proof | Exact supplied anchor / result | Coverage and evidence boundary |
| --- | --- | --- |
| Windows x64, Python 3.14.6, configured monitoring, pandas 3.1.0 / NumPy 2.5.4 / pytest 9.2.0, current corrected candidate | `pandas-final-monitoring-validation\tests.json`; SHA-256 `d4ba5b12d8ab66ced641f915b42b1d99b5c7026eef4371523c66604ca5e983a5`. **185 passed / 1 skipped / zero failures or errors**. Actual JUnit SHA-256 `fab97b172a0fd73146a1f3f50e0985312b904aee8f4b196e735c87ae709640c5`. | All seven files above, all **42 pandas unit cases**, all three uninstrumented DAP scenarios, existing custom-provider/budget/hex guards, NumPy and evaluation regressions. Source owner verified result integrity and owned cleanup. Monitoring is the configured native backend; this receipt does not independently observe registered callbacks. |
| Windows x64, Python 3.9.13, settrace, pandas 2.3.3 / NumPy 2.0.2 / pytest 8.4.2, after the dtype correction | `pandas-python39-final\junit.xml` — **47 passed in 137.05s**, exit **0**, using the same direct isolated-native command/setup. | Exact final subset: `tests\debugpy\server\inspect\test_pandas.py`, `tests\debugpy\test_pandas.py`, and `tests\debugpy\test_numpy.py`. Includes the four categorical regressions, all pandas edge cases, three actual DAP scenarios, and NumPy expansion. The earlier 182-pass run supplies broader pre-correction evaluation/inspection coverage; do not claim those extra files were rerun in this final subset. |

- **Final static gates:** Repository-wide ruff check, formatting of the three new Python files, and `git diff --check` all passed after the final product/test changes. The execution owner inspected the actual complete product diff. No PR template exists in the checkout; the supplied glob for pull-related files returned none.
- **Uninstrumented confirmation:** Temporary faulthandler instrumentation is absent from the final tests; actual final DAP scenarios passed without it.

#### Remaining limits and final lifecycle handoff

- **Separate startup follow-up:** https://github.com/microsoft/debugpy2/issues/233 was filed using the target's full bug-report template. It reports the forced Python 3.14 settrace pandas-import timeout, actual `Source.__init__` stack observation, and absence of historical-baseline/RCA proof. Python 3.14 monitoring and supported Python 3.9 settrace pass. No unrelated tracing-engine change was made; the forced-settrace limit is not claimed fixed.
- **External/tool limits:** Python 3.9 source-recorder incompatibility remains a tool limitation, not a pandas failure, and was not repaired in the installed pack. Acceptance is covered on Windows x64 with Python 3.9/pandas 2.3 and Python 3.14/pandas 3.1 only; other OS/Python combinations and CI are not yet claimed. Configured monitoring and disk/toolset diagnostics do not prove independently observed callbacks or host-loaded definitions. Native injection builds, graphical/HTML viewers, advanced editing, release, and merge remain outside scope.
- **Ready milestone, not archival/publication:** P02–P09 are complete. P10 is implementation-ready / ready for PR preparation with trusted-host archival pending. P11 and P12 remain pending; merge remains forbidden. Existing user authorization already includes commit/push/open PR/shepherd to ready-to-merge; no repeated approval for that entrusted scope is needed.
- **Next owner/action:** The trusted host follows the existing PR-preparation sequence to archive this same tracked plan and verify no active duplicate, then completes final gates/commit/pull-rebase/push/PR and retains the actual archived plan path, pushed revision, and PR URL. The existing source PR Watcher owns downstream CI/review corrections and lifecycle records in its existing journal. This is the final implementation checkpoint: do not create another active plan, publication controller, or monitoring lifecycle. The planner has not moved, archived, or deleted this artifact.

## Decisions

The initial decisions below were supplied by the coordinator under the original user's entrusted scope and recorded on 2026-11-10. The dated checkpoint additions are also supplied authority, not new planner strategy.

| Decision | Rationale / contract |
| --- | --- |
| Detect already-loaded real pandas base types, including subclasses; preserve registered custom providers | Keep pandas optional/import-lazy and retain existing extension precedence. |
| Use a dedicated small read-only metadata allowlist, including directly coupled safe Index handling | Avoid broad reflection, unsafe/eager attributes, and whole-data work during metadata discovery/counting. |
| Present DataFrame columns as Series and Series/Index values positionally; include ordinals in display names | Make duplicate labels distinct and preserve positional identity across non-default labels and MultiIndex. |
| Generate parenthesized `.iloc` expressions for DataFrame/Series children | Avoid ambiguous label-based access and make child evaluation round-trip correctly. |
| Reject `setVariable` before RHS evaluation while retaining explicit evaluate/setExpression | Make inspection children read-only without removing deliberate expression operations. |
| Stream through `ReprBuilder`; sample at most 10 rows/10 columns by default; allow budget-bound explicit repl/clipboard streaming | Bound preview work independently of pandas display options and avoid unbounded default repr. Clipboard already has a bounded larger adapter budget, per caller. |
| Page by bounded positions even when grouped; do not compute skipped values or values for metadata counts | Prevent full materialization and linear deep-page value work. |
| Add pandas only to test requirements and use a fresh isolated native environment | Validate with real pandas without changing runtime dependencies or the original selected Python. |
| Carry publication and source-owned CI/review shepherding through ready-to-merge, never merge | Honor the full original request without creating a competing lifecycle or expanding into release/merge. |

### Supplied checkpoint decisions — 2026-11-11

| Decision | Rationale / contract |
| --- | --- |
| Use the selected interpreter's normal DAP backend: Python 3.14 monitoring and installed Python 3.9 settrace, rather than forcing each pandas case through Python 3.14 settrace | Exercise real supported-version paths and preserve the uninstrumented pandas import journey. This updates the earlier fixture-based coverage wording without treating the observed startup limit as resolved or broadening issue 31 into tracing-engine optimization. |
| Use object dtype in the `None` scalar fixture | pandas 3.1 string inference otherwise changes `None` to `nan`; the correction restores the intended fixture rather than changing product behavior. |
| Preserve DAP `count=0` and negative-count protocol semantics at the adapter boundary | The integrated normalization/rejection is covered by the new DAP cases; existing evaluation regressions are included. |
| Earlier checkpoint: keep P06/P07 open and P09 onward pending; preserve the active plan path (superseded for implementation state by the final checkpoint below) | At that time, Python 3.9 execution and final uninstrumented confirmation were due. Retain this historical decision without treating it as the current status after final proofs and review. Publication and full-matrix claims remain separate. |

### Supplied final-checkpoint decisions — 2026-11-11

| Decision | Rationale / contract |
| --- | --- |
| Accept the directly coupled safe ExtensionDtype correction: real already-loaded bases, compact-name formatting, and only `kind`/`name`/`na_value` metadata | Resolve the one verified source-review defect without importing pandas or rendering the category vocabulary. Three read-only named / zero indexed dtype children preserve the existing seven named children for DataFrame/Series/Index. Four failing-before regressions now pass in both actual pandas version families, with actual DAP metadata assertions. |
| Record actual supported-version/backend proofs rather than force Python 3.14 settrace or assert a broader matrix | Final Python 3.14.6 monitoring and Python 3.9.13 settrace runs pass uninstrumented. Windows x64 is the executed platform; CI and other combinations remain unclaimed. The monitoring receipt is not independent callback-registration evidence. |
| Recover Python 3.9 validation with the actual repository pytest harness in the already verified isolated environment, without the broken recording plugin | The source recorder collected/executed zero tests and created no JUnit because `_Execution` was unhashable under pytest 8.4.2. Preserve that failure separately from the direct 182-pass broad run and final 47-pass corrected subset; do not patch installed-pack source or count the recorder failure as a pandas failure/pass. |
| Resolve the original verified local-review finding and complete P02–P09 | Retain full review disposition, 4/4 failing-before categorical evidence, final behavior/gate results, and the completed non-stale approval-eligible follow-up with zero comments/no error. The pre-PR issue-reference remark is not a product defect; the PR description will include the full source issue URL. |
| Keep the forced Python 3.14 settrace startup limit in source issue 233, not issue-31 tracing-engine work | The actual stack observation is not historical-baseline or RCA proof. The separately filed full-template follow-up preserves uncertainty while the supported normal-backend paths pass. |
| Mark P10 implementation-ready / ready for PR preparation, but leave trusted-host archival, P11 publication, P12 CI/review, and merge uncompleted | Trusted host must archive the same tracked plan, verify no active duplicate, then complete final gates/commit/pull-rebase/push/PR under existing authority. Downstream records/corrections belong to the existing source PR Watcher journal; no new active plan or second lifecycle. Merge is explicitly forbidden. |

## Risks / unknowns

- Actual acceptance evidence is limited to Windows x64, Python 3.14.6 / pandas 3.1.0 / monitoring and Python 3.9.13 / pandas 2.3.3 / settrace. Other OS/Python combinations, configured Linux smoke execution, and CI are not yet claimed. The final Python 3.9 recheck is the recorded three-file subset, not a repeat of all seven files.
- The Python 3.9 source native-matrix recorder remains incompatible with pytest 8.4.2's handling of its unhashable `_Execution` plugin. Its zero-test/no-JUnit failure is retained, not counted as a pass or pandas defect. Direct repository-native harness recovery passed without changing installed-pack source or either original interpreter.
- The forced Python 3.14 settrace pandas-import startup timeout remains unresolved in https://github.com/microsoft/debugpy2/issues/233. Its observed `Source.__init__` stack is not a confirmed root cause, an executed historical baseline, or proof of an issue-31 inspection defect. No unrelated tracing-engine fix is claimed.
- Final uninstrumented DAP confirmation passed and temporary faulthandler instrumentation is absent, but the configured monitoring receipt does not independently observe registered hooks/callbacks.
- The original implementation and corrected-fixture checkpoints are committed; the accepted categorical correction and this final plan checkpoint still need the trusted host's final archival/commit/publication sequence. The final candidate is tested, but no final committed/pushed revision or PR identity is claimed. The earlier fatal pytest timeout still has no complete execution report.
- Current limits of host-loaded plugin evidence are recorded above; disk/source identity does not attest loaded agents/skills or debugger execution.
- Local source review is complete and the verified finding resolved; PR-preparation archival closeout, successful push/PR identity, downstream CI/review, and ready-to-merge status remain pending. Only the trusted host performs archival. Subsequent lifecycle records use the existing source PR Watcher journal and archived plan reference, not a new active plan or second lifecycle. Merge is not authorized.

## Learnings

- README now documents the delivered preview/inspection contract, limits, and directly coupled compact ExtensionDtype metadata/formatting; P08 is complete.
- pandas 3.1 string inference can turn a `None` test value into `nan`; explicit object dtype is needed for the intended `None` scalar fixture.
- Record normal-backend coverage by actual supported interpreter, not an asserted same-interpreter backend matrix. Retain the successful native receipt, corrected fixture failure, fatal-timeout report gap, and startup-stack uncertainty separately.
- Read-only inventory found installed Python 3.9.13; source-owned isolated preparation and actual settrace results are now retained, without downloading Python or modifying either original environment.
- A final character truncation does not bound intermediate dtype repr work. The categorical review finding required compact-name formatting and a small explicit dtype metadata allowlist; forbidden-repr tests with 10,000 categories and unlimited display options provide measured before/after protection.
- Keep tool-recording failures separate from native product outcomes: the Python 3.9 recorder executed zero tests, while the verified isolated interpreter successfully ran the actual repository harness directly.
- Final implementation acceptance and review do not imply archival, push/PR, CI, or merge. Preserve one tracked implementation plan through trusted-host archival and use the existing watcher journal for downstream lifecycle state.
- Keep this source plan and retained private evidence sufficient for resumption; do not duplicate it into Beads or another controller without a separate request.

## Next steps

1. **Trusted host / existing PR-preparation owner — P10:** Archive this same tracked `.github/plans/FIX_31_PANDAS_VARIABLE_PRESENTATION_PLAN.md` through the established `debugpy-pr-preparation` closeout and verify no active duplicate. Exit: retain the actual archived plan path and single-plan identity. The planner must not move/archive/delete it; readiness here does not mark archival complete.
2. **Parent / source publication owner — P11:** Complete final gates, commit the accepted dtype correction/regressions/docs and finalized archived plan, then pull-rebase, push successfully, and open the entrusted PR. Include https://github.com/microsoft/debugpy2/issues/31 in the PR description and retain the separate issue-233 limit without claiming it resolved. Exit: actual pushed revision, successful remote synchronization, PR URL, validation/limits, and archived plan path retained. Existing authorization covers these actions; do not merge.
3. **Parent / existing source PR Watcher — P12:** Hand the published PR to the source watcher for downstream attributable CI/review corrections until ready to merge. Exit: current checks, feedback disposition, readiness/blockers, and owned lifecycle state recorded in the existing watcher journal, referencing the archived plan. Do not create a new active plan, publication controller, or second monitoring lifecycle. Leave the PR unmerged.

This is the final implementation checkpoint. P02–P09 do not require reopening for routine publication/CI/review records; those records belong to the existing watcher journal. No archival, push/PR, downstream readiness, release, or merge is asserted by this editorial update.
