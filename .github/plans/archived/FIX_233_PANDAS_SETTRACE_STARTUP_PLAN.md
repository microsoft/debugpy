# Issue 233: pandas backend regression coverage and historical startup RCA

**Status:** Historical RCA accepted; implementation, local validation, source review, and W9 actual-template/preparation-readiness/trusted-host archival are complete from supplied facts. Final candidate commit/sync/validation/push/publication and W10-W13 lifecycle work remain pending; no CI, ready-to-merge, or merge completion is claimed.
**Recorded:** 2026-11-11.
**Plan writer:** `_DebugpyPlanner` only.
**Request:** Originally `MATERIALIZE`; `AUTHORITY_SOURCE: human`. Latest checkpoint: bounded `UPDATE` recording caller-supplied completed trusted-host archival and preparation readiness. No new engineering result or discovery is claimed.
**Canonical archived plan:** `.github/plans/archived/FIX_233_PANDAS_SETTRACE_STARTUP_PLAN.md`.
**Archival state:** Trusted native host staged only this exact previously untracked plan and successfully moved it with `git mv`. Supplied scoped status shows the archived plan added; filesystem checks show the former active location absent and the archived file present, with no duplicate active copy. Use only this canonical archived path for subsequent updates; do not move it or create an active replacement.

## Context

### Source and entrusted authority

