# Architecture Decision Records

This directory records significant architectural decisions for debugpy v2, using
a lightweight [MADR](https://adr.github.io/madr/)-style format.

Each ADR captures the **context** (forces at play), the **decision** made, and
its **consequences**. ADRs are immutable once accepted: to change a decision,
add a new ADR that supersedes the old one rather than editing history.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-tracing-engine-split.md) | Split the tracing backend behind a `TracingEngine` ABC | Accepted |
| [0002](0002-pid-injection.md) | Attach to running processes via native PID code injection | Accepted |
| [0003](0003-lazy-public-api-facade.md) | Keep `server` out of process via a lazy public-API facade | Accepted |
| [0004](0004-shared-capabilities-in-common.md) | Put the shared DAP capability contract in `common`, enforced by import-linter | Accepted |
| [0005](0005-security-trust-model.md) | Security trust model for the debug transport and process attach | Accepted |
| [0006](0006-adapter-session-profiles.md) | Make adapter component roles explicit with session profiles | Accepted |
| [0007](0007-separate-adapter-and-test-session-lifecycles.md) | Keep adapter and test session lifecycles separate | Accepted |

## Writing a new ADR

1. Copy the structure of an existing record.
2. Number it sequentially (`NNNN-short-title.md`).
3. Set status to `Proposed`, then `Accepted` once agreed.
4. Add a row to the table above.
