# Static attribute inspection follow-up — issue #393 / PR #553

## Context

- Source issue: [microsoft/debugpy2#393](https://github.com/microsoft/debugpy2/issues/393), already fixed. This is a follow-up, not a reopening of #393.
- Follow-up: [PR #546 review thread](https://github.com/microsoft/debugpy2/pull/546#discussion_r4940000446). Approved handoff: [closed PR #553](https://github.com/microsoft/debugpy2/pull/553).
- Goal: redo the full Problem/Fix/Tests scope of closed PR #553 against `main`, including the handed-off candidate refinements. In the reported case, the user cannot expand the object from DAP Locals to inspect its expected visible attribute.
- The original task entrusts a new PR and persistent source PR Watcher, not merge.
- Current phase: ready for PR preparation. Local implementation, the required focused native matrix, packaged validation, and source review are complete. Publication, QAbot, Watcher, authoritative CI/review, and merge remain pending; merge is not authorized.

## Constraints & policies

- Keep the fix in the shared debugger inspection behavior and keep monitoring/settrace parity. Use the native harness: focused internal tests for evaluator behavior and a live DAP scenario for the user-visible result.
- Preserve the bounded static evaluator and existing regressions from the approved scope. Do not reexecute an unverified directory method. Restrict selective proxy getter membership to strings.
- Before submission, exercise a packaged installation as well as editable coverage. Report actual interpreter, platform, backend and results separately; one local runtime is not evidence for the full supported range.
- Keep private artifact paths out of the plan. Leave final archival and publication to the authorized source owner, then hand the new PR to the persistent source Watcher. Do not merge.

## Acceptance Contract

1. **Observable change:** DAP Locals lets the user expand the affected object and inspect the expected visible attribute.
2. **Success criteria:**
   - [x] The live DAP regression verifies an expandable variables reference and the expected children under monitoring and settrace.
   - [ ] Focused coverage verifies the filtered helper retains the expected visible attribute even when guarded instance-dictionary access is unavailable.
   - [ ] Focused coverage preserves bounded evaluation, does not reexecute an unverified directory method, and verifies string-only membership for the selective proxy getter.
3. **Regression guard:**
   - [ ] The existing `super` guard remains passing under both backends, and the carried-forward regressions pass.
   - [x] The original dynamic-getattr DAP guard passes under monitoring and settrace.
4. **Scope boundary:** Redo the full #553 Problem/Fix/Tests scope plus the approved candidate refinements; do not reopen #393, revive closed #553 as the delivery PR, or merge.

## Strategy

1. Carry forward the approved implementation and regressions, including the live DAP scenario and the selective proxy getter refinement.
2. Use the verified focused native matrix and packaged validation as the local gates. Keep the prior monitoring spike and broad pytest counts separate from validated gate results.
3. Hand this plan to the authorized source PR preparation owner for archival and publication of a new PR against `main`. Record source QAbot, persistent Watcher, and authoritative CI/review outcomes separately.

## Work items

| Work item | Status | Owner | Exit criterion |
| --- | --- | --- | --- |
| Record baseline and verify causal evidence | Complete (handoff) | Investigation owner | Baseline reproduction and producer/control comparison recorded; RCA gate and adversary outcomes captured. |
| Carry forward #553 scope and candidate regressions | Complete (local) | Implementation owner | Implementation retains bounded static evaluation and existing regressions and includes string-only proxy membership and live DAP regression. |
| Complete required focused native matrix | Complete | Validation owner | Verified monitoring and settrace runs recorded, including the version-specific skip, stable source inputs, and confirmed cleanup. |
| Complete packaged validation | Complete | Validation owner | Focused tox `py313` run loads installed `site-packages/debugpy` and records results and skip. |
| Review implementation | Complete (local) | Source review owner | Full source review has no actionable findings; Ruff lint and diff check pass. |
| Ready for PR preparation | Complete | Implementation / validation owner | Local implementation, focused matrix, packaged validation, and source review recorded; broad runs remain supplemental. |
| Archive plan and publish new PR against `main` | Pending | Authorized PR preparation / publication owner | Plan archived through the source procedure and a new PR URL recorded. |
| Complete source QAbot and establish persistent monitoring | Pending | Source QAbot and Watcher owners | QAbot outcome recorded and persistent source Watcher verified for the new PR. |
| Obtain authoritative CI and review | Pending | PR owner / source Watcher | Record actual CI and review outcomes for the new PR. |
| Merge | Pending (not authorized) | User | No merge without separate explicit authorization. |

## Investigation log

Results below are from the approved handoff and the supplied validation checkpoint; this planning pass did not rerun them.

| Check | Observed result |
| --- | --- |
| Baseline, `4391347799fd`, Windows x64 CPython 3.13.12 | On each of monitoring and settrace: DAP Locals returned `variablesReference=0` without `__getattr__` calls; filtered helper omitted the expected visible attribute; existing `super` guard passed (two failures and one pass per backend). |
| Baseline runtime producer probe | Guarded dictionary lookup raised `AttributeError`; the observed return at line 371 yielded no names with `inst_dict=None`. A dict-backed control using the same directory yielded `field` and `property_value`. |
| Root-cause checks | `RCA_GATE PASS`; `RCA_ADVERSARY SURVIVED`. |
| Candidate monitoring spike | 58 passed, 1 skipped; not the completed matrix. |
| Required focused native matrix, Windows x64 CPython 3.13.12 | 59 passed and 1 version-specific skip per backend (`sys.monitoring` and `sys.settrace`). Covered slots, the live slotted proxy DAP regression (expandable reference, `field=4`, `property_value=6`, `calls=[]`), and the original dynamic-getattr DAP guard. Source inputs were stable and cleanup was confirmed. |
| Packaged tox `py313` | Loaded installed `site-packages/debugpy`; 58 passed, 1 skipped for the slots and live slotted proxy DAP selection. |
| Local checks and full source review | Ruff lint and diff check passed. Full source review had no actionable findings. |
| Broad inspection + evaluate runs (supplemental only) | Pytest reported 383 passed and 1 skipped in each run, but one outer matrix hit the deadline and the other broad run rejected source-input stability. Neither counts as a validated gate. |

## Decisions

- 2026-12-16 — Redo closed #553 as a new PR against `main` because the approved scope is the follow-up and #393 is already fixed.
- 2026-12-16 — Carry forward the bounded evaluator and regressions, avoid reexecuting unverified directory behavior, use string-only membership for the selective proxy getter, and include a live DAP regression, as specified in the approved handoff.
- 2026-12-16 — Use the source PR preparation owner for archival and the persistent source PR Watcher for monitoring; merge is outside the delegated scope.

## Risks / unknowns

- The focused matrix and packaged results establish the recorded local scope, not compatibility beyond Windows x64 CPython 3.13.12. The broad results are supplemental because of the deadline and source-input stability failures.
- No new PR, QAbot outcome, Watcher confirmation, or authoritative CI/review outcome has been recorded.

## Learnings

- In the observed baseline, the guarded dictionary failure coincided with an empty inspection result; the dict-backed control using the same directory exposed the expected names. Keep both the focused coverage and DAP behavior check so the cause and user-visible outcome are independently covered.

## Next steps

1. **Authorized PR preparation / publication owner:** Archive this same plan through the source procedure and publish a new PR against `main`. Exit: record the archived plan and new PR URL.
2. **Source QAbot and Watcher owners:** Record the actual QAbot result and verify the entrusted persistent Watcher for that PR. Exit: QAbot outcome and persistent monitoring are recorded.
3. **PR owner / source Watcher:** Record authoritative CI and review outcomes for the new PR. Exit: actual outcomes are recorded; leave merge untouched.
