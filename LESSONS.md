# Lessons Learned

Reviewed against `4a26b14` (2026-11-10). Older entries retain the original
incident's context; they are not blanket statements about current support.
[README.md](README.md) describes supported behavior,
[CONTEXT.md](CONTEXT.md) maps the architecture, and the linked source and
regressions below are the evidence for these field notes.

The historical "Upstream parity" and `gh-...` entries refer to reports in
[microsoft/debugpy](https://github.com/microsoft/debugpy), not debugpy2 issue
numbers. Old task/tracker labels are retained as incident identifiers.

When recording a lesson, state the affected Python version, platform, tracing
backend, and install layout where relevant. Link the implementation and a
regression that distinguishes the failure from its fix. Correct superseded
advice in place rather than appending a contradictory recommendation, and label
local observations or unverified hypotheses as such.

## Thread callbacks can reenter locks before a hidden thread reaches `run()` (2026-11-10)

- Registration must not probe other threads' liveness. `Thread.is_alive()` can
  acquire a shutdown lock already held by code interrupted by monitoring; moving
  that probe outside `_cvar` is not sufficient if it still runs in the callback.
- Prune from a tracing-suppressed debugger context: snapshot under `_cvar`,
  inspect liveness outside it, then revalidate both the DAP-thread object and its
  Python-thread object before removal. Reused thread identifiers do not identify
  the same incarnation. Publish exit on the original channel, after any pending
  start event, outside `_cvar`.
- Keep logging, channel I/O, `threading.enumerate()`, and thread startup outside
  `_cvar`. The logger and threading registry have their own locks. A hidden
  housekeeper must suppress tracing in `_bootstrap`, not merely `run()`: its
  earlier stdlib startup can otherwise suspend while holding the registry lock.
- Evidence: [thread registration/pruning](src/debugpy/server/tracing/frames.py),
  [tracer housekeeping and pause](src/debugpy/server/tracing/tracer.py),
  [registry regressions](tests/tests/test_thread_registry.py), and
  [pause/bootstrap regressions](tests/tests/test_tracer_pause.py).

## Legacy CPython must arm already-running worker thread states (2026-12-17)

- On CPython 3.10–3.11, `threading.settrace()` only affects future threads.
  Setting `frame.f_trace` on an existing worker is insufficient: its interpreter
  dispatch must also be armed. The legacy helper installs the standard trace
  trampoline on existing non-hidden worker states. Take the frame snapshot
  inside the same scheduling guard as the thread-state walk: a worker can change
  its top frame before the guard takes effect. The main thread retains its
  pending-call path. Python 3.12+ uses `settrace_all_threads` when settrace is
  forced, and `sys.monitoring` remains unchanged.
- Observed on Windows 11 x64: before the fix, workers started before
  `debugpy.listen()` ran their breakpoint lines without stopping on 3.10 and
  3.11; workers started after listen stopped normally. The DAP regression checks
  both groups, and the unit test also verifies hidden workers stay untraced.
- Evidence: [legacy thread tracing](src/debugpy/server/tracing/settrace_engine.py),
  [helper regression](tests/tests/test_settrace_engine.py), and
  [attach regression](tests/debugpy/test_attach_startup.py).

## Attach readiness includes startup publication and tracing the waiting caller (2026-11-10)

- A connected socket or `initialize` response is not a configured session.
  Publish the configuration response and `process` event before releasing
  `wait_for_client()`. Readiness checks use the same channel lock; failed startup
  publication must not signal readiness. Disconnect clears current readiness.
- Readiness publication locks `channel._lock` before `_readiness_condition` and
  `_subprocess_startup_done._cond`. User-thread readiness helpers
  (`wait_for_client()`, `cancel_wait_for_client()`,
  `wait_for_subprocess_startup()`, and `is_client_connected()`) must suspend
  current-thread tracing directly via `suspend_current_thread_tracing()` /
  `resume_current_thread_tracing()` before acquiring those locks so stdlib
  `threading.py` frames cannot re-enter tracing callbacks, announce threads on
  `adapter.channel`, and trigger an ABBA deadlock (especially under free-threaded
  `sys.settrace` or globally armed `sys.monitoring` `LINE` events).
- Automatic subprocess startup needs a separate, connection-owned latch for the
  first completed configuration. A broker can configure a child and immediately
  disconnect it before an IDE attaches; waiting on current readiness would hang.
- After configuration, arm breakpoint-bearing callers on the waiting thread
  itself. A cross-thread snapshot can end at a returned generator and miss the
  still-running module beneath it. Monitoring needs local events for existing
  code; settrace also needs its per-thread hook. Keep the breakpoint filter rather
  than enabling every caller indiscriminately.
- Evidence: [API waits](src/debugpy/server/api.py),
  [startup/reset](src/debugpy/server/adapters/_core.py),
  [readiness regressions](tests/debugpy/test_api.py),
  [readiness tracing-suspension regressions](tests/tests/test_tracing_callbacks.py),
  and [real generator-return attach regression](tests/debugpy/test_attach_startup.py)
  (`test_existing_module_after_generator_return`).

## PID injection success, configuration, and debuggee release are different milestones (2026-11-10)

- Prefer available `sys.remote_exec` on **all platforms, including Windows**,
  unless `DEBUGPY_USE_INJECTION=1` forces the native path. Native injection is
  still the fallback for unavailable or failed remote execution. Resolve a
  Windows venv launcher to the interpreter PID before either backend and use that
  effective PID when matching the server connection.
- Windows native bootstrap runs Python on the DLL worker with its own Python
  thread state; do not make an import-owning main thread wait for bootstrap work
  that needs the same import lock. If the worker imports `threading` first, repair
  main-thread registration so the injector is not mistaken for the main thread.
- A completion event alone does not prove execution succeeded. Check the shared
  execution result, preserve the original exception, and wait for the DLL worker
  to exit before releasing its resources. A timeout is a failure, not success.
- Test handshakes must cover configuration *and* safe release before exit.
  For harness-spawned targets, current `wait=True` uses ready/release files so
  final release does not itself need an `evaluate` response from an exiting
  debuggee. Keep result acknowledgements where a test must inspect results before
  exit. Neither the native loader-lock delay nor an arbitrary sleep replaces
  these handshakes.
- Evidence: [adapter selection and effective PID](src/debugpy/adapter/servers.py),
  [native completion ownership](src/debugpy/server/injection/windows/__init__.py),
  [main-thread repair](src/debugpy/server/attach_pid_injected.py),
  [backend selection tests](tests/tests/test_attach_pid_path_selection.py),
  [runner handshake regressions](tests/tests/test_attach_pid_runner.py), and
  [native bootstrap/result tests](tests/tests/test_windows_injection.py).

## Bootstrap failure feedback must be framed, not delimited by EOF (2026-11-10)

- Scheduling remote execution successfully does not prove the target imported
  debugpy or connected. Report a target bootstrap exception over an independent,
  attempt-authenticated channel even when target stderr is unusable.
- A complete message must be actionable while the sender is still open. Use the
  four-byte length prefix, a bounded payload, and one deadline for the entire
  transfer; a fresh timeout per fragment permits an indefinitely slow sender.
  Invalid or incomplete input must not consume the real attempt's failure report.
- Redact both the adapter access token and feedback token, including in bounded
  large tracebacks. Cleanup must retire the listener/accepted socket without
  joining a reporting worker while holding the session lock.
- Evidence: [failure receiver/reporter](src/debugpy/adapter/_bootstrap.py) and
  [framing, deadline, cleanup, and redaction regressions](tests/tests/test_attach_pid_bootstrap.py),
  especially `test_complete_bootstrap_failure_does_not_wait_for_eof`.

## Stdio teardown is a half-close, drain, cancellation, and ownership problem (2026-11-10)

- Closing a pipe from another thread does not reliably cancel a blocked read.
  A POSIX read can outlive the close and retry against a reused descriptor;
  Windows reads need their own cancellation-aware path. Distinguish "temporarily
  empty" from EOF and preserve already-buffered packet bytes.
- Mark the channel closed before slow transport cleanup, but do not hold its
  state lock during that cleanup. EOF still requires draining already-queued
  handlers before detaching the session or publishing terminal notifications.
  Use bounded waits, without joining the handler from itself or holding the
  session lock across a drain.
- In the harness, a disconnect response callback records the response; it does
  not tear down the reader on the parser thread. Half-close the client's writer,
  retain the channel until its threads are joined, and keep process identity
  until the owned adapter is reaped. Forced recovery must be reported.
- The watchdog similarly latches its first failure and retires the failed IPC
  stream instead of reusing it. Timeout/completion ownership is synchronized;
  an independent guardian and identity-aware ledger retain orphan cleanup.
- Evidence: [transport](src/debugpy/common/messaging.py),
  [session teardown](tests/debug/session.py),
  [real-pipe regressions](tests/debugpy/common/test_messaging.py),
  [stdio lifecycle regressions](tests/tests/test_stdio_teardown.py), and
  [watchdog ownership regressions](tests/tests/test_watchdog.py).

## Asynchronous responses can arrive before the initiating handler returns (2026-11-10)

- Register an outgoing request and any `on_before_send` ownership state under the
  channel lock **before** publishing its bytes. Otherwise an immediate response
  can outrun bookkeeping.
- A handler returning `NO_RESPONSE` may already have completed asynchronously.
  Preserve exactly-once response checks, but do not treat early completion as a
  duplicate merely because it preceded the handler's return. Avoid blocking
  reverse requests on accept/handler threads needed to finish the handshake.
- Evidence: [request/response lifecycle](src/debugpy/common/messaging.py) and
  [messaging regressions](tests/debugpy/common/test_messaging.py)
  (`test_async_request_response` covers both completion orderings).

## Fork cleanup must replace inherited synchronization before reconnecting (2026-11-10)

- Clearing thread/step dictionaries is necessary but insufficient: a child also
  inherits locks owned by vanished threads. Quiesce logging before fork, suppress
  inherited tracing through cleanup, and reset synchronization before releasing
  inherited objects whose finalizers can run Python.
- Keep backend-specific callback disabling behind the tracing-engine seam.
  Restore the parent's prior tracing/logging state when fork fails.
- A forkserver worker must reconnect **after** the forkserver's selector cleanup;
  otherwise cleanup can close a descriptor already reused by the new debugger
  connection. Defer only that forkserver boundary, not ordinary user forks or
  descendants of workers.
- Forked `multiprocessing.Pool` workers (`multiprocessing.pool.worker` launched
  from `multiprocessing.popen_fork.Popen._launch`, default on POSIX Python
  3.10–3.13 and explicit `get_context("fork")` on 3.14+, both `sys.monitoring`
  and `sys.settrace`) must reset inherited debugger state locally after fork,
  keep current-thread tracing suspended, and defer connecting to the debug
  adapter until `inqueue.get()` returns a non-`None` task (or before
  `initializer` when configured). Idle workers receiving `None` or `EOFError`
  exit without connecting. In addition, wrap `outqueue.put` to suspend
  current-thread tracing before writing results back to the parent and resume
  tracing only when `inqueue.get()` returns the next non-`None` task (and
  suspend again after `initializer` returns). CPython's
  `Pool._terminate_pool()` acquires `inqueue._rlock` permanently in
  `_help_stuff_finish()` and relies on `SIGTERM` to kill workers not already
  waiting on that lock; under a non-exiting `SIGTERM` handler (such as
  Streamlit/uvicorn), either connecting idle workers before `inqueue.get()` or
  leaving tracing callbacks active across `outqueue.put()` -> `inqueue.get()`
  lets the parent acquire `inqueue._rlock` first and permanently deadlock
  workers. Even with worker-side deferral and tracing suspension, CPU
  contention (such as `pytest -n auto` on 4-vCPU runners or the debugger's
  post-`configurationDone` / `process` event burst overlapping a fast task's
  `outqueue.put()`) can still delay the last active worker past
  `_help_stuff_finish()`. On POSIX, lazily patch `Pool._terminate_pool` (once
  the first Pool worker starts, skipping `ThreadPool`/custom
  `_help_stuff_finish` subclasses) so that after `worker_handler` and
  `task_handler` have exited and `p.terminate()` has delivered `SIGTERM`, any
  worker still alive after a brief `p.join(timeout)` grace period causes
  `inqueue._reader` to be drained of raw pending items, `inqueue._rlock` to be
  released, and `None` sentinels to be enqueued for alive workers so stranded
  workers exit cleanly without executing cancelled tasks. Note that
  `Pool(..., initializer=fn)` still connects before `initializer` (to preserve
  initializer breakpoints).
- Evidence: [fork/bootstrap ordering](src/debugpy/server/subprocess.py),
  [lock, nested-fork, pool-worker, and descriptor-reuse regressions](tests/tests/test_fork_reset.py),
  and [fork Pool + SIGTERM DAP regression](tests/debugpy/test_multiproc.py)
  (`test_multiprocessing_fork_pool_with_non_exiting_sigterm`).

## Preserve startup defaults without confusing them with session-owned state (2026-11-10)

- `redirectOutput`, `rules`, and `maxExceptionStackFrames` startup defaults apply
  to each launch/attach unless that session overrides them. Honor explicit
  `False`, `[]`, and `0`; do not use truthiness to decide whether an override
  exists. Reset active redirection/filtering/limits on disconnect without
  overwriting these startup defaults.
- Respect launcher-owned output (`isOutputRedirected`) to avoid duplicate events.
  Track whether redirection is active separately from saved streams: an original
  stdout/stderr of `None` is valid and must be restored.
- Forward startup configuration through both PID bootstrap paths. Reject
  unsupported GUI integration explicitly rather than accepting a no-op setting.
- Evidence: [configuration application/reset](src/debugpy/server/adapters/_core.py),
  [configuration validation](src/debugpy/server/api.py), and
  [startup-default/reattach regressions](tests/debugpy/test_api.py)
  (`test_startup_options_activate_and_reset_per_session`).

## Exception configuration verification must describe what actually takes effect (2026-11-10)

- `setExceptionBreakpoints` returns one result per input entry, preserving order
  and duplicates across `filters`, `filterOptions`, then `exceptionOptions`.
  Nonempty `exceptionOptions` override filters; report ignored filters and
  unsupported paths/options as unverified, not successful no-ops.
- Only `raised` implements `filterOptions` conditions. An omitted or empty
  condition selects unconditional `raised`; a syntax error leaves that entry
  unverified without enabling a stop. Invalid typed entries remain request
  errors. Keep name-based matching behavior separate from verification metadata.
- `breakOnSystemExit` selects the original `SystemExit.code`, not the OS-normalized
  exit status. `None` and `0` are distinct selections, and a selection does not
  enable exception stopping by itself. Retire the selection on session reset;
  main-thread uncaught `SystemExit` still requires monitoring.
- Evidence: [exception request handling](src/debugpy/server/adapters/_breakpoints.py),
  [exit selection](src/debugpy/server/tracing/exception_handler.py),
  [verification/precedence regressions](tests/tests/test_exception_breakpoints.py),
  and [session-local selection regression](tests/debugpy/test_api.py)
  (`test_system_exit_selection_is_session_local`).

## Source identity, client spelling, and generated-source coordinates are distinct (2026-11-10)

- Client paths are lexical and use the client's conventions, not the debuggee's
  filesystem resolver. Relative remote roots resolve against the server cwd;
  relative client roots do not. Preserve first-match mapping order and do not
  let a Windows client path borrow the server's drive or cwd.
- `resolveSymlinks=False` changes presentation, not canonical source equality,
  breakpoint matching, or file reads. The first accepted client alias wins;
  aliases and source references belong to the session and retire on reattach.
- `setSourceMap` adds explicit, session-local editor/runtime **line** mappings.
  Validate a complete replacement atomically before retiring old destinations.
  Rebind from original requested editor locations while retaining breakpoint
  identity, predicates, and hit counts. Do not present generated columns as
  editor columns; see the [source-map contract](docs/source-mapping.md).
- Evidence: [path mapper](src/debugpy/server/path_mapping.py),
  [presentation policy](src/debugpy/server/source_paths.py),
  [generated-source mappings](src/debugpy/server/source_mapping.py), and
  [path](tests/tests/test_path_mapping.py),
  [alias](tests/tests/test_source_paths.py), and
  [atomic mapping/rebinding regressions](tests/tests/test_source_mapping.py).

## Fine-grained execution must remain opt-in and use the correct position units (2026-11-10)

- DAP columns are one-based UTF-16; CPython positions are UTF-8 byte offsets.
  Convert using the matching source text, not character counts. Exception
  locations use `tb_lasti`, not a frame's later live instruction. Source lookup
  must not invoke a loader callback that needs a suspended thread's lock.
- Column breakpoints require detailed positions (Python 3.11+); unsupported
  metadata or template columns remain unverified, not silent line breakpoints.
  Duplicated bytecode ranges, such as copies of a `finally` body, need a binding
  at each executable copy, not just the first offset in the code object.
- Default `line` and explicit `statement` stepping remain line-equivalent.
  `instruction` means Python bytecode, not native machine code, and can stop
  again on the same line. Enable instruction/opcode events only where needed
  and remove them when the column breakpoint or step no longer requires them.
- Evidence: [position conversion and column sites](src/debugpy/server/tracing/source_positions.py),
  [step policy](src/debugpy/server/tracing/stepping.py),
  [position regressions](tests/tests/test_source_positions.py),
  [local-event and duplicate-site regressions](tests/tests/test_fine_grained_execution.py),
  and [DAP granularity regressions](tests/debugpy/test_fine_grained_execution.py).

## Template stepping follows logical invocations, not generated Python returns (2026-11-10)

- Jinja root/block/macro frames can leave the stack on a yield without returning.
  Django's temporary node-observation hook is not the rendered body invocation.
  Track exact invocation identity and executable anchors rather than filename,
  code object, or raw return events alone.
- Coalesce forward generated events at the same anchor, but preserve loop
  backedges, distinct Django node occurrences, and repeated include invocations.
  Build fresh synthetic frames/variables at each stop and expire their handles
  on resume. Explicit breakpoints can interrupt a step.
- Delayed template-load validation must also carry its compilation/session
  generation: removed breakpoints and old callbacks cannot validate replacements
  or a new session. Keep notification I/O outside `_cvar`.
- Evidence: [logical step policy](src/debugpy/server/tracing/stepping.py),
  [template-step regressions](tests/tests/test_template_stepping.py),
  [real framework sessions](tests/debugpy/test_template_step.py), and
  [validation generation/ordering regressions](tests/tests/test_breakpoint_validation.py).

## Public variable providers are user code, not trusted registry operations (2026-11-10)

- Keep public formatting/inspection imports lazy so adapter/launcher imports do
  not load the server. Snapshot registrations under the registry lock, then run
  selectors/providers outside it. Guard reentrancy; log provider failures and
  fall back to ordinary inspection.
- Exact types take precedence over opted-in base classes, then predicates.
  Predicate results are per value, not cacheable by type. Replacement handles
  must not unregister a newer registration for the same selector.
- Custom children are snapshots with synthetic, read-only identities, not real
  attribute expressions. Do not fabricate `evaluateName`, even for descendants;
  reject assignment before evaluating its right-hand side. Local/global scopes
  keep their ordinary inspection and assignment behavior.
- Evidence: [registry](src/debugpy/server/inspect/registry.py),
  [variable containers](src/debugpy/server/eval.py), and
  [provider/laziness/assignment regressions](tests/debugpy/server/inspect/test_plugins.py).

## CLI defaults must preserve interpreter policy and process-status ownership (2026-11-10)

- `DEBUGPY_EXTRA_ARGV` supplies defaults; explicit CLI switches take precedence.
  Its tokenization is whitespace splitting, not shell quoting. Preserve target
  arguments and redact access tokens from diagnostics for both input sources.
- Automatic script/cwd insertion must honor the effective `sys.flags.isolated`
  and `safe_path` settings, not merely the presence of `PYTHONSAFEPATH`. Apply
  this before module lookup so a cwd shadow package is never imported first;
  retain explicit user import paths and directory/archive execution.
- CLI socket attach owns the Python entry point and can report known exit status
  during shutdown. API/PID/subprocess attach does not own it; never fabricate a
  successful exit code or report the injector's status as the debuggee's.
  `os._exit()`, external kills, and platform-dependent exit cases remain limits.
- Evidence: [CLI parsing, target execution, and exit reporting](src/debugpy/server/cli.py)
  and [CLI regressions](tests/debugpy/server/test_cli.py), especially
  `test_command_line_overrides_environment_before_module_target`,
  `test_cli_import_path_policy`, and `test_cli_pid_does_not_report_injector_exit`.

## Walking another thread's *live* stack is a use-after-free without the GIL (2026-06-16)

- The `py3.14t` free-threaded `core` CI job died with **exit code 1 and no pytest summary** on `test_step_multi_threads[program-launch-resume_one]`. This points to abrupt process termination, not a normal assertion report; it does not alone prove a native crash. Inspect debuggee/adapter logs and native crash evidence: fatal DAP-handler errors can also call `os._exit(1)`.
- Root cause: with `steppingResumesAllThreads=False`, the test asks for the `stackTrace` of `thread1` while `thread1` is still **running**. `frames.Thread.get_stack_trace()` falls back to `sys._current_frames()` and walks that thread's live `f_back` chain. Under the GIL this is safe (the walker holds the GIL, so the target thread cannot run meanwhile); on a free-threaded build it races the target's own frame push/pop/free → use-after-free → segfault.
- Reproduced locally on `python3.14t` (`brew install python-freethreading`, `Py_GIL_DISABLED=1`, `sys._is_gil_enabled()==False`): reverting the fix crashes the debuggee with exit 1; with the fix `test_threads.py` = 5 passed, 1 skipped. **Always reproduce free-threading crashes on an actual `python3.14t` venv** — a GIL-enabled 3.14 will never show it.
- Two-part fix: (1) **product safety guard** in `get_stack_trace()` — when `sys._is_gil_enabled()` is False, refuse to snapshot a non-suspended thread (raise the existing "Thread is not suspended") instead of crashing the whole debuggee; (2) **test** — skip the `resume_one` scenario on free-threaded builds, gated on `sysconfig.get_config_var("Py_GIL_DISABLED")`.
- General rule for no-GIL: only ever introspect a thread's frames when that thread is **suspended** (parked in `_suspend_this_thread`). Reading `sys._current_frames()[other_ident]` and walking it is only sound under the GIL.

## Line-granularity `stepOut` lands after the call in this straight-line case (2026-06-16)

- The next iteration of [`test_attach_pid_remote_exec_stepping`](tests/debugpy/test_remote_exec_attach.py) failed at the `stepOut` assertion: after `stepIn` into `helper` then `stepOut`, the test expected to land back on the `@call` line, but the engine stopped on the *following* line (`@after`).
- This was **correct line-stepping behavior**, not a regression. In the straight-line `sys.monitoring` 3.14 probe, the next caller `LINE` event was the following source line. Do not generalize that observation to every control flow or granularity: instruction-granularity `stepOut` can now stop on the caller's next bytecode instruction on the **same** call line. [The granularity regression](tests/debugpy/test_fine_grained_execution.py) (`test_step_out_granularity`) distinguishes these cases.
- It was a **test-expectation bug**: fixed by expecting `@after` for line-granularity `stepOut` and adding a `@print` marker so the subsequent `next` has a coherent target. Do not invent an extra LINE stop just to satisfy that assertion; instruction granularity has a separate contract.
- When in doubt about LINE/RETURN ordering, write a tiny `sys.monitoring` probe (register `LINE`/`PY_RETURN`/`PY_START` callbacks, run the snippet, print the event log) to get ground truth instead of guessing.

## DAP step requests (`stepIn`/`stepOut`/`next`) require `threadId` — omitting it makes the server `int(())`-crash (2026-06-16)

- After fixing the attach race in `test_attach_pid_remote_exec_stepping`, the next CI run got *past* attach and the first breakpoint stop, then failed on `session.request("stepIn", freeze=False)` with `InvalidMessageError: Invalid message: "threadId" int() argument must be a string, a bytes-like object or a real number, not 'tuple'`. The server's `stepIn_request`/`stepOut_request`/`next_request` (`adapters/_execution.py`) call `request("threadId", int)`, which is a **required** field; when absent, the message accessor returns the `()` missing-sentinel and `int(())` raises. Current stepping resolves that ID to the stepping thread; do not confuse it with the all-thread pause/continue policy.
- This was a **test bug**, not a server bug: every other stepping test (`test_justmycode.py`, `test_threads.py`, `test_evaluate.py`, `test_stop_on_entry.py`) passes `{"threadId": stop.thread_id}`; only this newer test omitted it. Fix: capture each stop (`stop = session.wait_for_stop(...)`) and thread it through (`session.request("stepIn", {"threadId": stop.thread_id}, freeze=False)`), chaining the captured `stop` from one step to the next.
- Iteration tell: a single CI failure often masks the *next* latent bug in the same test. The attach-race fix let the test reach code that had never run before (the step requests), exposing a second, unrelated defect. Re-read each new failure from scratch rather than assuming the prior fix regressed.
- Current evidence: [stepping handlers](src/debugpy/server/adapters/_execution.py) and [the remote-exec stepping test](tests/debugpy/test_remote_exec_attach.py).

## A linear (single-pass) attach-by-PID test needs `wait=True`, not a fixed sleep — remote_exec attach is too slow on CI (2026-06-16)

- `test_remote_exec_attach.py::test_attach_pid_remote_exec_stepping[program]` failed on the 3.14 `attach` job with `MessageHandlingError: Timed out waiting for debug server to connect.` — raised right at `with session.attach_pid(..., wait=False):`, before any stepping. The debuggee's captured stdout showed `z = 21`, i.e. it had **run to completion and exited**. The `attach` request times out in the adapter (`clients.py` `servers.wait_for_connection(timeout=PROCESS_SPAWN_TIMEOUT)`) when the injected debug server never connects.
- Root cause: this was the only attach-by-PID test with a **linear, single-pass** debuggee — its `@call` breakpoint line executes exactly once, gated only by a fixed `time.sleep(0.5)  # Give time for attach`. The `sys.remote_exec` attach pipeline (adapter spawn → `servers.inject` → `sys.remote_exec(pid, script)` → target runs the script at its *next eval-breaker* → first-time `import debugpy` → `debugpy.connect` back to the adapter) does not reliably finish inside 0.5 s on a slow/loaded CI runner. Worse, `time.sleep()` blocks in C and does **not** process the scheduled remote-exec script until it returns, so almost no margin is left before the process exits. The other attach-pid tests pass only because their breakpoint sits **inside a long loop** (`for i in range(50/100/500): … time.sleep()`), so attach latency is irrelevant — a later iteration always re-hits the breakpoint.
- Fix: use the purpose-built `wait=True` handshake (the default of [the PID runner](tests/debug/runners.py)). For harness-spawned targets it now waits for a ready file published from `debuggee.setup()` before injection, then creates a release file after configuration and breakpoint installation. The debuggee's short polling sleeps yield to remote execution without allowing the linear target to finish early. Setup is passed through `DEBUGPY_TEST_DEBUGGEE_SETUP`, not prepended to the source, so breakpoint markers are unaffected.
- The original release used frameId-less `evaluate` to set `scratchpad["_attach_pid"]`. That works while the target is running, but a short-lived target can exit before the response is sent. The current file release removes that DAP-response dependency for harness-spawned targets; the evaluate fallback remains for the existing-process path. See [runner regressions](tests/tests/test_attach_pid_runner.py).
- Rule: for attach-by-PID, only use `wait=False` when the debuggee runs a long loop with the breakpoint inside it; any **linear** flow that must hit a breakpoint exactly once needs `wait=True`. A fixed `time.sleep` is never a safe substitute for the attach handshake on CI.

## `Path(__file__).parents[N]` for "debugpy root" must be the package dir, not its parent — site-packages trap (2026-06-16)

- `test_django_template_exception_no_multiproc[launch]` hung 60s (per-test `pytest.mark.timeout(60)`, not the 300s default) on the Linux 3.9 `integration` job: Django raised `TemplateSyntaxError`, the debuggee printed the full traceback and returned HTTP 500, but **no `stopped`/`exception` event was ever emitted** — the test blocked forever at `wait_for_stop("exception")`. Root cause: the debugpy-internal-code check computed `debugpy_root = Path(__file__).resolve().parents[3]`, which is the directory *containing* the `debugpy` package. On a normal (non-editable) install that directory **is** `site-packages`, so `_is_internal_code()` classified **every** third-party package (Django, Flask, …) as debugpy-internal, and `_should_skip_exception_in_internal_code()` silently dropped the exception. Fix: use `parents[2]` (the `debugpy` package directory itself) in all three sites that share this idiom — `exception_handler.py`, `tracer.py`, `frame_classification.py` (`DEBUGPY_ROOT`).
- **Why it passed locally and only failed in CI**: locally debugpy is an *editable* install whose `__file__` is `…/src/debugpy/…`, so `parents[3]` = `src/` — a directory that contains *only* debugpy, making the off-by-one harmless. CI installs the built wheel into `site-packages`, where the parent dir is shared with all other packages. Reproduce install-layout bugs with a **non-editable** install (`pip install .` into a fresh venv), not the editable `src` checkout. Proof: in the non-editable venv, `Path(eh.__file__).parents[3]` → Django `is_relative_to` = `True` (bug), `parents[2]` → `False` (fix).
- **Why Flask's identical-looking test passed while Django hung**: both raise `TemplateSyntaxError` from site-packages, but Jinja2 *rewrites the traceback* so the innermost frame's `co_filename` is the template file (`bad.html`, not site-packages) — so it dodged the misclassification. Django leaves the raise point in `django/template/base.py` (site-packages) → misclassified. When two parallel framework tests diverge, compare how each framework presents the exception's innermost frame, not just the break-mode plumbing.
- Diagnostic tell: the pytest-timeout thread dump showed the test thread parked in `timeline.wait_for_next` → `waiter.acquire()` while the debuggee log showed the exception fully propagating (500 response) with no `"event":"stopped"`. "Exception visibly raised in debuggee + no stopped event + can't repro on editable install" ⇒ suspect frame/origin **classification** (internal-vs-user), and check it under a real installed layout.

## A second `wait_for_stop()` with no intervening continue hangs forever (2026-06-16)

- `test_remote_exec_attach.py::test_attach_pid_uses_remote_exec` timed out 300s on the 3.14 `attach` job. The timeout stack pointed at line 89: `"frameId": session.wait_for_stop().frame_id` inside a `setExpression` request. The first `wait_for_stop()` (which verifies the breakpoint frame) **discarded** its return value, and the code then called `wait_for_stop()` a *second* time just to obtain a `frameId` — but the process was already paused at that same breakpoint and no `continue`/step had been issued, so no further `stopped` event could ever arrive. `timeline.wait_for_next("stopped")` advances a cursor and only matches events *after* the current position, so the second call blocked until the pytest-timeout fired. Fix: capture the first stop (`stop = session.wait_for_stop(...)`) and reuse `stop.frame_id`.
- This was unmasked by the earlier console-vs-stdout category fix (`5f4e8e0`): before it, the test failed fast at the output-category assert and never reached the second `wait_for_stop`; after it, the assert passed and the latent double-wait hang surfaced. Fixing one bug can reveal the next downstream bug in the same test — re-read the *new* timeout stack rather than assuming the prior fix regressed.
- Log tell for "one stop, not two": a single breakpoint stop appears **twice** in the adapter log — once `Server[1] --> {"event":"stopped"}` (debuggee→adapter) and once `Client[1] <-- {"event":"stopped"}` (adapter→client, different `seq`). That is one logical stop forwarded, not two stops. Don't mistake the forwarded copy for a second stop when reasoning about how many `wait_for_stop()` calls can succeed.

## Built artifacts can omit subprocess bootstrap even when editable installs pass (2026-06-16)

- `test_subprocess[program-launch-startDebugging-True]` kept hanging 300s on the Linux 3.9 `integration` job through *every* prior fix (communicate(), send_request) because all of those were validated against an **editable install**, which reads `src/` directly. CI installs debugpy from a **built sdist/wheel**, and that artifact was missing `src/debugpy/server/_subprocess_bootstrap/sitecustomize.py` — the file the child relies on (it is prepended to the child's `PYTHONPATH` by `_setup_subprocess_environment`) to auto-import debugpy and connect back. Without it the child's first line `assert "debugpy" in sys.modules` fails, the child dies before its first `backchannel.send`, the parent's `communicate()` returns, the parent exits 0, and the harness blocks forever at `wait_for_next(Request("startDebugging"))`. The adapter log tell: parent server connects, `configurationDone`, "Running file parent.py", then disconnects ~0.3s with **no second server connection and no backchannel connect**.
- Root cause: `_subprocess_bootstrap/` has **no `__init__.py`**, so `setuptools.find_packages(where="src")` skips it, and its `sitecustomize.py` was not in `package_data`. It must NOT become a package (the child imports it as the top-level `sitecustomize` off `PYTHONPATH`), so the fix is a `package_data` entry on the parent package: `"debugpy.server": ["_subprocess_bootstrap/sitecustomize.py"]`. setuptools then ships it in both the wheel and the sdist.
- Diagnostic rule: a CI-only hang that **cannot** be reproduced with an editable/`src` install is a packaging smell. Build the wheel (`setup.py bdist_wheel`) and `unzip -l` it (and `tar tzf` the sdist) to confirm every runtime-loaded data file (PYTHONPATH shims, `.so`/helper scripts) is actually present. Files outside an `__init__.py` package are invisible to `find_packages` and silently dropped unless declared in `package_data`/`MANIFEST.in`.

## A blocking reverse-request on the server-accept thread deadlocks subprocess attach in CI (2026-06-15)

- `test_subprocess[program-launch-startDebugging-True]` deterministically timed out on the Linux 3.9 `integration` job. The only difference from the passing `debugpyAttach`/`""` variants is `supportsStartDebuggingRequest`: in `adapter/clients.py::notify_of_subprocess` that branch did a **blocking** `channel.request("startDebugging")`, while the others fire a non-blocking `send_event("debugpyAttach")`. `notify_of_subprocess` runs on the `sockets.serve` **accept-worker thread** (`handler(sock)` is called synchronously inside the `accept()` loop), so blocking it on a client reply stalls acceptance of further server connections and the handshake never completes under CI timing. Fix: `send_request(...)` instead of `request(...)` — the response was already discarded. Verified: 3.9 went hang → 45/45 matrix + 15/15 stress.
- This was an adapter-side deadlock, distinct from the missing-bootstrap packaging failure above. The earlier parent-pipe hypothesis did not explain why only `startDebugging` hung while the same parent helper served every variant (refuted in bd `debugpy2-agentic-3rr`). Selective failure across a shared helper directs investigation toward the per-variant harness/adapter path; confirm the actual blocking operation rather than declaring a cause from symptom similarity.
- Local repro caveat: the macOS **3.14 `.venv`** hangs this test even with unmodified code (and even on the untouched `debugpyAttach` path) because it's VS Code's debugger venv — the debuggee inherits `VSCODE_DEBUGPY_ADAPTER_ENDPOINTS`/`BUNDLED_DEBUGPY_PATH`/`PYDEVD_*` and corrupts the nested session. Always baseline original-vs-changed on the *same* interpreter before calling a local hang a regression; the real signal was `/tmp/py39venv` (the failing CI version).

## "Passes locally" depends on the engine: SettraceEngine (3.9-3.11) is per-thread (2026-06-15)

- debugpy has two tracing engines: `MonitoringEngine` (3.12+, `sys.monitoring`, **global** — sees every thread) and `SettraceEngine` (3.9-3.11, `sys.settrace`, **per-thread** — only traces threads that explicitly install the hook). A test that "passes 8/8 on macOS" can still hang in CI if the local runs were on 3.14 (Monitoring) and the failing CI job is the 3.9 `core` job (Settrace). Always reproduce on the *same Python version* as the failing matrix entry — `/tmp/py39venv`, not just `.venv` (3.14).
- `debug_this_thread()` for a native thread (a `pthread_create` ctypes callback) must call `_ensure_settrace_on_this_thread()`, like `wait_for_client()`/`_settrace()` do. Without it, under SettraceEngine the foreign thread has no trace hook, so its breakpoint line never fires an event — the line still *executes* (so `event.set()` runs and `event.wait()` returns True) but the debugger never stops and `wait_for_stop()` hangs. The fail-fast `assert event.wait(30)` added earlier did NOT catch this because `event.wait` succeeds; the hang is downstream at `wait_for_stop`. `SettraceEngine.install()` also walks `f_back` setting `f_trace`, so the breakpoint *after* the call in the same frame is still hit.
- Diagnostic tell: when a "thread visibility" test hangs at `wait_for_stop()` rather than at the thread-side wait, the thread ran but wasn't traced — suspect per-thread settrace, not thread registration (`Thread.from_python_thread`).

## Investigating CI hangs: verify the analysis, and never let a pipe mask the exit code (2026-06-15)

- `pytest ... | tail -1` returns `tail`'s exit code, not pytest's. A test that fails at *collection* (e.g. a missing dep like `requests`) looks like a pass when you only check `$?` of the pipeline. Redirect to a file (`> out.txt 2>&1; echo $?`) or use `${PIPESTATUS[0]}`/`set -o pipefail` when the exit code matters. This produced false "6/6 passed" runs in a 3.9 venv that wasn't even running the test.
- A from-the-internet root-cause analysis can be confidently wrong. Check its factual claims against the repo before acting: the claim "CI runs with `PYTHONWARNINGS=error`" was absent from every `.github/workflows/*.yml`; the blamed `cli.py` `sys.settrace(None)` runs in the *debuggee* before user code, saves/restores `gettrace()` correctly, only fires when `sys.monitoring` is inactive, and exists to fix a real 3.14 `describe_environment` hang — so the proposed "gate it off on 3.9" patch would have re-introduced that hang while not touching the parent-side symptom.
- General pipe-safety rule, **not the established cause of the subprocess incident above**: `Popen(..., stdout=PIPE, stderr=PIPE)` followed by bare `wait()` can deadlock when a pipe fills; use `communicate()` to drain concurrently. Pipe capacity is platform-dependent. The later reverse-request and missing-`sitecustomize.py` evidence superseded this incident's parent-pipe hypothesis; a plausible mechanism is not proof of causation.

## Security hardening: debugpy is RCE-by-design; harden the boundaries, not the capability (2026-06-12)

- A debugger evaluates arbitrary code by definition — don't try to sandbox the eval/exec sinks in `server/tracing/frames.py`. Security = controlling *who* can reach them via two boundaries: the **socket** (bind address + access token) and the **attach** path (OS permissions).
- Token comparisons must be constant-time: `util.tokens_equal()` wraps `hmac.compare_digest` and is None/non-str safe (a missing optional DAP property arrives as `()`, not `None`). Replaced `!=` at `adapter/servers.py` and `server/adapters/_core.py`.
- Tokens leak into logs via spawn command lines. `util.redact_argv_tokens()` masks the value after any `*token*` flag; apply at every `log.*` that dumps a cmdline (`api.py`, `adapter/launchers.py`, `launcher/debuggee.py`) and redact the injected `setup` dict in `attach_pid_injected.py`.
- Non-loopback bind is now gated: `sockets.enforce_listen_policy()` refuses unless `DEBUGPY_ALLOW_REMOTE=1` (opt-in + loud warning), loopback fast path kept. Chose opt-in over hard token-requirement because `debugpy.listen()` has no token param and remote-debug-into-0.0.0.0 is a first-class workflow — a hard refusal would break it.
- Native injection: pass argv lists with `shell=False` (the embedded quotes were gdb/lldb expression syntax, not shell quoting — they stay in the arg value), resolve tools via `shutil.which` to absolute paths, validate env-supplied lib names against a charset whitelist.
- Windows injection object names are computed from the PID in *native C* (`attach.c` via `GetCurrentProcessId()`), so a Python-only nonce is impossible without rebuilding the prebuilt DLL. Shippable mitigation: abort on `ERROR_ALREADY_EXISTS` to refuse a squatted mapping.
- `common/json.JsonObject.__format__` used to `eval()` its format spec. Replace with an `ast.literal_eval`-per-value parser + bracket-aware comma split (so `separators=(',', ':')` survives).

## log helpers re-run str.format(); never pre-interpolate user text into the template (2026-06-12)

- `common.log.error`/`swallow_exception`/etc. take a `{0}`-style format template plus positional args and call `str.format()` internally (exception text is auto-appended).
- Two latent bugs in `server/tracing/breakpoints.py` (surfaced by unit tests for `Condition.test`/`LogMessage.format`):
  1. `log.exception(...)` does **not exist** → any broken logpoint raised `AttributeError`. Use `log.swallow_exception("...{0!r}", self.message)`.
  2. Building the template with an f-string that embeds user text (`f"... ({self.expression}): {exc}"`) injects literal `{}`/`{n}` from user expressions/messages into the format string → `KeyError`/`IndexError` when `str.format()` re-runs. Pass user text as args instead: `log.error("Exception while evaluating breakpoint condition ({0}): {1}", self.expression, exc)`.
- Rule: log message = static `{0}`-template; everything dynamic goes through positional args. Regression-tested with brace-containing inputs (`"{}[1]"`).

## settrace exception events: exc.__traceback__ is None, exc_tb from arg is valid (2026-04-01)

- In Python 3.10 (settrace), when the `exception` event fires, `exc_value.__traceback__` is **None** even though the `exc_tb` in the `arg` tuple `(exc_type, exc_value, exc_tb)` is correctly set to the traceback at the current frame.
- `process_exception` relies on `exc.__traceback__` to find the user frame. With None traceback, it falls back to `inspect.currentframe().f_back.f_back` which is debugpy-internal → sets `stop = False` → no stop.
- Fix: in `_handle_exception`, temporarily attach `exc_tb` to `exc_value.__traceback__` before calling `process_exception`, then restore to None in a finally block. (Python will set the real traceback after the handler returns; restoring to None prevents double-prepended traceback entries.)
- The restoration to None is CRITICAL: if we leave it attached, Python prepends another entry, creating a duplicated traceback chain.

## Windows path case mismatch in _STDLIB_ROOT_STRS breaks stdlib filtering (2026-04-01)

- `sysconfig.get_path('stdlib')` returns `C:\...\pythoncore-3.10-64\Lib` (uppercase `L`).
- `Path.resolve()` on Windows also returns the canonical filesystem case (uppercase `Lib`).
- BUT Python's compiled code objects store `co_filename` with LOWERCASE `lib` on this machine: `C:\...\pythoncore-3.10-64\lib\runpy.py`.
- `str.startswith()` is CASE-SENSITIVE, so the prefix check fails silently on Windows.
- All stdlib frames (weakref.py, os.py, runpy.py, _collections_abc.py, pkgutil.py) bypass the filter → extra exception events → multiple spurious stops → test timeouts.
- Fix: use `os.path.normcase()` when building `_STDLIB_ROOT_STRS` AND when checking filenames:
  - `_STDLIB_ROOT_STRS = tuple(os.path.normcase(str(root)).rstrip("/\\") for root in _STDLIB_ROOTS)`
  - `any(os.path.normcase(co_filename).startswith(root) for root in _STDLIB_ROOT_STRS)`
- `os.path.normcase` lowercases paths on Windows, is a no-op on Linux/Mac.
- Applies to: `exception_handler.py` (handle_raise, handle_reraise) AND `settrace_engine.py` (_handle_line, _handle_exception) fast-paths.
- Current owner: [frame_classification.py](src/debugpy/server/tracing/frame_classification.py) centralizes these predicates, including component-aware root matching. Import its helpers; do not recreate the old prefix loops in each engine.

## co_qualname is Python 3.11+; reconstruct from frame.f_locals for 3.10 (2026-04-01)

- `code.co_qualname` was added in Python 3.11. In Python 3.10, `getattr(code, "co_qualname", code.co_name)` always returns the unqualified `co_name` (e.g., `"do_something"` instead of `"MyClass.do_something"`).
- For method return values in the "show return value" feature, use `frame.f_locals` to reconstruct the qualname:
  - If `"self" in frame.f_locals`: `qualname = f"{type(f_locals['self']).__qualname__}.{code.co_name}"`
  - If `"cls" in frame.f_locals`: `qualname = f"{f_locals['cls'].__qualname__}.{code.co_name}"`
  - Otherwise: `code.co_name`
- `type(self).__qualname__` handles nested classes correctly (e.g., `Outer.Inner.method`).

## Settrace uncaught SystemExit limitation (2026-04-01)

- Python does NOT call `sys.excepthook` for `SystemExit`. `Py_HandleSystemExit` intercepts it before reaching `PyErr_PrintEx` which calls `sys.excepthook`.
- Therefore debugpy's `_sys_excepthook` replacement is NEVER invoked for SystemExit.
- Main-thread "uncaught SystemExit" detection in settrace mode (Python 3.9-3.11) remains unavailable through this hook; this is not a blanket limitation on worker threads, which have a separate `threading.excepthook` path.
- The monitoring engine (3.12+) handles this correctly via `PY_UNWIND` — detects when SystemExit exits each frame without being caught.
- Tests requiring the unsupported main-thread uncaught stop must skip that backend case explicitly rather than waiting for an event that cannot arrive. Do not skip supported worker-thread or raised-exception coverage.

## settrace raises in MULTIPLE frames as exception propagates (2026-04-01)

- In settrace, the `exception` event fires in EVERY Python frame the exception propagates through, not just the frame where it was raised.
- `_should_stop_for_exception`'s deduplication uses `(exc is _last_raised_exception) and (code_id in _raised_code_ids)` — stops "once per code object." Different parent frames have different code objects → `stop = True` in each!
- Without correct stdlib/internal filtering, every frame the exception propagates through becomes an extra stop.
- Fix: ensure `_handle_exception`'s stdlib (`os.path.normcase` prefix check) and internal (`is_internal_python_frame`) filters work correctly. For the remaining frames, the user-visible stop is at the ORIGINAL raise frame thanks to `current_event_frame` from the traceback.



- `_describe_environment_without_tracing()` in `cli.py` was only suspending `sys.monitoring`, not `sys.settrace`. Since `_settrace()` installs the trace callback BEFORE `describe_environment` is called (after `wait_for_client()` returns), the settrace engine was active and fired on every line of `importlib_metadata.distributions()`, causing 10–20 second hangs on Python 3.10 before user code started.
- Fix: also call `sys.settrace(None)` / restore in the same pattern as the monitoring pause.
- General rule: whenever you pause `sys.monitoring` to avoid overhead, also check if `sys.settrace` needs the same treatment. The two paths need parity.

## dis.Instruction.positions is Python 3.11+; use LOAD_NAME for module scope (2025-04-01)

- `dis.Instruction.positions` (returns a `dis.Positions` with `lineno`, `col_offset`, etc.) was added in Python 3.11. On Python 3.10, `getattr(instr, "positions", None)` returns `None`.
- Fallback for Python 3.10: track the current line by checking `instr.starts_line` is not None and updating a running `current_line` variable.
- For generating human-readable labels (e.g., callee function name) without column info, look backwards in the instruction list for the preceding `LOAD_*` opcode. Be sure to include `LOAD_NAME` — module-level code uses `LOAD_NAME`, not `LOAD_FAST` or `LOAD_GLOBAL`. Without `LOAD_NAME`, module-scope calls get "call at offset N" instead of function names.
- The set of LOAD opcodes to look for: `LOAD_GLOBAL`, `LOAD_METHOD`, `LOAD_ATTR`, `LOAD_FAST`, `LOAD_NAME`, `LOAD_DEREF`, `LOAD_CLASSDEREF`.

## Timer threads suspend immediately if stdlib fast-path checks _stopped_by (2025-04-01)

- When a breakpoint fires, `tracer._stopped_by` is set (not None). If the stdlib fast-path in `_handle_line` has condition `tracer._stopped_by is None`, then when the breakpoint is active, stdlib threads (e.g. `threading.Timer`) fall through to `_suspend_this_thread(frame)` — and suspend immediately in stdlib code before even running the timer callback.
- This causes deadlocks: timer created to unblock a locked thread → timer suspends → locked thread never unblocked → test timeout.
- Fix: remove `tracer._stopped_by is None` from the stdlib fast-path. Stdlib threads must continue running through stdlib code even when another thread is stopped. They will only be suspended when they reach user code.
- Ordinary monitoring execution avoids local stdlib LINE events; stepping can deliberately enable additional code. Compare the same tracing/stepping state instead of assuming stdlib events are impossible.
- NOTE: `PYTHONWARNINGS=error` silently converts all Python warnings to exceptions inside `try/except Exception` blocks. If a function uses `except Exception: label = "fallback..."`, any DeprecationWarning or other warning in that block would silently produce the fallback. Always test with PYTHONWARNINGS=error environment matching the actual test environment.

## git add -A commits all untracked files including .venv and temp files (2025-04-01)

- Always update `.gitignore` BEFORE doing `git add -A` when working in a repo with virtual environments or temp output files.
- `.venv` is in `.gitignore` but `.venv3.10`, `.venv3.11`, etc. are NOT automatically excluded — add `.venv*/` to `.gitignore`.
- Temp output files like `_test_*.txt` should also be in `.gitignore`.
- If you accidentally commit unwanted files: `git reset HEAD~1 --soft` then `git restore --staged <unwanted-files>` to unstage them, then recommit.

## sys.settrace fires on every line; sys.monitoring is selective (2026-04-01)

- `sys.monitoring` (Python 3.12+) uses local LINE events selectively. Ordinary library execution can avoid those events, but stepping or explicit tracing can enable them; "stdlib never gets LINE events" is not a universal rule.
- `sys.settrace` (Python 3.9–3.11) is per-thread and delivers events for traced frames, not automatically every thread. Without fast-path filtering, `_handle_line` can create `Source(co_filename)` → `Path.resolve()` for every traced stdlib/importlib line.
- Fix: add fast-path returns at the top of `_handle_line` for frozen modules (always skip) and stdlib files (skip when no pause/break/stop is pending), mirroring what monitoring achieves by not registering events.
- `_handle_exception` similarly needs cheap filename classification and the appropriate site-packages early-exit. Use [frame_classification.py](src/debugpy/server/tracing/frame_classification.py)'s shared filename predicates; `_STDLIB_ROOT_STRS` in `exception_handler.py` is the historical implementation, not a current import surface.

## Porting monitoring fixes to settrace: checklist (2026-04-01)

When fixes are made to sys.monitoring code, check whether these settrace equivalents also need updating:
1. `settrace_engine.py._handle_line` — mirrors `tracer._trace_line`
2. `settrace_engine.py._handle_call` — mirrors `tracer._trace_py_start` / function BP handling
3. `settrace_engine.py._handle_exception` — mirrors `exception_handler.handle_raise`
4. `cli.py._describe_environment_without_tracing` — must pause BOTH sys.monitoring AND sys.settrace

## gevent attach-api mode is fundamentally unsupported (2026-03-28)

- In attach-api mode, the debuggee calls `monkey.patch_all()` BEFORE importing debugpy. After patching, `threading.Thread.start()` creates greenlets (not real OS threads), so debugpy's message-loop parser/handler threads share one OS thread with the user's greenlets. This makes it impossible for debugpy to reliably suspend all greenlets at breakpoints.
- CLI attach mode works because debugpy is loaded first (`python -m debugpy --connect/--listen`) before user code calls `monkey.patch_all()`.
- **Do NOT** try to recover the original (pre-patch) `_thread.allocate_lock` or `socket.socket` via `gevent.monkey.get_original()` when in gevent context — using a real OS lock from a greenlet blocks the entire shared OS thread (deadlock). Using a real OS socket's `recv()` from a greenlet also blocks the OS thread.
- The correct fix: leave `_real_allocate_lock` and `_real_socket` as whatever they are at import time (gevent versions in attach mode = cooperative = correct). Mark the `(api)` attach variants as `pytest.skip()`.
- gevent interleaving order is non-deterministic when the debugger inserts breakpoint stops (the stops delay greenlets, altering the cooperative scheduling order). Use count-based assertions  (`sorted(called) == sorted(expected)`) rather than order-specific ones.

- Understand the difference between traceback and live stack
- Check for multiple code paths early - grep for all usages of key state
- Read test expectations carefully BEFORE implementing
- Use logs to verify what's actually happening
- Don't over-engineer the first pass
- Don't assume one fix applies everywhere

## Thread Management in Debuggers (2026-01-08)

When implementing features that require internal threads to run while debugger is stopped:

1. **`threading.current_thread()` may return `_DummyThread`**:
   - Inside sys.monitoring callbacks, Python may not have fully registered the thread yet
   - `_DummyThread` is created when Python can't find the thread ident in `threading._active`
   - Any attributes set on the original Thread object won't be on `_DummyThread`

2. **Deadlock when starting threads while holding locks**:
   - If you hold `_cvar` lock and call `timer.start()`, the new thread will try to
     acquire `_cvar` in its callbacks (via `Thread.from_python_thread()`)
   - This causes deadlock even with RLock since it's a DIFFERENT thread!
   - Solution: Don't hold locks during `thread.start()`

3. **Hide debugger-owned threads before their bootstrap is traced**:
   - Ordinary stdlib filtering is not sufficient during pause or step requests.
   - Use the existing hidden-thread marker and tracing-engine suppression; debugger housekeeping must not become a user-visible stop merely because it has not reached `run()` yet.

4. **Race condition in thread suspension**:
   - New threads can suspend BEFORE you can register them as "allowed to run"
   - Current solution: suppress tracing before debugger-owned stdlib bootstrap, rather than relying only on later registration or filename filtering. See the thread-callback lesson above.

## File Exclusion Rules (2026-01-08)

For sys.monitoring exception handling with file exclusion:

1. **Use the RAISE event's code object**, not the innermost traceback frame:
   - `code.co_filename` tells you WHERE the RAISE event fired (current propagation point)
   - `innermost_frame` from traceback is the ORIGINAL raise location
   - When exception propagates, these are different!

2. **For stack traces at propagation stops**, use the current frame matching `code`:
   - When exception reaches `<module>` from `call_func`, show `<module>` as frame 0
   - Don't show `call_func` (the original raise point) - that's confusing

3. **Check all frames for excepthook exclusion**:
   - For "uncaught" exceptions, check if ANY frame is non-excluded
   - If all frames are excluded, don't stop at all

4. **Deduplication key for raised exceptions**: `(exc_id, code_id, "raised")`
   - This allows stopping once per frame as exception propagates
   - Same exception in different frames = different stops

## Module Name Shadowing (2026-01-08)

When importing modules, watch for naming collisions with builtins:

- `from debugpy.server import eval` shadows the builtin `eval()` function!
- Use `builtins.eval()` explicitly when you need the builtin in code that imports an `eval` module
- Same applies to other modules named after builtins (e.g., `compile`, `exec`, `open`)

Error symptom: `TypeError: 'module' object is not callable` when calling what you think is a builtin function.

## Extracting Code from Vendored Dependencies (2026-01-09)

When extracting functionality from vendored libraries (e.g., pydevd injection code):

1. **Binary dependencies are often distributed separately**:
   - Native libraries (.so, .dylib, .dll) may not be in the source repo
   - Check the published package (e.g., `pip download`) for pre-compiled binaries
   - Look for README or CI files describing how binaries are built

2. **Platform-specific code has varying complexity**:
   - Linux/macOS: Often use system debuggers (gdb/lldb) - simpler to extract
   - Windows: May require vendoring additional libraries (e.g., winappdbg) and multiple DLLs

3. **sys.remote_exec (Python 3.14+) simplifies attach on Linux/macOS**:
   - Use as PRIMARY mechanism on Linux and macOS - it's a built-in, safe API
   - Current selection also prefers it on Windows; resolve launcher-stub PIDs first and retain DLL injection as fallback. `DEBUGPY_USE_INJECTION=1` explicitly forces native injection.
   - Fall back to native injection when sys.remote_exec unavailable or fails
   - Test skip conditions should check for sys.remote_exec availability, not just platform

4. **Reattachment needs an explicit session reset**:
   - The original failure was retained initialization state after disconnect.
   - Current `_reset_session_state()` and `initialize_request()` implement reuse; restoring `Adapter.instance` alone is not session readiness. Wait for the new configuration and retire old hooks, mappings, references, and active settings.


## DummyThread and Thread Naming (2026-03-06)

- `threading.current_thread()` in sys.monitoring callbacks may return `_DummyThread` with auto-generated names like "Dummy-1"
- When registering threads, always check if an existing entry was created from a `_DummyThread` and update the reference when the real Thread object is available
- For `threads_request`, sync all Python threads via `threading.enumerate()` before returning to ensure correct names
- `sys._current_frames()` is a fallback for live stacks only where the runtime makes that safe. The free-threaded guard rejects a non-suspended thread; do not remove it to satisfy a live-stack test.

## DAP Config Must Be Explicitly Plumbed (2026-03-06)

- DAP config values like `steppingResumesAllThreads` won't take effect unless explicitly read from the launch/attach request in `configurationDone_request` and applied to the tracer
- Missing config plumbing silently uses defaults, causing subtle behavioral bugs

## Numpy Scalar Repr (2026-03-06)

- In recent numpy versions, `repr(numpy.int32(123))` returns `"np.int32(123)"` not `"123"`
- Use `str()` for numpy scalar display values; detect via `type(value).__module__.startswith("numpy")` and `hasattr(value, "item")`

## Django Template Debugging (2026-03-06)

- Django 6.0 removed `NodeList.render_node()`; use `Node.render_annotated()` for monkey-patching template rendering
- `TemplateSyntaxError` is raised during template compilation (in library code), not rendering — the library-frame filter blocks it unless explicitly bypassed for framework-handled exceptions
- Framework activation (`activate()`) must happen AFTER config extraction from the launch/attach request in `configurationDone_request`, not in `_handle_start_request` where `api._config["django"]` is still False
- Django processes from test runs that time out become zombie processes holding port 8000; `sudo` test runs create root-owned zombies that persist across non-sudo runs
- Framework exception deduplication: track handled exception IDs to avoid creating duplicate synthetic frames as the same exception propagates through multiple RAISE events

## Subprocess Debugging Auth (2026-03-07)

- `_settrace` has two token parameters: `access_token` (server→adapter auth) and `client_access_token` (adapter→server auth, from `--adapter-access-token`)
- `_setup_subprocess_environment` must pass `client_access_token`, not `access_token`, so child processes can authenticate back to the adapter with the correct `clientAccessToken`
- In connect mode, `access_token` is None (only `client_access_token` is set); passing None to subprocess env causes auth failure with "Mismatched clientAccessToken"

## sys.monitoring Exception Propagation (2026-03-07)

- sys.monitoring fires RAISE events in EVERY frame an exception propagates through, not just the originating frame
- An exception raised in stdlib (e.g., `json.decoder.JSONDecodeError`) can fire RAISE events in user code frames as it propagates up; classification must still account for its origin to avoid false stops.
- Apply the origin/classification decision consistently as the exception propagates, but **do not retain bare exception IDs** to remember it. The later "Exception ID Reuse Bug" entry supersedes the original ID-tracking approach: inspect the traceback rather than confusing a reused object address with an earlier exception.

## DAP StackFrame Format (2026-03-07)

- The `format` parameter in `stackTrace` requests must be applied eagerly — `__getstate__()` is called during JSON serialization, which happens AFTER the request handler returns and any `finally` cleanup runs
- Eagerly call `__getstate__()` while format context is set, rather than returning objects for lazy serialization
- Python 3.11+ adds caret annotation lines to tracebacks (~3 lines/frame vs ~2), so exception stack trace length expectations must account for this

## Subprocess Auth Token Semantics (2026-03-07)

- In listen mode (server calls `api.listen()`), `adapter.access_token` is None because the adapter is spawned with `--for-server`
- `DEBUGPY_SUBPROCESS_TOKEN` must match what the adapter expects as `clientAccessToken` — use ONLY `client_access_token`, never fall back to `access_token` (which is the server's own validation token)
- `client_access_token or access_token` is WRONG because it conflates two different auth purposes

## Exception ID Reuse Bug (2026-03-07)

- Python reuses memory addresses after object deallocation — `id(exc)` is NOT stable across the lifetime of a program
- Storing `id(exc)` in a set to "remember" skipped exceptions causes false positives when a new exception gets allocated at the same address
- Fix: Use stateless checks (walk the traceback to find where the exception originated) instead of stateful id-tracking
- DAP `output` events with category `"stdout"` are treated as program output; use `"console"` for debugger diagnostic messages

## SystemExit Exception Handling (2026-03-07)

- SystemExit propagation generates RAISE, RERAISE, and PY_UNWIND events across many frames
- `_pending_system_exits` dict can be deleted by PY_UNWIND at the first entry-point frame, then re-added by subsequent RAISE/RERAISE events during continued propagation, causing a second PY_UNWIND to incorrectly process it
- Fix: Use a `_resolved_system_exits` set to prevent re-adding after PY_UNWIND has already evaluated the exception

## Windows DLL Injection: Loader Lock and Launcher Stub (2026-03-26)

Two critical issues when injecting into Python processes on Windows:

1. **Loader lock race in `find_python_dll`**: When `DLL_PROCESS_ATTACH` fires in `DllMain`, the loader lock is still held. Spawning a thread via `CreateThread` and immediately calling `EnumProcessModules` from that thread only sees 4-6 modules (ntdll, kernel32, etc.) — not the full module list. **Fix**: Add `Sleep(200)` at the start of `attach_thread` (before calling `run_code_from_shared_memory`) so the loader lock is released first.

2. **Virtual Env launcher stub PIDs**: A Windows `.venv\Scripts\python.exe` can be a launcher that spawns the real Python interpreter as a child; do not assume the launcher is itself the interpreter or infer its implementation language. The injector subprocess, adapter's `servers.inject()`, and `clients.py` predicate originally used the stub PID instead of the real Python PID.
   - **Fix on Python side (`windows/__init__.py`)**: Before injecting, check if the target process has a Python DLL loaded via `TH32CS_SNAPMODULE`. If not, enumerate child processes via `TH32CS_SNAPPROCESS` and use the first child that has "python" in its exe name. The `inject_windows` function now returns the actual PID injected into.
   - **Fix on adapter side (`adapter/servers.py`)**: In `servers.inject()`, resolve the stub PID before spawning the injector subprocess, so the correct PID is both passed via `--pid` and returned to the caller.
   - **Fix on predicate (`adapter/clients.py`)**: Use the PID returned from `servers.inject()` (the actual Python PID) for the `wait_for_connection` predicate instead of the stub PID. Use `effective_pid = actual_pid if actual_pid is not None else pid`.
   - These three changes must all be made together for the fix to work end-to-end.
- Current native completion is also result-bearing and worker-owned; see the PID-injection lesson above and [native regressions](tests/tests/test_windows_injection.py). The historical loader-lock delay is not a configuration or release handshake.
- RERAISE events fire in internal code (e.g., `log.py:reraise_exception`) but `python_frame` from the traceback points to the original raise location — exclusion checks must check BOTH the event's code filename AND the traceback frame
- `sys.excepthook` is NOT called for SystemExit in Python 3.14 — the interpreter handles it internally

## Source Path Resolution (2026-03-07)

- `co_filename` can be relative when the program is launched with a relative path (e.g., `python ./subdir/script.py`)
- Breakpoints use absolute paths from the client, so Source must resolve relative paths for matching
- Only resolve relative paths if the file exists on disk — fabricating absolute paths for nonexistent files breaks error reporting

## Reattach Debugging (2026-03-07)

- After disconnect, `Adapter.instance` is set to `None` by `_reset_session_state()`, but the channel/socket stay open — the adapter reuses the existing connection for the next session
- `initialize_request()` must restore `Adapter.instance = self` when it's None (reattach path)
- All code paths that access `Adapter.instance` (via `self.adapter` property on the tracer) must be None-safe: `_begin_stop()`, logpoint output, etc.
- Between disconnect and reattach, breakpoints should be silently skipped — the thread continues running and will hit the next breakpoint once the new session is established

## Werkzeug Reloader Subprocess Debugging (2026-03-07)

- Werkzeug's stat reloader re-runs the ENTIRE command line, including `python -m debugpy --listen ...`
- The child inherits `DEBUGPY_SUBPROCESS_NOTIFY` env var → sitecustomize.py bootstrap connects as subprocess → `_settrace.called = True`
- Then `cli.main()` tries `debugpy.configure()` which checks `_settrace.called` and raises "debug adapter is already running"
- Fix: in `start_debugging()`, check `_settrace.called` first — if True, skip configure/listen/connect (subprocess bootstrap already handled it)
- Don't skip sitecustomize bootstrap for debugpy processes — the child SHOULD connect via bootstrap; the CLI just needs to not double-configure

## Gevent Compatibility (2026-03-08)

- `gevent.monkey.patch_all()` patches the `_thread` module, not just `threading`
- This means ALL lock operations — even on `threading.Condition` instances created BEFORE patching — go through gevent
- When a greenlet calls `_cvar.wait()` (real Condition), gevent detects no other greenlets can switch and raises `LoopExit: This operation would block forever`
- Fix: save `_thread.allocate_lock` at import time (before user code), create `RealCondition` subclass that overrides `wait()` to use saved real lock allocator
- TWO Conditions need fixing: `_cvar` (thread suspension) AND `_handlers_enqueued` (message handler wake-up) — the handler thread's gevent waiter can't be released when the hub's OS thread is blocked on `_cvar`
- Blocking the main OS thread (and all its greenlets) during a debugger stop is correct — the handler thread (real OS thread) processes continue and wakes it up

## Logpoint Deadlock Prevention
- NEVER call `adapter.channel.send_event()` while holding `_cvar` lock
- Logpoint messages should be collected inside `with _cvar` and sent after the lock is released
- The message channel has its own locks; holding `_cvar` while sending can deadlock with handler/parser threads

## Short-lived attach-by-PID debuggees need an exit acknowledgement

- The historical `attach_pid(wait=True)` release used an `evaluate` request setting `scratchpad["_attach_pid"]`. The assignment takes effect before its DAP response is sent, so a short-lived debuggee can finish and exit while the test is still waiting for that response.
- In `test_args[attach_pid-module]`, this produced Windows error 10054: the server log showed the arguments sent over the backchannel, then interpreter shutdown without an evaluation response. The adapter generated a failure response for the outstanding request. Delaying that response reproduced the same race on Python 3.9 and 3.14.
- Keep the debuggee alive with a backchannel acknowledgement after it sends its result. The test sends the acknowledgement only after leaving `with run(...)` and checking the result, so the release response is received before exit. [`test_args`](tests/debugpy/test_args.py) and [`test_stdin_not_patched`](tests/debugpy/test_input.py) use this pattern, as [`test_run`](tests/debugpy/test_run.py) already did. Do not substitute sleeps, suppress connection resets, or weaken listener exclusivity to hide this lifecycle race.
- Current [PID runner](tests/debug/runners.py) uses a release file for harness-spawned targets, so release no longer needs that final DAP response. Preserve result acknowledgements where required by the test's own result/exit protocol.

## Windows Listener Ownership and Port Reuse (WSAEADDRINUSE / WinError 10048)
- Windows listeners must set `SO_EXCLUSIVEADDRUSE` before `bind()`, including when requesting an ephemeral port (`0` or `None`). If setting exclusivity fails, close the socket and propagate the error; never fall back to `SO_REUSEADDR`.
- The previous recommendation to use `SO_REUSEADDR` on Windows for faster restarts was unsafe. Unlike its usual Unix TCP-server use, the Windows option permits overlapping live bindings, allowing a local process to compete for debugger connections even on loopback. Delivery between those sockets is indeterminate.
- `sockets.create_server()` owns this listener policy. Keep fixed-port `SO_REUSEADDR` on non-Windows platforms, and do not apply listener options to outbound client sockets.
- Exclusivity is not a fast-restart mechanism: accepted connections and TCP shutdown state can prevent rebinding even after the listener closes. Close accepted sockets and their file wrappers, prefer fresh ephemeral ports for internal channels, and surface a bind error or use a bounded retry where appropriate without weakening exclusivity.
- A process can still occupy an endpoint before debugpy starts. Exclusive binding makes debugpy fail on a conflicting exact endpoint rather than silently sharing it; it does not replace peer authentication.
- Regression tests must bind debugpy to a nonzero fixed port and use a raw competing socket with `SO_REUSEADDR`, in both startup orders. Starting only on port `0` misses the original vulnerable branch; using a second `create_server()` can mask it because that socket also requests exclusivity.
- For distinct-address same-port tests on macOS, do not substitute `0.0.0.0`
  for `127.0.0.2`. The wildcard `0.0.0.0` overlaps every IPv4 interface.
  XNU's ephemeral port allocation for `127.0.0.1:0` ignores flows on other
  interfaces. A bind to `0.0.0.0:<port>` checks those flows in Skywalk
  (`netns_global_non_wild`) and can fail intermittently with `EADDRINUSE`.
  Check whether both non-overlapping loopback addresses (`127.0.0.1` and
  `127.0.0.2`) can bind. Skip only that case if either address is unavailable.
- Reference: [Microsoft socket ownership and reuse guidance](https://learn.microsoft.com/en-us/windows/win32/winsock/using-so-reuseaddr-and-so-exclusiveaddruse).

## Generator/Coroutine Stepping
- `StepOver.is_complete()` must check `co_flags & (CO_GENERATOR | CO_COROUTINE | CO_ASYNC_GENERATOR)` when the origin frame is not on the stack
- If origin is a generator and not on stack, it yielded — step should NOT complete (wait for PY_RESUME)
- `_trace_py_resume` re-enables local events via `_should_trace_code()` which checks `has_step()` — so LINE events fire when generator resumes
- Step-in on yield/await already works correctly (lands in caller/coroutine at different frame)
- Step-out on yield: completes at caller's next line (generator is suspended) — this is correct per VS Code behavior

## DAP Telemetry
- Use `output` event with `category: "telemetry"` per DAP spec
- Make opt-in via `sendTelemetry` config to avoid breaking test frameworks that expect to observe all events
- Add timing via channel callback (`_on_request_handled`) rather than modifying every handler

## Dual Tracing Engine (sys.monitoring + sys.settrace) (2026-03-12)

- `sys.settrace` has no per-code-object event control — once you return `None` from a 'call' handler, you permanently lose tracing for that frame. Only skip frames you're CERTAIN you'll never need (debugpy internals). User code must always be traced.
- `sys.settrace` callbacks must NOT import modules or do complex work before `tracer._started` is True — doing so triggers circular imports during module initialization since the settrace callback fires during every import.
- `sys.settrace` 'exception' events fire far more broadly than `sys.monitoring` RAISE — they fire for exceptions caught within try/except in the same frame, eval'd code (`<string>` frames), and stdlib internals. Filter aggressively.
- `breakpoint()` API with settrace: the next LINE event fires on the line AFTER `breakpoint()` returns, not on the `breakpoint()` call itself. This matches the test expectations (stop at the line following the call).
- Module-level type alias assignments like `Formatter = Callable[[object, X]]` fail at runtime on 3.9+ even with `from __future__ import annotations` — the `from __future__` only affects annotations, not regular assignments. Use string literals for forward-reference type aliases.
- `from __future__ import annotations` does NOT help with `@dataclass` fields that use `X | Y` on Python 3.9 — `typing.get_type_hints()` tries to eval the annotation string, and `int | None` isn't valid syntax on 3.9. Use `Optional[X]` for dataclass fields.
- `on_breakpoints_changed()` is a no-op for settrace but critical for monitoring — monitoring uses `DISABLE` to suppress events, and `restart_events()` re-enables them when breakpoints change.

## API Boundary Signaling with __all__ (2026-03-18)

- If internal modules are intentionally imported by first-party tests, add explicit `__all__` in those modules to signal approved internal-testable entry points.
- Keep these export lists narrow (single symbol when possible) so importability does not silently become a broad compatibility contract.
- For internal helper renames, switch in-repo callsites first and keep temporary compatibility aliases to avoid behavior changes while tightening boundaries.

## Test Expansion from Audit (2026-03-19)

- Prioritize boundary-focused additions over broad rewrites: add truncation/circular-ref cases for repr, malformed CLI inputs, and large-value parser boundaries.
- Keep new tests linear and behavior-focused; split large combinatorial CLI tests into separate "with" and "without" script-arg flows for easier failure triage.

## sys.monitoring is GLOBAL — Beware of Startup Hangs (2026-03-xx)

- `sys.monitoring` applies to ALL threads and ALL code once installed (unlike `sys.settrace` which is per-thread)
- After `tracer.start()` fires (in `configurationDone_request`), EVERY Python line in EVERY library fires LINE callbacks via `_trace_line()`
- `log.describe_environment()` calls `importlib_metadata.distributions()` which scans hundreds of installed packages; each file open/stat triggers `_trace_line()` → `Source()` → `Path.resolve()` → OS calls → can cause 10+ second hangs on Python 3.14 (pathlib has new lazy-init that raises `AttributeError` RAISE events too)
- **Fix**: Temporarily pause monitoring with `monitoring.set_events(DEBUGGER_ID, 0)` before calling expensive startup code (like `describe_environment`), then restore `GLOBAL_EVENTS` + `restart_events()` after
- Any diagnostic-heavy code that runs AFTER `wait_for_client()` returns should be assumed to run under full monitoring — either move it before `wait_for_client()` or wrap it with monitoring pause/restore

## Condition Error Deadlock Pattern

- `Condition.test()` (and any code inside `with _cvar:`) must NEVER call `adapter.channel.send_event()` directly
- `send_event()` acquires the channel's own locks; if `_cvar` is held simultaneously by another thread waiting for a channel response, deadlock results
- Pattern: collect events in a `pending_errors = []` list inside the lock, then send them OUTSIDE the lock (same as logpoints use `pending_logpoint_messages`)
- This applies to condition testing in `SourceBreakpoint.is_triggered()` and `FunctionBreakpoint.is_triggered()`

## Grandchild Subprocess Debugging (2026-03-xx)

- `DEBUGPY_SUBPROCESS_CONNECTED` / `_MARKER_VAR` used as an env var re-entry guard in `sitecustomize.py` causes grandchild processes to silently skip connecting. `multiprocessing.spawn` inherits `os.environ` from the parent, so the grandchild sees the marker and exits early in `_bootstrap()`.
- **Fix**: Use a module-level boolean (`_bootstrapped = False`) as the re-entry guard instead of an env var. Module-level variables are per-process and NOT inherited by child processes.
- Never use `os.environ` to guard "this process has already done X" when spawning children is possible — use process-local state instead.
- `_setup_subprocess_environment()` early-returning when `DEBUGPY_SUBPROCESS_CONNECTED` is set was harmless (values are idempotent) but should also be reviewed if that env var is ever eliminated.

## venv Stub Ancestry (2026-03-xx)

- On Windows, `.venv\Scripts\python.exe` is a launcher stub that spawns the real Python as a child. `process.ppid` for a newly-spawned subprocess may be the stub PID, not the parent's Python PID.
- `sessions.get(ppid)` does an exact match — it misses the parent session when ppid is a stub.
- **Fix**: Walk psutil ancestors (up to 3 levels) when `sessions.get(ppid)` returns None, to find the true parent session. Encapsulate in `_find_parent_session(ppid, is_first_server)`.
- Apply this fix in BOTH `Connection.__init__` (in `servers.py`) AND in `configurationDone_request` (in `clients.py`) which scans pending connections to notify the IDE about subprocesses.

## Test Hang Investigation Methodology (2026-03-27)

When tests "never terminate" (hang for the full pytest timeout):

1. **Run with short timeout first** (`--timeout=10`): if tests pass under 10s, the hang is intermittent/conditional, not always-reproducible. Always confirm with multiple runs.

2. **Two real hang sources in the adapter/test harness**:
   - `sessions._finalize()`: `wait_for(lambda: not launcher.is_connected)` had NO timeout. If `launcher.terminated_event` blocks on `client.channel.send_event("exited")` because the client socket buffer is full or the adapter is backpressured, the launcher never disconnects and `"terminated"` is never sent → test hangs. **Fix**: add a `DEBUGPY_LAUNCHER_DISCONNECT_TIMEOUT` (default 30s) fallback with force-close.
   - `BackChannel.receive()`: `_established.wait()` had no timeout. If debuggee crashes before connecting to the backchannel, [`test_run`](tests/debugpy/test_run.py)-style tests block indefinitely. **Fix**: use `wait(timeout=TIMEOUT)` and raise `RuntimeError` on expiry.

3. **Sequential handler queues block "terminated"**: In `sessions._finalize()`, the `terminated_event` handler runs in the LAUNCHER's message handler thread. If a prior `output_event` or `exited_event` handler is blocked on a socket write (client socket backpressured), `terminated_event` never runs → channel never closes → `wait_for(... not is_connected)` hangs. This is the cascading failure mode.

4. **wait_for_terminated() has no timeout**: `timeline.wait_until_realized(Event("terminated"))` blocks forever if "terminated" never arrives. Only pytest's global timeout kills it. Adding a timeout to the UNDERLYING causes (launcher disconnect wait) is more diagnostic than adding a timeout here.

## gevent + sys.monitoring: RAISE Event Floods (2026-03-28)

When `gevent.monkey.patch_all()` runs IN THE SAME PROCESS as the debugpy server (program-launch mode):

1. **pathlib lazy-init triggers RAISE floods**: Python 3.14 added lazy initialization to pathlib. Each `Path.resolve()` call (triggered during `stackTrace_request` frame serialization) raises `AttributeError` internally, firing RAISE events. With 10+ frames per stack trace, this causes 30+ RAISE events per `stackTrace` request.

2. **RAISE events compete with `_cvar` lock**: `handle_raise` was acquiring locks and writing to the logger while the adapter's message handler thread held `_cvar`. This caused contention.

3. **Fix #1 — Pause monitoring in `stackTrace_request`**: Wrap `get_stack_trace()` inside `set_events(DEBUGGER_ID, 0)` / `set_events(DEBUGGER_ID, GLOBAL_EVENTS)` to prevent RAISE floods during frame serialization.

4. **Fix #2 — Fast-path stdlib filtering in `handle_raise`**: Before acquiring any locks, check `code.co_filename`. If it's a frozen module or stdlib path, return immediately. This avoids 1800+ log writes that would block the logger lock.

## _cvar ↔ channel._lock ABBA Deadlock (2026-03-28)

In debugpy server's tracing package (the shared lock now lives in `_state.py`):

- `_cvar = RealCondition(threading.RLock())` is the global thread-suspension lock
- `adapter.channel._lock` (in `messaging.py`) is the lock protecting socket writes
- **NEVER** hold `_cvar` while calling `adapter.channel.send_event()` — this is an ABBA deadlock pattern

**The scenario that caused `test_gevent[program-launch]` to hang:**
1. `_end_stop()` releases `_cvar`, then calls `send_event("continued", ...)` → acquires `channel._lock`
2. Concurrently, a new gevent thread (started after resume) calls `from_python_thread()` → `with _cvar:` → `make_known_to_adapter()` → `send_event("thread", ...)` while HOLDING `_cvar`
3. If `send_event("thread", ...)` blocks on I/O (or any other code needs `_cvar`), everything deadlocks

**Fix**: In `make_known_to_adapter()`, set `is_known_to_adapter = True` INSIDE `with _cvar:`, then call `send_event()` AFTER releasing `_cvar`. Also call `make_known_to_adapter()` outside `with _cvar:` in `from_python_thread()`.

**General rule**: Set state variables inside `_cvar`, do I/O (send_event, log, etc.) outside `_cvar`.

## Flask/Django Worker Crashes in pytest-xdist (2026-03-31)

Two bugs combined to stop the full test suite after only ~247 tests when running Flask/Django integration tests:

### Bug 1: Subprocess session expected_exit_code (PRIMARY CRASH CAUSE)

- `Session.wait_for_next_subprocess()` created a child `Session` with `expected_exit_code = 0` (the default).
- Flask reloader and Django dev-server subprocesses are **killed** during test teardown (10s wait then `process.kill()`), exiting with code 1 on Windows.
- The "exited" DAP event handler in `session.py:_process_event` asserted `exit_code == expected_exit_code`, firing `AssertionError` in the messaging handler, which triggered `os._exit(1)` (messaging.py:1477), killing the xdist worker.
- **Fix**: Set `child.expected_exit_code = some.int` in `wait_for_next_subprocess()` so any integer exit code is accepted.
- Tests that DO check specific subprocess exit codes should set `child_session.expected_exit_code` explicitly in the test body.

### Bug 2: site-packages RAISE flood (PERFORMANCE/SLOWDOWN)

- `handle_raise` in `exception_handler.py` had a fast-path that skipped frozen modules and stdlib files but NOT site-packages files.
- werkzeug, jinja2, and asgiref (all in site-packages) generate thousands of RAISE events per HTTP request during Flask/Django test execution.
- Each event called `self.log.info()` (lock acquisition + string format + file write) + `process_exception()` (Path.resolve() + traceback walk), causing severe slowdown.
- **Fix**: Add a fast-path in `handle_raise` and `handle_reraise` that returns early for site-packages files when `break_on_raised_exceptions = False` AND no `ExceptionBreakMode.ALWAYS` exception options exist. When a "raise" break mode IS active, site-packages events are processed normally.
- The same fix applies to `handle_reraise` for consistency.

### Debugging approach
- "Node down: Not properly terminated" in xdist = `os._exit(1)` called in test worker process.
- Check `messaging.py:_run_handlers()` `except Exception: os._exit(1)` — any unhandled exception in a DAP message handler kills the worker.
- Look for `assert` statements in event handlers (`session.py:_process_event`) that could fire unexpectedly.
- Tests that pass in isolation but crash under xdist → suspect teardown issues (exit code mismatch, port conflicts, resource contention).
- Confirm by running `pytest test_flask.py test_django.py` directly (24 tests, 4 workers) and watching for "node down" events.

## adapter.wait() Infinite Hang on Windows (2026-03-31)

### Root Cause

- `session.py:__exit__` called `self.adapter.wait()` with **no timeout**.
- `subprocess.Popen.wait()` on Windows uses `WaitForSingleObject` which is **not interruptible** by Python-level exceptions, including pytest-timeout's "thread" method.
- pytest-timeout fires the exception in the test thread, but the thread is blocked in `WaitForSingleObject` and cannot receive it.
- Result: tests hang forever after the pytest timeout, eventually killing the xdist worker (INTERNALERROR in xdist).
- **Fix**: Use a bounded adapter wait and handle `subprocess.TimeoutExpired` explicitly. Do not broadly catch every exception and pretend teardown succeeded; preserve the initiating failure and report forced cleanup.
- Also add a 30s deadline to the `adapter_endpoints.check()` loop before the `wait()` call.
- `subprocess.TimeoutExpired` was added in Python 3.3; safe to use everywhere.

### Affected tests
- `test_django_breakpoint_multiproc[launch]` — adapter held port open; `wait()` blocked without timeout
- `test_multiprocessing[...-spawn]` — same hang in child/grandchild session cleanup
- Any test where the adapter takes >30s to close listener ports

## Windows Path Case in pytest-xdist (2026-03-31)

- On Windows, `os.path.abspath()` returns `C:\...` or `c:\...` depending on how Python was invoked.
- Under pytest-xdist, different xdist workers can have different path case for `__file__` (e.g., `C:\` vs `c:\`).
- Tests that compare paths using `==` after `os.path.abspath()` fail under xdist but pass in serial.
- **Fix**: Always wrap with `os.path.normcase()` on BOTH sides: `os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))`.
- In `test_multiproc.py::test_subprocess`, `debugpy.__file__` from the child backchannel vs the test process had different case.

## xdist loadscope KeyError on Worker Replacement (2026-03-31)

- When a pytest-xdist worker crashes and is **replaced** (e.g., gw2 → gw5), xdist's `LoadScopeScheduling` adds the new node via `add_node()` which puts it in `assigned_work` BEFORE `worker_collectionfinish()` fires and adds it to `registered_collections`.
- If `remove_node()` is called for the crashed worker shortly after, it calls `_reschedule()` for every node in `assigned_work`, including the new gw5 that isn't yet in `registered_collections`.
- `_assign_work_unit()` then does `self.registered_collections[node]` → `KeyError` → xdist `INTERNALERROR` → entire test run aborts.
- **Fix**: Add an early guard in `_assign_work_unit()`: `if node not in self.registered_collections: return`. The node will be scheduled by `schedule()` when `worker_collectionfinish` fires.
- Since this is a third-party package bug (pytest-xdist 3.8.0), the fix belongs in `tests/pytest_hooks.py` as a monkey-patch of `_loadscope.LoadScopeScheduling._assign_work_unit`. Use `try/except` to tolerate API changes.

## Flask Test Timeout Under Parallel Load (2026-03-31)

- `test_flask.py` had `pytestmark = pytest.mark.timeout(60)` which overrides the global 120s timeout.
- Under pytest-xdist with 4 workers (`-n4`), the Werkzeug reloader spawns a Flask subprocess that can take **40-50 seconds** to start when all 4 workers are running other I/O-heavy tests simultaneously.
- Only ~10-17 seconds remain for the actual test work after Flask starts → test times out → adapter calls `os._exit(1)` → xdist worker crashes with "node down: Not properly terminated".
- **Fix**: Increase `pytestmark = pytest.mark.timeout(120)` on `test_flask.py` to match the global default.
- If it takes >120s even with 120s, consider `pytest.mark.xdist_group("flask")` to serialize flask tests on one worker, but that slows the run.

## watchdog _invoke() Infinite Hang (2026-03-31)

- In `tests/watchdog/__init__.py`, `_invoke()` sends a command to the watchdog subprocess and blocks on `_stream.read_json()` waiting for the response.
- A daemon "timeout" thread wakes after `WATCHDOG_TIMEOUT = 3` seconds and calls `_dump_worker_log()`, but it has NO mechanism to interrupt the blocking `_stream.read_json()` call.
- This caused "99% hung" full runs: when a test timed out (e.g., gevent), teardown called `watchdog.unregister_spawn()` → `_invoke("unregister_spawn")` → blocked forever because the watchdog subprocess had become unresponsive after the timeout-related process kills.

### Windows-specific: Closing a pipe does NOT interrupt blocking ReadFile()
- On Windows, calling `_stream.close()` (which calls `_writer.close()` and `_reader.close()` on the subprocess pipe) from another thread does NOT interrupt a blocking `readline()` in the reading thread.
- `ReadFile()` on Windows blocking pipes requires `CancelIoEx()` or killing the other end of the pipe (subprocess) to unblock the reader.
- **Fix**: In the timeout callback, call `_process.kill()` BEFORE `_stream.close()`. Killing the subprocess closes the write end of the pipe from the subprocess side, which causes `ReadFile()` in the reading thread to return EOF → `read_json()` raises `NoMoreMessages` → `_invoke()` unblocks.

### Python's nested try/finally/except ordering
- If a `finally` block modifies a variable, the `except` block sees the MODIFIED value:
  ```python
  try:
      try: ...
      finally: x = False   # runs BEFORE except!
  except: if x: ...        # x is always False here
  ```
- Fix: use a flat structure without nested try/finally: capture exception in `exc_info`, then check `timeout.occurred` AFTER the `finally` block runs.
- Current watchdog timeout handling also arbitrates command completion against timeout ownership and latches the first failure. The old pipe-unblocking fix alone is insufficient; see [watchdog regressions](tests/tests/test_watchdog.py).


## stepIn into stdlib requires disabling stdlib fast-path when stepping (2026-04-06)

- The `_handle_line` stdlib fast-path skips stdlib frames when no
  `_pause_requested` or `_breakpoint_requested` is active. But these flags are
  NOT set during a stepIn/stepOver/stepOut. Without checking `has_step(thread)`,
  stepIn into stdlib never fires (the step-over falls through and the user stays
  in user code).
- Fix: add `not tracer._step_manager.has_step(thread)` to the stdlib fast-path
  condition. Use `has_step(thread)` (per-thread), not `is_any_thread_stepping()`
  (global), so only the stepping thread gets full stdlib visibility.
- Note: `thread` is already available before the fast-path from `_this_thread()`.

## Site-packages fast-path: return None (not trace_callback) to suppress all events (2026-04-06)

- In `_handle_call`, returning `None` declines the local trace for that frame
  entirely - no LINE, EXCEPTION, or RETURN events fire. This is the right
  approach for site-packages frames when no breakpoints are set there.
- Returning self._trace_callback would suppress LINE events but still fire
  EXCEPTION events, creating overhead and spurious stops.
- The pre-start site-packages fix (LazyObject / __class__ cell corruption)
  specifically requires returning None to prevent CPython's
  PyFrame_FastToLocals from being called at all on those frames.
- In _handle_line, returning self._trace_callback (not None) is correct:
  we're already IN the frame so we can't uninstall it, we just skip processing.

## test_systemexit[*-uncaught-*] kills xdist workers on Python<3.12 (2026-04-06)

- Each affected `test_systemexit[*-uncaught-*]` test waited 60s then timed out. With 8
  parallel workers, multiple tests hit this simultaneously. After timing out,
  xdist marks the worker as "node down: Not properly terminated" and the worker
  is replaced. This shows as a crash in xdist output.
- The fix was to `pytest.skip()` the unsupported main-thread case early when
  `uncaught=True` and `not hasattr(sys, "monitoring")`. Don't just skip `wait_for_stop` - skip the
  ENTIRE test, otherwise DAP messages leaking across sessions can corrupt
  subsequent tests on the same worker.
- Same pattern for [`test_success_exitcodes`](tests/debugpy/test_exception.py) variants that expect an uncaught
  SystemExit stop.


## Shared DAP capabilities belong in common, not adapter (2026-06-12)

- `Capabilities` (the DAP feature-flag base class) and the `CAPABILITIES` / `EXCEPTION_FILTERS` constants used to live in `adapter/components.py` and `adapter/__init__.py`, but the debuggee-resident `server` imported them — a layer inversion (server → adapter).
- Fix: moved them to `common/capabilities.py`; `adapter/__init__.py` and `adapter/components.py` now re-export for back-compat. `server/adapters.py` imports `from debugpy.common import capabilities`; `server/api.py` computes the adapter dir from `__file__` instead of `import debugpy.adapter`.
- Verify isolation with: import `debugpy.server.adapters` in a fresh interpreter and assert no `debugpy.adapter*` modules ended up in `sys.modules`.

## Test env quirk: pytest_fixtures pyfile fails under Python 3.14 (2026-06-12)

- In the original local environment, `tests/debugpy/server/test_cli.py` failed at fixture setup with `OSError: source code not available` from `inspect.getsourcelines` in `pytest_fixtures.py` (the `pyfile` factory inspects a closure's source). That baseline observation is not a general Python 3.14 incompatibility; current CI supports 3.14. Recheck a historical environment failure on the selected interpreter before treating it as a product limit.
- The original `.venv` and collected paths also pointed at a sibling worktree. Confirm the selected interpreter, imported `debugpy.__file__`, and test paths belong to the intended checkout; do not reuse another worktree's environment without checking its installed package layout.

## Task .2 — Consolidating frame/file classification

- Stdlib/library frame classification was duplicated across `tracing/__init__.py`,
  `exception_handler.py`, and `settrace_engine.py` (three copies of stdlib-root
  computation + prefix-match fast paths). Consolidated into a single owner:
  `server/tracing/frame_classification.py`. All consumers now import from it; the
  package `__init__.py` re-exports the frame predicates for back-compat.
- Behavior was intentionally unified toward the more-correct version (these paths
  are guarded by `is_internal`/raise-mode checks, so user-visible impact is nil):
  `is_stdlib_frame` is now frozen-aware and includes `platstdlib`;
  `is_stdlib_filename` excludes both `site-packages` AND `dist-packages` (handle_raise
  previously only excluded site-packages); `is_library_frame` treats frozen as library.
- After removing the hot-path prefix loops, `import os`/`import sysconfig` became
  orphaned in `exception_handler.py` and `import os` in `settrace_engine.py` — always
  re-grep for `\bos\.`/`sysconfig` usage before deleting module imports.
- Made `_path_under_roots` accept an injectable `normcase` so Windows case-folding
  can be unit-tested on any OS (pass `ntpath.normcase`/`posixpath.normcase`).

## Task .11 — import-linter layer-boundary enforcement

- Added `[tool.importlinter]` to pyproject.toml with two `forbidden` contracts:
  common imports no higher layer (adapter/launcher/server), and server does not
  import the adapter package. Locks in the gains from tasks .1 and .13.
- Wired into the existing `Lint` job in azure-pipelines/pipelines.yaml (installs
  import-linter, runs `PYTHONPATH=src lint-imports`). import-linter needs the
  package importable, so PYTHONPATH=src is required with this src/ layout.
- import-linter (via grimp) builds the import graph by static AST analysis — it
  does NOT execute modules, so optional/runtime-guarded imports are safe to lint.
- CLI gotcha: `python -m importlinter` silently does nothing (exit 0). Use the
  `lint-imports` console script. It exits 1 on a broken contract, 0 when clean.
- Always negative-test an architectural rule: drop a throwaway module that
  violates it, confirm the contract breaks, then remove it.

## Task .6 — Decouple adapter from the launcher package

- adapter/clients.py imported the launcher PACKAGE at module load only to read
  `os.path.dirname(launcher.__file__)` for the default `debugLauncherPath`.
  Replaced with a `_launcher_dir()` helper that derives the sibling directory
  from `__file__` — same pattern as `_adapter_dir()` in server/api.py (task .1).
- The adapter spawns the launcher as a subprocess; that is a runtime relationship
  and should not appear in the static import graph. Removing the import dropped
  the analyzed dependency count 189 -> 188.
- Added a third import-linter contract (adapter must not import launcher) to lock
  the decoupling in. Mirrors how task .1's server->adapter fix is now guarded.

## Task .7 — Delete dead code (common/singleton.py, common/stacks.py)

- Both were debugpy v1 vestiges: singleton.py (Singleton/ThreadSafeSingleton)
  was never subclassed in use; stacks.py was never imported. Removed via git rm.
- Verification: grep across src+tests for `singleton|Singleton` and `stacks`
  found only prose matches (a tracer docstring saying "Singleton that manages
  ...", comments mentioning "call stacks") — no imports.
- egg-info/SOURCES.txt still lists the files but is generated during build, not
  hand-edited; it regenerates without them. Do not manually edit egg-info.

## Task .5 — CONTEXT.md + ADRs

- Added CONTEXT.md (the architectural "map": 4-process topology, package layers,
  enforced import-linter boundary rules, key seams, state locations, test model)
  and docs/adr/ with a README index + 4 MADR-style ADRs: 0001 tracing-engine
  split, 0002 PID injection, 0003 lazy public-API facade, 0004 shared
  capabilities in common (enforced by import-linter).
- CONTEXT.md is the map; LESSONS.md is the field notes; ADRs are immutable
  decisions. Keep them complementary, not overlapping.
- Sourced details from real code (engine.py docstring, inject.py docstring,
  public_api._api decorator) rather than paraphrasing the review, so the docs
  match the implementation.

## Task .10 — server error hierarchy + tighten excepts

- Added `server/errors.py::DebugpyServerError` as the server-domain base; rerooted
  `UnhandledException` and `ReprTooLongError` onto it. `errors.py` imports nothing,
  so it can be imported anywhere in `server/` without cycles.
- Bare `except:` and `except BaseException:` are SEMANTICALLY IDENTICAL in Python
  (bare except already catches BaseException). Converting the 26 bare `except:` in
  server/ to explicit `except BaseException:` is a zero-behavior-change clarity fix.
- Most bare excepts are deliberate best-effort introspection over arbitrary USER
  objects (eval/inspect/repr/safe_repr) whose `__repr__`/`__str__`/`dir()` can raise
  anything. Do NOT add per-failure logging there — it floods the hot variable-view
  path. Leave the swallow; the `except BaseException:` + surrounding context is the
  documentation.
- For silent broad `except Exception: pass/break` in launcher/server, prefer a
  one-line annotation comment over logging when the swallow is intentional
  (finalization cleanup, shutdown channel closed, telemetry best-effort). Did NOT
  widen these to BaseException — that would (wrongly) swallow KeyboardInterrupt/
  SystemExit.

## Task .3 — split tracing/__init__.py (1370 → 90 LOC)

- Split the tracing package God-module into topical submodules: frames.py
  (Source/Thread/StackFrame/SyntheticStackFrame/ExceptionBreakMode/ExceptionInfo),
  stepping.py (Step*/StepInTarget/get_step_in_targets), breakpoints.py
  (Breakpoint/FunctionBreakpoint/Condition/HitCondition/LogMessage). __init__ is
  now a curated re-export with explicit __all__.
- KEY ENABLER: `from __future__ import annotations` makes ALL annotations lazy
  strings, so the only real (module-load-time) cross-references are class
  *inheritance* — which stays within a single submodule (SyntheticStackFrame in
  frames, StepIn/Over/Out in stepping). In-method name lookups resolve at call
  time against the submodule's own top-level imports. This is what makes a
  mechanical slice safe.
- Shared module state (`_cvar`, `_GENERATOR_AND_COROUTINE_FLAGS`,
  `_on_breakpoints_changed`) went into a dependency-light `_state.py` that the
  submodules import, breaking what would otherwise be submodule<->__init__ and
  submodule<->submodule cycles. External `from ...tracing import _cvar` still
  works via __init__ re-export.
- Load order in __init__ matters: _state, frame_classification, frames, stepping,
  breakpoints, THEN tracer (tracer pulls the domain types back out of the package,
  so it must be imported last — same as the original bottom-of-file import).
- Sliced by marker search + asserted an exact-once partition of all 16 classes
  rather than retyping ~1300 lines. Regex `^class Name[(:]` — plain substring
  `class Step` also matches StepInTarget/StepIn/StepOver/StepOut.

## Task -dss — consolidate inline site-packages substring checks

- Replaced 8 inline `"site-packages" in X or "dist-packages" in X` string checks
  (settrace_engine.py x5, exception_handler.py x2, breakpoints.py x3 — counts by
  occurrence) with `frame_classification.is_site_packages_filename(X)`, which is
  the exact same predicate. Single owner = no drift between engines.
- Left the two `path.parts`-based checks in exception_handler.py alone: those test
  Path components, a DIFFERENT (stricter) semantic than substring-in-filename, and
  is_site_packages_frame (the Path/parts variant) takes a frame, not a Path. Don't
  "consolidate" things that only look alike.

## Task .4: extract pure tracing decision logic (engine seam)

- `_should_stop_for_exception` (exception_handler) and the JMC/internal-frame
  exclusion in `check_step_completion` (step_manager) were nearly-pure but only
  reachable via full debug sessions. Extracted both into stateless functions in
  `server/tracing/decisions.py` (`resolve_exception_break_mode`,
  `is_step_landing_excluded`); singletons now gather instance state and delegate.
- Dedup booleans (`is_same_raised`/`is_same_uncaught`) need engine state, so the
  caller computes them and passes them in — keeps the decision function pure.
- New direct unit tests in `tests/tests/test_tracing_decisions.py` (no debuggee).
  Hit-condition was already pure + tested (test_sys_monitoring_hit_condition.py);
  AC's three areas now all have unit tests. Skip module on <3.12 like siblings.

## Task .8: split the Adapter DAP god-class by concern (mixins)

- `server/adapters.py` (1542 LOC) was one `Adapter` class holding ~34 `*_request`
  handlers. DAP dispatch is `getattr(handler_instance, f"{command}_request")`
  (messaging.JsonMessageChannel `_get_handler_for`), so splitting handlers into
  **mixins** preserves dispatch via MRO with zero behaviour change — the lowest
  risk decomposition. Converted the module into a package:
  `_core.py` (session lifecycle, shared state, dispatch wiring, nested
  Capabilities/output-redirect classes) inherits `_BreakpointsHandlers`,
  `_ExecutionControlHandlers`, `_InspectionHandlers`. `__init__.py` re-exports
  only `Adapter` (the sole external symbol).
- Did the split mechanically with an AST script (slice exact source incl.
  comments via `node.lineno`/`end_lineno` + gap-attribution to the following
  node) so handler bodies stay byte-identical — far safer than hand-editing.
- Per-module imports must be precise: ruff `select=["E","F"]` makes F401 fail CI.
  A word-filter over-includes a few; `ruff check --fix` cleaned the leftovers.
  ruff isn't installed by default — `pip install ruff` locally to validate before
  pushing (F821 undefined-name is also in `F`, so a clean ruff run proves the
  mixins reference no names that live only on `_core`).
- Validated end-to-end on 3.14: breakpoints (40), step (3), evaluate (12) all
  pass, exercising each mixin through real DAP sessions; 122 unit tests + 3/3
  import contracts kept.

## Task .12: localize Python-version branching in server/tracing/pycompat.py

- Micro version-checks were scattered across tracing/: `co_qualname` (3.11+) at
  3 sites (tracer ×2, settrace_engine with self/cls reconstruction for 3.10),
  `PyFrame_LocalsToFast` (pre-3.14 f_locals snapshot) in frames.evaluate,
  `dis.Instruction.positions` (3.11+) in stepping, and the 3.12 monitoring-vs-
  settrace engine-selection check in tracer. Gathered all into a stdlib-only
  `pycompat.py` shim (zero debugpy imports → no cycle, safe to import anywhere):
  `MONITORING_AVAILABLE`, `code_qualname(code, frame=None)`,
  `sync_locals_to_frame(frame)`, `instruction_positions(instr, fallback_line)`.
- Extractions must be behaviour-faithful: `code_qualname` returns co_name when
  no frame+no co_qualname (matches old `getattr(code,'co_qualname',co_name)`),
  and reconstructs from self/cls only when a frame is passed (settrace path).
- Watch for downstream uses of a removed local: stepping referenced `positions`
  again 50 lines later (`positions.end_lineno`), so the helper had to return
  end_lineno too (4-tuple), not just the 3 fields in the block I first replaced.
- Removing a module-level version check can orphan its import → F401. frames.py
  lost its only top-level `sys` use; it also had a redundant local `import sys`
  in a method, so I dropped the local and kept the module-level one. Pre-existing
  frames.py lint (CodeType F401, StepInTarget F821 forward-ref) was left as-is —
  confirmed identical to HEAD baseline so no new errors were introduced.

## Task .9: single validated config source for api + cli

- Two parallel config stores existed: `api.py::_config` (full schema, types,
  valid-values, validated in `configure()`) and `cli.py::options.config`
  (a 2-key mirror `{"qt","subProcess"}` with its own coercion in `set_config`).
  The CLI mirror could only configure 2 of the ~9 real properties and would
  reject valid ones ("unknown property"); the qt enum was also not enforced at
  the CLI. Classic drift.
- Fix: extracted the canonical validator `api.parse_config_value(name, value,
  coerce_from_str=False)`. `configure()` delegates to it (pure dict-in path);
  `set_config` delegates with `coerce_from_str=True` (CLI string→type coercion
  happens first, then the same type/enum checks). `_config` + `_config_valid_values`
  are now the single source of truth.
- `cli.options.config` became overrides-only (`{}`), since all defaults/types/
  valid-values live in api now; `main()` still passes it to `debugpy.configure()`.
- Net effect: CLI gains access to every configurable property and the enum
  validation for free, and the two stores can no longer drift.

## Task .16: terminateDebuggee on disconnect (port #1824)

- DAP `disconnect` carries `terminateDebuggee`; debugpy2 advertised no
  `supportTerminateDebuggee` capability and the SERVER ignored the flag for
  attach (the adapter's `sessions._finalize` only kills via the LAUNCHER, so a
  launcher-less attach just forwarded `disconnect{terminateDebuggee}` to the
  server, which resumed instead of exiting → debuggee kept running).
- Fix part 1: add `"supportTerminateDebuggee": True` to `common/capabilities.py`
  CAPABILITIES (use the spec-correct `supportTerminateDebuggee`, NOT upstream's
  typo'd `supportsTerminateDebuggee`).
- Fix part 2: in `server/adapters/_core.py::disconnect_request`, when
  `request("terminateDebuggee", bool, optional=True) is True`, `request.respond({})`
  then `os._exit(0)`. The `is True` check is important — a missing optional DAP
  field arrives as `()` (not None/False), and `() is True` is correctly False.
- Safe to `os._exit(0)` right after `request.respond({})` because messaging
  `_send_message` writes synchronously (`self.stream.write_json` under the channel
  lock) in the receive-thread handler — the response bytes are flushed before exit.
- No need to also `send_event("terminated")` from the server: the adapter's
  `_finalize` already synthesizes the client-facing "terminated" event.
- Harness: `tests/debug/session.py` now stores `self.initialize_response` from the
  `initialize` request so tests can assert advertised capabilities.

## Task .14: invalid __getattribute__ crashes variable inspection (port #1824/#1832)

- An object whose `__getattribute__` (or `__class__`) raises crashed the SERVER
  hard: `inspect_children`, `repr.get_formatter`, and `Value.__getstate__` each did
  `isinstance(value, SomeType)` unguarded. `isinstance()` consults `value.__class__`,
  which routes through the broken `__getattribute__` → RuntimeError. That raised
  during JSON encoding of the `variables` response, the DAP handler couldn't respond,
  and messaging's `_run_handlers` did `os._exit(1)` → whole debuggee gone.
- The crash TELL: pytest prints the session header then dies mid-line with NO
  result dot and exit 1 (empty captured output). That's `os._exit(1)` from a DAP
  handler, not an assertion. Read `Session[*]/debugpy.server-*.log` for the real
  traceback — it pinpointed the exact `isinstance` line each iteration.
- Whack-a-mole: there were THREE unguarded `isinstance(value, ...)` sites; fixing
  one surfaced the next. Grep `isinstance\(self\.value|isinstance\(value` across
  server/ to find them all. `type(value) is X` and `type(value).__name__` are SAFE
  (type-level, bypass instance `__getattribute__`); only `isinstance`/`getattr`/
  `dir`/`repr` on the instance need guarding.
- Fix: wrap each isinstance-dispatch in `try/except BaseException` and fall back to
  the generic path (`ObjectInspector` / `format_object` / no presentation hint) —
  all of which are already attribute-access-safe.
- Test: an object with `__getattribute__` raising for one attr but not others
  (expandable, exercises the getattr-as-exception child path) PLUS a fully-broken
  object (repr + every access raises, not expandable). Keep the breakpoint line
  benign — don't `print()` the broken object or the debuggee crashes after continue.

## Upstream parity: get_cli_options (#1928) and --parent-session-pid (#1920)

- `debugpy.get_cli_options()` (public_api.py) returns a frozen `CliOptions`
  dataclass snapshot of `debugpy.server.cli.options`, or `None` if the CLI entry
  point was never used (mode/target_kind/address all None). Import `cli` lazily
  INSIDE the function so `import debugpy` never eagerly loads `server.cli` (the
  adapter/launcher must not pull in the server). Test asserts
  `'debugpy.server.cli' not in sys.modules` right after `import debugpy`.
- Only launch runners (runners.all_launch) populate cli.options — the launcher
  spawns `python -m debugpy --connect <adapter> <target>`, so a CLI-launched
  debuggee sees mode=="connect"; API-attach debuggees see get_cli_options()==None.
- --parent-session-pid / connect(parent_session_pid=...): the server reports its
  ppid to the adapter in `debugpyServerInfo_request` (adapters/_core.py), and the
  adapter associates subprocesses with a parent Session via that ppid
  (servers._find_parent_session). Override flow: cli Options.parent_session_pid →
  debugpy.connect(parent_session_pid=) → server/api connect → _settrace sets the
  class attr `Adapter.parent_session_pid`; debugpyServerInfo_request emits it as
  ppid when not None, else os.getppid(). Validation: --parent-session-pid requires
  --connect (mirror of --adapter-access-token).
- Integration test launches the child through `/bin/sh -c "python -m debugpy
  --connect ... --parent-session-pid <parent_pid> ... child.py"` so the child is
  NOT a direct OS child of the parent, yet still associates with the parent debug
  session via the override. Use `parent_session.wait_for_next_subprocess()`.
- Pre-existing flake (NOT mine): tests/debugpy/server/test_cli.py::
  test_configure_subProcess[] fails with KeyError 'subProcess' on clean main too —
  the empty-value param expects a default in options["config"], but cli.options
  .config holds only user overrides. Confirm pre-existing by stashing src+tests.

## Upstream parity: IPv6 support (#1896)

- Core in common/sockets.py: get_default_localhost() (tries IPv4 127.0.0.1, falls
  back to ::1), get_address(sock) = getsockname()[:2] (IPv6 getsockname returns a
  4-tuple host,port,flowinfo,scopeid - plain `host,port = getsockname()` raises),
  is_ipv6_host(host)=host.count(":")>1, _new_sock(ipv6) picks AF_INET6/AF_INET,
  create_client(ipv6=False)/create_client_for_host(host). create_server detects
  ipv6 from host; serve() uses get_address + address[:2] in accept.
- EVERY `host, port = listener.getsockname()` must become get_address(listener),
  else IPv6 listeners crash on tuple unpack. Sites: adapter servers.py, clients.py,
  launchers.py, server/api.py endpoints, tests/debug/comms.py + session.py.
- cli.py set_address: parse with rpartition(":") (not partition) and host.strip("[]")
  so "[::1]:5678" and "::1:5678" both work; default host = get_default_localhost().
- Connect side must pick the right family: create_client_for_host(host) at
  server/adapters/_core.py Adapter.connect, launcher/__init__.py, adapter/__main__.py.
- GOTCHA: adapter/clients.py report_sockets had a local var named `sockets` shadowing
  the imported module - rename to `socks` before calling sockets.get_address there.
- Test: parametrize host over ["127.0.0.1", pytest.param("::1", marks=skipif(not
  sockets.can_bind_ipv6_localhost()))] in test_attach.py; add "[::1]:8888" to cli
  address params and make _expected_address use rpartition+strip("[]").

## Upstream parity: stepping in forked process (#1921)

- Upstream pydevd reset thread-local info after fork; debugpy2 has the equivalent
  bug. After os.fork(), the child inherits `Thread._all` (ClassVar dict in
  tracing/frames.py) plus StepManager._steps and tracer per-thread state. The
  child's main thread REUSES the parent's thread ident, so from_python_thread
  matches a STALE parent Thread (stale current_frame/step state) instead of
  creating a fresh one - child can't suspend/step.
- Fix: tracer.reset_for_fork() clears Thread._all (new Thread.clear_all()),
  StepManager.reset(), _threads_allowed_to_run_while_stopped, _stopped_by,
  _pause_requested, _breakpoint_requested, AND sets _started=False. Call it in
  server/subprocess.py _child_after_fork after disabling inherited tracing.
- CRITICAL: must reset _started=False or start() returns early ("already
  registered") and never reinstalls the engine in the child (we disabled it via
  set_events(DEBUGGER_ID,0) at fork) -> breakpoints never hit on the monitoring
  engine. Symptom: settrace engine (py<3.12) passes, monitoring engine (3.12+)
  times out at wait_for_stop.
- monitoring_engine.install() must catch ValueError from use_tool_id: after fork
  the child inherits the parent's tool-id registration, so re-registering raises.
  Reuse it instead of failing.
- Test: tests/debugpy/test_multiproc.py::test_fork_stepping - debuggee os.fork()s,
  child runs a func with @bp/@step markers; attach child_session, set breakpoint,
  hit it, request "next", wait_for_stop("step") at @step. skipif win32 (no fork).

## Upstream parity: justMyCode during stepping (#1786)

- Upstream fix is purely in vendored pydevd sys_monitoring (apply_files_filter
  force_check arg changed from hardcoded True to get_use_libraries_filter()) - no
  behavioral test, and N/A to debugpy2's independent engine.
- debugpy2 already handles JMC stepping correctly via decisions.is_step_landing_
  excluded (skip internal frames always; skip library frames only when JMC on).
  step_manager.check_step_completion reads justMyCode (default True) and delegates.
- Verified the subtle case the upstream bug was about: stepIn with JMC must skip
  stdlib internals but STILL land on user code reached THROUGH a library call
  (callback). Added test_justmycode_step_into_callback: json.dumps({1,2,3},
  default=user_cb) - stepIn from the dumps line lands in user_cb, not in json
  encoder. Passes on both engines; no product change needed.

## Upstream parity: multithreaded stepping 3.12+ (#1798)

- Upstream fix (vendored pydevd sys_monitoring): a thread already in STATE_SUSPEND
  must not process 'return' events - just wait. Prevents spurious stopped events
  from other threads during stepping with steppingResumesAllThreads. N/A to
  debugpy2's independent engine.
- debugpy2 already correct by design: a step is set ONLY on the stepping thread
  (step_manager._steps[thread]); other threads run free but have no step, so they
  can't complete a step. When the stepping thread finishes, it sets _stopped_by
  and emits ONE stopped event; other threads suspend on their next user-code LINE
  event WITHOUT emitting (tracer._trace_line _stopped_by branch). _trace_py_return
  only captures return values, never stops.
- Added regression test_threads.py::test_multithread_stepping_single_stop: worker
  thread runs a busy user-code loop while stepper thread is stepped (next) with
  steppingResumesAllThreads=True; assert exactly 2 stopped events total (bp+step),
  no spurious stops. Only reads the suspended stepping thread's stack (never the
  running worker's), so safe on free-threaded - runs on both py39 + 3.14t.

## Upstream parity: relative remotePath/remoteRoot (#1803)

- Upstream pydevd fix: in _fix_path, paths starting with "." get os.path.realpath()
  so relative remoteRoot resolves to absolute (substring comparisons need it).
- Current `PathMapper` resolves relative **remote** roots against the server cwd,
  not just the literal `"."`. Client roots are now lexical `PureWindowsPath` or
  `PurePosixPath` values, selected independently of the server OS; they must not
  be resolved against the server filesystem. This supersedes the original
  implementation's `Path(local).resolve()` behavior.
- Added unit test test_path_mapping.py::test_remote_root_relative_subdir_resolves
  _to_cwd (remoteRoot="./remote" maps remote cwd/remote/pkg/mod.py <-> local).
- GOTCHA: do NOT add an end-to-end relative-remoteRoot test parametrized over
  targets.all_named - the module-launch target sets cwd separately from PYTHONPATH
  (file's dirname), so a relative remoteRoot pointing into a subdir doesn't line up
  with where -m imports the module from. PathMapper is pure logic; unit-test it in
  tests/tests/test_path_mapping.py instead.

## Upstream parity: close connection after disconnect (#1859)

- Upstream fix: Client.disconnect_request closes self.channel after responding,
  because finalize() deliberately leaves the client channel open ("don't close
  until the client tells us to via disconnect request"). Without it the adapter
  relies on the client closing first -> lingering connection.
- debugpy2 had the SAME bug: disconnect_request responded but never closed the
  client channel. Applied the same fix (self.channel.close() guarded by try/except
  with swallow_exception level="warning") at the end of disconnect_request.
- TEST GOTCHA: an integration test that bypasses the harness's client-side
  auto-close and waits for the adapter to close is UNRELIABLE - in attach_listen
  transports the adapter's writer-close does NOT propagate EOF to the test client
  promptly (observed 89s gap). Wrote a focused unit test instead in
  tests/tests/test_adapter_clients.py: construct Client via __new__, fake
  session(context mgr)/channel/request, call disconnect_request, assert
  channel.closed. Confirmed it fails without the fix.
- The test harness (tests/debug/session.py _process_response) pre-emptively closes
  the channel client-side on the "disconnect" response, which masks adapter-side
  close behavior in integration tests.

## Upstream parity: setVariable respects scope (#1869)

- Upstream bug was pydevd-specific: flat "Globals"-prefixed naming meant
  change_attr_expression had to detect the scope to change the right variable
  when a name existed in both locals and globals.
- debugpy2 is already correct by design: scopes() returns two independent Scope
  containers (eval.Scope) backed by frame.f_locals and frame.f_globals. setVariable
  on a scope's variablesReference does setattr(ScopeObject, name) -> storage[name]
  where storage is the scope's own dict. So no scope confusion is possible.
- Added regression integration test tests/debugpy/test_evaluate.py::
  test_set_variable_respects_scope: a name "x" exists in both a function local and
  module global; setVariable via globals_ref and locals_ref change each
  independently (verified via backchannel after continue). No product change.
- Scope DAP names are lowercase "local"/"global"; select by name not index.

## Upstream parity: debugpy-adapter entrypoint (#1870)

- Ported: added console_scripts entry points in setup.py:
  "debugpy = debugpy.server.cli:main" and
  "debugpy-adapter = debugpy.adapter.__main__:main". debugpy2 previously had NO
  entry_points at all.
- Refactored adapter/__main__.py main(args) -> main(args=None): when called with
  no args (as an entry point) it parses sys.argv itself via _parse_argv. The
  __main__ block now calls main() (was main(_parse_argv(sys.argv))).
- TEST: console_scripts can't be exercised without reinstalling the package
  (entry_points.txt is baked at install time), so tests/tests/test_entry_points.py
  is a unit test: asserts the target callables exist, adapter main() is callable
  with zero args (signature), and setup.py declares both scripts.

## Upstream parity: posix_spawnp subprocess (#1885)

- Upstream pydevd monkey-patches each launch function (posix_spawn, posix_spawnp,
  spawnv...) to INJECT debug CLI args; #1885 added the posix_spawnp variant.
- debugpy2 is architecturally different: subprocess debugging is ENV-BASED. It
  injects a sitecustomize bootstrap onto PYTHONPATH plus DEBUGPY_SUBPROCESS_*
  env vars (src/debugpy/server/api.py _setup_subprocess_environment). The child
  inherits these regardless of which syscall launched it, so posix_spawnp is
  covered for free — no product change needed.
- TEST: tests/debugpy/test_multiproc.py::test_subprocess_posix_spawnp launches a
  child via os.posix_spawnp and asserts it auto-attaches (debugpyAttach event +
  matching subProcessId). Skipped where os.posix_spawnp is unavailable (Windows).

## Upstream parity: 3.14 thread._handle break (#1895)

- Python 3.14 renamed the private Thread._handle (used for liveness via
  _handle.is_done()) to _os_thread_handle. Upstream pydevd accessed _handle
  directly, so 3.14 raised AttributeError and broke thread enumeration. The fix
  added an _os_thread_handle branch.
- The upstream handle-name dependency did not apply to debugpy2. Current
  pruning uses `threading.enumerate()` and `Thread.is_alive()` from a
  tracing-suppressed debugger context. This is not a claim that debugpy2 has no
  private threading dependencies: foreign-thread lookup and Windows injected
  main-thread repair use private registration details and need their own tests.
- TEST: tests/debugpy/test_threads.py::test_threads_request_after_thread_finished
  starts+joins a worker, breaks after, and asserts the 'threads' request succeeds
  and reports the stopped thread. Runs on the free-threaded 3.14 venv in CI,
  exercising the exact path that broke upstream. No product change.

## Upstream parity: attach to process on arm64 Mac (#1917)

- Upstream fix built/repaired the per-architecture native pydevd attach.dylib so
  attach-to-PID worked on arm64 macOS (gdb/lldb-style code injection).
- debugpy2 prefers available `sys.remote_exec` (PEP 768, CPython 3.14+), an
  interpreter-provided, architecture-independent primitive, on **all platforms,
  including Windows**. It avoids an architecture-specific attach helper where
  permitted; native injection remains fallback and can be forced explicitly.
- The original macOS investigation could not run a non-interactive attach under
  its permissions: remote execution required elevation. That is an environment
  observation, not proof that every macOS configuration fails or that current
  remote-exec integration coverage is Linux-only. Respect platform permissions
  and distinguish backend-selection tests from a successful real PID attach.
- Minimal refactor: extracted the transport decision into
  servers._should_use_remote_exec() to create a test seam.
- TEST: [backend-selection regressions](tests/tests/test_attach_pid_path_selection.py)
  cover darwin/linux/win32 preference, forced native injection, unavailable remote
  execution, Windows effective PIDs, and fallback diagnostics. These pin selection,
  not native execution on every platform.

## Upstream parity: suppress unclosed-socket warning on exit (#1826)

- Upstream pydevd leaked the client socket at interpreter shutdown, producing a
  ResourceWarning; the fix stored _client_socket and closed it in dispose.
- debugpy2 is N/A: it already closes its adapter connection cleanly (own
  messaging layer), so a normally-exiting debuggee emits no unclosed-socket
  ResourceWarning.
- TEST: tests/debugpy/test_shutdown.py::test_no_unclosed_socket_warning_on_exit
  runs the debuggee with PYTHONDEVMODE=1 (surfaces ResourceWarnings) over the
  attach-socket runners (debuggee is a direct subprocess with piped stderr, so
  session.captured_stderr() works — NOT launch/internalConsole, where stderr
  flows through DAP output events and captured_stderr asserts "not captured").
  Asserts no "ResourceWarning ... socket" in stderr. Verified the detector has
  teeth (an intentionally-leaked socket under -X dev does emit the warning).

## Upstream parity: include py.typed in package (#1960)

- PEP 561: shipped an empty src/debugpy/py.typed marker + declared "py.typed" in
  setup.py package_data["debugpy"] so type checkers honor debugpy's inline types.
- debugpy2 had neither; added both (matches upstream).
- TEST: tests/tests/test_packaging.py asserts the marker file exists and that
  setup.py declares py.typed (can't build a wheel in-test, so verify source +
  packaging declaration).

## Upstream parity: document --adapter-access-token (#1927)

- debugpy2 already implemented --adapter-access-token (set_arg) but it was (a)
  absent from the cli.HELP usage docstring and (b) grouped under a "used
  internally" comment. Upstream #1927 promotes it to a documented end-user
  switch. Added it to the usage text and dropped the internal-only comment.
- TEST: tests/debugpy/server/test_cli.py::test_adapter_access_token_documented_in_usage
  asserts "--adapter-access-token" appears in cli.HELP.

## Upstream parity: native build hardening flags (#1947 #1889 #1856)

- Upstream added gcc/binskim hardening to pydevd's native attach compile scripts:
  Linux -O2 -D_FORTIFY_SOURCE=2 -fstack-protector-strong; mac/manylinux
  -D_FORTIFY_SOURCE=2; Windows /guard:cf + /DYNAMICBASE (Control Flow Guard + ASLR).
- debugpy2 has its OWN injection build scripts (src/debugpy/server/injection/).
  Linux/mac scripts already carried the flags; the Windows build_dlls.bat did NOT
  have /guard:cf or /DYNAMICBASE -> added them (CFLAGS + a /link LDFLAGS).
- TEST: tests/tests/test_packaging.py string-asserts each build script carries its
  hardening flags (can't run MSVC/gcc cross-platform in CI, so guard the flags).

## j4w gh-2016: foreign-thread _DummyThread shutdown noise

- Calling threading.current_thread() on a thread created outside threading
  (C ext / _thread.start_new_thread) materializes a _DummyThread whose
  _DeleteDummyThreadOnDel.__del__ prints a benign TypeError at interp shutdown
  on 3.13+. The tracer hit this on every traced foreign thread.
- FIX: frames._current_python_thread() resolves the current thread via
  threading._active.get(get_ident()) and returns a lightweight _ForeignThread
  stand-in (ident+name only) instead of forcing _DummyThread creation. Thread
  only needs .ident/.name. Placeholder upgrade path extended to _ForeignThread.
  tracer._this_thread now passes None (was current_thread()).
- TEST: tests/tests/test_foreign_thread.py - asserts no _DummyThread lands in
  threading._active for a _thread-created worker (teeth: regressing to
  current_thread() repopulates _active with a _DummyThread).

## j4w gh-1499: __file__ must be absolute for a relative program path

- CPython sets __main__.__file__ to an ABSOLUTE path even when the script is
  launched with a relative path (bpo-20443, 3.9+). debugpy2's run_file() passed
  the as-given (relative) target to runpy.run_path, so __file__ stayed relative
  and broke user code doing os.path.dirname(__file__) joins.
- FIX: server/cli.py run_file() computes run_target = os.path.abspath(target)
  when os.path.isfile(target), then runpy.run_path(run_target). sys.argv[0] is
  still set to the as-given target (CPython parity - argv[0] is NOT abspath'd).
- TEST: test_run.py::test_run_relative_path_file_is_absolute - debuggee sends
  __file__ over backchannel; asserts os.path.isabs and abspath-equality. RED
  without the fix (relative path), GREEN with it.

## j4w category .2 (breakpoints): debugpy2 immune-by-design patterns

- Many upstream breakpoint bugs are pydevd-internal and N/A to debugpy2:
  - No DONT_TRACE basename blocklist -> user io.py/code.py shadowing stdlib is
    traced normally (gh-1887). tracer.py traces any file that has breakpoints.
  - threading.settrace is installed alongside sys.settrace -> threads started
    after attach are traced (gh-1963). sys.monitoring is process-global on 3.12+.
  - No .zip path rewriting; no compiled cython/frame-eval engine (gh-1964/1041).
  - Env-based subprocess debugging (no argv[0] is-python check) covers shebang
    scripts and module launches (gh-1929).
- Confirm immunity with a regression test rather than a code change; only write
  product fixes for genuine debugpy2 defects (like gh-1499).

## Serialization must tolerate synthetic/invalidated frames (debugpy2-agentic-5bj)

- BUG: Scope.__getstate__ (server/eval.py) did `self.frame.python_frame.f_code`
  unconditionally for the "local" scope (gh-1085 source/line range). Template
  breakpoints (Django/Jinja) use SyntheticStackFrame whose python_frame is always
  None -> AttributeError during DAP `scopes` serialization. The unhandled
  exception killed the server message handler and dropped the adapter<->server
  channel, surfacing as "Server[1] disconnected unexpectedly" and failing all
  *_breakpoint_no_multiproc[*-template] flask/django tests. Deterministic, not flaky.
- FIX: guard `python_frame is None`; fall back to frame.source()/frame.line
  (SyntheticStackFrame overrides both). source/line/endLine are optional DAP fields.
- LESSON: any __getstate__/DAP serializer that touches a frame's Python code object
  must handle python_frame is None (synthetic template frames AND frames invalidated
  on resume). A crash there is catastrophic - it tears down the whole session.
- REPRO NOTE: the original local run covered this serializer through Flask;
  its Django 6 / CPython 3.14 hang was not diagnosed and is not a support limit.
  Current [framework stepping coverage](tests/debugpy/test_template_step.py)
  exercises both integrations. A shared serializer proof does not replace
  framework-specific acceptance coverage.
