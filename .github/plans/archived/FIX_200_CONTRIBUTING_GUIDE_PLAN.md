# Issue #200: Refresh the contribution guide

**Status:** Documentation implementation, acceptance, and original commit/push closeout complete; this same authoritative plan remains archived. Implementation is ready for newly authorized PR preparation/publication and persistent source PR-monitor continuation.
**Current phase:** Publication handoff pending: create/reuse the branch's PR, then hand off to the persistent source PR Watcher. The prior plan-only closeout checkpoint is committed and pushed in `0c42bd94d29aed89576efac88903fbc4166f47ef`. No PR creation, CI, review, or monitor startup is claimed; merge/release remain unauthorized.
**Date:** 2026-11-10.
**Kind:** Feature, documentation only.
**Tracking:** This file is authoritative; Beads was not requested or used.

## Context

- **Source issue:** [microsoft/debugpy2#200 — Make sure CONTRIBUTING.md is up to date](https://github.com/microsoft/debugpy2/issues/200).
  The approved handoff reports it OPEN, assigned solely to `heejaechang`, with
  the documentation label, an empty body, no comments, and no attached artifacts.
- **Goal / user impact:** A contributor can follow `CONTRIBUTING.md` using the
  actual current setup, quality tools, supported tox environments, test
  prerequisites, and editor integration, without legacy v1 guidance or broken
  local references.
- **Original authority:** `PLAN_REQUEST: MATERIALIZE`, `AUTHORITY_SOURCE: approved_handoff`.
  The entrusted native DebugpyCode handoff selects only issue #200, supplies the
  completed investigation and settled decisions below, and authorizes scoped,
  validated commit/push. That original task did not authorize a PR or issue closure.
- **Current continuation authority:** The coordinator forwarded the new human
  instruction verbatim: "follow as the agent said. create PR and start pr monitor."
  It explicitly withdraws the earlier no-PR restriction and authorizes normal
  plugin PR preparation/publication and persistent source monitoring, reusing
  existing owners/results rather than creating duplicates. Return the actual
  PR URL and running monitor URL/status. This is publication authority, not
  document/report-only authority; issue closure, merge, and release are not requested.
- **Deliverables:** Refreshed `CONTRIBUTING.md`; only the directly invalidated
  warning in `docs/onboarding.md`; this native plan.
- **Non-goals:** README issue #204, repository-policy changes, runtime features,
  tests, dependency declarations, CI, Python-support changes, automation-pack
  changes, issue closure, merge, or release. The newly authorized PR/monitor
  continuation does not reopen implementation or require an active plan copy.
- **Native session:** `2e7cd43e-58b2-4948-b97e-6dc3c0d0c62c`.
- **CLI/private-artifact session:** `c3feb548-3c62-4641-9654-e4561fc687a0`.
- **Worktree (`workspace_root`):** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-200-make-sure-contributing-md-is-up-to-date-afba78`.
- **App-managed branch:** `heejaechang-contribution-guide`.
- **Publication target:** `microsoft/debugpy2`, head
  `heejaechang-contribution-guide`, supplied base `main`.
- **Initial state, supplied by caller:** Clean at
  `7b947c3066d527faafabb07cc4834b335b9009a1`; no branch upstream configured.
- **Private artifacts (`artifacts_root`):** `C:\Users\hechang\.copilot\session-state\c3feb548-3c62-4641-9654-e4561fc687a0\files`.
- **Issue repository binding (`issue_repository`):** `microsoft/debugpy2`.
- **Selected target interpreter (`target_python`):** `C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe`.
  All four binding fields are explicit and immutable; never omit the selected
  interpreter or substitute a constructor default.
- **Current pack root:** `C:\Users\hechang\.copilot\installed-plugins\_direct\debugpy-eng-0.2.39-plugin`.
  Earlier installation-root observations remain historical.
  Keep the inherited binding; do not retarget this server or publish private evidence.

## Constraints & policies

- `_DebugpyPlanner` is the sole plan writer. Native DebugpyCode owns the two
  documentation edits and their checks; the planner does not implement, run
  checks, use Git, discover strategy, or publish.
- Preserve the CLA text's meaning and existing contribution policy. Do not edit
  `README.md`, support declarations, manifests, runtime code, tests, CI, or the pack.
- Describe the existing Python support: `setup.py` declares `>=3.9` and
  classifiers 3.9–3.15. Do not redefine that range.
- Describe backend applicability accurately: Python 3.12+ uses `sys.monitoring`
  when available unless `DEBUGPY_USE_SETTRACE=1`; otherwise tracing uses
  `sys.settrace`. Examples do not constitute backend-validation evidence.
- This is documentation-only work. Use focused documentation consistency,
  local-link/example checks, direct review, and `git diff --check`; do not
  install tooling, manufacture debugger red/green tests, or require a runtime
  suite, typecheck, matrix run, or editor UI test.
- Preserve unrelated work. Retain exact executed documentation-check outputs in
  private artifacts and distinguish source observations from executed commands.
- The trusted host already archived this plan before substantive commit/push.
  The planner must not move, archive, or delete it; follow-ups keep this same
  archived path without another archival move or an active copy.
- Original native closeout was scoped to validated commit/push, with required
  coauthor/session trailers for this session, remote reconciliation, and clean,
  up-to-date verification; that closeout and its prior bookkeeping are persisted.
  Current human authority additionally entrusts PR preparation/publication and
  persistent source PR Watcher continuation, including its feedback/CI/conflict
  retries. Do not substitute Agent merge or another dispatcher, start duplicate
  monitors, or infer merge/release authority.

## Acceptance Contract

1. **Observable change:** The contribution guide's tools, versions, paths, test
   commands, and editor examples agree with the actual current repository and
   the owning Python Debugger extension schema.
2. **Success criteria:**
   - [x] No Python 2.7/3.5–3.8 test requirements, `ptvsd` badge, nonexistent
     workspace guidance, or `tests/test_requirements.txt` guidance remains.
   - [x] Refreshed badges/direct links are appropriate and every new local
     Markdown target resolves; the malformed extension link is corrected.
   - [x] The isolated developer setup respects the existing supported Python
     range, and Ruff/architecture-lint commands match the actual configuration.
   - [x] Tox examples use existing supported IDs and cover selected-version,
     focused, coverage, and develop-versus-packaged use without invented environments.
   - [x] Direct pytest examples use the actual requirements and
     `-Xfrozen_modules=off`; the existing free-threaded base-requirements route
     and applicable cross-backend commands are explained without execution claims.
   - [x] Harness bands and log options are accurate, without asserting that all
     focused internal tests are process-free.
   - [x] The complete VS Code launch snippet is valid, uses the Python Debugger
     extension and `type: debugpy`, and overrides `debugAdapterPath` to the
     existing repository `src/debugpy/adapter` directory, not the package root.
   - [x] Only the obsolete onboarding warning is replaced with a link to the
     refreshed contribution guide; the remaining onboarding content is unchanged.
3. **Regression guard:**
   - [x] The implementation-checkpoint diff contained only the two approved
     contribution-documentation surfaces and this required then-active plan.
     Trusted-host archival and the final scoped diff were subsequently completed
     in C, as recorded in the closeout checkpoint below.
   - [x] CLA meaning, contribution policy, and Python-support declarations remain
     intact; no runtime, test, dependency, CI, version-policy, or README edits occur.
4. **Scope boundary:** Issue #200 documentation implementation only. No README
   #204 work, runtime behavior change, tooling installation, or unsupported
   validation claim. Separately authorized PR publication/monitoring is lifecycle
   continuation, not a reopened implementation contract; issue closure, merge,
   and release remain outside scope.

Checked boxes are satisfied by the caller-supplied static documentation evidence
and direct review recorded below. They do not assert execution of contributor
examples, debugger behavior, or editor UI validation. Separate closeout evidence
below records the completed archival and substantive Git closeout.

## Strategy

The approved investigation settles strategy; no discovery or RCA is requested.
The phases below describe the completed original documentation/commit/push
task. The newly authorized publication continuation is bounded in Next steps;
implementation remains closed and this plan stays archived.

1. **Refresh contributor documentation:** Native DebugpyCode replaces
   demonstrated stale guidance using the supplied source observations, preserves
   the CLA, and makes only the directly necessary onboarding correction.
2. **Verify the documentation contract:** Perform focused consistency,
   local-link, and example checks plus direct documentation review and
   `git diff --check`. Capture exact commands, outputs, scope, and limits
   privately. Contribution examples remain unexecuted unless separately recorded.
3. **Checkpoint and close out:** Send this planner a bounded `UPDATE` containing
   actual edits/check results and requested status changes. The trusted host then
   archives the plan, inspects the final diff, commits, reconciles the appropriate
   remote ref with `pull --rebase`, pushes this exact branch, verifies clean and
   up to date, and returns the commit/branch/plan/evidence handoff to the parent.

## Work items

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| A | Source investigation and settled decisions | Complete, supplied handoff | Native DebugpyCode | Issue, configuration, stale documentation, and extension evidence supplied; no further strategy discovery needed. |
| P | Authoritative native plan | Complete | `_DebugpyPlanner` | Required sections, acceptance contract, supplied evidence, limits, and bounded closeout recorded here. |
| D1 | Refresh `CONTRIBUTING.md` | Complete | Native DebugpyCode | Current setup, tooling, test/backend, link, and editor guidance satisfies the static documentation acceptance contract; CLA byte-identical. |
| D2 | Correct adjacent onboarding warning | Complete | Native DebugpyCode | Only the four-line obsolete warning changed to link to the refreshed guide; normalized-newline comparison confirms all other content unchanged. |
| V | Direct documentation checks and review | Complete | Native DebugpyCode | 35 static checks passed; direct full-diff review found no remaining actionable in-scope defects; `git diff --check` passed; exact outputs and limits recorded below. |
| U | Bounded completion checkpoint | Complete | `_DebugpyPlanner`, on caller request | Supplied implementation/check facts, hashes, limits, and readiness recorded at the implementation checkpoint, before trusted-host archival; completion recording uses this same archived plan. |
| C | Archive, final diff, commit, and push | Complete — original closeout and prior bookkeeping persisted | Trusted host / native DebugpyCode | Plan archived without active duplicate; substantive commit `1f532bedf6feb81e7ec95171462852194b70d805` and later plan-only closeout commit `0c42bd94d29aed89576efac88903fbc4166f47ef` pushed; supplied pre-UPDATE HEAD/upstream match the latter and the branch is clean at entry. |
| H | Return parent handoff | Complete — factual result accepted for delivery | Native DebugpyCode | Actual substantive SHA, branch, archived plan, evidence, limits, and recovered tracking facts accepted for priority delivery to the coordinating parent; parent reading/execution and an additional final receipt are not asserted. |
| PR | Newly authorized PR preparation/publication | Ready — pending host publication | Trusted host / native DebugpyCode | Finish direct diff/template review, create/reuse the current branch's PR into supplied base `main` in `microsoft/debugpy2`, and return its actual URL without duplicate publication or unsupported validation claims. |
| M | Persistent source PR Watcher handoff | Pending actual PR | Trusted host / source PR Watcher | One persistent source monitor owns feedback/CI/conflict retries; verify its selected-PR URL and running monitor URL/status using the explicit binding and host-supported detached process ownership. No Agent merge, parallel monitor, merge, or release. |

## Investigation log

Entries retain the facts and pending state at their historical checkpoint.
Current authority and persistence are recorded in the publication-continuation
checkpoint below; earlier active-plan, pending-C/H, unpersisted-bookkeeping,
and no-PR/no-monitor statements describe only their historical task scope.

### Approved handoff observations — not re-executed by this planner

- **Issue:** `gh issue view 200 --repo microsoft/debugpy2 --json number,title,body,comments,assignees,labels,state,url`
  was executed by the caller. Artifact listing with
  `gh api repos/microsoft/debugpy2/issues/200/artifacts?per_page=30&page=1`
  succeeded with no entries. No issue images or artifact bodies need inspection.
- **Stale guide:** The caller observed the `ptvsd` badge, Python 2.7/3.5–3.8
  requirements, Flake8/Black instructions, nonexistent `debugpy.code-workspace`,
  wrong test-requirements path, malformed extension link, and incomplete legacy
  VS Code `type: python` launch example.
- **Support/tox:** `setup.py` declares `>=3.9` and classifiers 3.9–3.15.
  `tox.ini` defines `py{39,310,311,312,313,314,315}{,-cov}`, installs
  `tests/requirements.txt`, sets `DEBUGPY_TEST=1`, invokes
  `python -Xfrozen_modules=off -m pytest`, passes `DEBUGPY_USE_SETTRACE` and
  `DEBUGPY_TESTS_FULL`, and supports `domaincov`. These are configuration
  observations, not tox executions.
- **Requirements/free-threading:** `tests/requirements.txt` includes
  `requirements-base.txt` plus gevent. The base file contains pytest, pytest-xdist,
  pytest-cov, pytest-timeout, importlib_metadata, psutil, django, flask, numpy,
  and requests. Existing free-threaded CI uses base requirements and direct
  pytest because gevent is unavailable there and tox discovery differs.
- **Quality/CI:** GitHub CI runs Ruff `check .` with Python 3.12; onboarding
  establishes Ruff formatting. Azure Pipelines also uses
  `PYTHONPATH=src lint-imports`; `pyproject.toml` has layered import contracts,
  Ruff line length 88, and target `py312`. Smoke groups cover Python 3.9/3.15
  on supported platforms; full workflows cover 3.9–3.15 and 3.14t/3.15t.
  The caller found no Markdown-specific checker. No CI or lint execution is claimed.
- **Harness/backends:** `pytest.ini` uses `tests`, timeout 90, and default manual
  deselection. `tests/debugpy` supplies DAP scenarios; `tests/tests` supplies
  focused internal tests, some spawning subprocesses. Hooks expose
  `--debugpy-log-dir` and `--debugpy-log-passed`. The tracer selects monitoring
  or settrace as described above; document both applicable contributor paths.
- **Actual interpreter observation:** The caller executed read-only interpreter
  verification using
  `C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe`:
  Windows x64 CPython 3.13.12, `sys.monitoring` available. No packages were
  installed; automation Python remains separate. This proves neither debugger
  execution nor a passing test.
- **Owning extension:** Public `microsoft/vscode-python-debugger` evidence read
  through `gh api` establishes `type: debugpy` and the launch/attach
  `debugAdapterPath` string override. The adapter factory passes that path
  directly to the chosen Python executable; its default is
  `bundled/libs/debugpy/adapter`, and a factory unit test covers custom override.
  The approved repository target is `src/debugpy/adapter`; no UI test is claimed.
- **Adjacent document:** Onboarding's warning to disregard legacy v1
  `CONTRIBUTING.md` is directly invalidated by this correction. Replace only
  that warning with a link; do not absorb README #204.
- **Policy/startup evidence:** The caller read complete root policy
  `native-sessions/fb8de80e497048049cfe2aa94748d5f3/root-policy.txt`, SHA256
  `1db567f70cfeec2849d980912c23b3e90418949d6337973c732fb76bc4d3d735`,
  and found no subdirectory `AGENTS.md`. A toolset identity attempt failed with
  “Toolset content changed during identity capture”; one bounded retry succeeded:
  `issue-200/startup/toolset-identity-retry.json`, SHA256
  `2a8e654e59fdd4393a4534f2ba750cf9d5970934b17a8f0d84faf9fcc415887e`.
  Source version 0.2.39/fingerprint
  `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`
  matched the running-MCP import receipt, PID 36540. Installed/source scopes
  differ (861/635 files); host-loaded agents/skills matching disk remains unknown.
- **Nonblocking tool failure:** A supplementary pack search for commit-trailer
  wording failed because `git grep` exited 128 in the installed pack without
  `.git`. No workaround or shared-plugin modification is planned.

### Materialization checkpoint

- The planner inherited the supplied roots and selected interpreter, read the
  complete bound policy and designated agent, and used pack plan conventions
  because the target `.github/plans/README.md` and target plan did not exist.
- Binding without the supplied target interpreter was rejected; repeating the
  same roots with that explicit interpreter succeeded without retargeting.
  Fresh planner identity evidence is private at
  `issue-200/planner/toolset-identity.json`, SHA256
  `32f89fb47bb69569c07f11cedaa9dab0d510936bda485dfe8e7c79435c4a7f3a`;
  source fingerprint still matches the import receipt; host-load status is unknown.
- No documentation implementation, documentation checks, Git commands, tests,
  debugger runs, installations, editor UI validation, or publication were
  performed by the planner. V, U, C, and H remain pending.

### Implementation completion checkpoint — 2026-11-10

The following implementation and executed-check results are supplied by the
owning native DebugpyCode session. This planner records them without re-running
checks, reading product source, operating Git, or independently claiming runtime
validation. Historical materialization/startup observations above are preserved.

- **Actual edits:** `CONTRIBUTING.md` now preserves the CLA text exactly, uses
  the current repository CI badge and a local `LICENSE` link, and describes
  Python `>=3.9` / current tox 3.9–3.15, isolated editable setup, Ruff lint/format,
  import-linter, actual tox IDs and focused/coverage/develop-versus-packaged
  examples, direct pytest requirements and `-Xfrozen_modules=off`, the existing
  free-threaded base-requirements route, both applicable tracing-backend
  examples, current harness/log settings, and complete valid VS Code launch
  JSON using `type: debugpy` and `src/debugpy/adapter`.
  Nonexistent workspace/requirements paths and obsolete v1 tool/version
  guidance were removed.
- **Adjacent scope:** Only the four-line obsolete warning in
  `docs/onboarding.md` was changed. README, runtime, tests, manifests, CI,
  repository policy, and support declarations remain unchanged; the native
  plan is the only other authorized surface.
- **Additional source observations:** The caller read
  `docs/adr/0002-pid-injection.md`, which establishes runtime gdb on Linux,
  lldb on macOS, and platform inspection permissions. The guide distinguishes
  these attach-to-PID test prerequisites from C tooling needed only to rebuild
  checked-in native libraries. `tests/pytest_hooks.py` confirms
  `--debugpy-log-dir` and `--debugpy-log-passed`. No native build or PID-attach
  execution occurred.
- **Executed static consistency command:** The caller ran the exact command
  below on Windows x64 CPython 3.13.12; it exited **0** with **35 passing static
  checks**. This private one-off read-only script is not a repository tool or
  test. Exact stdout is retained at
  `issue-200/validation/documentation-checks.txt`, relative to the private
  artifacts root in Context.

```text
C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe C:\Users\hechang\.copilot\session-state\c3feb548-3c62-4641-9654-e4561fc687a0\files\issue-200\validation\check_contribution_docs.py C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-200-make-sure-contributing-md-is-up-to-date-afba78
```

- **Actual passing static checks:** All 16 local link occurrences; onboarding
  link; 14 balanced code fences; parseable complete launch JSON and existing
  adapter `__main__.py` target; AST-read package support metadata; tox
  environment expansion and all used IDs; actual tox requirements and
  frozen-module invocation; free-threaded CI requirements route;
  Ruff/import-linter configuration correspondence; pytest defaults;
  implementation-backed backend override and tox passthrough; existing sample
  paths; byte-identical CLA section; normalized-newline exact comparison
  proving only the onboarding warning changed; legacy removal; and scope
  restricted to the two documents/native plan.
- **Checker-reported content SHA256:** These are normalized UTF-8 content
  hashes, not newly computed planner hashes or hashes of the stdout files.

| Content | SHA256 |
| --- | --- |
| `CONTRIBUTING.md` | `707a056bc37e2156ab628eab1d18fd9a5228f9833d6024612f628984d6474f4e` |
| `docs/onboarding.md` | `88536b63571985512287043f0e154b142262a3ffa88e3a6355b8e00edf2c4049` |
| CLA section | `786d43e984b96f1c9048abbc3abcd0c2986d0ef659969c29c18889ae9a642357` |

- **Executed diff hygiene and direct review:** `git diff --check` passed,
  exit **0**; exact output/marker is
  `issue-200/validation/diff-check.txt`. Direct inspection of the full
  two-document diff found no remaining actionable defects within scope.
  No additional review agent/service was selected for this documentation-only
  change.
- **Executed badge-destination check:** The caller's
  `gh api repos/microsoft/debugpy2/actions/workflows/ci.yml` returned the active
  workflow `CI` at `.github/workflows/ci.yml`, confirming the new badge
  destination.
- **Executed pre-closeout Git observations:** The caller's
  `git ls-remote --heads origin heejaechang-contribution-guide` succeeded with
  no branch returned; a first-push collision is not known. Git log inspection
  established existing trailer spelling `Copilot-Session`. Synchronization,
  final commit, push, clean/up-to-date verification, and parent handoff remain
  unperformed at this checkpoint.
- **Required attribution for future C closeout:** Use
  `Co-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>`
  and this host's own CLI session identity,
  `Copilot-Session: c3feb548-3c62-4641-9654-e4561fc687a0`.
  The owning app project-session ID is
  `2e7cd43e-58b2-4948-b97e-6dc3c0d0c62c`; never substitute another issue's ID.
  Recording these values does not assert that a commit exists.
- **Designated planner continuation:** Original synchronous planner agent
  `fb6bfab7-e6ca-4214-8272-51a1df6639b7` is idle after MATERIALIZE.
  A native `write_agent` UPDATE attempt was rejected without delivery because
  it supports background agents, not this synchronous agent, and required a new
  task for follow-up. This bounded native task continues the same authoritative
  `PLAN_PATH` and designated planner ownership; no concurrent planner writer,
  parallel plan/controller, or discovery was created.
- **Inherited binding:** Keep the worktree and private artifacts root in
  Context and the selected target Python shown in the executed command.
  The complete fresh policy was read from
  `native-sessions/fb8de80e497048049cfe2aa94748d5f3/root-policy.txt`.
  This UPDATE does not retarget roots, recapture identity, or retry the failing
  pack search; earlier failures and evidence remain preserved.
- **Explicit validation limits:** No pip/dependency installation, tox/pytest
  runtime suite, Ruff/import-linter execution, debugger-backend behavior proof,
  Python/platform matrix, native build, or VS Code UI validation was performed
  or needed for this documentation-only change. External extension
  schema/factory reads are source evidence, not execution. Host-loaded
  agent/skill byte equality remains unknown.
- **Checkpoint state:** D1, D2, V, and U are complete; the applicable static
  documentation success/regression criteria are satisfied. The plan is still
  **untracked and active**. The trusted host will stage this exact authorized
  plan and archive it with `git mv` to
  `.github/plans/archived/FIX_200_CONTRIBUTING_GUIDE_PLAN.md`, then perform C/H.
  Archival, Git closeout, and parent handoff have not happened here. No PR,
  issue closure, monitoring, merge, or release is requested.

### Substantive closeout checkpoint — 2026-11-10

Historical checkpoint: its then-pending bookkeeping and commit/push-only
authority are superseded by the publication-continuation checkpoint below.

Caller-supplied executed results; the planner performed no Git, tests,
publication, or identity recapture. This entry records only the observed
substantive commit, not a future commit containing this bookkeeping UPDATE.

- **Archival/scope/checks:** The trusted host staged the exact authorized plan
  and used `git mv` to this archived path, verified the active path absent and
  archived file present, and staged only `CONTRIBUTING.md`, `docs/onboarding.md`,
  and this plan. Staged and unstaged `git diff --check` passed; no unstaged
  changes remained. Before commit, `git fetch --prune --quiet origin` completed
  and `git stash list` was empty.
- **Substantive commit/reconciliation:** Commit
  `1f532bedf6feb81e7ec95171462852194b70d805`,
  subject `docs: refresh the debugpy2 contribution guide`, on
  `heejaechang-contribution-guide`, contains only those three files.
  `git pull --rebase origin main` succeeded with the branch already up to date;
  supplied `origin/main` base was
  `7b947c3066d527faafabb07cc4834b335b9009a1`.
  Actual trailers are
  `Co-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>`,
  `Copilot-Session: c3feb548-3c62-4641-9654-e4561fc687a0`, and
  `Copilot-App-Session: 2e7cd43e-58b2-4948-b97e-6dc3c0d0c62c`.
- **Successful push, then tracking-check failure:**
  `git push --set-upstream origin heejaechang-contribution-guide` created the
  remote branch successfully. The following upstream divergence check failed
  with `fatal: upstream branch refs/heads/heejaechang-contribution-guide not stored as a remote-tracking branch`.
  Read-only diagnosis found the explicit narrow `remote.origin.fetch` list
  omitted this branch; `git ls-remote` independently confirmed the pushed
  commit. This was not a failed push.
- **Scoped tracking recovery:**
  `git remote set-branches --add origin heejaechang-contribution-guide`, then
  `git fetch --no-tags origin heejaechang-contribution-guide`, appended only
  this branch's fetch mapping and preserved all existing mappings.
- **Observed clean/remote proof before this UPDATE:** Actual status reported
  `Your branch is up to date with origin/heejaechang-contribution-guide` and
  `nothing to commit, working tree clean`.
  `git rev-list --left-right --count HEAD...@{upstream}` returned `0 0`;
  `git ls-remote --heads origin heejaechang-contribution-guide` returned exactly
  `1f532bedf6feb81e7ec95171462852194b70d805`. These observations predate this
  plan-only edit and do not claim this checkpoint is already committed/pushed.
- **Additional syntax evidence/output hashes:** Both PowerShell fenced
  examples passed read-only parsing with
  `System.Management.Automation.Language.Parser::ParseInput`; contributor
  commands were not executed. Exact output is
  `issue-200/validation/powershell-examples.txt`. The existing 35 static checks
  and runtime/matrix/editor/lint execution limits remain unchanged.
  Actual output-file SHA256 values are
  `issue-200/validation/documentation-checks.txt`:
  `b299b90073a4be899ec4ab6179f15b88837e5c2320dc826628963868bde71191`;
  `issue-200/validation/diff-check.txt`:
  `31cf2fdb7add39319cbe2a557a8a1e940788a6f50ed73da63638a8233281a8f8`.
- **Factual parent-result handoff:** A message to coordinating project session
  `23f36cb1-a056-4ffe-b1fd-5d21768c4cc6` was accepted for priority delivery. It
  supplied the actual substantive SHA/branch/archived plan/evidence/limits,
  exact recovered tracking issue, clean/up-to-date remote proof, unchanged
  out-of-scope surfaces, and no-PR/no-closure boundary. It explicitly said only
  plan-checkpoint bookkeeping remained before a final receipt, and that the
  parent should not treat the worktree as ready for archival until that receipt.
  No parent reading or execution is asserted.
- **Remaining boundary:** No contribution-policy question, in-scope defect,
  or implementation work remains. No stash, runtime/service, package
  installation, unowned cleanup, PR, issue closure/comment, monitoring, merge,
  or release was created by this task. The trusted host will persist this
  plan-only entry under its existing commit/push authority and send the final
  factual receipt; no new task/controller or recursive checkpoint naming its
  own future bookkeeping commit is required.

### Publication-continuation checkpoint — 2026-11-10

The following facts are supplied by the current coordinator. This bounded
UPDATE records authority, persistence, status, and handoff only; it does not
reopen implementation or perform Git, checks, publication, service startup,
identity recapture, new issue creation, child delegation, or an archival move.

- **New human authority:** The coordinator forwarded this instruction verbatim:
  "follow as the agent said. create PR and start pr monitor."
  It explicitly withdraws its earlier no-PR restriction. Normal plugin PR
  preparation/publication and persistent
  source monitoring are now entrusted; reuse rather than duplicate, and return
  the actual PR URL and running monitor URL/status. This is a new publication
  continuation, not report/document authorization. Merge/release were not requested.
- **Prior closeout persistence:** The previous plan-only closeout checkpoint
  is already committed and pushed in observed commit
  `0c42bd94d29aed89576efac88903fbc4166f47ef`, following substantive commit
  `1f532bedf6feb81e7ec95171462852194b70d805`. The old bookkeeping is no longer
  pending. The prior parent-result completion message was accepted for delivery;
  no parent reading or additional final-receipt delivery is asserted.
- **Supplied entry-state Git/PR observations:** Before this bounded edit,
  `heejaechang-contribution-guide` was clean, and local HEAD/upstream both matched
  `0c42bd94d29aed89576efac88903fbc4166f47ef`.
  `gh pr list --repo microsoft/debugpy2 --head heejaechang-contribution-guide --state all --json number,title,state,isDraft,url,baseRefName,headRefName,headRefOid`
  returned an empty list. No PR exists for this branch as observed, and no
  monitor was started by the earlier task. These observations predate this
  UPDATE; they do not claim persistence of this new edit or any publication result.
- **Designated writer continuity:** Retained writer
  `77b4031e-23ca-444a-a332-d36c2515ef71` is unavailable: native `write_agent`
  returned `No agent found`; the agent may have been cleared. This fresh bounded
  native `_DebugpyPlanner` task continues sole designated writer ownership on
  this same archived `PLAN_PATH`; no concurrent writer, discovery, new plan,
  or active copy is created.
- **Binding/policy:** Preserve all four explicit binding fields and session
  identities in Context. The parent reasserted the full binding and read the
  complete fresh policy
  `native-sessions\e9ae163d36634d38b4aa6f9c8fad9014\root-policy.txt`, SHA256
  `24fd311e52596bae81ec1a33048617787c1f1ea31667644105864fcaf95a0ef7`.
  This planner reasserted the same four-field binding and read that complete
  returned policy without retargeting. The current pack root is the direct
  0.2.39 installation in Context, not the earlier historical hashed root;
  no restart or plugin patch is authorized.
- **Supplied fresh identity, not recaptured here:**
  `issue-200\pr-startup\toolset-identity.json`, SHA256
  `c40ab2369b0d044125842a6f47e69a7e8aa1adfcc0d5c3bc7ec2db7fe83ed6b4`.
  Source 0.2.39 fingerprint
  `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda`
  matches the running-MCP import receipt, PID 37600. Host-loaded agents/skills
  equality remains unknown; identity evidence implies no runtime behavior proof.
- **Readiness and unchanged limits:** The supplied diff against `origin/main`
  contains exactly the two approved documentation surfaces and this archived
  plan; `git diff --check origin/main...HEAD` passed. Documentation is unchanged
  since the retained 35 passing static checks, 16 local link occurrences, and
  two PowerShell parses. All no-runtime/no-matrix/no-UI and other execution
  limits above remain intact; no packages were installed. `.github` pull/PULL
  filename searches found no PR template. The native host is finishing direct
  diff/template review before publication; its completion is not claimed here.
- **Publication and persistent owner — planned, not started:** Target the
  current `microsoft/debugpy2` repository, head `heejaechang-contribution-guide`,
  supplied base `main`. Source PR Watcher owns feedback/CI/conflict retries,
  not Agent merge or another dispatcher. Host-retained MCP lifetime is not
  proven, so the supplied launch plan is the standalone source command
  `uv run --locked --no-project --script C:\Users\hechang\.copilot\installed-plugins\_direct\debugpy-eng-0.2.39-plugin\run.py monitor-pr <actual PR number>`,
  with explicit worktree/`target_python`/`artifacts_root`/`issue_repository`
  from Context and host-supported detached process ownership. The host will
  verify the selected-PR URL and source running status; do not also open/start
  a second native monitor alongside the standalone owner.
- **Current state:** Documentation acceptance and original closeout are
  complete, this same plan remains archived, and implementation is ready for
  PR preparation/publication. PR creation/reuse and the persistent monitor
  handoff remain pending. No new PR, CI, review, monitor startup, merge, or
  release result is claimed. This UPDATE does not require another planner
  checkpoint naming its own future commit.

## Decisions

| Date | Approved decision | Rationale |
| --- | --- | --- |
| 2026-11-10 | Preserve CLA and policy; restrict edits to the guide, necessary onboarding correction, and plan. | Resolve only issue #200 without absorbing README #204 or changing support/runtime scope. |
| 2026-11-10 | Replace obsolete setup/tooling/test guidance with the supplied current repository facts. | Contributor instructions must describe actual Ruff, architecture lint, requirements, tox, direct-pytest, and tracing routes. |
| 2026-11-10 | Use the Python Debugger extension's complete `debugpy` launch configuration and adapter-directory override. | Owning extension schema/factory evidence establishes the correct integration. |
| 2026-11-10 | Verify documentation directly; no runtime red/green, matrix, typecheck, tooling installation, or UI test required. | No debugger behavior changes; source consistency, links, examples, and diff hygiene are the relevant proof. |
| 2026-11-10 | Under the original task scope, the same planner records a bounded checkpoint; trusted host archives and performs scoped commit/push only. | Preserve source-of-truth ownership and the original lifecycle authorization; the later human publication continuation is recorded separately below. |
| 2026-11-10 | Mark D1/D2/V/U and applicable static documentation acceptance complete; leave C/H as trusted-host closeout only. | Supplied 35-check evidence, hashes, direct review, and passing diff hygiene satisfy the documentation contract without claiming runtime proof or future Git actions. |
| 2026-11-10 | Continue the same plan through this bounded native task after the synchronous planner follow-up was rejected without delivery. | Preserve designated writer ownership without a concurrent planner, new discovery, or parallel lifecycle. |
| 2026-11-10 | Accept the new human-authorized PR publication and persistent source PR Watcher continuation; keep the same archived plan and completed documentation acceptance. | The coordinator explicitly withdraws the earlier no-PR restriction. Original PR/monitor prohibitions remain history, not current authority; merge/release remain unauthorized. |
| 2026-11-10 | Continue sole planner ownership in this fresh bounded task after retained writer `77b4031e-23ca-444a-a332-d36c2515ef71` became unavailable. | Native follow-up returned `No agent found`; no old writer can accept the UPDATE and there is no concurrent writer. |

## Risks / unknowns

- Documentation implementation and applicable static acceptance are complete
  on the supplied executed checks and direct review. This same plan is archived
  without an active duplicate; C and the accepted-delivery factual H are complete.
- The prior plan-only completion checkpoint is committed and pushed in
  `0c42bd94d29aed89576efac88903fbc4166f47ef`; its old persistence task is complete.
  Supplied clean/remote observations predate this new UPDATE. No parent reading,
  additional final receipt, or persistence of this new edit is asserted.
- Contributor commands have not been executed as test/debugger/editor workflows.
  The read-only CPython observation, 35 static documentation checks, and two
  PowerShell syntax parses are not matrix or debugger-backend behavior coverage.
- The initial missing upstream and post-push narrow-fetch tracking issue are
  resolved by the supplied scoped recovery. Latest supplied pre-UPDATE local
  HEAD and upstream both match later closeout commit
  `0c42bd94d29aed89576efac88903fbc4166f47ef`, after the historical substantive
  commit `1f532bedf6feb81e7ec95171462852194b70d805`.
- Host-loaded agent/skill byte equality is unknown; identity evidence does not
  attest it. The reported identity/search failures do not authorize pack changes.
- No contribution-policy question, in-scope defect, or additional implementation
  work remains. Any new scope or decision
  conflict must return to the caller rather than being resolved by this planner.
- PR creation/reuse and persistent source monitor startup are authorized but
  still unobserved. Host-retained MCP lifetime is unproven; verify the one
  standalone owner's actual selected-PR URL and running monitor URL/status.
  No CI/review outcome, merge, or release is established by this readiness update.

## Learnings

- Keep contributor documentation aligned with the actual repository configs and
  the owning editor extension, rather than inheriting legacy debugger guidance.
- Distinguish DAP scenarios from focused internal tests without equating the
  latter with process-free execution; distinguish example commands from evidence.
- Final documentation-check results and remaining limits are captured in this
  bounded checkpoint. No additional docs/skills/policy edits are authorized.

## Next steps

Documentation acceptance, substantive closeout, prior plan-only persistence,
and the accepted-delivery factual parent-result handoff are complete. Only the
newly authorized publication/monitor continuation remains; do not reopen
implementation, create an active copy, or move/archive this plan again. No
recursive planner checkpoint naming this UPDATE's own future commit is required.

1. **Trusted host / native DebugpyCode — PR preparation/publication:** Finish
   the current direct diff/template review and create/reuse the branch's PR in
   `microsoft/debugpy2`, head `heejaechang-contribution-guide`, supplied base
   `main`. Preserve this archived plan, completed documentation acceptance,
   and all validation limits; reuse any existing PR rather than duplicate it.
   **Exit:** Return the actual PR URL and truthful publication state, without
   asserting CI/review outcomes or any merge/release.
2. **Trusted host / persistent source PR Watcher — monitor handoff:** Use the
   supplied standalone launch plan in the latest checkpoint with all four
   explicit binding fields and host-supported detached process ownership.
   Verify the selected-PR URL and running source status; retain one owner for
   feedback/CI/conflict retries, not Agent merge or a second native monitor.
   **Exit:** Return the actual PR URL and running monitor URL/status. Monitor
   startup is not complete until observed; merge/release remain unauthorized.
