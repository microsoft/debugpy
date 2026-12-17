# debugpy v2 — Architectural Context

> Orientation for humans and AI agents working in this codebase. Describes the
> domain, the process topology, the package layers and the boundaries between
> them. For decision records see [docs/adr/](docs/adr/). For hard-won runtime
> bug lessons see [LESSONS.md](LESSONS.md). This file is the *map*; LESSONS.md is
> the *field notes*.

## 1. What this is

debugpy is a from-scratch ("v2") implementation of the **Debug Adapter Protocol
(DAP)** for Python 3.10+. A DAP client (e.g. VS Code) speaks JSON over a socket
or stdio to debug a running Python program. debugpy implements the Python side
of that protocol: setting breakpoints, stepping, inspecting variables,
evaluating expressions, and handling exceptions.

The **server** layer (the debugger that lives inside the debuggee) is new in v2.
The **adapter / launcher / common** layers are largely inherited from debugpy v1.

## 2. Process topology (four roles)

debugpy is multi-process. A full launch session involves four roles:

```
┌────────────┐  DAP/JSON over   ┌──────────────────┐  DAP/JSON over  ┌───────────────────────┐
│  Client    │◀─ socket/stdio ─▶│  adapter         │◀─ socket ──────▶│  server (in the       │
│ (VS Code)  │                  │  (broker proc)   │                 │  debuggee process)    │
└────────────┘                  └────────┬─────────┘                 └──────────┬────────────┘
                                         │ spawns                               │ runs inside
                                         ▼                                      ▼
                                ┌──────────────────┐                ┌───────────────────────┐
                                │  launcher        │── spawns ────▶ │  debuggee + tracing   │
                                │  (launcher proc) │                │  engine               │
                                └──────────────────┘                └───────────────────────┘

                    common/  — shared kernel (messaging, json, log, sockets, util)
                    imported by all roles
```

- **Client** — the IDE/editor. Not part of this repo; the protocol peer.
- **adapter** — a broker process. Terminates the client DAP connection, owns the
  debug `Session`, and brokers messages between client, launcher and server.
  Entry point: `debugpy/adapter/__main__.py`.
- **launcher** — spawns and supervises the debuggee process, redirects its
  output, and reports process/exit events. Entry point:
  `debugpy/launcher/__main__.py`.
- **server** — the actual debugger, resident **inside** the debuggee process.
  It installs the tracing engine and handles server-side DAP requests.

Two important variations:

- **attach** sessions may have no launcher (the debuggee already exists; the
  server is injected — see [ADR 0002](docs/adr/0002-pid-injection.md)).
- **in-process** mode (`in_process_debug_adapter=True`) collapses adapter and
  server into one process for embedding scenarios.

### Session lifecycle (sequence)

A **launch** session — the client asks the adapter to start and debug a new
process. The adapter spawns the launcher, which spawns the debuggee with the
server resident inside it; the server then connects *back* to the adapter:

```mermaid
sequenceDiagram
    participant C as Client (VS Code)
    participant A as adapter
    participant L as launcher
    participant S as server (in debuggee)

    C->>A: initialize
    A-->>C: capabilities
    C->>A: launch
    A->>L: spawn launcher process
    L->>S: spawn debuggee (debugpy server bootstrapped)
    S->>A: connect back + "server ready"
    C->>A: setBreakpoints / configuration
    A->>S: forward configuration
    C->>A: configurationDone
    A->>S: configurationDone
    S-->>A: process / continued events
    A-->>C: forward events
    Note over S: program runs<br/>on breakpoint hit
    S-->>A: stopped
    A-->>C: stopped
    C->>A: stackTrace / variables / continue
    A->>S: forward requests
    S-->>L: process exits
    L-->>A: exited / terminated
    A-->>C: exited / terminated
```

An **attach by PID** session has no launcher: the server is injected into an
already-running process (see [ADR 0002](docs/adr/0002-pid-injection.md)) and
connects to the adapter directly.

```mermaid
sequenceDiagram
    participant C as Client (VS Code)
    participant A as adapter
    participant P as target process
    participant S as server (injected)

    C->>A: initialize / attach (pid)
    A->>P: inject server (native or sys.remote_exec)
    P->>S: bootstrap debugpy server in-process
    S->>A: connect back + "server ready"
    C->>A: setBreakpoints / configurationDone
    A->>S: forward configuration
    S-->>A: stopped / events
    A-->>C: forward events
```

