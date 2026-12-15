# Issue 415: Prioritize Tensor Metadata in Variables

## Context

- **Issue / authority reference:** https://github.com/microsoft/debugpy2/issues/415 — "Let users prioritize tensor shape in Variables" (related to `microsoft/debugpy#1525`).
- **Authority:** Materialized from caller-supplied investigation evidence and technical decisions for issue #415. No additional strategy was invented during materialization.
- **Worktree:** `C:\Users\hechang\.copilot\repos\copilot-worktrees\debugpy2\heejaechang-issue-415-~~30120444`
- **Status:** Ready for PR preparation — implementation, dual-backend native validation, lint/import checks, and local code review complete; packaged wheel verification, PR publication, PR Watcher handoff, advisory VS Code QAbot, full CI matrix, PR review, and human merge remain pending.
- **Goal / user impact:** Provide an opt-in launch/attach configuration option (`"prioritizeTensorMetadata"`, default `False`) that places high-value tensor metadata (such as `shape`, `dtype`, `device`, etc.) before indexed values and implementation members in the DAP Variables view when inspecting tensors and array-like objects.
- **Problem statement:** Stopping at a DAP breakpoint with a `(2, 3, 4)` PyTorch tensor currently places `shape` last among the 50 returned children on both tracing backends (`sys.monitoring` and `sys.settrace`). Existing `variablePresentation` options only control visibility/grouping by category (`special`, `protected`, `function`, `class`), not per-property order.
- **In scope:**
  - Opt-in boolean launch/attach configuration `"prioritizeTensorMetadata"` (default `False`), validated across adapter/server configuration layers and documented in `README.md`.
  - Safe tensor/array-like detection without importing optional third-party libraries, and metadata priority ordering for non-callable attributes.
  - DAP Variables child ordering, deduplication, `filter` (`"named"` / `"indexed"`), paging (`start`, `count`), `evaluateName`, `setVariable`, nested expansion, and count preservation.
  - Unit tests, DAP integration tests (NumPy + real PyTorch tensor verification), CI workflow registration, lint/import checks, dual-backend (`sys.monitoring` and `sys.settrace`) validation, packaged wheel check, code review, PR publication + PR Watcher handoff, and headless VS Code QAbot verification.
- **Non-goals / out of scope:**
  - Issue #406 (compact Debug Console summary for arrays).
  - Altering `CustomInspector` or `PandasInspector` behavior.
  - Changing default Variables ordering when `"prioritizeTensorMetadata"` is `False` or omitted.
  - Importing optional tensor/array libraries (`torch`, `numpy`, `tensorflow`, `jax`, `cupy`, `mlx`) during detection.

## Constraints & policies

- **Opt-in & backward compatibility:** Default `"prioritizeTensorMetadata"` to `False`; when `False` or omitted, preserve 100% existing Variables ordering and behavior.
- **Option pattern consistency:** Follow the established launch/attach option pattern used by `"dictKeyOrder"`, `"debugConsoleBreakpoints"`, and `"adjustBreakpointLines"` (validation in `src/debugpy/common/configuration.py`, adapter validation via `validate_integration_options`, server state parsing/reset on disconnect in `src/debugpy/server/adapters/_core.py`, test harness config in `tests/debug/config.py`, and docs in `README.md`).
- **Safety & zero-import detection:** Tensor detection must be safe against hostile `__getattribute__`, reject `type` objects, primitives, and mappings, and recognize known tensor/array types via `sys.modules`/MRO without importing them.
- **Inspector boundaries:** Do not alter `CustomInspector` or `PandasInspector`.
- **Callable exclusion:** Only non-callable attributes present on the object are prioritized (e.g., PyTorch's `tensor.size` method remains a callable, whereas NumPy's `array.size` `int` is prioritized).
- **Backend parity:** Verify DAP behavior on both `sys.monitoring` and `sys.settrace` tracing backends.
- **CI & repo hygiene:** Register any new test file in `.github/workflows/full-tests*.yml` (and consider `ci.yml`); run `ruff check`, `lint-imports`, native tests, packaged wheel check, and `debugpy-code-review`.
- **Plan artifacts:** Keep `.github/plans/FIX_415_PRIORITIZE_TENSOR_METADATA_PLAN.md` active and unarchived until PR preparation explicitly archives it.

