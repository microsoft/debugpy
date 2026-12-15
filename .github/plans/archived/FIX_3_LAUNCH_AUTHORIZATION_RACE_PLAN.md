# Issue #3: native launch regression archival handoff

## Context

Issue: <https://github.com/microsoft/debugpy2/issues/3>; native DAP coverage/accurate historical closeout.
**PR preparation in progress: archival/final checks done; commit/push/PR pending. No merge readiness.** Updated 2026-11-11.
Merged [PR #75](https://github.com/microsoft/debugpy2/pull/75), `df5823f1daeb054ef24cf33b616403cc46789c04`, corrected the producer; this change is test-only.
Base: `4a26b14a22216b134712454c414466fd290ede10`; entrusted commit/push/PR/CI/review lifecycle. **Never merge.**

## Constraints & policies

Real native Session/debuggee/socket/auth; no mocks. No product/dependency/manifest/threshold changes. Preserve original journey, private evidence, owned cleanup/unrelated plans. Host archives/publishes; same writer/archived plan authoritative. Beads unused.

## Acceptance Contract

1. **Observable change:** Native coverage of PR #75, no new product behavior.
2. **Success criteria:**
   - [x] Historical attribution includes executed final-module pre/post replay.
   - [x] Three Windows consoles/supported monitoring/settrace; natural/attachment-first; original entry/continue/backchannel `"done"`/exit/termination.
   - [x] Original uninstrumented journey passes; results/limits below.
   - [x] Local review complete; artifact #1 RCA corrected.
   - [x] Final full Windows GIL candidate selection after verified host archival: 49/49.
   - [ ] Publication, downstream CI/reviews, final artifact #1/readiness/handoff.
3. **Regression guard:**
   - [x] PR #75/original assertions preserved; real ownership checked; no retry/product PID change.
4. **Scope boundary:** Test-only/non-merge lifecycle; no universal transport, editor, new Ubuntu historical-replay or release claim.

## Verified root cause

`servers.Connection.__init__` published, launch attached, then classification mistook its own same-PID session for a replacement and explicitly closed it: downstream disconnect. PR #75 synchronizes established-`self.server` recognition.

Authority: `issue-3-rca-evidence.txt`, `issue-3-rca-gate.txt` (**RCA_GATE: PASS**), `issue-3-rca-adversary.txt` (**RCA_ADVERSARY: SURVIVED**); unchanged historical-cause/test-only scope.

## Strategy

Done: diagnosis/integration/direct validation/local review, host archival/final GIL checks. Remaining: commit/push/PR/CI/reviews/closeout.

## Work items

| ID | Deliverable | Status | Owner | Exit / evidence |
| --- | --- | --- | --- | --- |
| W1 | Recover failure | Done | Entrusted investigator | CI/RCA retained |
| W2 | Cause / existing fix | Done | Entrusted investigator | Executed pre/post proof |
| W3 | RCA gate | Done | Source RCA gate owner | PASS |
| W4 | Independent challenge | Done | Source RCA adversary | SURVIVED; byte checks/replays |
| W5 | Source plan | Done | `_DebugpyPlanner` | Acceptance/evidence/handoff |
| W6 | Native integration | Done | Entrusted implementer | Final module below |
| W7 | Direct validation | Done | Entrusted implementer | Final GIL 49/49; other results below |
| W8 | Uninstrumented journey | Done | Entrusted implementer | Original/natural tests in full no-GIL run |
| W9 | Local source review | Done | Entrusted caller / source review owner | Eligible, no actionable findings |
| W10 | PR-preparation milestone | Done | Entrusted caller supplies facts; `_DebugpyPlanner` writes | Preparation only |
| W11 | Archive / commit / push / PR | In progress | Trusted caller / source publication owner | Archive/final checks done; commit/trailer/push/PR to main pending |
| W12 | CI/review shepherding | Pending | Entrusted caller / SOURCE PR Watcher | Resolve checks/feedback; no merge |
| W13 | Artifact #1 / final status | Pending | Entrusted caller / issue-artifact owner | RCA updated in place, no duplicate; final PR/readiness/handoff pending |

## Investigation log

Caller-supplied results; private-root-relative artifacts, not planner-run tests:

- **Host archival verified:** This archived plan exists; active copy absent, no duplicate or unrelated plan changes. Further updates use this path only.
- **CI:** <https://github.com/microsoft/debugpy2/actions/runs/27722335709/job/82010619121>, Ubuntu 24.04 / CPython 3.14.6t; `ci-original-free-threaded-82010619121.log`. Valid auth/server-info, then attachment/classifier close.
- **Sources:** Locked Windows 3.14.6t no-GIL probe: original `c0106bdce7c075b503a849501a6515bc641765f3`/pre-fix `4e04be4527b000d8e974fdbb64383874985f677b` fail; merged df5823f/current 4a26b14 pass. Pair differs only in classifier product hunk plus mocked unit test; adversary verified bytes/reran pair.
- **Earlier receipts:** `test_authorization_attachment_race.py`, `historical-comparison.json`, `ordered-launch-historical/`, `ordered-before-pr75/`, `ordered-after-pr75/`, `ordered-launch-current-2/`, `adversary-before-pr75/`, `adversary-after-pr75/`. Baseline Windows GIL 36/no-GIL 36, WSL 30 passes: not causal proof alone.
- **Integration:** `tests/debugpy/test_stop_on_entry.py::test_stop_on_entry_with_server_attachment`; original backchannel import/done program retained. Hook gates launch on real constructor completion; returned Session must own the real server.
- **Module SHA-256:** `69ae1bafac9d5a152ec9068b9a0e2b28297b0d4fd2ea904f41af109d83022512`. Exact copy `test_integrated_attachment_regression.py` actually replayed externalTerminal/monitoring/attachment-first: pre-PR75 "is not expecting replacement" close, exit 1; post-PR75 exit 0. `integrated-historical-comparison.json`, `integrated-before-pr75/`, `integrated-after-pr75/`.
- **Final Windows CPython 3.14.6 GIL:** entire stop-on-entry file + `tests/tests/test_adapter_clients.py::test_server_connection_survives_concurrent_session_attachment`: **49 passed, zero failures/errors/skips**, post-archive/unchanged candidate; integrity/owned cleanup verified. `final-candidate-stop-on-entry-gil/tests.json` SHA-256 `1177d19c83e55d3313781c7bc45a320cb0d733eca4c59329758b12d5b57dd0fd`; JUnit SHA-256 `49bc6f9a81083304e1de7f792534e1672c2f4ba69ed0d58ca154eb9bb7d982d8`. Supersedes the privately retained narrower 13-case GIL run.
- **Windows 3.14.6t:** no-GIL checked before/after; entire file + unit guard **49/49**. `validated-stop-on-entry-free-threaded-output.txt`, `validated-stop-on-entry-free-threaded/` (`execution.json`, `junit.xml`).
- **WSL 3.14.10t:** no-GIL, Linux-managed sys.base_prefix verified; `-k externalTerminal`, two runs of **4/4** (8 deselected each), both backends/schedules, 8 passes total. `validated-attachment-linux-focused/runs.json` plus receipts/JUnit/logs.
- **Hygiene:** locked pack `check.py ruff format`, then file `ruff check`/`git diff --check` passed; no environment dependency installation.
- **ReviewService:** `issue-3-local-review`: lightweight=true, HEAD/tracked-uncommitted; complete/valid/non-stale, approval_eligible=true. One informational ordering/identity note; no actionable finding/repair/GitHub submission. Missing-PR-reference note inapplicable; full issue URL in PR body.

## Decisions

2026-11-11: PR75/test-only; separate scheduled/normal proofs. Lightweight fixture review suffices; no broader panel/renewed RCA. Host archives; never merge.

## Risks / unknowns

- CI closed during auth #3; Windows replay may receive #3 before close. No new Ubuntu reproduction, other Unix-console coverage or fresh Ubuntu 3.14.6t historical replay claimed.
- Earlier 25-case Linux run: wrapper's 300-second limit after 13 progress passes, no native failure recorded before cancellation; **not a full pass**. Focused runs completed twice without threshold changes.
- Failed Popen/launcher-PID candidates replaced by real server/Session identity/PID checks, not product PID changes.
- WSL stepping/DrvFS timeouts out of scope; Linux-managed interpreter fixed setup, not harness changes.
- Commit/push/PR, CI/reviews and final handoff pending; local eligibility is not PR approval.

## Learnings

Separate producer/transport, historical/current, owner/launcher PID and scheduled/normal proof; retain platform/timing/cancellation limits.

## Next steps

1. **Trusted caller/publication owner:** Stage final plan/test bytes; commit with required `Co-authored-by` trailer, push, open PR against `main` with full issue URL. Exit: successful commit/push/actual PR URL; none exists yet.
2. **Caller / SOURCE PR Watcher:** Address CI/reviews; final artifact #1/handoff update. Exit: actual downstream readiness, **no merge**. Further planner updates use archived path only.
