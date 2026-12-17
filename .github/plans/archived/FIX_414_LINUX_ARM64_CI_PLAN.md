# Issue #414 — Native Linux ARM64 full-suite CI

**Status (2026-12-16): Ready for PR preparation.** Implementation and local prepublication checks are complete per the handoff. Native ARM64 runtime acceptance and PR review are pending; no merge is authorized by this plan.

## Context

- Source: [microsoft/debugpy2#414](https://github.com/microsoft/debugpy2/issues/414).
- Goal and user impact: normal PR full-suite CI should execute all five existing debugger test groups natively on Linux ARM64, making architecture-specific regressions visible in the usual PR checks.
- Baseline `043ebcb0fa947b0853a122b99344a839d6708d67` had no native Linux ARM64 full-suite cell; historical full-suite run [47912830811](https://github.com/microsoft/debugpy2/actions/runs/47912830811) had none either. Run [47912830804](https://github.com/microsoft/debugpy2/actions/runs/47912830804) succeeded on `ubuntu-24.04-arm` for the native helper, wheel build and installed smoke, not the full suite.
- The handoff reports that the issue and two comments were read. Wheel policy, raised in the comments, is outside scope. ARMv7 is a separate emulated helper check, not full-suite native coverage.

## Constraints & policies

- Extend the canonical `.github/workflows/full-tests.yml` used by normal PR CI; preserve the existing caller, 155 preexisting cells, five group names and paths, selectors, and test behavior. Reuse the Linux native helper, dependencies, `gdb`, and `lldb` setup.
- Cover regular CPython 3.10–3.15 and free-threaded CPython 3.14–3.15. Retain existing tracing selection (`sys.settrace` on 3.10–3.11, normally `sys.monitoring` on 3.12+) and the existing expected free-threaded gevent skip. No separate tracing matrix is part of this work.
- Native proof comes only from normal PR CI on the existing GitHub-hosted runner. No scratch workflows or refs, new billable environments, wheel policy changes, or merge-setting changes.
- The planner owns this file only. The trusted host owns archival through PR preparation. Any monitoring uses one persistent source PR Watcher. Review and any separately authorized human merge are distinct from preparation and runtime validation.

## Strategy

1. **Implementation complete per handoff:** Add `ubuntu-24.04-arm` to the shared workflow for the eight interpreter lanes and five existing groups; explicitly select ARM64 in `setup-python` and use the Linux guard to verify the runner, interpreter platform/architecture, and expected threading mode. Reuse existing Linux setup. In `CONTRIBUTING.md`, describe ARMv7 as a QEMU helper check only.
2. **Local prepublication proof complete per handoff:** Compare the parsed candidate and baseline, validate matrix expansion and selector preservation, exercise guard branches with mocks, and check workflow analysis and whitespace. This is not a Linux ARM64 test run.
3. **Runtime proof pending:** On the exact PR head, use the ordinary full-suite CI run to verify each added cell actually reaches its existing test group on a native ARM64 interpreter with the expected threading mode. Record the run and job references, per-cell guard and execution results, expected gevent skip where applicable, and any actual failures or missing evidence.

## Acceptance Contract

1. **Observable change**: Normal PR full-suite CI includes and runs native Linux ARM64 debugger tests.
2. **Success criteria**:
   - [x] Static checks show exactly 40 new cells: eight interpreter lanes × five existing groups; all selectors exist.
   - [x] Guard mocks cover regular and free-threaded success and rejection of a wrong runner, interpreter, or threading mode; Windows ARM64 mock coverage is included in the reported checks, not counted as Linux runtime evidence.
   - [ ] At the exact PR head, each of the 40 cells has recorded native runner/interpreter architecture and threading proof and actual execution of its group. Record the expected existing free-threaded gevent skip and distinguish failures, cancellations, or missing executions from passes.
3. **Regression guard**:
   - [x] Parsed local comparison preserves the 155 existing cells, group names and paths, and setup after the guard; normal PR CI still calls the shared workflow.
4. **Scope boundary**: ARMv7 remains a QEMU helper check only. No wheel policy, alternate workflow/ref, new environment, or merge-setting change.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Add native ARM64 coverage and document the ARMv7 boundary | Complete per handoff | Implementation owner | Shared workflow adds the 40 cells, sets ARM64 explicitly, verifies the selected environment, and reuses Linux setup; contributor docs distinguish ARMv7. |
| Validate workflow, matrix, and guard locally | Complete per handoff | Implementation owner | Parsed comparison, selector checks, mocked guard cases, whitespace check, and offline workflow analysis recorded below. |
| Prepare PR and archive this plan | Ready for handoff; archival pending | Trusted host / PR-preparation owner | Follow the normal preparation and archival procedure within original authority; use the archived path in follow-ups. |
| Collect native ARM64 runtime evidence | Pending | CI evidence owner via the source PR Watcher | Exact PR head and normal CI run captured; guard output and actual test execution accounted for per added cell, with skips and failures identified. |
| Complete PR review | Pending | PR review owner | Record actual review disposition separately from preparation and CI; any merge requires separate authorization. |

## Investigation log

Local results below are supplied by the implementation handoff; the planner did not rerun them.

- PyYAML parsed candidate and baseline. All 155 preexisting cells and five group names and paths were preserved; exactly 40 cells were added across eight Python lanes; every selector exists. The parsed steps following the guard were unchanged; the PR caller still targets the shared workflow.
- The inline guard ran under mocks for Linux and Windows ARM64. The handoff reports regular and free-threaded success cases and rejection for the wrong runner, interpreter, or threading mode.
- `git diff --check` passed. `uvx zizmor --offline --no-progress .github/workflows/full-tests.yml` reported no findings with existing suppressions in effect.
- No local native ARM64 run took place. No PR head, run, or per-cell native results have yet been supplied. The historical ARM64 smoke and guard mocks do not establish native full-suite acceptance.

## Decisions

| Date | Decision | Rationale |
| --- | --- | --- |
| 2026-12-16 | Reuse `ubuntu-24.04-arm` in the canonical workflow. | The handoff cites the official hosted runner table and prior successful normal CI use; no separate environment is needed. |
| 2026-12-16 | Add eight Python lanes across the five existing groups. | The handoff cites the `actions/python-versions` Ubuntu 24.04 manifest for ARM64 regular 3.10–3.15 and free-threaded 3.14–3.15. |
| 2026-12-16 | Treat local static and mock results as the preparation milestone, not runtime acceptance. | Only normal PR CI on the exact head exercises the native runner, interpreters, and full test groups together. |

## Risks / unknowns

- Actual hosted runner and interpreter selection, Linux helper/dependency setup, test outcomes, and skip behavior remain unverified on the candidate PR head.
- A guard failure, skipped or cancelled job, or incomplete group execution must be recorded as a failure or evidence gap, not as a pass.

## Learnings

- A successful hosted ARM64 helper, wheel, or installed-smoke job is not evidence that the shared full-suite workflow covers ARM64. Keep those distinct from native debugger test results and the ARMv7 QEMU helper check.

## Next steps

1. **Trusted host / PR-preparation owner:** Receive this active plan and archive it through the normal procedure after the applicable confirmation. Exit: the archived path is available for subsequent records; no planner-run Git or publication.
2. **CI evidence owner:** Once a PR exists within the original scope, use one persistent source PR Watcher for normal PR CI. Exit: the exact PR head, run, and all 40 per-cell outcomes are recorded against the runtime acceptance contract.
3. **PR review owner:** Record the actual review state independently. Exit: review outcome is known; merge remains a separate decision.
