# Onboarding Guide — debugpy v2

Welcome! This guide gets a new engineer productive on **debugpy v2**, even with
little prior knowledge of debuggers, the Debug Adapter Protocol, or this
codebase. Read it top to bottom the first time; afterwards it doubles as a
reference map.

> **TL;DR**
> debugpy v2 is a from-scratch Python debugger that speaks the **Debug Adapter
> Protocol (DAP)** to editors like VS Code. It is multi-process. The new,
> interesting part is the **server** (the debugger that runs *inside* your
> program). Tests are the real spec — run them with `tox`. Architecture lives in
> [CONTEXT.md](../CONTEXT.md); decisions in [docs/adr/](adr/); hard-won bug
> lessons in [LESSONS.md](../LESSONS.md).

---

## 1. What is debugpy, in plain terms?

When you set a breakpoint in VS Code and hit "Run and Debug" on a Python file,
something has to:

1. Start your program.
2. Pause it when it reaches a breakpoint.
3. Let the editor ask "what are the local variables here?", "step to the next
   line", "evaluate this expression", etc.

debugpy is that "something" for Python. The editor (the **client**) and debugpy
talk to each other using a standard JSON-based protocol called the
[**Debug Adapter Protocol (DAP)**](https://microsoft.github.io/debug-adapter-protocol/).
DAP is to debuggers what LSP is to language servers: one protocol, many
editors. If you understand the request/response/event shape of DAP, most of this
codebase will make sense.

### Why "v2"?

This is a **ground-up rewrite** of debugpy:

- It supports **Python 3.10+** only (v1 went back to 2.7 via a vendored engine
  called `pydevd`). There is no `pydevd` here.
- On **Python 3.12+** it uses [`sys.monitoring`](https://docs.python.org/3/library/sys.monitoring.html)
  (PEP 669) — a modern, low-overhead hook for "tell me when a line runs / a
  function is called / an exception is raised".
- On **Python 3.10–3.11** it falls back to the older
  [`sys.settrace`](https://docs.python.org/3/library/sys.html#sys.settrace) API.

Keep this dual-engine fact in your head — it explains a lot of branching and a
lot of test/CI behaviour (see [§8](#8-the-two-tracing-engines-burn-this-in)).

---

## 2. Prerequisites & first-day setup

You need:

- **Git** and a clone of this repo.
- At least one supported **Python 3.10–3.15**. To really exercise things you
  eventually want several versions, but one is fine to start.
- A C toolchain is only needed if you touch native PID-injection binaries
  (most people never do — prebuilt binaries are checked in).

### Create a virtual environment and install

```bash
# from the repo root
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# Editable install so `import debugpy` resolves to ./src/debugpy
pip install -e .

# Test + lint tooling
pip install -r tests/requirements.txt
pip install ruff tox
```

For free-threaded Python (`3.14t` or `3.15t`), install
`tests/requirements-base.txt` instead. gevent does not support free-threaded
Python, so its tests skip while the remaining integration tests still run.

> **Editable vs. installed — remember this.** An editable install (`pip install -e .`)
> imports straight from `src/`. CI installs a **built wheel** into
> `site-packages`. Several real bugs (see [LESSONS.md](../LESSONS.md)) only
> appeared under the wheel layout. When something passes locally but fails in
> CI, suspect the install layout first.

### Smoke-test that it works

Debug a trivial script from the command line:

```bash
# Terminal 1: start the program under the debugger, waiting for a client
python -m debugpy --listen 5678 --wait-for-client your_script.py
```

Then attach from VS Code with an "attach" configuration pointing at port 5678.
Or just run the test suite (next section) — that exercises everything end to
end.

---

## 3. Running the tests (the real spec)

The test suite is the primary source of truth and your main safety net. It
drives **real debug sessions** across every supported Python version.

### With tox (recommended)

```bash
# Run the whole suite on one interpreter, against the source (fast iteration)
tox -e py312 --develop

# Run on several versions
tox -e py310,py312,py314

# Pass pytest args after --
tox -e py312 --develop -- tests/debugpy/test_breakpoints.py -k conditional
```

The tox environments are defined in [tox.ini](../tox.ini)
(`py{310,311,312,313,314,315}`, plus coverage variants).

### Template stepping policy

With `jinja` or `django` enabled, steps from a template stop use executable
template anchors, not generated Python line numbers. Each stop builds a fresh
synthetic frame and current template variables; frame/variable handles expire
on resume as usual.

- **Next** stays in the current logical invocation, skipping calls and child
  templates. **Step in** can enter a child template/block/macro or real user
  Python (subject to normal filtering), but not framework plumbing.
- **Step out** finishes that invocation and lands at the parent's next
  executable template anchor or user Python. Jinja root/block/macro frames
  survive generator yields; a yield is not a return. Django uses the rendered
  node-list body, including nested loop/block/include bodies, not its temporary
  node-observation hook.
- Forward generated events at the same anchor are coalesced; loop backedges,
  actual Django node executions, and distinct invocations remain observable.
  Literal/comment-only text need not provide an executable step location.
- Explicit breakpoints can interrupt a step. Ordinary Python stepping and
  sessions without template integration keep their existing behavior.

The shared policy is in `StepManager` / `stepping.py`; framework bindings and
frame factories supply exact anchors to both monitoring and settrace.

### With pytest directly

Once `tests/requirements.txt` is installed you can skip tox:

```bash
python -Xfrozen_modules=off -m pytest tests/debugpy/test_breakpoints.py
```

`-Xfrozen_modules=off` matters — the debugger needs to trace frozen stdlib
modules, and CI always sets it.

Config lives in [pytest.ini](../pytest.ini). Note `timeout=90` per test and that
tests marked `manual` are deselected by default.

### Unit tests vs. integration tests

There are two layers (see [CONTEXT.md §6](../CONTEXT.md)):

- **Integration harness** — `tests/debug/` + most of `tests/debugpy/`. Spins up
  real adapter + launcher + debuggee processes and speaks DAP to them. This is
  where most coverage lives. The central object is `Session` in
  [tests/debug/session.py](../tests/debug/session.py) — read its docstring; the
  `with session.launch(...)` / `session.set_breakpoints(...)` /
  `session.wait_for_stop(...)` pattern is the vocabulary of nearly every test.
- **Pure unit tests** — `tests/tests/`. Fast, no subprocesses, test extractable
  logic like frame classification and hit-condition parsing. **Prefer growing
  this layer** when you write logic that can be isolated.

### Per-version logs

When a session test fails, detailed DAP logs are written under
`tests/_logs/<version>/`. These logs (adapter ↔ server ↔ client message traces)
are usually how you diagnose a failure — learn to read them early.

---

## 4. The big picture: four processes, one session

debugpy is **multi-process**. This trips up everyone at first, so internalise
it. A full launch session has four roles:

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
```

- **Client** — the editor (VS Code). Not in this repo; it's the protocol peer.
- **adapter** — a broker process. Owns the DAP connection to the client and the
  debug `Session`, and routes messages between client, launcher and server.
  Entry point: [src/debugpy/adapter/__main__.py](../src/debugpy/adapter/__main__.py).
- **launcher** — starts and supervises the debuggee process, redirects its
  stdout/stderr, reports exit. Entry point:
  [src/debugpy/launcher/__main__.py](../src/debugpy/launcher/__main__.py).
- **server** — the actual debugger, running **inside** your program. Installs the
  tracing engine and answers server-side DAP requests. This is the new, central
  part of v2.

Two important variations:

- **Attach by PID** has *no launcher* — the process already exists, so the server
  is *injected* into it (see [ADR 0002](adr/0002-pid-injection.md)).
- **In-process mode** collapses adapter + server into one process for embedding.

The adapter's `SessionProfile` records the intended component arrangement:
debug launch requires client, launcher, and server; attach requires client and
server; noDebug launch requires client and launcher. Required roles may still be
absent during asynchronous startup. Explicit optional references describe actual
installation, while disconnected components remain available to teardown.
Profiles are internal, not a new DAP configuration field. See
[ADR 0006](adr/0006-adapter-session-profiles.md) for admission, required access,
and retry boundaries.

For the full launch and attach sequence diagrams, read
[CONTEXT.md §2](../CONTEXT.md). Do that now — it's the single most useful page
for orienting yourself.

---

## 5. Code map: where things live

Everything ships under `src/debugpy/`. The packages are **layered**, and
dependencies must point **inward** (outer may import inner, never the reverse).

| Package | What it is | Layer |
|---|---|---|
| `__init__.py`, `public_api.py` | The stable public API surface (lazy) | Contract |
| `common/` | Shared kernel: DAP messaging, json, logging, sockets, util, capabilities | **Innermost** |
| `adapter/` | The broker: clients, servers, launchers, sessions | Adapter |
| `launcher/` | Spawns & supervises the debuggee | Adapter |
| `server/` | The in-debuggee debugger (DAP handlers + domain logic) | Domain |
| `server/tracing/` | Breakpoints, stepping, exceptions, the engines | **Domain core** |
| `server/inspect/`, `eval.py`, `safe_repr.py` | Variable inspection / REPL | Domain |
| `server/frameworks/` | Django / Jinja2 template debugging | Plugin |
| `server/injection/` | Cross-platform attach-to-PID (posix/windows) | Infra |

If you're here to work on **breakpoints, stepping, or exceptions**, you'll spend
most of your time in `server/tracing/`. If you're working on **protocol routing
or session lifecycle**, that's `adapter/`.

### The layering is enforced, not just aspirational

CI runs [import-linter](https://import-linter.readthedocs.io/) (config in
[pyproject.toml](../pyproject.toml) under `[tool.importlinter]`). Three contracts
fail the build if violated:

1. `common` must not import `adapter`, `launcher`, or `server`.
2. `server` must not import `adapter`.
3. `adapter` must not import `launcher` (it *spawns* the launcher as a process —
   that's a runtime relationship, not an import).

If you find yourself wanting to cross one of these lines, that's a design smell —
the shared contract probably belongs in `common`.

---

## 6. Key seams: where to plug in (and what not to break)

These are the load-bearing extension points. Read
[CONTEXT.md §4](../CONTEXT.md) for the authoritative version; the highlights:

- **Public API facade** — [public_api.py](../src/debugpy/public_api.py). Every
  public function lazily imports `debugpy.server.api` *only when called*, so the
  heavy `server` package never loads in the adapter or the tests. **Do not add a
  module-level `import debugpy.server` to the facade.** See
  [ADR 0003](adr/0003-lazy-public-api-facade.md).
- **Tracing engine ABC** — `server/tracing/engine.py` defines `TracingEngine`,
  isolating the shared `Tracer` from the version-specific backend
  (`MonitoringEngine` on 3.12+, `SettraceEngine` on 3.10–3.11). Version-specific
  behaviour belongs here. See [ADR 0001](adr/0001-tracing-engine-split.md).
- **Frame classification** — `server/tracing/frame_classification.py` is the
  *single* owner of "is this frame stdlib / library / internal / user code?".
  Don't re-derive stdlib roots elsewhere; import from here. (Getting this wrong
  caused a real bug — see [LESSONS.md](../LESSONS.md).)
- **DAP transport** — `common/messaging.py` owns channels, requests, responses,
  events, and the messaging error hierarchy. Shared DAP capabilities live in
  `common/capabilities.py`. See [ADR 0004](adr/0004-shared-capabilities-in-common.md).
- **Framework plugins** — add template-language support under
  `server/frameworks/`.
- **Platform attach** — add OS-specific injection under `server/injection/`.

---

## 7. Where state lives

debugpy runs **one debug session per process**, so several subsystems use
process-global singletons. This is reasonable for a debugger but means the
domain core is mostly exercised through full integration sessions:

- `server/tracing` — module-global `tracer`, guarded by the `_cvar` condition.
- `adapter/servers.py` — `_connections`, `listener`, `access_token`.
- `adapter/sessions.py` — `_sessions`.

When you reason about a bug, remember these are global — concurrent or nested
sessions interact through them.

### Per-thread execution

The adapter advertises `supportsSingleThreadExecutionRequests`. Explicit
`singleThread` on `continue`, `next`, `stepIn`, and `stepOut` overrides the
session's `steppingResumesAllThreads` option. Without it, continue resumes all
threads and stepping follows the session option (default: resume all).
Breakpoints, exceptions, and legacy step completion independently follow
`stopAllThreadsOnSuspend` (default: true, or the legacy notification property
when that option is omitted). In particular,
`steppingResumesAllThreads=false` does not make step completion thread-local.
Both settings reset to their defaults when omitted in a new session.

Individual resumes are cumulative: advancing a second thread must not freeze
the first. Explicit single-thread step completion stops only its target.
Pause always requests an all-thread stop, regardless of the supplied thread ID
or `stopAllThreadsOnSuspend`, preserving upstream debugpy compatibility.
Visual Studio clients retain legacy all-thread continue behavior and do not
advertise the capability.
All-thread continue ignores stale or irrelevant thread IDs; single-thread
continue still requires a valid target.

While a process-wide stop remains, new threads also suspend. Continuing the
last suspended thread retires that stop. Stopped/continued aggregate flags
follow the suspension policy, while threads physically park at safe callbacks.
Only resumed threads lose their frame, variable, and smart-step handles.
Inspection temporarily unblocks peers through generation-checked leases;
finishing an inspection releases only its own lease, not user resume permissions.
Evaluation accepts `PYDEVD_UNBLOCK_THREADS_TIMEOUT` (disabled by default).
Variable expansion, including property getters and child `repr()` calls, uses
`PYDEVD_UNBLOCK_THREADS_ON_VARIABLES_TIMEOUT` (3 seconds by default).
The corresponding `DEBUGPY_` names take precedence if both are set.
Negative values disable unblocking, zero requests immediate unblocking, and
positive values specify a delay in seconds. Peers stopped after an inspection
starts are not released by its timeout.

### Runtime debugger properties

The resident server advertises `supportsDebuggerProperties` and accepts flat
`setDebuggerProperty` objects before or after configuration. Recognized fields
are validated together before anything changes; unknown host property names
are acknowledged and ignored. Omitted or null fields preserve their values,
and empty lists clear them.

| Property | Contract |
| --- | --- |
| `ideOS` | `WINDOWS` (also `WIN`) or `UNIX`, case-insensitive. The latest valid explicit `ideOS` or launch/attach `clientOS` wins; inference cannot overwrite it. |
| `dontTraceStartPatterns`, `dontTraceEndPatterns` | Updated only as a non-null pair of string lists. Literal prefixes/suffixes of canonical server filesystem paths, normalized using server OS case conventions, not globs. Defaults: empty. |
| `skipSuspendOnBreakpointException` | Exception-name list; matching subclasses do not suspend on condition errors. Default: `["BaseException"]`. |
| `skipPrintBreakpointException` | Independent exception-name list suppressing condition-error diagnostics. Default: `["NameError"]`. |
| `multiThreadsSingleNotification` | Boolean, default true. Snapshot notification grouping per stop generation; if `stopAllThreadsOnSuspend` is omitted, also supplies its legacy default. Explicit execution options still win. |

Exception names resolve only through builtins or already-loaded module/class
namespaces, without imports, evaluation, or attribute hooks. Condition failures
can stop at existing line, column, or function breakpoints without changing
ordinary exception filters. Logpoints never suspend on condition failures.
Formatting and output run outside `_cvar`.

Hard exclusions suppress automatic breakpoints, steps, exception stops, and
stack presentation, but preserve cooperative pause, explicit API breakpoints,
and existing suspension controls. An empty string pattern matches every
eligible filesystem path; synthetic names such as `<string>` do not match.
Both engines re-arm already-active invocations when patterns change; settrace
walks caller chains only on their owning threads on free-threaded Python.
Individual peer notifications are emitted after the peer has captured its
parked frame, preserve focus, and retain their generation's grouping mode
through later property updates and resumes. Aggregate event flags continue to
describe the coordinator's suspension policy, not notification grouping.

On Windows, Linux, and macOS, monitoring on CPython 3.14t (starting at 3.14.8)
and 3.15t can snapshot live code, including frozen objects, without walking
other threads' stacks. It arms local line and instruction events before dropping
global line coverage. Entry, resume, and throw callbacks arm code that begins
running during or after the snapshot. Global line events remain available for
pauses, stop-on-entry, frame-dependent templates, or bindings that cannot be
proved stable, such as relative paths and source maps. If native discovery is
unavailable or incomplete, monitoring keeps global line coverage.

---

## 8. The two tracing engines (burn this in)

This single fact explains a surprising share of "works on my machine" mysteries:

| Python | Engine | Mechanism | Scope |
|---|---|---|---|
| 3.12+ | `MonitoringEngine` | `sys.monitoring` (PEP 669) | **Global** — sees every thread automatically |
| 3.10–3.11 | `SettraceEngine` | `sys.settrace` | **Per-thread** — only traces threads that explicitly install the hook |

Consequences you will hit:

- A test that passes on 3.14 (Monitoring) can hang on 3.10 (Settrace) because a
  newly-spawned thread never installed the trace hook. **Always reproduce a
  failure on the same Python version as the failing CI job**, not just your
  default interpreter.
- Free-threaded builds (`3.14t`, no GIL) add another dimension: you may only
  introspect another thread's frames when that thread is **suspended**. Reading a
  running thread's live stack without the GIL is a use-after-free. Reproduce
  free-threading crashes on an actual `python3.14t` venv.

These (and many more) are documented as postmortems in
[LESSONS.md](../LESSONS.md). **Read LESSONS.md before debugging anything
tricky** — odds are good a similar trap is already written up.

---

## 9. Attach-to-PID, briefly

Attaching to an already-running process (no launcher involved) is the most
platform-specific corner of the codebase. The mechanism depends on version:

- **Python 3.14+** — uses `sys.remote_exec`
  ([PEP 768](https://peps.python.org/pep-0768/)), a safe built-in way to run a
  script in another process. Preferred where available on Linux, macOS, and
  Windows. Windows virtual-environment launcher PIDs are resolved to the actual
  interpreter child before remote execution.
- **Python 3.10–3.13** — native code injection via gdb (Linux), lldb (macOS), or
  a DLL + `CreateRemoteThread` (Windows).

Native injection remains the fallback when the remote-execution API is missing
or scheduling raises. Set `DEBUGPY_USE_INJECTION=1` to force that backend without
attempting remote execution. Adapter and foreground CLI requests use the same
request-scoped owner in `common/pid_attach_session.py`. The pure PID attach policy
lives in `common/pid_attach.py`. Both candidate payloads load the stdlib-only
`common/_pid_attach_gate.py` by path and claim before any debugger/native-bootstrap
import. Withdrawal of remote generation 0 and selection of native generation 1
are one locked transition. A consumed grant is never released, including when its
reply, exception report, or completion receipt is lost.

One existing process-spawn timeout covers scheduling, elevation, recovery, and
confirmation. The remote window is `min(5, timeout / 3)`; there is at most one
native dispatch and no ordinary CLI recursion. Zero keeps gated, indefinite
handshake waiting but disables recovery. Fixed helpers retain the original process
identity and verify it at the actual native boundary before memory/DLL or inferior
code execution. Unsupported identity/control access fails explicitly.

The existing server startup owner separately reserves process-local initialization
before configuration, protecting application/API startup and existing debuggers.
The authenticated broker registers the connection and returns a private versioned
receipt through its server channel; the target relays that receipt to the local
request owner. This works even when a CLI's broker is remote. CLI `--listen --pid`
waits for that receipt, not for an editor. The Session rechecks the exact request
before changing channel handlers, while normal surviving-Connection reattachment
does not reuse injection admission.

Cancellation closes admission before helper cleanup. Admitted work can remain in
flight or partially initialized; never turn that uncertainty into another backend
or a debugger reset. Keep all control work off tracing callbacks. Focused race
proofs live in `server/test_pid_attach_recovery.py`, with real adapter/CLI
breakpoint, inspect, step, and disconnect scenarios in `test_remote_exec_attach.py`.

Remote execution also requires a compatible caller/target version and build.
See the README's "Troubleshooting Interpreter Compatibility" section for
requirements, unknown target metadata, and combined fallback diagnostics.

Native binaries are built from C under `server/injection/` and **prebuilt copies
are checked in** under `server/injection/binaries/`, so you don't need a C
toolchain for normal work. See [ADR 0002](adr/0002-pid-injection.md) and the
README's "Attach-to-PID Mechanisms" section for detail.

---

## 10. Day-to-day workflow

### Linting & formatting

CI's `Lint` job runs **Ruff**:

```bash
ruff check .          # lint
ruff format .         # format (line length 88, Black-compatible)
```

Config is in [pyproject.toml](../pyproject.toml) (`[tool.ruff]`).

See [CONTRIBUTING.md](../CONTRIBUTING.md) for development setup, quality checks,
test commands, and using a local debugger checkout in VS Code.

### CI overview

- [.github/workflows/ci.yml](../.github/workflows/ci.yml) — the smoke suite run
  on every push/PR: lint + tests on Ubuntu/Windows/macOS for Python 3.10 and
  3.15,
  split into test **groups** (`core`, `unit`, `exceptions`, `integration`,
  `attach`).
- `full-tests*.yml` — the broader cross-version/cross-platform matrix.
- `attach_to_process.yml` — rebuilds the native injection binaries.

The full-tests workflows list test files explicitly. When adding a test file,
remember to add it to the appropriate group in each applicable workflow; see
[CONTRIBUTING.md](../CONTRIBUTING.md) for the guidance.

Before pushing: run `ruff check .` and at least one tox version locally. For
changes touching tracing/stepping/exceptions, run the relevant test group on both
a 3.10 (settrace) and a 3.12+ (monitoring) interpreter.

---

## 11. A first contribution path

A good way to learn the codebase hands-on:

1. **Read** [CONTEXT.md](../CONTEXT.md) end to end, then skim the ADRs in
   [docs/adr/](adr/).
2. **Run** the `core` test group on your interpreter and watch it pass:
   `tox -e py312 --develop -- tests/debugpy/test_breakpoints.py`.
3. **Trace one request by hand.** Pick a simple DAP request (e.g.
   `setBreakpoints`). Find where the adapter receives it, where it's forwarded to
   the server, and where the server handles it. Follow it through the logs in
   `tests/_logs/`.
4. **Make a tiny change** — e.g. add a focused unit test in `tests/tests/` for a
   pure function (hit-condition parsing, frame classification). This teaches the
   unit-test layer without the multi-process complexity.
5. **Then** take on an open issue from the project's GitHub issue tracker.

---

## 12. Where to look when you're stuck

| You need… | Go to |
|---|---|
| The mental model / process topology | [CONTEXT.md](../CONTEXT.md) |
| Why a design is the way it is | [docs/adr/](adr/) |
| A bug that "only happens in CI / on 3.10 / free-threaded" | [LESSONS.md](../LESSONS.md) |
| What features exist & CLI/API usage | [README.md](../README.md) |
| How a test drives a session | [tests/debug/session.py](../tests/debug/session.py) |
| Lint/format/test config | [pyproject.toml](../pyproject.toml), [pytest.ini](../pytest.ini), [tox.ini](../tox.ini) |
| The contributor/CLA process | [CONTRIBUTING.md](../CONTRIBUTING.md) |

Welcome aboard. The fastest way to learn this codebase is to run a test, break
it on purpose, and read the logs.
