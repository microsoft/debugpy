# Debugger-managed autoReload

`autoReload` is an opt-in launch/attach setting. It updates supported Python
function bodies **inside the existing debuggee process and debug session**.
It does not restart the program, invoke a framework reloader, or reset
application state.

```json
{
    "autoReload": {
        "enable": true,
        "pollingInterval": 1,
        "include": ["**/*.py", "**/*.pyw"],
        "exclude": [
            "**/.git/**",
            "**/__pycache__/**",
            "**/node_modules/**",
            "**/.metadata/**",
            "**/site-packages/**"
        ]
    }
}
```

| Setting | Default and behavior |
| --- | --- |
| `enable` | `false`. Omitted/disabled settings create no observer. |
| `watchDirectories` | The debuggee's working directory, program directory, and `sys.argv[0]` directory, resolved and deduplicated. A string or array explicitly selects debuggee-side directories. An empty array uses discovery. Relative directories resolve against the debuggee's working directory. |
| `pollingInterval` | `1`, in **seconds**. Must be a finite positive number. Polling is cooperative and includes scan/reload time, not a real-time deadline. |
| `include` | `["**/*.py", "**/*.pyw"]`. An array of path-glob strings; an empty array selects no files. |
| `exclude` | The patterns shown above. Exclusions take precedence over inclusions. An empty array removes the pattern exclusions. |

Patterns use the debugger's existing path-glob matcher against absolute
paths. `**` matches path components; use `**/worker.py` to select that
filename anywhere under a watch root. Directory exclusions also prune
traversal. The existing matcher is case-insensitive.

Discovery never adds `sys.path`, interpreter prefixes, the standard library,
or the debugger's own source tree. Filesystem-root defaults are rejected.
Default traversal also prunes the active interpreter/environment, nested
environments containing `pyvenv.cfg`, and excluded directories. Explicit
roots can deliberately select an environment, but debugger-internal code is
never eligible. Directory symlinks are not followed; file symlinks are
eligible only when their resolved target remains inside a selected root.
Restrict `watchDirectories` to project directories when a working directory
would otherwise be too broad.

Eligible files present at configuration time are snapshotted before the
debuggee is released. Subsequent polls compare source bytes, so same-size
edits with unchanged filesystem timestamps are still detected. Newly
observed/unloaded files establish a baseline; the debugger does not import
them merely to reload them.

## Supported edits

Edit the body of an existing, ordinary module-level function or a method on
an existing ordinary class. Functions and methods retain their identity:

```python
from worker import current_value

instance = worker.Worker()
bound_method = instance.current_value
```

After a supported reload, `current_value`, `bound_method`, and subsequent
lookups on `instance` use the new bodies. Standard `@staticmethod` and
`@classmethod` methods are supported when their runtime descriptors still
match the source. Private methods and unchanged `super()` closure layouts
are supported.

The debugger compiles but **does not execute module/class initialization**.
Globals, constants, defaults, function attributes, classes, existing
instances, and application state remain intact. Top-level side effects,
decorators, annotation expressions, metaclasses, and import loaders are not
re-run. New code can of course have its own effects when the application
subsequently calls it.

The file must retain its top-level statements, class structure, function
signatures, annotations, decorators, docstrings, function kind
(ordinary/generator/coroutine), and free-variable layout. All affected
runtime bindings must still match the last accepted source. Mixed
supported/unsupported edits are rejected before applying a supported
subset. Updates are not a whole-program transaction across application
threads.

## Active frames and debugging

An invocation already executing or suspended keeps its original code,
locals, and line table until it completes. Existing generator/coroutine
objects likewise keep their old bodies. Future calls use the replacement
code; newly created nested functions use the new outer body, but retained
nested closures are not migrated.

Source/executable-location decisions are refreshed and existing line
breakpoints are rebound using their original requested lines. Breakpoint
IDs, conditions, and hit counts are preserved; changed locations produce
normal breakpoint events. Monitoring and settrace both observe the updated
code, including breakpoints and stepping. Old active frames remain
traceable rather than being rewritten.

The editor and source requests show the newly saved file. When lines have
moved, an old frame's original line table may no longer correspond to that
text. A successful reload explicitly reports that active frames keep old
code; it does not pretend to migrate the instruction pointer. Finish those
invocations before relying on the new layout, or restart the session for
structural edits.

## Errors, recovery, and lifecycle

Syntax/encoding errors, unreadable/deleted files, and unsupported changes
produce `autoReload` diagnostics in debugger output. The debuggee continues
using its accepted code. Identical failed content is not reported on every
poll. A later valid edit is compared against the last accepted source and
can reload successfully; restored readable files are retried.

Concurrent imports, runtime rebinding, or code that differs from the
session's saved baseline are rejected rather than guessed. If a file was
changed while disconnected, restore the source corresponding to the live
code before enabling a fresh observer, or restart the program.

Disconnect, terminate, and transport teardown stop and join the
session-owned, tracing-suppressed observer before retiring its source
state. Reattaching starts with fresh settings: omission disables reload,
and enabling it again creates one new observer. Fork children do not join
or reuse the parent's worker.

## Deliberate upstream differences and deferred categories

The configuration field names, default roots/patterns, and seconds-based
interval follow upstream debugpy. The implementation is intentionally
conservative rather than an `importlib.reload()` equivalent:

- Module/class initialization is not re-executed. Editing module constants,
  imports, class attributes, signatures, or other structural statements
  requires restarting or application-owned reload.
- Arbitrary decorated functions/classes, properties, custom metaclasses,
  generic definitions, definitions nested in conditional module/class
  statements, and objects no longer reachable through their module/class
  binding are not supported. Line shifts affecting unsupported definitions
  can also reject a file.
- Already-created nested closures, arbitrary object graphs, dependent
  modules, and active frames are not migrated.
- Upstream `__xreload_old_new__` and `__xreload_after_reload_update__` hooks
  are not invoked; files defining these hooks are rejected, not reported
  as equivalent reloads.
- Exclusions always win, including file exclusions that also match an
  include. Unlike upstream's include-first file test, an explicit exclusion
  is never silently overridden by `**/*.py`.
- Malformed settings fail the launch/attach request rather than silently
  falling back to defaults.

Native coverage exercises same-session launch and attach, retained
references/instances, invalid-to-valid recovery, breakpoint rebinding,
stepping, active frames, and enabled/disabled/enabled reattachment on both
tracing backends. Interpreter/platform combinations not run locally remain
the responsibility of the repository's normal CI matrix.
