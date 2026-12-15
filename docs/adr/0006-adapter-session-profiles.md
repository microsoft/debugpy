# 0006 - Make adapter component roles explicit with session profiles

- **Status:** Accepted
- **Deciders:** debugpy v2 team
- **Approval:** [issue #5 design approval](https://github.com/microsoft/debugpy2/issues/5#issuecomment-6820534308)
- **Related:** [session coordination](../../src/debugpy/adapter/sessions.py),
  [component access](../../src/debugpy/adapter/components.py),
  [client startup](../../src/debugpy/adapter/clients.py),
  [launcher acquisition](../../src/debugpy/adapter/launchers.py),
  [server binding](../../src/debugpy/adapter/servers.py)

## Context

The adapter supports three component arrangements: debugging a launched program,
attaching to an existing debug server, and launching without debugging.
Previously, a false-valued missing-component proxy concealed absence behind the
ordinary component interface. Callers still had to infer the session mode from
component presence, and required accesses failed indirectly inside the proxy.

Components arrive asynchronously. A required component may not have connected
yet, and a disconnected component may still contain state that teardown needs.
The arrangement is therefore not the same thing as a lifecycle phase or a
connection's live state.

## Decision

Keep one `Session` and one adapter-local `SessionProfile` enumeration:

| Profile | Required roles after establishment | Forbidden role |
| --- | --- | --- |
| `DEBUG_LAUNCH` | Client, Launcher, Server | None |
| `DEBUG_ATTACH` | Client, Server | Launcher |
| `NO_DEBUG_LAUNCH` | Client, Launcher | Server |

Client request handling validates input before selecting a profile and admitting
components. Listener creation retains its existing owner and protocol behavior;
selection occurs before session-bound component acquisition. The session checks
role admission before a constructor starts or transfers a channel, validates the
required roles at the ordinary successful-start boundary, and registers only
after the client is installed.

Actual component references are optional. Required accessors preserve
`ComponentNotAvailable` and the existing DAP failure translation; an installed
but disconnected component still uses the transport's existing error path.
The `no_debug` convenience property is derived from the profile rather than
maintained as a second writable mode flag.

A validation failure leaves the profile unselected and permits a subsequent
valid start. Once acquisition has begun, the profile is not reset merely because
no component has arrived: an outstanding launcher callback can still bind.
Repeated acquisition with the same profile retains existing handling; changing
the profile after acquisition has begun is rejected. This is not a new guarantee
of rollback or retry after partial startup. PID attach attempt correlation,
cancellation, and stale-request checks remain separate from profile admission.

Finalization still depends on installed components and accepted start-request
facts, not the intended profile. In particular, a launcher that has not arrived
does not change the default `terminateDebuggee` policy. Keep the old server object
through message draining and process-replacement cleanup; detachment returns
channel ownership to `Connection`, and a later client selects a new session's
attach profile. No profile is transmitted to an editor or debuggee.

## Consequences

- Component combinations and required access are explicit without a hierarchy
  of shallow session subclasses or a general-purpose state machine.
- Session mode no longer needs to be reconstructed at process/exit event-routing
  call sites, but meaningful presence checks remain in construction and cleanup.
- Launch, attach, noDebug, DAP ordering, listener behavior, and the adapter/server
  import boundaries remain the compatibility contract.
- Focused tests must establish the intended profile rather than bypassing
  startup invariants with unconfigured raw sessions.
- This does not redesign transport locking, tracing, PID injection, or resource
  ownership. Existing queued-message, reattachment, and stale-attempt regressions
  must remain covered.
