# Issue 110: non-functional TODO comment cleanup

## Context

- **Issue:** microsoft/debugpy2#110 — https://github.com/microsoft/debugpy2/issues/110
- **Kind:** feature; non-functional source cleanup.
- **Goal:** Resolve the issue's 14 stale, misleading, or speculative TODOs in exactly 11 existing source files without changing debugger behavior.
- **User impact:** Source comments and docstrings describe current behavior and supported constraints rather than obsolete or speculative work. Runtime behavior remains unchanged.
- **Authority:** `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: approved_handoff`. The supplied authority is the entrusted developer kickoff selecting issue 110 and its approved technical decisions and facts. No strategy discovery is authorized or needed.
- **Original user instruction, verbatim:** "alright, crate nested sessions for each issues and use plugin to fix them". The approved kickoff selected issue 110 only for this session; four other issue sessions are independent.
- **Lifecycle scope:** The parent owns direct implementation, evidence, direct diff review, completion archival, and authorized local commit/push. No PR creation, issue closure, merge, or release is authorized.
- **Current status:** Implementation, structural/TODO proof, focused native validation, direct acceptance review, and trusted-host archival are complete (W3–W7) as of the supplied 2026-11-10 precommit checkpoint. This archived file is the sole authoritative plan. Only W8, the entrusted host Git transaction and synchronized handoff, remains pending. No PR creation is authorized; issue 110 stays open.

### Resume identity and ownership

| Field | Supplied value |
| --- | --- |
| App project ID (metadata only) | `7dac73d5-cf22-43ec-b55c-c8795a818978` |
| Own native CLI session | `8e57c609-27bf-4fe5-9b72-f202fb796930` |
| Branch | `heejaechang-todo-comment-cleanup` |
| Selected base | `main` |
| Issue repository | `microsoft/debugpy2` |
| Worktree | `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-110-clean-up-stale-misleading-and-speculativ-eb49c9` |
| Private artifacts | `C:\Users\hechang\.copilot\session-state\8e57c609-27bf-4fe5-9b72-f202fb796930\files` |
| Initial clean / current precommit HEAD | `7b947c3066d527faafabb07cc4834b335b9009a1` |
| Initial upstream | None |
| Sole authoritative archived `PLAN_PATH` | `.github/plans/archived/FIX_110_TODO_COMMENT_CLEANUP_PLAN.md` |
| Plan writer | `_DebugpyPlanner`; this is the single continuing designated writer |
| Implementation/evidence owner | Parent `DebugpyCode` |
| Final archival/Git owner | Parent trusted host |

This archived file is the sole source of truth. Bounded follow-ups address this archived `PLAN_PATH`; do not recreate the former active file. The earlier materialization refused an erroneous count of 12 files; the correct count is 11, and no plan existed before this materialization. The host rejected the subsequent same-agent follow-up because synchronous agents cannot receive follow-ups. This continuation does not introduce a parallel writer, strategy owner, or controller.

## Constraints & policies

