# Issue #252: stabilize autoreload recovery tests

## Context

- Issue: [microsoft/debugpy2#252](https://github.com/microsoft/debugpy2/issues/252).
- Kind: bugfix; tests only.
- Status: archived; implementation, regression validation, local review, host
  archival, and final candidate checks complete on supplied evidence. W10 is
  partially complete; commit/push/PR and W11 source Watcher handoff remain pending.
- Current PLAN_PATH: `.github/plans/archived/FIX_252_AUTORELOAD_RECOVERY_PLAN.md`.
  Keep this archived source of truth; do not create an active duplicate.
- Goal: stabilize the recovery integration test against intermediate
  truncate/write observations while preserving precise completed-source
  diagnostics and recovery assertions.
- User impact: reliable regression coverage without weakening diagnostic,
  retained-reference, state, breakpoint, or stepping checks.
- Authority: approved_handoff — current DebugpyFix approved RCA gate/adversary
  handoff and original direct user request for issue #252 end-to-end in the
  existing session. This plan materializes the supplied decisions, not a new
  investigation or strategy.
- Branch: `heejaechang-stabilize-autoreload-recovery-test`.
- Supplied starting revision: `a2274c8c28f71f166123e4715036abce988004da`.
- No PR has been supplied at this checkpoint.
- Non-goals: product changes, production parser or policy changes, merge,
  release, new coordinator, dependency installation, environment mutation,
  or Python 3.15 work.

## Acceptance Contract

1. **Observable change**: recovery integration edits expose completed source
   rather than incidental truncate/write boundaries; deliberate incomplete
   writes retain deterministic separate coverage.
2. **Success criteria**:
   - [x] Completed syntactically invalid source produces the precise
     `SyntaxError` diagnostic expected by the recovery test.
   - [x] Completed structurally invalid source produces its precise structural
     diagnostic, correlated with that completed edit rather than stale output.
   - [x] A synchronous real `AutoReload.poll` scenario deliberately observes
     truncation, invalid source, and valid recovery without a background thread
     or timing sleeps.
   - [x] Retained references preserve the last working function and state
     through rejection, and preserve the required identity while reflecting
     the recovered implementation after a valid edit.
   - [x] Recovery integration edits use closed sibling non-Python temporary
     files and atomic replacement, with bounded Windows `PermissionError`
     handling and temporary-file cleanup.
   - [x] Fault injection proves retry success and retry exhaustion without
     actual sleeps.
3. **Regression guard**:
   - [x] Existing state, breakpoint, and stepping assertions remain intact.
   - [x] Applicable launch and attach coverage remains intact for monitoring
     and settrace.
   - [x] Verification passes without investigative split-write instrumentation.
4. **Scope boundary**: tests and test helpers only; no production edits or
   generic diagnostic relaxation. Publication and one persistent source watcher
   are entrusted, but merge and release are not.

## Constraints & policies

- Continue in the existing worktree and branch; do not create another
  coordinator or substitute another checkout.
- The planner alone writes this plan. It does not implement, run checks,
  operate Git, archive, or publish.
- Use the native regression harness and the already prepared isolated native
  Python 3.14.6 environment; preserve the original selected interpreter.
- Reuse the prepared native environment receipt. For `native_tests`, supply
  `expected_revision` equal to the full starting HEAD above and
  `require_clean: false` as approved for the implementation validation.
- Do not install dependencies, mutate existing environments, or introduce
  Python 3.15.
- Preserve monitoring/settrace and launch/attach parity in applicable coverage.
- Retain actual failing and passing evidence privately. This plan contains
  portable summaries and relative evidence references, not private raw logs.
- Use direct native acceptance evidence and the source ReviewService.
  Additional impact/coverage assistance follows the existing validation owner;
  it does not replace acceptance proof or add a competing review workflow.
- At ready-for-PR, the planner records status only. The trusted host performs
  archival before candidate validation, commit, push, and PR preparation.
  Subsequent updates use that archived plan path, not a new active copy.
- Handoff monitoring to one detached persistent source PR Watcher; no merge
  or release authority is implied.
- The target plan README was absent at materialization. The installed pack's
  `.github/plans/README.md` supplies the fallback conventions.

## Strategy

### Phase 1 — Preserve the accepted diagnosis (complete)

Carry forward the controlled real-DAP reproduction, passing unchanged
baseline, RCA gate pass, and survived independent adversary challenge.
No production parser defect has been established.

### Phase 2 — Tests-only fix spike (complete on supplied results)

Approved suggested approach, subject to verification in the existing tests:
remove investigative split-write behavior from recovery integration edits and
use a closed sibling non-Python temporary file with atomic replacement.
Exercise bounded access-conflict retry and cleanup through fault injection.
Separately cover deliberate truncation, invalid source, and recovery through
synchronous real polling without sleeps or a background thread.

The spike must distinguish current completed-write diagnostics from stale
timeline/correlation observations and retain recovery/reference assertions.
Specific test locations are for the implementer to verify; no unverified
file/function location is prescribed here.

### Phase 3 — Native acceptance and review (complete on supplied results)

First obtain the smallest direct proof of the coherent test change, then run
the full native two-file selection for monitoring and settrace with applicable
launch/attach cases. Record exact selection, environment, results, unsupported
combinations, and remaining limits. Run the source ReviewService and address
accepted findings within the entrusted tests-only scope.

### Phase 4 — PR preparation and source watcher (partially complete)

Record ready-for-PR only after implementation, acceptance, and review closeout.
The host has archived the plan and validated the candidate on supplied evidence.
Commit, push, and PR preparation remain with the host within original authority.
Then establish the single detached
persistent source PR Watcher and retain its durable handoff. CI/review work
remains distinct from implementation completion and does not authorize merge.

## Work items

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W1 | Issue and acceptance acquisition | Complete (supplied) | DebugpyFix host | Full issue snapshot acquired; zero comments; acceptance retained above. |
| W2 | Controlled reproduction and RCA | Complete (supplied) | Investigation owner | Actual empty-file rejection explains the controlled precise-SyntaxError assertion failure; unchanged baseline retained. |
| W3 | RCA gate and adversary | Complete (supplied) | Gate/adversary owners | `RCA_GATE PASS`; `RCA_ADVERSARY SURVIVED`; independent failing controlled rerun retained; no unresolved disproof reported. |
| W4 | Atomic-save and deterministic polling spike | Complete (supplied) | Implementer | Tests-only change meets completed-source, truncation, structural-correlation, reference, and recovery acceptance without investigative split-write. |
| W5 | Bounded Windows retry coverage | Complete (supplied) | Implementer | Injected retry success/exhaustion and cleanup proven without actual sleeps. |
| W6 | Direct behavior/evidence verification | Complete (supplied) | Implementer / native validation owner | Acceptance contract proven again without investigative instrumentation; actual before/after evidence and limits recorded. |
| W7 | Full native two-file validation | Complete (supplied) | Native validation owner | Applicable monitoring/settrace and launch/attach coverage passes using the prepared receipt; exact outcomes retained. |
| W8 | Source local review and closeout | Complete (supplied) | Source ReviewService / host | Review completed; no actionable findings; informational comment dispositioned by host with no edits required. |
| W9 | Ready-for-PR milestone | Complete (supplied) | Host reporting to planner | W4–W8 closed; plan status updated through bounded UPDATE; no planner archival. |
| W10 | Host archival and publication | Partially complete (supplied): archival and final candidate checks complete; commit/push/PR pending | Trusted host / publication owner | Plan archived before candidate validation, commit/push/PR; candidate validated and entrusted PR published; archived path retained. |
| W11 | Persistent watcher handoff | Pending | Source PR Watcher / host | Exactly one detached source watcher owns monitoring with durable PR/plan/evidence handoff; merge/release remain excluded. |

## Investigation log

All execution claims below are supplied by the approved handoff or bounded
caller updates; the planner
has not rerun tests or independently reinterpreted the evidence.

| Checkpoint | Supplied outcome | Private evidence reference |
| --- | --- | --- |
| Issue acquisition | Complete snapshot; zero comments | `issue-252/continuation-snapshot.json/acquisition.json` |
| RCA | Controlled boundary in real DAP monitoring-launch observed an empty-file `ReloadError`, then failed the expected `SyntaxError` assertion; generic rejection selection is the test producer | `issue-252/rca-evidence.md`; `issue-252/controlled-boundary-before/tests.json` |
| Unchanged baseline | 14/14 native tests passed | `issue-252/native-baseline-retry/tests.json` |
| Adversary | Independent controlled rerun reproduced failure; gate PASS and adversary SURVIVED; initial challenge complete, action `run` | `issue-252/adversary-controlled-recheck/tests.json` |
| Environment preparation | Isolated native Python 3.14.6 already prepared; original selected interpreter preserved | `issue-252/native-preparation-retry/environment.json` |
| Tests-only fix spike | Atomic test saves plus separate deterministic boundary test passed 8/8 | `issue-252/fix-spike/tests.json`; SHA-256 `23d50d0f1b44a800c8f03112d5848b4bb777eaf4c095fd53e238ba8c6fee2498` |
| Full native selection, monitoring operation | 66/66 passed using reused prepared receipt, expected revision `a2274c8c28f71f166123e4715036abce988004da`, `require_clean: false` | `issue-252/validation-monitoring/tests.json`; SHA-256 `fcbb708fd9cf5dfd2411ff03bafaf8cb2dad01888b992d8a410d6056df28fae4` |
| Full native selection, settrace operation | 66/66 passed with the same receipt and revision/dirty-tree parameters | `issue-252/validation-settrace/tests.json`; SHA-256 `7adec4525495aec4a2682f8463ed27f4b66ffc5d0ad9a068175b68a4c2f8dd1b` |
| Source local review | `ReviewService.ai_review_local` lightweight review completed; full/valid/approval_eligible true; no actionable findings. Host dispositioned the single info comment endorsing atomic separation and bounded retries/cleanup as informational; no edits required | `issue-252/source-review` |
| Direct diff check | Passes, as supplied by host | No separate artifact reference supplied |
| Host archival | Host staged the exact untracked ready plan, then used `git mv` to the current archived PLAN_PATH; filesystem check found the original active path absent and archive present; scoped Git status showed the exact archive addition and only two test modifications | No separate artifact reference supplied |
| Archived final native candidate | Deterministic poll test, bounded retry tests, and full parametrized recovery integration passed 8/8; same prepared environment and original full HEAD, source changes unchanged, no investigative instrumentation | `issue-252/archived-candidate-validation/tests.json`; SHA-256 `84a283be935ad8165b7d6a393b93740fd4f310f25c76b6cd3cb78cfb8e9055ab` |
| Final lint and whitespace checks | Source uv locked/no-project `check.py ruff check tests/debugpy/test_autoreload.py tests/tests/test_autoreload.py` passed; `git diff --check` and cached diff check passed | No separate artifact reference supplied |
| Remote and PR preparation checks | Exact-head all-state `gh pr list` returned `[]`; `git ls-remote` found head absent; refreshed `origin/main` equals original HEAD; branch tracks `origin/main`, intended PR base `main`; source template search found no PR template | No separate artifact reference supplied |

Prepared receipt SHA-256:
`e17fbd4c6ea774def26b0b93a3948c4a8f82f9b1057f258f16992125e1e246dd`.

### Implementation and validation closeout — 2026-11-12 (caller-supplied)

- Final changes are tests only. `write_source` in
  `tests/debugpy/test_autoreload.py` publishes a closed sibling `.tmp` via atomic
  replacement for three recovery-test edits. Retry is bounded to 100
  `PermissionError` attempts, with at most 99 sleeps of at most 10 ms and
  `finally` cleanup. Existing diagnostic, state, retained-reference, breakpoint,
  and stepping assertions are unchanged.
- Retry tests inject 0, 2, and 100 conflicts; preserve the old destination
  through failed replaces; and assert final contents, exact attempts/delays,
  and cleanup. These tests do not actually sleep.
- `tests/tests/test_autoreload.py::test_poll_observes_truncate_write_and_recovers`
  executes real polling synchronously, without a worker thread or sleeps:
  BEFORE, then empty source while `open(wb)` remains open, yields an important
  structural `ReloadError`; flushed invalid source yields an important
  `SyntaxError`. Retained/bound references remain before and state is preserved.
  Valid body bytes reload retained/bound references to after with identical
  function/state identity, and the next poll produces no duplicate. All pass.
- Both full native runs select `tests/tests/test_autoreload.py` and
  `tests/debugpy/test_autoreload.py`. Both files parameterize real monitoring
  and settrace; recovery exercises launch and CLI attach. In-test
  `assert_backend` verifies the active engine/callback and worktree debugger
  import. The generic operation field `backend_execution_verified` remains
  false and is not used as proof. Final behavior verification has no
  investigative instrumentation.
- Source local review is not GitHub approval or merge readiness. At this
  implementation closeout, external CI, final candidate validation, archival,
  and publication remained pending; see the subsequent checkpoint below.

### Host archival and final candidate checks — 2026-11-12 (caller-supplied)

- The host staged the exact untracked ready plan, then used `git mv` to
  `.github/plans/archived/FIX_252_AUTORELOAD_RECOVERY_PLAN.md`. Filesystem
  verification found the original active path absent and archive present;
  scoped Git status showed the exact archive addition and two test
  modifications only. This archived plan remains the current source of truth.
- After archival, the focused native candidate selectors covering the
  deterministic poll test, bounded retry tests, and full parametrized recovery
  integration passed 8/8 at the archived-candidate evidence reference and
  SHA-256 above. The same prepared environment and original full HEAD
  `a2274c8c28f71f166123e4715036abce988004da` were used; source changes were
  unchanged and there was no investigative instrumentation.
- Source uv locked/no-project `check.py` Ruff validation passed for both test
  files. The command included `--no-sync`, but uv reported that it is a no-op
  for inline scripts and prepared its isolated PEP 723 check environment
  (58 packages). This was not repeat native-test preparation or mutation of
  the original selected/native prepared interpreters. The exact native
  preparation receipt was reused successfully for the subsequent candidate
  run. Both working-tree and cached `git diff --check` passed.
- Remote duplicate checks found no exact-head PR in any state (`[]`) and no
  remote head. `origin/main` was refreshed and remained at original HEAD
  `a2274c8c28f71f166123e4715036abce988004da`. The existing branch tracks
  `origin/main`; intended PR base is `main`. No source PR template was found.
- W10 is partially complete: archival and final candidate checks are recorded;
  commit, push, and publication remain pending. W11 remains pending and no
  monitor exists. The planner did not rerun validation or operate Git.

### Root-cause assessment — supplied, not independently re-investigated

- **ROOT_CAUSE:** recovery-test caller assigns completed-content meaning to
  the first generic rejection from an in-place save.
- **VERIFIED:** targeted real-DAP failing assertion on forced empty observation;
  original/full evidence is retained.
- **FIX_SPIKE:** atomic test saves plus separate deterministic boundary test
  passed 8/8 at the exact fix-spike reference and SHA-256 above.
- **APPROACH:** test producer correction, no production changes; not surface
  suppression. The completed-source and deliberate incomplete-write cases are
  separated without relaxing their diagnostics or recovery assertions.
- Assessment remains bounded to the controlled causal evidence and supplied
  post-change results; historical CI source bytes and spontaneous recurrence
  are unclaimed. The first failed workflow and inert probe remain untouched.

## Decisions

| Date | Decision | Rationale |
| --- | --- | --- |
| 2026-11-12 | Materialize the approved handoff without discovery or renewed RCA | Gate/adversary strategy authority was supplied explicitly. |
| 2026-11-12 | Keep precise completed-source diagnostics and isolate deliberate incomplete-write coverage | Controlled evidence identifies intermediate file observation, not an established production parser defect. |
| 2026-11-12 | Use the approved tests-only atomic-save/polling spike and bounded retry coverage | Separates completed edits from intentionally truncated source while covering Windows access conflicts. |
| 2026-11-12 | Reuse the prepared native environment and receipt | Explicitly avoids installation and environment mutation. |
| 2026-11-12 | Leave archival/publication with the trusted host and monitoring with one source watcher | Preserves planner ownership boundaries and the original lifecycle scope. |
| 2026-11-12 | Accept W4–W9 and the implementation/regression acceptance checks as complete on supplied observations | 8/8 spike and both 66/66 native runs support the tests-only producer correction; original failing evidence and attribution limits remain retained. |
| 2026-11-12 | Close source local review without further edits | Full/valid/approval-eligible review has no actionable findings; host assessed the sole info comment as informational, not GitHub approval. |
| 2026-11-12 | Record ready-for-PR preparation, leaving W10/W11 pending | Host archival must precede final candidate validation and commit/push/PR; source Watcher handoff follows publication. CI, GitHub review, merge, and release are not completed by this checkpoint. |
| 2026-11-12 | No pack version/lock changes or release work apply | No pack source was modified; target uses versioneer; no release was requested. |

## Risks / unknowns

- Execution is limited to Windows AMD64 CPython 3.14.6; no full interpreter/OS
  matrix or Python 3.15 execution is claimed.
- Retry coverage is deterministic fault injection; no broader OS/interpreter
  coverage follows from the supplied Windows results.
- Historical CI bytes and spontaneous recurrence have not been established.
- External CI and GitHub review remain pending. Local review is not GitHub
  approval or merge readiness; archived final candidate checks have passed on
  supplied evidence, but commit/push/PR and source Watcher handoff remain
  pending. No monitor exists at this checkpoint.
- Host-loaded agent/skill equality remains unknown. The supplied source
  disk-at-import fingerprint is
  `4e9b128e74bf23788ca22294a4176a5fb9eb5712e23e4bcbcc7e44be81281efc`;
  it does not prove host-loaded definitions.
- Generic operation `backend_execution_verified: false` is not backend proof;
  the recorded backend claim rests on the supplied in-test assertions.

## Learnings

- Distinguish incomplete file observations from diagnostics for completed source;
  generic rejection alone does not establish a parser defect.
- Deterministic synchronous polling and fault injection can separate intended
  boundary coverage from incidental integration-test timing.
- Capture any further proven lessons during implementation/review closeout;
  none are claimed beyond the supplied evidence at this checkpoint.

## Next steps

1. **Trusted host / publication owner:** commit, push, and prepare/publish the
   entrusted PR against `main`, retaining the completed candidate evidence and
   current archived PLAN_PATH
   `.github/plans/archived/FIX_252_AUTORELOAD_RECOVERY_PLAN.md`; do not create
   an active duplicate. Exit: actual commit/push/PR evidence retained and
   reported; W10 is completed only on that report.
2. **Source PR Watcher / host:** establish the single standalone detached
   persistent source Watcher after publication with durable PR/archived-plan/
   evidence handoff.
   Exit: watcher receipt retained; W11 completed only on actual handoff.
   External CI and GitHub review continue under that owner; merge and release
   remain excluded.