## Acceptance Contract

1. **Observable change:** When `"prioritizeTensorMetadata": true` is configured in launch or attach arguments, expanding a tensor or tensor-like object in DAP Variables lists high-value non-callable metadata attributes (starting with `shape`, `dtype`, `device`, `ndim`, `requires_grad`, `grad_fn`, `size`, `strides` as present on the object) before grouped containers (`special variables` / `function variables`), indexed values (`[0]`/`[1]` or NumPy `[0:N]`), and remaining named children.
2. **Success criteria:**
   - [x] **AC1 — Configuration & lifecycle:** `"prioritizeTensorMetadata"` is accepted and validated as a boolean (default `False`) for both launch and attach requests, rejects invalid non-boolean values via `validate_integration_options`, resets to `False` on `disconnect_request()`, is exposed in `tests/debug/config.py`, and is documented under `### Inspection` in `README.md`.
   - [x] **AC2 — Safe tensor detection:** `is_tensor_like(value)` safely handles hostile `__getattribute__`, rejects `type` objects, primitives, and mappings, recognizes known tensor/array types (`torch.Tensor`, `numpy.ndarray`, `tensorflow` Tensor/Variable, `jax` Array, `cupy.ndarray`, `mlx.core.array`) via `sys.modules`/MRO without importing them, and recognizes structural Array API objects with non-callable `shape` and `dtype`.
   - [x] **AC3 — Priority ordering & callable exclusion:** Prioritized non-callable metadata attributes appear first in `TENSOR_METADATA_PRIORITY` order (`shape`, `dtype`, `device`, `ndim`, `requires_grad`, `grad_fn`, `size`, `strides`), callable attributes with those names (e.g., PyTorch `tensor.size`) are excluded from prioritized metadata, and prioritized names are deduplicated from remaining named children.
   - [x] **AC4 — DAP Variables semantics:** With `"prioritizeTensorMetadata": true`, `filter` containing `"named"` yields prioritized metadata first; `filter == {"indexed"}` yields only indexed children without leaking named metadata; paging (`start`, `count`), `evaluateName` (e.g. `(t).shape`), `setVariable`, nested tensor/slice expansion, `variablePresentation` grouping interaction, and `namedVariables`/`indexedVariables` counts remain accurate.
   - [ ] **AC5 — Real tensor & dual-backend parity:** Real DAP child ordering is verified on `numpy.ndarray` across both `sys.monitoring` and `sys.settrace` (135 passed, 0 failed, 0 skipped on each backend); PyTorch/JAX/TF in user environments and full CI matrix remain pending.
3. **Regression guard:**
   - [x] **AC6 — Default behavior unchanged:** When `"prioritizeTensorMetadata"` is `False` or omitted, DAP Variables ordering and counts are 100% unchanged.
   - [x] **AC7 — Inspector boundaries:** `CustomInspector` and `PandasInspector` behavior is unchanged.
4. **Scope boundary:** Opt-in tensor metadata prioritization in DAP Variables only. Issue #406 (compact Debug Console summary for arrays) is explicitly out of scope.

## Strategy

The phases below materialize the supplied technical decisions; specific file paths and symbol names are supplied anchors to verify during implementation.

1. **Phase 1 — Configuration plumbing & documentation:**
   - Add `validate_prioritize_tensor_metadata(value: object) -> bool` in `src/debugpy/common/configuration.py` and invoke it from `validate_integration_options(options)` (already called by `src/debugpy/adapter/clients.py`).
   - Store `_prioritize_tensor_metadata: bool = False` in `src/debugpy/server/adapters/_core.py`, parse/validate in `_handle_start_request()`, and reset to `False` in `disconnect_request()`.
   - Add `"prioritizeTensorMetadata": False` to `DebugConfig.PROPERTIES` in `tests/debug/config.py`.
   - Document `"prioritizeTensorMetadata"` under `### Inspection` in `README.md`.
2. **Phase 2 — Tensor detection & metadata priority ordering:**
   - Add `TENSOR_METADATA_PRIORITY = ("shape", "dtype", "device", "ndim", "requires_grad", "grad_fn", "size", "strides")` and `is_tensor_like(value: object) -> bool` in `src/debugpy/server/inspect/children.py`.
   - Ensure zero-import recognition via `sys.modules`/MRO for known tensor/array types plus structural Array API detection (non-callable `shape` and `dtype`), rejecting `type` objects, primitives, mappings, and safely handling hostile `__getattribute__`.
   - Only prioritize non-callable attributes present on the object.