- Limit source edits to the 11 caller-verified paths below: comments/docstrings and deletion of the specifically approved obsolete no-op, unreachable, and commented sketches. The plan is an additional tracking artifact, not a twelfth source file.
- Do not change transport buffering, filtering/visibility policy, startup sequencing, tracing, logging/finalization, inspection behavior, registry behavior, supported Python versions, syntax conventions, or dependencies.
- Keep override TODOs and unrelated TODOs untouched. Issues 191 and 192 are out of scope.
- Keep Python 3.9 compatibility, existing conditionals/types, `dis.findlinestarts`, and current dependency boundaries. Do not introduce match/case, PEP 695 syntax, `Self`, or other syntax modernization.
- Only the exact reviewed dead executable nodes and the unused import described below may disappear. All other executable AST must remain identical to the initial HEAD after excluding docstrings.
- Use the target's existing native regression harness. Record actual interpreter, platform, selected tracing backend, results, and remaining coverage limits; monitoring availability alone is not backend execution or parity evidence.
- This is a non-functional task: do not fabricate failing-before behavior, a new regression, debugger execution, or a full-matrix claim. Debugger inspection is not selected unless actual evidence requires it.
- The inherited native binding is for this exact worktree, private artifact directory, issue repository, installed pack root, and selected debugger `target_python` recorded here. These are the same existing roots and interpreter, not a retarget, new bootstrap, default interpreter, or separate controller. Preserve the three interpreter roles below and the explicit selected `target_python` in any standard same-context input. Do not substitute another checkout, restart tooling, patch the pack, or start a second controller.
- No pack deliverable changes are selected. The pack version/lock/manifest rule does not authorize target version or dependency changes.
- The planner only writes this plan. It does not implement, run tests, operate Git, publish, invoke children, perform discovery, or perform RCA.
- Completion/archive and Git work remain with the parent under the original task's permissions. The `Copilot-Session` trailer must use this host's own native CLI session `8e57c609-27bf-4fe5-9b72-f202fb796930`, not the app project metadata ID or the coordinating parent's ID. Do not invent an alias.
- Preserve private source/evidence boundaries and creation-owned cleanup. Do not treat preparation receipts, issue text, or successful comparison as expanded lifecycle authority.

### Required commit trailers

The commit message must end with these exact trailers, each on its own final message line:

```text
Co-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>
Copilot-Session: 8e57c609-27bf-4fe5-9b72-f202fb796930
```

The plan must not name its own future commit or trigger a metadata-only follow-up commit.

## Acceptance Contract

1. **Observable change:** All 14 scoped TODOs are resolved and the remaining explanatory comments/docstrings describe current behavior and constraints. Debugger behavior does not change.
2. **Success criteria:**
   - [x] Resolve the 14 scoped TODO comments across exactly the 11 existing source paths in the inventory below.
   - [x] Replace or remove stale/speculative explanations consistently with the approved decisions; make no unsupported buffering or performance claim.
   - [x] Remove only the reviewed no-op hiding block, its obsolete commented sketch and unused import, the unreachable start-request return, and the obsolete commented logging assignment.
   - [x] Structural comparison against initial HEAD allows only those exact executable-node/import deletions and docstring changes; all remaining executable AST is identical.
   - [x] All changed source files parse under Python 3.9 grammar using `feature_version=(3, 9)`.
   - [x] Comparing remaining TODO comments proves exactly 14 scoped removals and no unrelated TODO/override changes.
   - [x] `git diff --check` passes.
   - [x] Focused existing native API-wrapper/start/configuration, frame-classification, thread-registry, and small startup-integration selections pass, with actual selection/backend/results retained.
3. **Regression guard:**
   - [x] Transport construction, locking, and shutdown are unchanged.
   - [x] Startup acknowledgement, initialized notification, deferred client response, and configuration completion sequencing are unchanged.
   - [x] Existing internal-frame classification and debugger-thread marking/filtering are unchanged.
   - [x] Shared registry return behavior, existing type annotations/conditionals, line-table handling, and per-code-object caching are unchanged.
   - [x] Logging lambdas, the `nop` closure, atexit disable callback, and common logger formatting gate are unchanged; no claim that all logging overhead is removed.
4. **Scope boundary:** Comments/docstrings and the explicitly approved dead-code/import deletions only. No behavioral feature work, syntax modernization, dependency/Python-support change, unrelated TODO work, issue 191/192 work, PR creation, issue closure, merge, or release.

## Strategy

### Approved scope inventory

The following paths and counts are caller-verified current scope, relative to `src/debugpy`. They are not new planner-discovered fix locations. The implementer remains responsible for confirming the current checkout matches the supplied evidence; old issue line numbers have shifted.

