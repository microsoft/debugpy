# 0001 — Split the tracing backend behind a `TracingEngine` ABC

- **Status:** Accepted
- **Deciders:** debugpy v2 team
- **Related:** `server/tracing/engine.py`, `monitoring_engine.py`, `settrace_engine.py`, `tracer.py`

## Context

Python versions expose different mechanisms for intercepting execution:

- **3.12 and later** provide `sys.monitoring` (PEP 669): low-overhead,
  event-scoped, per-code-object tracing with a `DISABLE` sentinel to
  permanently suppress events at a location.
- **Earlier supported versions** use `sys.settrace`: a single global trace
  function invoked per line/call/return, with per-frame opt-in via the trace
  function's return.

These two models have different performance characteristics, different event
vocabularies, and different rules for enabling line-level events. Scattering
`if sys.version_info` branches through the breakpoint, stepping, and exception
logic would make the most defect-prone code (see [LESSONS.md](../../LESSONS.md))
unreadable and unmaintainable.

## Decision

Define a single abstraction, `TracingEngine` (an ABC in
`server/tracing/engine.py`), that captures everything version-specific:
installing/removing callbacks, notifying the runtime of breakpoint changes,
selectively enabling line tracing for code objects, and providing the
"disable further events" sentinel value.

Provide two implementations:

- `MonitoringEngine` — `sys.monitoring`, used on Python 3.12 and later.
- `SettraceEngine` — `sys.settrace`, used on earlier supported Python versions.

All **shared** debugger logic — thread suspension, breakpoint checking, step
management, DAP events — lives in the `Tracer`, which talks only to the engine
interface. The engine knows nothing about DAP; the tracer knows nothing about
`sys.monitoring` vs `sys.settrace`.

Debugger entry points outside runtime tracing callbacks, such as
`sys.excepthook` and `threading.excepthook`, suspend current-thread tracing through
the engine while processing a debugger-owned stop. They restore the saved state
in `finally` before chaining user hooks. Otherwise, a tracing callback can
suspend the stop-producing thread before it publishes its DAP event.

## Consequences

- ✅ Version variance is localized to two well-named files plus a small
  `pycompat` surface; the tracer is version-agnostic.
- ✅ New runtimes (e.g. free-threaded builds) are absorbed by adding/adjusting an
  engine, not by touching debugger logic.
- ✅ The seam is the natural place to add unit tests with synthetic engines.
- ⚠️ The engine interface must stay minimal and honest: no-op methods on
  `SettraceEngine` (e.g. `enable_code_tracing`) document where the two models
  genuinely differ. Adding a method means asking "what does this mean for both?"
- ⚠️ A few cross-cutting helpers (frame classification) are consumed by both
  engines; those belong in their own module (`frame_classification.py`), not in
  either engine, to avoid one engine depending on the other's internals.