3. **Phase 3 — DAP Variables ordering & paging:**
   - Add `prioritize_tensor_metadata: bool | None = None` override/accessor on `Value`/`Variable` in `src/debugpy/server/eval.py` (matching `_dict_key_order`).
   - When enabled and `is_tensor_like(self.value)` (excluding `CustomInspector` and `PandasInspector`), yield prioritized metadata first when `"named"` is in `filter`, exclude those names from remaining named children, avoid leaking named metadata when `filter == {"indexed"}`, and preserve paging (`start`, `count`), `evaluateName`, `setVariable`, nested expansion, and `namedVariables`/`indexedVariables` counts.
4. **Phase 4 — Unit, integration, real-PyTorch, and CI validation:**
   - Add focused unit tests in `tests/debugpy/server/inspect/test_tensor_metadata_order.py`.
   - Add DAP integration tests in `tests/debugpy/test_numpy.py` and real `torch.Tensor` verification (including an isolated `uv run --with torch` DAP verification probe).
   - Register the new test file in `.github/workflows/full-tests*.yml` (and evaluate `ci.yml`).
   - Run `ruff check`, `lint-imports`, native tests on both `monitoring` and `settrace` backends, and packaged wheel check.
5. **Phase 5 — Review, PR publication, Watcher handoff, and QAbot:**
   - Run `debugpy-code-review`, address any findings, and re-verify.
   - Publish PR and hand off to the source PR Watcher.
   - Run real headless VS Code QAbot (`_DebugpyQABugBash` / `debugpy_pr_qabot`).

## Work items

| ID | Deliverable | Status | Owner | Exit criteria |
| --- | --- | --- | --- | --- |
| W1 | Configuration plumbing, test config, and `README.md` docs | Done | Implementer | `validate_prioritize_tensor_metadata` (rejects non-bool including `None`, default `False`) wired into `validate_integration_options` in `configuration.py`; `_prioritize_tensor_metadata` parsed in `_handle_start_request()` and reset in `disconnect_request()` in `_core.py`; `"prioritizeTensorMetadata": False` in `tests/debug/config.py`; feature table entry and `#### Tensor metadata ordering` under `### Inspection` in `README.md`. |
| W2 | Tensor detection & priority ordering (`children.py`) | Done | Implementer | `TENSOR_METADATA_PRIORITY` (`shape`, `dtype`, `device`, `ndim`, `requires_grad`, `grad_fn`, `size`, `strides`), `is_tensor_like` (safe duck-typing + known module/type detection without importing third-party libraries), `tensor_metadata_priority_index`, and `split_prioritized_tensor_children` implemented in `src/debugpy/server/inspect/children.py`. |
| W3 | DAP Variables ordering, filtering & paging (`eval.py`) | Done | Implementer | `prioritize_tensor_metadata` override/accessor added on `Value`/`Variable`, propagated in `make_variable`/`set_variable`, and applied in `Value.variables()` across `NumpyInspector`, non-grouping, and grouping paths while preserving `filter` (`"named"` / `"indexed"`), `start`/`count` paging, and custom/pandas inspectors. |
| W4 | Unit & DAP integration tests + CI workflow registration | Done | Implementer | Added `tests/debugpy/server/inspect/test_tensor_metadata_order.py` and `test_prioritize_tensor_metadata_dap` / `test_prioritize_tensor_metadata_invalid_config` in `tests/debugpy/test_numpy.py`; verified `tests/debugpy/server/inspect/` and `tests/debugpy/test_numpy.py` are already registered in `.github/workflows/ci.yml` and `full-tests*.yml`. |
| W5 | Dual-backend, lint, import-linter, and wheel verification | In Progress | Implementer / Validation | Completed: `uvx ruff check .` passed, `lint-imports` passed (3 contracts kept, 0 broken), `debugpy_native_tests` passed on `monitoring` (135/135) and `settrace` (135/135) on CPython 3.14.6 Windows x64 (`native-test-env-4`). Pending: packaged wheel verification (`debugpy_artifact_verification`) and full CI matrix (Linux/macOS, Python 3.10–3.13, PyTorch/JAX/TF in user environments). |
| W6 | Code review, PR publication, PR Watcher handoff & QAbot | In Progress | Parent / Review / QAbot | Completed: local `debugpy_code_review` (no actionable defects; `file_comments: []`, "Looks good to merge"). Pending: plan archival by host, commit, push, PR publication, PR Watcher handoff, advisory headless VS Code QAbot (`_DebugpyQABugBash` / `debugpy_pr_qabot`), PR review, and human merge. |