| Existing source path | Scoped TODOs | Approved outcome |
| --- | ---: | --- |
| `common/messaging.py` | 1 | Remove the unsupported buffering/performance paragraph only; transport behavior remains unchanged. |
| `common/util.py` | 1 | Consolidate the portable line-table constraint at `contains_line`; clarify the scope of `DEBUGPY_TRACE_DEBUGPY` in relevant docstrings. |
| `server/api.py` | 1 | Remove the reviewed no-op hiding block, obsolete commented sketch, and its unused import; retain real hiding behavior elsewhere. |
| `server/adapters/_core.py` | 1 | Correct the startup-response ownership explanation and delete only the unreachable return. |
| `server/adapters/_breakpoints.py` | 1 | Describe actual `dis.findlinestarts` use and per-code-object caching without speculative performance claims. |
| `server/eval.py` | 2 | Remove optional type-alias/`Self` reminders; clarify shared-registry semantics while retaining the current return annotation. |
| `server/inspect/repr.py` | 2 | Remove optional alias/match reminders without changing implementation. |
| `server/inspect/children.py` | 1 | Remove the optional match reminder without changing implementation. |
| `server/adapters/_inspection.py` | 1 | Remove the optional match reminder without changing implementation. |
| `server/tracing/settrace_engine.py` | 1 | Remove the optional match reminder without changing implementation. |
| `server/tracing/tracer.py` | 2 | Remove the obsolete commented logging assignment and optional match reminder; retain logging/finalization behavior. |
| **Total** | **14** | **Exactly 11 existing source files.** |

### Approved technical decisions

- **Startup ownership:** The server start handler sends `initialized` and returns an acknowledgement; the following `messaging.NO_RESPONSE` return is unreachable. The adapter synchronously awaits internal launch/attach acknowledgement, defers the client-facing response, and responds during `configurationDone`. Correct the ownership explanation and remove the unreachable return, not the sequencing.
- **Hiding:** The `_starts_debugging` hiding block only calls an environment-membership helper and performs no action. Remove that block, the commented `dont_trace_*` sketch, and its unused import. Real hiding remains in frame classification and debugger-thread marking/filtering. Clarify that `DEBUGPY_TRACE_DEBUGPY` gates thread marking, not general internal-frame classification.
- **Line tables and Python support:** `co_lines` debuted in Python 3.10, not 3.11. The supplied selected-interpreter probe confirms that `dis.findlinestarts` uses it there. Keep the portable API, document actual caching, and consolidate the compatibility constraint rather than proposing a new implementation.
- **Typing/inspection:** Remove the scoped optional match/case, PEP 695, and `Self` reminders. `VariableContainer.get` returns from a shared registry, not necessarily the calling subclass; retain its `VariableContainer`-or-`None` annotation and clarify that behavior.
- **Transport:** Remove only the unsupported buffering/performance paragraph. The unbuffered binary socket file, locking, and shutdown remain untouched.
- **Logging:** Remove only `tracer.Log`'s obsolete commented assignment disabling debug output. Its logging lambdas, `nop` closure, atexit disable callback, and the common formatting gate remain unchanged.

### Approved phases and verification

Phases 1–4 and the archival portion of phase 5 are complete per the implementation/validation checkpoint below. Only the phase 5 Git transaction and handoff remain with the trusted host.

1. **One coherent surgical patch — parent `DebugpyCode`:** Apply the approved comment/docstring cleanup and exact dead-node/import deletions across the inventory, without expanding scope.
2. **Direct structural proof — parent `DebugpyCode`:** Run `git diff --check`; retain an artifact-only AST comparison against the initial HEAD using Python 3.9 grammar and the exact approved deletion allowlist; compare remaining TODO comments. Verification helpers/results belong in private artifacts, not additional target source files.
3. **Focused native proof — parent `DebugpyCode`:** Use source `debugpy_native_tests` with the retained environment receipt and `require_clean=false`. Select existing focused API-wrapper/start/configuration tests, frame-classification/thread-registry coverage, and a small startup-integration selection. Record actual test selectors, interpreter, backend, and results. No full matrix or investigative instrumentation is preselected.
4. **Acceptance checkpoint — parent supplies facts, planner records:** Parent directly reviews the diff against the contract and sends one bounded `UPDATE` with actual outcomes, evidence, limits, and status changes. Optional additional source review is not selected merely because 11 comment files are involved.
5. **Completion/archive and authorized Git closeout — parent trusted host:** The host archived this same plan at the sole `PLAN_PATH` above and verified no active duplicate; this bounded archived-path update records that completion before commit/push. Remaining work is the selected commit including this update, `git pull --rebase origin main`, successful push with upstream on `heejaechang-todo-comment-cleanup`, post-commit source-identity match against the retained tested-source snapshot, clean synchronized status, and final handoff. Use the exact required trailers above with the own native CLI session ID. No PR lifecycle is selected. Do not add a future commit identity to the plan or create a metadata-only follow-up commit.

