# coding: utf-8
import os
import sys
from typing import Any, Generator

import pytest

from _pydev_bundle.pydev_monkey import pydev_src_dir
from _pydevd_bundle.pydevd_constants import sorted_dict_repr
from pydevd import SetupHolder

try:
    from _pydev_bundle import pydev_monkey
except:
    sys.path.append(os.path.dirname(os.path.dirname(__file__)))
    from _pydev_bundle import pydev_monkey


@pytest.fixture(autouse=True)
def save_setup_holder() -> Generator[None, Any, None]:
    original: None = SetupHolder.setup
    yield
    SetupHolder.setup = original


def test_monkey() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True}
    check = """C:\\bin\\python.exe -u -c connect(\\"127.0.0.1\\")"""
    debug_command: str = (
        "import sys; "
        "sys.path.insert(0, r'%s'); "
        "import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, "
        "trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        'connect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command

    assert "C:\\bin\\python.exe -u -c %s" % debug_command == pydev_monkey.patch_arg_str_win(check)


def test_str_to_args_windows() -> None:
    assert ["a", "b"] == pydev_monkey.str_to_args_windows('a "b"')


def test_monkey_patch_return_original_args() -> None:
    check: list[str] = ["echo", '"my"', '"args"']
    res = pydev_monkey.patch_args(check[:])
    assert res == check


def test_monkey_patch_pathlib_args() -> None:
    try:
        import pathlib
    except ImportError:
        pytest.skip("pathlib not available.")

    check = [pathlib.Path("echo"), '"my"', '"args"']
    res = pydev_monkey.patch_args(check[:])
    assert res == check


def test_monkey_patch_wrong_object_type() -> None:
    check = [1, 22, '"my"', '"args"']
    res = pydev_monkey.patch_args(check[:])
    assert res == check


def test_monkey_patch_wrong_object_type_2() -> None:
    check = ["C:\\bin\\python.exe", "-u", 1, '-qcconnect("127.0.0.1")']
    res = pydev_monkey.patch_args(check[:])
    assert res == check


def test_monkey_patch_args_module_subprocess_pathlib() -> None:
    try:
        import pathlib
    except ImportError:
        pytest.skip("pathlib not available.")

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    if sys.platform == "win32":
        python_path = "C:\\bin\\python.exe"
    else:
        python_path = "/bin/python"
    check = [pathlib.Path(python_path), "-mtest", pathlib.Path("bar")]
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    assert pydev_monkey.patch_args(check) == [
        python_path,
        get_pydevd_file(),
        "--module",
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--multiprocess",
        "--protocol-quoted-line",
        "--file",
        "test",
        "bar",
    ]


def test_monkey_patch_args_indc() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-u", "-c", 'connect("127.0.0.1")']
    debug_command: str = (
        "import sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        'connect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command
    res = pydev_monkey.patch_args(check)
    assert res == ["C:\\bin\\python.exe", "-u", "-c", debug_command]


def test_separate_future_imports() -> None:
    found = pydev_monkey._separate_future_imports("""from __future__ import print_function\nprint(1)""")
    assert found == ("from __future__ import print_function;", "\nprint(1)")

    found = pydev_monkey._separate_future_imports("""from __future__ import print_function;print(1)""")
    assert found == ("from __future__ import print_function;", "print(1)")

    found = pydev_monkey._separate_future_imports("""from __future__ import (\nprint_function);print(1)""")
    assert found == ("from __future__ import (\nprint_function);", "print(1)")

    found = pydev_monkey._separate_future_imports(""""line";from __future__ import (\n\nprint_function, absolute_import\n);print(1)""")
    assert found == ('"line";from __future__ import (\n\nprint_function, absolute_import\n);', "print(1)")

    found = pydev_monkey._separate_future_imports(
        """from __future__ import division\nfrom __future__ import (\n\nprint_function, absolute_import\n);print(1)"""
    )
    assert found == ("from __future__ import division\nfrom __future__ import (\n\nprint_function, absolute_import\n);", "print(1)")


def test_monkey_patch_args_indc_future_import() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-u", "-c", 'from __future__ import print_function;connect("127.0.0.1")']
    debug_command: str = (
        "from __future__ import print_function;import sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        'connect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command
    res = pydev_monkey.patch_args(check)
    assert res == ["C:\\bin\\python.exe", "-u", "-c", debug_command]


def test_monkey_patch_args_indc_future_import2() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-u", "-c", 'from __future__ import print_function\nconnect("127.0.0.1")']
    debug_command: str = (
        "from __future__ import print_function;import sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        '\nconnect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command
    res = pydev_monkey.patch_args(check)
    assert res == ["C:\\bin\\python.exe", "-u", "-c", debug_command]


def test_monkey_patch_args_indc2() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-u", '-qcconnect("127.0.0.1")']
    debug_command: str = (
        "import sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        'connect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command
    res = pydev_monkey.patch_args(check)
    assert res == ["C:\\bin\\python.exe", "-u", "-qc", debug_command]


def test_monkey_patch_args_x_flag() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-X", "faulthandler", "-c", 'connect("127.0.0.1")']
    debug_command: str = (
        "import sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        'connect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command
    res = pydev_monkey.patch_args(check)
    assert res == ["C:\\bin\\python.exe", "-X", "faulthandler", "-c", debug_command]


def test_monkey_patch_args_flag_in_single_arg_1() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-qX", "faulthandler", "-c", 'connect("127.0.0.1")']
    debug_command: str = (
        "import sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        'connect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command
    res = pydev_monkey.patch_args(check)
    assert res == ["C:\\bin\\python.exe", "-qX", "faulthandler", "-c", debug_command]


def test_monkey_patch_args_flag_in_single_arg_2() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-qX", "faulthandler", "-c", 'connect("127.0.0.1")']
    debug_command: str = (
        "import sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        'connect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command
    res = pydev_monkey.patch_args(check)
    assert res == ["C:\\bin\\python.exe", "-qX", "faulthandler", "-c", debug_command]


def test_monkey_patch_args_flag_in_single_arg_3() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-qc", 'connect("127.0.0.1")']
    debug_command: str = (
        "import sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        'connect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command
    res = pydev_monkey.patch_args(check)
    assert res == ["C:\\bin\\python.exe", "-qc", debug_command]


def test_monkey_patch_args_x_flag_inline() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-Xfaulthandler", "-c", 'connect("127.0.0.1")', "arg1"]
    debug_command: str = (
        "import sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        'connect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command
    res = pydev_monkey.patch_args(check)
    assert res == ["C:\\bin\\python.exe", "-Xfaulthandler", "-c", debug_command, "arg1"]


def test_monkey_patch_args_c_flag_inline() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-X", "faulthandler", '-cconnect("127.0.0.1")', "arg1"]
    debug_command: str = (
        "import sys; sys.path.insert(0, r'%s'); import pydevd; pydevd.config('quoted-line', ''); "
        "pydevd.settrace(host='127.0.0.1', port=0, suspend=False, trace_only_current_thread=False, patch_multiprocessing=True, access_token=None, client_access_token=None, __setup_holder__=%s); "
        ""
        'connect("127.0.0.1")'
    ) % (pydev_src_dir, sorted_dict_repr(SetupHolder.setup))
    if sys.platform == "win32":
        debug_command: str = debug_command.replace('"', '\\"')
        debug_command: str = '"%s"' % debug_command
    res = pydev_monkey.patch_args(check)
    assert res == ["C:\\bin\\python.exe", "-X", "faulthandler", "-c", debug_command, "arg1"]


def test_monkey_patch_args_module() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-m", "test"]
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    assert pydev_monkey.patch_args(check) == [
        "C:\\bin\\python.exe",
        get_pydevd_file(),
        "--module",
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--multiprocess",
        "--skip-notify-stdin",
        "--protocol-quoted-line",
        "--file",
        "test",
    ]


def test_monkey_patch_args_unbuffered_module() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-u", "-m", "test"]
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    assert pydev_monkey.patch_args(check) == [
        "C:\\bin\\python.exe",
        "-u",
        get_pydevd_file(),
        "--module",
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--multiprocess",
        "--skip-notify-stdin",
        "--protocol-quoted-line",
        "--file",
        "test",
    ]


def test_monkey_patch_args_module_inline() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-qOmtest"]
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    assert pydev_monkey.patch_args(check) == [
        "C:\\bin\\python.exe",
        "-qO",
        get_pydevd_file(),
        "--module",
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--multiprocess",
        "--skip-notify-stdin",
        "--protocol-quoted-line",
        "--file",
        "test",
    ]


def test_monkey_patch_args_module_inline2() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True, "skip-notify-stdin": True}
    check: list[str] = ["C:\\bin\\python.exe", "-qOm", "test"]
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    assert pydev_monkey.patch_args(check) == [
        "C:\\bin\\python.exe",
        "-qO",
        get_pydevd_file(),
        "--module",
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--multiprocess",
        "--skip-notify-stdin",
        "--protocol-quoted-line",
        "--file",
        "test",
    ]


def test_monkey_patch_args_no_indc() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0"}
    check: list[str] = ["C:\\bin\\python.exe", 'connect(\\"127.0.0.1\\")', "with spaces"]
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    assert pydev_monkey.patch_args(check) == [
        "C:\\bin\\python.exe",
        get_pydevd_file(),
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--protocol-quoted-line",
        "--file",
        '"connect(\\\\\\"127.0.0.1\\\\\\")"' if sys.platform == "win32" else 'connect(\\"127.0.0.1\\")',
        '"with spaces"' if sys.platform == "win32" else "with spaces",
    ]


def test_monkey_patch_args_no_indc_with_pydevd() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0"}
    check: list[str] = ["C:\\bin\\python.exe", "pydevd.py", 'connect(\\"127.0.0.1\\")', "bar"]

    assert pydev_monkey.patch_args(check) == ["C:\\bin\\python.exe", "pydevd.py", 'connect(\\"127.0.0.1\\")', "bar"]


def test_monkey_patch_args_no_indc_without_pydevd() -> None:
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0"}
    check: list[str] = ["C:\\bin\\python.exe", "target.py", 'connect(\\"127.0.0.1\\")', "bar"]
    assert pydev_monkey.patch_args(check) == [
        "C:\\bin\\python.exe",
        get_pydevd_file(),
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--protocol-quoted-line",
        "--file",
        "target.py",
        '"connect(\\\\\\"127.0.0.1\\\\\\")"' if sys.platform == "win32" else 'connect(\\"127.0.0.1\\")',
        "bar",
    ]


@pytest.mark.parametrize("use_bytes", [True, False])
def test_monkey_patch_c_program_arg(use_bytes) -> None:
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "module": "ignore.this"}
    check: list[str] = ["C:\\bin\\python.exe", "-u", "target.py", "-c", "-áéíóú"]

    encode = lambda s: s
    if use_bytes:
        check: list[bytes] = [c.encode("utf-8") for c in check]
        encode = lambda s: s.encode("utf-8")

    assert pydev_monkey.patch_args(check) == [
        encode("C:\\bin\\python.exe"),
        encode("-u"),
        get_pydevd_file(),
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--protocol-quoted-line",
        "--file",
        encode("target.py"),
        encode("-c"),
        encode("-áéíóú"),
    ]


def test_monkey_patch_args_module_single_arg() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True, "module": "ignore.this"}
    check: list[str] = ["C:\\bin\\python.exe", "-mtest", "bar"]
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    assert pydev_monkey.patch_args(check) == [
        "C:\\bin\\python.exe",
        get_pydevd_file(),
        "--module",
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--multiprocess",
        "--protocol-quoted-line",
        "--file",
        "test",
        "bar",
    ]


def test_monkey_patch_args_stdin() -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True, "module": "ignore.this"}
    check: list[str] = ["C:\\bin\\python.exe", "-Xfaulthandler", "-"]
    # i.e.: we don't deal with the stdin.
    assert pydev_monkey.patch_args(check) == check


def test_monkey_patch_args_c_with_bytes() -> None:
    # Regression test for issue #1905: on Linux/WSL with loky/joblib, subprocess args
    # can be bytes, causing TypeError when patching -c arguments. This test ensures
    # the patch_args function handles bytes argv correctly.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "ppid": os.getpid(), "protocol-quoted-line": True, "skip-notify-stdin": True}
    check: list[bytes] = [
        b"C:\\bin\\python.exe",
        b"-u",
        b"-c",
        b'from joblib.externals.loky.backend import get_context; get_context().Manager()',
    ]

    # Should not raise TypeError about bytes/str mismatch.
    result = pydev_monkey.patch_args(check)

    # Result should be a list with bytes elements (since input was bytes)
    assert isinstance(result, list)
    assert all(isinstance(item, (bytes, str)) for item in result)
    # The result should contain our patched debugpy setup somewhere
    result_str: str = b"".join(item.encode() if isinstance(item, str) else item for item in result).decode()
    assert "pydevd.settrace" in result_str


def _check_shebang_script(tmp_path, shebang, expected_prefix) -> None:
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text(shebang + "\nprint('hello')\n")
    script.chmod(0o755)

    assert pydev_monkey.patch_args([str(script), "bar"]) == expected_prefix + [
        get_pydevd_file(),
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--multiprocess",
        "--protocol-quoted-line",
        "--file",
        str(script),
        "bar",
    ]


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_env_script(tmp_path) -> None:
    _check_shebang_script(tmp_path, "#!/usr/bin/env python3", ["python3"])


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_direct_script(tmp_path) -> None:
    _check_shebang_script(tmp_path, "#!/usr/bin/python3", ["/usr/bin/python3"])


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_env_split_script(tmp_path) -> None:
    _check_shebang_script(tmp_path, "#!/usr/bin/env -S python3 -u", ["python3", "-u"])


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_direct_script_with_arg(tmp_path) -> None:
    _check_shebang_script(tmp_path, "#!/usr/bin/python3 -O", ["/usr/bin/python3", "-O"])


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_env_unsupported_option_script(tmp_path) -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env -i python3\nprint('hello')\n")
    script.chmod(0o755)

    check: list[str] = [str(script), "bar"]
    assert pydev_monkey.patch_args(check[:]) == check


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_env_split_quoted_script(tmp_path) -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text(
        "#!/usr/bin/env -S python3 -W \"ignore::DeprecationWarning\"\nprint('hello')\n"
    )
    script.chmod(0o755)

    check: list[str] = [str(script), "bar"]
    assert pydev_monkey.patch_args(check[:]) == check


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_non_executable_script(tmp_path) -> None:
    # A script without execute permission cannot be launched directly, so
    # it must not become launchable through the interpreter replacement.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o644)

    check: list[str] = [str(script), "bar"]
    assert pydev_monkey.patch_args(check[:]) == check


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_crlf_script(tmp_path) -> None:
    # A CRLF shebang fails to launch natively (the kernel includes the
    # carriage return in the interpreter name), so it must be left
    # unchanged rather than normalized into a working launch.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_bytes(b"#!/usr/bin/env python3\r\nprint('hello')\r\n")
    script.chmod(0o755)

    check: list[str] = [str(script), "bar"]
    assert pydev_monkey.patch_args(check[:]) == check


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_leading_whitespace_shebang_script(tmp_path) -> None:
    # The shebang must be at the very start of the file: a leading
    # space means the file is not a script at all natively.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text(" #!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)

    check: list[str] = [str(script), "bar"]
    assert pydev_monkey.patch_args(check[:]) == check


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_env_split_comment_script(tmp_path) -> None:
    # env -S treats # as a comment start: such launches are left
    # unchanged instead of passing the comment on as arguments.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env -S python3 # comment\nprint('hello')\n")
    script.chmod(0o755)

    check: list[str] = [str(script), "bar"]
    assert pydev_monkey.patch_args(check[:]) == check


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_env_split_expansion_script(tmp_path) -> None:
    # env -S expands ${...} from the environment: such launches are
    # left unchanged instead of passing the expansion through literally.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env -S python3 -W ${WARNINGS}\nprint('hello')\n")
    script.chmod(0o755)

    check: list[str] = [str(script), "bar"]
    assert pydev_monkey.patch_args(check[:]) == check


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_non_python_script(tmp_path) -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/bin/sh\necho hello\n")
    script.chmod(0o755)

    check: list[str] = [str(script), "bar"]
    assert pydev_monkey.patch_args(check[:]) == check


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_script_on_path(tmp_path, monkeypatch) -> None:
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ.get("PATH", ""))

    # The script is referenced by bare name, so the patched args must use
    # the resolved path for --file.
    assert pydev_monkey.patch_args(["child_script", "bar"]) == [
        "python3",
        get_pydevd_file(),
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--multiprocess",
        "--protocol-quoted-line",
        "--file",
        str(script),
        "bar",
    ]


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_script_with_bytes(tmp_path) -> None:
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)

    assert pydev_monkey.patch_args([os.fsencode(script), b"bar"]) == [
        b"python3",
        get_pydevd_file(),
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--multiprocess",
        "--protocol-quoted-line",
        "--file",
        os.fsencode(script),
        b"bar",
    ]


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_script_with_executable_override(tmp_path) -> None:
    # An explicit executable override targeting a different program must
    # be respected end to end: that program runs with the original
    # arguments unchanged. This is a regression guard (it also passes
    # without the fix, where no patching happens at all).
    import subprocess

    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('child')\n")
    script.chmod(0o755)

    pydevd_dir = os.path.dirname(os.path.dirname(pydev_monkey.__file__))
    harness = tmp_path / "harness.py"
    harness.write_text(
        "import subprocess, sys\n"
        "sys.path.insert(0, %r)\n"
        "from _pydev_bundle import pydev_monkey\n"
        "from pydevd import SetupHolder\n"
        "SetupHolder.setup = {'client': '127.0.0.1', 'port': '0', 'multiprocess': True}\n"
        "pydev_monkey.patch_new_process_functions()\n"
        "out = subprocess.run([%r, 'hello'], executable='/bin/echo', capture_output=True, text=True)\n"
        "print(out.stdout, end='')\n" % (pydevd_dir, str(script))
    )
    out = subprocess.run(
        [sys.executable, str(harness)], capture_output=True, text=True, timeout=60
    )
    assert out.stdout == "hello\n"


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_script_with_child_cwd(tmp_path) -> None:
    # The script the child will run is resolved against the child's
    # working directory: an executable namesake in the parent directory
    # must not make a non-executable namesake in the child directory
    # launchable. Regression guard (also passes without the fix).
    import subprocess

    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    parent_script = parent_dir / "child_script"
    parent_script.write_text("#!/usr/bin/env python3\nprint('parent')\n")
    parent_script.chmod(0o755)

    child_dir = tmp_path / "child"
    child_dir.mkdir()
    child_script = child_dir / "child_script"
    child_script.write_text("#!/usr/bin/env python3\nprint('child')\n")
    child_script.chmod(0o644)

    pydevd_dir = os.path.dirname(os.path.dirname(pydev_monkey.__file__))
    harness = tmp_path / "harness.py"
    harness.write_text(
        "import os, subprocess, sys\n"
        "sys.path.insert(0, %r)\n"
        "from _pydev_bundle import pydev_monkey\n"
        "from pydevd import SetupHolder\n"
        "SetupHolder.setup = {'client': '127.0.0.1', 'port': '0', 'multiprocess': True}\n"
        "pydev_monkey.patch_new_process_functions()\n"
        "os.chdir(%r)\n"
        "try:\n"
        "    subprocess.run(['./child_script', 'hello'], cwd=%r, capture_output=True, text=True, timeout=60)\n"
        "    print('NO ERROR')\n"
        "except PermissionError:\n"
        "    print('PermissionError')\n" % (pydevd_dir, str(parent_dir), str(child_dir))
    )
    out = subprocess.run(
        [sys.executable, str(harness)], capture_output=True, text=True, timeout=60
    )
    assert out.stdout.strip() == "PermissionError"


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_child_cwd_bare_name(tmp_path, monkeypatch) -> None:
    # With a relative PATH entry, a bare script name resolves against
    # the child's working directory: a non-executable namesake there
    # must not become launchable because an executable namesake exists
    # in the parent directory.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    parent_script = parent_dir / "child_script"
    parent_script.write_text("#!/usr/bin/env python3\nprint('parent')\n")
    parent_script.chmod(0o755)

    child_dir = tmp_path / "child"
    child_dir.mkdir()
    child_script = child_dir / "child_script"
    child_script.write_text("#!/usr/bin/env python3\nprint('child')\n")
    child_script.chmod(0o644)

    monkeypatch.chdir(parent_dir)
    monkeypatch.setenv("PATH", os.pathsep + os.environ.get("PATH", ""))
    original_args: list[str] = ["child_script", "hello"]
    assert pydev_monkey._patch_args_for_launch(
        "child_script", original_args[:], cwd=str(child_dir)
    ) == (original_args, None)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_child_cwd_options(tmp_path, monkeypatch) -> None:
    # The args and the interpreter replacement are built from the
    # shebang of the file in the child's working directory, not the
    # parent directory namesake.
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    parent_script = parent_dir / "child_script"
    parent_script.write_text("#!/usr/bin/env python3\nprint('parent')\n")
    parent_script.chmod(0o755)

    child_dir = tmp_path / "child"
    child_dir.mkdir()
    child_script = child_dir / "child_script"
    child_script.write_text("#!/usr/bin/python3 -O\nprint('child')\n")
    child_script.chmod(0o755)

    monkeypatch.chdir(parent_dir)
    new_args, executable = pydev_monkey._patch_args_for_launch(
        "./child_script", ["./child_script", "hello"], cwd=str(child_dir)
    )
    assert executable == "/usr/bin/python3"
    assert new_args == [
        "/usr/bin/python3",
        "-O",
        get_pydevd_file(),
        "--port",
        "0",
        "--ppid",
        str(os.getpid()),
        "--client",
        "127.0.0.1",
        "--multiprocess",
        "--protocol-quoted-line",
        "--file",
        str(child_script),
        "hello",
    ]


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_relative_child_cwd(tmp_path, monkeypatch) -> None:
    # A relative child cwd must still produce an absolute --file: the
    # child has already changed into that directory when it runs.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    child_dir = tmp_path / "child"
    child_dir.mkdir()
    child_script = child_dir / "child_script"
    child_script.write_text("#!/usr/bin/env python3\nprint('child')\n")
    child_script.chmod(0o755)

    monkeypatch.chdir(tmp_path)
    new_args, executable = pydev_monkey._patch_args_for_launch(
        "./child_script", ["./child_script", "hello"], cwd="child"
    )
    assert executable is not None
    assert new_args[new_args.index("--file") + 1] == str(child_script)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_child_cwd_interpreter(tmp_path) -> None:
    # A relative PATH entry in the child's environment is resolved
    # against the child's working directory when picking the
    # interpreter, so a child-local python3 wins over the system one.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    child_dir = tmp_path / "child"
    child_dir.mkdir()
    child_script = child_dir / "child_script"
    child_script.write_text("#!/usr/bin/env python3\nprint('child')\n")
    child_script.chmod(0o755)
    fake_python = child_dir / "python3"
    fake_python.write_text("#!/bin/sh\n")
    fake_python.chmod(0o755)

    new_args, executable = pydev_monkey._patch_args_for_launch(
        str(child_script),
        [str(child_script), "hello"],
        env={"PATH": "." + os.pathsep + "/usr/bin" + os.pathsep + "/bin"},
        cwd=str(child_dir),
    )
    assert executable == str(fake_python)
    assert new_args[0] == "python3"


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_script_only_in_child_cwd(tmp_path) -> None:
    # A script that exists only in the child's working directory must
    # still be attached: the executable list entries are relative and
    # have to be resolved against the child cwd to find it.
    import subprocess

    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    child_dir = tmp_path / "child"
    child_dir.mkdir()
    child_script = child_dir / "child_script"
    child_script.write_text("#!/usr/bin/env python3\nprint('CHILD RAN')\n")
    child_script.chmod(0o755)

    pydevd_dir = os.path.dirname(os.path.dirname(pydev_monkey.__file__))
    harness = tmp_path / "harness.py"
    harness.write_text(
        "import os, subprocess, sys\n"
        "sys.path.insert(0, %r)\n"
        "from _pydev_bundle import pydev_monkey\n"
        "from pydevd import SetupHolder\n"
        "SetupHolder.setup = {'client': '127.0.0.1', 'port': '0', 'multiprocess': True}\n"
        "pydev_monkey.patch_new_process_functions()\n"
        "os.chdir(%r)\n"
        "out = subprocess.run(['./child_script', 'hello'], cwd=%r, capture_output=True, text=True, timeout=60)\n"
        "print('STDOUT:', out.stdout)\n"
        "print('STDERR:', out.stderr)\n" % (pydevd_dir, str(parent_dir), str(child_dir))
    )
    out = subprocess.run(
        [sys.executable, str(harness)], capture_output=True, text=True, timeout=60
    )
    # The child entered pydevd (which then fails to connect, as there is
    # no debug server in this harness) instead of running the script
    # directly.
    assert "CHILD RAN" not in out.stdout
    assert "pydevd" in out.stdout


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_no_path_search(tmp_path, monkeypatch) -> None:
    # Non-PATH-searching APIs (execv, spawnv, posix_spawn) treat a bare
    # executable name as a path relative to the current directory: it
    # must not be resolved through PATH even when a same-named python
    # script exists there.
    import shutil

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    on_path_script = bin_dir / "child_script"
    on_path_script.write_text("#!/usr/bin/env python3\nprint('on path')\n")
    on_path_script.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.chdir(tmp_path)

    original_args: list[str] = ["child_script", "hello"]
    assert pydev_monkey._patch_args_for_launch(
        "child_script", original_args[:], search_path=False
    ) == (original_args, None)

    # The PATH-searching variants do resolve and replace it.
    new_args, executable = pydev_monkey._patch_args_for_launch(
        "child_script", original_args[:], search_path=True
    )
    assert executable == shutil.which("python3")
    assert new_args != original_args


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_posix_spawn_no_path_search(tmp_path) -> None:
    # Through the hook: os.posix_spawn with a bare name that exists
    # only on PATH raises FileNotFoundError, exactly as it does
    # natively (it does not search PATH).
    import subprocess

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    on_path_script = bin_dir / "zz_child_script_1929"
    on_path_script.write_text("#!/usr/bin/env python3\nprint('on path')\n")
    on_path_script.chmod(0o755)

    pydevd_dir = os.path.dirname(os.path.dirname(pydev_monkey.__file__))
    harness = tmp_path / "harness.py"
    harness.write_text(
        "import os, sys\n"
        "sys.path.insert(0, %r)\n"
        "from _pydev_bundle import pydev_monkey\n"
        "from pydevd import SetupHolder\n"
        "SetupHolder.setup = {'client': '127.0.0.1', 'port': '0', 'multiprocess': True}\n"
        "pydev_monkey.patch_new_process_functions()\n"
        "os.chdir(%r)\n"
        "try:\n"
        "    pid = os.posix_spawn('zz_child_script_1929', ['zz_child_script_1929', 'hello'], os.environ)\n"
        "    os.waitpid(pid, 0)\n"
        "    print('SPAWNED')\n"
        "except FileNotFoundError:\n"
        "    print('FileNotFoundError')\n"
        % (pydevd_dir, str(tmp_path))
    )
    env = dict(os.environ)
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    out = subprocess.run(
        [sys.executable, str(harness)],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert out.stdout.strip() == "FileNotFoundError"


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_direct_bare_interpreter(tmp_path, monkeypatch) -> None:
    # A direct shebang with a bare interpreter name (#!python3) is
    # resolved by the kernel relative to the working directory, not
    # through PATH.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!python3\nprint('hello')\n")
    script.chmod(0o755)

    original_args: list[str] = [str(script), "hello"]

    # No python3 in the working directory: the launch is preserved
    # (it fails natively), even though python3 exists on PATH.
    monkeypatch.chdir(tmp_path)
    assert pydev_monkey._patch_args_for_launch(
        str(script), original_args[:]
    ) == (original_args, None)

    # A python3 in the child's working directory is the interpreter
    # that runs.
    local_python = tmp_path / "python3"
    local_python.write_text("#!/bin/sh\n")
    local_python.chmod(0o755)
    new_args = pydev_monkey.patch_args(original_args[:])
    assert pydev_monkey._get_shebang_executable(
        str(script), original_args, new_args, cwd=str(tmp_path)
    ) == str(local_python)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_missing_env_script(tmp_path) -> None:
    # When the env program named by the shebang does not exist, the
    # native launch fails: the args must be left unchanged rather
    # than rewritten into a working interpreter launch.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/nonexistent/env python3\nprint('hello')\n")
    script.chmod(0o755)

    check: list[str] = [str(script), "bar"]
    assert pydev_monkey.patch_args(check[:]) == check
    assert pydev_monkey._patch_args_for_launch(str(script), check[:]) == (check, None)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_child_path_only(tmp_path, monkeypatch) -> None:
    # A bare script name that only resolves through the child's PATH
    # (not the parent's) must still be attached.
    import shutil

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", "/usr/bin" + os.pathsep + "/bin")
    assert shutil.which("child_script") is None

    child_env = {"PATH": str(bin_dir) + os.pathsep + "/usr/bin" + os.pathsep + "/bin"}
    new_args, executable = pydev_monkey._patch_args_for_launch(
        str(script), ["child_script", "hello"], env=child_env
    )
    assert executable == shutil.which("python3")
    assert new_args[new_args.index("--file") + 1] == str(script)


def test_get_env_path_environ(monkeypatch) -> None:
    # os.environ is a mapping (not a dict): its PATH must be read as
    # such instead of falling back to os.defpath.
    monkeypatch.setenv("PATH", "/some/bin" + os.pathsep + "/usr/bin")
    assert pydev_monkey._get_env_path(os.environ) == "/some/bin" + os.pathsep + "/usr/bin"
    assert pydev_monkey._get_env_path({"PATH": "/a"}) == "/a"
    assert pydev_monkey._get_env_path([b"PATH=/b", b"OTHER=1"]) == "/b"
    assert pydev_monkey._get_env_path({}) == os.defpath
    assert pydev_monkey._get_env_path(None) is None


def test_get_env_path_environ_key_types(monkeypatch) -> None:
    # Probing a mapping with the wrong key type must not raise:
    # os.environ rejects bytes keys and os.environb rejects str keys.
    monkeypatch.delenv("PATH", raising=False)
    assert pydev_monkey._get_env_path(os.environ) == os.defpath
    if hasattr(os, "environb"):
        monkeypatch.setenv("PATH", "/some/bin")
        assert pydev_monkey._get_env_path(os.environb) == "/some/bin"
        monkeypatch.delenv("PATH", raising=False)
        assert pydev_monkey._get_env_path(os.environb) == os.defpath


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_spawnp_parent_path(tmp_path, monkeypatch) -> None:
    # posix_spawnp resolves the file through this process's PATH, not
    # the child environment's: a script only present in the child PATH
    # must not be selected (the native launch fails), while the child
    # PATH still resolves the env-shebang interpreter once the script
    # itself is found.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)
    child_env = {"PATH": str(bin_dir) + os.pathsep + "/usr/bin" + os.pathsep + "/bin"}

    monkeypatch.setenv("PATH", "/nonexistent")
    original_args: list[str] = ["child_script", "hello"]
    assert pydev_monkey._patch_args_for_launch(
        "child_script", original_args[:], env=child_env, search_path=True, file_env=None
    ) == (original_args, None)

    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + "/usr/bin")
    new_args, executable = pydev_monkey._patch_args_for_launch(
        "child_script", original_args[:], env=child_env, search_path=True, file_env=None
    )
    assert executable == pydev_monkey._which("python3", path=child_env["PATH"])
    assert new_args[new_args.index("--file") + 1] == str(script)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_executable(tmp_path) -> None:
    import shutil

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)

    original_args: list[str] = [str(script), "bar"]
    new_args = pydev_monkey.patch_args(original_args[:])
    assert new_args != original_args
    # The interpreter is a bare name in the shebang, so the executable to
    # launch must be resolved through PATH.
    assert pydev_monkey._get_shebang_executable(
        str(script), original_args, new_args
    ) == shutil.which("python3")
    # Unchanged args mean no executable replacement.
    assert (
        pydev_monkey._get_shebang_executable(str(script), original_args, original_args)
        is None
    )
    # An explicit executable override targeting a different program must
    # be respected: no replacement when the actual executable is not the
    # shebang script.
    assert pydev_monkey._get_shebang_executable(__file__, original_args, new_args) is None


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_executable_child_env(tmp_path) -> None:
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_python = bin_dir / "python3"
    fake_python.write_text("#!/bin/sh\n")
    fake_python.chmod(0o755)

    original_args: list[str] = [str(script), "bar"]
    new_args = pydev_monkey.patch_args(original_args[:])
    assert new_args != original_args

    # The interpreter is resolved through the child's PATH, not ours.
    assert pydev_monkey._get_shebang_executable(
        str(script), original_args, new_args, env={"PATH": str(bin_dir)}
    ) == str(fake_python)

    # When the interpreter cannot be resolved in the child's environment,
    # the launch is preserved unchanged.
    assert pydev_monkey._patch_args_for_launch(
        str(script), original_args[:], env={"PATH": "/nonexistent"}
    ) == (original_args, None)