## 3. Package layers

Dependencies must point **inward**: outer layers may import inner layers, never
the reverse. The innermost layer is `common`.

| Package | Role | Layer |
|---|---|---|
| `debugpy/__init__.py`, `public_api.py` | Stable public API facade (lazy) | Entry / Contract |
| `common/` | messaging, json, log, sockets, util, capabilities | **Shared kernel** |
| `adapter/` | Broker: clients, servers, launchers, sessions, components | Adapter (in+out) |
| `launcher/` | Spawns & supervises the debuggee, redirects output | Adapter (out) |
| `server/` | In-debuggee debugger (DAP handler + domain) | Domain + Adapter |
| `server/tracing/` | Breakpoints, stepping, exceptions, engines | **Domain core** |
| `server/inspect/`, `eval.py`, `safe_repr.py` | Variable inspection / REPL | Domain |
| `server/frameworks/` | Django / Jinja2 template debugging | Domain plugin |
| `server/injection/` | Cross-platform PID attach (posix/windows) | Infrastructure |

### Enforced boundary rules

These are enforced in CI by **import-linter** (`[tool.importlinter]` in
`pyproject.toml`, run in the `Lint` job). A violation fails the build:

1. `common` must not import `adapter`, `launcher`, or `server`
   (the shared kernel never depends on an outer layer).
2. `server` must not import the `adapter` package
   (the debuggee-resident code must not pull in the broker).
3. `adapter` must not import the `launcher` package
   (the adapter *spawns* the launcher as a process; that is a runtime
   relationship, not an import-time one).

## 4. Key seams (where to plug in / what not to break)

- **Public API facade** — `public_api.py` + the `_api` decorator. Every public
  function lazily imports `debugpy.server.api` only *when invoked*, so the
  heavyweight `server` package is never loaded in the adapter, the tests, or
  `setup.py`. See [ADR 0003](docs/adr/0003-lazy-public-api-facade.md). Do not
  add a module-level `import debugpy.server` to the facade.
- **Tracing engine ABC** — `server/tracing/engine.py` defines `TracingEngine`,
  isolating the shared `Tracer` from the Python-version-specific backend
  (`MonitoringEngine` on 3.12+, `SettraceEngine` on 3.10–3.11). This is the right
  place to absorb version variance. See [ADR 0001](docs/adr/0001-tracing-engine-split.md).
- **Resident execution contract** —
  [`server/execution.py`](src/debugpy/server/execution.py) defines `DebugExecution`,
  the request-side contract implemented by the existing `Tracer` singleton.
  Resident handlers use the adapter's `_execution` reference to that same tracer;
  it is not another state owner or forwarding object. Handlers parse DAP fields,
  translate execution errors, and format client source locations. The tracer
  resolves thread IDs and validates execution state; `StepManager` resolves
  selected targets and owns target discovery/caching. Target-query results copy
  display data without exposing Python frames or bytecode-selection state.
  Step responses are sent through a synchronous hook after validation and before
  the existing resume transition, without holding the tracing condition.
  Breakpoint registries and predicates retain their existing ownership, while
  backend restrictions and source-change activation go through the tracer.
  Runtime tracing callbacks still call shared tracing logic directly; neither
  the process topology nor the `TracingEngine` contract changes.
- **Frame classification** — `server/tracing/frame_classification.py` is the
  single owner of stdlib/internal/library frame and file predicates. Do not
  re-derive stdlib roots elsewhere; import from here.