## Work items

| ID | Status | Owner | Deliverable / exit criteria |
| --- | --- | --- | --- |
| W1 — Scope and preparation | Complete per supplied handoff | Parent `DebugpyCode` | Issue read; exact 14-TODO/11-file scope and approved decisions retained; binding, identity, requirements, source-import, and isolated test-environment receipts recorded below. This is not test execution proof. |
| W2 — Authoritative plan | Complete | `_DebugpyPlanner` | This single issue-numbered plan records approved scope, acceptance, evidence, ownership, limits, and next work; no discovery or implementation performed. |
| W3 — Surgical implementation | Complete per supplied evidence | Parent `DebugpyCode` | All 14 scoped TODOs resolved across the exact 11-file inventory; only the approved no-op block, unused import, and unreachable return are executable deletions. |
| W4 — Structural verification | Complete per supplied evidence | Parent `DebugpyCode` | Final static proof passed against initial HEAD: Python 3.9 grammar, executable AST allowlist, 14 scoped TODO removals, and all other TODO comments preserved. Final diff check and repository Ruff E/F checks passed. |
| W5 — Focused native verification | Complete per supplied evidence | Parent `DebugpyCode` | Final source receipts record 95 + 2 passing cases with no failures/errors/skips on Windows CPython 3.13.12, backend `default`; execution-verification and matrix limits retained below. |
| W6 — Direct acceptance review and checkpoint | Complete | Parent `DebugpyCode`; `_DebugpyPlanner` records supplied facts | Parent directly reviewed the complete source diff against the contract; no unapproved executable changes or actionable findings remain. This bounded update records the supplied completed evidence; no additional review owner or new product tests are selected. |
| W7 — Completion archival | Complete per supplied trusted-host evidence | Parent trusted host | Exact-plan `git add` then `git mv` succeeded with exit 0; archived file exists and former active file does not. `archive-110.log` and passing cached diff check retained. This same writer records the facts only in this archived plan. |
| W8 — Authorized commit/push and handoff | Pending at this precommit checkpoint | Parent trusted host | Complete the selected commit including this update with the exact own-native-CLI trailers, explicit pull/rebase from `origin main`, successful upstream push on the owned branch, post-commit tested-source identity match, clean synchronized status, and final handoff; no PR, issue closure, merge, or release. No future-commit entry or metadata-only follow-up commit. |

## Investigation log

### Supplied checkpoint, recorded 2026-11-10

The following are caller-supplied historical preparation results and observations, not operations rerun by the planner. Original command timestamps were not supplied. Native execution had not occurred at this preparation checkpoint; the later implementation/validation checkpoint below supersedes its pending state.

