# Fix #381: Send `cwd` in terminal module launches

**Status:** Implementation PR-ready — targeted native validation and required local candidate review are complete. Archival, linked PR publication, Watcher setup, independent GitHub approval, required CI, and merge remain pending.

## Context

- Source issue: [microsoft/debugpy2#381](https://github.com/microsoft/debugpy2/issues/381). PR: not yet created.
- Impact: A DAP client that requires `runInTerminal.arguments.cwd` can reject a terminal module launch when the launch configuration omits `cwd`.
- Goal: Both terminal modes always send a string in that field. An omitted directory leaves the terminal's initial working directory unchanged; an explicit directory is preserved exactly. The module executes and exits successfully in all four cases.
- Scope: The adapter's terminal request producer and the existing DAP regression and terminal harness. Leave `internalConsole` and elevated PID attach unchanged. The approved closeout is a linked PR, one persistent source PR Watcher, and a protected merge after independent review.

## Constraints & policies

- Use the existing DAP integration scenario file `tests/debugpy/test_run.py` and the existing terminal harness. Preserve adapter/launcher boundaries and Python 3.10+ runtime compatibility.
- Use isolated Windows x64 CPython 3.13.12 and focused native DAP validation. Exercise monitoring and settrace where applicable and run the relevant packaged selection. Record actual backend and installation layout; distinguish unsupported or unrun combinations from passes.
- Require actual native source review before publication, and retain exact evidence privately. Record only sanitized summaries here; do not include host paths, capture dumps, or private receipts in the published archive.
- No unrelated changes, spike, profiling, prolonged benchmarks, broad local tests, second issue workflow or PR monitor, release, or Agent assessment.
- The planner owns this artifact only. At the ready-for-PR checkpoint, the planner records status; the trusted source PR-preparation owner handles archival at the required confirmation gate and publishes within the entrusted scope. Keep later checkpoints on the archived path, not a second active plan.

## Acceptance Contract

1. **Observable change:** A DAP client receives a required string `cwd` on every terminal module launch request, including when no directory was requested.
2. **Success criteria:** Compare the decoded `runInTerminal.arguments.cwd` to the exact expected string before the test launcher translates it, so neither omission nor `null` can pass. Verify the module starts in the expected directory, produces its expected output, and exits with code 0 in every case.
   - [x] `integratedTerminal`, omitted `cwd` → present `""`; inherit the terminal's initial directory.
   - [x] `externalTerminal`, omitted `cwd` → present `""`; inherit the terminal's initial directory.
   - [x] `integratedTerminal`, explicit `cwd` → exact supplied string; start in that directory.
   - [x] `externalTerminal`, explicit `cwd` → exact supplied string; start in that directory.
   - **Observed:** On the unchanged adapter, both omitted cases failed at the required `cwd` lookup (`KeyError`, surfaced by `MessageDict` as `AssertionError`), and both explicit cases passed. After the fix, all four passed in the targeted source monitoring and non-editable package runs.
3. **Regression guard:**
   - [x] The test terminal launcher maps `""` to process inheritance only at subprocess spawn, without masking a missing DAP field or rewriting an explicit path.
   - [x] The unchanged `internalConsole` module path passed its targeted monitoring control.
   - Elevated PID attach remains unchanged by scope; no executed coverage is claimed for it.
4. **Scope boundary:** Correct the terminal DAP request and its focused coverage. Do not change launch defaults, other transports, or the other launch/attach paths.

## Strategy

1. Add the final, uninstrumented 2×2 regression and run it before editing the adapter. The two omitted cases must fail on the missing required field and the two explicit controls must pass.
2. At the terminal request boundary, encode the existing no-change value (`None`) as `""`. Preserve the explicit string. Translate the empty string back to process inheritance only when the test terminal launcher spawns its subprocess. Rerun the same regression to demonstrate all four cases pass.
3. Complete the targeted native backend and packaged validation and actual source review before handing off the exact candidate for PR preparation. Record any remaining validation limits without treating them as passes.
4. The source PR-preparation owner archives the completed implementation plan, commits/pushes and opens the linked PR. Use its single persistent source Watcher for review, CI and conflicts. Do not merge unless independent review and live protection requirements hold for the exact head; use a head-guarded merge without bypass and verify the result on live `main`.

## Work items

| Item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Confirm issue, scope and acceptance | Complete | DebugpyFix / planner | Approved contract and limits are recorded. |
| Reproduce and verify root cause | Complete | DebugpyFix | Direct wire evidence distinguishes omitted and explicit `cwd`; RCA gate and adversarial check both accept the same evidence. |
| Establish the final regression on the product baseline | Complete | Implementer | Uninstrumented 2×2 scenario records 2 expected failures and 2 passing explicit controls before the product edit. |
| Correct the terminal request and harness boundary | Complete | Implementer | The same 2×2 scenario passes; the explicit path is preserved exactly and excluded launch/attach paths are untouched. |
| Validate the final change | Complete | DebugpyFix | Focused native DAP results cover applicable monitoring/settrace and packaged installation on the isolated reported interpreter; evidence and remaining limits are recorded. |
| Review the candidate before publication | Complete | Source `_DebugpyCodeReviewer` / DebugpyFix | Independent local review covers the full candidate; any material findings are addressed and affected behavior is revalidated. No actionable findings were reported. |
| Archive the plan and publish the linked PR | Pending | Source PR-preparation owner | Plan closeout is recorded, the trusted owner archives it, and the reviewed changes are committed and pushed to the linked PR. |
| Watch the published PR | Pending | Persistent source PR Watcher | One owner handles review feedback, CI and conflicts; outstanding gates are visible. |
| Obtain independent GitHub approval and required CI | Pending | Independent GitHub reviewer / CI | The current PR head has independent GitHub approval and passes the required checks. Recheck both if the head changes. |
| Merge and verify | Pending | Authorized merge owner | Live protection requirements hold for the approved, checked head. Merge is guarded by that head SHA without bypass. The PR is `MERGED` and its reported merge SHA is reachable from live `main`. |

## Investigation log

- 2026-12-07, supplied handoff: The full issue was read; it had no comments or artifacts. The product baseline was clean at `ad9e721ec13db6a5a30ef1b84b1f2aef5f55d7a6`.
- Windows x64 CPython 3.13.12 with monitoring selected: raw DAP and receiver observations confirmed the required field was missing in both omitted cases; both explicit controls passed. All four modules printed and exited 0 in that probe. The byte-capture probe was removed from the checkout.
- Verified root cause: The adapter's `launchers.spawn_debuggee` conditionally omits the required field when the internal no-change value is `None`. The explicit path branch preserves the string. The same direct wire evidence received `RCA_GATE: PASS` and `RCA_ADVERSARY: SURVIVED`; debugger inspection was not necessary to distinguish the branches.
- 2026-12-07, supplied checkpoint: `tests/debugpy/test_run.py::test_run_module_terminal_cwd` ran all four cases against the unchanged adapter in the standard harness, without the byte-tap probe. The two missing-field failures and two passing explicit controls are recorded in the acceptance contract. The scoped fix encodes `None` as `""` only in the `runInTerminal` arguments in `src/debugpy/adapter/launchers.py`; the harness maps that sentinel to inherited `Popen` cwd.
- Source `run.py` call for `debugpy_native_matrix`, Windows x64 CPython 3.13.12:
  - `DEBUGPY_USE_SETTRACE=0`: 10 targeted monitoring cases passed — the four new cases, the `internalConsole` module control, four filename-quoting cases, and the launcher-supervisor harness case.
  - `DEBUGPY_USE_SETTRACE=1`: 4 targeted settrace cases passed.
  - Matrix receipt (relative private reference): `regression-after/matrix.json`, SHA-256 `7f6b9cef51ce4410c4a38a903e01f1e0f6daaa16f6c380ab79bcc9496492f008`.
- `tox -e py313 -- tests/debugpy/test_run.py::test_run_module_terminal_cwd` (non-editable): all four passed. The test report showed `debugpy` loaded from the test venv's `site-packages`.
- `ruff check src/debugpy/adapter/launchers.py tests/debug/session.py tests/debugpy/test_run.py`, `lint-imports --no-cache` (3 contracts), and `git diff --check` passed. `ruff format --diff` showed only unrelated baseline hunks in `tests/debug/session.py`; no unrelated reformatting was made.
- 2026-12-07, supplied checkpoint — **Optional App ReviewService attempt:** No valid review result was returned. The sole bootstrap prompt was blocked, and handle parsing failed before attachment or configuration. Shutdown evidence for the identified child showed no user, model, assistant, or tool execution. The child did not receive the candidate or act on the worktree or remote. This does not establish a formal native owner join. The failed call was not replayed, and no alternate controller was started.
- 2026-12-07, supplied checkpoint — **Completed local candidate review:** An independent, read-only native task using the source `_DebugpyCodeReviewer` reviewed the full three-file candidate against `ad9e721ec13db6a5a30ef1b84b1f2aef5f55d7a6`. The full-index binary diff SHA-256 `79124d931f0f00114c67aaa1fd8e601c9d2ddd7f08f6e740c98a1b3806c4641b` was independently matched on readback. No actionable findings were reported. Review confirmed exact `cwd` handling, unchanged excluded paths, regression placement, expected DAP output, and exit code 0 using the retained validation evidence: 10 source monitoring passes, 4 source settrace passes, and 4 non-editable package passes. The local reviewer did not give GitHub approval.
- At handoff, no substantive code edits followed review. Live `main` and the candidate base still matched. No branch had been pushed and no PR had been created.

## Decisions

- 2026-12-07 — Keep the existing no-change behavior; represent it on the terminal DAP request as a present empty string. This satisfies the required field without choosing a new directory.
- 2026-12-07 — Translate the empty string only at subprocess spawn in the test terminal launcher. The regression must observe the actual DAP string, not only the harness result.
- 2026-12-07 — Keep local source review, persistent Watcher work and protected merge as distinct gates. A changed PR head requires rechecking the review and protection gates before merge.
- 2026-12-07 — The verified user relay selected direct DebugpyFix for #381, not Fix Loop or a specific ReviewService receipt. The source `debugpy-code-review` skill permits proportionate local candidate review, and the repository instructions and live rules did not prescribe a specific automated pre-PR review service. The completed read-only review satisfies the required local gate; it is not a waiver. Independent GitHub approval and required CI remain separate requirements.

## Risks / unknowns

- Module execution alone did not expose the DAP contract violation in the reproduction. The final regression checks both the exact decoded field and the resulting process behavior.
- Post-fix evidence is limited to the listed targeted Windows x64 CPython 3.13.12 selections. The live VS Code UI and other platforms and interpreters were not exercised. This is not callback-specific coverage or a full matrix.
- The linked PR's live head, checks, review and mergeability are not yet known. If any protection gate is unmet, do not bypass it.

## Learnings

- Keep protocol representation and process semantics separate: DAP requires a string, while process inheritance is represented differently at spawn. A passing module exit is not evidence that the DAP payload was valid.

## Next steps

1. **Trusted host / source PR-preparation owner:** At the required confirmation gate, archive the plan and publish the reviewed candidate through the normal linked PR workflow. Exit when archival is complete and the linked PR exists. Use the archived plan for follow-ups.
2. **Source lifecycle owner:** Hand the published PR to one persistent source PR Watcher. Exit when that owner is tracking review feedback, required CI, and conflicts for the PR.
3. **Independent GitHub reviewer / CI:** Obtain independent GitHub approval and passing required checks on the current PR head. Recheck both if the head changes.
4. **Authorized merge owner:** Only if approval, required CI, and live protections are satisfied for that exact head, perform a head-guarded merge without bypass. Exit when the PR is `MERGED` and its reported merge SHA is reachable from live `main`.
