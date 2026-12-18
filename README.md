# debugpy - a debugger for Python

A from-scratch implementation of the [Debug Adapter Protocol](https://microsoft.github.io/debug-adapter-protocol/) for Python 3.10+, using [`sys.monitoring`](https://docs.python.org/3/library/sys.monitoring.html) (PEP 669) on Python 3.12+ for efficient, low-overhead debugging, with a `sys.settrace` fallback for Python 3.10–3.11.

[![CI](https://github.com/microsoft/debugpy/actions/workflows/ci.yml/badge.svg)](https://github.com/microsoft/debugpy/actions/workflows/ci.yml)
[![GitHub](https://img.shields.io/badge/license-MIT-brightgreen.svg)](LICENSE)

> **Note:** This repository (`microsoft/debugpy`) contains debugpy v2, a ground-up
> rewrite. The Python package and CLI module are still named `debugpy`. It requires
> **Python 3.10 or later** and uses `sys.monitoring` (3.12+) or `sys.settrace`
> (3.10–3.11) for tracing. It is not a drop-in replacement for debugpy v1.

## Supported Python Versions

| Version | Status | Tracing Engine |
|---------|--------|----------------|
| Python 3.10 | ✅ Supported | sys.settrace |
| Python 3.11 | ✅ Supported | sys.settrace |
| Python 3.12 | ✅ Fully supported | sys.monitoring |
| Python 3.13 | ✅ Fully supported | sys.monitoring |
| Python 3.14 | ✅ Fully supported | sys.monitoring |
| Python 3.14t (free-threaded) | ✅ Supported | sys.monitoring |
| Python 3.15 | 🧪 Pre-release support | sys.monitoring |
| Python 3.15t (free-threaded) | 🧪 Pre-release support | sys.monitoring |
| Python < 3.10 | ❌ Not supported |

Free-threaded builds skip gevent integration coverage because gevent does not
support free-threaded Python.

## Supported Features

### Debug Modes

| Feature | Status | Notes |
|---------|--------|-------|
| Launch (script or module) | ✅ | `-m debugpy --listen ... myfile.py` or `-m mymodule` |
| Launch an installed console script | ✅ | DAP `consoleScript` target |
| Attach via socket (listen) | ✅ | Debuggee calls `debugpy.listen()`, client connects |
| Attach via socket (connect) | ✅ | Debuggee calls `debugpy.connect()` to connect to a listening adapter |
| Attach to PID | ✅ | Inject debugger into a running process by PID |
| Run in terminal | ✅ | DAP `runInTerminal` for integrated/external terminals (`terminalLaunchTimeout` / `DEBUGPY_TERMINAL_SPAWN_TIMEOUT`) |

To launch a console script by name, use a DAP configuration such as
`{"request": "launch", "consoleScript": "my-tool", "args": ["--verbose"]}`.
The selected Python resolves the name from installed `console_scripts` entry
points, not from `PATH`. Use exactly one of `program`, `module`, `code`, or
`consoleScript`. The callable sees the script name in `sys.argv[0]` and the
configured arguments after it. This also applies to `noDebug` launches. If the
name is missing or ambiguous, the debuggee reports an error and exits without
calling an entry point. In a debug launch, `stopOnEntry` pauses in the selected
entry point's module as it loads, or in the callable if the module is already
loaded.

Terminal launches (`integratedTerminal` and `externalTerminal`) wait up to 180
seconds by default for the launcher to connect so slow shell initialization does
not abort startup, while still failing fast if `runInTerminal` errors, the
reported terminal/launcher process exits, or the client cancels/disconnects.
Clients supporting progress reporting receive a cancellable `progressStart`
notification after `DEBUGPY_PROCESS_SPAWN_TIMEOUT` (default 15 seconds) and can
abort with DAP `cancel`. Override the terminal timeout per configuration with
`terminalLaunchTimeout` (seconds, `0` disables the deadline) or globally with
`DEBUGPY_TERMINAL_SPAWN_TIMEOUT` (falls back to an explicit
`DEBUGPY_PROCESS_SPAWN_TIMEOUT` when unset).

With `console: "externalTerminal"` and `redirectOutput: true` on Windows, a
form feed on stdout clears the native console screen, including when emitted
by `cls`. The DAP output event still includes the form feed. Other output
destinations are unchanged.

`python -m debugpy --listen` and out-of-process `debugpy.listen()` use
`DEBUGPY_PROCESS_SPAWN_TIMEOUT` for the adapter startup handshake (15 seconds
by default; `0` disables the timeout).

CLI socket-attach sessions (`python -m debugpy --listen` or `--connect`) report
one DAP `exited` event before `terminated` when the entry point finishes normally,
raises `SystemExit` with no code, a signed 32-bit integer, or a non-integer code,
or raises another unhandled exception. Status is reported during Python shutdown,
after non-daemon threads and `atexit` handlers registered while the target runs.
Startup handlers registered earlier, such as by `sitecustomize.py`, run later
under `atexit`'s LIFO ordering and can emit output after `exited` but before
`terminated`. Launch sessions continue to use the launcher's observed process
status.

API attachment, PID injection, and automatic subprocess attachment do not own
the Python entry point and cannot portably obtain the final process status.
These sessions may report `terminated` without `exited`. The same limitation
applies after detaching, when `os._exit()` or an external kill bypasses shutdown,
and for CLI `KeyboardInterrupt` or out-of-range integer `SystemExit` codes whose
status depends on the interpreter/platform. No zero exit code is fabricated.
Errors in the interpreter's final stream flush can also change the process
status after Python exit handlers have run.

### Breakpoints

| Feature | Status | Notes |
|---------|--------|-------|
| Line breakpoints | ✅ | Relocates non-executable lines by default; opt out with `adjustBreakpointLines` or `adjustLine` |
| Column breakpoints | ✅ | Python 3.11+ with detailed source positions |
| Breakpoint locations | ✅ | Read-only `breakpointLocations` for file-backed Python |
| Conditional breakpoints | ✅ | Arbitrary Python expressions |
| Hit count breakpoints | ✅ | `=N`, `>=N`, `%N` (every Nth hit) |
| Logpoints | ✅ | Log messages with `{expression}` interpolation |
| Function breakpoints | ✅ | Break on function entry by name |
| Exception breakpoints | ✅ | Raised, uncaught, and user-unhandled filters |
| Data breakpoints | ✅ | Local-variable and module-global writes on CPython 3.12-3.15 with sys.monitoring, including 3.14t and 3.15t |

Data breakpoints watch either a named local in one live, ordinary Python
function call or an existing module-global binding in a module's global
namespace. Set one from the Locals or Globals scope while a thread is stopped
(at module top level, Locals and Globals both refer to the module-global
binding). The debugger stops before a supported assignment instruction executes,
even if it writes the same value. Conditions see the old value, and hit counts
include same-value assignments. A local watch survives resumes of that call and
ends when the call returns or unwinds, its thread exits, or the session ends. A
module-global watch stops on `STORE_GLOBAL` and module-scope `STORE_NAME`
assignments targeting that module's globals dictionary across functions,
resumes, and threads; it survives call returns and thread exits and remains
valid until cleared or the session ends (or the process forks).

A watch follows the lexical binding, not the referenced object. Reads, deletes,
mutations through aliases, attribute assignments (`module.x = ...`), dictionary
item writes (`globals()["x"] = ...`), `from module import *` updates, debugger
or native writes, closure cells, class-body locals, and generator or coroutine
locals are not supported (Globals scope watches can still be created from
module, class, generator, or coroutine frames). Nor are locals whose slots are
reused by inlined comprehensions. Python 3.10-3.11 and sessions using the
sys.settrace backend do not offer this feature.

An enabled local watch enables instruction callbacks for its function's code, so
other invocations of that function incur tracing overhead but cannot trigger the
watch. An enabled module-global watch enables `PY_START`, `PY_RESUME`, and
`PY_THROW` discovery plus instruction callbacks on non-excluded code objects
containing `STORE_GLOBAL` or `STORE_NAME` for the watched name (on free-threaded
builds without live-code snapshots, such as CPython 3.14.0t-3.14.7t or after a
snapshot failure, it falls back to global instruction callbacks while active).
Clearing the last watch removes those callbacks unless stepping or column
breakpoints still need them. Live local watch IDs also need return and unwind
tracking; on CPython 3.12-3.14 the unwind event is process-wide.

`breakpointLocations` lists executable positions whose starts are within the
requested line and column bounds of a `.py` or `.pyw` source. The request uses
the client's line and UTF-16 column numbering and reports line-only positions
where detailed columns are unavailable. Clients can pass a returned position
directly to `setBreakpoints`. Discovery does not change set breakpoints, and
ranges with no executable positions return an empty list.

By default, Python line breakpoints on non-executable lines (such as comments
or blank lines) relocate to a nearby executable line. To require exact
executable lines instead, set `"adjustBreakpointLines": false` in the `launch`
or `attach` configuration (defaults to `true`), or pass `"adjustLine": false`
on individual `SourceBreakpoint` entries in `setBreakpoints` (when present,
`adjustLine` overrides `adjustBreakpointLines` for that breakpoint). In
exact-line mode, non-executable or unanalyzable lines are returned as
unverified at the requested line and do not stop on neighboring statements;
column and template breakpoints never relocate lines.

### Execution Control

| Feature | Status | Notes |
|---------|--------|-------|
| Continue | ✅ | |
| Step over | ✅ | |
| Step into | ✅ | With step-in targets for call site selection |
| Step out | ✅ | |
| Goto | ✅ | Set next statement (jump to line) |
| Pause | ✅ | |
| Terminate | ✅ | |
| Disconnect | ✅ | |
| Stepping resumes all threads | ✅ | Configurable per session |

Launch and attach configurations accept `onTerminate: "KeyboardInterrupt"` to
make the first DAP `terminate` request deliver SIGINT to the main Python thread,
including when execution is stopped at a breakpoint. This runs the application's
normal SIGINT handler (`KeyboardInterrupt` by default), allowing `except` and
`finally` cleanup. Breakpoints, stepping, inspection, and captured output remain
available if the application catches the interruption or handles/ignores SIGINT
without exiting. A second `terminate` request forcefully stops the process;
`disconnect` with `terminateDebuggee: true` is always forceful. There is no
automatic timeout or escalation.

Omitting `onTerminate`, or setting it to `"kill"`, preserves forceful Stop.
On POSIX debug launches, `onTerminate: "SIGTERM"` instead sends SIGTERM to
the launched debuggee (not its process group). The application's SIGTERM
handler can clean up and choose an exit status. If it handles or ignores the
signal without exiting, a second Stop is forceful. Windows, attach requests,
and `noDebug` launches reject `"SIGTERM"`; automatically attached subprocesses
do not inherit it. Other values are rejected.

Graceful Stop requires CPython and the native helper built for that interpreter.
`"KeyboardInterrupt"` does not apply to `noDebug` launches. Signal delivery is
deferred until the interpreter can deliver it outside debugger callbacks, not
necessarily at the stopped source line. Blocking native code can delay delivery
indefinitely. Detaching cancels pending delivery, and reattachment starts with a
fresh policy and escalation state.

`stepIn`, `next`, and `stepOut` accept `line`, `statement`, and `instruction`
granularity. The default is `line`; `statement` deliberately has the same
semantics as `line`. `instruction` stops before the next eligible Python bytecode
instruction: step-over skips callees and step-out waits until the current frame
is no longer on the stack. Just My Code and internal-frame exclusions still
apply. These are Python bytecode steps, not native machine-instruction steps.

Column breakpoints use one-based UTF-16 columns. A requested column resolves to
the narrowest executable source range containing it, or the next executable
range on that line; the response reports the resolved column and end column.
Each range binds to its first instruction in each code object. Conditions,
hit counts, and log messages apply to that location independently of other
breakpoints on the line. Templates, Python 3.10, and code compiled without
detailed positions return an unverified column breakpoint with an explanation
instead of silently treating it as a line breakpoint.

Instruction events are never enabled globally: they are enabled locally for
code with column breakpoints, or while an instruction step is pending, and
removed when no longer needed. Ordinary line debugging does not enable them.

### Code Reload

Launch and attach support opt-in `autoReload` for supported function/method
body edits in the same process and session, including retained references and
existing instances. It does not re-run module initialization or migrate active
frames. See [configuration, supported edits, and reload limits](docs/auto-reload.md).

### Inspection

| Feature | Status | Notes |
|---------|--------|-------|
| Local and global variables | ✅ | |
| Structured/nested variables | ✅ | Dicts, lists, objects expanded lazily; optional sorted dict keys (`dictKeyOrder`), tensor metadata ordering (`prioritizeTensorMetadata`), and `variablePresentation` (`showLength`, `showObjectAddress`) |
| Indexed variables (paging) | ✅ | Large collections paged for performance |
| Variable modification | ✅ | `setVariable` and `setExpression` |
| Watch expressions | ✅ | |
| Hover evaluation | ✅ | |
| Debug console (REPL) | ✅ | Execute statements, not just expressions |
| Private-attribute reads | ✅ | [Simple selected-method receiver expressions](#private-attribute-expressions) |
| Top-level `await` in evaluation | ✅ | [Debugger-owned loop and compatibility limits](docs/evaluation.md) |
| Completions | ✅ | Tab completion in debug console |
| Stack traces | ✅ | With format options |
| Modules | ✅ | List loaded modules with file paths and versions |
| Source references | ✅ | Retrieve and set breakpoints in unmapped files and available in-memory Python |
| Loaded sources | ✅ | Enumerate observed sources and refresh source availability |

Collection inspection dispatches on `collections.abc.Mapping` and `Iterable`.
Mappings expose their keys and values; sequences expose indexable children.
Finite non-indexable collections, including sets and dictionary views, expose
their elements as read-only children. Their evaluation expressions use
`list(value)[index]`; unsized iterables do not advertise an evaluation expression.
Immutable mappings and sequences remain read-only as well; `memoryview` children
are editable only when the view is writable.

#### Dictionary key ordering

Launch and attach configurations accept `"dictKeyOrder"` with values
`"insertion"` (default) or `"sorted"`. Omitting it, or setting it to
`"insertion"`, preserves Python's native insertion order when expanding
mappings in `variables` requests. Other values are rejected.

Setting `"dictKeyOrder": "sorted"` orders mapping keys deterministically across
all pages of a paused container without evaluating user comparison methods
(`__lt__`, `__le__`, `__gt__`, `__ge__`, or `__eq__`). Mixed keys are grouped
by exact built-in type (`None`, exact `bool`/`int`/`float` with `NaN` last,
exact `str` in case-sensitive order, exact `bytes`, exact `tuple` recursively
up to a depth limit, then all other types by bounded representation and type
name) and tie-broken by insertion index. Child values and `evaluateName`
expressions continue to target the original keys. Dict summary previews
(`repr`) and Python runtime order are unchanged. Disconnect resets the session
option to `"insertion"` so reattaching uses the new session's configuration.

#### Tensor metadata ordering

Launch and attach configurations accept `"prioritizeTensorMetadata"` as a
boolean (default `false`). Non-boolean values are rejected.

When `"prioritizeTensorMetadata": true`, expanding a tensor or n-dimensional
array in `variables` requests (such as PyTorch `Tensor`, NumPy `ndarray`,
TensorFlow `Tensor`, JAX `Array`, CuPy `ndarray`, MLX `array`, or Array API
objects with non-callable `shape` and `dtype` attributes) places available
high-value metadata (`shape`, `dtype`, `device`, `ndim`, `requires_grad`,
`grad_fn`, `size`, `strides`) before grouped containers, indexed element
values, and remaining attributes. Indexed-only `variables` requests
(`"filter": "indexed"`) continue to return only indexed children. Custom
variable inspectors and pandas objects keep their dedicated layouts. Disconnect
resets the option to `false` so reattaching uses the new session's
configuration.

#### Variable presentation (`showLength` and `showObjectAddress`)

Launch and attach configurations accept `"variablePresentation"` as an object.
In addition to member grouping categories (`all`, `special`, `protected`,
`class`, `function`), it supports two opt-in boolean controls (both default to
`true`; non-boolean values are rejected):

- `"showLength": false` omits synthetic `len()` children when expanding sized
  containers (lists, dicts, tuples, sets, NumPy arrays, pandas objects, and
  custom sized objects) without losing indexed items, mapping entries, or
  attributes.
- `"showObjectAddress": false` omits the `at 0x...` hexadecimal memory address
  from values whose type inherits Python's default `object.__repr__`, formatting
  them as `<module.QualName object>` (or `<QualName object>` for built-ins) in
  `variables`, `evaluate`, `setVariable`, and `setExpression` responses.
  User-defined `__repr__` implementations (even if their output contains
  `at 0x...`) and registered custom variable formatters are never rewritten.
  The Debug Console uses the default renderer instead of Rich when this
  option is `false`, so it can also hide addresses inside containers.

Both controls work independently and are not affected by `"all"`. An attach
session can override `variablePresentation` defaults supplied before startup
through `debugpy.configure()`. Disconnect discards the session overrides, not
the startup defaults.

#### Read-only bytes memory

Clients declaring `supportsMemoryReferences` can obtain a `memoryReference`
for exact built-in `bytes` values in a suspended Python frame, including empty
values. Variables, evaluation, and assignment results use the same contract.
Subclasses, mutable buffers, arbitrary objects, frame-less evaluation, synthetic
frames, and running-thread snapshots do not receive memory references.

`readMemory` reads only the captured payload, never an object header or native
process address. Requests accept an integer byte offset and a count from 0 to
65,536. A read extending beyond the finite payload returns the available bytes
and reports the remaining requested bytes as `unreadableBytes`; no zero bytes
are invented. A real zero byte in the payload remains readable data. Empty
payloads and reads at or beyond the end return empty data with the entire
positive count unreadable. A negative offset returns an unreadable prefix
without shifting later data under the earlier address.

References denote captured immutable values, not variable names. They expire
when their owning frame/thread resumes or is temporarily unblocked; references
for still-suspended peers remain valid. Disconnect, reattachment, and subprocess
session setup retire the previous session's references. Unknown or expired
references fail, including for zero-count reads. Response addresses are virtual
byte-position labels, not pointers, and cannot be used as input references.

Retention is limited to 512 live records and 32 MiB of payload per session.
Over-budget values omit the optional reference and log a rate-limited diagnostic;
existing live references are not silently evicted. Reading does not enable
memory writes, instruction references, or disassembly.

#### Private-attribute expressions

In a selected instance or class method, expressions such as `self.__value` and
`cls.__value` can read the class's name-mangled attribute. The defining class
determines the name, including for inherited methods and class names with leading
underscores. Renamed receiver parameters work too. Normal evaluation always runs
first: a literal `__value` attribute takes precedence, and special names such as
`__class__` keep their normal meaning.

The fallback supports only one attribute access on the method's receiver. It does
not rewrite aliases, chains, calls, static methods, nested functions, uncertain
decorated or transplanted methods, or frame-less and template evaluations. Getter
failures remain errors; custom attribute hooks disable the fallback. This read
convenience applies to watches, hover, and expression-form Debug Console input.
Assignments and "Set Value" do not redirect to private storage: use an explicit
mangled name such as `self._Example__value` when writing that attribute.

#### Pandas variables

DataFrame previews show shape, column labels, and labeled rows. Series previews
include shape, name, dtype, and index-labeled values. Variables, Watch, and hover
sample at most 10 rows and 10 columns, with `...` for omitted data, and respect
the debugger's character limit. Explicit REPL and clipboard evaluations can
stream more data within their character limit. Rendering is independent of
pandas display options and never changes those options or converts the entire
object to an array or string.

Expanding a DataFrame exposes its columns as Series; expanding a Series exposes
its scalar values. Names include the ordinal position and the column/index
label, so duplicate labels remain distinct. Child expressions use positional
`.iloc` access, including for integer labels and MultiIndex. Index objects also
expand positionally, keeping axis metadata safe to inspect. Named children
provide shape, size, index/columns, dtype/dtypes, and Series name as applicable;
extension dtypes are summarized by name without rendering their category
vocabularies. Arbitrary properties such as `T` and `style` are not evaluated.

Pandas inspection children are read-only in `setVariable`. Deliberate changes
can still be made through an explicit expression, for example
`df.iloc[0, 0] = 42` in the Debug Console. pandas remains optional: debugpy does
not import it or require it in applications that do not use it.

### Exception Handling

| Feature | Status | Notes |
|---------|--------|-------|
| Break on raised exceptions | ✅ | |
| Conditional raised exceptions | ✅ | Python expressions through `filterOptions` |
| Break on uncaught exceptions | ✅ | |
| Break on user-unhandled | ✅ | Exceptions escaping user code into frameworks |
| Per-exception filtering | ✅ | Per-type break modes through `exceptionOptions` |
| Exception info | ✅ | Type, message, and stack trace |
| SystemExit handling | ✅ | Exit-code and inclusive-range filtering |

`setExceptionBreakpoints` returns per-entry `Breakpoint` verification details in
request order: `filters`, `filterOptions`, then `exceptionOptions`. Nonempty
`exceptionOptions` take precedence over `filters` and `filterOptions`; ignored
filters are reported as unverified. Negated or hierarchical exception paths,
type-specific paths with no names, and settings overridden by other options are
also reported as unverified, while preserving existing non-negated, name-based
matching.

Only the `raised` filter supports a `filterOptions` entry. Its optional
`condition` is a Python expression evaluated in the raising frame, not in
callers as the exception propagates. An omitted or empty condition selects all
raised exceptions. For example, use `filters: []` with
`filterOptions: [{"filterId": "raised", "condition": "should_break"}]`.
Any matching condition can trigger a stop; selecting `raised` unconditionally
does not require a match. Invalid condition syntax or unsupported filter options
are reported as unverified, and a condition that fails at runtime does not
trigger a stop. Invalid IDs in `filters`, invalid break modes, and malformed
typed entries remain request errors.

Launch and attach configurations support `breakOnSystemExit`, an additional
filter on exception breakpoints:

```json
{
    "breakOnSystemExit": [2, 7, {"from": 10, "to": 20}, null]
}
```

This selects codes `2`, `7`, `10` through `20` inclusive, and `SystemExit(None)`.
The original `SystemExit.code` is matched, including negative and large integers,
not the operating system's normalized exit status. `[0]` does not select `None`.
Non-integer, non-`None` values, such as `sys.exit("error")`, remain eligible.

An explicit array overrides `breakOnSystemExitZero` and legacy successful-exit
exclusions (including Django's code `3`). `[]` excludes all integer and `None`
codes, but not other values. Omitting the option or setting it to `null` retains
legacy filtering. Selection never enables an exception breakpoint by itself,
changes the exception, or changes the program's exit status. Selections reset
between sessions. Filtering is shared by monitoring and settrace. Uncaught
`SystemExit` detection in the main thread requires monitoring; worker-thread
detection also works with settrace.

Validation follows upstream behavior: an invalid top-level value logs a warning
and uses legacy filtering; invalid array entries or non-integer range bounds log
indexed warnings and are skipped. An all-invalid array remains an explicit empty
selection. Missing range bounds default to `0`; reversed ranges log a warning
and match nothing. Booleans are accepted as integers. Internally, the parser also
accepts tuples. Diagnostics use warning level rather than upstream's informational
level. As a robustness improvement over upstream, non-integer exit values need
not be hashable: lists and dictionaries remain eligible too.

### Post-mortem debugging

Use `debugpy.trigger_exception_handler()` in an exception handler to inspect
an exception after it has been caught:

```python
try:
    risky_operation()
except Exception:
    debugpy.trigger_exception_handler()
    raise
```

The function accepts an exception instance or a `(type, value, traceback)`
tuple such as the result of `sys.exc_info()`. With no argument, it uses the
current exception. By default, it stops only when the client is configured to
break on uncaught exceptions. Pass `as_uncaught=False` to force a stop.

Post-mortem frames support inspection and evaluation, but they have already
unwound and cannot be stepped through. The function does nothing if no client
is connected or the exception has no traceback.

#### Stop on pytest failures

When debugging the `pytest` module, add `-p debugpy.pytest_plugin` to its
arguments. For example, with the debugpy CLI and an attached DAP client:

```sh
python -m debugpy --listen 5678 --wait-for-client -m pytest -p debugpy.pytest_plugin
```

The plugin stops at the innermost failure frame that pytest does not hide, so
you can inspect its locals. For `pytest.fail()`, this is the call site rather
than pytest's helper. The plugin does not stop on exceptions that tests handle
normally, and it does not need any exception breakpoints enabled. On continue,
pytest reports the failure and returns its usual exit code. Use this instead
of pytest's `--pdb` if you want the stop in your DAP client rather than in a
terminal.

### Multi-process & Frameworks

| Feature | Status | Notes |
|---------|--------|-------|
| Subprocess auto-attach | ✅ | Automatically debugs child processes |
| Multiprocessing support | ✅ | `multiprocessing`, `subprocess`, `os.fork()` |
| Django template debugging | ✅ | Break in `.html` templates, template variables |
| Jinja2 template debugging | ✅ | Break in Jinja2 templates |
| Flask debugging | ✅ | Werkzeug reloader supported |
| Gevent compatibility | ✅ | Monkey-patched greenlet debugging |

### Other Features

| Feature | Status | Notes |
|---------|--------|-------|
| Just My Code | ✅ | Skip library/framework code when stepping |
| Path mapping | ✅ | `localRoot`/`remoteRoot` for remote debugging |
| Generated-source mapping | ✅ | Explicit [`setSourceMap`](docs/source-mapping.md) custom request; inclusive line ranges |
| Symlink source identity | ✅ | Opt-in logical paths with `resolveSymlinks: false` |
| Output redirection | ✅ | Capture stdout/stderr in debug console |
| `breakpoint()` support | ✅ | Standard PEP 553 programmatic breakpoints |
| Logging | ✅ | `--log-to` or `debugpy.log_to()` |

#### Symlink source paths

Launch and attach configurations accept the Boolean `resolveSymlinks` option.
Omitting it, or setting it to `true`, preserves existing behavior: source identity
uses canonical filesystem targets, with existing path-mapping and metadata behavior.
Set `"resolveSymlinks": false` in the selected `launch.json` configuration to
preserve known logical symlink paths in breakpoint responses/events, stacks,
scope sources, logpoint output, and exception source metadata.

In logical mode, the first client source alias accepted for a canonical file
wins for the session. Without one, configured path mappings take precedence,
then the runtime filename is used. The debugger does not discover unknown aliases.
Requests through different aliases still replace the same file's breakpoint set;
they do not create independent breakpoint sets for each alias.

Path mappings retain their configured first-match order. Only server paths are
resolved on the debuggee filesystem; client paths remain lexical, including paths
from a different operating system. `Module.path` remains a server-coordinate path,
but honors a known logical server alias. Source lookup uses server-side read paths,
not client display paths. Disconnect retires aliases and source references, and a
reattached session reads its own setting (defaulting to `true` again).
This option does not change Python imports or code object filenames and has no
separate CLI flag or environment variable.

#### Source references and loaded sources

Stack frames, breakpoint responses, and `loadedSources` share a session-local
source catalogue. Unmapped remote files and generated sources receive positive
`sourceReference` values. Generated names such as `<cell-1>` are reported as
`Source.name` without inventing a filesystem `path`. Ordinary client-visible files
continue to use paths (and reference zero when path mappings are configured).

Use the positive reference in a `source` request to retrieve text, or in
`setBreakpoints.source` to set or clear breakpoints. A positive reference takes
precedence over a simultaneously supplied path; unknown, negative, or expired
references fail rather than falling back to that path. Reference zero requires a
path for breakpoints and is not valid for source retrieval. Path/reference aliases
replace one canonical source's breakpoint set.

References are stable across repeated stack requests and content changes, and
remain resolvable until disconnect. Reattach creates a fresh catalogue and never
reuses the previous session's references. Removing source text does not reuse its
reference: retrieval explicitly reports source unavailable until text returns.
Python text comes from materialized `linecache` entries, files decoded using their
Python encoding declaration, or source members of standard `zipimport` archives.
CPython 3.13+ REPL input is available when its interactive cache contains
unambiguous text. When a Python file is missing, a materialized file-cache entry
can supply the last cached text, which may be stale. The debugger does not call
application loaders, reconstruct bytecode-only archive members, or decompile code.
Generated Python with cached text supports line and column breakpoints; existing
backend column limitations still apply.

With template debugging enabled, Django, Jinja, and Flask template frames can
return original template text, not generated Python or rendered output.
Anonymous templates keep their display name but have separate pathless references.
Their text can become unavailable after the template and its traceback are
collected. Breakpoints in anonymous templates are not supported. File-backed templates
keep their normal path behavior and can fall back to captured original text if the
file disappears or cannot be decoded as UTF-8. Templates
loaded from precompiled Jinja bytecode may not have captured text. Template
responses use `text/html` for `.html` and `.htm` and `text/plain` otherwise.
Empty text is valid; a known reference with no available text fails normally.

`loadedSources` discovers Python files from loaded modules, materialized in-memory
sources, and sources already observed in stacks or breakpoint requests.
`loadedSource` events report `new`, `changed`, and `removed` observations; restoring
text reuses the reference with a `new` event. File changes are detected from file
metadata (archive metadata for ZIP members), and in-memory changes from stored
text. Notifications are refreshed by
unpaged stack, source, and loaded-sources requests and by successful auto-reloads,
not by a background watcher of every import or `compile()` call; paged stack
requests still report changes for sources in the requested slice. A previously
observed file remains in the catalogue while its text is available, even after its
module is unloaded.

### Attach-to-PID Mechanisms

debugpy uses two mechanisms for attaching to a running process by PID, depending on
the Python version:

| Python Version | Mechanism | Platforms |
|----------------|-----------|-----------|
| 3.14+ | `sys.remote_exec` ([PEP 768](https://peps.python.org/pep-0768/)) | Linux, macOS, Windows |
| 3.10–3.13 | Native code injection | Linux (gdb, or lldb opt-in), macOS (lldb), Windows (DLL) |

On Python 3.14+, `sys.remote_exec` is preferred — it's a built-in CPython feature that
safely schedules a script in another process without requiring external tools.
On Windows, both direct interpreter PIDs and virtual-environment launcher PIDs
are supported; launcher PIDs are resolved to the interpreter child before attaching.
If the API is unavailable, scheduling raises, or `DEBUGPY_USE_INJECTION=1` is set,
debugpy uses platform-specific injection: gdb on Linux (or lldb when
`--linux-attach-prefer-lldb` or `"linuxAttachPreferLldb": true` is passed,
falling back to gdb with a diagnostic if `lldb` is not on `PATH`), lldb on
macOS, or CreateRemoteThread + LoadLibrary on Windows.
`--linux-attach-prefer-lldb` / `"linuxAttachPreferLldb"` only selects the
external debugger when Linux native injection runs; it does not bypass
`sys.remote_exec` on Python 3.14+ and is a no-op on other platforms and non-PID
targets.

The opt-in [portable wheel](CONTRIBUTING.md#portable-wheel) does not include
the libraries for native PID attach or fallback. It can attach by PID only via
`sys.remote_exec`. Launch and socket attach do not require these libraries.

Adapter and CLI PID attach share a single-use initialization gate. Both backends
must claim it **before importing debugpy or preparing native attach threads**.
With a finite timeout, an unadmitted remote candidate can be permanently withdrawn
and replaced by **one** native candidate. A delayed remote bootstrap is then denied.
Once either candidate is admitted, missing feedback, import/configuration errors,
or a connection timeout never authorize another initialization.

The existing `DEBUGPY_PROCESS_SPAWN_TIMEOUT` supplies one end-to-end budget (default
15 seconds). With native libraries installed, the recovery boundary is
`min(5 seconds, budget / 3)`; native work, elevation, and connection confirmation
share the remaining budget. Without the libraries, a remote attach can use the
whole budget. Helpers never restart the budget or recursively invoke backend
selection. Zero retains the mandatory gate and indefinite handshake wait, but
disables automatic recovery; negative or non-finite budgets are rejected.

**CLI behavior:** `--pid` stays in the foreground until the authenticated broker
accepts the correlated server connection or attachment fails. `--listen --pid`
does **not** wait for an editor or `configurationDone`; `--connect --pid` confirms
the selected broker accepted the server. `--pid --wait-for-client` remains invalid.
Coordinated attachment requires matching private receipt support in the installed
server and broker; older components fail explicitly rather than silently
reporting scheduling as success.

#### Troubleshooting Interpreter Compatibility

The presence of `sys.remote_exec` in the attaching interpreter does not establish
compatibility with the target. CPython remote execution requires matching major
and minor versions and matching standard/free-threaded build configurations.
Stable patch versions need not match, but if either interpreter is a pre-release,
the complete versions must match exactly.

A free-threaded interpreter remains a free-threaded **build** even when its GIL
is enabled at runtime. Compatibility diagnostics use the build configuration,
not the current GIL state.

When CPython identifies an incompatibility, debugpy reports the caller's full
version and build, the target properties known from the exception, the relevant
requirement, and the next backend action. Target details not supplied by the
failure remain unknown; executable names and runtime-structure lookup failures
are not used to guess them. Use a matching interpreter to run the PID-attach
command or adapter if you want to use remote execution.

Remote-execution failure is not fatal if fallback succeeds. Fixed-backend helpers
inherit the original selection, policy, process instance, and deadline; a native
helper never retries remote execution. If fallback also fails, CLI errors and the adapter's
final error retain both attempts' failure details. An injector that completes
without a debugger connection is reported separately from an injector failure.
Original exception tracebacks are retained in debugpy logs (`--log-to`).

Permission errors, known disabled-debugging errors, and unclassified failures
retain their original details rather than being labeled compatibility mismatches.
This diagnostic behavior does not change fallback policy: existing native
fallback and `DEBUGPY_USE_INJECTION=1` behavior remain unchanged.
Elevated helpers report their actual identity and structured result. Merely
dispatching a terminal, or losing a helper result, does not authorize recovery.
Successful scheduling still does not prove bootstrap execution or successful attachment.

#### CPython Remote-debugging Controls and Native Fallback

debugpy treats `-X disable-remote-debug` and `PYTHON_DISABLE_REMOTE_DEBUG=1`
as **mechanism-specific** controls: they disable CPython remote execution, not
debugpy's alternative native-injection backend. Native fallback remains permitted
and is reported explicitly; it still requires the existing operating-system
permissions, target checks, native binaries, and gdb/lldb where applicable.

Caller and target configuration are independent. A known caller runtime-disable
error identifies the calling interpreter, without establishing the target's state.
A target-disabled error identifies effective target configuration but cannot
distinguish runtime opt-out from compiled-out support. Missing APIs, permission
errors, incompatible interpreters, and runtime lookup failures are not evidence
of a target opt-out.

After a known disabled or unavailable remote mechanism rejects scheduling, the
adapter and CLI select native without letting a newly spawned helper retry remote
execution. Other failures retain their existing fallback/elevation behavior.
`DEBUGPY_USE_INJECTION=1` selects native directly; it is not required to permit
fallback and does not change target configuration or grant access. Older supported
interpreters retain native attach. See [troubleshooting](TROUBLESHOOTING.md#pid-attach-and-disabled-remote-debugging).
After successful scheduling, recovery additionally requires atomic withdrawal of
an unadmitted remote candidate and a verified, unchanged native target. An uncertain
terminal-helper outcome never authorizes recovery.

#### Remote-execution Bootstrap Failures

Both backends report initialization exceptions through the private bounded control
channel, retaining the remote context and any native failure. The target's original
stderr traceback remains; oversized feedback is explicitly truncated. Exception
reporting is best effort, but authorization is mandatory: unavailable, stale,
cancelled, or missing coordination fails closed before debugger imports. Missing
feedback is never evidence of nonexecution. Only the existing accepted Connection
handshake, with private attempt/backend/target correlation, establishes success.

Native access is checked against the original process instance at the operation
boundary: the actual opened injection handle on Windows, the attached inferior
before `dlopen` in gdb, and the attached LLDB process before expression execution.
If identity cannot be established, attachment fails rather than retargeting a reused
PID. OS permissions, native architecture support, and namespace access still apply.

Cancellation revokes unadmitted work first and joins owned helpers. It does not kill
a user's terminal or promise rollback of admitted target code. An admitted or
partially initialized debugger is not automatically reset, detached, or replaced;
operator recovery may require restarting the target. Normal DAP detach/reattach of
a surviving connection does not reinject or reuse the initialization gate.

On Windows, the injected bootstrap runs on a separate native worker so an
interrupted `debugpy` import can finish before its API is used. Completion is
checked against the bootstrap's execution result; failures report the original
exception through the injector and the attach request rather than being treated
as successful initialization. A completion timeout is an error, although the
worker may still be finishing in the target process. The injector waits for
worker exit, but a consumed PID initialization grant is never made retryable.
Rebuild all Windows attach DLLs
after changing the shared-memory protocol; older DLLs are rejected when they
signal completion without returning an execution result.

If a Windows target has not imported `threading`, the injected bootstrap
preserves the real main thread's registration before importing debugpy.
An existing `threading` registration is left unchanged. On older CPython
versions without a main-thread identity API, discovery requires one
unambiguous main-entry frame; attachment fails explicitly rather than assigning
an arbitrary thread as the main thread.
If threading shutdown has already begun, fresh initialization is refused rather
than adding another lock that could prevent the interpreter from exiting.

The settrace backend installs hooks on already-running threads on Python 3.12+.
On Python 3.10–3.11, its main-thread hook is scheduled separately using a retained
Python-owned callback; the bootstrap itself never re-enters the interrupted
main-thread import, and no queued callback depends on the attach DLL staying loaded.

#### Building Native Injection Binaries

The native injection binaries (also retained as fallback on Python 3.14+) are built from C
source in the repository:

| Platform | Source | Build |
|----------|--------|-------|
| Windows | `src/debugpy/server/injection/windows/attach.c` | `build_dlls.bat` (requires MSVC) |
| Linux | `src/debugpy/server/injection/posix/attach.c` | `build_linux.sh` (gcc, or manylinux container) |
| macOS | `src/debugpy/server/injection/posix/attach.c` | `build_mac.sh` (gcc/clang) |

Pre-built binaries are included in `src/debugpy/server/injection/binaries/`. The
[Build injection binaries](.github/workflows/attach_to_process.yml) workflow rebuilds
them in CI.

## CLI Usage

### Debugging a script file
To run a script file with debugging enabled, but without waiting for the client to attach (i.e. code starts executing immediately):
```console
python -m debugpy --listen localhost:5678 myfile.py
```
To wait until the client attaches before running your code, use the `--wait-for-client` switch:
```console
python -m debugpy --listen localhost:5678 --wait-for-client myfile.py
```

If you use uv, see [Debug Python programs that run with uv](docs/debug-with-uv.md).
The hostname passed to `--listen` specifies the interface on which the debug adapter will be listening for connections from DAP clients. It can be omitted, with only the port number specified:
```console
python -m debugpy --listen 5678 ...
```
in which case the default interface is 127.0.0.1.

For remote debugging, prefer keeping the listener on loopback and forwarding the
port through an SSH tunnel. Listening on a non-loopback interface requires
`DEBUGPY_ALLOW_REMOTE=1` in the debuggee's environment. For example, in PowerShell,
the following opts in and listens on all available interfaces:
```powershell
$env:DEBUGPY_ALLOW_REMOTE = "1"
python -m debugpy --listen 0.0.0.0:5678 myfile.py
```
This should only be done on secure networks, since anyone who can connect to the specified port can then execute arbitrary code within the debugged process.

To pass arguments to the script, just specify them after the filename. This works the same as with Python itself — everything up to the filename is processed by debugpy, but everything after that becomes `sys.argv` of the running process.

### Debugging a two-stage pipeline in VS Code

Use one VS Code compound to start two attach sessions for a fixed local
pipeline. Each session listens on a different loopback port.

We tested this workaround with the shipping VS Code Python Debugger, which
bundled debugpy 1.8.20. The test did not use the debugpy2 adapter. The test
connected the scripts with a real OS pipe but did not run the shell command below.

1. Save this configuration as `.vscode/launch.json`.

   ```json
   {
     "version": "0.2.0",
     "configurations": [
       {
         "name": "Pipeline producer",
         "type": "debugpy",
         "request": "attach",
         "listen": {"host": "127.0.0.1", "port": 45678},
         "subProcess": false
       },
       {
         "name": "Pipeline consumer",
         "type": "debugpy",
         "request": "attach",
         "listen": {"host": "127.0.0.1", "port": 45679},
         "subProcess": false
       }
     ],
     "compounds": [
       {
         "name": "Debug pipeline",
         "configurations": ["Pipeline producer", "Pipeline consumer"],
         "stopAll": false
       }
     ]
   }
   ```

2. Save `print("pipeline", flush=True)` as `producer.py`. Save
   `print(input())` as `consumer.py`. Set a breakpoint on the line in each
   file.
3. Start **Debug pipeline** in **Run and Debug**. Wait until both sessions
   appear in **Call Stack** and listen on their ports.
4. Run this command from the workspace directory in a shell that supports
   `|`, such as Bash or Command Prompt. Use a Python environment with
   debugpy installed.

   ```console
   python -m debugpy --connect 127.0.0.1:45678 --wait-for-client producer.py | python -m debugpy --connect 127.0.0.1:45679 --wait-for-client consumer.py
   ```

5. Select the producer in **Call Stack** and continue it. When it exits,
   select the consumer and continue it. The terminal prints `pipeline`.

`stopAll: false` lets the consumer session stay active after the producer
session ends. The compound starts both sessions with one action, but it
still requires one configuration and port per stage.

### Debugging from a terminal without an editor

The debugpy CLI starts a debug adapter. It does not provide an interactive debugger prompt.
You can attach [tdb](https://github.com/AlDanial/tdb/releases/tag/v0.3.2), a third-party
Debug Adapter Protocol (DAP) client, from a second terminal. This is a best-effort
example, verified with tdb 0.3.2 and CPython 3.13.12 on Windows.
Debugpy does not bundle or officially support tdb.

1. Install tdb in a separate Python environment from debugpy. The tdb environment
   requires Python 3.11 or later.

   ```console
   python -m pip install textual-debugger==0.3.2
   ```

2. Save this example as `demo.py`.

   ```python
   def main():
       total = 6 * 7
       print(total)
       input("Press Enter to exit: ")


   main()
   ```

3. In the first terminal, use the Python environment that contains debugpy.
   Start the script on loopback. `--wait-for-client` delays script execution
   until the client attaches.

   ```console
   python -m debugpy --listen 127.0.0.1:5678 --wait-for-client demo.py
   ```

4. In the second terminal, use the tdb environment and the same working directory.
   Attach to debugpy with a breakpoint on line 3.

   ```console
   tdb -r 127.0.0.1:5678 --no-pause-on-attach -k demo.py:3
   ```

5. When tdb stops at the breakpoint, check that the Variables pane shows `total = 42`.
6. With the Code pane focused, press `c` to resume. The first terminal prints `42`.
7. Press `Ctrl+Q` to quit tdb. The script stays active in the first terminal.
   Press Enter in the first terminal to exit the script.

### Debugging a module
To run a module, use the `-m` switch instead of filename:
```console
python -m debugpy --listen localhost:5678 -m mymodule
```
Same as with scripts, command line arguments can be passed to the module by specifying them after the module name. All other debugpy switches work identically in this mode; in particular, `--wait-for-client` can be used to block execution until the client attaches.

### Attaching to a running process by ID
The following command injects the debugger into a process with a given PID that is running Python code. Once the command returns, a debugpy server is running within the process, as if that process was launched via `python -m debugpy` itself.
```console
python -m debugpy --listen localhost:5678 --pid 12345
```
On Linux, when PID attach uses native injection (Python 3.10–3.13, fallback, or `DEBUGPY_USE_INJECTION=1`), `gdb` is used by default. Pass `--linux-attach-prefer-lldb` (or set `"linuxAttachPreferLldb": true` in a DAP `attach` request) to prefer `lldb`, falling back to `gdb` with a diagnostic if `lldb` is not found on `PATH`:
```console
python -m debugpy --listen localhost:5678 --linux-attach-prefer-lldb --pid 12345
```

### Ignoring subprocesses
The following command will ignore subprocesses started by the debugged process:
```console
python -m debugpy --listen localhost:5678 --configure-subProcess False --pid 12345
```


### Startup configuration defaults

Call `debugpy.configure()` before `debugpy.listen()` or `debugpy.connect()` to
provide defaults for later debug sessions:

```python
import debugpy

debugpy.configure(
    redirectOutput=True,
    rules=[{"module": "myapp.vendor", "include": False}],
    maxExceptionStackFrames=-5,
)
debugpy.listen(5678)
```

The same settings are available through `--configure-<name>`. Put these switches
before the script, `-m`, `-c`, or `--pid` target. `rules` takes a JSON array,
passed as one command-line argument:

```console
python -m debugpy --listen 5678 --configure-redirectOutput true --configure-maxExceptionStackFrames -5 --configure-rules '[{"module":"myapp.vendor","include":false}]' app.py
```

| Property | Type | Built-in default | Meaning |
|---|---|---|---|
| `redirectOutput` | Boolean | `False` | Send stdout/stderr as DAP output events during the attached session. |
| `rules` | List of rule objects | `[]` | Include or exclude files/modules from stepping, displayed stacks, and exception stops. |
| `maxExceptionStackFrames` | Signed integer | `0` | Limit the formatted stack in `exceptionInfo.details.stackTrace`. |
| `pathMappings` | List of `{localRoot, remoteRoot}` objects | `[]` | Map client source paths to debuggee paths, including when the executed file is outside the debuggee's working directory. |
| `remoteRoot` | String | `""` | Declare the debuggee's source root for client mappings that use `"."`. |

An explicit DAP launch/attach property overrides the configured startup default,
which overrides the built-in default. Explicit `False`, `0`, and `[]` are
overrides, not missing values. These settings become active at
`configurationDone`; client overrides do not replace the startup defaults.
Disconnect restores the original streams and clears active rules and exception
limits. A subsequent attach resolves its settings afresh, using startup defaults
unless the new client overrides them. Server capture does not collect or replay
output printed before activation. Launcher-owned capture remains separate and
is not captured a second time by the server.

`pathMappings` is available to the client without preconfiguring the paths in
its attach request. For example, a runner can set
`debugpy.configure(pathMappings=[{"localRoot": "/work/project", "remoteRoot": "/tmp/sandbox"}])`
before `listen()` or `connect()`. The CLI equivalent is
`--configure-pathMappings '[{"localRoot":"/work/project","remoteRoot":"/tmp/sandbox"}]'`.
An explicit DAP list replaces the startup list; `[]` disables it for that
session. Mappings are applied at launch/attach, before breakpoints are set;
relative remote roots resolve against the debuggee's working directory at that
time, and the first matching mapping wins. A mapped sandbox file can be
breakpointed and presented using its project path. The mapping is copied and
remains available for subsequent attaches unless explicitly overridden.

When the runner knows only the sandbox path, it can set `remoteRoot` instead
of providing a complete mapping:

```python
debugpy.configure(remoteRoot=sandbox_path)
```

The CLI equivalent is `--configure-remoteRoot /tmp/sandbox`. The server
environment also accepts `DEBUGPY_REMOTE_ROOT` or the compatibility spelling
`PYDEVD_REMOTE_ROOT`; an explicit non-empty API/CLI value takes precedence.
With VS Code's usual `{"localRoot": "...", "remoteRoot": "."}` mapping, `"."`
resolves to the configured sandbox rather than to the debuggee's working
directory. If the client omits mappings, a full server-side `pathMappings`
entry can supply the client root. A standalone `remoteRoot` does not assume
that the debuggee's working directory is a client path. Without a known client
root, sources are available through the debugger rather than being presented
as local files. Explicit client mappings to other roots, and an explicit empty
list, still take precedence; a server root does not override those choices.
Relative `remoteRoot` values resolve against the working directory at attach.
API and CLI path defaults are inherited by automatically attached subprocesses;
explicit client mappings still take precedence there.

Each startup rule requires a Boolean `include` and a non-empty string `path`
or `module`; other keys are rejected. If both selectors are present, `path`
takes precedence. Path rules retain their existing priority over module rules.
Module rules match case-sensitive module names, their descendants (for example,
`myapp.vendor` also matches `myapp.vendor.parsers`), or glob patterns such as
`myapp.vendor.*`. Longer module patterns take priority. Startup rule lists are
copied, so later caller mutations do not change the defaults. Invalid startup
values raise errors; DAP rule diagnostics retain their existing behavior.
Explicit rules override `justMyCode` for stepping and displayed stacks, while
internal debugger/frozen frames remain excluded and explicit breakpoints are
still honored.

At a live raised-exception stop, `exceptionInfo.details.stackTrace` can include
visible live callers above the raising frame, even before the exception has
propagated to them. These callers respect Just My Code and exclusion rules.
Uncaught and post-mortem details still format the saved traceback.
Explicit causes (`raise ... from exc`) appear in `exceptionInfo.details.innerException`
with their own saved tracebacks. Those historical frames are not added to the
live DAP `stackTrace`. The response includes up to 64 causes and stops before
repeating a cause.

For `maxExceptionStackFrames`, `0` is unlimited, a positive `N` selects the first
`N` formatted frames (outermost first), and a negative `-N` selects the last
`N` (nearest the exception) in each exception's formatted traceback. This
preserves debugpy v2's existing signed-limit behavior, intentionally differing
from debugpy v1's traceback slicing. It does not limit ordinary DAP `stackTrace`
results or pagination. Booleans and non-integers are not accepted as startup
exception limits.

#### Optional GUI integration

These are independent settings, supported in `debugpy.configure()`,
`--configure-qt` / `--configure-guiEventLoop`, and DAP launch and attach.
Both default to `"none"`. An explicit DAP value, including `"none"`,
overrides the startup default for that session only. No GUI dependencies
are installed, looked up, or imported by debugpy with both options disabled.
Install any optional dependencies in the Python environment running the app.

| Setting | Values and behavior |
|---|---|
| `qt` | `none`, `auto`, `pyside6`, `pyqt6`. Trace Qt 6 Python workers. `auto` follows a loaded or subsequently imported binding without importing either one; if both bindings load, choose an explicit binding. |
| `guiEventLoop` | `none`, `qt` (alias `qt6`), `tk`, `matplotlib`. Process events for an existing Qt 6 application, a default Tk root, or Matplotlib's active pyplot figure using `QtAgg` with Qt 6 or `TkAgg`. |

On GIL-enabled Python 3.10+, Qt breakpoints, stepping, and exception handling
work in Python `QThread.run()` overrides, queued `QObject` slots in a
`QThread` event loop, and Python `QRunnable.run()` entries submitted through
`QThreadPool.start()` or `tryStart()`. On the settrace backend, this applies to
work started through those Python methods after session activation. Work already
running at attach, Qt-native scheduling that bypasses those methods, and direct
`QThread.started` slots executed before `run()` are not bootstrapped by settrace.
Use a fresh PyQt6 `QThread` for settrace debugging if it previously ran with no
Python `run()` override: the binding can cache that there is no override.
Monitoring observes Python callbacks without changing Qt's signal connections.
Use Qt binding and Matplotlib versions that provide wheels for the debuggee's
Python and platform. Free-threaded builds, Qt 4/5, and other toolkits are not
supported by these options. Unlike debugpy v1, no GUI mode is enabled implicitly,
and custom input hooks and Matplotlib backend switching are not supported.

Event processing runs only on the suspended main thread, after the stop is
reported and between pending debugger evaluations. The debugger does not create
an application, run its main loop, or activate a different Matplotlib backend.
Dispatched callbacks may change application state but do not trigger new debugger
stops. Other suspended threads stay suspended; callbacks that block on them can
still freeze the app. A pass never waits for new events, but cannot interrupt a
running callback. Resume, step, and disconnect prevent further passes for that
stop. Reattach resolves both settings again.

#### Gevent compatibility

debugpy v2 has **no gevent enable switch**. `debugpy.configure(gevent=...)`
and `--configure-gevent` are unsupported for both Boolean values. Remove legacy
`"gevent": true` from DAP launch/attach configurations instead of replacing it
with another enable flag. DAP accepts omission or exact Boolean `false` only,
including for `noDebug` launch. Compatibility input `false` does not disable
debugger synchronization or unpatch the application.

The launcher does not synthesize `GEVENT_SUPPORT`. Values independently supplied
by the application or parent environment are still forwarded under the existing
environment rules, but debugpy does not use them to enable or disable gevent
support.

Initialize the debugger **before** `gevent.monkey.patch_all()`. Normal CLI/launcher
startup does this before application code runs, provided earlier site or framework
startup has not already monkey-patched the process. With the API, complete
`debugpy.listen()` or `debugpy.connect()` before patching, for example:

```python
import debugpy

debugpy.listen(("127.0.0.1", 5678))
debugpy.wait_for_client()

from gevent import monkey

monkey.patch_all()
# Run the application.
```

Bare `import debugpy` is lazy and is **not** sufficient initialization. Patching
before the first API startup remains unsupported; the attach-API tests explicitly
exclude that order. A flag, later client connection, or native PID-attach fallback
cannot repair it. The debugger retains selected native threading primitives; it
does not recapture them on reattach or recover arbitrary monkey-patching orders.

Use gevent and greenlet builds compatible with the application's Python and
platform. Gevent is unavailable on free-threaded Python. Validate the application
with its actual dependency versions and tracing backend (`sys.monitoring` on
Python 3.12+, or `sys.settrace` on 3.10–3.11 and when explicitly selected).
Debugger-first startup is a precondition, not a guarantee for every gevent
application, selective patching order, or greenlet scheduling pattern.


### Supplying debugger options through the environment

`DEBUGPY_EXTRA_ARGV` supplies additional debugger CLI options. For example, in
PowerShell:

```powershell
$env:DEBUGPY_EXTRA_ARGV = "--listen 5678 --configure-subProcess False"
python -m debugpy app.py arg1

# Explicit command-line options take precedence over matching environment options.
python -m debugpy --listen 8888 --configure-subProcess True -m mymodule arg1
```

The CLI parses explicit debugger options first, stopping at the script, module,
code, or PID target. It then parses the environment using the same supported
switches: `--listen`, `--connect`, `--wait-for-client`, `--configure-<name>`,
`--log-to`, `--log-to-stderr`, `--parent-session-pid`, `--adapter-access-token`,
`--linux-attach-prefer-lldb`, and the existing help/version switches and target
forms. This does not add switches that debugpy v2 otherwise lacks.
Configuration names, types, and valid values are the same as for explicit
`--configure-<name>` options.

Precedence applies to each exact switch, including each configuration property.
A matching environment option and its value are consumed without applying or
validating them. For upstream compatibility, even missing values and repeated
occurrences of such overridden options are ignored. Non-overridden options
receive normal unknown-switch, missing-value, invalid-value, and duplicate
diagnostics; duplicate errors identify the source. Required-option and
incompatible-option checks run after both sources. In particular, CLI `--listen`
and environment `--connect` still conflict rather than overriding one another.

The environment string is split on whitespace, matching upstream debugpy. It is
**not a shell command string**: quotes are literal characters, not grouping;
there is no variable expansion, command substitution, escaping, or
platform-specific quoting. Supply paths or code containing spaces through the
explicit command line instead. Unset, empty, and whitespace-only values add no
options.

Targets can also come from the environment, but precedence remains
switch-specific: CLI `-m` suppresses environment `-m`, whereas environment `-c`
or a positional filename can replace that module target. Environment parsing
continues after a target, so later debugger options still apply. Environment
tokens never become application arguments; only command-line arguments after
the command-line target are preserved in the application's `sys.argv`. Prefer
putting only debugger options in the environment and specifying the target and
its arguments explicitly.

The variable is not removed or rewritten, so child processes inherit it.
Scope it to the intended invocation or clear it before launching another
debugpy CLI with incompatible options. Treat it as trusted startup configuration.
Normal authentication, attach checks, and the `DEBUGPY_ALLOW_REMOTE=1` opt-in
for non-loopback listeners still apply.

## API Usage

### Enabling debugging
At the beginning of your script, import debugpy, and call `debugpy.listen()` to start the debug adapter, passing a `(host, port)` tuple as the first argument.
```python
import debugpy
debugpy.listen(("localhost", 5678))
...
```
As with the `--listen` command line switch, hostname can be omitted, and defaults to `"127.0.0.1"`:
```python
debugpy.listen(5678)
...
```

### Limiting the outbound TCP connection time

Use `debugpy.connect(("127.0.0.1", 5678), timeout=0.5)` to wait at most
0.5 seconds for the TCP connection to an existing debug adapter. The timeout
must be a positive, finite number of seconds. Omitting it (or passing `None`)
preserves the default socket behavior.

The timeout does not cover hostname resolution, local debugger setup, or later
authentication and IDE attachment. If the TCP attempt times out, `connect()`
raises `TimeoutError`, closes the attempt's socket, and leaves no active debug
session. You can retry `connect()` in the same process.

### Attaching locally without TCP

Use the in-process adapter and pass a local endpoint instead of a port.
On Linux and macOS, use an absolute Unix socket path in a directory that
only your user can access. On Windows, use a local named pipe.

```python
import os
from pathlib import Path
import tempfile
import uuid

import debugpy

if os.name == "nt":
    endpoint = rf"\\.\pipe\debugpy-{uuid.uuid4().hex}"
else:
    directory = Path(tempfile.mkdtemp(prefix="dpy-")).resolve()
    endpoint = str(directory / "debug.sock")

print(debugpy.listen(endpoint, in_process_debug_adapter=True), flush=True)
debugpy.wait_for_client()
```

The client must run as your user and support the local transport. Use a short
Unix socket path because the operating system limits its length. Debugpy does
not replace an existing path and does not remove a directory you create. A
forced exit can leave a stale Unix socket. Use a new path in that case.
On macOS, debugpy rejects directories with access control entries that grant
additional permissions. On Windows, debugpy rejects remote pipe clients and
clients with a lower integrity level than the debuggee.
This mode supports one debuggee and does not attach to its subprocesses.

### Reading the active debugger endpoint

Call `debugpy.get_debugger_endpoint()` to retrieve the active TCP `(host, port)`
without keeping the startup return value. After `listen()`, it returns the
address clients can connect to, including the port assigned for `listen(0)`.
After `connect()`, it returns the destination address. It never includes an
access token.

It returns `None` before successful startup or after the underlying listener
or adapter connection ends. An IDE disconnect does not clear the address if
the endpoint remains available for reattach.

### Waiting for the client to attach
Use the `debugpy.wait_for_client()` function to block program execution until the client is attached.
```python
import debugpy
debugpy.listen(5678)
debugpy.wait_for_client()  # blocks execution until client is attached
...
```

### `breakpoint()` function
debugpy supports the standard `breakpoint()` function for programmatic breakpoints. Use `debugpy.breakpoint()` to get the same behavior when the `breakpoint()` handler installed by debugpy is overridden by another handler. If the debugger is attached when either of these functions is invoked, it will pause execution on the calling line, as if it had a breakpoint set. If there's no client attached, the functions do nothing, and the code continues to execute normally.
```python
import debugpy
debugpy.listen(...)

while True:
    ...
    breakpoint()  # or debugpy.breakpoint()
    ...
```

### Custom variable inspection and formatting

Register providers **inside the process being debugged**, before or during a
debug session. Formatting and child inspection are independent, and explicit
providers take precedence over normal inspection:

```python
import debugpy


class Widget:
    def __init__(self, number):
        self.number = number


def format_widget(value, options):
    number = hex(value.number) if options.hex else str(value.number)
    return f"Widget({number})"


formatter = debugpy.register_variable_formatter(Widget, format_widget)
inspector = debugpy.register_variable_inspector(
    Widget, lambda value: {"number": value.number}
)

# Explicitly restore default behavior when the providers are no longer needed.
formatter.unregister()
inspector.unregister()
```

The selector can be a type or a predicate `predicate(value) -> bool`.
Type matching is exact unless `include_subclasses=True` is explicitly supplied.
Selection is deterministic: an exact registered type wins, followed by concrete
bases in Python MRO order, virtual/ABC bases in registration order, and predicates
in registration order. Unmatched values retain normal formatting and inspection,
including NumPy handling. Predicates are evaluated per value, not cached by type.
Built-in literal formatting remains exact-type-only; a registration for `int`
does not implicitly format `bool` or custom integer subclasses. Inheritable and
predicate formatters must preserve each concrete type's editable representation
rather than accidentally displaying it as a base-type literal.

The same selector object cannot be registered twice in the same registry unless
`replace=True`. Replacement keeps its priority. Both functions return a
`debugpy.VariableRegistration`: `unregister()` returns whether it removed the
active registration, and can safely be called repeatedly. An old handle cannot
remove a replacement. A handle can also be used as a context manager to unregister
on exit. Providers and their selectors are held strongly until removal or
replacement; discarding the handle does not unregister them. Registrations are
process-local, persist across debugger disconnects, and are not automatically
installed in spawned subprocesses.

Formatters receive an immutable `debugpy.VariableFormat` with `hex`,
`max_length` (the remaining character budget), `truncation_suffix`,
`circular_ref_marker`, and `context` (the DAP evaluate context, or `None` for
variables). They return a string. Debugpy enforces the output budget, including
the suffix, but cannot safely interrupt arbitrary Python callbacks. Providers
must return promptly, limit their own work and allocations, and avoid side effects.
Clipboard evaluation retains its larger default budget and reports its context.

Inspectors return a finite mapping from string display names to child values.
Debugpy snapshots and sorts the names; these are synthetic named children,
without an invented `evaluateName`. As with debugpy's dictionary-based extension
providers, these children cannot be assigned through `setVariable`. They are
marked read-only; ordinary variables in scopes remain editable. A custom view
replaces, rather than augments, default children and does not add a synthetic
`len()` entry. An empty mapping makes the value non-expandable.

Registration and removal are thread-safe. Dispatch uses a stable snapshot and
runs predicates/providers outside registry locks, so an in-flight call may finish
after removal or replacement. Reentrant inspection bypasses the currently active
provider/value pair. Invalid registration arguments raise `TypeError` or
`ValueError`. Predicate failures are logged and allow the next match; selected
provider failures or invalid results are logged and fall back to normal
inspection for that value. Failures do not disable providers for unrelated values.

### Debug Console result formatting

Set `"debugConsoleFormatter": "rich"` in a launch or attach configuration to
format Debug Console expression results with [Rich](https://rich.readthedocs.io/).
Install Rich in the Python environment being debugged (`python -m pip install rich`).
Omit the option or set it to `"default"` to keep the usual representation.

Rich formatting returns plain text, including multiline layout. It does not
change explicit `print()` or `rich.print()` output, Watch, hover, variables, or
explicit hexadecimal formatting. If Rich is unavailable or cannot render a
value, debugpy logs the failure and uses its default formatter instead.

With the default formatter, set `"variablePresentation": {"numpyArraySummary":
"metadata"}` in a launch or attach configuration to show shape and dtype
instead of the element preview for NumPy `ndarray` results in the Debug Console.
Use `"statistics"` to also request exact min and max for nonempty arrays of up
to 4,096 boolean, integer, or floating-point elements. NaNs propagate to both
bounds. For larger, empty, or unsupported arrays, the summary explains why
statistics were skipped. The default is `"off"`. Array subclasses, Watch,
and expanding or paging through array elements are unchanged.

### Debug Console breakpoints

Set `"debugConsoleBreakpoints": true` in a launch or attach configuration to
allow Debug Console (`context: "repl"`) evaluations in a selected suspended
frame to hit breakpoints, programmatic `breakpoint()` calls, exception stops,
and support stepping. Omit the option or set it to `false` (default) to keep
evaluation untraced.

Watch, hover, clipboard, variable-formatting, no-frame, and top-level `await`
evaluations remain untraced. While paused at an inner evaluation stop,
`continue` and stepping apply only to the inner evaluation without releasing
other threads parked at the outer stop. When the evaluation completes after an
inner stop, debugpy sends the `evaluate` response and then re-emits a `stopped`
event to restore client focus to the outer stop. Disconnect releases all stops
and resets the option to `false` for subsequent reattachments.

### Debugger diagnostic language

The DAP client's `initialize.locale` selects the language of supported debugger
diagnostics for that session. For an invalid `variablesReference` in a
`variables` request, Japanese locales such as `ja-JP` receive
`Invalid message: 無効な "variablesReference": -1`; missing or unsupported locales
receive `Invalid message: Invalid "variablesReference": -1`. The `Invalid message:`
prefix and DAP response fields are unchanged. This does not translate other
diagnostics or text from the debugged program.

## Debugger Logging

To enable debugger internal logging via CLI, the `--log-to` switch can be used:
```console
python -m debugpy --log-to path/to/logs ...
```

When using the API, the same can be done with `debugpy.log_to()`:
```python
debugpy.log_to('path/to/logs')
debugpy.listen(...)
```

In both cases, the environment variable `DEBUGPY_LOG_DIR` can also be set to the same effect.

When logging is enabled, debugpy will create several log files with names matching `debugpy*.log` in the specified directory, corresponding to different components of the debugger. When subprocess debugging is enabled, separate logs are created for every subprocess.

Subprocess-bootstrap failures produce warnings on stderr by default and in server
logs when `DEBUGPY_LOG_DIR` is set. Warnings identify the failed startup stage and
exception type, without including connection addresses, tokens, or exception
messages. Failures remain nonfatal: subprocess startup continues even if debugpy
or its logging is unavailable.

Automatic subprocess debugging relies on the parent's inherited startup
environment, including `PYTHONPATH` and `DEBUGPY_SUBPROCESS_NOTIFY`. Treat that
environment as trusted configuration. These diagnostics do not add destination
authentication or restrict remote subprocess connections.

The launcher's environment dump masks `DEBUGPY_SUBPROCESS_TOKEN` and the entire
`DEBUGPY_EXTRA_ARGV` entry without changing the environment passed to the debuggee.
Debugger access tokens are also redacted from CLI argument and connection
diagnostics. Other environment entries and diagnostic output are not covered by
this protection; review logs for secrets before sharing.

This logging protection does not change subprocess authentication:
`DEBUGPY_SUBPROCESS_TOKEN` is still inherited while token-authenticated subprocess
debugging is active. Starting tokenless subprocess debugging clears an inherited
token from the current process's environment instead of retaining another
adapter's credential.

## Environment Variables

| Variable | Effect |
|----------|--------|
| `DEBUGPY_EXTRA_ARGV` | Additional debugger CLI options, split on whitespace; explicit matching CLI options take precedence. |
| `DEBUGPY_ALLOW_REMOTE` | Set to `1` to opt in to listening on non-loopback interfaces, including `0.0.0.0`. Restrict access to trusted clients; loopback listeners do not require this opt-in. |
| `DEBUGPY_LOG_DIR` | Enable logging to the specified directory |
| `DEBUGPY_USE_SETTRACE` | Set to `1` to force the `sys.settrace` tracing engine on Python 3.12+, instead of the default `sys.monitoring` engine. Useful for testing or working around `sys.monitoring` issues. |
| `DEBUGPY_USE_INJECTION` | Set to `1` to force native code injection (gdb/lldb/DLL) for attach-to-PID on Python 3.14+, instead of the default `sys.remote_exec`. Useful for testing or working around `sys.remote_exec` issues. |

## Contributing

New to the project? Start with the [onboarding guide](docs/onboarding.md), which
walks through setup, running the tests, the multi-process architecture, and the
day-to-day workflow. For the architectural map see [CONTEXT.md](CONTEXT.md), and
for design decisions see [docs/adr/](docs/adr/).