- **Stack metadata** — ordinary breakpoint, step, and live-stack frames are
  line-only. `server/tracing/source_positions.py` converts exception traceback
  locations to UTF-16 columns while building stack responses, with `endColumn`
  for same-line ranges. Traceback locations use `tb_lasti`, not the frame's later
  instruction. Repeated occurrences of one Python frame in a traceback have
  distinct DAP IDs and captured locations.
  Raised stops use a saved location only for the selected exception frame;
  live callers keep their current lines even when a saved exception is reraised.
  There is no per-frame range cache or instruction-position capture for ordinary
  breakpoint evaluation. Unavailable positions/source fall back to line-only
  metadata. Source lookup uses materialized linecache entries or direct file
  reads, never user-provided loader callbacks.
  Live-thread requests take a fresh snapshot each time; only suspended stacks are
  cached across requests. Superseded live frames and their variable containers
  are invalidated while IDs of still-present frames are preserved; failed or
  missing live snapshots release that thread's snapshot-owned registrations.
  Live snapshots use separate wrappers from active tracer work, so cleanup
  cannot invalidate frames being used for breakpoint evaluation.
  Selective snapshot cleanup removes only retired frames' smart-step target IDs;
  targets owned by retained frames remain valid.
  Range resolution validates file-backed source-cache entries before converting
  columns, so reloaded code does not use stale text.
  `server/modules.py` owns session-local module IDs shared by stack frames,
  module requests, and events. Spawned-main frames can be associated through
  exported functions (including class methods) that retain their original
  execution globals; arbitrary copied namespaces are not associated.
  Ownership traversal follows built-in cache wrappers and function `__wrapped__`
  links without invoking user attribute hooks, and detects wrapper/class cycles.
  Transport failures during module events close the affected channel without
  escaping stack inspection; unrelated errors still propagate. Module identities
  use weak references; objects that cannot be weakly referenced are logged and
  omitted rather than retained or assigned potentially reused object identities.
  Optional versions accept only built-in scalar values; unsupported or
  unrepresentable values are logged and omitted without invoking user conversion
  methods.
- **Source paths** — `tracing/frames.py` keeps `Source.path` canonical for
  equality, breakpoint binding, caches, and filesystem reads. `logical_path`
  retains a known runtime/client spelling independently. Launch and attach share
  `resolveSymlinks` parsing; omitted/true keeps existing presentation behavior.
  False installs session-local `server/source_paths.py` presentation policy:
  the first accepted client alias wins per canonical file, otherwise mappings
  and then runtime spellings provide the display path. Both tracing backends
  use this policy through source serialization. Client mapping roots remain
  lexical; only native server roots are resolved. Module paths stay in server
  coordinates. Disconnect retires the policy, aliases, and source references.
  `server/sources.py` owns the shared session-local source catalogue, positive
  references, and queued loaded-source notifications. Source serialization can
  register observations under `_cvar`, but request handlers publish notifications
  only after releasing it. References select canonical runtime sources rather
  than client display paths and are never reused on reattach. Materialized
  `linecache` text (including missing-file fallback), guarded CPython REPL lookup,
  encoding-aware file reads, and standard ZIP import reads share
  `server/source_code.py`; lazy application loaders are never invoked. Stack
  serialization uses archive metadata rather than reading or decompressing
  archive members. Cached generated Python is traceable without a source map;
  frozen origins retain their internal status. `server/frameworks/template_sources.py`
  captures original template text without retaining template objects, and keys
  anonymous templates by identity, not display name. File-backed template
  fallback uses the latest observed compilation, not a delayed older callback.
- **DAP transport** — `common/messaging.py` owns channels, requests, responses,
  events and the messaging error hierarchy. The shared DAP capability/exception
  contract lives in `common/capabilities.py` (imported by both adapter and
  server). See [ADR 0004](docs/adr/0004-shared-capabilities-in-common.md).
  Server handlers share the unknown-thread lookup/error policy through
  `server/adapters/_request_helpers.py`; argument reads, state checks, and
  response timing stay explicit in each handler. The helper neither caches
  threads nor changes the thread registry's synchronization.
  Each client sends its initial `debugpySockets` inventory directly through its
  own channel, including reattached and subprocess clients. Listener changes
  still use `sessions.report_sockets()` to notify the oldest registered session;
  startup must not depend on that selection or on previous-session cleanup.
  Socket events must not be sent while holding the session-registry lock.
  Server startup publication and API readiness checks share the server channel
  lock, so a client reacting to startup cannot observe readiness still pending.
  `wait_for_client()` is released only after startup publication completes.
  Session reset clears readiness; reinitialization alone does not restore it.
  Automatic subprocess bootstrap identifies itself in the private server-info
  handshake. Without a parent session to offer the child, the broker configures
  and detaches it before making it available for a later attach. Subprocess startup
  remembers completed configuration across a DAP disconnect; transport loss before
  configuration also releases the bootstrap, without signaling debugger readiness.
  A same-PID `exec` handoff retains the old DAP session until the specific
  replacement completes its attach, the handoff is canceled, or the existing
  wait expires. A missed or rejected offer does not end a handoff already
  claimed by another session. On cancellation, release an unclaimed
  replacement's bootstrap before waiting for the original launcher. A replacement
  that registers after its predecessor leaves the server registry cannot use the
  old session's PID entry to bypass orphan recovery. Orphan recovery has a
  separate five-second response budget; if it stalls, close the unclaimed
  transport so the bootstrap can unwind on EOF. If `exec` fails, the still-live
  connection remains eligible for reattach.
