# 0005 — Security trust model for the debug transport and process attach

- **Status:** Accepted
- **Deciders:** debugpy v2 team
- **Related:** `common/sockets.py`, `common/util.py`, `common/json.py`,
  `adapter/servers.py`, `adapter/clients.py`, `server/adapters/_core.py`,
  `server/api.py`, `server/attach_to_pid.py`, `server/injection/`
- **Reference:** `reports/security-audit-2026-06-12.md`
- **Supersedes/refines:** complements [0002](0002-pid-injection.md) (PID
  injection mechanism) with its security posture.

## Context

debugpy is, by design, a **remote code execution service**: a debugger exists to
evaluate arbitrary expressions, set arbitrary state, and run arbitrary code in
the debuggee on behalf of a connected client. We cannot "sandbox away" that
capability without destroying the product. Security therefore is not about
preventing code execution — it is about controlling **who** is allowed to ask
for it.

A security audit (`reports/security-audit-2026-06-12.md`) framed the threat model
around two trust boundaries:

1. **The socket boundary** — the DAP transport between client, adapter, server,
   and launcher. Anyone who can both *reach* a listening port and *satisfy* its
   authentication can drive the debuggee. The controls are therefore the **bind
   address** (who can reach it) and the **access token** (who is authorized).

2. **The attach boundary** — loading the debug server into a foreign, already
   running process via `sys.remote_exec` or native injection (gdb/lldb/DLL).
   The OS is the real enforcement point here (ptrace scope, `task_for_pid`,
   `SeDebugPrivilege`): you cannot inject into a process you do not already have
   the privilege to control.

The audit found that, while these boundaries existed, several defaults and
implementation details widened them more than necessary: non-loopback binds
happened silently and could be unauthenticated; tokens were compared with `!=`
(timing-variable) and were written verbatim into logs; an attach script was
created at a predictable path; native injection shelled out via `shell=True`;
and a debug-only code path `eval()`ed a format string.

## Decision

Treat debugpy as RCE-by-design and **harden the two trust boundaries** rather
than attempt to neuter the execution capability. Concretely:

### Socket boundary

- **Loopback is the safe default; non-loopback is an explicit, audited act.**
  `sockets.enforce_listen_policy()` refuses to bind a debug listener to a
  non-loopback interface unless the operator opts in with
  `DEBUGPY_ALLOW_REMOTE=1`. Loopback and in-process binds keep their existing
  no-token fast path. When a non-loopback listener is started without an access
  token, a prominent `SECURITY:` warning is logged. We deliberately chose
  *opt-in + warning* over a hard token requirement because `debugpy.listen()`
  exposes no token parameter and remote debugging (e.g. into a container bound
  to `0.0.0.0`) is a first-class, documented workflow; the gate ensures it can
  no longer happen by accident.

- **Tokens are compared in constant time.** All access-token checks go through
  `util.tokens_equal()`, which wraps `hmac.compare_digest` and tolerates `None`
  / missing-property values safely. This removes the timing side channel from
  the two authorization sites (`adapter/servers.py`, `server/adapters/_core.py`).

- **Tokens are never written to logs.** `util.redact_argv_tokens()` masks the
  value following any `*token*` flag before a spawn command line is logged, and
  the injected-attach setup dict is redacted likewise.

- **Transport confidentiality/integrity is delegated to the operator.** The DAP
  transport is plaintext; for off-box debugging the operator is expected to
  tunnel it (SSH, or a TLS-terminating proxy). This keeps the debugger simple
  and is consistent with the loopback-by-default posture above.

### Attach boundary

- **The OS remains the authority**, but we add cheap pre-flight checks
  (`attach_to_pid._check_injection_target`): on Linux a uid mismatch is a hard
  refusal, and a target that does not look like a Python interpreter produces a
  warning. This converts a likely-misdirected attach into a clear error instead
  of corrupting an unrelated process.

- **The `sys.remote_exec` bootstrap script is created securely.** It is written
  with `tempfile.mkstemp` (`O_EXCL`, `0o600`) under the per-user temp dir rather
  than at a predictable `debugpy_attach_<pid>.py` path, closing a
  predictable-name race and avoiding world-readable token exposure. A
  bounded-wait fallback deletes the file if the target never consumes it.

- **Native injection no longer uses a shell.** gdb/lldb are launched via an argv
  list with `shell=False`, resolved to an absolute path via `shutil.which`, and
  `DEBUGPY_GDB_SCAN_SHARED_LIBRARIES` entries are validated against a
  conservative character whitelist before being passed to gdb.

- **Windows injection refuses to reuse a squatted object.** The shared-memory
  mapping name is still derived from the target PID (the native DLL computes the
  same name from `GetCurrentProcessId()`), but the injector now aborts if the
  mapping already exists (`ERROR_ALREADY_EXISTS`), so it never writes a
  token-bearing payload into an object another same-user process pre-created.

### Internal robustness

- **No `eval()` of format strings.** `common/json.JsonObject.__format__` now
  parses its format spec with an explicit `ast.literal_eval`-based parser
  instead of `eval()`, removing a latent code-execution sink even though it was
  only reachable from internal logging.

## Consequences

- ✅ The dangerous default (silent, unauthenticated `0.0.0.0` listener) is gone;
  remote exposure is now a deliberate, logged choice.
- ✅ Token comparisons are timing-safe and tokens no longer leak into log files.
- ✅ Attach is harder to misdirect, creates no predictable token-bearing file,
  and no longer passes attacker-influenceable strings through a shell.
- ✅ A latent `eval()` sink is removed.
- ⚠️ **Behavior change:** binding a listener to a non-loopback address now
  requires `DEBUGPY_ALLOW_REMOTE=1`. Existing remote-debug setups must set this
  environment variable. This is intentional and documented.
- ⚠️ Full nonce-based naming of the Windows injection objects would require a
  coordinated change to the prebuilt native DLL (`attach.c`) and a rebuild,
  which is out of scope for a Python-only change; the collision guard is the
  shippable mitigation in the meantime.
- ⚠️ We continue to rely on the OS for the attach boundary and on the operator
  for transport encryption. debugpy does not, and will not, attempt to be a
  sandbox.
