# Issue #394 — Localize invalid variables references

**Status (2026-12-16):** Implementation and packaged direct acceptance complete within the recorded limits. Ready for PR preparation and plan archival; not archived or published, and no CI result, GitHub review, or merge is recorded.

## Context

- Source: [microsoft/debugpy2#394](https://github.com/microsoft/debugpy2/issues/394). The approved handoff reports the issue is open with no comments or attached artifacts and identifies the starting revision as `043ebcb0fa947b0853a122b99344a839d6708d67` (fetched `main`).
- Goal: A Japanese DAP client sees Japanese validation detail for an invalid `variablesReference`; clients without a supported locale retain the existing English detail.
- Non-goals: Variable groups, launch or termination behavior changes, common messaging changes, and translation of user exception text.

## Constraints & policies

- Preserve all existing DAP response fields; only the targeted validation detail may change. Preserve the `InvalidMessageError` prefix on the internal hop for classification.
- Keep locale scoped to the server session and reset it with other session properties. Preserve Python 3.10+ compatibility and existing layer boundaries.
- Use the existing native DAP harness. Run the focused packaged checks with monitoring and settrace only using identity-safe, task-owned resources. No shared Podman, unverified termination paths, or reattempts of rejected operations. Record the interpreter, platform, backend and results separately; record any coverage not obtained rather than claiming parity.
- This planner assignment does not authorize discovery, Git, tests, or publication. The original coordinator assignment separately entrusts commit, push, one supported PR, and one source Watcher; no merge.
- For continuing Watcher workers: on the shared Windows host, do not run anything capable of terminating unverified PIDs or recursively sweeping descendants via guardian cleanup. No shared Podman, alternative hosted scratch infrastructure, or retries of rejected operations. No separate controllers, self-approval, worker merge, or issue filings. Protected merge belongs to the coordinator.

## Strategy

1. Use the existing forwarded DAP `initialize` request (`Server.initialize`, per handoff) to accept the locale for launch and attach. Expected locus to verify: server session lifecycle in `_core.py`. Initialize and reset locale with the other session properties; no changes to launch or termination behavior.
2. Localize only the invalid `variablesReference` detail in the server inspection handler (expected locus to verify: `_inspection.py`). Use Japanese for a supported Japanese locale and existing English otherwise. Keep internal error classification and the remainder of the response intact.
3. Add the focused DAP regression to the existing `test_evaluate.py`; retain actual failing and passing evidence and verify on packaged monitoring and settrace as safely supported. Use direct DAP evidence for the observable contract; inspect with the debugger only if needed to establish a causal property that the focused evidence cannot distinguish.

## Acceptance Contract

1. **Observable change:** A supported Japanese DAP locale changes only the validation detail for an invalid `variablesReference` to Japanese.
2. **Success criteria:**
   - [x] The packaged socket-attach DAP probe checked exact Japanese validation text and response fields for mixed-case Japanese on both tracing backends.
   - [x] The same probe checked exact English fallback and response fields for unsupported and absent locale on both backends.
   - [ ] Locale is per server session for launch and attach; initialization and reset prevent locale from leaking between sessions. Shared initialization and reset clearing were checked by inspection; native launch and dedicated same-connection reattach were not run locally.
3. **Regression guard:**
   - [x] The internal `InvalidMessageError` prefix was checked by inspection; the packaged attach probe asserted exact external response fields.
   - [x] In the packaged attach probe, subsequent stack/scopes/locals requests and continuation succeeded, and evaluated user exception text stayed unchanged.
4. **Scope boundary:** No variable-group, launch/termination behavior, or common messaging changes.

## Work items

| ID | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| 394-1 | Complete | Implementer | Server-session locale is initialized, used for launch and attach, and reset with session state. Only the targeted inspection validation detail is localized, with English fallback and internal classification preserved. |
| 394-2 | Complete (authored and collected) | Implementer | Existing DAP test file covers exact Japanese and fallback English detail, wire response fields, and valid follow-up; all six cases collected against the packaged candidate, not executed via watchdog. |
| 394-3 | Complete (packaged direct acceptance) | Validation owner | Retained passing packaged socket-attach results for both backends, with exact process ownership and explicit launch, baseline, and session-reuse limits below. |
| 394-4 | Ready for handoff; not executed | Coordinator | Hand off to the trusted source PR-preparation owner for confirmed archival before Watcher handoff. Original authorization: commit, push, one supported PR and one source Watcher, no merge by the worker. |

## Investigation log

- **Supplied evidence:** The issue reports English validation detail at baseline. The approved handoff states that `Server.initialize` already forwards DAP initialize.
- **Implementation checkpoint:** `_core.py` extracts the case-insensitive language subtag from forwarded `initialize.locale`, falls back on missing, non-string, or unsupported values, and clears locale on session reset. `_inspection.py` localizes only invalid `variablesReference` detail for Japanese and preserves the prefix that `Response._parse` uses to retain `InvalidMessageError` across the adapter hop. README documents scope. `test_evaluate.py` adds exact wire payload and valid follow-up checks for mixed-case Japanese, unsupported locale, and missing locale in launch and socket attach.
- **Packaged native evidence (supplied):** Windows x64, CPython 3.13.12; built with `uv build --wheel`, then installed with `uv pip install --python <3.13.12> --no-deps --target <private path> <wheel>`. The real packaged broker socket-attach DAP probe `locale-dap-probe.py` passed all six cases (three locales each on `MonitoringEngine` and `SettraceEngine`, explicitly observed in the stopped debuggee). The retained `locale-dap-probe.log` records exact error response assertions, subsequent stack/scopes/locals (`value=42`), unchanged evaluated user `ValueError` text, continue, disconnect, and successful natural exits of both processes. The worker owns only exact `Popen` handles, sends no terminate, and does not use a pytest guardian sweep. Evidence filenames are relative to private session artifacts. English baseline is attributed to the issue, not newly measured.
- **Native coverage limits:** All six repository pytest cases collected locally with the packaged candidate but were not executed via watchdog. The launch regression is for CI: Windows launch finalization uses bare `os.kill` on reported PIDs, forbidden on this shared host. The repository socket-attach regression was collected but not executed via watchdog locally because it can recursively sweep descendants. Dedicated same-connection reattach was not run; reset clearing was verified by inspection.
- **Review boundary (supplied):** A direct source-rule check of runtime, messaging, and test call sites found no actionable issue. Ruff check, diff check, and all three import-linter contracts passed. Changed hunks fit Ruff formatting; pre-existing whole-file churn was excluded. No overlap with #412 or #399. This was not a GitHub review.

## Decisions

| Date | Decision | Rationale |
| --- | --- | --- |
| 2026-12-16 | Keep locale in server session state and localize only invalid-reference validation detail. | Approved handoff narrows the user-facing change while preserving DAP shape and internal classification. |
| 2026-12-16 | Use the existing DAP integration test file and verify the packaged behavior with both tracing backends where safely supported. | Approved handoff requires exact wire-visible evidence, successful follow-up operations, and identity-safe validation. |

## Risks / unknowns

- No dedicated same-connection reattach evidence; reset clearing was inspected, not demonstrated through session reuse.
- Packaged direct evidence covers socket attach on both backends on one Windows x64 interpreter. Native launch and repository watchdog execution remain unverified locally; no CI outcome is claimed.

## Learnings

- The direct packaged socket-attach probe verified the wire contract on both tracing backends without the shared-host cleanup risks of the repository watchdog. Collection and direct attach evidence do not establish native launch or same-connection session-reuse behavior.

## Next steps

1. **Coordinator:** Hand off 394-4 to the trusted source PR-preparation owner. Exit this milestone with confirmed archival through the approved preparation flow, before the single source Watcher handoff. This planner update does not archive, stage, or publish.
2. **CI / source Watcher owners:** After authorized publication, record actual CI and GitHub review outcomes separately; the existing launch regression is for CI. Keep the shared-host guardrails and leave protected merge to the coordinator.