- **Thread lifecycle** — callback registration never checks other threads'
  liveness. The tracer's hidden daemon housekeeper and thread-list requests prune
  from tracing-suppressed debugger contexts: snapshot under `_cvar`, check
  liveness outside it, and remove only unchanged registry/Python-thread pairs.
  Exit events use the original channel and are published outside `_cvar`, after
  any in-flight start event. Real thread incarnations receive fresh DAP IDs;
  placeholder upgrades retain their existing ID. Fork resets discard inherited
  housekeeping state, and disconnect stops the worker without joining under locks.
- **Thread execution** — `Tracer` owns suspension policy under `_cvar`:
  process-wide stops, thread-local stops, and cumulative individual resume
  permissions. Breakpoints, exceptions, and legacy step completion follow
  `stopAllThreadsOnSuspend` (default: true).
  `singleThread` on continue/next/stepIn/stepOut takes precedence over
  `steppingResumesAllThreads`; omission preserves the legacy stepping default
  (continue still resumes all, ignoring irrelevant thread IDs). Legacy step
  resume scope does not change the completion suspension policy.
  An explicitly single-thread step stops only its target,
  without revoking other threads' resume permissions.
  Pause always requests an all-thread stop, ignoring the supplied thread ID and
  `stopAllThreadsOnSuspend`, preserving upstream compatibility. Visual Studio
  clients retain all-thread continue behavior and do not advertise single-thread
  execution.
  New threads inherit an outstanding process-wide stop, not another thread's
  individual resume permission. Continuing the last suspended thread retires
  that process-wide stop. Execution-event aggregate flags describe the resulting
  suspension policy; threads park cooperatively at safe user-code callbacks.
  Resume invalidates only the affected threads' inspection handles.
  Evaluation and variable-expansion unblocking use generation-checked leases, separate from user
  resumes; releasing a lease cannot freeze independently continued threads or
  release threads stopped by a newer generation. Execution events remain
  serialized outside `_cvar`, and responses precede user-thread resumption.
  Evaluation accepts `PYDEVD_UNBLOCK_THREADS_TIMEOUT` (default: disabled);
  variable expansion accepts `PYDEVD_UNBLOCK_THREADS_ON_VARIABLES_TIMEOUT`
  (default: 3 seconds), including user-defined child formatting.
  `DEBUGPY_` equivalents take precedence; negative timeouts disable unblocking.
- **Process names** — launcher sessions keep the launch target name supplied by
  the adapter. For attach sessions, `server/process_name.py` reports named
  multiprocessing children by their process name, otherwise uses the original
  script/module/`-c` target, runtime `__main__` metadata, or the interpreter
  basename as a deterministic fallback.
- **Framework plugins** — add template-language support under
  `server/frameworks/`.
- **Optional GUI integration** — `server/gui.py` owns the session's GUI mode
  and drives existing toolkit event queues only from the suspended main thread.
  GUI passes run outside `_cvar`, after DAP stop publication, with tracing and
  explicit debugger stops suppressed. Queued evaluation has priority and
  disconnect retires the GUI session before resuming the debuggee.
  `server/qt_threads.py` hooks supported Qt 6 scheduling methods only when the
  active engine needs per-thread tracing; it does not wrap Qt signals.