| Observation / operation | Actual supplied result and limit |
| --- | --- |
| Full `gh issue view 110 --repo microsoft/debugpy2 --json number,title,body,comments,assignees,labels,state,url` | Issue OPEN; sole assignee `heejaechang`; no comments/images. Artifact index API succeeded and was empty. Older superseded child issues do not establish implementation. |
| Native binding and policy | Real `debugpy_bind_session` bound the exact worktree and private artifact root to the installed pack. Full fresh policy was read. Binding is inherited, not retargeted by this task. |
| Initial toolset identity attempt | Failed with `Toolset content changed during identity capture`; retained. The cause of the change is unknown. |
| Same-binding identity retry | `identity-110-retry` succeeded. Current-source fingerprint matched disk-at-import in the drift report. Host-loaded prompt definitions remain unknown; no atomic snapshot claim and no export supplied. |
| Pack search | A later `search_files` failed exactly `git grep exited with code 128: fatal: not a git repository (or any of the parent directories): .git`. Root-qualified `read_file` works. No tooling patch, restart, or second controller was selected. |
| Requirements/support capture | `debugpy_requirements` confirms Python >=3.9; `tox.ini` declares 3.9 through 3.15, and CI includes 3.9/3.15. This does not claim all combinations were exercised. |
| Selected debugger identity | CPython 3.13.12 / Windows AMD64, monitoring available. Real source-import identity from this exact worktree/revision passed as `target-identity-110`; not DAP execution proof. |
| Initial selected-interpreter pytest import | Failed with `ModuleNotFoundError`. |
| Native test-environment preparation | `debugpy_test_environment` passed using `C:\Users\hechang\.local\bin\uv.exe` and isolated locked PEP 723 target requirements. Prepared Python 3.13.12 / pytest 9.2.0 is separate from debugger and automation environments. Original environments and requirements remained unchanged; owned cleanup verified. Native tests have not run. |
| Source scope/mechanism reads | All 14 TODOs in all 11 paths were located/read. Startup, hiding, line-table, shared-registry, and logging observations support the approved non-functional decisions above. The selected-interpreter line-table probe confirmed `dis.findlinestarts` uses `co_lines` there. No failing-before debugger behavior is claimed. |
| Earlier planner attempts | Initial count error was 12 rather than 11; refusal created no plan. Same-agent follow-up was host-rejected for a synchronous agent. This task continues designated write ownership only. |

### Retained evidence and environment references

All relative artifact references below are under the private artifact root in Context. Digests are supplied facts, not hashes recomputed by this planner.

| Evidence | Reference / supplied identity |
| --- | --- |
| Captured policy | `native-sessions\1f499d5d5815499d9b2f48be6a2b2f2a\root-policy.txt`; SHA256 `204989d98a6c4034041846a4c7b1bbd75dbeff30ac12e7cb5f76561b3d8e18ff` |
| Installed pack root | `C:\Users\hechang\.copilot\installed-plugins\_direct\debugpy-eng-0.2.39-plugin-8b84e370` |
| Identity retry | Capture name `identity-110-retry`; artifact SHA256 `24e23a419e98dc857800253e7d2c82e38be571cb3e32c145aaec9f874fc25993` |
| Current-source fingerprint | `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`; matched disk-at-import in the supplied report |
| Installed-copy fingerprint | `3e3d2f08aba0626af88f48c7ddf0c0519c7fda924396523077bc01f95c9d7536` |
| Running MCP evidence | PID `63800`; module receipt `5eacd55bde2eecd4fa7190fb93be6dc320db0016427b463e800e080cef494647` |
| Requirements | `requirements-110\requirements.json`; SHA256 `bc004c3144d8c128d6018a462f1e7fed8e72832418122580c2de8533b6fd2d77` |
| Selected debugger Python (`target_python`) | `C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe` |
| Bound automation Python | `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\run-db654ddf228a1d01\Scripts\python.exe` |
| Actual isolated test Python | `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-2f5d65cf8bc93883\Scripts\python.exe` |
| Target source-import identity | Capture name `target-identity-110`; source-import success only |
| Prepared native-test environment | `native-env-110\environment.json`; SHA256 `29d95ae46c3967858593fd29128bd3647ee9d5bff5c0553606246b5a0b03a8d7` |

### Planner materialization

On 2026-11-10, the planner read the inherited captured policy, the installed planner definition, and the pack `.github/plans/README.md`. The caller reports that the target has root `AGENTS.md` only and no plan README, so the pack plan conventions apply. Only this plan was written. No source investigation, implementation, tests, Git, publication, children, or discovery was performed by the planner.

### Implementation and validation checkpoint — 2026-11-10

