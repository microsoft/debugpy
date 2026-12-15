# 0003 — Keep `server` out of process via a lazy public-API facade

- **Status:** Accepted
- **Deciders:** debugpy v2 team
- **Related:** `public_api.py`, `debugpy/__init__.py`, `server/api.py`

## Context

`import debugpy` happens in many contexts where the debug **server** is not
needed: inside the adapter broker, in the test suite, in `setup.py`, and in any
user program that imports debugpy but never starts debugging. The `server`
package is heavyweight — it pulls in the tracing engine, inspection, eval, and
framework integrations. Loading all of that eagerly on `import debugpy` would be
wasteful and would entangle the lightweight processes with debugger internals.

At the same time, the public surface (`debugpy.listen`, `connect`,
`breakpoint`, `wait_for_client`, `configure`, `log_to`, …) must remain a small,
stable, well-documented contract.

## Decision

Define the public API as thin stubs in `public_api.py`, each decorated with
`@_api()`. The decorator returns a wrapper that imports `debugpy.server.api`
**only when the function is actually called**, then forwards to the
identically-named implementation:

```python
def _api(cancelable=False):
    def apply(f):
        @functools.wraps(f)
        def wrapper(*args, **kwargs):
            from debugpy.server import api   # imported on first call, not on import
            return getattr(api, f.__name__)(*args, **kwargs)
        ...
```

The stub bodies carry only the public docstrings (PEP 8 / `help()`-friendly);
the real behavior lives in `server/api.py`. `debugpy/__init__.py` re-exports the
stubs.

## Consequences

- ✅ `import debugpy` stays cheap; the `server` package is never loaded in the
  adapter, the tests, or `setup.py` unless a debugging entry point is invoked.
- ✅ The public contract is centralized and documented in one small file.
- ✅ The version string is available without importing `server`
  (`common._package_version` reads it once from Versioneer's `debugpy._version`;
  `public_api.py` exposes it as `__version__` without importing `common.log`,
  which reads the same value when loaded).
- ⚠️ Do **not** add a module-level `import debugpy.server` (or anything that
  transitively imports it) to the facade — that would defeat the entire
  boundary. The lazy import inside each wrapper is load-bearing.
- ⚠️ Public functions and their `server/api.py` implementations must keep
  identical names; the wrapper dispatches by `f.__name__`.