- **Breakpoint validation** — `server/tracing/breakpoints.py` owns the stored
  verification result and its DAP serialization. Django/Jinja load hooks update
  that result through the shared notification path; repeated results and stale
  breakpoint or session callbacks are ignored. A separate change lock orders
  registration, initial responses, removal, and events. Acquire it before
  `_cvar`; channel I/O and engine restarts must remain outside `_cvar`.
  Template observations reentered by breakpoint conditions or logpoints are
  deferred through shared tracing callbacks until the outer tracing lock is
  released, including false/error exits. Django render hooks do not stop inside
  these evaluations.
  Ordinary Python uses existing source/line checks. The shared, session-local
  `server/frameworks/templates.py` cache stores observed executable template
  lines separately from breakpoint requests. Django supplies locations from
  compiled node trees, including pre-attachment templates first observed during
  rendering; validation does not read source files or force other templates to
  load. Jinja supplies exact template/generated-Python line bindings from loaded
  root, block, and nested macro code and its debug metadata. Both tracing engines
  use those bindings for matching, logpoint locations, and synthetic breakpoint
  stops; unmapped generated setup/output lines cannot trigger template requests.
  Call-block helper definitions do not duplicate the invocation's breakpoint
  location; named macro definitions and repeated loop/body executions still bind.
  Pre-attachment Jinja templates are observed when their generated code executes.
  Breakpoints remain pending until observation, then verify only at supported
  executable locations. Static text, comments, closing tags, and unused Django
  child-template block headers are rejected without relocating the breakpoint.
  Cached locations also validate newly requested breakpoints immediately;
  replacement loads replace the cached lines and revalidate existing requests
  through the shared notification path. Compilation generations are captured
  before deferral so delayed older callbacks cannot overwrite a newer load.
  Lazy observation of pre-attachment or cached objects only fills unknown sources.
  Session reset retires the cache and
  framework hooks so old callbacks cannot validate a later session's breakpoints,
  even on a reused channel. Template objects are weakly tracked; cached bindings
  do not retain their namespaces or contexts. Anonymous/source-reference
  templates, columns, and template stepping are outside this validation path.
  For Python sources, the engine's `breakpoint_exclusion_reason()` supplies
  diagnostics for existing backend restrictions, without disabling registered
  breakpoints. Settrace reports internal sources and its normal-execution
  stdlib skip; monitoring does not inherit those exclusions. Missing-file
  diagnostics take precedence. `justMyCode` and stack-filter rules do not
  introduce new explicit-breakpoint exclusions.
  Python line breakpoints relocate non-executable lines by default. Sessions
  accept Boolean `adjustBreakpointLines` in `launch`/`attach` (default `true`,
  reset on disconnect) and individual `setBreakpoints` entries accept optional
  Boolean `adjustLine` overriding the session default. When adjustment is
  disabled for a line breakpoint, `_validate_location()` checks executable
  lines (reusing `FileSourceAnalysis` for on-disk files, `Change.code` on
  reload, or source compilation for in-memory/mapped sources), leaves the
  breakpoint unverified at the requested line when non-executable or
  unanalyzable, and marks it non-matching so it cannot fire on neighboring or
  synthetic lines. `autoReload` and `setSourceMap` rebinds preserve each
  breakpoint's `adjust_line` policy.
- **Platform attach** — add OS-specific injection under `server/injection/`.

## 5. Where state lives

debugpy runs one debug session per process, so several subsystems use
process-global singletons (reasonable for a debugger, but it means the domain
core is currently only exercised through full integration sessions):

- `server/tracing` — the module-global `tracer` guarded by `_cvar`.
- `adapter/servers.py` — `_connections`, `listener`, `access_token`.
- `adapter/sessions.py` — `_sessions`.

## 6. Testing model

- **Integration harness** (`tests/debug/`): drives real debug sessions across
  every supported Python (3.10–3.15, incl. free-threaded), with per-version logs
  under `tests/_logs/`. This is the primary safety net.
- **Unit tests** (`tests/tests/`): focused tests of pure logic — e.g.
  `test_frame_classification.py`, `test_sys_monitoring_hit_condition.py`. Prefer
  growing this layer for pure, extractable logic (frame classification,
  hit-condition parsing, step decisions).

## 7. See also

- [docs/onboarding.md](docs/onboarding.md) — onboarding guide for engineers new to the project.
- [docs/adr/](docs/adr/) — architecture decision records.
- [LESSONS.md](LESSONS.md) — runtime bug postmortems and gotchas.
