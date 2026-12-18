# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Cross-platform code injection for Python processes.

Provides code injection into running Python processes using platform-specific
mechanisms:
- Linux: gdb + native .so library
- macOS: lldb + native .dylib library
- Windows: CreateRemoteThread + LoadLibrary DLL injection

Originally based on pydevd's add_code_to_python_process.py.
"""

import os
import re
import signal
import subprocess
import sys

from debugpy.common import log
from debugpy.common import _pid_attach_gate as gate


# Platform detection
IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
IS_MAC = sys.platform == "darwin"

# Conservative whitelist for shared-library names supplied via
# DEBUGPY_GDB_SCAN_SHARED_LIBRARIES. These names are passed to gdb's
# "sharedlibrary" command, so we only allow characters that can legitimately
# appear in a library path and reject anything that could be used to smuggle
# extra gdb commands.
_SAFE_LIB_NAME = re.compile(r"^[A-Za-z0-9._+/\\:-]+$")


def _resolve_tool(name):
    """Return the absolute path to an external debugger tool, or raise.

    Resolving via :func:`shutil.which` (rather than relying on the shell to
    search ``PATH`` at exec time) means injection always runs a fully-qualified
    executable, which is both required for ``shell=False`` and avoids any
    ambiguity about which binary is launched.
    """
    import shutil

    path = shutil.which(name)
    if path is None:
        return None
    return os.path.realpath(path)


def inject_code(
    pid,
    python_code,
    show_debug_info=0,
    *,
    expected_identity=None,
    deadline=None,
    cancel_event=None,
    detach_marker=None,
    prefer_lldb=False,
):
    """Inject and execute Python code in a running process.

    Returns the actual PID that was injected into. On Windows, this may
    differ from the input pid if the target is a launcher stub process.
    On Linux/macOS, always returns the input pid.

    Args:
        pid: Process ID of the target Python process
        python_code: Python code string to execute.
            On Linux/macOS, quotes and newlines are forbidden (gdb/lldb limitation).
            On Windows, code is passed via shared memory so these restrictions
            do not apply.
        show_debug_info: Debug verbosity level (0=off)

    Raises:
        RuntimeError: If injection fails or platform is not supported
    """
    if IS_WINDOWS:
        return _inject_windows(
            pid,
            python_code,
            show_debug_info,
            expected_identity=expected_identity,
            deadline=deadline,
            cancel_event=cancel_event,
        )
    else:
        # gdb/lldb pass code as a command-line string — no quotes or newlines
        forbidden = {'"', "'", "\r", "\n"}
        if forbidden & set(python_code):
            raise ValueError(
                "Injected code cannot contain quotes or newlines. "
                "Use semicolons to separate statements."
            )
        if IS_LINUX:
            linux_kwargs = {}
            if prefer_lldb:
                linux_kwargs["prefer_lldb"] = True
            if detach_marker is not None:
                linux_kwargs["detach_marker"] = detach_marker
            _inject_linux(
                pid,
                python_code,
                show_debug_info,
                expected_identity,
                deadline,
                cancel_event,
                **linux_kwargs,
            )
        elif IS_MAC:
            if detach_marker is not None:
                _inject_mac(
                    pid,
                    python_code,
                    show_debug_info,
                    expected_identity,
                    deadline,
                    cancel_event,
                    detach_marker=detach_marker,
                )
            else:
                _inject_mac(
                    pid,
                    python_code,
                    show_debug_info,
                    expected_identity,
                    deadline,
                    cancel_event,
                )
        else:
            raise RuntimeError(
                f"Code injection not supported on platform: {sys.platform}"
            )
        return pid


def _get_native_library():
    """Find the appropriate native library for the current platform/architecture."""
    binaries_dir = os.path.join(os.path.dirname(__file__), "binaries")

    if IS_LINUX:
        # Linux: attach_linux_amd64.so (or other architectures)
        import platform

        arch = platform.machine()
        if arch in ("x86_64", "AMD64"):
            filename = "attach_linux_amd64.so"
        elif arch in ("aarch64", "arm64"):
            filename = "attach_linux_aarch64.so"
        elif arch.startswith("arm"):
            filename = "attach_linux_arm.so"
        elif arch == "i686":
            filename = "attach_linux_x86.so"
        else:
            raise RuntimeError(f"No native library for Linux architecture: {arch}")

    elif IS_MAC:
        # macOS: attach_x86_64.dylib or attach_arm64.dylib
        import platform

        arch = platform.machine()
        if arch == "arm64":
            filename = "attach_arm64.dylib"
        else:
            filename = "attach_x86_64.dylib"
    else:
        raise RuntimeError(f"No native library for platform: {sys.platform}")

    filepath = os.path.realpath(os.path.join(binaries_dir, filename))
    if not os.path.exists(filepath):
        raise RuntimeError(
            f"Native library not found: {filepath}\n"
            f"Available in {binaries_dir}: {os.listdir(binaries_dir) if os.path.exists(binaries_dir) else '(directory missing)'}"
        )

    return filepath


def _run_debugger(cmd, env, deadline, cancel_event=None):
    if deadline is None and cancel_event is None:
        subprocess.check_call(cmd, env=env)
        return
    left = gate.remaining(deadline)
    if left is not None and left <= 0.5:
        raise TimeoutError("Insufficient original PID attach budget for native cleanup")
    process = subprocess.Popen(
        cmd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    output = b""
    interrupt_diagnostic = ""
    try:
        interrupted = None
        while True:
            left = gate.remaining(deadline)
            if cancel_event is not None and cancel_event.is_set():
                interrupted = "owner cancellation"
            elif left is not None and left <= 0.5:
                interrupted = "budget reserved for native cleanup"
            if interrupted is not None:
                interrupt_budget = left
                break
            try:
                output, _ = process.communicate(
                    timeout=0.1 if left is None else min(0.1, left - 0.5)
                )
                break
            except subprocess.TimeoutExpired:
                continue
        if interrupted is not None:
            # Interrupt the debugger first, allowing its normal inferior detach.
            # Never signal the target, a terminal, or a process selected by name.
            process.send_signal(signal.SIGINT)
            try:
                left = gate.remaining(deadline)
                output, _ = process.communicate(
                    timeout=0.2 if left is None else min(0.2, left)
                )
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    left = gate.remaining(deadline)
                    output, _ = process.communicate(
                        timeout=0.2 if left is None else min(0.2, left)
                    )
                except subprocess.TimeoutExpired:
                    process.kill()
                    output, _ = process.communicate()
            interrupt_diagnostic = (
                f"Native debugger interrupted by {interrupted}; "
                f"remaining budget (s)={interrupt_budget}\n"
            )
            raise TimeoutError(
                "Native debugger was cancelled or exceeded the original PID attach budget; "
                "admitted target work may be partially initialized. No retry is safe."
            )
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, cmd)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        if output:
            sys.stderr.write(output[-65536:].decode("utf-8", "replace"))
        # The attach worker retains only the tail of the combined output.
        if interrupt_diagnostic:
            separator = "\n" if output and not output.endswith(b"\n") else ""
            sys.stderr.write(separator + interrupt_diagnostic)
        if output or interrupt_diagnostic:
            sys.stderr.flush()


_DEBUGGER_STRIP_PYTHON_ENV = (
    "PYTHONDEVMODE",
    "PYTHONHOME",
    "PYTHONIOENCODING",
    "PYTHONPATH",
    "PYTHONPLATLIBDIR",
    "PYTHONSAFEPATH",
    "PYTHONSTARTUP",
    "PYTHONWARNINGS",
)


def _sanitized_debugger_env():
    # System gdb/lldb embed their own Python runtime; SWIG bindings in LLDB can
    # segfault during module initialization when PYTHONWARNINGS=error is set.
    env = os.environ.copy()
    for name in _DEBUGGER_STRIP_PYTHON_ENV:
        env.pop(name, None)
    return env


def _gdb_identity_guard(pid, identity):
    path = os.path.abspath(gate.__file__)
    source = f"""\