## Investigation log

### 2026-12-15 — Initial materialization from supplied investigation evidence

- **Issue #415 characterization (supplied):** Stopping at a DAP breakpoint with a `(2, 3, 4)` PyTorch tensor puts `shape` last among the 50 returned children on both `sys.monitoring` and `sys.settrace`. Existing `variablePresentation` options only control category visibility/grouping (`special`, `protected`, `function`, `class`), not per-property order.
- **Design anchors (supplied):**
  - Configuration: `src/debugpy/common/configuration.py`, `src/debugpy/adapter/clients.py` (already invokes `validate_integration_options`), `src/debugpy/server/adapters/_core.py`, `tests/debug/config.py`, `README.md`.
  - Inspection & ordering: `src/debugpy/server/inspect/children.py`, `src/debugpy/server/eval.py`.
  - Tests & CI: `tests/debugpy/server/inspect/test_tensor_metadata_order.py`, `tests/debugpy/test_numpy.py`, `.github/workflows/full-tests*.yml` (and `ci.yml`).
- Planner did not run tests, inspect product source, or execute git commands during materialization.

### 2026-12-15 — Implementation, native validation, and local code review completed

- **Implementation completed (caller-verified):**
  - `src/debugpy/common/configuration.py`: `validate_prioritize_tensor_metadata` (rejects non-bool including `None`, default `False`) wired into `validate_integration_options`.
  - `src/debugpy/server/adapters/_core.py`: `_prioritize_tensor_metadata` session state parsed in `_handle_start_request()` and reset in `disconnect_request()`.
  - `src/debugpy/server/inspect/children.py`: `TENSOR_METADATA_PRIORITY` (`shape`, `dtype`, `device`, `ndim`, `requires_grad`, `grad_fn`, `size`, `strides`), `is_tensor_like` (safe duck-typing + known module/type detection without importing third-party libraries), `tensor_metadata_priority_index`, and `split_prioritized_tensor_children`.
  - `src/debugpy/server/eval.py`: `prioritize_tensor_metadata` override/accessor on `Value`/`Variable`, propagated in `make_variable`/`set_variable`, and applied in `Value.variables()` across `NumpyInspector`, non-grouping, and grouping paths while preserving `filter` (`"named"` / `"indexed"`), `start`/`count` paging, and custom/pandas inspectors.
  - `tests/debug/config.py`: `"prioritizeTensorMetadata": False` in `DebugConfig.PROPERTIES`.
  - `README.md`: Feature table entry and `#### Tensor metadata ordering` documentation under `### Inspection`.
  - Tests added: `tests/debugpy/server/inspect/test_tensor_metadata_order.py` (unit tests) and `tests/debugpy/test_numpy.py` (`test_prioritize_tensor_metadata_dap`, `test_prioritize_tensor_metadata_invalid_config`). Verified `tests/debugpy/server/inspect/` and `tests/debugpy/test_numpy.py` are already registered in `.github/workflows/ci.yml` and `full-tests*.yml`.
- **Native validation completed (CPython 3.14.6, Windows x64, `uv` isolated env `native-test-env-4`):**
  - `debugpy_native_tests` (`monitoring`): 135 passed, 0 failed, 0 skipped (`tests/debugpy/server/inspect/test_tensor_metadata_order.py`, `tests/debugpy/test_numpy.py`, `tests/debugpy/server/inspect/test_dict_key_order.py`, `tests/debugpy/server/inspect/test_plugins.py`), artifact `native-tests-monitoring-4/tests.json`.
  - `debugpy_native_tests` (`settrace`): 135 passed, 0 failed, 0 skipped (same selectors), artifact `native-tests-settrace-4/tests.json`.
  - `uvx ruff check .`: All checks passed.
  - `PYTHONPATH=src uvx --from import-linter lint-imports`: 3 contracts kept, 0 broken.
