# Issue 400: Rank public properties ahead of private members in debugger completions

## Context

- **Issue:** https://github.com/microsoft/debugpy2/issues/400 — Rank public properties ahead of private members in debugger completions (related to https://github.com/microsoft/debugpy/issues/1303).
- **Authority:** Materialized from parent-supplied investigation evidence and approved technical decisions (`AUTHORITY_SOURCE: approved_handoff`).
- **Worktree / base commit:** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-400-~~e2a7a6ef` at HEAD `152d954cafc063c4c232932071071ec348dfc7ac`.
- **Status:** Ready for PR — implementation, native validation (`monitoring` and `settrace`), hygiene checks, and local code review complete; ready to archive under `.github/plans/archived/` during PR preparation. CI, remote PR review, and merge are not yet complete.
- **Goal / user impact:** In DAP `completions` responses and the Debug Console, public members (including `@property` and `cached_property` attributes) rank ahead of single-underscore `_private` members and double-underscore `__dunder__` members, both in wire order and when clients sort by `sortText`, without invoking property getters during completion classification.
- **In scope:**
  - Completion ranking and `sortText` emission in `src/debugpy/server/adapters/_inspection.py` (`_get_completions`).
  - Property classification (`"property"`) without invoking getters, plus reusing the already-evaluated target object across attribute candidates.
  - Focused unit tests (extending existing test files where appropriate) and DAP integration tests in `tests/debugpy/test_completions.py`.
  - Validation across `monitoring` and `settrace` backends, lint/format checks, local code review, and PR preparation/handoff.
- **Non-goals:**
  - Hiding or filtering out `_private` or `__dunder__` entries from completions.
  - Unrelated refactoring of DAP completion handling outside `_inspection.py` and completion tests.
  - Public `microsoft/debugpy` replies or closing upstream issue #1303.

## Constraints & policies

- **Backend parity:** Validate completion behavior on both `monitoring` and `settrace` backends via `debugpy_native_tests` (`tests/debugpy/test_completions.py`).
- **Test placement:** Prefer extending existing test files (`tests/debugpy/test_completions.py` and existing `tests/tests/` test files where applicable) rather than adding unnecessary new test files.
- **Code quality & review:** Pass `ruff check`, `ruff format --check` (and `lint-imports` if available), and `debugpy_code_review`.
- **Plan lifecycle:** Do not archive this plan during implementation; the trusted host archives it under `.github/plans/archived/` before commit/push/PR and PR Watcher handoff.
- **Confidentiality:** Keep private `debugpy2` source and evidence out of public `microsoft/debugpy` outputs.

## Acceptance Contract

1. **Observable change:** Public properties (such as `bar`) appear before private members (such as `_private`) and dunders (such as `__dunder__`) in DAP `completions` responses and in the Debug Console, including when the client orders items using `sortText`.
2. **Success criteria:**
   - [x] Public property `bar` ranks before `_private` (and `_private` before `__dunder__`) in both DAP `completions` wire order and `sortText` order. *(Verified at the DAP wire contract level in `test_completions_rank_public_before_private`; VS Code Electron UI rendering not exercised directly.)*
   - [x] Both entries (`bar` and `_private`, plus dunders) remain available in the completion list.
   - [x] `@property` and `functools.cached_property` attributes are classified with `"type": "property"` without invoking their getters during completion generation (`(0, 0)` getter calls).
   - [x] Both `monitoring` and `settrace` backends pass `tests/debugpy/test_completions.py` (5/5 passed on CPython 3.14.6, Windows x64).
3. **Regression guard:**
   - [x] Ordinary local variable and attribute completions continue to work as before (including updated `expected_at_line`, `test_completions_cases`, `_` prefix ranking, and local/global completion ranking).
4. **Scope boundary:** Changes are confined to completion ranking, `sortText`, static property inspection/object reuse in `_get_completions`, and corresponding tests.

## Strategy

1. **Product fix (`src/debugpy/server/adapters/_inspection.py`):**
   - Add `_COMPLETION_TYPE_PROPERTY = "property"`.
   - Add `_completion_sort_text(name: str) -> str` returning:
     - `f"0_{name}"` for public names,
     - `f"1_{name}"` for single-underscore private names,
     - `f"2_{name}"` for double-underscore / dunder names.
   - Include `"sortText": _completion_sort_text(name)` on every DAP `CompletionItem` and sort `targets` by `t["sortText"]`.
   - Reuse the already-evaluated `obj` across attribute candidates instead of re-evaluating `token` inside the per-candidate loop.
   - Inspect `inspect.getattr_static(obj, name)` for `(property, functools.cached_property)` first to report `"property"` without invoking getters, falling back to `getattr` for other attributes.
2. **Regression & unit tests:**
   - Extend `tests/debugpy/test_completions.py` (and add/extend focused unit tests in `tests/tests/` if needed) to cover:
     - Public property vs `_private` vs `__dunder__` wire order and `sortText` order.
     - Availability of public, `_private`, and `__dunder__` entries.
     - Property getter non-invocation and `"property"` completion type.
     - Ordinary local and attribute completions.
3. **Verification & review:**
   - Run `tests/debugpy/test_completions.py` via `debugpy_native_tests` on both `monitoring` and `settrace`.
   - Run `ruff check`, `ruff format --check`, and `lint-imports` (if available).
   - Run `debugpy_code_review` and address any actionable findings.
4. **PR preparation & handoff:**
   - Archive plan to `.github/plans/archived/` via the host PR-preparation sequence before commit, push, PR creation, and PR Watcher handoff.

## Work items

| ID | Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W1 | Implement completion ranking (`_completion_sort_text`, `sortText`), `obj` reuse, and static property detection (`"property"`) in `src/debugpy/server/adapters/_inspection.py` | Done | Implementer | Every `CompletionItem` includes `sortText`; `targets` sorted by `sortText`; `obj` not re-evaluated per candidate; `property`/`cached_property` classified as `"property"` without invoking getters. |
| W2 | Add DAP integration tests in `tests/debugpy/test_completions.py` (and focused unit tests if needed) | Done | Implementer | Tests verify public < `_private` < `__dunder__` in wire and `sortText` order, retention of all entries, getter non-invocation, `"property"` type, and ordinary local/attribute completions. |
| W3 | Run native tests on `monitoring` and `settrace` backends | Done | Implementer | `tests/debugpy/test_completions.py` passes on both `monitoring` and `settrace` via `debugpy_native_tests` (5/5 each on CPython 3.14.6 Windows x64). |
| W4 | Run lint/format checks (`ruff check`, `ruff format --check`, `lint-imports` if available) and `debugpy_code_review` | Done | Implementer / Reviewer | `uvx ruff check .` and `uvx ruff format --check tests/debugpy/test_completions.py` pass (changed hunks in `_inspection.py` conform to Ruff formatting); `debugpy_code_review` completes with `approval_eligible: true` and 0 actionable findings. |
| W5 | Archive plan and complete PR preparation / PR Watcher handoff | Pending (Ready for PR) | Host | Plan moved to `.github/plans/archived/`, branch committed/pushed, PR opened, GitHub Actions CI / remote PR review tracked via PR Watcher (merge remains a separate action). |

## Investigation log

- **2026-12-14 (baseline in bound worktree at `152d954cafc063c4c232932071071ec348dfc7ac`):**
  - Inspected `src/debugpy/server/adapters/_inspection.py` (`_get_completions`, lines 114-198):
    - Builds DAP `CompletionItem` dicts with `label`, `type`, `start`, `length`, omits `sortText`, and sorts with `targets.sort(key=lambda t: t["label"])`.
    - In ASCII/Unicode order, `'_'` (95) sorts before `'a'-'z'` (97-122), causing `__dunder__` and `_private` to sort ahead of lowercase public members such as `bar`.
    - Per-candidate loop re-evaluates `token` and calls `getattr(obj, name, None)`, which invokes `@property` getters and classifies them as `"variable"`/`"field"` rather than `"property"`.
  - Confirmed `tests/debugpy/test_completions.py` already exists and is included in full-tests workflows.
- **2026-12-14 (implementation, native validation, and local code review complete — base `152d954cafc063c4c232932071071ec348dfc7ac`):**
  - **Implementation (`src/debugpy/server/adapters/_inspection.py`):** Added `_COMPLETION_TYPE_PROPERTY = "property"` and `_completion_sort_text(name)` (`0_` public, `1_` single-underscore private, `2_` double-underscore/dunder), emitted `sortText` on every DAP `CompletionItem`, sorted `targets` by `sortText`, reused the evaluated `obj` across candidates, and detected `(property, functools.cached_property)` via `inspect.getattr_static` without invoking getters.
  - **Tests (`tests/debugpy/test_completions.py`):** Updated existing `expected_at_line` and `test_completions_cases` assertions with `sortText`, and added `test_completions_rank_public_before_private` verifying public property/member ranking ahead of `_private` and `__dunder__` in wire order and `sortText` order, `"property"` type, getter non-invocation (`(0, 0)` calls), `_` prefix ranking, and local/global completion ranking.
  - **Native validation (`debugpy_native_tests`, CPython 3.14.6, Windows x64):**
    - `monitoring` backend (`tests/debugpy/test_completions.py`): passed (5/5, 0 failed, 0 errors, 0 skipped; artifact `test-runs/completions-monitoring/tests.json`).
    - `settrace` backend (`tests/debugpy/test_completions.py`): passed (5/5, 0 failed, 0 errors, 0 skipped; artifact `test-runs/completions-settrace/tests.json`).
  - **Hygiene checks:**
    - `uvx ruff check .`: passed (`All checks passed!`).
    - `uvx ruff format --check tests/debugpy/test_completions.py`: passed (`1 file already formatted`); changed hunks in `_inspection.py` conform to Ruff formatting.
  - **Local code review (`debugpy_code_review`, artifact `reviews/local-review.json`):**
    - Full completeness (`advocate`, `skeptic`, `architect`, `rules`, `synthesizer`), `approval_eligible: true`, 0 file comments / 0 actionable findings.

## Decisions

- **2026-12-14 — Three-tier `sortText` ranking (`0_` / `1_` / `2_`):** Use `_completion_sort_text(name)` returning `f"0_{name}"` for public names, `f"1_{name}"` for single-underscore private names, and `f"2_{name}"` for double-underscore/dunder names; emit `sortText` on every `CompletionItem` and sort `targets` by `t["sortText"]`. Rationale: guarantees public < `_private` < `__dunder__` in both DAP wire order and `sortText`-aware clients like VS Code's Debug Console while preserving all entries.
- **2026-12-14 — Static property detection and `obj` reuse:** Reuse the already-evaluated `obj` across candidates and check `inspect.getattr_static(obj, name)` for `(property, functools.cached_property)` first to report `_COMPLETION_TYPE_PROPERTY = "property"`, falling back to `getattr` for other attributes. Rationale: avoids repeated expression evaluation and prevents side effects from invoking property getters during completion classification.
- **2026-12-14 — Test placement:** Extend `tests/debugpy/test_completions.py` (and only add/extend a focused unit test in `tests/tests/` if needed). Rationale: aligns with existing CI test suites and avoids redundant test files.

## Risks / unknowns

- `inspect.getattr_static(obj, name)` may raise `AttributeError` for dynamic attributes (e.g., `__getattr__`-backed attributes); fallback to `getattr` handles this cleanly without breaking ordinary attribute completions.
- Custom descriptors or overridden `__dir__` entries should still fall back cleanly without raising during completion generation.
- **Remaining validation limits (pending PR/CI):**
  - Cross-version and cross-platform matrix tests (Python 3.10–3.15, Linux/macOS/Windows) and packaged-wheel runs have not been executed locally and will be verified by GitHub Actions CI on the PR.
  - VS Code Debug Console UI rendering was not exercised directly in an Electron window; client `sortText` ordering is verified at the DAP wire contract level.
  - Remote PR review, CI checks, and merge are not yet complete.

## Learnings

- (To be captured after PR merge / post-mortem if needed.)

## Next steps

1. **Execute W5 — PR preparation & handoff** (Owner: Host) — Archive `.github/plans/FIX_400_COMPLETIONS_PUBLIC_BEFORE_PRIVATE_PLAN.md` to `.github/plans/archived/`, commit and push the branch, open the PR, verify GitHub Actions CI across the cross-version/cross-platform and packaged-wheel matrix, and hand off to PR Watcher for remote review monitoring (merge remains a separate explicit action).
