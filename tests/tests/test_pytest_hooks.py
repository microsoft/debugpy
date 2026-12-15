# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import subprocess
import sys
import types

import py
import pytest

import tests
from tests import pytest_hooks


def test_collection_finish_accepts_path_test_data():
    assert isinstance(tests.test_data, py.path.local)
    assert "tests.test_data" not in sys.modules
    pytest_hooks.pytest_collection_finish(None)


def test_collection_finish_rejects_shadowed_test_data(monkeypatch):
    fake_pkg = types.ModuleType("tests.test_data")
    monkeypatch.setattr(tests, "test_data", fake_pkg)
    with pytest.raises(pytest.UsageError, match="NOT_A_PACKAGE"):
        pytest_hooks.pytest_collection_finish(None)


def test_collection_finish_rejects_test_data_in_sys_modules(monkeypatch):
    monkeypatch.setitem(
        sys.modules, "tests.test_data", types.ModuleType("tests.test_data")
    )
    with pytest.raises(pytest.UsageError, match="NOT_A_PACKAGE"):
        pytest_hooks.pytest_collection_finish(None)


def test_attach_test_modules_do_not_shadow_test_data(tmp_path):
    repo_root = str(tests.root.dirpath())
    result = subprocess.run(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "--debugpy-log-dir",
            str(tmp_path / "logs"),
            "--collect-only",
            "-q",
            "tests/debugpy/server/test_attach_to_pid.py",
            "tests/tests/test_windows_injection.py",
            "tests/debugpy/test_breakpoints.py",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_collection_hook_fails_fast_on_test_data_import(tmp_path):
    repo_root = str(tests.root.dirpath())
    bad_test = tmp_path / "test_bad_import.py"
    bad_test.write_text(
        "import tests.test_data\n\ndef test_dummy():\n    pass\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "-p",
            "tests.pytest_hooks",
            "--confcutdir",
            str(tmp_path),
            "--debugpy-log-dir",
            str(tmp_path / "logs"),
            "--collect-only",
            "-q",
            str(bad_test),
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == pytest.ExitCode.USAGE_ERROR, (
        result.stdout + result.stderr
    )
    combined = result.stdout + result.stderr
    assert "NOT_A_PACKAGE" in combined
    assert "INTERNALERROR" not in combined
