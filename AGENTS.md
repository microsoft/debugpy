# Agent Instructions

## Repository context

This is `microsoft/debugpy2`, the from-scratch debugpy v2 implementation. The
Python package and CLI module are still named `debugpy`. Do not assume the
debugpy v1 / vendored `pydevd` architecture applies here.

- [README.md](README.md) describes supported behavior and Python versions.
- [CONTRIBUTING.md](CONTRIBUTING.md) owns environment setup and development
  commands; use an isolated environment rather than changing a shared interpreter.
- [docs/onboarding.md](docs/onboarding.md) is the introductory code and test map.
- [CONTEXT.md](CONTEXT.md) describes process topology and package boundaries;
  [docs/adr/README.md](docs/adr/README.md) records architectural decisions.
- [LESSONS.md](LESSONS.md) records runtime pitfalls and their regressions. Read
  relevant entries before changing debugger behavior; preserve their stated
  Python-version, platform, tracing-backend, and installation-layout limits.

## Investigating problems

Before implementing, investigate the problem beyond the initial description.
Identify what would change your diagnosis, then actively look for evidence that
could confirm or challenge it. Follow relevant references and look for related
discussions or prior fixes. If an important assumption remains unverified, say
so rather than treating it as fact.

## Code and test boundaries

- `src/debugpy/public_api.py` is the public API facade. Keep server imports lazy.
- `src/debugpy/common/` is the shared kernel for messaging, logging, and utilities.
- `src/debugpy/adapter/` brokers DAP connections and session lifecycle.
  `src/debugpy/launcher/` starts and supervises the debuggee.
- `src/debugpy/server/` runs inside the debuggee. Tracing lives in `tracing/`,
  inspection in `inspect/`, framework integration in `frameworks/`, and
  attach-to-PID support in `injection/`.
- `tests/debugpy/` contains DAP integration scenarios; `tests/debug/` is their
  shared harness. `tests/tests/` contains focused internal tests.

Preserve the import contracts in [pyproject.toml](pyproject.toml): `common`
must not import `adapter`, `launcher`, or `server`; `server` must not import
`adapter`; `adapter` must not import `launcher` (it spawns it instead).
Reuse the existing owner of shared behavior rather than duplicating logic
across tracing engines or protocol layers.

## Compatibility and validation

The package supports Python 3.10+. Keep runtime code compatible with that minimum,
even though development tools may target a newer Python version. Python 3.12+
normally uses `sys.monitoring`; Python 3.10-3.11 uses `sys.settrace`.

Use the tools and environments described in [CONTRIBUTING.md](CONTRIBUTING.md).
Run commands from the repository root. For example, with Python 3.12 available:

```text
python -m ruff check .
lint-imports
python -m tox -e py312 --develop -- tests/debugpy/test_breakpoints.py -k conditional
```

- Format only changed Python files with Ruff; the configured line length is 88.
- Add focused regression coverage for behavior introduced or fixed. Prefer
  internal tests for isolated logic and DAP scenarios for observable session
  behavior. Keep unrelated code, tests, and formatting out of the change.
- Start with the smallest relevant test selection. Before submitting runtime
  changes, also run the relevant selection without `--develop` to exercise the
  packaged installation rather than only the editable source layout.
- For tracing, stepping, and exception changes, exercise relevant cases with
  both monitoring and settrace. `DEBUGPY_USE_SETTRACE=1` forces settrace on
  Python 3.12+; tox passes that environment variable through. See the contributor
  guide for platform-specific environment-variable commands.
- Direct pytest runs need test dependencies and
  `python -Xfrozen_modules=off -m pytest`. Free-threaded builds use
  `tests/requirements-base.txt` rather than the gevent-inclusive requirements.
- Use [CI](.github/workflows/ci.yml) and the
  [full test matrix](.github/workflows/full-tests.yml) to identify relevant
  platform/version coverage. Do not equate one local interpreter with full
  compatibility.
- For documentation-only changes, check referenced paths and command accuracy;
  do not add runtime tests that merely assert prose.

## Adding tests

The `full-tests*.yml` workflows use explicit test-file lists. When adding a
test file, include it in the appropriate group in each applicable full-tests
workflow; omit it only for a deliberate reason, such as a platform-specific
test. Consider whether it should also be included in a smoke-test group in
`.github/workflows/ci.yml`.

## Landing the Plane (Session Completion)

**When ending a work session**, you MUST complete ALL steps below. Work is NOT complete until `git push` succeeds.

**MANDATORY WORKFLOW:**

1. **File issues for remaining work** - Create issues for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **PUSH TO REMOTE** - This is MANDATORY:
   ```bash
   git pull --rebase
   git push
   git status  # MUST show "up to date with origin"
   ```
5. **Clean up** - Clear stashes, prune remote branches
6. **Verify** - All changes committed AND pushed
7. **Hand off** - Provide context for next session

**CRITICAL RULES:**
- Work is NOT complete until `git push` succeeds
- NEVER stop before pushing - that leaves work stranded locally
- NEVER say "ready to push when you are" - YOU must push
- If push fails, resolve and retry until it succeeds