This checkpoint records supplied completed evidence, not checks rerun by the planner. W3–W7 are complete, including the trusted-host archival recorded below; only the entrusted host Git transaction remains pending. Earlier failed operations remain historical evidence, not current product blockers.

- **Final source scope:** One surgical patch covers exactly the approved 11 Python source files and resolves all 14 scoped TODOs. Comments now explain internal acknowledgement versus deferred client response, thread marking versus frame filtering, portable line-table behavior and actual breakpoint caching, and shared-registry semantics. Optional modernization reminders, the speculative socket-performance paragraph, and the obsolete commented debug-disable assignment are removed. No buffering, filtering, startup-order, tracing/logging/finalization, inspection, registry, Python/dependency, or override behavior was introduced.
- **Exact executable allowance:** Only the side-effect-free hiding `if`/`pass` block and its unused import in `server/api.py`, and the unreachable return after the server start handler's unconditional acknowledgement return, were deleted. Source review confirmed that the helper merely reads environment membership and `util` is already imported; real frame/thread hiding remains intact. Logging `nop`/atexit closure, logging calls, socket construction/cleanup, and all conditionals/types remain intact.
- **Structural/TODO proof:** Private artifact-only `verify_issue_110.py` compared all 11 changed source paths against initial HEAD `7b947c3066d527faafabb07cc4834b335b9009a1`. `static-proof-110-final.json` reports **passed**: exactly 14 scoped TODO removals, all other TODO comments preserved, Python 3.9 grammar accepted, and all executable AST identical excluding docstrings and the exact three allowed dead-node/import deletions. The helper is not a shipped test or source feature.
- **Diff/lint:** Final `git diff --check` passed. Existing repository Ruff E/F rules passed on all 11 changed source files using `uv tool run` with the selected Python and isolated Ruff 0.17.3 after an actual missing-Ruff failure. Evidence: `ruff-110-final.log`. No unrelated formatting or lint fixes were made.

| Final native operation | Supplied outcome / retained evidence |
| --- | --- |
| Focused API/adapter/frame/startup selection | `native-tests-110-final\tests.json`, SHA256 `4333510ff8e13405135e3b9214d8de747a00b3c307a3b57c69531319e20125af`: **95 passed, 0 failed, 0 errors, 0 skipped**. JUnit SHA256 `7ba6fa9bf5ea706bcb71d78d49a91bd408280137f00fbab653cf7c0ea26556b9`. The report retains the exact 10 selectors: API listen/connect/second-start guards, configuration waiting/startup options/gui rejection, full existing adapter-client and frame-classification unit modules, and four existing real startup-configuration attach integrations. This run used the final source after restoring the standard blank line at the `Log` class boundary. |
| Focused thread hiding/registry selection | `native-hiding-110\tests.json`, SHA256 `81ac685fd608e0b4a4585579c6694b9fc0d35ce5d928892f31aad8d7d550e47f`: **2 passed, 0 failed, 0 errors, 0 skipped**. JUnit SHA256 `097644e8e6b51fe6c21d1ecc528d576c847b3cf144cccb9b138c19fd5eb05df7`. Selectors: `tests\tests\test_thread_registry.py::test_hidden_thread_startup_placeholder_is_removed` and `tests\tests\test_thread_registry.py::test_monitoring_hidden_thread_teardown_while_logging_lock_is_owned`. |

