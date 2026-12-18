# License: EPL
from __future__ import annotations

from _thread import _local
import os
import re
import shutil
import sys
from typing import Generator
from _pydev_bundle._pydev_saved_modules import threading
from _pydevd_bundle.pydevd_constants import (
    get_global_debugger,
    IS_WINDOWS,
    IS_JYTHON,
    get_current_thread_id,
    sorted_dict_repr,
    set_global_debugger,
    DebugInfoHolder,
    PYDEVD_USE_SYS_MONITORING,
    IS_PY313_OR_GREATER,
)
from _pydev_bundle import pydev_log
from collections.abc import Mapping
from contextlib import contextmanager
from _pydevd_bundle import pydevd_constants, pydevd_defaults
from _pydevd_bundle.pydevd_defaults import PydevdCustomization
import ast
from pathlib import Path

# ===============================================================================
# Things that are dependent on having the pydevd debugger
# ===============================================================================

pydev_src_dir: str = os.path.dirname(os.path.dirname(__file__))

_arg_patch: _local = threading.local()


@contextmanager
def skip_subprocess_arg_patch() -> Generator[None, Any, None]:
    _arg_patch.apply_arg_patching = False
    try:
        yield
    finally:
        _arg_patch.apply_arg_patching = True


def _get_apply_arg_patching() -> os.Any | bool:
    return getattr(_arg_patch, "apply_arg_patching", True)


def _get_setup_updated_with_protocol_and_ppid(setup, is_exec=False):
    if setup is None:
        setup = {}
    setup = setup.copy()
    # Discard anything related to the protocol (we'll set the the protocol based on the one
    # currently set).
    setup.pop(pydevd_constants.ARGUMENT_HTTP_JSON_PROTOCOL, None)
    setup.pop(pydevd_constants.ARGUMENT_JSON_PROTOCOL, None)
    setup.pop(pydevd_constants.ARGUMENT_QUOTED_LINE_PROTOCOL, None)

    if not is_exec:
        # i.e.: The ppid for the subprocess is the current pid.
        # If it's an exec, keep it what it was.
        setup[pydevd_constants.ARGUMENT_PPID] = os.getpid()

    protocol: str = pydevd_constants.get_protocol()
    if protocol == pydevd_constants.HTTP_JSON_PROTOCOL:
        setup[pydevd_constants.ARGUMENT_HTTP_JSON_PROTOCOL] = True

    elif protocol == pydevd_constants.JSON_PROTOCOL:
        setup[pydevd_constants.ARGUMENT_JSON_PROTOCOL] = True

    elif protocol == pydevd_constants.QUOTED_LINE_PROTOCOL:
        setup[pydevd_constants.ARGUMENT_QUOTED_LINE_PROTOCOL] = True

    elif protocol == pydevd_constants.HTTP_PROTOCOL:
        setup[pydevd_constants.ARGUMENT_HTTP_PROTOCOL] = True

    else:
        pydev_log.debug("Unexpected protocol: %s", protocol)

    mode: str = pydevd_defaults.PydevdCustomization.DEBUG_MODE
    if mode:
        setup["debug-mode"] = mode

    preimport: str = pydevd_defaults.PydevdCustomization.PREIMPORT
    if preimport:
        setup["preimport"] = preimport

    if DebugInfoHolder.PYDEVD_DEBUG_FILE:
        setup["log-file"] = DebugInfoHolder.PYDEVD_DEBUG_FILE

    if DebugInfoHolder.DEBUG_TRACE_LEVEL:
        setup["log-level"] = DebugInfoHolder.DEBUG_TRACE_LEVEL

    return setup


class _LastFutureImportFinder(ast.NodeVisitor):
    def __init__(self) -> None:
        self.last_future_import_found = None

    def visit_ImportFrom(self, node) -> None:
        if node.module == "__future__":
            self.last_future_import_found: ast.ImportFrom = node


def _get_offset_from_line_col(code, line, col):
    offset = 0
    for i, line_contents in enumerate(code.splitlines(True)):
        if i == line:
            offset += col
            return offset
        else:
            offset += len(line_contents)

    return -1


def _separate_future_imports(code):
    """
    :param code:
        The code from where we want to get the __future__ imports (note that it's possible that
        there's no such entry).

    :return tuple(str, str):
        The return is a tuple(future_import, code).

        If the future import is not available a return such as ('', code) is given, otherwise, the
        future import will end with a ';' (so that it can be put right before the pydevd attach
        code).
    """
    try:
        node = ast.parse(code, "<string>", "exec")
        visitor = _LastFutureImportFinder()
        visitor.visit(node)

        if visitor.last_future_import_found is None:
            return "", code

        node: ast.ImportFrom = visitor.last_future_import_found
        offset = -1
        if hasattr(node, "end_lineno") and hasattr(node, "end_col_offset"):
            # Python 3.8 onwards has these (so, use when possible).
            line, col = node.end_lineno, node.end_col_offset
            offset = _get_offset_from_line_col(code, line - 1, col)  # ast lines are 1-based, make it 0-based.

        else:
            # end line/col not available, let's just find the offset and then search
            # for the alias from there.
            line, col = node.lineno, node.col_offset
            offset: int = _get_offset_from_line_col(code, line - 1, col)  # ast lines are 1-based, make it 0-based.
            if offset >= 0 and node.names:
                from_future_import_name: str = node.names[-1].name
                i = code.find(from_future_import_name, offset)
                if i < 0:
                    offset = -1
                else:
                    offset = i + len(from_future_import_name)

        if offset >= 0:
            for i in range(offset, len(code)):
                if code[i] in (" ", "\t", ";", ")", "\n"):
                    offset += 1
                else:
                    break

            future_import = code[:offset]
            code_remainder = code[offset:]

            # Now, put '\n' lines back into the code remainder (we had to search for
            # `\n)`, but in case we just got the `\n`, it should be at the remainder,
            # not at the future import.
            while future_import.endswith("\n"):
                future_import = future_import[:-1]
                code_remainder = "\n" + code_remainder

            if not future_import.endswith(";"):
                future_import += ";"
            return future_import, code_remainder

        # This shouldn't happen...
        pydev_log.info("Unable to find line %s in code:\n%r", line, code)
        return "", code

    except:
        pydev_log.exception("Error getting from __future__ imports from: %r", code)
        return "", code


_PYDEVD_ACCESS_TOKEN_ENV = "PYDEVD_ACCESS_TOKEN"
_PYDEVD_CLIENT_ACCESS_TOKEN_ENV = "PYDEVD_CLIENT_ACCESS_TOKEN"


def _get_pydevd_tokens() -> dict[str, str]:
    from pydevd import SetupHolder

    setup = SetupHolder.setup
    if not setup:
        return {}
    tokens: dict[str, str] = {}
    access_token = setup.get("access-token")
    if access_token:
        tokens[_PYDEVD_ACCESS_TOKEN_ENV] = str(access_token)
    client_access_token = setup.get("client-access-token")
    if client_access_token:
        tokens[_PYDEVD_CLIENT_ACCESS_TOKEN_ENV] = str(client_access_token)
    return tokens


def _with_pydevd_tokens_env(env):
    tokens = _get_pydevd_tokens()
    if not tokens:
        return env
    new_env = os.environ.copy() if env is None else dict(env)
    use_bytes = bool(new_env) and all(isinstance(k, bytes) for k in new_env)
    for key, val in tokens.items():
        if IS_WINDOWS:
            for existing in [k for k in new_env if isinstance(k, str) and k.upper() == key]:
                del new_env[existing]
            new_env[key] = val
        else:
            key_bytes = os.fsencode(key)
            new_env.pop(key, None)
            new_env.pop(key_bytes, None)
            if use_bytes:
                new_env[key_bytes] = os.fsencode(val)
            else:
                new_env[key] = val
    return new_env


def _with_pydevd_tokens_env_list(env_list):
    tokens = _get_pydevd_tokens()
    if not tokens:
        return env_list
    if env_list is None:
        if hasattr(os, "environb"):
            base = [k + b"=" + v for k, v in os.environb.items()]
        else:
            base = [os.fsencode(k) + b"=" + os.fsencode(v) for k, v in os.environ.items()]
    else:
        base = list(env_list)
    token_prefixes = tuple(os.fsencode(k) + b"=" for k in tokens)
    result = [
        entry for entry in base if not any(os.fsencode(entry).startswith(prefix) for prefix in token_prefixes)
    ]
    for key, val in tokens.items():
        result.append(os.fsencode(key) + b"=" + os.fsencode(val))
    return result


