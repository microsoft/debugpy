# Debugger evaluation and top-level await

Watch expressions and debug-console expressions can explicitly await asynchronous
work:

```python
await helper(value)
```

The request returns the completed value, not an unevaluated coroutine. Debug-console
statements can also assign awaited results:

```python
answer = await helper(value)
```

Names resolve against the selected frame, with locals taking precedence over
globals, including in comprehensions. Statements retain the existing frame-local
write-back behavior; assignments that execute before a later exception are also
written back. Module-frame assignments update that module's globals. Awaited
expressions entered in the console still return their value.

Without a selected frame, evaluation uses the active `__main__` module's globals.
Console imports and assignments persist there across requests, including
assignments made before an error. This preserves the existing no-frame console
behavior. Evaluation does not select an arbitrary paused frame or use its locals.

## Selected-frame execution context

Synchronous evaluation runs on the suspended application thread that owns the
selected frame. Watches, console statements, `setExpression`, and frame-associated
`setVariable` therefore observe that thread's identity, `threading.local()` state,
active `ContextVar` values, and thread-bound resources such as SQLite connections.
Result formatting, including application `__repr__` methods, runs there too.
Selecting an older frame changes the namespace, not the thread's currently active
context; historical exception or coroutine contexts are not reconstructed.

Requests are queued without resuming normal application execution or emitting
additional stopped/continued events. An unavailable or stale suspended frame is an
error, not a reason to evaluate on a debugger thread. Resume, stepping, and
disconnect discard queued work and reject results from the retired stop/session.
Already-running evaluation must finish before its application thread can continue;
these operations do not interrupt arbitrary Python or native code.

### Opt-in breakpoints during Debug Console evaluation

By default, tracing is suspended during all evaluations so expressions do not
trigger breakpoints. Setting `"debugConsoleBreakpoints": true` in a launch or
attach configuration enables re-entrant tracing for synchronous selected-frame
evaluations with `context == "repl"`. Watch, hover, clipboard, no-frame,
top-level `await`, and post-evaluation result formatting (including `__repr__`
and custom formatters) remain untraced.

When an opted-in evaluation hits an inner stop (breakpoint, `breakpoint()`,
exception stop, or step), debugpy preserves the outer stop and its frames on a
per-thread evaluation-scope stack. Continuing or stepping during the inner stop
resumes only that inner evaluation and does not release peer threads parked at
the outer stop (even when `steppingResumesAllThreads` is enabled). Recursive
Debug Console evaluations can nest further inner stops. Once the evaluation
finishes (normally or via an exception), debugpy restores the outer stop, formats
the result with tracing suspended, sends the `evaluate` response, and—if an inner
stop occurred—emits a restored `stopped` event for the outer stop. Disconnecting
releases both inner and outer stops and resets `"debugConsoleBreakpoints"` to
`false`.

## Event loops and supported work

Explicit top-level await executes synchronously from the debugger client's point
of view, on a debugger-owned thread with a fresh asyncio event loop. This also
works when the application is paused inside an already-running event loop. The
debugger never recursively runs that loop. Unlike synchronous selected-frame
evaluation, the awaited code does not execute on the application's thread or event
loop.

Self-contained coroutines that create compatible work on the evaluation loop are
supported. A pending Future or Task belonging to another loop is rejected with a
`RuntimeError` explaining the debugger-owned-loop boundary, including when a
coroutine or evaluation-created task indirectly awaits it. The application-owned
object is not cancelled or migrated, and remains usable by the application.
Loop-bound synchronization objects, streams, and other objects can likewise fail
with asyncio's loop-affinity diagnostic. Already-completed Futures and operations
that require no work on the other loop can return normally. These cases are not a
promise of universal support for arbitrary application-loop-bound objects.

Only code compiled as asynchronous evaluation takes this path. An ordinary
expression such as `helper(value)` still returns its coroutine object without
implicitly awaiting or scheduling it. Errors before or after suspension use the
normal evaluation diagnostics. A runtime `SyntaxError` is reported once, not
re-executed as a console statement.

## Output, tracing, and lifetime

Evaluation stdout and stderr use the normal debugger output-capture settings.
Owned evaluation and default-executor workers do not trigger ordinary user
breakpoints or steps. On completion, the debugger finalizes evaluation-created
tasks and asynchronous generators, shuts down the default executor, closes the
loop, and joins its helper thread. Work deliberately created outside those owned
resources is still the application's responsibility.

The existing selected-frame `DEBUGPY_UNBLOCK_THREADS_TIMEOUT` behavior also wraps
awaited evaluation: other application threads can be temporarily resumed to
satisfy a wait, then re-suspended. The hidden timer starts when queued evaluation
actually begins and cannot affect a later stop or session. Concurrent evaluations
retain their own unblocking lifetimes. No-frame evaluation has no selected thread
to exclude from that operation. This setting is not a general evaluation deadline
or cancellation mechanism. Arbitrary synchronous blocking code,
cancellation-resistant coroutines, or work waiting on the selected application's
own paused thread can still prevent evaluation from completing.