- **Local code review:**
  - `debugpy_code_review` (local): No actionable defects (`file_comments: []`, "Looks good to merge").
- **Remaining limits / post-commit checks:**
  - Packaged wheel verification (`debugpy_artifact_verification`), real headless VS Code QAbot (`_DebugpyQABugBash` / `debugpy_pr_qabot`), full CI matrix (Linux/macOS, Python 3.10–3.13, PyTorch/JAX/TF in user environments), PR review, and human merge remain pending.
- **Milestone:** Ready for archival (by trusted host during PR preparation), commit, push, PR publication, packaged verification, PR Watcher handoff, and advisory VS Code QAbot verification.

## Decisions

| Date | Decision | Rationale |
| --- | --- | --- |
| 2026-12-15 | Expose opt-in boolean `"prioritizeTensorMetadata"` (default `False`) following `"dictKeyOrder"` / `"debugConsoleBreakpoints"` / `"adjustBreakpointLines"` | Keeps default DAP Variables behavior 100% backward-compatible while matching established configuration validation, server lifecycle reset, and documentation patterns. |
| 2026-12-15 | Use `TENSOR_METADATA_PRIORITY = ("shape", "dtype", "device", "ndim", "requires_grad", "grad_fn", "size", "strides")` with non-callable filtering | Surfaces highest-value tensor inspection properties first while keeping callable methods (such as PyTorch's `tensor.size`) out of regular prioritized metadata. |
| 2026-12-15 | Detect tensor-like objects via `sys.modules`/MRO without importing libraries, plus structural Array API check (`shape` and `dtype`), excluding `CustomInspector` and `PandasInspector` | Avoids import overhead/side effects, protects against hostile `__getattribute__` and class/primitive/mapping false positives, and preserves custom/pandas inspector semantics. |
| 2026-12-15 | Keep issue #406 out of scope | Compact Debug Console summary for arrays is a separate feature issue and outside the #415 Variables ordering scope. |

## Risks / unknowns

- **Hostile or lazy attributes:** Objects with custom `__getattribute__`, descriptors, or properties that raise when accessed for `shape`/`dtype` or prioritized metadata must not crash Variables expansion or leak exceptions.
- **Count & paging invariants:** Reordering prioritized metadata ahead of grouped containers and indexed children must keep `namedVariables`, `indexedVariables`, and `start`/`count` slicing exact across both `"named"` and `"indexed"` filters.
- **Grouping & `variablePresentation` interaction:** Prioritized metadata ordering must behave predictably when `variablePresentation` hides or groups categories (`special`, `protected`, `function`, `class`).
- **Optional PyTorch availability in test environments:** Real `torch.Tensor` DAP verification depends on an environment with `torch` installed (mitigated by running an isolated `uv run --with torch` DAP verification probe in addition to conditional/NumPy pytest coverage).

- **Remaining verification limits (pre-merge):** Packaged wheel verification (`debugpy_artifact_verification`), real headless VS Code QAbot (`_DebugpyQABugBash` / `debugpy_pr_qabot`), full CI matrix (Linux/macOS, Python 3.10–3.13, PyTorch/JAX/TF in user environments), PR review, and human merge have not yet run.

## Learnings

- *(None recorded yet; capture post-implementation and review findings here.)*

## Next steps

1. **PR preparation & publication** (Owner: Parent / Trusted host) — Archive this plan via `git mv` during PR preparation, commit, push, and publish the PR. Exit criteria: PR opened against `microsoft/debugpy2` with plan archived cleanly.
2. **Packaged wheel verification** (Owner: Validation) — Run `debugpy_artifact_verification` to validate the packaged wheel. Exit criteria: wheel verification passes with retained evidence.
3. **PR Watcher handoff & CI/review tracking** (Owner: Parent / PR Watcher) — Hand off the PR to the source PR Watcher and monitor the full CI matrix (Linux/macOS, Python 3.10–3.13) and PR review feedback. Exit criteria: CI green and review feedback resolved.
4. **Advisory headless VS Code QAbot verification** (Owner: QAbot) — Run `_DebugpyQABugBash` / `debugpy_pr_qabot` against the PR. Exit criteria: QAbot verification evidence recorded.
5. **Human merge** (Owner: Human) — Explicit merge after CI, review, and verification gates pass.