- **Execution identity and limits:** Both final source `debugpy_native_tests` operations used prepared environment `native-env-110\environment.json`, SHA256 `29d95ae46c3967858593fd29128bd3647ee9d5bff5c0553606246b5a0b03a8d7`, CPython 3.13.12 / Windows AMD64, `backend=default`, and `require_clean=false` at the initial revision with selected dirty candidate source. Result integrity and creation-owned cleanup were verified. The native tool reports `backend_execution_verified=false`; there is no independent monitoring/settrace parity claim, full-suite/matrix claim, or Python 3.9 runtime execution. Python 3.9 support was checked structurally. Final focused coverage is **95 + 2 passing cases**; an earlier 95-case run before the whitespace-only adjustment is retained separately and is not additional coverage.
- **Final tested-source identity:** Both final native reports have identical preflight and postflight package `source_snapshot.sha256` values: `fb005e03af838247530f80ac80cf4017c0909fc3d3651ad7cc2d6632e7fdb4eb`. Native actor commands also carried this exact `--expected-snapshot`. Private `native-source-summary-110.json` retains full commands, the actual isolated test Python, receipt hashes, and **97 unique final passing cases**. This identifies the actual tested package source, not a whole-toolset/engine attestation. Source and tests are unchanged since the final native runs, Ruff 0.17.3 check, and static 14-TODO/11-file/Python-3.9-grammar/AST proof; no additional validation was requested or performed by the planner.
- **Direct acceptance:** Parent `DebugpyCode` reviewed the complete source diff against the contract; no unapproved executable changes or actionable findings remain. No additional review owner is selected, and unchanged behavior needs no new product tests beyond the focused existing guards and structural proof. No in-scope follow-up work remains.
- **Trusted-host archival:** Native `debugpy-dev` `run_shell` performed `git add` only on the exact formerly untracked `.github/plans/FIX_110_TODO_COMMENT_CLEANUP_PLAN.md`, then `git mv` to `.github/plans/archived/FIX_110_TODO_COMMENT_CLEANUP_PLAN.md`; exit code **0**. Reported scoped Git status was `A .github/plans/archived/FIX_110_TODO_COMMENT_CLEANUP_PLAN.md`. Filesystem verification reported `active_plan_exists=false` and `archived_plan_exists=true`; `git diff --cached --check` passed. Evidence: `archive-110.log`. No source edits accompanied archival. This bounded update changes only the sole authoritative archived plan.
- **Pre-closeout Git facts:** Branch remains `heejaechang-todo-comment-cleanup`, with initial/current precommit HEAD `7b947c3066d527faafabb07cc4834b335b9009a1` and selected base `main`. The last successful `git fetch --quiet --prune origin` showed HEAD and `origin/main` equal (`git rev-list --left-right --count HEAD...origin/main` returned `0 0`). `git stash list` was empty and no stashes were created. These are preparation facts, not commit/push completion. Archival and this archived-path update are complete; the selected commit, explicit pull/rebase, upstream push, post-commit source-identity match, synchronized status, and final handoff remain with the trusted host. Issue 110 stays OPEN; no PR was created or requested, and PR creation, issue closure, merge, and release remain unauthorized.
- **Identity correction:** App project ID `7dac73d5-cf22-43ec-b55c-c8795a818978` is metadata only. The actual own native CLI session is `8e57c609-27bf-4fe5-9b72-f202fb796930`; the exact required trailers above use that identity, not an alias or the coordinating parent's ID.

## Decisions

Dates below are recording dates for the supplied approved decisions, not invented original execution timestamps.

| Recorded | Decision | Rationale / authority |
| --- | --- | --- |
| 2026-11-10 | Fix only issue 110's 14 TODOs in exactly 11 existing source files. | Approved handoff corrects the earlier count error; other sessions/issues are independent. |
| 2026-11-10 | Treat the task as non-functional and allow only the named dead-node/import deletions. | Preserve debugger behavior while removing misleading commentary and obsolete sketches. |
| 2026-11-10 | Retain portable line-table APIs, current Python 3.9-compatible syntax/types, dependencies, and shared-registry annotation. | Supplied support requirements and mechanism observations; no modernization is selected. |
| 2026-11-10 | Preserve startup sequencing, real hiding/filtering, transport, and logging/finalization mechanisms. | Approved explanations distinguish actual owners/behavior from stale TODOs. |
| 2026-11-10 | Use direct structural proof plus focused existing native tests; no fabricated failing-before regression or full matrix. | Final structural proof and 95 + 2 existing native passing cases satisfy the bounded contract; Windows 3.13/default-backend and execution-verification limits remain explicit. |
| 2026-11-10 | Keep direct implementation and diff review with the parent; do not add another review/controller. | Explicit task scope; file count alone does not select optional assistance. |
| 2026-11-10 | Reuse this writer/file for bounded checkpoints; parent owns completion archival and authorized commit/push. | Preserve single source of truth and original lifecycle permissions; no PR creation or issue closure. |
| 2026-11-10 | No target version, lock, or manifest changes. | No pack deliverable changes are involved, and dependencies/version changes are outside the approved cleanup. |
| 2026-11-10 | Use the exact supplied commit trailers with own native CLI session `8e57c609-27bf-4fe5-9b72-f202fb796930`; retain the app project ID only as metadata. | Supplied host identity correction; no alias, future commit identity, or metadata-only follow-up commit is authorized. |

