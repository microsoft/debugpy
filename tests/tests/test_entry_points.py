# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for the packaging console_scripts entry points.

Port of upstream debugpy #1870, which added a ``debugpy-adapter`` entry point so
the adapter can be launched directly instead of via ``python -m debugpy.adapter``.
"""

from __future__ import annotations

import inspect
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

import debugpy


@pytest.mark.parametrize(
    ("entry_point", "linked_script"),
    [
        pytest.param(".", False, id="directory"),
        pytest.param("__main__.py", False, id="file"),
        pytest.param(
            ".",
            True,
            id="directory-with-linked-script",
            marks=pytest.mark.skipif(os.name != "posix", reason="Requires symlinks"),
        ),
    ],
)
def test_adapter_by_path_preserves_import_order(tmp_path, entry_point, linked_script):
    bundle = tmp_path / "bundle"
    package = bundle / "debugpy"
    shutil.copytree(
        pathlib.Path(debugpy.__file__).parent,
        package,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    if linked_script:
        script = package / "adapter" / "__main__.py"
        target = script.rename(tmp_path / "adapter_main.py")
        script.symlink_to(target)

    marker = "loaded the selected debugpy bundle"
    with (package / "__init__.py").open("a", encoding="utf-8") as stream:
        stream.write(f"\nprint({marker!r})\n")

    for directory in (bundle, package / "adapter"):
        (directory / "dataclasses.py").write_text(
            'raise AssertionError("shadowed stdlib dataclasses")\n', encoding="utf-8"
        )
    other = tmp_path / "other" / "debugpy"
    other.mkdir(parents=True)
    (other / "__init__.py").write_text(
        'raise AssertionError("loaded debugpy from PYTHONPATH")\n', encoding="utf-8"
    )

    result = subprocess.run(
        [
            sys.executable,
            "-S",
            "-Xfrozen_modules=off",
            str(pathlib.Path("debugpy", "adapter") / entry_point),
            "--help",
        ],
        cwd=bundle,
        env={**os.environ, "PYTHONPATH": str(other.parent)},
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert marker in result.stdout


def test_adapter_main_is_callable_without_arguments():
    # The "debugpy-adapter" console script invokes main() with no arguments, so
    # main() must be able to parse sys.argv itself.
    from debugpy.adapter import __main__ as adapter_main

    assert callable(adapter_main.main)

    sig = inspect.signature(adapter_main.main)
    for param in sig.parameters.values():
        is_optional = param.default is not inspect.Parameter.empty
        is_variadic = param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        )
        assert is_optional or is_variadic, (
            f"main() parameter {param.name!r} must be optional so the entry "
            f"point can call main() with no arguments"
        )


def test_server_cli_main_is_callable():
    from debugpy.server import cli

    assert callable(cli.main)


def test_console_scripts_declared_in_setup():
    setup_py = pathlib.Path(__file__).resolve().parents[2] / "setup.py"
    text = setup_py.read_text(encoding="utf-8")

    assert "debugpy = debugpy.server.cli:main" in text
    assert "debugpy-adapter = debugpy.adapter.__main__:main" in text
