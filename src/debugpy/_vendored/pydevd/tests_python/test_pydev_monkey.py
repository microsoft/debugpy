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
    # The interpreter lookup for an env shebang is left to env at exec
    # time: a relative PATH entry in the child's environment is then
    # resolved against the child's working directory by env itself, so
    # a child-local python3 wins over the system one without the
    # debugger resolving it first.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    child_dir = tmp_path / "child"
    child_dir.mkdir()
    child_script = child_dir / "child_script"
    child_script.write_text("#!/usr/bin/env python3\nprint('child')\n")
    child_script.chmod(0o755)
    import shutil

    fake_python = child_dir / "python3"
    shutil.copy(shutil.which("true"), fake_python)
    fake_python.chmod(0o755)

    new_args, executable = pydev_monkey._patch_args_for_launch(
        str(child_script),
        [str(child_script), "hello"],
        env={"PATH": "." + os.pathsep + "/usr/bin" + os.pathsep + "/bin"},
        cwd=str(child_dir),
    )
    assert executable == "/usr/bin/env"
    assert new_args[:2] == ["/usr/bin/env", "python3"]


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
    assert executable == shutil.which("env")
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
    assert executable == shutil.which("env")
    assert new_args[:2] == [shutil.which("env"), "python3"]
    assert new_args[new_args.index("--file") + 1] == str(script)


