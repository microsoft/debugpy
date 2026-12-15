# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for debugpy.server.tracing.frame_classification.

The predicates only read ``frame.f_code.co_filename``, so synthetic frames are
duck-typed objects carrying just that attribute. Real stdlib paths are used for
deterministic, cross-platform stdlib assertions.
"""

from __future__ import annotations

import importlib.util
import ntpath
import os
import posixpath
from pathlib import Path

import pytest

from debugpy.server.tracing import frame_classification as fc

from tests.tests._frames import fake_frame


def _frame(filename: str):
    return fake_frame(filename)


_STDLIB_FILE = os.__file__  # a real stdlib module path on the running interpreter


# ---- _path_under_roots: Windows path-case correctness ----

@pytest.mark.parametrize(
    "filename,roots,normcase,expected",
    [
        # Windows: case-insensitive prefix match must succeed despite case diff.
        ("C:\\Python311\\Lib\\os.py", ("c:\\python311\\lib",), ntpath.normcase, True),
        ("c:\\python311\\lib\\os.py", ("c:\\python311\\lib",), ntpath.normcase, True),
        # POSIX normcase does not fold case, so a case mismatch must NOT match.
        ("/USR/LIB/python3.11/os.py", ("/usr/lib/python3.11",), posixpath.normcase, False),
        ("/usr/lib/python3.11/os.py", ("/usr/lib/python3.11",), posixpath.normcase, True),
        # Multi-root matching checks all candidate prefixes.
        (
            "/usr/local/lib/python3.11/os.py",
            ("/usr/lib/python3.11", "/usr/local/lib/python3.11"),
            posixpath.normcase,
            True,
        ),
        (
            "/opt/app/mod.py",
            ("/usr/lib/python3.11", "/usr/local/lib/python3.11"),
            posixpath.normcase,
            False,
        ),
        # No roots -> never matches.
        ("/usr/lib/python3.11/os.py", (), posixpath.normcase, False),
    ],
)
def test_path_under_roots_respects_normcase(filename, roots, normcase, expected):
    assert fc._path_under_roots(filename, roots, normcase) is expected


def test_path_under_roots_avoids_generator_frame():
    import sys

    called_names = []
    previous = sys.gettrace()

    def trace(frame, event, arg):
        if event == "call":
            called_names.append(frame.f_code.co_name)
        return trace

    sys.settrace(trace)
    try:
        assert fc._path_under_roots(
            "/usr/local/lib/python3.11/os.py",
            ("/usr/lib/python3.11", "/usr/local/lib/python3.11"),
            posixpath.normcase,
        )
    finally:
        sys.settrace(previous)

    assert "<genexpr>" not in called_names


# ---- is_internal_python_frame ----

@pytest.mark.parametrize(
    "filename,expected",
    [
        ("<frozen importlib._bootstrap>", True),
        ("<frozen runpy>", True),
        ("<string>", False),
        ("<stdin>", False),
    ],
)
def test_is_internal_python_frame_handles_special_origins(filename, expected):
    assert fc.is_internal_python_frame(_frame(filename)) is expected
    assert fc.is_internal_python_filename(filename) is expected


def test_is_internal_python_frame_true_for_debugpy_code():
    assert fc.is_internal_python_frame(_frame(fc.__file__)) is True
    assert fc.is_internal_python_filename(fc.__file__) is True
    assert fc.is_debugpy_filename(fc.__file__) is True


def test_is_internal_python_frame_false_for_user_path(tmp_path):
    user_file = tmp_path / "user_code.py"
    user_file.write_text("x = 1\n")
    assert fc.is_internal_python_frame(_frame(str(user_file))) is False
    assert fc.is_internal_python_filename(str(user_file)) is False
    assert fc.is_debugpy_filename(str(user_file)) is False
    assert fc.is_debugpy_filename("<frozen importlib._bootstrap>") is False


def test_internal_filename_does_not_match_similarly_named_directory(tmp_path):
    filename = str(tmp_path / "debugpy" / "user.py")
    assert not fc.is_internal_python_filename(filename)
    assert not fc.is_debugpy_filename(filename)
    sibling = str(fc.DEBUGPY_ROOT.parent / "debugpy_extra" / "user.py")
    assert not fc.is_debugpy_filename(sibling)


@pytest.mark.skipif(os.name != "nt", reason="Windows path case")
def test_internal_filename_respects_windows_path_case():
    assert fc.is_internal_python_filename(fc.__file__.upper())
    assert fc.is_debugpy_filename(fc.__file__.upper())
    assert fc.is_debugpy_filename(fc.__file__.upper().replace("\\", "/"))


# ---- is_stdlib_frame ----


def test_is_stdlib_frame_true_for_real_stdlib_file():
    assert fc.is_stdlib_frame(_frame(_STDLIB_FILE)) is True


def test_is_stdlib_frame_false_for_user_path(tmp_path):
    user_file = tmp_path / "user_code.py"
    user_file.write_text("x = 1\n")
    assert fc.is_stdlib_frame(_frame(str(user_file))) is False


@pytest.mark.parametrize(
    "filename,expected",
    [("<frozen runpy>", True), ("<string>", False), ("<stdin>", False)],
)
def test_is_stdlib_frame_handles_special_origins(filename, expected):
    assert fc.is_stdlib_frame(_frame(filename)) is expected


# ---- is_site_packages_frame / is_library_frame ----

@pytest.mark.parametrize(
    "segment",
    ["site-packages", "dist-packages"],
)
def test_is_site_packages_frame_detects_package_dirs(tmp_path, segment):
    pkg_file = tmp_path / segment / "thirdparty" / "mod.py"
    pkg_file.parent.mkdir(parents=True)
    pkg_file.write_text("x = 1\n")
    frame = _frame(str(pkg_file))
    assert fc.is_site_packages_frame(frame) is True
    assert fc.is_library_frame(frame) is True


def test_is_site_packages_frame_false_for_plain_user_path(tmp_path):
    user_file = tmp_path / "project" / "mod.py"
    user_file.parent.mkdir(parents=True)
    user_file.write_text("x = 1\n")
    assert fc.is_site_packages_frame(_frame(str(user_file))) is False


def test_is_library_frame_true_for_stdlib():
    assert fc.is_library_frame(_frame(_STDLIB_FILE)) is True


# ---- filename predicates (hot path) ----

def test_is_stdlib_filename_true_for_real_stdlib_file():
    assert fc.is_stdlib_filename(_STDLIB_FILE) is True


@pytest.mark.parametrize("path_name", ["stdlib", "platstdlib"])
def test_stdlib_filename_keeps_configured_and_resolved_roots(
    tmp_path, monkeypatch, path_name
):
    configured = tmp_path / "python-alias" / "Lib"
    resolved = tmp_path / "python-versioned" / "Lib"
    resolve = Path.resolve

    def resolve_alias(path, *args, **kwargs):
        if path == configured:
            return resolved
        return resolve(path, *args, **kwargs)

    with monkeypatch.context() as patches:
        patches.setattr(
            fc.sysconfig, "get_path",
            lambda name: str(configured) if name == path_name else None,
        )
        patches.setattr(Path, "resolve", resolve_alias)
        spec = importlib.util.spec_from_file_location("stdlib_aliases", fc.__file__)
        assert spec is not None and spec.loader is not None
        classification = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(classification)

    assert classification.STDLIB_ROOTS == (resolved,)

    def no_filesystem_resolution(*args, **kwargs):
        pytest.fail("The stdlib filename hot path must not resolve filenames")

    with monkeypatch.context() as patches:
        patches.setattr(Path, "resolve", no_filesystem_resolution)
        for root in (configured, resolved):
            filename = str(root / "os.py")
            assert classification.is_stdlib_filename(filename) is True
            if os.name == "nt":
                assert classification.is_stdlib_filename(filename.upper()) is True
            for packages in ("site-packages", "dist-packages"):
                assert classification.is_stdlib_filename(
                    str(root / packages / "thirdparty.py")
                ) is False
            for sibling in ("Library", "Lib-user"):
                assert classification.is_stdlib_filename(
                    str(root.with_name(sibling) / "user.py")
                ) is False
        assert classification.is_stdlib_filename(str(tmp_path / "user.py")) is False


@pytest.mark.parametrize("filename", ["<frozen importlib._bootstrap>", "<frozen runpy>"])
def test_is_stdlib_filename_treats_frozen_as_stdlib(filename):
    assert fc.is_stdlib_filename(filename) is True


@pytest.mark.parametrize("filename", ["<string>", "<stdin>"])
def test_is_stdlib_filename_user_special_origins_not_stdlib(filename):
    assert fc.is_stdlib_filename(filename) is False


def test_is_stdlib_filename_excludes_site_packages():
    stdlib_dir = os.path.dirname(_STDLIB_FILE)
    sp = os.path.join(stdlib_dir, "site-packages", "thirdparty", "mod.py")
    assert fc.is_stdlib_filename(sp) is False


@pytest.mark.parametrize(
    "filename,expected",
    [
        ("/x/site-packages/m.py", True),
        ("/x/dist-packages/m.py", True),
        ("/x/project/m.py", False),
    ],
)
def test_is_site_packages_filename(filename, expected):
    assert fc.is_site_packages_filename(filename) is expected


def test_pep649_annotate_classification(monkeypatch):
    ann_frame = fake_frame("/app/user_mod.py", co_name="__annotate__")
    user_frame = fake_frame("/app/user_mod.py", co_name="regular_fn")

    monkeypatch.setattr(fc, "_IS_PY314_PLUS", True)
    assert fc.is_annotate_code(ann_frame.f_code) is True
    assert fc.is_annotate_code(user_frame.f_code) is False
    assert fc.is_stdlib_code(ann_frame.f_code) is True
    assert fc.is_stdlib_code(user_frame.f_code) is False
    assert fc.is_internal_exception_code(ann_frame.f_code) is True
    assert fc.is_internal_exception_code(user_frame.f_code) is False
    assert fc.is_stdlib_frame(ann_frame) is True
    assert fc.is_library_frame(ann_frame) is True
    assert fc.is_internal_python_frame(ann_frame) is False
    assert fc.is_stdlib_frame(user_frame) is False
    assert fc.is_library_frame(user_frame) is False

    monkeypatch.setattr(fc, "_IS_PY314_PLUS", False)
    assert fc.is_annotate_code(ann_frame.f_code) is False
    assert fc.is_stdlib_code(ann_frame.f_code) is False
    assert fc.is_internal_exception_code(ann_frame.f_code) is False
    assert fc.is_stdlib_frame(ann_frame) is False
    assert fc.is_library_frame(ann_frame) is False