- Source issue: [microsoft/debugpy2#233](https://github.com/microsoft/debugpy2/issues/233).
- Existing product correction: [PR #232](https://github.com/microsoft/debugpy2/pull/232), commit `69fb0873b8b5130435d611ebfa278c1e659214f0`, already on current main.
- Coverage change to reverse within the approved scope: [PR #235](https://github.com/microsoft/debugpy2/pull/235) removed native backend parametrization from both pandas DAP tests.
- Original entrusted request: “Handle this issue end to end in debugpy2. Investigate, implement, add tests, and validate. Commit and push, open a PR, and monitor and address CI failures and review feedback until it is ready to merge. Do not merge.”
- This plan materializes the caller's approved facts and bounded approach. The planner did not independently reproduce, investigate, implement, run checks, operate Git, or publish.

### Goal, user impact, and scope

Resolve #233 through accurate historical attribution and durable native pandas monitoring/settrace coverage. The historical failure was a timeout before the first requested DAP stop; current main already passes the meaningful journey. The remaining deliverable is regression protection, including proof of the actual selected backend, not a new product optimization.

In scope:

- Restore native `tracing_backend` parametrization for both existing pandas DAP tests.
- Add warranted engine/registered-hook assertions at the actual stopped pandas frame.
- Preserve the original program, pandas inspection/evaluation semantics, continuation/exit, normal launch/attach support, and unchanged 90-second timeout.
- Validate the changed coverage and related native path/classification and launch/attach behavior.
- Complete source review, source PR preparation/archival, authorized commit/push/publication, and persistent source PR Watcher closeout to ready-to-merge.

Out of scope:

- New Source, tracing-engine, or classifier product edits; the existing shared producer correction already resolves the selected historical failure.
- A new Source cache, relaxed assertions, settrace skips, a longer timeout, benchmarks, or an invented current failing-before bug.
- A new coordinator, discovery panel, issue pipeline, worktree, branch switch, competing reviewer/watcher, merge, auto-merge, or release.
- Pack source, version, or lock changes.

### Resume identity

| Item | Authoritative value |
| --- | --- |
| Target | `microsoft/debugpy2` |
| Worktree | `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-233-investigate-slow-pandas-import-w~~5129a036` |
| Branch / intended PR base | `heejaechang-pandas-settrace-startup` / `main` |
| Handoff HEAD | `820fdf5372ccdcee718183f94b7dbb541654972a`; caller reported clean before plan materialization |
| Private artifact root | `C:\Users\hechang\.copilot\session-state\f890cad6-7e7f-42b0-9d71-4ee608c5ce4e\files` |
| Bound policy | `native-sessions/af53a31b298647e9996b12211cca4b09/root-policy.txt`, relative to the private artifact root |
| Source-prepared native test Python | `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-a381ee88cd39578f\Scripts\python.exe` |
| Exact-report replay Python | `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\reported-environment-123f077278652333\Scripts\python.exe` |
| Observed platform | Windows 11 build 10.0.26300, AMD64, ordinary CPython 3.14.6 |
| Supported-version boundary supplied by caller | Python >=3.9; monitoring available on Python >=3.12 |

Use the selected native environment, not the automation interpreter or merely the bootstrap's requested interpreter. The native preparation receipt identifies its actual `environment.executable`. Keep the exact-report replay environment separate from the source-prepared environment.

## Acceptance Contract

1. **Observable change:** Native pandas regressions exercise both forced settrace and monitoring, verify the real selected engine/hook at a DAP stop, and retain the complete meaningful debugging journey. Describe current product behavior as already corrected by PR #232.
2. **Success criteria:**
   - [x] Pandas variables and grouped variables under forced settrace -> the original inspection/evaluation expectations pass, followed by continuation and successful exit.
   - [x] The same variables/grouping journey under available monitoring -> equivalent inspection/evaluation and continuation/exit expectations pass.
   - [x] Pandas evaluated previews under each applicable backend -> original dataframe/series and preview expectations pass.
   - [x] At the actual stopped pandas frame, observed engine and registered hook -> match the native backend selector. A selector/environment value alone is not proof.
   - [x] Both tests retain native backend parametrization, normal supported launch/attach behavior, and the unchanged 90-second timeout.
   - [x] Post-change native proof records interpreter, dependencies, selected backend, actual results, integrity/owned-cleanup evidence, and any unsupported combinations.
3. **Regression guard:**
   - [x] Preserve import-pandas-before-setup, original program statements, dataframe/series semantics, variable/preview/evaluation checks, merged categorical checks, and continuation/exit.
   - [x] Existing native path/classification and related launch/attach checks remain passing under applicable backends.
   - [x] No settrace skip, semantic reduction, timeout extension, or Source/engine/classifier product change.
   - [ ] An unavailable-monitoring fixture skip is allowed on older Python; it must not skip settrace or be reported as monitoring execution. Older-Python execution remains for downstream CI, not locally claimed.
   - [x] Repeat the current original meaningful journey without investigative instrumentation; do not substitute a tiny identity scenario for the pandas journey.
4. **Scope boundary:** Coverage restoration and accurate historical documentation only. No numerical speedup, exclusive callback/phase attribution, universal latency guarantee, or full Python/platform matrix claim.

Completed boxes record the caller-supplied post-change local evidence and preserved behavior, not historical/current baseline substitution. The changed pandas file passes six cases (three monitoring, three settrace); related native coverage passes 108 cases, including eight launch/attach backend/source-mapping cases; the separate exact-report-dependency meaningful settrace journey passes once. Local execution is Windows AMD64 CPython 3.14.6 only. Preserved fixture expansion and these related DAP cases do not establish a full pandas transport or supported-version/platform matrix. The older-Python monitoring-skip condition remains a downstream CI obligation.

## Constraints & policies

- The original task authorizes implementation, validation, commits, pushes, PR publication, and attributable CI/review repairs through ready-to-merge. It does not authorize merging.
- The designated planner alone writes this plan. Implementers supply bounded facts/operations for checkpoints; the planner does not implement, test, use Git, archive, or publish.
- Preserve the exact source issue URL and private evidence. Do not expose debugpy2 source, private paths, logs, or evidence in public debugpy outputs.
- Use the target's native regression harness and source-owned preparation/execution operations. Keep automation dependencies separate; use uv/PEP 723 and applicable source launchers/check.py rather than manual pip recovery.
- The caller established that this target is Versioneer-derived and has no project locks. Do not impose pack version/lock changes on this task. Retained PEP 723 replay locks are evidence, not target project locks to edit.
- Evidence verification is required. The supplied historical boundary/mechanism evidence is accepted for the bounded RCA. Future claims involving unobserved callback execution, ordering, timing, or competing producers need appropriate new evidence; no such stronger claim is required here.
- Use the existing source ReviewService for local judgment and source PR-preparation/publication owners for their stages. Do not create competing services or controllers.
- The trusted source PR-preparation owner has archived this exact plan through its normal sequence, before monitoring. Planner updates retain `.github/plans/archived/FIX_233_PANDAS_SETTRACE_STARTUP_PLAN.md` as the sole canonical path. Do not create an active replacement.
- Retain ownership-based process/task/session cleanup. Never infer cleanup from a count or terminate by executable name. Preserve others' files and stashes; cleanup only entrusted, creation-owned resources.
- The implementation/publication owner follows target landing requirements: quality gates, accurate issue progress/follow-up issues where necessary, commit, `git pull --rebase`, successful `git push`, and clean/up-to-date remote verification. Do not close the issue merely because an unmerged PR is ready.
- Include commit coauthor `Copilot App <223556219+Copilot@users.noreply.github.com>`.
- Monitoring uses the actual persistent source PR Watcher and its UI. No second watcher, merge, auto-merge, or release.
- Target `.github/plans/README.md` was absent at materialization; the installed pack's `.github/plans/README.md` supplies the fallback structure. No target instructions or definitions are replaced.
- Tracking is plan-only. Beads was not requested or probed; no installation-availability claim is made.

## Strategy

The following phases materialize the supplied approach; they are not new strategy discovery.

| Phase | Deliverable and verification approach |
| --- | --- |
| 0. Preserve accepted diagnosis — complete from supplied evidence | Historical native failure, monitoring control, one-file existing-fix control, exact-dependency current pass, gate PASS, and adversary SURVIVED remain linked with their limitations. No new product spike or historical rerun is required for this bounded conclusion. |
| 1. Restore coverage — complete locally | Native backend parametrization and actual engine/hook/import assertions restored in both pandas DAP tests; original program, full journey, fixture expansion, and 90-second timeout preserved. No product edits. |
| 2. Prove the changed coverage — complete locally | Smallest restored settrace case, full six-case pandas file, 108 related native cases, and separate exact-report-dependency uninstrumented journey pass. Configured Ruff/diff checks pass; environment, integrity/cleanup receipts, and matrix limits retained below. |
| 3. Obtain source review judgment — complete locally | Source ReviewService returned a full/valid single-reviewer judgment with `approval_eligible=true` and no product/test finding. Its only actionable warning, stale implementation-pending plan state, was accepted and addressed by the prior update. Optional additional panel/impact agents were not warranted; direct native coverage was performed independently. |
| 4. Prepare, archive, and publish — template/readiness/archive complete; remaining candidate/publication work pending | Trusted host checked actual tracked/common GitHub/root template locations: none exists; use Summary/Validation with the full source issue URL. This same plan is now archived at the canonical path, with no active copy. Entrusted native host/authorized owner still must commit/synchronize/validate/push/verify the final candidate and publish the PR targeting main with accurate historical wording and issue progress. |
| 5. Reach ready-to-merge without merging | Existing persistent source PR Watcher/UI tracks the published PR. Authorized repair owners address attributable CI/review feedback and retain evidence until ready-to-merge; hand off without merging or enabling auto-merge. |

## Work items

Statuses describe supplied evidence and planned work, not planner-executed engineering.

| ID | Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W1 | Historical RCA and independent challenge | Complete — supplied | Existing investigation owner | Original native settrace timeout; original monitoring pass; unchanged original journey passes with only PR #232 classifier correction; mechanism checks agree; gate PASS and adversary SURVIVED with addendum limits retained. |
| W2 | Native environment/current baseline | Complete — supplied baseline only | Existing implementation owner | Source-prepared environment and current 1-pass settrace receipt retained; exact-report pandas 3.1.0 pass kept distinct from pandas 3.1.1 preparation. |
| W3 | Authoritative plan and acceptance contract | Complete — materialized | `_DebugpyPlanner` | One issue-numbered source-of-truth plan records supplied scope, evidence, limits, acceptance, and lifecycle work. |
| W4 | Restore both pandas tests' backend coverage/identity assertions | Complete — supplied | Existing implementer | Both native `tracing_backend` fixtures restored; actual engine, registered hook, and tested-package import checked at the native pandas stop; original meaningful semantics/90-second timeout retained; only `tests/debugpy/test_pandas.py` plus this plan changed, with no product edits. |
| W5 | Focused post-change native pandas evidence | Complete — supplied local evidence | Existing implementer | Smallest restored settrace case passes once; full changed pandas file passes six cases (three monitoring, three settrace), with zero skips/errors/failures, real identity assertions, continuation/exit, and verified integrity/owned cleanup. Receipts/hashes recorded below. |
| W6 | Related native regressions and uninstrumented journey | Complete — supplied local evidence | Existing implementer | Related native selection passes 108 cases, including eight monitoring/settrace x map-first x launch/attach DAP cases; separate pandas 3.1.0 post-change original meaningful settrace journey passes once without investigative product instrumentation. Dependency/version/platform and callback-execution limits retained. |
| W7 | Configured quality gates | Complete — supplied | Existing implementer | Full configured locked-pack `check.py ruff check .` passes; `git diff --check` passes. No separate mandatory formatter gate or unrelated formatter churn; no product/pack version/lock edits. Final candidate checks remain with PR preparation. |
| W8 | Source local review and accepted-finding repairs | Complete — supplied judgment; plan warning addressed by prior update | Source ReviewService / existing implementer; `_DebugpyPlanner` for stale-plan correction | Full/valid lightweight single-reviewer result, `approval_eligible=true`, no product/test finding. Only actionable stale-plan warning accepted and addressed by the prior update; no product/test repair required. Informational historical resolution by #232 and residual evidence limits retained. |
| W9 | PR-preparation handoff, actual template, and same-plan archive | Complete — supplied template/preparation-readiness/archival facts only | Source PR-preparation owner / trusted host | Actual tracked/common GitHub/root template locations checked: absent; concise Summary/Validation with the full source issue URL selected. Host staged only this exact previously untracked plan and successfully ran `git mv` into `.github/plans/archived/FIX_233_PANDAS_SETTRACE_STARTUP_PLAN.md`; scoped status shows the archive added, former active location absent, archived file present, and no duplicate active copy. No product edits or unrelated staged files from archival. Final candidate checks remain pending under W10; no future-commit self-reference is required. |
| W10 | Final candidate commit, sync, validation, push, and repository handoff | Pending; source preparation sequence | Entrusted native host / authorized implementation/publication owner | Coauthor included; relevant changes/archive committed; pull --rebase succeeds; final candidate validation evidenced; push succeeds; clean/up-to-date remote state verified; others' work/stashes preserved. No completion claimed by the W9 archival checkpoint. |
| W11 | PR publication and accurate issue progress | Pending; source publication sequence | Existing source publication owner | Real PR targets main; body distinguishes existing product resolution from added coverage and honors evidence limits; issue progress updated without closing unmerged work; actual PR identity retained. |
| W12 | Persistent source watcher and CI/review repair | Pending; after W10-W11 | Existing source PR Watcher / authorized repair owners | Actual watcher and UI retained; attributable CI failures/review feedback addressed with evidence; PR reaches ready-to-merge without merge/auto-merge or a second controller. |
| W13 | Ready-to-merge closeout | Pending; after W12 | Existing task owner / `_DebugpyPlanner` | Final PR/check/review status, watcher handoff, residual limits/follow-ups, and owned cleanup recorded through the archived plan only. No merge or release. |

## Investigation log

### Evidence provenance

All engineering observations in this section were supplied by the caller and its prior source owners. The planner read the supplied records; it did not rerun their commands or independently attest the underlying executions. Paths below are relative to the private artifact root unless absolute.

| Supplied record | Result / anchor |
| --- | --- |
| `issue233/rca-evidence.txt` | Complete original RCA report; adversary-recorded SHA256 `d9ca967ae178d91b7a7f4f309dab6261eda8e84b0500240cdd0fec12bf1f9b02`. Read together with the adversary/addendum rather than repeating its superseded cleanup/wire wording. |
| `issue233/rca-gate.txt` | `RCA_GATE: PASS`, `block_implementation: no`; adversary-recorded SHA256 `42a4572de68d97381b90c3b52f81a4d595b367af212b24bb468eeb3369c70901`. Its requested independent challenge subsequently completed. |
| `issue233/rca-adversary.txt` | `RCA_ADVERSARY: SURVIVED`; independent archive/program/classifier checks support the bounded historical claim, with explicit EOL, environment, cleanup, and attribution qualifications. |
| `issue233/rca-addendum.txt` | Authoritative post-challenge clarification; original input packet remains unchanged. No producer/failing context/fix scope changed. |
| `issue233/native-py314-initial/environment.json` | Source preparation passed; SHA256 `975310bd69c47497c2084a38809e158bd4d9db90b52ef9d987e19f6ae902e15a`. Actual selected environment contains CPython 3.14.6, pandas 3.1.1, NumPy 2.5.4, pytest 9.2.0. Preparation alone is not native execution. |
| `issue233/baseline-settrace-current/tests.json` | Current native settrace baseline: 1 pass, integrity/cleanup verified; SHA256 `2c4cef080586ec673cc799c17c6de52d235449921d6568a38afed9f47726dad7`. Pre-change evidence only. |
| `issue233/validation-summary.txt` | Caller-supplied 2026-11-11 post-change implementation, exact native selections/receipts/hashes, quality, source-review disposition, template inspection, and readiness limitations. Basis of the bounded completion checkpoint below; not planner-run engineering. |

### Executed observations supplied by prior owners

| Case / operation | Actual supplied result and evidence |
| --- | --- |
| Historical source export | Exact `f5456e584c273ac98e89fbb3af7ad7db70384daf` exported by `git archive` into private artifact snapshots, not another Git worktree. `issue233/historical/f5456e5.zip` SHA256 `f880717eb9670b6e1aa577810eef0b40ce896878fe9a9ad14dd60ccce76c308a`; adversary verified all 327 regular files. |
| Exact-report native settrace reproduction | Original `test_pandas_variables[program-launch-settrace-False]`, original program/harness, CPython 3.14.6 / pandas 3.1.0 / NumPy 2.5.4 / pytest 9.2.0 -> unchanged 90-second timeout before first stopped event, while waiting in `Session.wait_for_stop`. ConfigurationDone/Running file retained. Fatal exit produced no final report/JUnit. See `issue233/reported-settrace/identity.json`, `fatal-pytest-output.txt`, and logs. |
| Original monitoring control | Same original meaningful pandas journey -> 1 pass, no errors/failures/skips. See `issue233/historical-monitoring/identity.json` and `junit.xml`. |
| Historical one-file existing-fix control | Same original snapshot/test/program/environment/timeout, with only `src/debugpy/server/tracing/frame_classification.py` from existing PR #232 -> original settrace case passes all inspection/evaluation/continuation assertions and exits. See `issue233/historical-single-file-control/identity.json` and `junit.xml`. |
| Independent fidelity checks | Original archive matches every file; control has exactly one changed file. Historical generated programs are identical, 653 bytes, SHA256 `ee9621da8282da91956440093127618d1050a0a493d2c1f1adc6ef0894bd6b2f`. Source, engine, tests, configuration, and harness otherwise unchanged between historical variants. |
| Exact-report current journey | Unmodified handoff HEAD with pandas 3.1.0 -> 1 pass, no errors/failures/skips, meaningful original native assertions preserved plus merged categorical checks. See `issue233/current-reported-deps-settrace/identity.json` and `junit.xml`. |
| Source-prepared current journey | Separate pandas 3.1.1 native preparation/current settrace baseline -> 1 pass with integrity/cleanup receipt above. This does not substitute for the exact-report dependency replay. |
| Actual classifier probes | Actual `Path.resolve.__code__.co_filename` uses configured uv `cpython-3.14-windows-x86_64-none` alias; canonical root uses `cpython-3.14.6-windows-x86_64-none`; both exist and are `samefile`. Original classifier: alias False, canonical True. Existing corrected/current classifier: True/True; pandas remains non-stdlib. See `classification-original.json` / `classification-corrected.json` under `issue233/` and adversary fresh-process checks. |
| Separate live current DAP identity scenario | `issue233/live-settrace-identity/run.json`, SHA256 `0746c36a46514df5fa6f2120b5f185e0e16607ba12c27d771d39b1acf3039273`, and `dap.json`: actual registered hook receiver is `SettraceEngine` at pause; alias/canonical classifications True; continue -> exit 0 -> terminate. This is separate from the pandas test. |
| Initial current selector mistake | An obsolete historical parametrized node collected zero current tests because backend parametrization had been removed. This was a selector error, not another reproduced timeout. |

The exact-report launcher and lock remain at `issue233/reported_environment.py` and `issue233/reported_environment.py.lock`. The report identifies `uv run --locked --script` replay and source native operations; retained receipts/native handoff contain full invocations. No missing command flags are reconstructed here.

### Accepted causal conclusion

- Historical wrong-output producer: `STDLIB_ROOT_STRS` initialization in `frame_classification.py` lost the configured uv stdlib alias when deriving lexical prefixes from resolved roots.
- Actual isolated classifier execution reproduces alias False/canonical True on the same physical file; PR #232 retains configured and resolved directory-bound spellings and yields True/True.
- Source inspection links the shared predicate to ordinary settrace stdlib skipping before Source construction. That is source-grounded caller linkage, not measured event counts or exclusive callback attribution.
- The unchanged original native failing boundary becomes passing with only that existing producer correction. This isolates an already-merged resolution without altering Source, engine, the original test, or its timeout.
- Current main already contains the correction and passes the exact reported dependencies. The justified remaining change is backend regression coverage/identity, not another product fix.

### Evidence interpretation and limits

- **EOL equality:** The control classifier is equal to PR #232's Git blob after CRLF-to-LF normalization, not raw blob bytes. It is raw-byte-identical to the current worktree classifier.
- **Backend transport:** Native backend flags are observed in spawned-process environments. Do not claim they are necessarily serialized as DAP launch `env` overrides. Actual hook/engine observation proves the separate current scenario's selection.
- **Execution layer:** The live scenario records registered-hook/engine observation, `backend_observation_verified=True`, and `backend_execution_verified=False`. Do not describe it as an outer-debugger callback-stack breakpoint or as the full pandas scenario.
- **Historical fatal cleanup:** Guardian registrations/kill requests and a subsequent absence lookup do not reconcile to the actual adapter/server/launcher log identities. Full creation-tree `cleanup_verified` is not attested for that fatal replay. Current passing native receipts have independent cleanup evidence; do not borrow it for the historical failure or act on historical PIDs.
- **Attribution:** Timeout-before-first-stop and behavioral recovery are observed. Import versus subsequent dataframe-construction phase, exclusive shared-consumer/callback cost, exact callback counts, CPU breakdown, speedup ratios, and universal settrace latency are not established.
- **Matrix:** Evidence so far is Windows AMD64 CPython 3.14.6 only. Python >=3.9 support and monitoring >=3.12 applicability are not proof of a completed full-version/platform matrix.
- **Credentials:** Prior owner redacted credential values from two logs and retained fatal output; original hashes/redaction scope are recorded in the `credential-redactions.json` referenced by the supplied RCA report. Do not expose retained private logs.

### Planner materialization checkpoint

- Bound the same supplied worktree/private artifacts and read the complete captured root policy; no retarget.
- Read the designated planner definition, fallback conventions, four supplied RCA records, and supplied environment receipt. Target conventions and target plan were absent before creation.
- Retained planner diagnostic at `issue233/planner-toolset-identity.json`. Disk/running-MCP observations do not prove host-loaded agent/skill content or debugger execution; export evidence was not supplied.
- Created this plan only. Engineering tests, Git, archival, publication, and watcher operations remain with their existing owners.

### Implementation, local validation, and source-review checkpoint — 2026-11-11

This checkpoint records supplied facts from `issue233/validation-summary.txt` and the bounded update request. The planner did not rerun tests/checks, inspect product code, perform RCA, use Git, delegate, or publish.

- **Identity / candidate:** Same inherited worktree, private artifacts, sole plan writer, and source issue #233. Branch remains `heejaechang-pandas-settrace-startup`, intended PR base `main`, candidate baseline HEAD `820fdf5372ccdcee718183f94b7dbb541654972a`. No retarget, new branch/worktree, or new controller. This baseline is not a claim that the uncommitted candidate is clean or published.
- **Implementation:** Only `tests/debugpy/test_pandas.py` plus this plan changed. Both existing pandas tests regained native `tracing_backend` parametrization. At their actual first user stop, assertions check the engine class, paused frame's `f_trace` callback equality for settrace or local LINE-event registration for monitoring, and loaded debugpy source path against the tested package. Original generated program/import ordering, dataframe/series/grouping/categorical behavior, variable/evaluation/previews, continuation/exit, supported fixture expansion, and 90-second timeout remain unchanged. No Source/engine/classifier change or new optimization.

| Supplied operation / exact selection | Actual result and retained evidence |
| --- | --- |
| Smallest restored settrace proof: `debugpy_native_tests`, candidate baseline revision, `require_clean=false`, same prepared-environment receipt, `backend=settrace`, `tests/debugpy/test_pandas.py::test_pandas_variables[program-launch-settrace-False]` | 1 passed, 0 skipped; native integrity/owned cleanup verified. `issue233/coverage-first-settrace/tests.json` SHA256 `bf9626201bb53d30e4cf671a0c61282ea785e8cf0ebba128f7d3f0db23da89c1`. |
| Full changed file: same native environment/revision, `require_clean=false`, `backend=default`, `tests/debugpy/test_pandas.py` | 6 passed: 3 monitoring + 3 settrace; zero skips/errors/failures. Actual engine/hook/import checks pass at each stop; native integrity/owned cleanup verified. `issue233/coverage-all-pandas/tests.json` SHA256 `2ad90e3329b4f23cb6efc43524050920e1fd480ee79bc37f83f020536b1fa8ef`; JUnit SHA256 `ff2e67b26ff67b24bab7151dd6deb074f6e8da1786655761d1fb83fe504f115c`. |
| Related native selection: same environment/revision, `require_clean=false`, `backend=default`; `tests/tests/test_frame_classification.py`; `tests/tests/test_settrace_engine.py`; `tests/tests/test_source_paths.py`; `tests/debugpy/test_source_mapping.py::test_minimal_generated_source` | 108 passed, zero skips/errors/failures; native integrity/owned cleanup verified. Includes 8 actual DAP cases: monitoring/settrace x `map_first` True/False x launch/`attach_connect(cli)`, with native engine/hook assertions. Unit selection preserves stdlib alias/directory-boundary/path-canonicalization contracts. `issue233/related-native-parity/tests.json` SHA256 `64a3e16add757c5615f44a7e3aff876265b4e7c5d778e5948fc16815aa66b055`. |
| Separate exact-report-dependency post-change journey: locked `issue233/reported_environment.py` recipe, `backend=settrace`, `tests/debugpy/test_pandas.py::test_pandas_variables[program-launch-settrace-False]` | 1 passed in isolated `reported-environment-123f077278652333`; real backend identity assertions, original 90-second limit, full meaningful inspection/continuation/exit, no investigative product instrumentation. `issue233/candidate-reported-deps-settrace/identity.json`, `junit.xml`, `result.json`, and native streams retained. Supplied full invocation is in `issue233/validation-summary.txt`; replay launcher and `.lock` remain unchanged. |
| Full configured Ruff via locked pack launcher: `uv run --no-project --no-config --no-env-file --locked --no-python-downloads --no-progress --script <pack>/check.py ruff check .`; whitespace check: `git --no-pager diff --check` | Ruff: `All checks passed!`; diff check exit 0. Caller-run checks, not planner execution. No target mandatory separate formatter gate; existing style preserved without unrelated formatter churn. |
| Source local review: `debugpy_code_review(base_ref=HEAD, include_committed=false, include_uncommitted=true, include_untracked=true, lightweight=true, output=issue233/review/local.json)` | Source ReviewService full/valid single-reviewer result; `approval_eligible=true`; no product/test behavioral finding. The only actionable warning was the stale implementation-pending plan. Accepted and addressed by this update's status, W4-W8/acceptance completion, checkpoint, and pending-only next steps. Informational note agrees historical producer already fixed by PR #232. This is local source judgment, not a GitHub PR approval or downstream CI result. |
| Target PR-template inspection, supplied by caller | No template found in tracked/common `.github` and root locations. Use concise Summary/Validation with full source URL `https://github.com/microsoft/debugpy2/issues/233`, accurate historical attribution, and scoped validation results. |

**Environment and evidence limits retained:**

- Source-prepared native environment: Windows AMD64, ordinary CPython 3.14.6 / pandas 3.1.1 / NumPy 2.5.4 / pytest 9.2.0. Separate exact-report replay: CPython 3.14.6 / pandas 3.1.0 / NumPy 2.5.4 / pytest 9.2.0. These environments/results are not interchangeable.
- Actual native engine/hook/import assertions establish the locally observed registered backend at meaningful stops. The full-file and related native receipts still report `backend_execution_verified=false`; do not turn registered-hook observations into an outer callback-stack breakpoint claim.
- Preserve `RCA_GATE: PASS`, `RCA_ADVERSARY: SURVIVED`, and the addendum. Existing PR #232 resolves the historical failure; no current failing-before case, new product resolution, numerical speedup, phase-exclusive attribution, or universal callback/latency claim is invented.
- The historical fatal replay's creation-tree cleanup identity caveat remains unresolved. New passing source-native operations have verified owned cleanup; that does not retrospectively attest the fatal replay.
- Local evidence is Windows AMD64 py314 only. No full supported matrix, editor/manual journey, injection/native-binary, or release claim. Other configured CI cells and older-Python unavailable-monitoring behavior remain downstream.
- No extra review panel or optional impact/coverage agent was warranted for this scoped test-only change. Direct native coverage was performed independently of source review. No performance comparison is needed or claimed for the coverage-only deliverable.
- **Handoff, updated by the supplied archival checkpoint below:** Implementation/local native/quality validation/source review remain complete, including the stale-plan repair recorded by the prior update. W9 actual-template/preparation-readiness/archival is now complete. W10-W13 remain pending: final candidate commit/sync/validation/push/PR-to-main work by the entrusted native host, followed by source-watcher CI/review and ready-to-merge closeout. Only `.github/plans/archived/FIX_233_PANDAS_SETTRACE_STARTUP_PLAN.md` is used. No future-commit self-reference is required; this planner does not archive, stage, use Git, publish, or start a watcher.

### Trusted-host archival and preparation-readiness checkpoint — 2026-11-11

This checkpoint records only the bounded caller-supplied archival/preparation facts. No new engineering result, test execution, source-review judgment, Git operation, delegation, or publication was performed by the planner.

- **Identity:** Same inherited bound target/worktree/private artifacts, source issue #233, branch `heejaechang-pandas-settrace-startup`, base `main`, and current HEAD `820fdf5372ccdcee718183f94b7dbb541654972a`. `_DebugpyPlanner` remains the sole plan writer; no retarget.
- **Completed host archival:** Trusted native host staged only this exact previously untracked plan, then successfully ran `git mv` into `.github/plans/archived/FIX_233_PANDAS_SETTRACE_STARTUP_PLAN.md`. Supplied scoped Git status shows the archived plan added. Filesystem check: former active location `False`, archived location `True`; no duplicate active copy. The archival operation made no product edits and staged no unrelated files.
- **Template/readiness:** Actual target template inspection covered tracked/common GitHub/root locations and found no PR template. Use Summary/Validation with `https://github.com/microsoft/debugpy2/issues/233`. Direct local acceptance/quality/source-review judgment remains complete as previously recorded; the only remaining review warning, stale plan status, was addressed by the prior update. No new validation or review result is claimed.
- **W9 disposition:** Actual-template, preparation-readiness, and same-plan archival exit criteria are complete from supplied facts. The canonical archived path above is the only plan path; do not move it or create an active replacement. No future-commit self-reference is required.
- **Remaining lifecycle:** Publication has not occurred. Final candidate commit, `git pull --rebase`, validation, push, PR to `main`, and source-watcher CI/review through ready-to-merge remain pending under W10-W13. Archival is not evidence of commit/publication/CI/merge readiness. No merge, auto-merge, or release is authorized.

## Decisions

Dates below are recording dates for supplied decisions, not invented execution timestamps.

| Recorded | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-11 | Accept bounded historical RCA with gate PASS and adversary SURVIVED. | Faithful original native failure, unchanged one-file existing-fix control, actual classifier observations, and independent fidelity checks; addendum preserves limitations. |
| 2026-11-11 | No new Source/engine/classifier patch or product spike. | Existing PR #232 already resolves the selected historical failure; current meaningful exact-dependency journey passes. |
| 2026-11-11 | Restore native backend coverage removed from both pandas tests and verify actual engine/hook at pause. | Caller-selected bounded implementation provides durable regression protection rather than merely setting a flag. |
| 2026-11-11 | Preserve original semantics and 90-second timeout; do not skip settrace. | A weakened journey or timeout change would discard the evidence boundary and acceptance contract. |
| 2026-11-11 | Preserve distinct historical/current, exact-report/source-prepared, and DAP/mechanism/registered-hook evidence. | Avoid source/environment substitution and overclaiming callback execution or performance. |
| 2026-11-11 | One plan writer, same artifact through archive, existing source review/preparation/watcher owners. | Original lifecycle and permissions remain intact without a competing controller. |
| 2026-11-11 | Publish/repair to ready-to-merge; do not merge. | Explicit entrusted user request. |
| 2026-11-11 | No pack version/lock edits; retain target Versioneer conventions. | Caller-established target requirements; no delivered pack change. |
| 2026-11-11 | Mark W4-W8 and corresponding local acceptance/regression criteria complete; ready for PR preparation only. | Caller-supplied post-change six-case pandas proof, 108 related cases, exact-report-dependency journey, configured quality gates, and source local judgment. Older-Python/matrix/CI and lifecycle work remain pending. |
| 2026-11-11 | Accept and address source review's stale implementation-pending plan warning in this bounded update. | `issue233/review/local.json` is full/valid and `approval_eligible=true`, with no product/test finding. No second panel or optional impact agent warranted; direct native coverage independently retained. |
| 2026-11-11 | Use `.github/plans/archived/FIX_233_PANDAS_SETTRACE_STARTUP_PLAN.md` as the sole canonical path after completed trusted-host archival; W9 template/readiness/archive complete. | Caller supplied successful staging of only this exact plan, `git mv`, archived-added status, and absent-active/present-archived filesystem checks with no duplicate. No planner Git/move/archive/delete/staging, active replacement, or future-commit self-reference. Final candidate commit/pull --rebase/validation/push/PR/source-watcher work remains pending and entrusted; merge remains prohibited. |

## Risks / unknowns

| Item | Current state / handling within approved scope |
| --- | --- |
| Post-change backend coverage | Implemented and locally validated: six pandas cases pass on both backends, plus the smallest settrace proof, 108 related cases, and separate exact-report-dependency journey. Receipts above are post-change evidence; historical/baseline records remain distinct. |
| Backend assertions at the meaningful stop | Actual engine/hook/import checks pass in native pandas stops. Registered-backend observations do not change the outer receipts' `backend_execution_verified=false` or establish universal callback execution. |
| Broader supported matrix | Only Windows py314 has supplied execution evidence. Other configured cells and older-Python unavailable-monitoring behavior remain for CI; no full-matrix or editor/injection/release validation claim. |
| Historical fatal cleanup | Explicitly unverified creation-tree reconciliation; retained as an evidence limitation, not invented successful cleanup. |
| Stronger performance or callback claims | Unmeasured and outside this implementation contract; no such claim is needed to proceed. |
| Future CI/review results | Local source review is complete, including its accepted stale-plan finding. Published-PR checks, GitHub review feedback/resolution, watcher state, and ready-to-merge status remain unknown/pending; no PR identity or lifecycle readiness is fabricated. |
| Archive pointer | Resolved from supplied host facts: `.github/plans/archived/FIX_233_PANDAS_SETTRACE_STARTUP_PLAN.md` is the sole canonical plan. Staging/move succeeded, archived-added status retained by host, and no-active-copy check passed. Later updates use only this archived path; no active replacement. |
| Environment drift / interpreter substitution | Retain selected native environment and exact-report lock/identities; do not silently substitute source-prepared pandas 3.1.1 for report pandas 3.1.0. |

No additional producer-RCA disproof is outstanding for the approved coverage-only scope. Implementation, local native/quality validation, source review, and W9 actual-template/preparation-readiness/same-plan archival are complete from supplied facts. Final candidate commit/sync/validation/push/publication, downstream CI/review monitoring/repair, and ready-to-merge closeout remain outstanding. Merge is prohibited.

## Learnings

Caller-supplied lessons to preserve in the PR/handoff and relevant existing checkpoints:

- A lexical stdlib predicate needs configured alias spellings as well as resolved roots; resolving the same file correctly downstream does not repair a lost producer prefix.
- A same-source/environment one-file control can establish historical resolution without inventing a current failing-before bug or a new product patch.
- Native backend parametrization must be retained, and real engine/hook identity at the meaningful stop is stronger than an environment selector alone.
- Complete original program/inspection/continuation behavior and unchanged timeout matter; a tiny standalone identity probe is supporting evidence, not a replacement regression.
- Distinguish EOL-normalized code equality from raw hashes, inherited environment from serialized DAP fields, and registered-hook observation from callback-stack execution.
- Cleanup attestation belongs to actual creation records and each run's receipts, not unrelated passing runs or historical PID assumptions.

These are retained lessons, not authorization for unrelated documentation/skill/pack edits.

## Next steps

1. **Entrusted native host / authorized implementation/publication owner — W10:** Commit the scoped test change and canonical archived plan with required coauthor, synchronize via `git pull --rebase`, validate the final candidate, push, and verify repository handoff. **Exit:** final candidate validation evidenced, successful push, and clean/up-to-date remote state, with others' work/stashes preserved; actual results retained. Do not repeat archival or require a future-commit self-reference.
2. **Existing source publication owner / entrusted native host — W11:** Publish the real PR to `main` and accurately update issue progress. No target template was found; use concise Summary/Validation with `https://github.com/microsoft/debugpy2/issues/233`, existing product resolution by #232, new coverage, exact local results, and remaining CI limits. **Exit:** actual PR identity retained and issue progress accurate, without closing unmerged work.
3. **Existing persistent source PR Watcher / authorized repair owners — W12:** Monitor in the real source UI and address attributable CI/review feedback under the original task permissions. **Exit:** actual downstream checks/review status and repairs evidenced to ready-to-merge; no second controller, merge, or auto-merge.
4. **Existing task owner / `_DebugpyPlanner` — W13:** Record final PR/check/review status, watcher handoff, residual limits/follow-ups, and owned cleanup through the archived plan only. **Exit:** evidenced ready-to-merge handoff without merge or release; do not recreate an active plan.
