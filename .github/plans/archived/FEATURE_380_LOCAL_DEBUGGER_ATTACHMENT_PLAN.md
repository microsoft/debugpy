# Attach locally without TCP — #380

**Status (2026-12-17): Implementation ready for PR preparation.** Publication, native macOS CI, source PR Watcher, and review are pending. This is not a feature-complete or merge-ready declaration.

## Context

- Source: [microsoft/debugpy2#380](https://github.com/microsoft/debugpy2/issues/380).
- Goal and user impact: attach to a local Python debuggee on Linux, macOS, or Windows without relying on TCP, while preserving the existing TCP API and session behavior.
- Supplied worktree snapshot: branch `heejaechang-local-debugger-attachment`; current base `adac8eb` includes #564; reported `origin/main` is `b7c9855` (#573). These are snapshot facts, not a future commit or a PR base selection. No commit of this implementation, push, PR, or CI run was reported.
- Non-goals: changing TCP behavior, publishing the separate VS Code connector, merging, or releasing. The trusted host is authorized to publish the debugpy2 PR, use existing macOS CI and the source PR Watcher, and drive the feature to completion; this plan-writing handoff does not perform those actions.

## Constraints & policies

- Preserve Python 3.10+ and existing adapter/server import boundaries. Keep observable DAP coverage in the existing native regression harness; distinguish `sys.monitoring`, forced `sys.settrace`, and packaged-wheel results from broader compatibility claims.
- Local attach is explicit and in-process. Use OS-enforced peer access and ownership checks; do not broaden cleanup to endpoints the listener does not own.
- Archive this active plan through trusted-host PR preparation. Keep private evidence and the separate connector patch in session files; do not expose local absolute paths or publish that patch under this authority. Merge and release are not authorized.

## Acceptance Contract

1. **Observable change:** `debugpy.listen(path, in_process_debug_adapter=True)` provides an explicit local endpoint without creating IPv4/IPv6 sockets or spawning a subprocess adapter for the local path.
2. **Success criteria:**
   - Linux and macOS use a private Unix socket, enforce same-UID peers, and clean up only the owned endpoint using creator/PID and inode/ctime checks. macOS must deny the extended allow-ACL case.
   - Windows uses a named pipe with same-user access, mandatory low-integrity read/write protection, and remote-client denial.
   - A local client can attach and hit a breakpoint, receive the queued disconnect reply, then attach again to the same debuggee.
3. **Regression guard:** Existing TCP behavior is unchanged; `get_debugger_endpoint` remains TCP-only.
4. **Scope boundary:** The debugpy2 change is the publication unit. The separate VS Code Python Debugger connector patch is local evidence only; full live-editor validation was not run.

## Strategy

1. Preserve the supplied implementation shape: public API and server dispatch select the explicit in-process local path without changing TCP; platform listeners enforce access and lifecycle ownership; existing session behavior delivers queued disconnect replies and supports sequential reattach.
2. Preserve coverage in `tests/debugpy/test_api.py` and user-facing documentation in `README.md`. The reported implementation files are `src/debugpy/public_api.py`, `src/debugpy/server/api.py`, `src/debugpy/server/_local_listener.py`, and `src/debugpy/server/_local_pipe.py`.
3. Carry the supplied local evidence and its limits into PR preparation. Use the existing macOS Python 3.15 PR CI job for `tests/debugpy/test_api.py`; record what it actually exercises rather than treating a green job as proof of every macOS condition.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Local attach implementation, docs, and regression coverage | Implementation ready (reported) | debugpy2 implementer | Explicit local transport, platform safeguards, disconnect/reattach behavior, and TCP regression coverage are in the scoped change. |
| Record direct behavior and package evidence | Complete for supplied runs only | debugpy2 implementer | Linux WSL and Windows results are recorded below with backend and coverage limits. |
| Prepare, archive, and publish | Pending | Trusted host / source publication owner | Archive this plan during PR preparation, publish the scoped debugpy2 PR, and record the actual archived path and PR. |
| Native macOS validation | Pending | Existing macOS PR CI / trusted host | Inspect Python 3.15 results for native attach, cleanup, and extended allow-ACL denial; record any scenario not exercised. |
| Monitor and review | Pending | Source PR Watcher / trusted host | After archival and publication, start the source Watcher and account for CI and review outcomes without merging. |
| Merge | Not authorized | Human decision | Requires separate explicit authorization; not an agent action in this scope. |

## Investigation log

All results below were supplied by the handoff; the planner ran no tests or Git commands.

| Environment | Reported observation | Limit |
| --- | --- | --- |
| Linux WSL, monitoring and forced settrace | Real debugger hit a breakpoint and sequentially reattached under seccomp blocking IPv4/IPv6 socket creation; negative control confirmed. Selected portable-wheel tests passed. | WSL evidence, not native macOS evidence or a full Linux matrix. |
| Windows CPython 3.13 | Six focused endpoint, attach, reply, and TCP tests passed. Full DAP breakpoint and reattach through the hardened VS Code stdio relay passed under audit refusal of IP socket creation. | Relay scenario, not full live VS Code. |
| Windows portable wheel, forced settrace | Selected local cases passed. | Selected cases only. |
| Windows pipe security | Server denied a lower-integrity same-user client. | Remote-client attempt and elevated/SYSTEM cases were not tested. |
| VS Code Python Debugger connector (separate repo) | Private session artifact `vscode-python-debugger-local-attach.patch`; 22 factory tests passed on Windows. | No full live VS Code debugging and no separate publication entrusted. |
| Native macOS | Existing macOS Python 3.15 PR CI is expected to run `tests/debugpy/test_api.py`. | No CI run yet; native attach, cleanup, and extended allow-ACL denial remain unverified. |

## Decisions

- **2026-12-17 — Explicit local transport; preserve TCP.** Local attach addresses environments where IP socket creation is unavailable without changing existing TCP callers or endpoint discovery.
- **2026-12-17 — Platform-native access and cleanup controls.** Use private same-UID Unix sockets with creator-owned cleanup and same-user named pipes with mandatory integrity and remote-client protections. Record requirements separately from exercised controls.
- **2026-12-17 — Ready for PR preparation, not lifecycle completion.** Trusted host owns archival and publication; existing macOS CI supplies the next native evidence. Connector publication, merge, and release remain outside the authorization.

## Risks / unknowns

- Native macOS attach, owned cleanup, and rejection of an extended allow ACL still need evidence.
- Windows remote-client and elevated/SYSTEM scenarios were not exercised. The observed lower-integrity denial does not prove those cases.
- Standalone relay and connector factory tests do not establish end-to-end live VS Code behavior.

## Learnings

- Retain the Linux negative control alongside the successful DAP run: together they show local attachment worked under an effective IP-socket restriction.
- Keep server access-denial results, relay behavior, connector factory tests, and live-editor coverage distinct in the PR evidence.

## Next steps

1. **Trusted host / source publication owner:** take the active plan into the PR-preparation sequence, archive it there, and publish the debugpy2 PR. Exit: actual archived plan path and PR are recorded; no connector publication.
2. **Trusted host / source PR Watcher:** after archival and publication, start source monitoring and capture the macOS Python 3.15 CI result and review outcomes. Exit: tested macOS criteria and any remaining gaps are explicit, with no merge performed.
3. **Planner, only on a later bounded request:** record follow-up evidence against the archived `PLAN_PATH`; do not recreate an active plan.
