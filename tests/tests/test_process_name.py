# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import multiprocessing
import os
import sys
from types import ModuleType, SimpleNamespace

import pytest

from debugpy.server import process_name


@pytest.fixture(autouse=True)
def reset_execution_target(monkeypatch):
    monkeypatch.setattr(process_name, "_execution_target", None)
    monkeypatch.setattr(process_name, "_multiprocessing_name_hint", None)
    monkeypatch.setattr(
        multiprocessing,
        "current_process",
        lambda: SimpleNamespace(name="MainProcess"),
    )


def test_named_multiprocessing_process_takes_precedence(monkeypatch):
    process_name.set_execution_target("file", "parent.py")
    monkeypatch.setattr(
        process_name, "_multiprocessing_process_name", lambda: "worker"
    )

    assert process_name.get_process_name() == "worker"


def test_multiprocessing_name_round_trips_through_argv(monkeypatch):
    monkeypatch.setattr(
        process_name,
        "sys",
        SimpleNamespace(argv=["-c"], executable=os.path.join("some", "python")),
    )
    name_arg = process_name.multiprocessing_name_arg("worker \N{SNOWMAN}")

    process_name.set_multiprocessing_name_from_argv(
        ["-c", "--multiprocessing-fork", name_arg]
    )

    assert process_name.get_process_names() == (
        "worker \N{SNOWMAN}",
        "worker \N{SNOWMAN}",
    )


def test_invalid_multiprocessing_name_arg_is_ignored(monkeypatch):
    process_name.set_multiprocessing_name_from_argv(
        ["--multiprocessing-fork", "--debugpy-multiprocessing-name=not-base64!"]
    )

    assert process_name._multiprocessing_name_hint is None


def test_multiprocessing_name_arg_is_ignored_without_spawn_marker():
    name_arg = process_name.multiprocessing_name_arg("worker")

    process_name.set_multiprocessing_name_from_argv([name_arg])

    assert process_name._multiprocessing_name_hint is None


@pytest.mark.parametrize(
    ("kind", "target", "expected"),
    [
        ("file", "relative/script.py", "relative/script.py"),
        ("module", "package.worker", "package.worker"),
        ("code", "print('secret')", "-c"),
    ],
)
def test_cli_execution_target(kind, target, expected):
    process_name.set_execution_target(kind, target)

    assert process_name.get_process_name() == expected


@pytest.mark.parametrize(
    ("spec_name", "expected"),
    [
        ("package.worker", "package.worker"),
        ("package.__main__", "package"),
    ],
)
def test_attached_module(monkeypatch, spec_name, expected):
    main = ModuleType("__main__")
    main.__spec__ = SimpleNamespace(name=spec_name)
    monkeypatch.setattr(process_name, "__main__", main)

    assert process_name.get_process_name() == expected


def test_attached_script(monkeypatch):
    main = ModuleType("__main__")
    main.__file__ = "C:\\workspace\\script.py"
    monkeypatch.setattr(process_name, "__main__", main)

    assert process_name.get_process_name() == "C:\\workspace\\script.py"


@pytest.mark.parametrize("argv_0", ["", "-"])
def test_interactive_execution_uses_executable(monkeypatch, argv_0):
    main = ModuleType("__main__")
    executable = os.path.join("some", "python")
    monkeypatch.setattr(process_name, "__main__", main)
    monkeypatch.setattr(
        process_name,
        "sys",
        SimpleNamespace(argv=[argv_0], executable=executable),
    )

    assert process_name.get_process_name() == "python"


def test_code_execution_inferred_from_argv(monkeypatch):
    main = ModuleType("__main__")
    monkeypatch.setattr(process_name, "__main__", main)
    monkeypatch.setattr(
        process_name,
        "sys",
        SimpleNamespace(argv=["-c"], executable=os.path.join("some", "python")),
    )

    assert process_name.get_process_name() == "-c"


def test_missing_target_and_executable_uses_python(monkeypatch):
    main = ModuleType("__main__")
    monkeypatch.setattr(process_name, "__main__", main)
    monkeypatch.setattr(
        process_name,
        "sys",
        SimpleNamespace(argv=[], executable=""),
    )

    assert process_name.get_process_name() == "Python"


def test_unloaded_multiprocessing_is_not_imported(monkeypatch):
    imported = []

    class RejectMultiprocessingImport:
        def find_spec(self, fullname, path=None, target=None):
            if fullname == "multiprocessing":
                imported.append(fullname)
                raise AssertionError("multiprocessing must not be imported")
            return None

    monkeypatch.delitem(sys.modules, "multiprocessing", raising=False)
    monkeypatch.setattr(
        sys, "meta_path", [RejectMultiprocessingImport(), *sys.meta_path]
    )
    process_name.set_execution_target("file", "script.py")

    assert process_name.get_process_names() == ("script.py", "MainProcess")
    assert "multiprocessing" not in sys.modules
    assert imported == []


def test_unloaded_multiprocessing_uses_hint_without_importing(monkeypatch):
    monkeypatch.delitem(sys.modules, "multiprocessing", raising=False)
    process_name.set_multiprocessing_name_hint("worker-1")

    assert process_name.get_process_names() == ("worker-1", "worker-1")
    assert "multiprocessing" not in sys.modules


def test_unloaded_multiprocessing_picks_up_module_when_loaded_later(monkeypatch):
    monkeypatch.delitem(sys.modules, "multiprocessing", raising=False)
    process_name.set_execution_target("file", "script.py")
    assert process_name.get_process_names() == ("script.py", "MainProcess")

    loaded = SimpleNamespace(
        current_process=lambda: SimpleNamespace(name="later-worker")
    )
    monkeypatch.setitem(sys.modules, "multiprocessing", loaded)

    assert process_name.get_process_names() == ("later-worker", "later-worker")


def test_partially_initialized_multiprocessing_falls_back_cleanly(monkeypatch):
    monkeypatch.setitem(sys.modules, "multiprocessing", ModuleType("multiprocessing"))
    process_name.set_execution_target("file", "script.py")

    assert process_name.get_process_names() == ("script.py", "MainProcess")

    process_name.set_multiprocessing_name_hint("worker-hint")
    assert process_name.get_process_names() == ("worker-hint", "worker-hint")