import gdb
try:
    scope = {{"__file__": {path!r}, "__name__": "_debugpy_native_identity"}}
    with open({path!r}, encoding="utf-8") as stream:
        exec(compile(stream.read(), {path!r}, "exec"), scope)
    actual_pid = gdb.selected_inferior().pid
    if actual_pid != {pid!r} or scope["process_identity"](actual_pid) != {identity!r}:
        raise RuntimeError("PID attach target identity changed after native attach")
except BaseException as error:
    # Name the real cause; refusal below runs even if reporting fails.
    try:
        print("PID attach native guard failed: " + type(error).__name__ + ": " + str(error))
    except BaseException:
        pass
    finally:
        try:
            gdb.execute("detach")
        finally:
            gdb.execute("quit 1")
"""
    return "python exec({!r})".format(source)


def _inject_linux_gdb(
    pid,
    python_code,
    show_debug_info,
    expected_identity=None,
    deadline=None,
    cancel_event=None,
):
    """Inject code into a Linux process using gdb."""
    target_lib = _get_native_library()
    target_lib_name = os.path.splitext(os.path.basename(target_lib))[0]

    gdb = _resolve_tool("gdb")
    if gdb is None:
        raise RuntimeError(
            "gdb not found. Install gdb to enable attach-to-pid on Python < 3.14."
        )

    is_debug = 0  # Debug build flag for the native library

    # argv list passed directly to gdb (shell=False): each gdb command is its
    # own argument value, with no surrounding shell quoting. The double quotes
    # inside the dlopen/DoAttach commands are part of gdb's expression syntax,
    # not shell quoting, so they remain in the argument.
    cmd = [
        gdb,
        "--nw",  # No GUI interface
        "--nh",  # No ~/.gdbinit
        "--nx",  # No .gdbinit
        "--pid",
        str(pid),
        "--batch",
    ]
    if expected_identity is not None:
        cmd += [
            "--eval-command",
            "set confirm off",
            "--eval-command",
            _gdb_identity_guard(pid, expected_identity),
        ]

    # Check for environment variable to limit shared library scanning
    # This can speed up attach significantly on some systems
    gdb_scan_libs = os.environ.get("DEBUGPY_GDB_SCAN_SHARED_LIBRARIES", "").strip()
    if gdb_scan_libs:
        log.info("DEBUGPY_GDB_SCAN_SHARED_LIBRARIES set: {0}", gdb_scan_libs)
        cmd += ["--init-eval-command", "set auto-solib-add off"]
        for lib in gdb_scan_libs.split(","):
            lib = lib.strip()
            if not lib:
                continue
            if not _SAFE_LIB_NAME.match(lib):
                raise ValueError(
                    "Invalid library name in DEBUGPY_GDB_SCAN_SHARED_LIBRARIES: "
                    f"{lib!r}"
                )
            cmd += ["--eval-command", f"sharedlibrary {lib}"]

    cmd += ["--eval-command", "set scheduler-locking off"]  # Prevent deadlock
    cmd += ["--eval-command", "set architecture auto"]

    # Load our native library and call DoAttach
    cmd += [
        "--eval-command",
        f'call (void*)dlopen("{target_lib}", 2)',
        "--eval-command",
        "call (char*)dlerror()",
        "--eval-command",
        f"sharedlibrary {target_lib_name}",
        "--eval-command",
        f'call (int)DoAttach({is_debug}, "{python_code}", {show_debug_info})',
        "--eval-command",
        "detach",
    ]

    log.info("Running gdb injection: {0}", cmd)

    env = _sanitized_debugger_env()

    try:
        _run_debugger(cmd, env, deadline, cancel_event)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"gdb injection failed with exit code {e.returncode}") from e
    except FileNotFoundError:
        raise RuntimeError(
            "gdb not found. Install gdb to enable attach-to-pid on Python < 3.14."
        ) from None


def _inject_lldb(
    pid,
    python_code,
    show_debug_info,
    expected_identity=None,
    deadline=None,
    cancel_event=None,
    *,
    detach_marker=None,
    missing_lldb_error="lldb not found.",
):
    """Inject code into a Linux or macOS process using lldb."""
    target_lib = _get_native_library()
    # Resolve the helper path to avoid ../../ traversals
    lldb_helper = os.path.realpath(
        os.path.join(os.path.dirname(__file__), "helpers", "lldb_prepare.py")
    )

    if not os.path.exists(lldb_helper):
        raise RuntimeError(f"lldb helper script not found: {lldb_helper}")

    lldb = _resolve_tool("lldb")
    if lldb is None:
        raise RuntimeError(missing_lldb_error)

    is_debug = 0  # Debug build flag

    pre_identity = None
    pre_stopped = False
    if sys.platform == "darwin":
        try:
            pre_flags, pre_status, pre_identity = gate.darwin_bsd_status(pid)
            pre_stopped = (
                pre_flags & gate.DARWIN_PROC_FLAG_TRACED
            ) == 0 and pre_status == gate.DARWIN_SSTOP
        except OSError:
            pass

    # argv list passed directly to lldb (shell=False): each "-o" command is its
    # own argument value with no surrounding shell quoting.
    extra_args = ""
    if expected_identity is not None:
        import json
        import shlex

        extra_args = " {} {} {} {}".format(
            shlex.quote(os.path.abspath(gate.__file__)),
            pid,
            shlex.quote(json.dumps(expected_identity)),
            deadline or 0,
        )
    if pre_stopped:
        extra_args += " --pre-stopped"
    if detach_marker is not None:
        import shlex

        extra_args += " --detach-marker {}".format(shlex.quote(detach_marker))
    cmd = [
        lldb,
        "--no-lldbinit",
        "--batch",
        "--script-language",
        "Python",
        "-o",
        f"process attach --pid {pid}",
        "-o",
        f'command script import "{lldb_helper}"',
        "-o",
        f'load_lib_and_attach "{target_lib}" {is_debug} "{python_code}" {show_debug_info}{extra_args}',
        "-o",
        "script import os, lldb_prepare; os._exit(1 if lldb_prepare.attach_failed else 0)",
    ]

    log.info("Running lldb injection: {0}", cmd)

    env = _sanitized_debugger_env()

    try:
        _run_debugger(cmd, env, deadline, cancel_event)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(
            f"lldb injection failed with exit code {e.returncode}"
        ) from e
    except FileNotFoundError:
        raise RuntimeError(missing_lldb_error) from None
    finally:
        try:
            if pre_identity is not None and not pre_stopped:
                if gate.resume_darwin_stopped_process(
                    pid, pre_identity, pre_stopped=pre_stopped
                ):
                    log.info("Resumed PID {0} left in SSTOP after lldb detach", pid)
        finally:
            if detach_marker is not None:
                try:
                    os.unlink(detach_marker)
                except FileNotFoundError:
                    pass


def _inject_linux_lldb(
    pid,
    python_code,
    show_debug_info,
    expected_identity=None,
    deadline=None,
    cancel_event=None,
    *,
    detach_marker=None,
):
    """Inject code into a Linux process using lldb."""
    _inject_lldb(
        pid,
        python_code,
        show_debug_info,
        expected_identity,
        deadline,
        cancel_event,
        detach_marker=detach_marker,
        missing_lldb_error=(
            "lldb not found. Install lldb to enable attach-to-pid with "
            "--linux-attach-prefer-lldb."
        ),
    )


def _inject_linux(
    pid,
    python_code,
    show_debug_info,
    expected_identity=None,
    deadline=None,
    cancel_event=None,
    *,
    prefer_lldb=False,
    detach_marker=None,
):
    """Inject code into a Linux process using gdb by default or lldb if requested."""
    try:
        if prefer_lldb:
            if _resolve_tool("lldb") is not None:
                _inject_linux_lldb(
                    pid,
                    python_code,
                    show_debug_info,
                    expected_identity,
                    deadline,
                    cancel_event,
                    detach_marker=detach_marker,
                )
                return
            if _resolve_tool("gdb") is None:
                raise RuntimeError(
                    "lldb not found on PATH, and fallback gdb was also not found. "
                    "Install lldb or gdb to enable attach-to-pid on Python < 3.14."
                )
            msg = (
                "--linux-attach-prefer-lldb was requested, but 'lldb' was not found "
                "on PATH; falling back to gdb."
            )
            log.warning("{0}", msg)
            sys.stderr.write(msg + "\n")
            sys.stderr.flush()
        _inject_linux_gdb(
            pid,
            python_code,
            show_debug_info,
            expected_identity,
            deadline,
            cancel_event,
        )
    finally:
        if detach_marker is not None:
            try:
                os.unlink(detach_marker)
            except FileNotFoundError:
                pass


def _inject_mac(
    pid,
    python_code,
    show_debug_info,
    expected_identity=None,
    deadline=None,
    cancel_event=None,
    *,
    detach_marker=None,
):
    """Inject code into a macOS process using lldb."""
    _inject_lldb(
        pid,
        python_code,
        show_debug_info,
        expected_identity,
        deadline,
        cancel_event,
        detach_marker=detach_marker,
        missing_lldb_error="lldb not found. This should be available by default on macOS.",
    )


def _inject_windows(
    pid,
    python_code,
    show_debug_info,
    *,
    expected_identity=None,
    deadline=None,
    cancel_event=None,
):
    """Inject code into a Windows process using DLL injection.
    
    Returns the actual PID injected into (may differ from input if a launcher stub).
    """
    from debugpy.server.injection.windows import inject_windows

    if expected_identity is None and deadline is None and cancel_event is None:
        return inject_windows(pid, python_code, show_debug_info)
    return inject_windows(
        pid,
        python_code,
        show_debug_info,
        expected_identity=expected_identity,
        deadline=deadline,
        cancel_event=cancel_event,
    )
