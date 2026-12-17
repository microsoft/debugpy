# Debug Console NumPy array summaries — #406

**Status:** Ready for PR preparation. Implementation, focused native validation, installed-wheel validation, and local review are complete. PR publication, CI, formal review/approval, and merge remain open.

## Context

- Source: [microsoft/debugpy2#406](https://github.com/microsoft/debugpy2/issues/406).
- Goal: Show compact shape and dtype information when a user opts in to NumPy array summaries in the Debug Console. Compute min/max only when the user explicitly selects statistics mode.
- Entry: Direct user-selected end-to-end feature work, not the fix loop. Worktree branch: `heejaechang-compact-numpy-array-summary`.
- Non-goals: Changing Watch, variable handles, expansion, paging, custom/Rich formatting, or the default experience. Closed #298 is distinct and is not part of this work.

## Constraints & policies

- Extend the existing `variablePresentation` setting with `numpyArraySummary`: `off` (default), `metadata`, and `statistics`. Do not make NumPy an eager import or required runtime dependency.
- Keep this change disjoint from #558 (`variablesReference` diagnostics) and #559/#561 (launch, tracing, termination). Avoid their affected handler hunks.
- Use the native harness and a relevant packaged-install DAP run. Keep runtime code compatible with Python 3.10+ and preserve repository import boundaries. Place isolated tests in `tests/tests/` and DAP scenarios in `tests/debugpy/`; if adding a test file, follow the explicit workflow test-list rules.
- Use isolated, owned validation resources. No shared Windows PID teardown or shared Podman; no special hosted/scratch runs or reruns beyond existing authority. Do not retry provider-rejected actions via another route.
- Lifecycle scope: one PR and one persistent source PR Watcher. No PR approval or merge, Agent merge, or Agent assessment. The publication owner performs archival and Watcher handoff under the original task's authority.

## Acceptance Contract

1. **Observable change**: An opted-in, top-level exact NumPy `ndarray` evaluated through the Debug Console default formatter shows shape and dtype. Explicit `statistics` additionally shows min/max only for eligible arrays.
2. **Success criteria**:
   - [x] Omitted setting or explicit `off` → existing Debug Console formatting. `metadata` → shape and dtype, with no min/max computation. DAP checked default and metadata rendering; the explicit `off` mode and metadata's lack of reduction are recorded from the implementation handoff.
   - [x] `statistics` for a nonempty real numeric or boolean array of at most 4,096 elements → shape, dtype, min, and max. DAP checked a zero-dimensional `ndarray` and strided data at the exact limit.
   - [x] `statistics` for an empty array, an unsupported dtype, or an array above 4,096 elements → shape and dtype without min/max computation. DAP checked empty and unsupported cases; the implementation handoff records the above-limit skip.
   - [x] Focused native and packaged DAP proof covers default/Watch, scalar, empty, unsupported dtype, and a large array with a deep page.
3. **Regression guard**:
   - [x] Watch and other non-console contexts keep their existing presentation. Nested arrays and `ndarray` subclasses do not gain summaries. Custom/Rich formatting retains its precedence and behavior. DAP checked Watch; the implementation handoff records the restriction to top-level exact arrays in the default Debug Console path and preservation of formatter precedence.
   - [x] Existing `variablesReference`/handle behavior, expansion, and paging remain unchanged; a deep page of a large array still returns the expected children with opt-in summaries enabled. DAP checked the deep page on the same returned handle; the implementation handoff records preservation of handle counts and paging paths.
   - [ ] Debugging without NumPy continues to work without eagerly importing or requiring NumPy. No eager import or new dependency was reported; a separate NumPy-absent runtime result was not supplied.
4. **Scope boundary**: Only the default formatting of top-level exact NumPy arrays in the Debug Console; no diagnostics, launch, tracing, or termination changes.

## Strategy

1. Implement the setting in the existing variable-presentation and inspection path, retaining the formatter and evaluation-context boundaries in the acceptance contract.
2. Use focused native regression coverage for mode selection, reduction eligibility, and unchanged paths. Verify client-visible values and handles in the native DAP harness, then exercise the relevant scenarios in a packaged installation. Retain actual failing and passing evidence; confirm behavior without investigative instrumentation.
3. Record commands, interpreter, platform, install layout, applicable tracing backends, results, and any untested combinations. Windows CPython 3.13 is the reported configuration; verify the backend actually exercised rather than inferring it from the Python version. This plan does not authorize tracing changes or a broader matrix.
4. After the evidence and scope checks are recorded, hand the existing plan to the source PR-preparation owner. That owner handles archival and the single persistent Watcher under the entrusted lifecycle.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Implement opt-in array summaries | Complete | Implementer | All three modes satisfy the acceptance contract without changing excluded paths or making NumPy eager. |
| Add focused native regression proof | Complete | Implementer | Mode, eligibility, and regression cases are covered; evidence is recorded with exact environment and results. |
| Verify packaged DAP behavior | Complete | Implementer | The relevant packaged selection proves the Debug Console/Watch distinction, array edge cases, and unchanged expansion and deep paging; limits are recorded. |
| Complete local review and scope check | Complete | Implementer | Local checks and scope evidence are recorded; no affected #558/#559/#561 hunks changed. |
| Archive plan for PR preparation | Pending | Trusted PR-preparation owner | The same plan is archived after user confirmation of the PR-preparation sequence. |
| Publish scoped PR and hand off to persistent Watcher | Pending | Publication owner | One scoped PR is published and handed to one persistent source PR Watcher under the original authority. |
| CI | Open | Repository CI | Required checks are reported on the published PR. |
| Formal review / approval | Open | Authorized reviewers | Required review and approvals are recorded separately from local review. |
| Merge | Open; not authorized here | Authorized human | Merge remains a separate, explicitly authorized action. |

## Investigation log

- 2026-12-16 — Parent handoff: #406 records real breakpoint DAP evidence on Windows CPython 3.13. Parent inspected ownership and implementation seams. No tests have run for this change.
- Parent handoff: no comments, assignments, issue artifacts, or matching open PR were reported at intake. #298 is closed and remains distinct.
- 2026-12-16 — Implementation handoff: `variablePresentation.numpyArraySummary` accepts `off`, `metadata`, and `statistics` and rejects unsupported values. Server inspection applies the default rendering only to top-level exact NumPy `ndarray` objects. Custom/Rich formatter precedence, Watch, handle counts, and paging paths are preserved. Statistics skip empty arrays, unsupported dtypes, and arrays above 4,096 elements; eligible arrays use NumPy min/max semantics. No eager NumPy import or new dependency.
- 2026-12-16 — Native matrix, Windows CPython 3.13.12 with NumPy 2.5.5: monitoring-configured suite (`test_numpy.py`, `test_server_rejects_invalid_options_before_start`, `test_plugins.py`) had **118 passed, 0 skipped**; settrace-configured focused REPL test had **3 passed, 0 skipped**. Private receipt: `issue-406-native-matrix/matrix.json`, SHA-256 `e418c218ddb76efa78da0573672be61bc88068254b58e48e45acc392437e4d60`. These configurations are not independent instrumentation of backend selection.
- 2026-12-16 — Installed-wheel validation, Windows CPython 3.13.12: built a local wheel, installed it in a separate venv, and verified debugpy loaded from that venv's `site-packages`. `test_numpy.py` and `test_server_rejects_invalid_options_before_start` had **32 passed in 24.84s**. Private JUnit: `issue-406-packaged.xml`.
- 2026-12-16 — DAP checked metadata, statistics, default and Watch rendering, strided data at the exact threshold, empty arrays, unsupported dtype, scalar arrays, truncation, and a deep page on the same returned handle.
- 2026-12-16 — Local review: Ruff lint on changed Python files and `git diff --check` passed. The diff touches shared files but does not change the affected #558/#559/#561 hunks. No special hosted/scratch runs or reruns, shared process teardown, or provider-rejection route-around were reported.

## Decisions

| Date | Decision | Rationale |
| --- | --- | --- |
| 2026-12-16 | Default to `off`; separate metadata from statistics. | Preserve existing behavior and only compute reductions when explicitly requested. |
| 2026-12-16 | Limit statistics to nonempty real numeric or boolean arrays with at most 4,096 elements. | Bound the work performed during inspection. |
| 2026-12-16 | Apply summaries only to top-level exact NumPy `ndarray` objects in the default Debug Console formatter. | Preserve custom/Rich formatting and existing Watch, handle, expansion, and paging behavior. |

## Risks / unknowns

- Native and packaged evidence is limited to Windows CPython 3.13.12; no separate VS Code UI run or multi-version/OS matrix was performed.
- Monitoring and settrace labels describe configuration, not independently observed backend selection. No separate NumPy-absent runtime result was supplied.

## Learnings

- The packaged run verified the import came from the wheel's `site-packages`. DAP verified deep paging by reusing the original returned handle.

## Next steps

1. **Trusted PR-preparation owner:** After the user confirms the PR-preparation sequence, archive this same plan. Exit when the archived path is recorded for follow-ups; do not create a second active plan.
2. **Publication owner:** Publish one scoped PR under the original authority. Exit when the published PR is identified and the change remains within the #406 scope.
3. **Publication owner:** Hand the published PR to one persistent source PR Watcher. Exit when the Watcher is confirmed for that PR. CI, formal review/approval, and merge remain separate open items.
