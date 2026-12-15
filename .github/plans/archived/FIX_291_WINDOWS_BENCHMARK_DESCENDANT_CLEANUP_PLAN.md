# Fix #291: Make Windows benchmark descendant cleanup deterministic

**Status:** Fixture implementation, focused native and installed validation, Ruff lint and formatting, and targeted scope review are complete. The host completed archival and current-base candidate verification. Commit, push, PR publication, hosted CI, independent PR approval, applicable QA, the source PR Watcher, and merge are pending.

## Context

- Source: [microsoft/debugpy2#291](https://github.com/microsoft/debugpy2/issues/291). Approved baseline: [#346](https://github.com/microsoft/debugpy2/pull/346), merge `9292bc27eab56bca3dcd152eee8a17cf43b92866`.
- Goal and user impact: The existing Windows pytest fixture should prove that a live descendant triggers the shutdown timeout after the root has exited. The current fixture can instead fail waiting for the root, before reaching the behavior it is meant to test.
- Scope: Change only the existing test and this durable plan. Debugger and benchmark runtime behavior, new test-file lists, other PRs, external repos, and installed tooling are out of scope.

## Constraints & policies

- Preserve the existing actor, its creation-owned Windows Job Object, both pytest node IDs, and the `0.1s` timeout under test. Keep process identity tied to the captured descendant; an empty Job count alone does not establish that the specific descendant was cleaned up.
- Validate with the smallest supported Windows AMD64 CPython 3.15.0b3 native and package-installed selections. Record the actual platform, interpreter, selected node IDs and results. Use bounded repetitions only; no CPU profiling, host stress, extended workload, or local matrix claim. Separate monitoring/settrace parity runs are out of scope for this Windows fixture-only change.
- Keep probe bytes, scratch notes, and private execution details outside the worktree and plan. The host completed archival and owns commit, push, PR publication, and one source PR Watcher. Any merge requires hosted checks against current `main`, independent approval and applicable QA, with no bypass.

## Acceptance Contract

1. **Observable change**: The timeout variant reliably reaches the descendant-only wait, rather than spending the tested timeout on root shutdown.
2. **Success criteria**:
   - [x] A bounded setup check proves the root exited with code `0` and the captured descendant is still alive when the unchanged `0.1s` tree wait begins. The existing same-tree native probe verifies that descendant's Job membership.
   - [x] The timed wait yields the intended Job `TimeoutError` with the exact message, not a root `TimeoutExpired`. Setup and cleanup failures cannot satisfy the expected failure.
   - [x] Both variants require complete/forced cleanup, observed exit of the captured descendant, a reaped root, and a nonempty reader list with every reader joined. The existing native probe separately witnesses the forced descendant exit code and zero active Job processes.
3. **Regression guard**:
   - [x] Both existing node IDs and the original actor/Job are retained. The deliberate-error variant still raises the exact deliberate `ValueError` directly.
4. **Scope boundary**: No product or benchmark runtime changes, new test files or workflow lists, or scheduler workaround.

## Strategy

1. Establish the missing fixture precondition. Suggested approach: a bounded root-only setup wait with a successful-exit check, followed by the existing tree wait and exact exception checks. Keep intentional errors distinct from setup and teardown failures.
2. Verify actual behavior without the investigative probe: select both existing node IDs in the native Windows test harness and in the package-installed tox environment (without `--develop`) on the named interpreter. Confirm exact exceptions and full cleanup, then run configured lint/format checks and review the diff for scope.
3. Focused results and limits are recorded here. The host archived this plan and verified the current-base candidate. Publication, hosted checks, approval, applicable QA, monitoring, and merge remain separate from implementation closeout.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Establish scope and acceptance | Done | Planner | Approved handoff and acceptance contract recorded. |
| Reproduce the failure shape and verify cause | Done (handoff) | RCA owners | Root-stage failure and descendant-only timeout distinguished on the real Job; RCA gate and independent replay accepted. |
| Update the existing fixture | Done | Implementer | Both variants meet the ordering, exception, identity and cleanup contract, with native probe evidence for Job membership and emptiness. |
| Run focused native and installed validation | Done | Implementer | Both original variants pass in both selections on the named Windows interpreter; actual outcomes and limits recorded. |
| Check lint, formatting and scope | Done | Implementer | Configured checks pass; targeted review found no actionable issue. Only the existing test and the source plan changed. |
| Archive the plan | Done (host handoff) | Host | This plan is at its archived path; the former active path is absent. |
| Verify the current-base candidate | Done (host handoff) | Host | Base, two-file scope, fixture blob, whitespace check, and packaged rerun are recorded below. |
| Publish the PR | Pending; host only | Host | Commit, push, and publish the verified candidate within the original authorization; record the PR and exact head. |
| Monitor and assess merge readiness | Pending; separate host phase | Host | One source Watcher only; hosted current-main checks, genuine independent PR approval, applicable QA, and merge are all pending. No bypass. |
| New test-file registration, product changes, broader matrix/performance work and release | N/A | — | Not part of this fixture-only fix. |

## Investigation log

- **Original hosted failure**: [Windows x64 CPython 3.15.2 job](https://github.com/microsoft/debugpy2/actions/runs/44846987257/job/136669014599) failed inside `_SuspendedProcess.wait`, called by `ProcessTree.wait`, on the root at `0.1s` before `Job.wait` (1 failed, 2669 passed, 43 skipped). A [same-SHA retry](https://github.com/microsoft/debugpy2/actions/runs/44846987257/job/136680057314) passed both variants. [ARM64 corroboration](https://github.com/microsoft/debugpy2/actions/runs/47244934054/job/144745680902) is not the original run.
- **Local baseline and controlled proof (handoff)**: Both unmodified variants passed on isolated Windows AMD64 CPython 3.15.0b3. A bounded real Windows Job probe reproduced root-stage `TimeoutExpired` with the child identity available and the root intentionally held. On that same tree, after observing the root exit with code `0`, the later Job wait produced the intended timeout. The probe confirmed child membership, forced descendant exit, zero active Job processes, root reaping and reader cleanup. The independent bounded replay supported the same conclusion. Raw evidence is retained privately.
- **Verified root cause** (`RCA_GATE: PASS`; `RCA_ADVERSARY: SURVIVED`): The fixture starts the short tree wait without first proving root exit. Capturing the child does not mean the root has exited; the root wait can raise before descendant handling starts. The missing fixture precondition explains the observed exception path, not why hosted root exit was delayed.
- **Fixture change (handoff)**: The only code change is to the existing test in `tests/tests/test_performance_comparison.py`. The `[True]` case waits on the root alone with `timeout=10`, requires exit code `0`, confirms the captured child is still live, and keeps `ProcessTree.wait(0.1)`. The `[False]` case raises the deliberate `ValueError` directly. Case-specific `pytest.raises` checks exact messages, and context exit still sees both exceptions. After context exit, the test waits for the captured child and requires complete/forced cleanup, observed root exit, and a nonempty reader list with every reader joined. The completion flag is set only after the close checks, so a teardown failure cannot substitute for the expected exception. No benchmark or debugger module changed.
- **Post-change native checks**: Uninstrumented source-native `debugpy_native_matrix` ran `tests/tests/test_performance_comparison.py::test_job_cleans_descendant_on_error_or_shutdown_timeout` twice in an isolated Windows AMD64 CPython 3.15.0b3 environment. Each run had 2 passed (`[False]`, `[True]`), 0 skipped, 0 failed. Case selection, input stability, and owned cleanup were verified.
- **Post-change installed check**: `tox run -e py315 -- tests/tests/test_performance_comparison.py::test_job_cleans_descendant_on_error_or_shutdown_timeout` ran without `--develop`, with an explicit interpreter and private work/log options. The run observed Windows AMD64 CPython 3.15.0b3 and `debugpy` loaded from tox's `Lib/site-packages`: 2 passed (`[False]`, `[True]`), 0 skipped.
- **Evidence split**: The existing same-real-tree ordering probe, not a new test or direct fixture API assertion, is the witness for exact child Job membership, forced child exit code `1`, and zero active Job processes.
- **Post-change hygiene and scope**: `ruff check tests/tests/test_performance_comparison.py`, `ruff format --check tests/tests/test_performance_comparison.py`, and `git diff --check` all passed. Direct partial review under the source rules checked the actual failure path and identity/cleanup assertions; no actionable finding and no additional review panel for the fixture-only diff. The earlier independent RCA challenge survived; neither it nor the local scope review is independent PR approval.
- **Archival and current-base verification (host handoff)**: The host archived this plan and confirmed the former active path is absent. The worktree was fast-forwarded to `2da3f0eea0aecf1835247dd44d856dca8ae2fa0b`, which contains the approved `9292bc27eab56bca3dcd152eee8a17cf43b92866`. The host verified that the candidate diff contained only this archived plan and the existing test fixture. `git diff HEAD --check` passed for that candidate, and the fixture blob stayed `3df1fdfae6e7499103902b1ee194a81d650764d9`.
- **Current-base packaged rerun (host handoff)**: `tox run -e py315 -- tests/tests/test_performance_comparison.py::test_job_cleans_descendant_on_error_or_shutdown_timeout` ran against that candidate without `--develop` and with an explicit interpreter. Both `[False]` and `[True]` passed, 0 skipped. The host reconfirmed Windows AMD64 CPython 3.15.0b3 and `debugpy` loaded from tox's `Lib/site-packages`. No additional platform was exercised.

## Decisions

- **2026-12-03:** Keep the correction fixture-local. Prove successful root exit in setup rather than extending the timeout under test or changing benchmark shutdown behavior.
- **2026-12-03:** Require evidence of descendant exit and real reader/root cleanup independently of the expected exception, so a teardown timeout cannot turn a failure into a pass.

## Risks / unknowns

- No spontaneous local recurrence and no causal explanation for the hosted scheduler delay were established. A genuine setup or cleanup failure should remain visible.
- Focused Windows AMD64 CPython 3.15.0b3 results do not establish local ARM64 or CPython 3.15.2 behavior or full matrix coverage. Hosted checks, independent PR approval, applicable QA, and merge are still pending.

## Learnings

- A test of a descendant-only timeout must establish the root-exit boundary independently. A timeout alone proves neither the intended wait stage nor successful cleanup.

## Next steps

1. **Host — publication:** Commit, push, and publish the verified candidate within the original authorization; exit with the PR and exact head recorded.
2. **Host — monitoring and merge:** Attach or reconcile the one entrusted source PR Watcher on that PR. Keep merge pending until the current-main hosted checks pass, genuine independent PR approval is observed, and applicable QA is complete. Merge only under the original explicit authorization, without bypass.