def test_get_env_path_environ(monkeypatch) -> None:
    # os.environ is a mapping (not a dict): its PATH must be read as
    # such instead of falling back to os.defpath.
    monkeypatch.setenv("PATH", "/some/bin" + os.pathsep + "/usr/bin")
    assert pydev_monkey._get_env_path(os.environ) == "/some/bin" + os.pathsep + "/usr/bin"
    assert pydev_monkey._get_env_path({"PATH": "/a"}) == "/a"
    assert pydev_monkey._get_env_path({b"PATH": b"/b"}) == "/b"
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
    # must not be selected (the native launch fails). Once the script
    # itself is found, the env program performs the interpreter lookup
    # in the child environment at exec time.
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
    assert executable == "/usr/bin/env"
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
    # The interpreter is a bare name in an env shebang, so the
    # executable to launch is the env program, which resolves the
    # interpreter through PATH when it runs.
    assert pydev_monkey._get_shebang_executable(
        str(script), original_args, new_args
    ) == shutil.which("env")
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

    # The executable to launch is the env program regardless of the
    # child's PATH: env resolves the interpreter (here the child-local
    # fake python) when it runs.
    assert pydev_monkey._get_shebang_executable(
        str(script), original_args, new_args, env={"PATH": str(bin_dir)}
    ) == "/usr/bin/env"

    # When the interpreter cannot be resolved in the child's
    # environment, the launch still goes through env, which fails to
    # find it exactly as the unpatched launch would.
    new_args, executable = pydev_monkey._patch_args_for_launch(
        str(script), original_args[:], env={"PATH": "/nonexistent"}
    )
    assert executable == "/usr/bin/env"
    assert new_args[:2] == ["/usr/bin/env", "python3"]
    assert new_args[new_args.index("--file") + 1] == str(script)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_executable_mismatch_args(tmp_path) -> None:
    # Shebang detection uses the executable actually selected for the
    # launch, not args[0]: with a custom argv[0], or with args[0]
    # naming a python executable, a launch of a python shebang script
    # through its executable is still patched, based on the script.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)

    for argv0 in ("custom_name", "python3"):
        new_args, executable = pydev_monkey._patch_args_for_launch(
            str(script), [argv0, "hello"]
        )
        assert executable == "/usr/bin/env"
        assert new_args[:2] == ["/usr/bin/env", "python3"]
        assert new_args[new_args.index("--file") + 1] == str(script)
        assert new_args[-1] == "hello"


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_execve_executable_mismatch(tmp_path) -> None:
    # End to end through os.execve, where the executable and argv[0]
    # legitimately differ: the script named by the executable is the
    # one that must be attached.
    import subprocess

    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('CHILD RAN')\n")
    script.chmod(0o755)

    pydevd_dir = os.path.dirname(os.path.dirname(pydev_monkey.__file__))
    harness = tmp_path / "harness.py"
    harness.write_text(
        "import os, sys\n"
        "sys.path.insert(0, %r)\n"
        "from _pydev_bundle import pydev_monkey\n"
        "from pydevd import SetupHolder\n"
        "SetupHolder.setup = {'client': '127.0.0.1', 'port': '0', 'multiprocess': True}\n"
        "pydev_monkey.patch_new_process_functions()\n"
        "os.execve(%r, ['custom_name', 'hello'], os.environ)\n" % (pydevd_dir, str(script))
    )
    out = subprocess.run(
        [sys.executable, str(harness)], capture_output=True, text=True, timeout=60
    )
    assert "CHILD RAN" not in out.stdout
    assert "CHILD RAN" not in out.stderr
    assert "pydevd" in out.stdout + out.stderr


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_skips_script_with_missing_shebang_interpreter(tmp_path) -> None:
    # fork_exec tries the executable list entries in order until one
    # execve succeeds: a script whose shebang interpreter does not
    # exist fails and is skipped in favor of a later entry, so the
    # later entry is the one the patching must be based on.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    bad_script = bad_dir / "child_script"
    bad_script.write_text("#!/nonexistent/python3\nprint('bad')\n")
    bad_script.chmod(0o755)

    good_dir = tmp_path / "good"
    good_dir.mkdir()
    good_script = good_dir / "child_script"
    good_script.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good_script.chmod(0o755)

    assert pydev_monkey._select_fork_exec_executable(
        [str(bad_script), str(good_script)]
    ) == str(good_script)
    # With no viable entry, the first existing entry is kept so the
    # launch fails as it would have without patching.
    assert pydev_monkey._select_fork_exec_executable([str(bad_script)]) == str(bad_script)

    other_args = ((str(bad_script), str(good_script)), True, (), None, None)
    new_args, new_other_args = pydev_monkey._patch_fork_exec_args(
        ["child_script", "hello"], other_args
    )
    assert new_other_args[0] == ("/usr/bin/env",)
    assert new_args[:2] == ["/usr/bin/env", "python3"]
    assert new_args[new_args.index("--file") + 1] == str(good_script)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_fallback_through_subprocess(tmp_path) -> None:
    # End to end through subprocess: the executable list CPython builds
    # from PATH starts with a script whose shebang interpreter is
    # missing, and the working script behind it is the one that runs
    # (and must be attached).
    import subprocess

    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    bad_script = bad_dir / "child_script"
    bad_script.write_text("#!/nonexistent/python3\nprint('BAD RAN')\n")
    bad_script.chmod(0o755)

    good_dir = tmp_path / "good"
    good_dir.mkdir()
    good_script = good_dir / "child_script"
    good_script.write_text("#!/usr/bin/env python3\nprint('CHILD RAN')\n")
    good_script.chmod(0o755)

    pydevd_dir = os.path.dirname(os.path.dirname(pydev_monkey.__file__))
    harness = tmp_path / "harness.py"
    harness.write_text(
        "import os, subprocess, sys\n"
        "sys.path.insert(0, %r)\n"
        "from _pydev_bundle import pydev_monkey\n"
        "from pydevd import SetupHolder\n"
        "SetupHolder.setup = {'client': '127.0.0.1', 'port': '0', 'multiprocess': True}\n"
        "pydev_monkey.patch_new_process_functions()\n"
        "env = dict(os.environ)\n"
        "env['PATH'] = %r\n"
        "out = subprocess.run(['child_script', 'hello'], executable='child_script', env=env, capture_output=True, text=True, timeout=60)\n"
        "print('STDOUT:', out.stdout)\n"
        "print('STDERR:', out.stderr)\n"
        % (
            pydevd_dir,
            str(bad_dir) + os.pathsep + str(good_dir) + os.pathsep + "/usr/bin" + os.pathsep + "/bin",
        )
    )
    out = subprocess.run(
        [sys.executable, str(harness)], capture_output=True, text=True, timeout=60
    )
    assert "CHILD RAN" not in out.stdout
    assert "BAD RAN" not in out.stdout
    assert "pydevd" in out.stdout


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_crlf_shebang_candidate_viability(tmp_path) -> None:
    # A CRLF env shebang still execs env successfully (the carriage
    # return lands in env's argument), so fork_exec stops there: the
    # entry is viable even though it cannot be patched. A CRLF direct
    # shebang puts the carriage return in the interpreter pathname
    # itself, so that exec fails and the next entry is tried.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    crlf_env = tmp_path / "crlf_env_script"
    crlf_env.write_bytes(b"#!/usr/bin/env python3\r\nprint('hello')\r\n")
    crlf_env.chmod(0o755)
    crlf_direct = tmp_path / "crlf_direct_script"
    crlf_direct.write_bytes(b"#!/usr/bin/python3\r\nprint('hello')\r\n")
    crlf_direct.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    good.chmod(0o755)

    assert pydev_monkey._select_fork_exec_executable(
        [str(crlf_env), str(good)]
    ) == str(crlf_env)
    assert pydev_monkey._select_fork_exec_executable(
        [str(crlf_direct), str(good)]
    ) == str(good)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_executable_mismatch_relative_cwd(tmp_path, monkeypatch) -> None:
    # The executable-based patching must apply a relative child cwd
    # once: the script is found in the child's bin directory, not in a
    # doubly-nested namesake.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    child_dir = tmp_path / "child"
    bin_dir = child_dir / "bin"
    bin_dir.mkdir(parents=True)
    script = bin_dir / "task"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)

    monkeypatch.chdir(tmp_path)
    new_args, executable = pydev_monkey._patch_args_for_launch(
        "bin/task", ["custom_name", "hello"], cwd="child"
    )
    assert executable == "/usr/bin/env"
    assert new_args[new_args.index("--file") + 1] == str(script)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_executable_mismatch_non_utf8_bytes(tmp_path) -> None:
    # A script path that is not valid UTF-8 must not make the launch
    # hooks raise: patch_args cannot represent such a path, so the
    # original launch is preserved unchanged instead.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = os.fsencode(tmp_path) + b"/child_\xffscript"
    with open(script, "wb") as stream:
        stream.write(b"#!/usr/bin/env python3\nprint('hello')\n")
    os.chmod(script, 0o755)

    original_args = [b"custom_name", b"hello"]
    assert pydev_monkey._patch_args_for_launch(script, original_args[:]) == (
        original_args,
        None,
    )


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_with_nested_broken_shebang(tmp_path) -> None:
    # Viability recurses through nested shebangs as the kernel does:
    # a script whose interpreter is itself a script with a missing
    # interpreter fails to exec and is skipped.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    wrapper = tmp_path / "wrapper_python"
    wrapper.write_text("#!/nonexistent/python3\nprint('wrapper')\n")
    wrapper.chmod(0o755)
    bad = tmp_path / "bad_script"
    bad.write_text("#!%s\nprint('bad')\n" % wrapper)
    bad.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    assert pydev_monkey._select_fork_exec_executable([str(bad), str(good)]) == str(good)
    # A working nested shebang stays viable.
    wrapper.write_text("#!/usr/bin/env python3\nprint('wrapper')\n")
    assert pydev_monkey._select_fork_exec_executable([str(bad), str(good)]) == str(bad)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_non_utf8_shebang_program(tmp_path) -> None:
    # A shebang program whose path is not valid UTF-8 is still the
    # program the kernel would run: the entry is viable and must not
    # be skipped for a later one.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    program = os.fsencode(tmp_path) + b"/env_\xff"
    with open(program, "wb") as stream:
        stream.write(b"#!/bin/sh\n")
    os.chmod(program, 0o755)
    script = tmp_path / "child_script"
    script.write_bytes(b"#" + b"!" + program + b" python3\nprint('hello')\n")
    script.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    assert pydev_monkey._select_fork_exec_executable([str(script), str(good)]) == str(script)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_selected_bare_candidate_is_literal(tmp_path, monkeypatch) -> None:
    # The selected executable list entry is a literal path, already
    # PATH-expanded by the caller: patching must not search PATH again
    # and land on a different (broken) namesake.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    bad_script = bad_dir / "task"
    bad_script.write_text("#!/nonexistent/python3\nprint('bad')\n")
    bad_script.chmod(0o755)
    good_script = tmp_path / "task"
    good_script.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good_script.chmod(0o755)

    monkeypatch.chdir(tmp_path)
    env_list = ["PATH=" + str(bad_dir) + os.pathsep + "/usr/bin" + os.pathsep + "/bin"]
    other_args = ((str(bad_script), "task"), True, (), str(tmp_path), env_list)
    new_args, new_other_args = pydev_monkey._patch_fork_exec_args(["task", "hello"], other_args)
    assert new_other_args[0] == ("/usr/bin/env",)
    assert new_args[new_args.index("--file") + 1] == str(good_script)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_executable_mismatch_python_named_script(tmp_path) -> None:
    # A script whose name contains "python" must not be mistaken for
    # an interpreter when the launch is patched from the selected
    # executable: the script stays the --file target.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "python-task"
    script.write_text("#!/usr/bin/python3\nprint('hello')\n")
    script.chmod(0o755)

    new_args, executable = pydev_monkey._patch_args_for_launch(
        str(script), ["custom_name", "hello"]
    )
    assert executable == "/usr/bin/python3"
    assert new_args[new_args.index("--file") + 1] == str(script)
    assert new_args[-1] == "hello"


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_text_file_without_shebang(tmp_path, monkeypatch) -> None:
    # An executable text file without a shebang fails with ENOEXEC,
    # so fork_exec moves on: it is not a viable candidate, and neither
    # is a malformed ELF header, while a real binary for this host is.
    import shutil

    monkeypatch.setattr(pydev_monkey, "_binfmt_misc_has_handlers", lambda: False)

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    text_file = tmp_path / "text_candidate"
    text_file.write_text("echo hello\n")
    text_file.chmod(0o755)
    fake_elf = tmp_path / "fake_elf_candidate"
    fake_elf.write_bytes(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 64)
    fake_elf.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    assert pydev_monkey._select_fork_exec_executable([str(text_file), str(good)]) == str(good)
    assert pydev_monkey._select_fork_exec_executable([str(fake_elf), str(good)]) == str(good)
    true_binary = shutil.which("true")
    if true_binary is not None:
        binary_file = tmp_path / "binary_candidate"
        shutil.copy(true_binary, binary_file)
        binary_file.chmod(0o755)
        assert pydev_monkey._select_fork_exec_executable(
            [str(binary_file), str(good)]
        ) == str(binary_file)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_python_named_script(tmp_path) -> None:
    # A script whose name contains "python" is still a script when it
    # has a python shebang: patch_args must keep it as the --file
    # target instead of mistaking it for an interpreter.
    from _pydevd_bundle.pydevd_command_line_handling import get_pydevd_file

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "python-task"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)

    assert pydev_monkey.patch_args([str(script), "bar"]) == [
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
def test_fork_exec_candidate_malformed_native_elf(tmp_path) -> None:
    # A header with this host's machine type but no executable type
    # and no program headers is conclusively not executable, and a
    # 32-bit x86 header is conclusively not a failure on x86_64 (the
    # host runs compatibility binaries): viability follows the ELF
    # header, not just the magic.
    import platform
    import struct

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    malformed = tmp_path / "malformed_candidate"
    header = bytearray(64)
    header[:4] = b"\x7fELF"
    header[4] = 2
    header[5] = 1
    struct.pack_into("<H", header, 18, 62 if platform.machine() == "x86_64" else 183)
    malformed.write_bytes(bytes(header))
    malformed.chmod(0o755)
    if platform.machine() in ("x86_64", "aarch64"):
        assert pydev_monkey._select_fork_exec_executable(
            [str(malformed), str(good)]
        ) == str(good)

    if platform.machine() == "x86_64" and sys.platform != "darwin":
        compat = tmp_path / "compat_candidate"
        compat_header = bytearray(52)
        compat_header[:4] = b"\x7fELF"
        compat_header[4] = 1
        compat_header[5] = 1
        struct.pack_into("<H", compat_header, 16, 2)
        struct.pack_into("<H", compat_header, 18, 3)
        struct.pack_into("<I", compat_header, 28, 52)
        struct.pack_into("<H", compat_header, 42, 32)
        struct.pack_into("<H", compat_header, 44, 1)
        phdr = bytearray(32)
        struct.pack_into("<I", phdr, 0, 1)
        compat.write_bytes(bytes(compat_header) + bytes(phdr))
        compat.chmod(0o755)
        assert pydev_monkey._select_fork_exec_executable(
            [str(compat), str(good)]
        ) == str(compat)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_relative_elf_loader(tmp_path) -> None:
    # A relative PT_INTERP loader is resolved against the child's
    # working directory, like the kernel does in the fork_exec child:
    # the same binary is viable from "/" and not from elsewhere.
    import shutil

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    true_binary = shutil.which("true")
    if true_binary is None:
        pytest.skip("no true binary available")
    data = open(true_binary, "rb").read()
    absolute_interp = b"/lib64/ld-linux-x86-64.so.2\x00"
    if absolute_interp not in data:
        pytest.skip("unexpected loader path in true binary")
    relative_interp = b"lib64/ld-linux-x86-64.so.2\x00\x00"
    binary_file = tmp_path / "binary_candidate"
    binary_file.write_bytes(data.replace(absolute_interp, relative_interp))
    binary_file.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    assert pydev_monkey._select_fork_exec_executable(
        [str(binary_file), str(good)], cwd="/"
    ) == str(binary_file)
    assert pydev_monkey._select_fork_exec_executable(
        [str(binary_file), str(good)], cwd="/nonexistent"
    ) == str(good)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_non_executable_elf_loader(tmp_path) -> None:
    # A PT_INTERP loader that exists but is not executable makes the
    # exec fail with EACCES, so the entry is not viable either.
    import platform
    import struct

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    loader = tmp_path / "fake_loader"
    loader.write_bytes(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 64)
    loader.chmod(0o644)
    interp = os.fsencode(loader) + b"\x00"
    header = bytearray(64)
    header[:4] = b"\x7fELF"
    header[4] = 2
    header[5] = 1
    struct.pack_into("<H", header, 16, 3)
    struct.pack_into("<H", header, 18, 62 if platform.machine() == "x86_64" else 183)
    struct.pack_into("<Q", header, 32, 64)
    struct.pack_into("<H", header, 54, 56)
    struct.pack_into("<H", header, 56, 2)
    load_phdr = bytearray(56)
    struct.pack_into("<I", load_phdr, 0, 1)
    interp_phdr = bytearray(56)
    struct.pack_into("<I", interp_phdr, 0, 3)
    struct.pack_into("<Q", interp_phdr, 8, 64 + 112)
    struct.pack_into("<Q", interp_phdr, 32, len(interp))
    binary_file = tmp_path / "binary_candidate"
    binary_file.write_bytes(bytes(header) + bytes(load_phdr) + bytes(interp_phdr) + interp)
    binary_file.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    assert pydev_monkey._select_fork_exec_executable(
        [str(binary_file), str(good)]
    ) == str(good)
    loader.chmod(0o755)
    # An executable but malformed loader is still a conclusive
    # failure: the kernel cannot load it as the interpreter.
    assert pydev_monkey._select_fork_exec_executable(
        [str(binary_file), str(good)]
    ) == str(good)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_truncated_elf_loader(tmp_path) -> None:
    # A loader whose ELF header is truncated (valid magic, class,
    # type and machine, but shorter than a full header) cannot be
    # loaded: the entry pointing at it is not viable.
    import platform
    import struct

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    loader = tmp_path / "truncated_loader"
    loader_header = bytearray(20)
    loader_header[:4] = b"\x7fELF"
    loader_header[4] = 2
    loader_header[5] = 1
    struct.pack_into("<H", loader_header, 16, 3)
    struct.pack_into("<H", loader_header, 18, 62 if platform.machine() == "x86_64" else 183)
    loader.write_bytes(bytes(loader_header))
    loader.chmod(0o755)

    interp = os.fsencode(loader) + b"\x00"
    header = bytearray(64)
    header[:4] = b"\x7fELF"
    header[4] = 2
    header[5] = 1
    struct.pack_into("<H", header, 16, 3)
    struct.pack_into("<H", header, 18, 62 if platform.machine() == "x86_64" else 183)
    struct.pack_into("<Q", header, 32, 64)
    struct.pack_into("<H", header, 54, 56)
    struct.pack_into("<H", header, 56, 2)
    load_phdr = bytearray(56)
    struct.pack_into("<I", load_phdr, 0, 1)
    interp_phdr = bytearray(56)
    struct.pack_into("<I", interp_phdr, 0, 3)
    struct.pack_into("<Q", interp_phdr, 8, 64 + 112)
    struct.pack_into("<Q", interp_phdr, 32, len(interp))
    binary_file = tmp_path / "binary_candidate"
    binary_file.write_bytes(bytes(header) + bytes(load_phdr) + bytes(interp_phdr) + interp)
    binary_file.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    if platform.machine() in ("x86_64", "aarch64"):
        assert pydev_monkey._select_fork_exec_executable(
            [str(binary_file), str(good)]
        ) == str(good)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_wrong_phentsize(tmp_path) -> None:
    # The kernel requires the program header entry size to be exact:
    # an oversized e_phentsize is an ENOEXEC, not a viable binary.
    import shutil
    import struct

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    true_binary = shutil.which("true")
    if true_binary is None:
        pytest.skip("no true binary available")
    data = bytearray(open(true_binary, "rb").read())
    if len(data) < 56 or data[:4] != b"\x7fELF" or data[4] != 2:
        pytest.skip("unexpected true binary format")
    struct.pack_into("<H", data, 54, 57)
    binary_file = tmp_path / "binary_candidate"
    binary_file.write_bytes(bytes(data))
    binary_file.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    assert pydev_monkey._select_fork_exec_executable(
        [str(binary_file), str(good)]
    ) == str(good)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_oversized_phdr_table(tmp_path) -> None:
    # The kernel rejects ELF program header tables over 64 KiB: such
    # a binary is not a viable candidate even when the file is large
    # enough to hold the table it declares.
    import platform
    import struct

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    header = bytearray(64)
    header[:4] = b"\x7fELF"
    header[4] = 2
    header[5] = 1
    struct.pack_into("<H", header, 16, 3)
    struct.pack_into("<H", header, 18, 62 if platform.machine() == "x86_64" else 183)
    struct.pack_into("<Q", header, 32, 64)
    struct.pack_into("<H", header, 54, 56)
    struct.pack_into("<H", header, 56, 1171)
    binary_file = tmp_path / "binary_candidate"
    binary_file.write_bytes(bytes(header) + b"\x00" * (1171 * 56))
    binary_file.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    if platform.machine() in ("x86_64", "aarch64"):
        assert pydev_monkey._select_fork_exec_executable(
            [str(binary_file), str(good)]
        ) == str(good)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_monkey_patch_args_shebang_line_too_long(tmp_path) -> None:
    # A shebang line beyond the kernel's 256-byte buffer cannot be
    # launched as a script at all: the args are left unchanged and
    # the entry is not a viable fork_exec candidate.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text(
        "#!" + "/" * pydev_monkey._SHEBANG_WINDOW + "usr/bin/python3\nprint('hello')\n"
    )
    script.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    check: list[str] = [str(script), "bar"]
    assert pydev_monkey.patch_args(check[:]) == check
    assert pydev_monkey._select_fork_exec_executable([str(script), str(good)]) == str(good)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_shebang_long_argument(tmp_path) -> None:
    # A shebang whose optional argument runs past the kernel's
    # buffer is truncated by the kernel, not rejected: the entry is
    # viable (unlike a pathname that is itself unterminated there,
    # covered by test_monkey_patch_args_shebang_line_too_long).
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "long_arg_script"
    script.write_text("#!/bin/true " + "x" * 300 + "\n")
    script.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    assert pydev_monkey._select_fork_exec_executable([str(script), str(good)]) == str(script)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_shebang_window_edges(tmp_path) -> None:
    # The kernel's shebang window is 256 bytes and a NUL terminates
    # the interpreter pathname: a pathname ending at the last window
    # byte, or at a NUL, still launches.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    edge = tmp_path / "edge_script"
    edge.write_bytes(b"#!" + b"/" * 245 + b"bin/true\n")
    edge.chmod(0o755)
    assert pydev_monkey._select_fork_exec_executable([str(edge), str(good)]) == str(edge)

    nul = tmp_path / "nul_script"
    nul.write_bytes(b"#!/bin/true\x00ignored\n")
    nul.chmod(0o755)
    assert pydev_monkey._select_fork_exec_executable([str(nul), str(good)]) == str(nul)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_fork_exec_candidate_foreign_elf_binfmt(tmp_path, monkeypatch) -> None:
    # A foreign-architecture ELF is conclusively unexecutable only
    # when no binfmt_misc handler (i.e.: qemu) is registered for it:
    # with a handler present, the entry stays viable.
    import platform
    import shutil
    import struct

    if platform.machine() != "x86_64" or sys.platform != "linux":
        pytest.skip("test is written for an x86_64 Linux host")
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    true_binary = shutil.which("true")
    if true_binary is None:
        pytest.skip("no true binary available")
    data = bytearray(open(true_binary, "rb").read())
    if len(data) < 20 or data[:4] != b"\x7fELF":
        pytest.skip("unexpected true binary format")
    struct.pack_into("<H", data, 18, 183)
    binary_file = tmp_path / "binary_candidate"
    binary_file.write_bytes(bytes(data))
    binary_file.chmod(0o755)
    good = tmp_path / "good_script"
    good.write_text("#!/usr/bin/env python3\nprint('good')\n")
    good.chmod(0o755)

    monkeypatch.setattr(pydev_monkey, "_binfmt_misc_has_handlers", lambda: False)
    assert pydev_monkey._select_fork_exec_executable(
        [str(binary_file), str(good)]
    ) == str(good)
    monkeypatch.setattr(pydev_monkey, "_binfmt_misc_has_handlers", lambda: True)
    assert pydev_monkey._select_fork_exec_executable(
        [str(binary_file), str(good)]
    ) == str(binary_file)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_executable_mismatch_nested_shebang(tmp_path) -> None:
    # When the selected script's interpreter is itself a script, the
    # rewrite would retarget to the interpreter script while the
    # launch executable stayed the interpreter: such nested launches
    # are left unchanged instead of being mismatched.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    wrapper = tmp_path / "python-wrapper"
    wrapper.write_text("#!/usr/bin/python3\nprint('wrapper')\n")
    wrapper.chmod(0o755)
    script = tmp_path / "child_script"
    script.write_text("#!%s\nprint('hello')\n" % wrapper)
    script.chmod(0o755)

    for argv0 in ("custom_name", "python3", str(script)):
        original_args: list[str] = [argv0, "hello"]
        assert pydev_monkey._patch_args_for_launch(
            str(script), original_args[:]
        ) == (original_args, None)

    # The same holds when the interpreter script is not itself a
    # python script.
    wrapper.write_text("#!/bin/sh\necho wrapper\n")
    for argv0 in ("custom_name", "python3", str(script)):
        original_args = [argv0, "hello"]
        assert pydev_monkey._patch_args_for_launch(
            str(script), original_args[:]
        ) == (original_args, None)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_executable_mismatch_unsupported_shebang(tmp_path) -> None:
    # A selected script with a python shebang in an unsupported form
    # (quoted env -S arguments) cannot be patched safely: with a
    # python-like argv[0], the launch is preserved instead of handing
    # the script the debugger bootstrap arguments.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text('#!/usr/bin/env -S python3 "-O"\nprint(\'hello\')\n')
    script.chmod(0o755)

    original_args: list[str] = ["python3", "hello"]
    assert pydev_monkey._patch_args_for_launch(
        str(script), original_args[:]
    ) == (original_args, None)

    # The python name can also appear after other env options and
    # assignments in the shebang.
    script.write_text("#!/usr/bin/env -S -u FOO python3\nprint('hello')\n")
    assert pydev_monkey._patch_args_for_launch(
        str(script), original_args[:]
    ) == (original_args, None)

    # And it can be quoted under env -S quoting rules.
    script.write_text('#!/usr/bin/env -S p"ython3" -O\nprint(\'hello\')\n')
    assert pydev_monkey._patch_args_for_launch(
        str(script), original_args[:]
    ) == (original_args, None)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_nested_interpreter_uses_launch_env(tmp_path, monkeypatch) -> None:
    # The script-interpreter check must resolve the env-shebang
    # interpreter through the launch environment, not the
    # file-location environment: with posix_spawn-style arguments
    # (file_env=None), a python3 shell wrapper that only exists in
    # the child's PATH is the interpreter env will actually run.
    import shutil

    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    script = tmp_path / "child_script"
    script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    script.chmod(0o755)

    parent_bin = tmp_path / "parent_bin"
    parent_bin.mkdir()
    parent_python = parent_bin / "python3"
    shutil.copy(shutil.which("true"), parent_python)
    parent_python.chmod(0o755)

    child_bin = tmp_path / "child_bin"
    child_bin.mkdir()
    wrapper = child_bin / "python3"
    wrapper.write_text("#!/bin/sh\necho wrapper\n")
    wrapper.chmod(0o755)

    monkeypatch.setenv("PATH", str(parent_bin) + os.pathsep + "/usr/bin" + os.pathsep + "/bin")
    child_env = {"PATH": str(child_bin) + os.pathsep + "/usr/bin" + os.pathsep + "/bin"}

    for argv0 in (str(script), "custom_name"):
        original_args: list[str] = [argv0, "hello"]
        assert pydev_monkey._patch_args_for_launch(
            str(script), original_args[:], env=child_env, file_env=None
        ) == (original_args, None)


@pytest.mark.skipif(
    sys.platform == "win32", reason="Shebang execution is not supported on Windows."
)
def test_shebang_launch_script_env_program(tmp_path) -> None:
    # An env program that is itself a script cannot be launched
    # through faithfully either: the launch is preserved.
    SetupHolder.setup = {"client": "127.0.0.1", "port": "0", "multiprocess": True}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_env = bin_dir / "env"
    fake_env.write_text("#!/bin/sh\nexec \"$@\"\n")
    fake_env.chmod(0o755)
    script = tmp_path / "child_script"
    script.write_text("#!%s -S python3 -O\nprint('hello')\n" % fake_env)
    script.chmod(0o755)

    shebang_info = pydev_monkey._parse_shebang(str(script))
    assert shebang_info is not None and shebang_info[3]

    for argv0 in (str(script), "custom_name"):
        original_args: list[str] = [argv0, "hello"]
        assert pydev_monkey._patch_args_for_launch(
            str(script), original_args[:]
        ) == (original_args, None)
