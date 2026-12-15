# 0002 — Attach to running processes via native PID code injection

- **Status:** Accepted
- **Deciders:** debugpy v2 team
- **Related:** `server/injection/inject.py`, `server/injection/{posix,windows,binaries,helpers}/`
- **Lineage:** Originally based on pydevd's `add_code_to_python_process.py`.

## Context

"Attach to process by PID" lets a developer debug a Python program that is
already running and was *not* started under debugpy. The debug server therefore
has to be loaded into a foreign, live process that has no cooperating debug
hook. Each OS exposes a different low-level mechanism to make a running process
execute our bootstrap code, and each is inherently fragile (it manipulates a
process from the outside).

## Decision

Inject a small Python bootstrap into the target process using **native,
platform-specific mechanisms**, and quarantine all of that complexity under
`server/injection/`:

- **Linux:** `gdb` drives a native `.so` helper.
- **macOS:** `lldb` drives a native `.dylib` helper.
- **Windows:** `CreateRemoteThread` + `LoadLibrary` DLL injection; the injected
  code is passed via shared memory.

`inject.inject_code(pid, python_code)` is the single cross-platform entry point;
it dispatches on `sys.platform`. Because gdb/lldb pass the payload as a
command-line string, on POSIX the injected code **must not contain quotes or
newlines** (statements are separated with semicolons); this is validated up
front. Windows has no such restriction because it uses shared memory.

On Windows the supplied PID may be a *launcher stub* (e.g. a venv `python.exe`
shim); injection resolves and returns the **actual** interpreter PID, which may
differ from the input. On POSIX the input PID is always returned.

### Coordinated recovery after remote scheduling (#163)

The adapter request or foreground PID CLI owns one attempt, not a general retry
service. `common.pid_attach` remains a pure policy seam. Its adjacent
`pid_attach_session.Attempt` owns the protected control listener, short explicit
lock, candidate credentials, process identity, and original monotonic deadline.
Filename-launched workers remove their server directory from the import path
before loading dependencies, so `server/inspect` cannot shadow stdlib `inspect`.
Both remote and native payloads execute the same standalone stdlib-only gate
before importing debugpy, the native attach module, or thread preparation.
Native payloads path-load the private script, keeping configuration and
credentials out of debugger argv and independent of the Windows 4095-byte payload
limit. Control frames are limited to 4 KiB and exception reports to 64 KiB, with
explicit traceback truncation. Script deletion is cleanup, never authorization.

Remote generation 0 can either consume its one-time grant or be permanently
withdrawn in the same transition that selects native generation 1. Consumption
precedes the reply. A lost reply can therefore cause zero initializations, never
two. Import, configuration, tracing, or connection failures after admission are
potentially partial and have no retry/reset transition. The existing server API
additionally reserves startup atomically before configuration; ordinary sequential
preconnection validation failures outside coordinated PID startup remain retryable.

Use the existing process-spawn timeout once, beginning before dispatch. The
remote window is `min(5 seconds, timeout / 3)`; fixed-backend helpers and elevation
inherit what remains. Zero disables automatic recovery, not the mandatory gate.
Malformed/non-finite budgets cannot enable recovery. Helpers receive private
descriptors rather than another ordinary `--pid` CLI invocation. Elevated workers
must identify themselves and report an outcome; terminal dispatch is not success
or evidence that recovery is safe.

Native process binding is checked at the actual operation boundary:

- Windows retains a query/synchronize process handle for the attempt and checks
  creation identity on the injection handle before any remote memory/DLL work.
  The target preamble uses the owner's retained-handle check at admission rather
  than importing `ctypes` itself: on Python 3.14, that import would load
  `threading` before the admitted bootstrap can prepare the real main thread.
- Linux retains the original `/proc` directory identity; gdb validates its attached
  inferior before `dlopen`/`DoAttach`, and detaches on mismatch.
- macOS compares process creation identity against the attached `SBProcess` before
  evaluating any inferior expression; the helper detaches on all exit paths.

An unprovable identity or inaccessible loopback coordination endpoint is an
explicit failure, not permission to skip the gate. Native debuggers are supervised
within the original deadline, with cancellation propagated to the actual helper.
This is not a sandbox or a guarantee of rolling back arbitrary native/interpreter
effects. In particular, admitted target work can still be in flight after
cancellation; an unconfirmed privileged-helper exit is reported, not called cleanup.

Success still belongs to the existing authenticated Connection registration, not
the gate, startup API return, TCP connect, or helper exit. A narrow private
versioned receipt correlates attempt, candidate, and target. The target relays the
broker receipt to its local owner, so remote brokers do not need CLI-loopback
access. Missing receipt support fails explicitly. The Session checks its exact
current request before component publication; later DAP reattachment of a surviving
Connection remains independent of one-time injection admission.

## Building and packaging helpers

The [native build workflow](../../.github/workflows/attach_to_process.yml) builds
Linux x86_64, aarch64, ARM32 (armv7l hard-float), and x86 libraries, Windows x64,
x86, and ARM64 DLLs, and both macOS dylibs. Linux builds use manylinux glibc 2.28
images, except ARM32, which uses glibc 2.31. Each Linux library must execute a
Python payload through `DoAttach` on CPython 3.12 and 3.13 before upload.

The workflow retains the `injection-so-linux`, `injection-dlls-windows`, and
`injection-dylib-macos` artifacts, assembles their outputs into the package, and
uploads the full source distribution as `injection-distributions`. The source
distribution retains all nine libraries and the LLDB helper. Each native wheel
retains the libraries selected for its platform and architecture, including the
x86 DLL for 64-bit Windows. The [CI wheel matrix](../../CONTRIBUTING.md#ci-wheel-builds)
uploads six wheels, then verifies their tags, installed packages, and applicable
native attach paths in seven native install checks. The single macOS CPython 3.14
universal2 build uses both architecture flags and must pass `lipo` verification
for both extension slices; ARM64 and Intel runners install the same archive and
exercise the existing sudo/LLDB path natively. Thin macOS wheels and Rosetta
execution are excluded, as are the other unsupported targets listed in the matrix.
The workflow does not publish a release or update the checked-in binaries
automatically. When refreshing helpers, retain
the build's matching artifacts under `src/debugpy/server/injection/binaries/`.

## Consequences

- ✅ The fragile, OS-specific attach machinery is fully isolated behind one
  module and one function; the rest of `server` is platform-agnostic.
- ✅ Native helper binaries live under `injection/binaries/`, keeping prebuilt
  artifacts out of the pure-Python tree.
- ⚠️ Requires platform debuggers/permissions at runtime (`gdb`/`lldb`, ptrace
  scope on Linux, appropriate privileges on Windows). Failure modes are
  environmental, not logic bugs, and surface as `RuntimeError`.
- ⚠️ The POSIX quote/newline restriction is a real constraint on what bootstrap
  code can look like; keep the injected payload minimal and semicolon-separated.
- ⚠️ Windows PID resolution means callers must use the **returned** PID, not the
  one they passed in.
