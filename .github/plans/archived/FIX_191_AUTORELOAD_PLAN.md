# #191: Opt-in debugger-managed autoReload

## Context

- **Source issue:** [microsoft/debugpy2#191](https://github.com/microsoft/debugpy2/issues/191).
- **Kind:** Feature, not a bugfix with an invented failing-before requirement.
- **Authority:** Original `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: human`; the entrusted #191 kickoff, complete source issue, and approved implementation decisions/investigated facts supplied by the owning DebugpyCode session. This same plan now incorporates the owner's bounded 2026-11-10 `PLAN_REQUEST: UPDATE` implementation/validation/closeout checkpoint; no discovery or new strategy is authorized.
- **Status:** Implementation complete within the evidence limits below; C1/C2/C3/T1/V1/D1 complete. Ready for the entrusted branch-only Git handoff, which has not been executed.
- **Current phase:** H1 ready for trusted-host archival, scoped commit/push, and factual handoff. No unresolved required product work or actionable selected-review finding remains. R1 is optional source review of its pre-final-delta snapshot only, not a review of the unexamined final snapshot.
- **Implementation owner:** Existing DebugpyCode desktop/project session `ff1e418e-1ca7-4040-8501-9df5cd765e31`; this alias is not the commit-trailer value.
- **Host CLI session / commit-trailer identity:** `e9fecaa5-5384-40c6-9d2b-4cbda9210461`, with trailer key `Copilot-Session`.
- **Plan owner:** `_DebugpyPlanner`; this file is the single authoritative plan.
- **Worktree:** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-191-implement-debugger-managed-autoreload-fo-a77dbe`.
- **Branch reported by owner:** `heejaechang-autoreload-implementation`.
- **Base revision / observed remote main:** `7b947c3066d527faafabb07cc4834b335b9009a1`; original branch reported clean at kickoff. Owner's latest readback found no remote owned branch and no stashes. Archive/stage/commit/pull/push closeout remains pending; no future commit SHA or clean/upstream result is asserted.
- **Private evidence root:** `C:\Users\hechang\.copilot\session-state\e9fecaa5-5384-40c6-9d2b-4cbda9210461\files`. Artifact paths below are relative to this root unless stated otherwise.
- **Issue snapshot supplied by owner:** OPEN, assigned solely to `heejaechang`, no comments; artifact listing succeeded and was empty; no issue image content. The original source remains only https://github.com/microsoft/debugpy2/issues/191. No PR, issue closure, merge, or release was requested or performed.
- **Updated:** 2026-11-10.

### Goal and user impact

Implement only #191 opt-in debugger-managed `autoReload` for launch and attach in the same process and live DAP session. Supported body-only edits must become visible to future calls through ordinary function references retained by imports and through methods/bound methods on already-existing ordinary instances. Retain user state and do not rerun module initialization.

### In scope

- Configuration fields `enable`, `watchDirectories`, `pollingInterval`, `include`, and `exclude`.
- One session-owned, tracing-suppressed watcher and safe disconnect/reset/reattach ownership.
- Supported in-place ordinary function/method code updates with preflight rejection of unsupported edits.
- Shared source, executable-location, breakpoint, and tracing refresh, preserving existing architectural ownership.
- Tightly coupled case-insensitive `.py`/`.pyw` Python-source classification compatibility repair; `.pyw` must not be treated as a template during this feature's reload/breakpoint flow.
- Useful, deduplicated failure/recovery diagnostics without terminating the debuggee.
- Focused native unit/DAP proof for monitoring and settrace, directly related feature documentation, and selection of the new DAP test file in all nine existing core CI groups. These compatibility/selection changes belong to #191, not unrelated scope.

### Non-goals and permission boundary

No process restart, framework reloader, arbitrary object/class/frame migration, already-created nested-closure migration, or whole-program atomic state migration. Do not include #192 top-level-await/column work, #110 comments, or #204/#200 documentation cleanup. PR creation, issue closure, merge, and release are not authorized. Preserve the original task's scoped commit/push authority; the planner performs neither.

## Constraints & policies

- Preserve the target's native architecture and regression harness. Keep backend-specific details inside tracing engines rather than adding monitoring special cases to the reload domain.
- The caller reports no target `.github/plans/README.md`; use installed-pack plan conventions. Retain this plan across bounded follow-up updates; only the planner writes `.github/plans/`.
- Planned proofs are not executed results. Keep DAP/adapter/server observations distinct from actual tracing-backend observations. An environment variable alone does not establish the active backend.
- Behavioral changes require actual evidence. Use the smallest relevant native proof; inspect debugger runtime state when runtime/control-flow/ordering/freshness/concurrency questions cannot be distinguished by the focused proof. Reverify behavior without investigative instrumentation.
- Static requirements remain Python `>=3.9`; this is not an exercised interpreter matrix. All executed debugger behavior supplied here is Windows AMD64 CPython 3.13.12. Monitoring and settrace have direct live-DAP backend evidence on that environment; no other interpreter/platform or free-threaded matrix was run.
- Preserve existing debugger and automation environments. Native tests consume the retained isolated test-environment receipt/hash, not a manual installation into either environment.
- Keep debugger-worker visibility/suppression, subprocess/fork ownership, cleanup, and existing session semantics intact. Join actual owned work; do not infer cleanup from a thread count.
- Keep private debugpy2 source/evidence private. The pinned upstream comparison is read-only and does not authorize public output or issue closure.
- The trusted host retains the original scoped branch-only Git authority. Required commit trailers are exactly `Copilot-Session: e9fecaa5-5384-40c6-9d2b-4cbda9210461` and `Co-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>`. The desktop/project implementation alias is not substituted for the CLI session ID. No PR/publication lifecycle is started by this handoff.
- Current `debugpy-pr-preparation` completed-implementation archival applies to the trusted-host closeout: stage this exact authorized untracked plan, then `git mv` it to `.github\plans\archived\FIX_191_AUTORELOAD_PLAN.md` and verify only that archived copy exists before the scoped commit/push. The planner must not archive, move, stage, commit, or push. Subsequent plan maintenance uses the archived path, not a duplicate active plan.
- This plan need not name its own future commit, and this handoff does not request metadata-only follow-up commits. No new Git-capture schema is required.
- No discovery panel, product implementation, test execution, Git, child agents, or publication is part of this bounded planner UPDATE. Supplied results are recorded, not independently rerun.

### Native binding — preserve the full original same-context values

The existing server remains bound to these exact four values; do not omit `target_python`, substitute constructor/export defaults, retarget another checkout, or change MCP/SDK owner/toolset:

```text
workspace_root=C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-191-implement-debugger-managed-autoreload-fo-a77dbe
artifacts_root=C:\Users\hechang\.copilot\session-state\e9fecaa5-5384-40c6-9d2b-4cbda9210461\files
issue_repository=microsoft/debugpy2
target_python=C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe
```

Original policy, toolset, and environment receipts below remain retained and valid. Binding/toolset identity is not debugger-execution proof.

## Acceptance Contract

1. **Observable change:** With `autoReload` enabled, a supported source-body edit changes `worker.current_value`, a retained from-import function reference, and methods/bound methods on an existing instance. The PID and live DAP session remain the same; module, class, instance, and ordinary retained state persist, and top-level initialization is not rerun.
2. **Success criteria:**
   - [x] Omitted/disabled configuration starts no watcher or source observation; live enabled → omitted → enabled same-PID reattachment is covered.
   - [x] Launch and attach configuration and invalid-request behavior have focused unit/DAP proof. The corrected negative-request cases verify invalid settings do not start observation and malformed disconnect does not stop a running observer; the earlier fixture failures remain recorded below.
   - [x] Bounded explicit/default roots, documented patterns/default seconds, exclusion-first matching, source-byte baselines, and rejection/read deduplication are delivered with supplied focused unit evidence. Default environment directories are pruned and directory symlinks are not traversed out of scope. **Limit:** live Windows symlink creation was unavailable; non-traversal policy is not mislabeled as live symlink proof.
   - [x] Future supported ordinary function/method calls see the new body while identity, defaults, globals, and existing class/instance/module state remain intact. Safely matched standard static/class descriptors, private names, and unchanged `super` cells are supported within the conservative compatibility gate.
   - [x] Changed code hits adjusted/new breakpoints and steps correctly on monitoring and settrace in the exercised Windows environment. Shared refresh preserves requested locations, IDs, conditions, and hit state; the final `.pyw` launch/reload/retained-reference/breakpoint cases pass on both backends.
   - [x] Active ordinary invocations retain old bodies/locals/line tables and subsequent calls see new bodies; generator semantics are directly covered. **Limit:** coroutines retain the same no-migration contract, but coroutine-specific live scenarios were not separately executed and are not claimed as runtime coverage.
   - [x] Syntax/unsupported-then-valid live recovery and focused read/mixed-edit rejection/baseline/deduplication behavior are covered by the supplied feature/unit evidence. Rejection does not kill the debuggee or apply a supported subset; whole prepared updates are revalidated and applied entries roll back on write failure.
   - [x] Exercised disconnect/reset/reattach lifecycle joins the actual owned old worker and clears state before fresh settings/baselines; malformed disconnect is validated before stopping observation. Creation-PID-aware inherited-worker handling is implemented. **Limit:** no Unix/fork process execution was performed.
   - [x] All 14 new feature DAP cases across the retained receipts passed across monitoring and settrace, including launch/attach, retained references/instances/state, breakpoint/step, recovery, active ordinary invocation, and lifecycle. Fixtures inspect actual engine class, current-frame `f_trace` or registered local monitoring LINE event, and loaded source path. Generic receipt field `backend_execution_verified=false` remains unchanged; no blanket attestation is inferred.
3. **Regression guard:**
   - [x] Selected ordinary launch/attach, breakpoint validation, source-position, and stepping regressions pass in the exercised environment.
   - [x] Normal path mapping and non-symlink source presentation are verified, including eight `source_mapping::test_minimal_generated_source` cases and the non-symlink presentation check. Four `source_paths::test_source_identity` cases remain unavailable because Windows symlink creation raised `WinError1314`; these are skips, not failed product behavior or newly assigned work.
   - [x] Exercised active ordinary frames retain old code and tracing while replacement/nested code is enabled; directly covered generator semantics are preserved. No coroutine-specific live proof is implied.
   - [x] Actual old-worker join and cleared session state are directly verified in the same-PID lifecycle cases. Debuggee thread visibility and tracing-suppressed debugger-thread behavior remain required design guards of the one-`RealThread` integration; the selected evidence is not a blanket thread/process-matrix attestation.
   - [x] The selected API readiness/subprocess configuration nodes and default-disabled cases pass. Unix/fork and other supported interpreter/process combinations remain unexercised rather than inferred from Windows results.
4. **Scope boundary:** Only the approved conservative body-edit subset is supported, including safely matched standard static/class descriptors. Process restarts, general reload hooks, arbitrary decorators/metaclasses/properties/structural changes, module constants/dependent-module changes, arbitrary object/class/frame or retained-closure migration, and unrelated issues are not promised. Coroutines keep old code rather than being migrated, but no dedicated coroutine runtime result is asserted. Hooks/structural/dependent-module/object migration exclusions are intentional support boundaries, not unfinished issue work.

**Coverage interpretation:** The distinct selected acceptance/regression set has 195 successful cases and four unavailable symlink cases across the candidate, corrected-request, and `.pyw` receipts, without counting duplicate executions as unique coverage. There was no single 195-pass native command and no whole supported matrix pass. All executed debugger behavior is Windows AMD64 CPython 3.13.12; CI is wired but was not run here. These evidence limits do not reopen completed implementation work.

## Strategy

The following phases retain the originally approved strategy, not newly discovered work. Implementation, selected native proof, and directly related docs are complete within the supplied checkpoint's limits. Historical integration locations in the investigation log remain observations from initial planning, not mandatory new edit locations. Only H1 trusted-host Git closeout remains.

### Phase 1 — Configuration and session observation

Deliver opt-in launch/attach settings through existing request/session owners. Default `enable` is false and creates no observation. Validate supported field types and a finite positive interval using existing invalid-request behavior.

Preserve the investigated defaults: polling interval **1 second**; bounded roots from program directory, current working directory, and `sys.argv[0]` directory, not `sys.path`; includes `**/*.py` and `**/*.pyw`; excludes `**/.git/**`, `**/__pycache__/**`, `**/node_modules/**`, `**/.metadata/**`, and `**/site-packages/**`. Resolve/deduplicate applicable default roots and explicit runtime `watchDirectories` through existing path policy. Reuse the existing path-glob owner and document exclude precedence and deliberate upstream differences.

Snapshot eligible source files for the configured session before user execution. Poll with one real debugger worker whose tracing is suppressed. Preserve content baselines across rejected edits, avoid repeated identical diagnostics, and observe only selected roots without following directory symlinks out of scope. Disconnect/reset must join the owned worker before retiring session references; reattach creates fresh settings/baselines. Preserve subprocess/fork ownership, including no joining vanished inherited threads.

### Phase 2 — Conservative in-place code updates

Compile source without executing it, compare AST structure outside eligible function bodies, and preflight runtime bindings against the previous compiled source. The supported outcome is in-place ordinary top-level function and ordinary-class method code replacement, preserving function identity/defaults/globals and existing module/class/instance state.

Require unchanged signatures, free-variable layout, decorators, class structure, and top-level statements. Reject unsupported or mixed structural changes before applying any supported subset. Avoid invoking arbitrary loaders/decorators/metaclasses/hooks or using GC-wide object migration.

Active invocations, generators, and coroutines retain old code/locals/line tables until completion; future supported calls see new code. Do not rerun module side effects or claim whole-program atomic migration or updates to already-created nested closures. Safely matched standard static/class descriptors have now been delivered within the compatibility gate; arbitrary descriptor behavior is not implied. Ordinary-frame/generator evidence does not establish a separately executed coroutine scenario.

### Phase 3 — Shared debugger freshness and diagnostics

Refresh affected source and executable-line data and rebind affected breakpoints through existing shared owners. Preserve requested locations, breakpoint IDs, validation, conditions, and hit state. Publish changed events/channel I/O outside tracing locks.

Notify the tracing-engine boundary through a shared source-change interface, retaining backend-specific decisions inside the engines. Keep tracing for old active frames while enabling new code and rearming previously disabled decisions. Rejected edits must leave the session usable, with useful diagnostics and later valid-edit recovery.

### Phase 4 — Native proof and directly related documentation

Deliver focused unit/DAP tests and direct native acceptance using the existing harness and retained environment. Exercise monitoring and settrace with actual backend identity, not merely requested configuration. Cover the Acceptance Contract and regression guards; retain true platform/Python gaps.

Document configuration/defaults/units, supported and rejected edits, same-session/state behavior, active-frame behavior, diagnostics/recovery, and deliberate differences from upstream reload behavior/hooks. This documentation is delivered in `docs\auto-reload.md` and a bounded README feature link. Optional source ReviewService review was selected and performed on the precise pre-final-delta snapshot recorded below; it returned no actionable findings and is not promoted to a final-snapshot review. Subsequent minor product deltas have focused native proof. Optional impact/coverage helpers are not mandatory because they have not been used.

## Work items

Statuses below reflect the supplied implementation/validation checkpoint, not tests or implementation performed by the planner. Completed items are bounded by the recorded Windows/interpreter/scenario limits; H1 remains ready but unexecuted.

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| P1 | Single authoritative source-compatible plan and Acceptance Contract | Complete | `_DebugpyPlanner` | This #191 file records approved scope/decisions, current evidence/limits, and resumable next work. |
| I1 | Initial source issue, architecture, upstream-default, and environment investigation | Complete — supplied | DebugpyCode owner | Supplied issue identity, baseline, integration hypotheses, defaults, interpreter identity, and receipts retained below; no behavioral root-cause claim invented. |
| V0 | Existing-behavior prechange native baseline | Complete — supplied | DebugpyCode owner | 82 passing cases recorded with artifact/hash; not mislabeled as autoReload acceptance or backend-callback proof. |
| C1 | Opt-in launch/attach configuration and bounded session watcher | Complete — supplied, scoped evidence | DebugpyCode owner | Validated settings/defaults, bounded observation, byte baselines, deduplication, timer/owned-worker retirement, and same-PID reset/reattach are delivered; live symlinks and Unix/fork execution remain limits, not new product work. |
| C2 | Conservative in-place body-edit support | Complete — supplied, scoped evidence | DebugpyCode owner | Retained references/instances/state, safe standard descriptors, compatibility preflight, mixed-edit rejection, whole-update revalidation/rollback, and active ordinary-frame/generator semantics are delivered without module execution or migration promises. No coroutine-specific live result is claimed. |
| C3 | Shared source/breakpoint/tracing freshness and diagnostics | Complete — supplied, scoped evidence | DebugpyCode owner | Shared source/executable-line freshness, preserved breakpoint identity/state, old-frame tracing, replacement/nested-code enablement, and recovery are covered; final `.pyw` classification/breakpoint proof passes on both backends. |
| T1 | Focused native unit and DAP regression coverage | Complete — supplied | DebugpyCode owner | Focused harness coverage includes configuration/negative requests, supported/rejected edits, retained state, breakpoint/step, active code, recovery, lifecycle, and default-disabled behavior; 14 feature DAP cases across receipts. All nine core CI selections include the new DAP file; CI itself was not executed. |
| V1 | Direct native feature acceptance and regression verification | Complete — supplied, Windows CPython 3.13.12 only | DebugpyCode owner | Actual live monitoring/settrace identity and receipt hashes retained; distinct selected set has 195 successes/four unavailable symlink cases, not a single command or full matrix. Failure receipts/history are preserved; all attributable observed failures are resolved. |
| D1 | Directly related feature documentation | Complete — supplied | DebugpyCode owner | `docs\auto-reload.md` and bounded README link document all fields/defaults/seconds, roots/matching/exclusion precedence, supported edits/side effects, old-frame/source caveat, recovery, teardown/reattach, exclusions/hooks, stricter malformed-config behavior, and no top-level re-execution. |
| R1 | Optional source-review selection and attributable finding resolution | Performed — optional, pre-final-delta snapshot only | DebugpyCode owner | `review\initial.json` returned no file comments/actionable findings; it predates final `.pyw` classification and the tiny invalid-disconnect ordering delta. Later deltas have focused native proof, not a claimed final-snapshot review. No actionable selected-review finding remains; no GitHub review/approval/merge was posted. |
| H1 | Final evidence/limits checkpoint and scoped branch-only Git handoff | Ready — trusted-host archive/commit/push pending; not complete | Trusted host / DebugpyCode owner; planner records bounded updates | Checkpoint and quality evidence are recorded. Host stages the exact authorized untracked plan, archives it with `git mv`, verifies only the archived copy exists, and completes scoped non-force commit/pull --rebase/push with exact trailers, upstream 0/0 and clean readbacks, then factual handoff. No future SHA, own-commit metadata follow-up, PR, closure, merge, or release is required or claimed. |

## Investigation log

### Executed/reported evidence before materialization

The following investigation and test results are attributed to the owning session. The planner did not rerun them or independently inspect their artifact contents.

| Evidence | Actual supplied result | Retained reference / limit |
| --- | --- | --- |
| Source issue snapshot | #191 OPEN, assigned solely `heejaechang`, no comments; artifact list succeeded empty; no images | Complete issue URL in Context; snapshot is not a new lifecycle authorization. |
| Fresh native session binding/policy | Exact worktree/files bound with retained target interpreter | `native-sessions/266e0769c02c4bb88b2c8e7c350062d1/root-policy.txt`; SHA256 `b5477892cc4ffcbe79c68b36cccbddd352d0211e887d08924dfeddcc4dd11de0`. |
| Toolset identity | Pack 0.2.39; source/import disk fingerprint `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`, no source drift; MCP PID 37904, exposed-code fingerprint `ba317e859f6cf34117c6d4c8d907b1638781e799f801539be0d816607f4ff1cd` | `startup/toolset-identity.json`. No export receipt; host-loaded agent/skill content remains unknown. |
| Requirements and target identity | Static Python `>=3.9`; retained debugger interpreter imports this worktree's debugpy; Windows AMD64 CPython 3.13.12; `sys.monitoring` available | `startup/requirements/requirements.json`, `startup/target-identity.json`. Availability is not exercised backend identity. |
| Native test environment | Actual `debugpy_test_environment` passed; original interpreter left unchanged; isolated locked pytest environment prepared | `validation/environment/environment.json`; SHA256 `de40b2f4bedf74ec8f40d635525a6a02c4b4d3186b0c1769393a7e4af51bce60`. |
| Prechange native tests | `tests/tests/test_breakpoint_validation.py` plus `tests/debugpy/test_source_paths.py::test_logical_policy_without_symlinks`: **82 passed; 0 skipped/errors/failures** | `validation/prechange-source-breakpoints/tests.json`; SHA256 `7a46a7d343bb201b712c2d65ef6c3799336e8dbb9f665500899afd250f7ae8b5`. Existing-behavior evidence only; no autoReload acceptance or backend callback attestation. |
| Read-only upstream reference | Inspected via GitHub API at revision `82944695ed500b159edbcf4f17ca48d00a96f2c1`: `pydevd_process_net_command_json.py`, `pydevd.py`, `pydevd_reload.py` | Supplied defaults recorded in Strategy/Decisions. Upstream re-executes module code and updates code objects; hooks are `__xreload_old_new__` and `__xreload_after_reload_update__`. This plan intentionally does not promise equivalent re-execution/hooks. |

**Interpreter paths to retain**

- Selected debugger interpreter: `C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe`.
- Locked isolated pytest interpreter: `C:\Users\hechang\AppData\Local\uv\cache\environments-v2\native-environment-a196ad865fb6882c\Scripts\python.exe`.
- Native test invocations consume the retained environment receipt and exact hash above. No other interpreter/platform has been exercised in the supplied evidence.

### Supplied architecture findings — integration hypotheses to verify

- Owner inspected target `CONTEXT.md`, pyproject/pytest configuration, adapter `_core`/`_breakpoints`, tracing engine/monitoring/settrace/tracer/frames/breakpoints/source-positions, filtering matcher, and native test fixture examples.
- `Adapter._handle_start_request` was identified as the shared launch/attach owner; configurationDone starts tracing; reset paths share `_reset_session_state`.
- `Breakpoint.changing` serializes mutation/publication; `_rebind` preserves IDs and validation. Channel I/O must remain outside `_cvar`.
- `TracingEngine` was identified as the version/backend boundary.
- File reads and per-code line extraction currently live in breakpoint handling; `source_positions` already avoids loader callbacks and uses linecache/direct files.
- These are supplied source observations, not reload-specific runtime proof, instructions to edit a particular file, or a verified root-cause block.

### Planner materialization observations

- Reused the existing binding only after including the supplied target interpreter; the initial request without that interpreter was refused as a different context. The successful binding returned the exact requested target/artifact roots and base revision.
- Read the full returned policy, installed planner definition, and installed plan conventions; the target plan did not previously exist.
- Fresh planner identity receipt: `startup/planner-toolset-identity.json`, SHA256 `2e2c9efb5770ec1d794800574ee49f86639a3332bc4e2f54d9e96b15cc27d4bc`. Source/import disk fingerprint and running MCP identity match the supplied values with no source drift. The separately measured full installed tree has fingerprint `f213657f8afbda7f3c120b7bb1e0ee8efd8e96a52713c9ba91cee475f3ce4fdd`; its scope differs from the source measurement. Export not supplied; host-loaded definitions unknown.
- No product edits, feature tests, Git actions, discovery, child agents, publication, or new debugger execution were performed by the planner.

### Original proof plan — historical, superseded by the implementation checkpoint

| Proof area | Planned observation / acceptance |
| --- | --- |
| Configuration and paths | Launch/attach valid/invalid settings; disabled/omitted no observation; 1-second default; selected roots, globs, excludes, deduplication, and out-of-scope symlink behavior match documentation. |
| In-place identity and retained state | Same PID/session; changed `worker.current_value`; retained from-import reference; existing instance and bound method; unchanged identity/defaults/globals and no repeated initialization. |
| Conservative rejection and recovery | Syntax/read/unsupported/mixed edits remain safe, preserve baseline, avoid duplicate identical output, and permit a later valid body edit. |
| Debugger freshness | Shared source/executable-location refresh; existing/adjusted/new breakpoints and stepping; retained requested locations/IDs/conditions/hit state; old active-frame tracing with new-code enablement. |
| Active code | Active invocation/generator/coroutine stays on old code/locals/line tables through completion; future supported calls use new code. No nested-closure or frame migration claim. |
| Session/thread/process ownership | Suppressed debugger worker, correct thread visibility, joined owned disconnect/reset worker, fresh reattach settings/baselines, no duplicate worker, preserved subprocess/fork behavior. |
| Monitoring/settrace and regressions | Direct native contract proof with actual active backend identity; focused existing launch/attach/source/path/breakpoint/step guards. Record interpreter/platform and unexercised combinations explicitly. |

This table preserves the original planned observations rather than asserting their execution. Feature-specific implementation and native proof now exist in the checkpoint below. Its receipts, exact selectors where supplied, failures/recoveries, and remaining gaps govern current status; the table must not be read as a claim of full coroutine, symlink, process, or interpreter coverage.

### 2026-11-10 — Implementation complete; validation, quality, selected review, and failure recovery

This is one coherent checkpoint supplied by the existing implementation owner. The planner records these facts without rerunning tests, reviewing product code, or operating Git. C1/C2/C3/T1/V1/D1 are complete within the stated evidence limits; R1 was optional and snapshot-limited; H1 is ready for trusted-host closeout, not executed. No unresolved required product work or actionable selected-review finding remains.

#### Delivered implementation and compatibility

- **Observation/configuration:** New `server/autoreload.py` validates opt-in settings, bounded root discovery/deduplication, upstream default patterns and seconds, exclusion-first matching through the existing glob owner, before-release source-byte snapshots, and one `RealThread` observer. It prunes default environment directories, does not traverse directory symlinks out of scope, compares source bytes directly even with unchanged timestamps, deduplicates rejection/read diagnostics while preserving accepted baselines, chunks long timer waits, and joins owned work before retiring state. Creation-PID-aware handling avoids treating inherited workers as locally owned work.
- **Conservative updates:** Compile without module execution; compare AST outside directly reachable ordinary definition bodies; check runtime source/code/freevar/function-kind compatibility. Preserve function identity, globals, defaults, and state. Update ordinary methods and safely matched standard static/class descriptors, including private names and unchanged `super` cells. Reject mixed structural edits and hooks; avoid application equality hooks for altered constants; revalidate the whole prepared update and roll back applied entries on write failure. No arbitrary object/class/frame or retained-closure migration is promised.
- **Lifecycle/shared owners:** Shared launch/attach owner parses settings; configurationDone captures the baseline/starts observation before readiness releases the program. Disconnect/reset/terminate/transport teardown stop observation, with malformed disconnect validated before stopping it. Source/executable-line handling compiles bytes with encoding handling and no inherited debugger future flags, filters artificial nonpositive/`None` executable lines, and invalidates linecache names. Breakpoint refresh retains requested locations/IDs/conditions/hit state and publishes outside `_cvar`. `TracingEngine.on_source_changed` enables replacement/nested code and rearms active/disabled decisions without moving old frames.
- **Tightly coupled `.pyw` compatibility:** Final diff inspection found `.pyw` treated as a template. Normal Python-source classification now includes `.py`/`.pyw` case-insensitively. The final two live DAP cases directly cover `.pyw` launch/reload/retained references/breakpoints on monitoring and settrace. This repair belongs to #191's supplied compatibility contract, not unrelated scope.
- **Documentation:** `docs\auto-reload.md` plus the bounded README feature link describe all fields/defaults/units, selected roots/pattern matching/exclusion precedence, supported edits/side effects, active old frames/source-text caveat, invalid-to-valid recovery, teardown/reattach, deferred categories/hooks, stricter malformed-config behavior, and no top-level re-execution. No #204/#200 cleanup was absorbed.
- **CI selection:** All nine existing core-group selections across `.github\workflows\ci.yml`, `.github\workflows\full-tests.yml`, `.github\workflows\full-tests-linux.yml`, `.github\workflows\full-tests-macos.yml`, and `.github\workflows\full-tests-windows.yml` include `tests/debugpy/test_autoreload.py`. The host parsed all five YAML files and asserted all nine selections. This is static wiring verification, **not executed CI**. Only selectors changed, not dependency declarations.

#### Binding, requirements, and actual execution scope

- The full original four-value native binding in Constraints remains unchanged. Original policy/toolset/environment receipts are retained; no alternate MCP/SDK owner, shared toolset change, restart, duplicate controller, or new Git-capture schema was used or required.
- Native environment remains `validation\environment\environment.json`, SHA256 `de40b2f4bedf74ec8f40d635525a6a02c4b4d3186b0c1769393a7e4af51bce60`, using the selected target and locked isolated pytest interpreters already recorded.
- Native `debugpy_requirements` parsed current inputs to `validation\requirements-final\requirements.json`, SHA256 `a193fae899d470b6190b202adeda04fed4b57db3fe5d02e9fcde8a2acd52b793`. Python remains `>=3.9`; selector changes did not change dependencies.
- Every executed debugger behavior here is **Windows AMD64 CPython 3.13.12**. Both backend fixtures inspect actual engine class, current-frame `f_trace` or a registered local monitoring LINE event, and the loaded source path in the live DAP debuggee. Generic native-test receipts deliberately retain `backend_execution_verified=false`; direct fixture observations do not rewrite that into a blanket attestation.

#### Native validation receipts — preserve each actual outcome

| Retained receipt | SHA256 | Actual result and interpretation |
| --- | --- | --- |
| `validation\feature-and-regressions\tests.json` | `ace1cd1178af7dc41a9a7a82f6bf08666c58daac618c4edd1a3f6689fc15581b` | **PASSED: 189 passed, 4 skipped, 0 failures/errors**; cleanup/result integrity verified. Includes the original 12 feature DAP cases across both backends, not the later `.pyw` cases. |
| `validation\candidate\tests.json` | `aec22aa46050f087438f25b0598e4abde84c18f6814f1afba2e303a82d6dcf61` | **190 passed, 3 failed, 4 skipped**. This run failed; the three new negative-request unit fixtures were defective. Preserve this failure, not a relabeled pass. |
| `validation\candidate-request-validation\tests.json` | `14ce4a031a060b349d2d00d64bd498b22a371885fcda505b22a05d40102d197a` | **PASSED: all 3 formerly failing cases; 0 errors/skips**; cleanup/result integrity verified. Only the corrected request cases were rerun, not the existing 190 passes. |
| `validation\pyw-and-breakpoints\tests.json` | `2a5482013cc964686308ffe2916c3833b72d78779ea4a38b65a691f70b7d1ef7` | **PASSED: 83 cases; 0 failures/errors/skips**; cleanup/result integrity verified. Two new `.pyw` feature DAP cases plus all 81 breakpoint-owner unit cases. Repeated breakpoint executions are not new unique coverage. |

- **189-pass selection:** `tests/tests/test_autoreload.py` (then 45 cases), `test_breakpoint_validation.py` (81), `test_source_positions.py` (41), `tests/debugpy/test_autoreload.py` (then 12 live DAP cases), two API readiness/subprocess configuration nodes, `source_mapping::test_minimal_generated_source` (8), and `source_paths::test_source_identity` (4 skipped).
- **Original 12 feature DAP outcomes:** Launch and attach; disabled/omitted settings; retained references/instances/state; breakpoint adjustment and steps; syntax/unsupported then valid recovery; an old active invocation; and enabled → omitted → enabled same-PID reattachment with actual old-worker join and cleared state all passed across monitoring and settrace.
- **Candidate failure/recovery:** The candidate repeated the previous selection and added three negative-request unit cases plus non-symlink presentation. Its new unit fixtures used fake streams without `write_json`, manually constructed payloads without Request ownership, and a supposedly invalid bool value that existing bool conversion actually accepts. Only those fixtures were corrected, using actual invalid `null`. Follow-up exact selectors were `tests/tests/test_autoreload.py::test_invalid_settings_fail_the_start_request_without_starting_observation` and `tests/tests/test_autoreload.py::test_invalid_disconnect_does_not_disable_a_running_observer`; all three cases passed and directly check validation-before-stop ordering.
- **Unique coverage, not execution totals:** Across candidate, corrected-request, and `.pyw` records, the distinct selected acceptance/regression set is **195 successful cases and 4 unavailable symlink cases**. The two `.pyw` cases bring new feature DAP coverage to **14 cases across receipts**, not 14 executions in one command. Do not add duplicate 81-case breakpoint runs or the repeated original selection as unique coverage; no single 195-pass native command or whole supported-matrix pass is claimed.
- **Normal source/path proof and unavailable symlinks:** Normal path mapping and non-symlink presentation are verified. The four source-identity skips are Windows symlink-creation `WinError1314` privilege unavailability, not failed product behavior and not newly assigned implementation work.

#### Retained earlier failures and isolated recovery

- `validation\unit-first\tests.json` had **118 passed / 2 failed** when the new helper exposed Python 3.13 `dis.findlinestarts(None)` behavior. Filtering artificial executable lines corrected the attributable issue. This original run remains failed history.
- `validation\unit-and-live-first` and `validation\feature-matrix-first` returned **Native pytest returned 1** without a unique execution report after new test-fixture errors: `Target.configure` overwrote args, then third-session socket expectations reused a consumed mutable list. The owner corrected target args and copied expectation lists. The exact observed failed-run owned PIDs were checked exited; no fabricated cleanup receipt is substituted. Later successful native runs have owner-verified cleanup.
- Missing Ruff/Black were recovered in the caller's `artifacts\quality.py` plus its uv PEP 723 lock, isolated from automation and debugger/test environments. No plugin/source-checkout version or target dependency environment was modified.
- All required observed attributable failures are resolved by the supplied later proof. Retaining these failed attempts does not turn them into passes or add them to unique coverage.

#### Final quality gates and snapshot-limited optional review

- **Quality after final source/test edits:** Scoped Ruff passed for all seven changed Python files. Black full-file checks passed for four new Python files, with surgical changed-range Black formatting in three legacy integration files. The host's `git diff --check` passed.
- **Targeted typing:** Fresh CLI Pyright on `server/autoreload.py`, `server/source_code.py`, and `tracing/engine.py` reported **0 errors/warnings**, also using `--pythonversion 3.9`. This is targeted new-core typing, not repository-wide zero diagnostics or live Python 3.9 execution. Existing Pylance LSP had stale new-module resolution and legacy adapter diagnostics; no casts/ignores or unrelated baseline fixes were introduced.
- **Selected source ReviewService:** `review\initial.json`, SHA256 `230b9004a1cbc91b39ee4b1f8f6067940db71ace3610a7e1ab3c9eb09df9ef82`, returned **no file comments/actionable findings**. **Provenance:** it preceded final `.pyw` classification and the final tiny invalid-disconnect ordering delta. It is not a zero-findings review of unexamined final code. Its separate DAP evidence caveat was closed by direct native tests, not by accepting review prose as proof. Subsequent minor product deltas have focused native proof above; no additional final-snapshot review is claimed, and no GitHub review/approval/merge was posted.
- Current product tests and quality checks have no unresolved attributable failure. No further selected-review action is pending.

#### Remaining evidence limits and trusted-host handoff

- Only Windows CPython 3.13.12 executed. No Unix/fork process execution, other supported interpreters, or free-threaded matrix ran; static Python 3.9 typing is not runtime execution.
- Live Windows symlinks were unavailable. Coroutine-specific live scenarios were not separately run; active ordinary-frame and generator semantics are directly covered. These are explicit evidence limits, not new work items or product failures.
- Hooks, structural/dependent-module/object migration, arbitrary active-frame migration, and retained-closure migration remain intentional exclusions. CI selection is wired and statically checked, **not run here**.
- Git effects are still pending. Original source remains only #191; branch is `heejaechang-autoreload-implementation`, with base and observed remote main `7b947c3066d527faafabb07cc4834b335b9009a1`. Latest readback had no remote owned branch and no stashes. Origin's narrow fetch mapping lacks this branch; preserve every existing entry. After the first push, read remote HEAD, then add **only** the `heejaechang-autoreload-implementation` mapping and fetch/verify if needed.
- Trusted host will stage this exact authorized untracked plan, `git mv` it to `.github\plans\archived\FIX_191_AUTORELOAD_PLAN.md`, verify only that archived copy exists, and perform the originally authorized scoped non-force branch commit/pull --rebase/push, upstream 0/0 and clean readbacks. Required trailers use CLI `Copilot-Session: e9fecaa5-5384-40c6-9d2b-4cbda9210461` and the preserved Copilot App co-author, not desktop/project alias `ff1e418e-1ca7-4040-8501-9df5cd765e31`.
- This checkpoint does not claim archival, staging, commit, push, a future SHA, PR creation, issue closure, merge, or release. The plan does not need its own future commit identity and no metadata-only follow-up commit is requested. Host will hand actual closeout facts and these evidence limits to the coordinating parent.

## Decisions

D01–D10 were supplied/approved for materialization on 2026-11-10. D11–D14 record only the bounded implementation/closeout decisions supplied in this UPDATE on the same date; they add no strategy or lifecycle authority.

| ID | Decision | Rationale / boundary supplied |
| --- | --- | --- |
| D01 | Default disabled, with no watcher/observation; validate supported types and finite positive intervals through existing launch/attach conventions. | Preserve opt-in behavior and ordinary sessions. |
| D02 | Use bounded, resolved/deduplicated program/cwd/argv roots or explicit runtime watch directories; reuse existing glob matching and document exclude precedence. | Do not widen observation to `sys.path`, interpreter/environment trees, or out-of-scope directory symlinks. |
| D03 | Snapshot before user execution; one tracing-suppressed session-owned worker; preserve rejected-edit baseline and deduplicate diagnostics; join owned work on teardown. | Safe observation, recovery, and reattach without stale/duplicate workers; preserve fork/subprocess ownership. |
| D04 | Compile without executing, compare structure outside eligible bodies, preflight runtime bindings, and update eligible ordinary function/method code in place. | Retained references/instances must observe new bodies without rerunning top-level side effects. |
| D05 | Require unchanged signature/freevars/decorators/class/top-level structure; reject mixed structural edits before applying a supported subset. | Conservative support, without arbitrary loaders/decorators/metaclasses/hooks or GC-wide migration. |
| D06 | Keep active invocations/generators/coroutines on old code and future supported calls on new code. | No active-frame or nested-closure migration and no whole-program atomicity promise. |
| D07 | Source/executable-location refresh and affected breakpoint rebinding use shared owners; backend details stay behind a shared tracing-engine source-change interface. | Preserve breakpoint identity/state and old-frame tracing; publish outside tracing locks and rearm new-code decisions. |
| D08 | Explicitly defer arbitrary decorator/metaclass/property/structural, constants/dependent-module, and upstream-hook behavior; static/class methods need safe proof before any support claim. | The supported contract is intentionally narrower than upstream module re-execution. |
| D09 | Prove native behavior on monitoring and settrace with actual backend identity; distinguish existing baseline from feature proof and record remaining platform/Python limits. | Requested settings/static availability are not runtime attestation; this is a feature, not an invented preexisting bug. |
| D10 | Limit work to #191, native tests, direct evidence, and related docs; optional source review follows implementation. | No unrelated issues, extra controller, PR, closure, merge, or release authority. |
| D11 | Treat the tightly coupled `.pyw` Python-source classification repair and all nine core CI selectors as part of #191's compatibility contract. | Final `.pyw` proof passes on both backends; five workflow files were parsed and selectors checked, not executed as CI. No dependency declaration or unrelated cleanup was added. |
| D12 | Mark implementation/proof/docs complete within the explicit observed limits and retain every real failed-run/recovery record. | Distinct selected set is 195 successes/four unavailable symlink cases across receipts; Windows CPython 3.13.12 only. No invented coroutine, symlink, fork, interpreter, CI, or generic backend attestation. |
| D13 | Record optional R1 only for its actual pre-final-delta snapshot, with no actionable findings; later minor deltas use focused native proof. | Review prose is not execution evidence or an unqualified final-review claim. No new review owner, final-snapshot review requirement, or GitHub approval is introduced. |
| D14 | H1 is ready for trusted-host archive and scoped branch-only Git closeout, not complete. Use actual CLI `Copilot-Session` identity and preserved co-author. | Host stages the exact untracked plan and archives with `git mv` before scoped commit/push, preserving one authoritative copy and existing fetch mappings. No planner Git action, future own-commit metadata requirement, PR, closure, merge, or release. |

## Risks / unknowns

- Implementation and feature acceptance now exist; the old 82-case baseline remains historical existing-behavior evidence only. Current completion rests on the later retained feature/regression receipts, not on relabeling that baseline.
- Actual live monitoring/settrace backend identity is observed by the feature fixtures on Windows AMD64 CPython 3.13.12. Generic `backend_execution_verified=false` receipts are not rewritten; no blanket backend/toolset attestation follows.
- Other supported Python versions/platforms, Unix/fork, and free-threaded combinations remain unexercised. Static `>=3.9` requirements and Pyright's Python 3.9 mode are not runtime matrix proof.
- Live Windows symlink cases remain unavailable because of `WinError1314`; normal path mapping/non-symlink presentation pass. This is an environment limit, not a failed product behavior or assigned follow-up.
- Active ordinary-frame/generator semantics are covered; coroutine-specific live coverage is not supplied. Preserve the no-migration semantics without inventing coroutine results.
- Safely matched standard static/class descriptors are supported. Arbitrary decorators/metaclasses/properties, hooks, structural/dependent-module/object migration, and retained-closure migration remain deliberate exclusions, not unfinished issue work.
- The selected source review predates the final `.pyw` and tiny invalid-disconnect ordering deltas. Their focused native proofs and final quality gates do not imply an additional final-snapshot review.
- CI is wired and statically verified, not executed. No repository-wide typing or whole supported-matrix pass is claimed.
- Upstream module re-execution/hooks are intentionally different and directly related docs describe that boundary.
- Host-loaded agent/skill identity and native export content are unknown despite stable source/import evidence; no blanket toolset or debugger-execution attestation is made.
- No unresolved required product work, actionable selected-review finding, or attributable product/quality failure remains. Only trusted-host H1 archival/scoped Git closeout is pending; do not manufacture implementation work from the evidence/support limits or invent future Git results.

## Learnings

- Directly related feature docs now capture configuration/defaults/units, matching precedence, conservative edit eligibility, active-code/source-text behavior, diagnostics/recovery, and deliberate upstream differences.
- Preserve useful native backend-identity and lifecycle evidence in this plan's checkpoints, distinguishing executed proof from source hypotheses and planned scenarios.
- Keep review snapshot provenance separate from later focused proof; no-comments review output alone is neither a final-code review nor behavioral evidence.
- Preserve failed attempts and isolated fixture/tool recovery; count distinct selected cases rather than repeated executions. Static CI wiring and Python-version typing are not executed platform/interpreter coverage.
- No new general repository/skill/documentation cleanup is authorized. Broader lessons may be noted here without starting #204/#200 or unrelated work.
- Tracking is plan-only. Beads was not requested and availability was not probed.

## Next steps

1. **Trusted host / existing DebugpyCode owner — archive the completed implementation plan as part of the entrusted Git closeout.** Stage this exact authorized untracked `.github\plans\FIX_191_AUTORELOAD_PLAN.md`, then `git mv` it to `.github\plans\archived\FIX_191_AUTORELOAD_PLAN.md`. **Exit:** only the archived authoritative copy exists and is included in the scoped branch change. The planner does not perform this operation; no PR creation is authorized by using the current `debugpy-pr-preparation` archival procedure.
2. **Trusted host / existing DebugpyCode owner — complete the originally authorized scoped branch-only Git closeout.** Preserve every existing origin fetch entry; read remote HEAD after the first push, then add only the `heejaechang-autoreload-implementation` mapping and fetch/verify if needed. Perform the entrusted non-force commit/pull --rebase/push sequence with `Copilot-Session: e9fecaa5-5384-40c6-9d2b-4cbda9210461` and `Co-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>`. **Exit:** actual successful commit/push and remote/upstream 0/0 plus clean readbacks are available, without inventing future SHAs or overwriting unrelated mappings.
3. **Trusted host / existing DebugpyCode owner → coordinating parent — provide the factual handoff.** **Exit:** report actual archive/Git outcomes, scoped implementation/quality/native evidence, R1's pre-final-delta provenance, and explicit Windows/interpreter/symlink/coroutine/fork/CI limits. No unresolved required product or actionable selected-review work is assigned. Do not require the plan to name its own future commit or request metadata-only follow-up commits; no PR, issue closure, merge, release, new controller, issue, or review owner is authorized.
