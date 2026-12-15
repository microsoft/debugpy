# 0004 — Put the shared DAP capability contract in `common`, enforced by import-linter

- **Status:** Accepted
- **Deciders:** debugpy v2 team
- **Related:** `common/capabilities.py`, `adapter/__init__.py`, `adapter/components.py`, `server/adapters.py`, `pyproject.toml` (`[tool.importlinter]`)
- **Supersedes:** the earlier arrangement where `server` imported these from `adapter`.

## Context

Both the **adapter** broker and the **server** (running inside the debuggee)
need a shared notion of DAP *capabilities* (the `supports*` feature flags
advertised during `initialize`) and the standard *exception filters*. In v1 the
`Capabilities` base class and the `CAPABILITIES` / `EXCEPTION_FILTERS` constants
lived in the `adapter` package. As a result `server` imported from `adapter`:

```
server/adapters.py:  from debugpy.adapter import components  (Capabilities base)
server/api.py:       from debugpy import adapter             (CAPABILITIES)
```

This is a **layer inversion**. The debuggee-resident server pulling in the
broker package means the two layers cannot evolve independently, and it implies
the adapter's broker code could be loaded into the debuggee. The capabilities
are *shared contract*, not broker behavior — they do not belong to either side.

## Decision

Move the shared contract into the kernel: create `common/capabilities.py` owning
the `Capabilities` class, the `CAPABILITIES` dict, and the `EXCEPTION_FILTERS`
list. Both layers import from `common`:

- `adapter/__init__.py` and `adapter/components.py` re-export from
  `common.capabilities` for backward compatibility.
- `server/adapters.py` and `server/api.py` import directly from
  `common.capabilities`; `server/api.py` derives the adapter directory via a
  local `_adapter_dir()` helper instead of `import debugpy.adapter`.

Lock the corrected direction in with **import-linter** contracts in
`pyproject.toml`, run in the CI `Lint` job:

1. `common` must not import `adapter` / `launcher` / `server`.
2. `server` must not import `adapter`.
3. `adapter` must not import `launcher` (the adapter *spawns* the launcher;
   the `_launcher_dir()` helper in `adapter/clients.py` avoids the import).

## Consequences

- ✅ The `server → adapter` edge is gone; the shared contract has a single home
  in the innermost layer, where both consumers legitimately depend on it.
- ✅ Regressions are caught mechanically in CI, not in review — a deliberate
  `common → server` import (or `server → adapter`) fails the build.
- ✅ Back-compat re-exports mean existing `adapter`-qualified references keep
  working.
- ⚠️ `common` is the shared kernel: only put genuinely shared, dependency-light
  contract there. Capabilities import only `common.{json,log,messaging}`. Do not
  let `common` grow broker- or server-specific logic.