## Risks / unknowns

- No current product blocker or in-scope follow-up remains: implementation, acceptance, and archival (W3–W7) are complete per supplied evidence. Only W8, the trusted host's actual Git transaction and final handoff, remains pending at this precommit checkpoint.
- Coverage is focused existing tests on CPython 3.13.12 / Windows AMD64 with `backend=default` and `require_clean=false`. `backend_execution_verified=false` precludes an independent monitoring/settrace execution/parity claim. Python 3.9 grammar passed structurally, not on a Python 3.9 runtime; no full suite or version/platform/backend matrix was run.
- Earlier identity/search, pytest-import, and missing-Ruff failures remain historical evidence, not current product blockers or permission to repair tooling/expand scope. The first identity failure still has no established cause; its retry does not establish host-loaded agent/skill identity, a native export, or an atomic source snapshot.
- This archived file is the sole authoritative `PLAN_PATH`; the trusted host verified the former active file is absent. Include this bounded archived update in the selected commit rather than recreating an active plan or making a metadata-only follow-up commit. The plan must not name its own future commit.
- No Beads availability evidence was supplied or probed; no Beads use was requested. Tracking is plan-only.
- Initial upstream absence and the checkpoint's `0 0` comparison to `origin/main` are historical preparation facts, not the outcome of Git closeout. The trusted host must establish successful upstream push, post-commit source identity matching `fb005e03af838247530f80ac80cf4017c0909fc3d3651ad7cc2d6632e7fdb4eb`, and clean synchronized status before the final handoff.

## Learnings

- Preserve the distinction between internal startup acknowledgement and deferred client response.
- Preserve the distinction between general internal-frame classification and debugger-thread marking controlled by `DEBUGPY_TRACE_DEBUGPY`.
- Describe the portable line-table API and actual per-code-object caching without speculative performance claims; `co_lines` introduction was Python 3.10.
- Shared-registry lookup does not imply a calling-subclass return type.
- Identity, environment preparation, source import, native tests, and DAP execution are different evidence levels.
- These are supplied notes for this cleanup and its recorded checkpoint, not authorization for extra docs, skills, tooling, or source changes.

## Next steps

1. **Parent trusted host — selected commit (W8):** Include this bounded archived-plan update in the selected commit on `heejaechang-todo-comment-cleanup`, using the exact own-session trailers above. Exit: the intended source cleanup and sole archived plan are committed together; no future commit identity is written into the plan and no metadata-only follow-up commit is requested.
2. **Parent trusted host — explicit synchronization and push (W8):** Run `git pull --rebase origin main`, then successfully push with upstream on `heejaechang-todo-comment-cleanup`. Exit: the entrusted branch is pushed and synchronized; no PR is created.
3. **Parent trusted host — post-commit identity and final handoff (W8):** Establish that package source identity still matches tested snapshot `fb005e03af838247530f80ac80cf4017c0909fc3d3651ad7cc2d6632e7fdb4eb`, verify clean synchronized status, and give the exact final handoff with actual Git outcomes and retained evidence/limits. Exit: truthful Git completion without another plan/metadata commit; issue 110 remains OPEN and no PR creation, issue closure, merge, or release occurs.