def _get_python_c_args(host, port, code, args, setup) -> bytes | str:
    setup = _get_setup_updated_with_protocol_and_ppid(setup)
    # Keep access tokens off the child's command line; the process-creation hooks
    # pass them via popped environment variables instead.
    setup.pop("access-token", None)
    setup.pop("client-access-token", None)

    # i.e.: We want to make the repr sorted so that it works in tests.
    setup_repr = setup if setup is None else (sorted_dict_repr(setup))

    # Normalize code to str for processing if it's bytes (can happen on Linux/WSL
    # with loky/joblib subprocesses). We'll convert back to the original type at the end.
    code_is_bytes: bool = isinstance(code, bytes)
    if code_is_bytes:
        code: str = code.decode("utf-8")

    future_imports: str = ""
    if "__future__" in code:
        # If the code has a __future__ import, we need to be able to strip the __future__
        # imports from the code and add them to the start of our code snippet.
        future_imports, code = _separate_future_imports(code)

    result: str = (
        "%simport sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config(%r, %r); "
        "pydevd.settrace(host=%r, port=%s, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=%r, client_access_token=%r, __setup_holder__=%s); "
        "%s"
    ) % (
        future_imports,
        pydev_src_dir,
        pydevd_constants.get_protocol(),
        PydevdCustomization.DEBUG_MODE,
        host,
        port,
        None,
        None,
        setup_repr,
        code,
    )

    # Convert back to the original type if it was bytes
    if code_is_bytes:
        result: bytes = result.encode("utf-8")

    return result


def _get_host_port():
    import pydevd

    host, port = pydevd.dispatch()
    return host, port


def _is_managed_arg(arg) -> bool:
    pydevd_py = _get_str_type_compatible(arg, "pydevd.py")
    if arg.endswith(pydevd_py):
        return True
    return False


def _on_forked_process(setup_tracing=True) -> None:
    pydevd_constants.after_fork()
    pydev_log.initialize_debug_stream(reinitialize=True)

    if setup_tracing:
        pydev_log.debug("pydevd on forked process: %s", os.getpid())

    import pydevd

    pydevd.threadingCurrentThread().__pydevd_main_thread = True
    pydevd.settrace_forked(setup_tracing=setup_tracing)


def _on_set_trace_for_new_thread(global_debugger) -> None:
    if global_debugger is not None:
        if not PYDEVD_USE_SYS_MONITORING:
            global_debugger.enable_tracing()


def _get_str_type_compatible(s, args):
    """
    This method converts `args` to byte/unicode based on the `s' type.
    """
    if isinstance(args, (list, tuple)):
        ret = []
        for arg in args:
            if type(s) == type(arg):
                ret.append(arg)
            else:
                if isinstance(s, bytes):
                    ret.append(arg.encode("utf-8"))
                else:
                    ret.append(arg.decode("utf-8"))
        return ret
    else:
        if type(s) == type(args):
            return args
        else:
            if isinstance(s, bytes):
                return args.encode("utf-8")
            else:
                return args.decode("utf-8")


# ===============================================================================
# Things related to monkey-patching
# ===============================================================================
def is_python(path) -> bool:
    single_quote, double_quote = _get_str_type_compatible(path, ["'", '"'])

    if path.endswith(single_quote) or path.endswith(double_quote):
        path = path[1 : len(path) - 1]
    filename = os.path.basename(path).lower()
    for name in _get_str_type_compatible(filename, ["python", "jython", "pypy"]):
        if filename.find(name) != -1:
            return True

    return False


def _which(command, path=None, cwd=None):
    """
    shutil.which variant where relative PATH entries are resolved
    against cwd (the child process working directory) when it is given,
    so the result does not depend on this process's working directory.
    """
    if cwd is None:
        return shutil.which(command, path=path)

    if path is None:
        path = os.environ.get("PATH", os.defpath)
    for entry in path.split(os.pathsep):
        if not os.path.isabs(entry):
            entry = os.path.join(os.fsdecode(cwd), entry)
        candidate = os.path.join(entry, command)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return os.path.abspath(candidate)
    return None


def _binfmt_misc_has_handlers():
    try:
        entries = os.listdir("/proc/sys/fs/binfmt_misc")
    except Exception:
        return False
    return any(entry not in ("register", "status") for entry in entries)


