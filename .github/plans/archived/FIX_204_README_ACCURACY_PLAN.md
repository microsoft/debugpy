# Fix #204 — README accuracy plan

## Context

- **Issue:** [microsoft/debugpy2#204 — Make sure README.md is up to date](https://github.com/microsoft/debugpy2/issues/204) (OPEN; `documentation`; assignee `heejaechang`).
- **Issue report:** the CI link points to the wrong repository.
- **Goal:** Make `README.md` accurately describe the current `microsoft/debugpy2` repository, its current links, and documented socket-attach behavior without changing debugger behavior.
- **User impact:** readers receive repository-correct CI and license links plus socket-attach guidance that agrees with the current source behavior.
- **Non-goals:** changing the `debugpy` Python package/module or CLI name; changing supported-version or feature tables except for a supplied, grounded discrepancy; changes to `CONTRIBUTING.md`, debugger code, packaging, workflows, dependencies, other documentation, versions, locks, issues #200/#110/#192/#191, merge, release, or direct issue closure. PR creation/reuse and the source PR Watcher are now authorized only for this issue's existing isolated branch.

## Constraints & policies

- This is a documentation-only change: the implementation commit contains only `README.md` and this required plan artifact.
- Preserve the existing `debugpy` package/module and CLI names.
- Retain the README's supported-version and feature tables unless supplied evidence identifies a real discrepancy.
- Do not claim a bug-reproduction receipt or failing-before native result: none is required for this documentation deliverable.
- Do not run product tests, builds, native/DAP/debugger proof, or alter environments for this work. Record actual checks separately from planned verification.
- The original no-PR authorization was superseded on 2026-11-10 by the user's explicit instruction to create/reuse the existing branch's PR and start/reuse the persistent source PR Watcher. This authorization does not permit merge, release, direct issue closure, unrelated implementation, a second controller, or Agent merge.
- The publication/monitor host must use the inherited immutable native binding: workspace root `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-204-make-sure-readme-md-is-up-to-date-0cec94`; artifacts root `C:\Users\hechang\.copilot\session-state\2e7a7289-5e3d-454e-9be9-0357c57f7325\files`; target Python `C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe`; issue repository `microsoft/debugpy2`. It must not substitute a default interpreter or retarget roots.

## Acceptance Contract

1. **Observable change**: readers get repository-correct CI/license links and socket-attach instructions consistent with the current source, not a feature or runtime change.
2. **Success criteria**:
   - [x] Both CI badge href and image identify `microsoft/debugpy2/actions/workflows/ci.yml`; the license link resolves to this checkout's `LICENSE`; all README relative links exist; no stale `gramster/debugpy2` or wrong `microsoft/debugpy` license URL remains. Satisfied by the supplied static documentation verifier and direct final-diff review.
   - [x] The package/module name remains `debugpy`; the supported-version table remains grounded in metadata and the CI matrix; connect wording correctly identifies the connector and listener; the non-loopback example supplies explicit opt-in and its environment-table entry agrees with source. Satisfied by the supplied static documentation verifier and direct final-diff review.
3. **Regression guard**:
   - [x] Debugger code, packaging/workflows/dependencies, other documentation, and existing supported behavior remain unchanged; only `README.md` and this required plan enter the implementation commit. Satisfied by the supplied static scope check; this is not a native behavioral test.
4. **Scope boundary**: README accuracy and this plan only; no runtime behavior change or other documentation work.

## Strategy

### Phase 1 — Apply approved README corrections — complete

Update only the approved README surfaces:

- Correct both CI badge URLs from `gramster/debugpy2` to `microsoft/debugpy2`, retaining the actual `.github/workflows/ci.yml` workflow filename.
- Point the license badge at repository-local `LICENSE` (the repository license is MIT).
- Clarify that this is the v2 development repository while retaining the `debugpy` package/module name, and remove the unneeded legacy Python 2.7 compatibility aside rather than asserting current v1 support.
- Correct connect-mode wording: the debuggee connects to an already-listening adapter.
- Make the non-loopback CLI example explicitly set `DEBUGPY_ALLOW_REMOTE=1`; add the existing variable to the environment table; preserve the arbitrary-code-execution warning and recommend loopback/SSH as the safer alternative.

No other feature-description changes are planned.

### Phase 2 — Documentation-focused verification — complete

Inspect the coherent final README diff against the supplied source evidence. Run the planned standard-library documentation check for the exact badge targets, relative-link existence, connect wording, remote-opt-in wording, and unchanged source/package/version-table surfaces. Run `git diff --check`.

The verification is documentation-specific; no product test, build, native/DAP/debugger proof, or behavioral result is claimed or required.

### Phase 3 — Bounded Git closeout — complete

The trusted closeout owner archived this same plan and completed the authorized scoped commit and push. The successful private receipts establish commit `98c18c770d052137ee109b74982887d28588035e` on `heejaechang-readme-accuracy`, exact remote/upstream match, and a clean worktree. No active #204 plan was recreated.

### Phase 4 — Authorized publication and source monitoring — handed off

The trusted publication host/source PR Watcher must create or reuse this branch's PR against `main`, then start or reuse the same persistent source monitor using the inherited workspace, target interpreter, and private artifacts. It must verify live status and return actual PR and monitor URLs. This is a handoff, not evidence that a PR, monitor, downstream CI, review, merge, or issue closure has completed.

## Work items

| ID | Status | Owner | Deliverable / exit criteria |
| --- | --- | --- | --- |
| W1 | Complete | Implementation owner | Applied only the approved README corrections in Phase 1 while retaining all stated scope boundaries. |
| W2 | Complete | Implementation owner | Directly reviewed the coherent final README diff, completed the supplied static documentation checks and `git diff --check`, and retained actual evidence and stated limits. |
| W3 | Complete | Planner | Recorded supplied actual evidence, work-item status, documentation-only acceptance satisfaction, and bounded handoff without re-strategizing. |
| W4 | Complete | Trusted implementation/closeout owner | Archived this same plan, completed scoped commit `98c18c770d052137ee109b74982887d28588035e` and push on `heejaechang-readme-accuracy`, and established exact remote/upstream match with a clean worktree through supplied private receipts. |
| W5 | Handed off | Trusted publication host / source PR Watcher | Create or reuse the branch PR against `main`; start or reuse the same persistent source monitor with the immutable workspace/interpreter/artifact binding; verify live status; return actual PR and monitor URLs. Do not claim CI, review, merge, release, or issue closure. |

## Investigation log

### Actual supplied evidence (not newly executed by this planner)

- The issue snapshot succeeded: issue #204 is OPEN, labeled `documentation`, assigned to `heejaechang`, has no comments or images, and says: “There is at least one spot (the CI link) that links to the wrong repo.” A later full issue read remains OPEN with the same one-sentence CI-link report and no comments or images.
- `README.md` (656 lines), package metadata, workflow paths and matrices, relevant socket/API source, and existing remote-listener tests were inspected before materialization. No preexisting #204 plan was found; do not modify unrelated active plan `FIX_197_TEMPLATE_AWARE_STEPPING_PLAN.md`.
- Package evidence: `setup.py` declares name `debugpy`, entry points `debugpy` and `debugpy-adapter`, and `python_requires='>=3.9'`. The README's Python 3.9–3.15 and 3.14t/3.15t table matches the `full-tests.yml` matrix. `CONTEXT.md` identifies `MonitoringEngine` for Python 3.12+ and `SettraceEngine` for 3.9–3.11.
- Socket evidence: `public_api.connect()` documents an existing adapter already listening at the address; adapter core creates a client socket and calls `sock.connect()`; non-loopback listening is refused without `DEBUGPY_ALLOW_REMOTE` and recommends loopback/SSH. `listen()` and adapter-client serving enforce this policy. Existing tests covering refusal were inspected, not run.
- The supplied target interpreter was successfully invoked: CPython 3.13.12 x64 on Windows. The separate automation interpreter is MCP CPython 3.14. No debugger dependencies were installed or altered; no native test-environment preparation is needed.

### Implementation and verification checkpoint — 2026-11-10

- Approved README corrections are applied: the CI badge image/href use `microsoft/debugpy2/actions/workflows/ci.yml`; the license badge links local `LICENSE`; the v2 repository is distinguished from the still-named `debugpy` package/module; the outdated v1 Python-2.7 aside is removed; connect mode says the debuggee connects to a listening adapter; and the PowerShell non-loopback example sets `DEBUGPY_ALLOW_REMOTE=1`. Its environment-table entry plus SSH/loopback guidance retain the existing warning.
- The actual verifier command passed with exit 0: `& 'C:\dd\pyrx4\.generated\debugpy-eng-live\environments\target\Scripts\python.exe' 'C:\Users\hechang\.copilot\session-state\2e7a7289-5e3d-454e-9be9-0357c57f7325\files\verify_readme_204.py'`. Output: `PASS`; baseline `7b947c3066d527faafabb07cc4834b335b9009a1`; README SHA256 `50b49f21bbc7e010ff95efc114e981d00edcd4c1cfe32f90e279c2c3033abb0e`. The script and passing stdout are retained privately as `verify_readme_204.py` and `readme-validation.txt`.
- The seven passing static checks cover canonical CI/local-license badge targets; all six README relative links; the unchanged supported-version section against `setup.py` and all nine CI entries (3.9, 3.10, 3.11, 3.12, 3.13, 3.14, 3.14t, 3.15, 3.15t); the sole supported-feature-section connect-direction edit; the remote example/environment row against current API/socket source; only README and this #204 plan changed; and `git diff --check`. The coherent final README diff was reviewed directly against source.
- `gh api repos/microsoft/debugpy2/actions/workflows/ci.yml --jq '{name,path,state,html_url}'` succeeded with `CI`, `.github/workflows/ci.yml`, `active`, and `https://github.com/microsoft/debugpy2/blob/main/.github/workflows/ci.yml`.
- Initial checker recovery: the first private verifier invocation exited 1 because its own regex excluded existing `(free-threaded)` labels. Only the private checker was corrected; README/CI did not require a product change. The exact traceback is retained privately as `readme-validation-initial-failure.txt`; the corrected verifier passed. This is checker recovery, not failing-before debugger evidence.
- Native binding-input recovery: the immediately preceding native UPDATE failed before reads or edits because its bind call omitted `target_python`, causing the server to use its default interpreter and compare the whole context. `debugpy_eng\native_session.py` lines 157–169 identify that behavior. Rebinding with the inherited full original context succeeded idempotently; this is recovered invocation input, not a new server/workspace, restart, shared-plugin change, or competing controller. Private evidence: `planner-checkpoint-failure-events.json` and binding receipt `native-sessions/534d00f9460b40d2b1d7d9cccd8a5910/binding.json` (policy SHA256 `c160ade551169b1652cccfe953d5fb520bef45903385ebec001c5b721fd0b31d`).
- No concurrent plan writer exists. The first MATERIALIZE child is complete; the failed UPDATE child made no plan edits.

### Closeout and publication-authorization checkpoint — 2026-11-10

- Successful private `closeout-receipt.json` and `git-closeout.txt` establish that implementation commit `98c18c770d052137ee109b74982887d28588035e` was committed and pushed on `heejaechang-readme-accuracy`, remote/upstream exactly match, and the worktree is clean. A current supplied read-only fetch/status/log/diff confirmation reports the same HEAD and clean tracked branch; exactly `README.md` and this archived plan differ from `origin/main`.
- The active plan path is absent, this archived plan exists, and no competing plan writer is running. The original README SHA256 remains `50b49f21bbc7e010ff95efc114e981d00edcd4c1cfe32f90e279c2c3033abb0e`; the final documentation checks remain the actual passing evidence in `readme-validation-final.txt`.
- The supplied branch-PR query `gh pr list --repo microsoft/debugpy2 --head heejaechang-readme-accuracy --state all --limit 10 --json number,title,url,state,isDraft,baseRefName,headRefName,headRefOid` returned an empty array. There is no existing branch PR to reuse from that actual read. No PR template was found under `.github`; the trusted publication host is checking the remaining standard template location before drafting.
- Current source/import identity artifact: `identity\pr-publication-20261110`, SHA256 `6f84d23bc11df5acbb45ac7073a51523713791e3f166fc3fd4b2a8848fe87732`. Source fingerprint `9a1f586802017863764766b10154574c9594671aeb3082ca7682a0bd5d179bda` equals the current MCP disk-at-import fingerprint with no drift. Host-loaded agent/skill match remains unknown. Version `0.2.39`; MCP PID `55160`; exposed-code fingerprint `43a1545a0db591cacdf5079b3f9c15996008d1933c5b799d0e461b251dd7937a`.
- This resumption freshly bound installed pack `C:\Users\hechang\.copilot\installed-plugins\_direct\debugpy-eng-0.2.39-plugin` and read complete `native-sessions\08ab926a82a645acb2a452d9bf151673\root-policy.txt`, SHA256 `eed8ceabd4731ac758632a605d3b581f98d6ca029eea8c84264f0c9b98c00643`, with `binding.json` in the same private directory. The supplied owning app session is `a64cc834-5127-4103-9965-1a5e3e0f6872`; CLI session `2e7a7289-5e3d-454e-9be9-0357c57f7325`; parent `23f36cb1-a056-4ffe-b1fd-5d21768c4cc6`.
- The publication host will use the host-supported `create_pull_request` for this current session/branch with actual intended base `main`, and the normal plugin standalone `monitor-pr` command with detached host ownership. It must reuse the source monitor if one already exists; it must not start a second SDK/controller or app Agent merge. Final PR/monitor receipts will remain private evidence and be reported to the parent; they are not current facts.

### Limits

- No product tests, build, native/DAP/debugger proof, or behavior-change evidence was run or asserted because the deliverable is README-only.
- No environment preparation, dependency installation, extra review service, new IssuePipeline, competing controller, PR operation, issue closure, merge, or release has been performed or claimed by this planner update.
- No behavior/code/dependency changes are requested by this continuation. Current actual README diff was directly reviewed again; no broadening was requested.

## Decisions

| Date | Decision | Rationale |
| --- | --- | --- |
| 2026-11-10 | Use this single issue-numbered plan as the authoritative plan for #204. | The issue-specific filename supports pipeline reuse and there was no existing #204 plan. |
| 2026-11-10 | Limit content edits to approved README links, repository/package clarification, connect wording, and remote-listen opt-in guidance. | Supplied investigation grounds these corrections; the authority excludes unrelated documentation and behavior changes. |
| 2026-11-10 | Use documentation-focused static verification rather than product or debugger tests. | The deliverable changes documentation only; supplied source evidence establishes the factual contract. |
| 2026-11-10 | Preserve the issue as OPEN and do not create a PR. | Historical decision under the original commit/push-only authorization; superseded by the later explicit user publication instruction below. |
| 2026-11-10 | Treat the corrected private verifier and full-context native rebind as recoveries, not product failures or strategy changes. | The original checker regex excluded preexisting labels, and the failed planner invocation omitted the immutable selected target interpreter; neither fact required a README or runtime change. |
| 2026-11-10 | Mark W4 complete from the supplied successful Git receipt. | The private receipt and supplied read-only confirmation establish the actual commit, push, exact remote/upstream match, and clean branch; documentation acceptance was already complete. |
| 2026-11-10 | Authorize one bounded PR/publication-monitor handoff for issue #204 and `heejaechang-readme-accuracy`. | The user explicitly instructed: “follow as the agent said. create PR and start pr monitor.” The parent withdrew its earlier no-PR restriction. Scope is PR creation/reuse against `main` and reuse/start of the persistent source PR Watcher only; merge, release, and direct issue closure remain unauthorized. |

## Risks / unknowns

- Static documentation checks establish textual and link consistency only; they do not prove debugger runtime behavior, which is intentionally out of scope.
- The supplied host-loaded agent/skill identity is unknown despite matching disk/import source evidence; do not overstate it.
- A PR and persistent monitor are not yet established facts. Downstream CI, review, merge, release, and issue closure remain unperformed and unclaimed.

## Learnings

- Capture the repository-versus-package naming distinction and the `DEBUGPY_ALLOW_REMOTE` safety requirement in maintained README guidance so future link or socket-documentation updates preserve them.
- If future source changes alter package support, CI workflows, or remote-listen policy, reassess the corresponding README tables and examples using current source evidence.
- Preserve the selected `target_python` together with both roots and issue repository when reasserting a native binding; omitting it changes the compared context even when the roots match.

## Next steps

1. **Trusted publication host / source PR Watcher — W5:** create or reuse the `heejaechang-readme-accuracy` PR against `main`, then start or reuse the same persistent source monitor using the immutable workspace root, artifacts root, target Python, and issue repository recorded above. Verify its live status and return actual PR and monitor URLs to parent session `23f36cb1-a056-4ffe-b1fd-5d21768c4cc6`. **Exit:** private receipts and parent handoff report the actual URLs and live monitor state; no downstream CI/review/merge/release/direct issue closure is claimed.