def _shebang_program_is_launchable(path):
    """
    Whether the file at path is in a format the kernel can execute
    at all: a script (a #! line, whose own launch the caller checks
    separately) or a native binary (an ELF or Mach-O magic). A plain
    file in neither format fails with ENOEXEC, unless a binfmt_misc
    handler is registered that could run it (i.e.: Wine for a PE
    binary), which cannot be ruled out from the magic alone. A file
    that cannot be read here (i.e.: an execute-only binary) is
    treated as launchable, since its format cannot be determined.
    """
    try:
        with open(path, "rb") as stream:
            magic = stream.read(4)
    except Exception:
        return True
    if magic.startswith(
        (b"#!", b"\x7fELF", b"\xfe\xed\xfa", b"\xce\xfa\xed", b"\xcf\xfa\xed", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")
    ):
        return True
    return _binfmt_misc_has_handlers()


def _parse_shebang(path, cwd=None, env=None) -> tuple[str, list[str], str, bool, str] | None:
    """
    :return:
        A tuple (interpreter, interpreter_args, resolved_path, via_env,
        program) if the file at path starts with a shebang pointing at a
        python interpreter, None otherwise. resolved_path is the path
        actually read (the script resolved through PATH when path is a
        bare name). Relative paths are resolved against cwd when it is
        given (the child process working directory for subprocess
        launches). program is the program named by the shebang itself
        (the interpreter for a direct shebang, the env program for an
        env shebang).
    """
    target = path
    if os.path.dirname(os.fsdecode(path)):
        if cwd is not None and not os.path.isabs(os.fsdecode(path)):
            # Make it absolute: a path relative to the child's working
            # directory would be resolved again (wrongly) once the
            # child has changed into that directory.
            target = os.path.abspath(os.path.join(os.fsdecode(cwd), os.fsdecode(path)))
        if not os.path.isfile(target):
            return None
    elif cwd is not None:
        # Resolve the bare name through PATH as the child process
        # would (see _which).
        target = _which(os.fsdecode(path), path=_get_env_path(env), cwd=cwd)
        if target is None:
            return None
    else:
        target = _which(os.fsdecode(path), path=_get_env_path(env))
        if target is None:
            return None

    if not os.access(target, os.X_OK):
        return None

    try:
        with open(target, "rb") as stream:
            first_line = stream.readline(1024)
    except Exception:
        return None

    if len(first_line.rstrip(b"\n")) >= _SHEBANG_WINDOW:
        # The kernel reads the shebang from a fixed-size buffer
        # (512 bytes on macOS, 256 elsewhere): a longer first line
        # cannot be launched as a script at all.
        return None

    if b"\r" in first_line:
        # A carriage return is part of the interpreter name the kernel
        # passes on (i.e.: CRLF scripts fail to launch natively): do
        # not normalize it away.
        return None

    if not first_line.startswith(b"#!"):
        return None

    line = first_line[2:].split(b"\n", 1)[0].split(b"\x00", 1)[0].strip(b" \t")
    if not line:
        return None

    blank = len(line)
    for sep in (b" ", b"\t"):
        i = line.find(sep)
        if i != -1:
            blank = min(blank, i)
    try:
        interpreter = line[:blank].decode("utf-8")
        rest = line[blank:].strip(b" \t").decode("utf-8")
    except UnicodeDecodeError:
        return None
    program = interpreter
    via_env = False

    program_path = interpreter
    if cwd is not None and not os.path.isabs(program_path):
        program_path = os.path.join(os.fsdecode(cwd), program_path)
    if not (os.path.isfile(program_path) and os.access(program_path, os.X_OK)):
        # The program named by the shebang cannot be launched at all
        # (i.e.: #!/nonexistent/env python3): preserve the native
        # launch failure instead of rewriting it into a working one.
        return None
    if not _shebang_program_is_launchable(program_path):
        return None

    if os.path.basename(interpreter) == "env":
        via_env = True
        # i.e.: #!/usr/bin/env python3 or #!/usr/bin/env -S python3 ...
        # Other env options or assignments change the launch semantics,
        # and env -S applies its own quoting and variable expansion
        # rules, so only the plain forms without quotes or $ are
        # handled.
        if '"' in rest or "'" in rest or "\\" in rest or "$" in rest:
            return None
        split_args = rest.startswith("-S") and (len(rest) == 2 or rest[2] in " \t\x0b\x0c")
        if split_args:
            args = [token for token in re.split("[ \t\x0b\x0c]+", rest[2:]) if token]
        else:
            args = [token for token in rest.replace("\t", " ").split(" ") if token]
            if any(any(ch.isspace() for ch in token) for token in args):
                return None
        if not args or args[0].startswith("-") or "=" in args[0]:
            return None
        interpreter = args[0]
        args = args[1:]
        if args and not split_args:
            return None
        if any(arg.startswith("#") for arg in args):
            # env -S treats # as a comment start: leave such launches
            # unchanged instead of passing the comment on as arguments.
            return None
    elif rest:
        if rest.startswith("#"):
            return None
        # The kernel passes everything after the interpreter as a single
        # argument (i.e.: #!/usr/bin/python3 -O).
        args = [rest]
    else:
        args = []

    if not is_python(interpreter):
        return None

    return interpreter, args, os.fsdecode(target), via_env, program


def _get_env_path(env):
    """
    :return:
        The PATH to use for lookups in the child process environment
        (a mapping for execve/spawnve/posix_spawn, a list of "name=value"
        entries for fork_exec), or None when the child inherits this
        process's environment.
    """
    if env is None:
        return None
    if not isinstance(env, Mapping):
        # os.get_exec_path expects a mapping: adapt fork_exec's list of
        # "name=value" entries (keeping str/bytes as they are).
        try:
            adapted = {}
            for entry in env:
                if isinstance(entry, bytes):
                    key, sep, value = entry.partition(b"=")
                else:
                    key, sep, value = entry.partition("=")
                if sep:
                    adapted[key] = value
            env = adapted
        except Exception:
            return None
    try:
        return os.pathsep.join(os.get_exec_path(env))
    except (TypeError, ValueError):
        # A mapping holding both str and bytes PATH keys is rejected by
        # os.get_exec_path: fall back to the str entry, as before.
        try:
            return os.fsdecode(env["PATH"])
        except Exception:
            return os.defpath


_SAME_AS_ENV = object()


def _get_shebang_executable(executable, original_args, new_args, env=None, cwd=None, file_env=_SAME_AS_ENV):
    """
    If patch_args rewrote the args because the executable is a script with
    a python shebang, the process must be launched through the program
    from the shebang instead of the script itself: return that program,
    otherwise return None. For a direct shebang that program is the
    interpreter itself. For an env shebang it is the env program: env
    then looks the interpreter up in the child process's PATH and
    working directory when it actually runs, so no interpreter
    resolution is duplicated here.
    """
    if new_args == original_args:
        return None

    if file_env is _SAME_AS_ENV:
        file_env = env

    try:
        shebang_info = _parse_shebang(executable, cwd=cwd, env=file_env)
    except Exception:
        return None
    if shebang_info is None:
        return None

    interpreter, _interpreter_args, _script, via_env, program = shebang_info
    launch_program = program if via_env else interpreter
    if not os.path.dirname(launch_program):
        # A bare program name in a shebang is resolved by the kernel
        # relative to the working directory, not through PATH.
        candidate = launch_program
        if cwd is not None:
            candidate = os.path.join(os.fsdecode(cwd), launch_program)
        if not (os.path.isfile(candidate) and os.access(candidate, os.X_OK)):
            return None
        launch_program = os.path.abspath(candidate)

    if isinstance(executable, (str, bytes)):
        return _get_str_type_compatible(executable, launch_program)
    return launch_program


def _prepend_shebang_program(new_args, shebang_info):
    """
    For an env shebang, the patched args must run through the env
    program so that it performs the interpreter lookup at exec time:
    insert it ahead of the interpreter named by the shebang.
    """
    if not shebang_info[3]:
        return new_args
    program = _get_str_type_compatible(new_args[0], shebang_info[4])
    return [program] + list(new_args)


def _uses_path_search(original_name) -> bool:
    # The "p" variants (execvp, execlpe, spawnvp, posix_spawnp, ...)
    # search PATH for a bare executable name; the others treat it as a
    # path relative to the current directory.
    name = original_name[len("original_") :]
    if name.endswith("e"):
        name = name[:-1]
    return name.endswith("p")


def _resolve_launch_file(executable, cwd=None, search_path=True, env=None):
    """
    :return:
        The file the selected executable refers to for this launch, or
        None when there is no such file. A bare name is searched through
        PATH only for the PATH-searching variants; otherwise it is a
        path relative to the child's working directory.
    """
    path = os.fsdecode(executable)
    if os.path.dirname(path):
        if cwd is not None and not os.path.isabs(path):
            # Make it absolute: the result is resolved further against
            # the same cwd downstream, which must not apply it twice.
            path = os.path.abspath(os.path.join(os.fsdecode(cwd), path))
        return path if os.path.isfile(path) else None
    if search_path:
        return _which(path, path=_get_env_path(env), cwd=cwd)
    candidate = path
    if cwd is not None:
        candidate = os.path.join(os.fsdecode(cwd), path)
    return os.path.abspath(candidate) if os.path.isfile(candidate) else None


_PATCH_UNSAFE = object()


def _has_unsupported_python_shebang(path):
    """
    Whether the file at path has a shebang that _parse_shebang could
    not handle but that still points at a python interpreter (i.e.:
    an env form with quoted arguments or unsupported options): such
    a launch is a python script launch that cannot be patched safely,
    which is different from an executable that is not a python script
    at all.
    """
    try:
        with open(path, "rb") as stream:
            first_line = stream.readline(1024)
    except Exception:
        return False
    if not first_line.startswith(b"#!"):
        return False
    tokens = first_line[2:].split()
    if not tokens:
        return False
    # env -S applies its own quoting rules: strip quote characters so
    # a quoted interpreter name (i.e.: p"ython3") is still recognized.
    tokens = [token.replace(b'"', b"").replace(b"'", b"").replace(b"\\", b"") for token in tokens]
    if is_python(os.fsdecode(tokens[0])):
        return True
    if os.path.basename(os.fsdecode(tokens[0])) == "env":
        return any(is_python(os.fsdecode(token)) for token in tokens[1:])
    return False


def _shebang_interpreter_is_script(shebang_info, cwd=None, env=None):
    """
    Whether launching through this shebang would run a script before
    the interpreter: the interpreter itself is a script, or (for an
    env shebang) the env program is one. Such a launch cannot be
    patched faithfully: the kernel would run that script with the
    debugger bootstrap arguments instead of the original ones.
    """
    def _is_script(path):
        if not path or not os.path.isfile(path):
            return False
        try:
            with open(path, "rb") as stream:
                return stream.read(2) == b"#!"
        except Exception:
            return False

    def _kernel_path(program):
        # A shebang program with a directory part is used as given
        # (relative to the working directory); a bare one is resolved
        # by the kernel relative to the working directory too.
        if os.path.dirname(program) and os.path.isabs(program):
            return program
        if cwd is not None:
            return os.path.join(os.fsdecode(cwd), program)
        return program

    interpreter = shebang_info[0]
    if os.path.dirname(interpreter):
        path = interpreter
        if cwd is not None and not os.path.isabs(path):
            path = os.path.join(os.fsdecode(cwd), path)
    elif shebang_info[3]:
        # env searches PATH for the interpreter.
        path = _which(interpreter, path=_get_env_path(env), cwd=cwd)
    else:
        path = _kernel_path(interpreter)
    if _is_script(path):
        return True
    if shebang_info[3]:
        return _is_script(_kernel_path(shebang_info[4]))
    return False


def _patch_args_for_selected_executable(
    executable, args, is_exec=False, env=None, cwd=None, search_path=True, file_env=_SAME_AS_ENV
):
    """
    Patch a launch based on the executable actually selected for it
    rather than on args[0], which may name something else entirely
    (i.e.: an explicit executable= override, or a custom argv[0]).

    :return:
        A tuple (new_args, new_executable) when the selected executable
        is a script with a python shebang and the launch was patched,
        _PATCH_UNSAFE when it is such a script but the launch cannot
        be patched safely (the caller must preserve the original
        launch), and None when it is not such a script at all.
    """
    if executable is None:
        return None

    if file_env is _SAME_AS_ENV:
        file_env = env

    is_shebang_script = False
    try:
        resolved = _resolve_launch_file(executable, cwd=cwd, search_path=search_path, env=file_env)
        if resolved is None:
            return None

        shebang_info = _parse_shebang(resolved, cwd=cwd, env=file_env)
        if shebang_info is None:
            if _has_unsupported_python_shebang(resolved):
                return _PATCH_UNSAFE
            return None
        is_shebang_script = True

        if _shebang_interpreter_is_script(shebang_info, cwd=cwd, env=env):
            return _PATCH_UNSAFE

        base = args[0] if args else executable

        # Build the candidate from the parsed shebang instead of the
        # script path: patch_args keys its shebang handling off
        # is_python(args[0]), and a script whose name happens to
        # contain "python" would otherwise be mistaken for an
        # interpreter and lose the script as the --file target.
        if isinstance(base, bytes):
            fix_type = os.fsencode
        else:
            fix_type = lambda s: s
        candidate_args = (
            [fix_type(shebang_info[0])]
            + [fix_type(arg) for arg in shebang_info[1]]
            + [fix_type(shebang_info[2])]
            + list(args[1:])
        )
        new_args = patch_args(candidate_args, is_exec=is_exec, cwd=cwd, env=file_env)
        if new_args == candidate_args:
            return _PATCH_UNSAFE

        # If the interpreter is itself a script, patch_args expands
        # that second shebang level too and the rewrite retargets to
        # the interpreter script: the executable selected below would
        # no longer match the rewritten args, so the launch is left
        # unchanged instead.
        decoded_args = [os.fsdecode(arg) for arg in new_args]
        if "--file" not in decoded_args or decoded_args[decoded_args.index("--file") + 1] != shebang_info[2]:
            return _PATCH_UNSAFE

        replacement = _get_shebang_executable(
            resolved, candidate_args, new_args, env=env, cwd=cwd, file_env=file_env
        )
        if replacement is None:
            return _PATCH_UNSAFE

        return _prepend_shebang_program(new_args, shebang_info), replacement
    except Exception:
        # Never break a launch because patching it failed (i.e.: a
        # path that cannot be represented in the args' type).
        return _PATCH_UNSAFE if is_shebang_script else None


def _patch_args_for_launch(
    executable, args, is_exec=False, env=None, cwd=None, search_path=True, file_env=_SAME_AS_ENV
):
    """
    Patch args for a launch whose executable is given separately from the
    args (the exec/spawn/fork_exec hooks).

    :return:
        A tuple (new_args, new_executable), where new_executable is the
        program to launch instead of executable, or None when the
        executable must be kept as is. The executable actually selected
        for the launch determines what runs: when it is a script with a
        python shebang the launch is patched based on it even if
        args[0] names something else, and when it is a different program
        than the one args[0] describes (an explicit override) the
        original args are returned unchanged.
    """
    if file_env is _SAME_AS_ENV:
        file_env = env

    # When the child's working directory is known, the shebang is parsed
    # against it from the start: the file the child will run may differ
    # from the one visible from this process.
    new_args = patch_args(args, is_exec=is_exec, cwd=cwd, env=file_env)
    if new_args != args and args:
        try:
            shebang_info = _parse_shebang(args[0], cwd=cwd, env=file_env)
        except Exception:
            shebang_info = None
        if shebang_info is None:
            # Patched because args[0] names a python executable: the
            # executable needs no replacement, unless the executable
            # actually selected is a python shebang script. When it is
            # one but cannot be patched safely, the original launch is
            # preserved instead of the args[0]-based rewrite.
            selected = _patch_args_for_selected_executable(
                executable, args, is_exec=is_exec, env=env, cwd=cwd, search_path=search_path, file_env=file_env
            )
            if isinstance(selected, tuple):
                return selected
            return (args, None) if selected is _PATCH_UNSAFE else (new_args, None)

        if executable is None:
            return args, None

        executable_path = os.fsdecode(executable)
        if not os.path.dirname(executable_path) and search_path:
            executable_path = (
                _which(executable_path, path=_get_env_path(file_env), cwd=cwd) or executable_path
            )
        elif cwd is not None and not os.path.isabs(executable_path):
            executable_path = os.path.join(os.fsdecode(cwd), executable_path)
        if os.path.abspath(executable_path) != os.path.abspath(shebang_info[2]):
            # The selected executable is a different program than the
            # one args[0] describes: patch based on it when it is a
            # python shebang script, otherwise respect it unchanged.
            selected = _patch_args_for_selected_executable(
                executable, args, is_exec=is_exec, env=env, cwd=cwd, search_path=search_path, file_env=file_env
            )
            return selected if isinstance(selected, tuple) else (args, None)

        if _shebang_interpreter_is_script(shebang_info, cwd=cwd, env=env):
            return args, None

        replacement = _get_shebang_executable(executable, args, new_args, env=env, cwd=cwd, file_env=file_env)
        if replacement is None:
            return args, None

        return _prepend_shebang_program(new_args, shebang_info), replacement

    selected = _patch_args_for_selected_executable(
        executable, args, is_exec=is_exec, env=env, cwd=cwd, search_path=search_path, file_env=file_env
    )
    if isinstance(selected, tuple):
        return selected

    return new_args, None


class InvalidTypeInArgsException(Exception):
    pass


def remove_quotes_from_args(args):
    if sys.platform == "win32":
        new_args = []

        for x in args:
            if isinstance(x, Path):
                x = str(x)
            else:
                if not isinstance(x, (bytes, str)):
                    raise InvalidTypeInArgsException(str(type(x)))

            double_quote, two_double_quotes = _get_str_type_compatible(x, ['"', '""'])

            if x != two_double_quotes:
                if len(x) > 1 and x.startswith(double_quote) and x.endswith(double_quote):
                    x = x[1:-1]

            new_args.append(x)
        return new_args
    else:
        new_args = []
        for x in args:
            if isinstance(x, Path):
                x: str = x.as_posix()
            else:
                if not isinstance(x, (bytes, str)):
                    raise InvalidTypeInArgsException(str(type(x)))
            new_args.append(x)

        return new_args


def quote_arg_win32(arg):
    fix_type = lambda x: _get_str_type_compatible(arg, x)

    # See if we need to quote at all - empty strings need quoting, as do strings
    # with whitespace or quotes in them. Backslashes do not need quoting.
    if arg and not set(arg).intersection(fix_type(' "\t\n\v')):
        return arg

    # Per https://docs.microsoft.com/en-us/windows/desktop/api/shellapi/nf-shellapi-commandlinetoargvw,
    # the standard way to interpret arguments in double quotes is as follows:
    #
    #       2N backslashes followed by a quotation mark produce N backslashes followed by
    #       begin/end quote. This does not become part of the parsed argument, but toggles
    #       the "in quotes" mode.
    #
    #       2N+1 backslashes followed by a quotation mark again produce N backslashes followed
    #       by a quotation mark literal ("). This does not toggle the "in quotes" mode.
    #
    #       N backslashes not followed by a quotation mark simply produce N backslashes.
    #
    # This code needs to do the reverse transformation, thus:
    #
    #       N backslashes followed by " produce 2N+1 backslashes followed by "
    #
    #       N backslashes at the end (i.e. where the closing " goes) produce 2N backslashes.
    #
    #       N backslashes in any other position remain as is.

    arg = re.sub(fix_type(r"(\\*)\""), fix_type(r'\1\1\\"'), arg)
    arg = re.sub(fix_type(r"(\\*)$"), fix_type(r"\1\1"), arg)
    return fix_type('"') + arg + fix_type('"')


def quote_args(args):
    if sys.platform == "win32":
        return list(map(quote_arg_win32, args))
    else:
        return args


def patch_args(args, is_exec=False, cwd=None, env=None):
    """
    :param list args:
        Arguments to patch.

    :param bool is_exec:
        If it's an exec, the current process will be replaced (this means we have
        to keep the same ppid).

    :param str cwd:
        The working directory the child process will run in, when known
        (used to resolve a script's shebang as the child would see it).

    :param env:
        The environment the child process will run with, when known
        (used to resolve a bare script name through the child's PATH).
    """
    try:
        pydev_log.debug("Patching args: %s", args)
        original_args = args
        try:
            unquoted_args = remove_quotes_from_args(args)
        except InvalidTypeInArgsException as e:
            pydev_log.info("Unable to monkey-patch subprocess arguments because a type found in the args is invalid: %s", e)
            return original_args

        # Internally we should reference original_args (if we want to return them) or unquoted_args
        # to add to the list which will be then quoted in the end.
        del args

        from pydevd import SetupHolder

        if not unquoted_args:
            return original_args

        # A file with a python shebang is a script even when its name
        # happens to look like an interpreter (is_python matches names
        # containing "python"), so the shebang is checked first: a real
        # interpreter binary has no shebang and falls through to the
        # is_python handling below.
        shebang_info = _parse_shebang(unquoted_args[0], cwd=cwd, env=env)
        if shebang_info is None and not is_python(unquoted_args[0]):
            pydev_log.debug("Process is not python, returning.")
            return original_args

        if shebang_info is not None:
            # The executable is a script with a python shebang: rewrite the
            # args to run it through that interpreter so it can be patched.
            interpreter, interpreter_args, script, _via_env, _program = shebang_info
            fix_type = lambda s: _get_str_type_compatible(unquoted_args[0], s)
            unquoted_args = (
                [fix_type(interpreter)]
                + [fix_type(arg) for arg in interpreter_args]
                + [fix_type(script)]
                + unquoted_args[1:]
            )

        # Note: we create a copy as string to help with analyzing the arguments, but
        # the final list should have items from the unquoted_args as they were initially.
        args_as_str = _get_str_type_compatible("", unquoted_args)

        params_with_value_in_separate_arg = (
            "--check-hash-based-pycs",
            "--jit",  # pypy option
        )

        # All short switches may be combined together. The ones below require a value and the
        # value itself may be embedded in the arg.
        #
        # i.e.: Python accepts things as:
        #
        # python -OQold -qmtest
        #
        # Which is the same as:
        #
        # python -O -Q old -q -m test
        #
        # or even:
        #
        # python -OQold "-vcimport sys;print(sys)"
        #
        # Which is the same as:
        #
        # python -O -Q old -v -c "import sys;print(sys)"

        params_with_combinable_arg: set[Literal['W', 'X', 'Q', 'c', 'm']] = set(("W", "X", "Q", "c", "m"))

        module_name = None
        before_module_flag: str = ""
        module_name_i_start = -1
        module_name_i_end = -1

        code = None
        code_i = -1
        code_i_end = -1
        code_flag: str = ""

        filename = None
        filename_i = -1

        ignore_next = True  # start ignoring the first (the first entry is the python executable)
        for i, arg_as_str in enumerate(args_as_str):
            if ignore_next:
                ignore_next = False
                continue

            if arg_as_str.startswith("-"):
                if arg_as_str == "-":
                    # Contents will be read from the stdin. This is not currently handled.
                    pydev_log.debug('Unable to fix arguments to attach debugger on subprocess when reading from stdin ("python ... -").')
                    return original_args

                if arg_as_str.startswith(params_with_value_in_separate_arg):
                    if arg_as_str in params_with_value_in_separate_arg:
                        ignore_next = True
                    continue

                break_out = False
                for j, c in enumerate(arg_as_str):
                    # i.e.: Python supports -X faulthandler as well as -Xfaulthandler
                    # (in one case we have to ignore the next and in the other we don't
                    # have to ignore it).
                    if c in params_with_combinable_arg:
                        remainder = arg_as_str[j + 1 :]
                        if not remainder:
                            ignore_next = True

                        if c == "m":
                            # i.e.: Something as
                            # python -qm test
                            # python -m test
                            # python -qmtest
                            before_module_flag = arg_as_str[:j]  # before_module_flag would then be "-q"
                            if before_module_flag == "-":
                                before_module_flag: str = ""
                            module_name_i_start: int = i
                            if not remainder:
                                module_name = unquoted_args[i + 1]
                                module_name_i_end: int = i + 1
                            else:
                                # i.e.: python -qmtest should provide 'test' as the module_name
                                module_name = unquoted_args[i][j + 1 :]
                                module_name_i_end: int = module_name_i_start
                            break_out = True
                            break

                        elif c == "c":
                            # i.e.: Something as
                            # python -qc "import sys"
                            # python -c "import sys"
                            # python "-qcimport sys"
                            code_flag = arg_as_str[: j + 1]  # code_flag would then be "-qc"

                            if not remainder:
                                # arg_as_str is something as "-qc", "import sys"
                                code = unquoted_args[i + 1]
                                code_i_end: int = i + 2
                            else:
                                # if arg_as_str is something as "-qcimport sys"
                                code = remainder  # code would be "import sys"
                                code_i_end: int = i + 1
                            code_i: int = i
                            break_out = True
                            break

                        else:
                            break

                if break_out:
                    break

            else:
                # It doesn't start with '-' and we didn't ignore this entry:
                # this means that this is the file to be executed.
                filename = unquoted_args[i]

                # Note that the filename is not validated here.
                # There are cases where even a .exe is valid (xonsh.exe):
                # https://github.com/microsoft/debugpy/issues/945
                # So, we should support whatever runpy.run_path
                # supports in this case.

                filename_i: int = i

                if _is_managed_arg(filename):  # no need to add pydevd twice
                    pydev_log.debug("Skipped monkey-patching as pydevd.py is in args already.")
                    return original_args

                break
        else:
            # We didn't find the filename (something is unexpected).
            pydev_log.debug("Unable to fix arguments to attach debugger on subprocess (filename not found).")
            return original_args

        if code_i != -1:
            host, port = _get_host_port()

            if port is not None:
                new_args = []
                new_args.extend(unquoted_args[:code_i])
                new_args.append(code_flag)
                new_args.append(_get_python_c_args(host, port, code, unquoted_args, SetupHolder.setup))
                new_args.extend(unquoted_args[code_i_end:])

                return quote_args(new_args)

        first_non_vm_index: int = max(filename_i, module_name_i_start)
        if first_non_vm_index == -1:
            pydev_log.debug("Unable to fix arguments to attach debugger on subprocess (could not resolve filename nor module name).")
            return original_args

        # Original args should be something as:
        # ['X:\\pysrc\\pydevd.py', '--multiprocess', '--print-in-debugger-startup',
        #  '--vm_type', 'python', '--client', '127.0.0.1', '--port', '56352', '--file', 'x:\\snippet1.py']
        from _pydevd_bundle.pydevd_command_line_handling import setup_to_argv

        new_args = []
        new_args.extend(unquoted_args[:first_non_vm_index])
        if before_module_flag:
            new_args.append(before_module_flag)

        add_module_at: int = len(new_args) + 1

        new_args.extend(
            setup_to_argv(
                _get_setup_updated_with_protocol_and_ppid(SetupHolder.setup, is_exec=is_exec),
                skip_names=set(("module", "cmd-line", "access-token", "client-access-token")),
            )
        )
        new_args.append("--file")

        if module_name is not None:
            assert module_name_i_start != -1
            assert module_name_i_end != -1
            # Always after 'pydevd' (i.e.: pydevd "--module" --multiprocess ...)
            new_args.insert(add_module_at, "--module")
            new_args.append(module_name)
            new_args.extend(unquoted_args[module_name_i_end + 1 :])

        elif filename is not None:
            assert filename_i != -1
            new_args.append(filename)
            new_args.extend(unquoted_args[filename_i + 1 :])

        else:
            raise AssertionError("Internal error (unexpected condition)")

        return quote_args(new_args)
    except:
        pydev_log.exception("Error patching args (debugger not attached to subprocess).")
        return original_args


def str_to_args_windows(args):
    # See https://docs.microsoft.com/en-us/cpp/c-language/parsing-c-command-line-arguments.
    #
    # Implemetation ported from DebugPlugin.parseArgumentsWindows:
    # https://github.com/eclipse/eclipse.platform.debug/blob/master/org.eclipse.debug.core/core/org/eclipse/debug/core/DebugPlugin.java

    result = []

    DEFAULT = 0
    ARG = 1
    IN_DOUBLE_QUOTE = 2

    state: int = DEFAULT
    backslashes = 0
    buf: str = ""

    args_len: int = len(args)
    for i in range(args_len):
        ch = args[i]
        if ch == "\\":
            backslashes += 1
            continue
        elif backslashes != 0:
            if ch == '"':
                while backslashes >= 2:
                    backslashes -= 2
                    buf += "\\"
                if backslashes == 1:
                    if state == DEFAULT:
                        state: int = ARG

                    buf += '"'
                    backslashes = 0
                    continue
                # else fall through to switch
            else:
                # false alarm, treat passed backslashes literally...
                if state == DEFAULT:
                    state: int = ARG

                while backslashes > 0:
                    backslashes -= 1
                    buf += "\\"
                # fall through to switch
        if ch in (" ", "\t"):
            if state == DEFAULT:
                # skip
                continue
            elif state == ARG:
                state: int = DEFAULT
                result.append(buf)
                buf: str = ""
                continue

        if state in (DEFAULT, ARG):
            if ch == '"':
                state: int = IN_DOUBLE_QUOTE
            else:
                state: int = ARG
                buf += ch

        elif state == IN_DOUBLE_QUOTE:
            if ch == '"':
                if i + 1 < args_len and args[i + 1] == '"':
                    # Undocumented feature in Windows:
                    # Two consecutive double quotes inside a double-quoted argument are interpreted as
                    # a single double quote.
                    buf += '"'
                    i += 1
                else:
                    state: int = ARG
            else:
                buf += ch

        else:
            raise RuntimeError("Illegal condition")

    if len(buf) > 0 or state != DEFAULT:
        result.append(buf)

    return result


def patch_arg_str_win(arg_str):
    args = str_to_args_windows(arg_str)
    # Fix https://youtrack.jetbrains.com/issue/PY-9767 (args may be empty)
    if not args or not is_python(args[0]):
        return arg_str
    patched = patch_args(args)
    if patched is args:
        return arg_str
    arg_str: str = " ".join(patched)
    pydev_log.debug("New args: %s", arg_str)
    return arg_str


def monkey_patch_module(module, funcname, create_func) -> None:
    if hasattr(module, funcname):
        original_name = "original_" + funcname
        if not hasattr(module, original_name):
            setattr(module, original_name, getattr(module, funcname))
            setattr(module, funcname, create_func(original_name))


def monkey_patch_os(funcname, create_func) -> None:
    monkey_patch_module(os, funcname, create_func)


def warn_multiproc() -> None:
    pass  # TODO: Provide logging as messages to the IDE.
    # pydev_log.error_once(
    #     "pydev debugger: New process is launching (breakpoints won't work in the new process).\n"
    #     "pydev debugger: To debug that process please enable 'Attach to subprocess automatically while debugging?' option in the debugger settings.\n")
    #


def create_warn_multiproc(original_name):
    def new_warn_multiproc(*args, **kwargs):
        import os

        warn_multiproc()

        return getattr(os, original_name)(*args, **kwargs)

    return new_warn_multiproc


def _get_original_env_variant(original_name):
    env_name = original_name + "e"
    func = getattr(os, env_name, None)
    if func is not None:
        return func
    if original_name.startswith("original_"):
        return getattr(os, original_name[len("original_") :] + "e", None)
    return None


def create_execl(original_name):
    has_env = original_name.endswith("e")

    def new_execl(path, *args):
        """
        os.execl(path, arg0, arg1, ...)
        os.execle(path, arg0, arg1, ..., env)
        os.execlp(file, arg0, arg1, ...)
        os.execlpe(file, arg0, arg1, ..., env)
        """
        target_func = getattr(os, original_name)
        if _get_apply_arg_patching():
            if has_env and args:
                cmd_args, env = args[:-1], args[-1]
            else:
                cmd_args, env = args, None
            patched_args, executable = _patch_args_for_launch(
                path, cmd_args, is_exec=True, env=env, search_path=_uses_path_search(original_name)
            )
            if executable is not None:
                path = executable
            if patched_args is not cmd_args:
                if has_env:
                    args = tuple(patched_args) + (_with_pydevd_tokens_env(env),)
                else:
                    patched_env = _with_pydevd_tokens_env(None)
                    env_func = _get_original_env_variant(original_name) if patched_env is not None else None
                    if env_func is not None:
                        target_func = env_func
                        args = tuple(patched_args) + (patched_env,)
                    else:
                        args = tuple(patched_args)
            send_process_created_message()
            send_process_about_to_be_replaced()
            with skip_subprocess_arg_patch():
                return target_func(path, *args)

        return target_func(path, *args)

    return new_execl


def create_execv(original_name):
    def new_execv(path, args):
        """
        os.execv(path, args)
        os.execvp(file, args)
        """
        if _get_apply_arg_patching():
            orig_args = args
            args, executable = _patch_args_for_launch(
                path, args, is_exec=True, search_path=_uses_path_search(original_name)
            )
            if executable is not None:
                path = executable
            patched_env = _with_pydevd_tokens_env(None) if args is not orig_args else None
            send_process_created_message()
            send_process_about_to_be_replaced()
            with skip_subprocess_arg_patch():
                if patched_env is not None:
                    env_func = _get_original_env_variant(original_name)
                    if env_func is not None:
                        return env_func(path, args, patched_env)
                return getattr(os, original_name)(path, args)

        return getattr(os, original_name)(path, args)

    return new_execv


def create_execve(original_name):
    """
    os.execve(path, args, env)
    os.execvpe(file, args, env)
    """

    def new_execve(path, args, env):
        if _get_apply_arg_patching():
            orig_args = args
            args, executable = _patch_args_for_launch(
                path,
                args,
                is_exec=True,
                env=env,
                search_path=_uses_path_search(original_name),
            )
            if args is not orig_args:
                env = _with_pydevd_tokens_env(env)
            if executable is not None:
                path = executable
            send_process_created_message()
            send_process_about_to_be_replaced()
            with skip_subprocess_arg_patch():
                return getattr(os, original_name)(path, args, env)

        return getattr(os, original_name)(path, args, env)

    return new_execve


def create_spawnl(original_name):
    has_env = original_name.endswith("e")

    def new_spawnl(mode, path, *args):
        """
        os.spawnl(mode, path, arg0, arg1, ...)
        os.spawnle(mode, path, arg0, arg1, ..., env)
        os.spawnlp(mode, file, arg0, arg1, ...)
        os.spawnlpe(mode, file, arg0, arg1, ..., env)
        """
        target_func = getattr(os, original_name)
        if _get_apply_arg_patching():
            if has_env and args:
                cmd_args, env = args[:-1], args[-1]
            else:
                cmd_args, env = args, None
            patched_args, executable = _patch_args_for_launch(
                path, cmd_args, env=env, search_path=_uses_path_search(original_name)
            )
            if executable is not None:
                path = executable
            if patched_args is not cmd_args:
                if has_env:
                    args = tuple(patched_args) + (_with_pydevd_tokens_env(env),)
                else:
                    patched_env = _with_pydevd_tokens_env(None)
                    env_func = _get_original_env_variant(original_name) if patched_env is not None else None
                    if env_func is not None:
                        target_func = env_func
                        args = tuple(patched_args) + (patched_env,)
                    else:
                        args = tuple(patched_args)
            send_process_created_message()
            with skip_subprocess_arg_patch():
                return target_func(mode, path, *args)

        return target_func(mode, path, *args)

    return new_spawnl


def create_spawnv(original_name):
    def new_spawnv(mode, path, args):
        """
        os.spawnv(mode, path, args)
        os.spawnvp(mode, file, args)
        """
        if _get_apply_arg_patching():
            orig_args = args
            args, executable = _patch_args_for_launch(
                path, args, search_path=_uses_path_search(original_name)
            )
            if executable is not None:
                path = executable
            patched_env = _with_pydevd_tokens_env(None) if args is not orig_args else None
            send_process_created_message()
            with skip_subprocess_arg_patch():
                if patched_env is not None:
                    env_func = _get_original_env_variant(original_name)
                    if env_func is not None:
                        return env_func(mode, path, args, patched_env)
                return getattr(os, original_name)(mode, path, args)

        return getattr(os, original_name)(mode, path, args)

    return new_spawnv


def create_spawnve(original_name):
    """
    os.spawnve(mode, path, args, env)
    os.spawnvpe(mode, file, args, env)
    """

    def new_spawnve(mode, path, args, env):
        if _get_apply_arg_patching():
            orig_args = args
            args, executable = _patch_args_for_launch(
                path, args, env=env, search_path=_uses_path_search(original_name)
            )
            if args is not orig_args:
                env = _with_pydevd_tokens_env(env)
            if executable is not None:
                path = executable
            send_process_created_message()
            with skip_subprocess_arg_patch():
                return getattr(os, original_name)(mode, path, args, env)

        return getattr(os, original_name)(mode, path, args, env)

    return new_spawnve


def create_posix_spawn(original_name):
    """
    os.posix_spawn(executable, args, env, **kwargs)
    """

    def new_posix_spawn(executable, args, env, **kwargs):
        if _get_apply_arg_patching():
            # posix_spawnp searches for the file using this process's
            # PATH, not the child environment's: only the env-shebang
            # interpreter resolution uses the child environment.
            orig_args = args
            args, shebang_executable = _patch_args_for_launch(
                executable,
                args,
                env=env,
                search_path=_uses_path_search(original_name),
                file_env=None,
            )
            if args is not orig_args:
                env = _with_pydevd_tokens_env(env)
            if shebang_executable is not None:
                executable = shebang_executable
            send_process_created_message()

        return getattr(os, original_name)(executable, args, env, **kwargs)

    return new_posix_spawn


_SHEBANG_WINDOW = 512 if sys.platform == "darwin" else 256


def _select_fork_exec_executable(executable_list, cwd=None):
    """
    The entry of fork_exec's executable list to base patching on: the
    first entry that exists (relative entries resolve against the
    child's working directory). fork_exec tries each entry in order
    until an execve succeeds, but which entry that turns out to be
    cannot be predicted reliably from this process: the child's cwd,
    credentials, permissions, mounts or binfmt handlers may differ,
    or change before the exec (i.e.: through preexec_fn). So no later
    entry is ever substituted for the first existing one based on
    probing: if that entry is not a patchable python shebang script,
    the launch is left unchanged.
    """
    for candidate in executable_list:
        candidate_path = candidate
        if cwd is not None and not os.path.isabs(os.fsdecode(candidate)):
            candidate_path = os.path.join(os.fsdecode(cwd), os.fsdecode(candidate))
        if os.path.isfile(candidate_path):
            return candidate
    return None


def _fork_exec_child_setup_may_change_viability(other_args):
    """
    Whether fork_exec's child setup can change whether the selected
    executable can be executed after this process checks it: a
    preexec_fn (the only callable among fork_exec's arguments after
    the environment) can change anything in the child before exec,
    and the gid, extra groups and uid applied in the child decide
    which permission bits apply to it. Those three always sit just
    before the child umask and the preexec_fn, which is the last
    argument except in CPython versions that append a boolean
    allow_vfork flag after it, so they are located from the
    preexec_fn rather than by absolute position.
    """
    for arg in other_args[5:]:
        if callable(arg):
            return True
    if len(other_args) < 20:
        return False
    preexec_index = -2 if isinstance(other_args[-1], bool) else -1
    gid = other_args[preexec_index - 4]
    extra_groups = other_args[preexec_index - 3]
    uid = other_args[preexec_index - 2]
    return gid is not None or extra_groups is not None or uid is not None


def _patch_fork_exec_args(args, other_args):
    """
    Shared patching for the fork_exec hooks: select the executable
    from the executable list and patch the launch based on it,
    replacing the list with the program to launch through when the
    selection is a python shebang script.
    """
    env_list = other_args[4] if len(other_args) > 4 else None
    cwd = other_args[3] if len(other_args) > 3 else None
    actual_executable = None
    existing = []
    if other_args:
        actual_executable = _select_fork_exec_executable(other_args[0], cwd=cwd)
        for candidate in other_args[0]:
            candidate_path = candidate
            if cwd is not None and not os.path.isabs(os.fsdecode(candidate)):
                candidate_path = os.path.join(os.fsdecode(cwd), os.fsdecode(candidate))
            if os.path.isfile(candidate_path):
                existing.append(candidate)
    # The selected entry is a literal path (the list is already the
    # result of the caller's PATH expansion): it must not be searched
    # through PATH again, which could select a different file.
    new_args, executable = _patch_args_for_launch(
        actual_executable, args, env=env_list, cwd=cwd, search_path=False
    )
    if executable is not None and (len(existing) > 1 or _fork_exec_child_setup_may_change_viability(other_args)):
        return args, other_args
    patched = new_args is not args
    args = new_args
    if executable is not None and other_args:
        if other_args[0] and isinstance(other_args[0][0], bytes) != isinstance(executable, bytes):
            executable = _get_str_type_compatible(other_args[0][0], executable)
        other_args = ((executable,),) + other_args[1:]
    if patched and len(other_args) > 4:
        new_env_list = _with_pydevd_tokens_env_list(other_args[4])
        if new_env_list is not other_args[4]:
            other_args = other_args[:4] + (new_env_list,) + other_args[5:]
    return args, other_args


def create_fork_exec(original_name):
    """
    _posixsubprocess.fork_exec(args, executable_list, close_fds, ... (13 more))
    """

    def new_fork_exec(args, *other_args):
        import _posixsubprocess  # @UnresolvedImport

        if _get_apply_arg_patching():
            args, other_args = _patch_fork_exec_args(args, other_args)
            send_process_created_message()

        return getattr(_posixsubprocess, original_name)(args, *other_args)

    return new_fork_exec


def create_warn_fork_exec(original_name):
    """
    _posixsubprocess.fork_exec(args, executable_list, close_fds, ... (13 more))
    """

    def new_warn_fork_exec(*args) -> os.Any | None:
        try:
            import _posixsubprocess

            warn_multiproc()
            return getattr(_posixsubprocess, original_name)(*args)
        except:
            pass

    return new_warn_fork_exec


def create_subprocess_fork_exec(original_name):
    """
    subprocess._fork_exec(args, executable_list, close_fds, ... (13 more))
    """

    def new_fork_exec(args, *other_args):
        import subprocess

        if _get_apply_arg_patching():
            args, other_args = _patch_fork_exec_args(args, other_args)
            send_process_created_message()

        return getattr(subprocess, original_name)(args, *other_args)

    return new_fork_exec


def create_subprocess_warn_fork_exec(original_name):
    """
    subprocess._fork_exec(args, executable_list, close_fds, ... (13 more))
    """

    def new_warn_fork_exec(*args) -> os.Any | None:
        try:
            import subprocess

            warn_multiproc()
            return getattr(subprocess, original_name)(*args)
        except:
            pass

    return new_warn_fork_exec


def create_CreateProcess(original_name):
    """
    CreateProcess(*args, **kwargs)
    """

    def new_CreateProcess(app_name, cmd_line, *args):
        try:
            import _subprocess
        except ImportError:
            import _winapi as _subprocess

        if _get_apply_arg_patching():
            if cmd_line:
                new_cmd_line = patch_arg_str_win(cmd_line)
                if new_cmd_line is not cmd_line:
                    cmd_line = new_cmd_line
                    if len(args) >= 5:
                        new_env = _with_pydevd_tokens_env(args[4])
                        if new_env is not args[4]:
                            args = args[:4] + (new_env,) + args[5:]
            send_process_created_message()

        return getattr(_subprocess, original_name)(app_name, cmd_line, *args)

    return new_CreateProcess


def create_CreateProcessWarnMultiproc(original_name):
    """
    CreateProcess(*args, **kwargs)
    """

    def new_CreateProcess(*args):
        try:
            import _subprocess
        except ImportError:
            import _winapi as _subprocess
        warn_multiproc()
        return getattr(_subprocess, original_name)(*args)

    return new_CreateProcess


def create_fork(original_name) -> Callable[[], Any]:
    def new_fork():
        # A simple fork will result in a new python process
        is_new_python_process = True
        frame: sys.FrameType = sys._getframe()

        apply_arg_patch: os.Any | bool = _get_apply_arg_patching()

        is_subprocess_fork = False
        while frame is not None:
            if frame.f_code.co_name == "_execute_child" and "subprocess" in frame.f_code.co_filename:
                is_subprocess_fork = True
                # If we're actually in subprocess.Popen creating a child, it may
                # result in something which is not a Python process, (so, we
                # don't want to connect with it in the forked version).
                executable: os.Any | None = frame.f_locals.get("executable")
                if executable is not None:
                    is_new_python_process = False
                    if is_python(executable):
                        is_new_python_process = True
                break

            frame: sys.FrameType | None = frame.f_back
        frame = None  # Just make sure we don't hold on to it.

        protocol: str = pydevd_constants.get_protocol()
        debug_mode: str = PydevdCustomization.DEBUG_MODE

        child_process = getattr(os, original_name)()  # fork
        if not child_process:
            if is_new_python_process:
                PydevdCustomization.DEFAULT_PROTOCOL = protocol
                PydevdCustomization.DEBUG_MODE = debug_mode
                _on_forked_process(setup_tracing=apply_arg_patch and not is_subprocess_fork)
            else:
                set_global_debugger(None)
        else:
            if is_new_python_process:
                send_process_created_message()
        return child_process

    return new_fork


def send_process_created_message() -> None:
    py_db: None = get_global_debugger()
    if py_db is not None:
        py_db.send_process_created_message()


def send_process_about_to_be_replaced() -> None:
    py_db: None = get_global_debugger()
    if py_db is not None:
        py_db.send_process_about_to_be_replaced()


def patch_new_process_functions() -> None:
    # os.execl(path, arg0, arg1, ...)
    # os.execle(path, arg0, arg1, ..., env)
    # os.execlp(file, arg0, arg1, ...)
    # os.execlpe(file, arg0, arg1, ..., env)
    # os.execv(path, args)
    # os.execve(path, args, env)
    # os.execvp(file, args)
    # os.execvpe(file, args, env)
    monkey_patch_os("execl", create_execl)
    monkey_patch_os("execle", create_execl)
    monkey_patch_os("execlp", create_execl)
    monkey_patch_os("execlpe", create_execl)
    monkey_patch_os("execv", create_execv)
    monkey_patch_os("execve", create_execve)
    monkey_patch_os("execvp", create_execv)
    monkey_patch_os("execvpe", create_execve)

    # os.spawnl(mode, path, ...)
    # os.spawnle(mode, path, ..., env)
    # os.spawnlp(mode, file, ...)
    # os.spawnlpe(mode, file, ..., env)
    # os.spawnv(mode, path, args)
    # os.spawnve(mode, path, args, env)
    # os.spawnvp(mode, file, args)
    # os.spawnvpe(mode, file, args, env)

    monkey_patch_os("spawnl", create_spawnl)
    monkey_patch_os("spawnle", create_spawnl)
    monkey_patch_os("spawnlp", create_spawnl)
    monkey_patch_os("spawnlpe", create_spawnl)
    monkey_patch_os("spawnv", create_spawnv)
    monkey_patch_os("spawnve", create_spawnve)
    monkey_patch_os("spawnvp", create_spawnv)
    monkey_patch_os("spawnvpe", create_spawnve)
    monkey_patch_os("posix_spawn", create_posix_spawn)

    if not IS_WINDOWS:
        monkey_patch_os("posix_spawnp", create_posix_spawn)

    if not IS_JYTHON:
        if not IS_WINDOWS:
            monkey_patch_os("fork", create_fork)
            try:
                import _posixsubprocess

                monkey_patch_module(_posixsubprocess, "fork_exec", create_fork_exec)
            except ImportError:
                pass

            try:
                import subprocess

                monkey_patch_module(subprocess, "_fork_exec", create_subprocess_fork_exec)
            except AttributeError:
                pass
        else:
            # Windows
            try:
                import _subprocess
            except ImportError:
                import _winapi as _subprocess
            monkey_patch_module(_subprocess, "CreateProcess", create_CreateProcess)


def patch_new_process_functions_with_warning() -> None:
    monkey_patch_os("execl", create_warn_multiproc)
    monkey_patch_os("execle", create_warn_multiproc)
    monkey_patch_os("execlp", create_warn_multiproc)
    monkey_patch_os("execlpe", create_warn_multiproc)
    monkey_patch_os("execv", create_warn_multiproc)
    monkey_patch_os("execve", create_warn_multiproc)
    monkey_patch_os("execvp", create_warn_multiproc)
    monkey_patch_os("execvpe", create_warn_multiproc)
    monkey_patch_os("spawnl", create_warn_multiproc)
    monkey_patch_os("spawnle", create_warn_multiproc)
    monkey_patch_os("spawnlp", create_warn_multiproc)
    monkey_patch_os("spawnlpe", create_warn_multiproc)
    monkey_patch_os("spawnv", create_warn_multiproc)
    monkey_patch_os("spawnve", create_warn_multiproc)
    monkey_patch_os("spawnvp", create_warn_multiproc)
    monkey_patch_os("spawnvpe", create_warn_multiproc)
    monkey_patch_os("posix_spawn", create_warn_multiproc)

    if not IS_JYTHON:
        if not IS_WINDOWS:
            monkey_patch_os("fork", create_warn_multiproc)
            try:
                import _posixsubprocess

                monkey_patch_module(_posixsubprocess, "fork_exec", create_warn_fork_exec)
            except ImportError:
                pass

            try:
                import subprocess

                monkey_patch_module(subprocess, "_fork_exec", create_subprocess_warn_fork_exec)
            except AttributeError:
                pass

        else:
            # Windows
            try:
                import _subprocess
            except ImportError:
                import _winapi as _subprocess
            monkey_patch_module(_subprocess, "CreateProcess", create_CreateProcessWarnMultiproc)


class _NewThreadStartupWithTrace:
    def __init__(self, original_func, args, kwargs) -> None:
        self.original_func: Any = original_func
        self.args: Any = args
        self.kwargs: Any = kwargs

    def __call__(self):
        # We monkey-patch the thread creation so that this function is called in the new thread. At this point
        # we notify of its creation and start tracing it.
        py_db: None = get_global_debugger()

        thread_id = None
        if py_db is not None:
            # Note: if this is a thread from threading.py, we're too early in the boostrap process (because we mocked
            # the start_new_thread internal machinery and thread._bootstrap has not finished), so, the code below needs
            # to make sure that we use the current thread bound to the original function and not use
            # threading.current_thread() unless we're sure it's a dummy thread.
            t: os.Any | None = getattr(self.original_func, "__self__", getattr(self.original_func, "im_self", None))
            if not isinstance(t, threading.Thread):
                # This is not a threading.Thread but a Dummy thread (so, get it as a dummy thread using
                # currentThread).
                t: threading.Thread = threading.current_thread()

            if not getattr(t, "is_pydev_daemon_thread", False):
                thread_id = get_current_thread_id(t)
                py_db.notify_thread_created(thread_id, t)
                _on_set_trace_for_new_thread(py_db)

            if getattr(py_db, "thread_analyser", None) is not None:
                try:
                    from _pydevd_bundle.pydevd_concurrency_analyser.pydevd_concurrency_logger import log_new_thread

                    log_new_thread(py_db, t)
                except:
                    sys.stderr.write("Failed to detect new thread for visualization")
        try:
            ret = self.original_func(*self.args, **self.kwargs)
        finally:
            if thread_id is not None:
                if py_db is not None:
                    # At thread shutdown we only have pydevd-related code running (which shouldn't
                    # be tracked).
                    py_db.disable_tracing()
                    py_db.notify_thread_not_alive(thread_id)

        return ret


class _NewThreadStartupWithoutTrace:
    def __init__(self, original_func, args, kwargs) -> None:
        self.original_func: Any = original_func
        self.args: Any = args
        self.kwargs: Any = kwargs

    def __call__(self):
        return self.original_func(*self.args, **self.kwargs)


_UseNewThreadStartup = _NewThreadStartupWithTrace


def _get_threading_modules_to_patch():
    threading_modules_to_patch = []

    try:
        import thread as _thread
    except:
        import _thread
    threading_modules_to_patch.append(_thread)
    threading_modules_to_patch.append(threading)

    return threading_modules_to_patch


threading_modules_to_patch = _get_threading_modules_to_patch()


def patch_thread_module(thread_module) -> None:
    # Note: this is needed not just for the tracing, but to have an early way to
    # notify that a thread was created (i.e.: tests_python.test_debugger_json.test_case_started_exited_threads_protocol)
    start_thread_attrs: list[str] = ["_start_new_thread", "start_new_thread", "start_new"]
    start_joinable_attrs: list[str] = ["start_joinable_thread", "_start_joinable_thread"]
    check: list[str] = start_thread_attrs + start_joinable_attrs

    replace_attrs = []
    for attr in check:
        if hasattr(thread_module, attr):
            replace_attrs.append(attr)

    if not replace_attrs:
        return

    for attr in replace_attrs:
        if attr in start_joinable_attrs:
            if getattr(thread_module, "_original_start_joinable_thread", None) is None:
                _original_start_joinable_thread = thread_module._original_start_joinable_thread = getattr(thread_module, attr)
            else:
                _original_start_joinable_thread = thread_module._original_start_joinable_thread
        else:
            if getattr(thread_module, "_original_start_new_thread", None) is None:
                _original_start_new_thread = thread_module._original_start_new_thread = getattr(thread_module, attr)
            else:
                _original_start_new_thread = thread_module._original_start_new_thread

    class ClassWithPydevStartNewThread:
        def pydev_start_new_thread(self, function, args=(), kwargs={}):
            """
            We need to replace the original thread_module.start_new_thread with this function so that threads started
            through it and not through the threading module are properly traced.
            """
            return _original_start_new_thread(_UseNewThreadStartup(function, args, kwargs), ())

    class ClassWithPydevStartJoinableThread:
        def pydev_start_joinable_thread(self, function, *args, **kwargs):
            """
            We need to replace the original thread_module._start_joinable_thread with this function so that threads started
            through it and not through the threading module are properly traced.
            """
            # Note: only handling the case from threading.py where the handle
            # and daemon flags are passed explicitly. This will fail if some user library
            # actually passes those without being a keyword argument!
            handle = kwargs.pop("handle", None)
            daemon = kwargs.pop("daemon", True)
            return _original_start_joinable_thread(_UseNewThreadStartup(function, args, kwargs), handle=handle, daemon=daemon)

    # This is a hack for the situation where the thread_module.start_new_thread is declared inside a class, such as the one below
    # class F(object):
    #    start_new_thread = thread_module.start_new_thread
    #
    #    def start_it(self):
    #        self.start_new_thread(self.function, args, kwargs)
    # So, if it's an already bound method, calling self.start_new_thread won't really receive a different 'self' -- it
    # does work in the default case because in builtins self isn't passed either.
    pydev_start_new_thread = ClassWithPydevStartNewThread().pydev_start_new_thread
    pydev_start_joinable_thread = ClassWithPydevStartJoinableThread().pydev_start_joinable_thread

    # We need to replace the original thread_module.start_new_thread with this function so that threads started through
    # it and not through the threading module are properly traced.
    for attr in replace_attrs:
        if attr in start_joinable_attrs:
            setattr(thread_module, attr, pydev_start_joinable_thread)
        else:
            setattr(thread_module, attr, pydev_start_new_thread)


def patch_thread_modules() -> None:
    for t in threading_modules_to_patch:
        patch_thread_module(t)


def undo_patch_thread_modules() -> None:
    for t in threading_modules_to_patch:
        try:
            t.start_new_thread = t._original_start_new_thread
        except:
            pass

        try:
            t.start_new = t._original_start_new_thread
        except:
            pass

        try:
            t._start_new_thread = t._original_start_new_thread
        except:
            pass

        try:
            t._start_joinable_thread = t._original_start_joinable_thread
        except:
            pass

        try:
            t.start_joinable_thread = t._original_start_joinable_thread
        except:
            pass


def disable_trace_thread_modules() -> None:
    """
    Can be used to temporarily stop tracing threads created with thread.start_new_thread.
    """
    global _UseNewThreadStartup
    _UseNewThreadStartup = _NewThreadStartupWithoutTrace


def enable_trace_thread_modules() -> None:
    """
    Can be used to start tracing threads created with thread.start_new_thread again.
    """
    global _UseNewThreadStartup
    _UseNewThreadStartup = _NewThreadStartupWithTrace


def get_original_start_new_thread(threading_module):
    try:
        return threading_module._original_start_new_thread
    except:
        return threading_module.start_new_thread
