# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for debugpy.server.filtering.

The glob matcher and the rule-validation logic are pure string/predicate code,
so they are exercised directly here instead of through a live debug session
(see tests/debugpy/test_exclude_rules.py for the end-to-end wiring smoke).

Paths are written POSIX-style so they match ``os.sep`` on the machines the unit
band runs on; the drive-letter and altsep branches are covered explicitly.
"""

from __future__ import annotations

import pytest

from debugpy.server import filtering
from debugpy.server.filtering import FilesFiltering, glob_matches_path

from tests.tests._frames import fake_frame


def _frame(filename: str, back=None):
    """A synthetic frame carrying only the attributes the filter reads."""
    return fake_frame(filename, f_back=back)


# ---------------------------------------------------------------------------
# glob_matches_path
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path,pattern,expected",
    [
        # Exact matches (case-insensitive: the matcher folds case).
        ("/usr/lib/foo.py", "/usr/lib/foo.py", True),
        ("/usr/lib/FOO.py", "/usr/lib/foo.py", True),
        ("/usr/lib/foo.py", "/usr/lib/bar.py", False),
        # A longer path must not match a shorter pattern and vice-versa.
        ("/usr/lib/foo.py", "/usr/lib", False),
        ("/usr/lib", "/usr/lib/foo.py", False),
        # '*' matches within a single segment only.
        ("/usr/lib/foo.py", "/usr/lib/*.py", True),
        ("/usr/lib/foo.py", "/usr/*/foo.py", True),
        ("/usr/lib/sub/foo.py", "/usr/*/foo.py", False),
        # '?' matches exactly one character.
        ("/usr/lib/foo.py", "/usr/lib/fo?.py", True),
        ("/usr/lib/foo.py", "/usr/lib/f?.py", False),
    ],
)
def test_glob_exact_and_single_segment(path, pattern, expected):
    assert glob_matches_path(path, pattern) is expected


@pytest.mark.parametrize(
    "path,pattern,expected",
    [
        # '**' at the end matches any remaining components...
        ("/a/b/c/d.py", "/a/**", True),
        ("/a/b.py", "/a/**", True),
        # ...including across many levels in the middle.
        ("/a/b/c/d.py", "/a/**/d.py", True),
        # '**' spans zero components.
        ("/a/d.py", "/a/**/d.py", True),
        # '**' must still honour the trailing pattern.
        ("/a/b/c/other.py", "/a/**/d.py", False),
        # A non-'**' segment before the wildcard must match exactly.
        ("/a/b/c.py", "/a/x/**", False),
    ],
)
def test_glob_double_star(path, pattern, expected):
    assert glob_matches_path(path, pattern) is expected


@pytest.mark.parametrize(
    "path,pattern,expected",
    [
        # Same drive (case-insensitive) -> drive prefix is consumed and ignored.
        ("C:/foo/bar.py", "C:/foo/**", True),
        ("c:/foo/bar.py", "C:/foo/bar.py", True),
        # Different drive -> never matches.
        ("D:/foo/bar.py", "C:/foo/**", False),
    ],
)
def test_glob_drive_letters(path, pattern, expected):
    assert glob_matches_path(path, pattern) is expected


def test_glob_normalizes_altsep(monkeypatch):
    # With sep & altsep configured, backslash patterns/paths are normalized to sep.
    monkeypatch.setattr(filtering.os, "sep", "/")
    monkeypatch.setattr(filtering.os, "altsep", "\\")
    assert glob_matches_path("C:\\foo\\bar.py", "C:\\foo\\**") is True
    assert glob_matches_path("/foo/bar.py", "\\foo\\bar.py") is True


def test_glob_strips_leading_separator():
    # A leading separator on only one side must not defeat the match.
    assert glob_matches_path("/usr/lib/foo.py", "usr/lib/foo.py") is True
    assert glob_matches_path("usr/lib/foo.py", "/usr/lib/foo.py") is True


# ---------------------------------------------------------------------------
# FilesFiltering.set_exclude_filters validation
# ---------------------------------------------------------------------------


def test_rules_must_be_a_list():
    ff = FilesFiltering()
    errors = ff.set_exclude_filters({"not": "a list"})
    assert len(errors) == 1
    assert "expected list" in errors[0]


def test_each_rule_must_be_a_dict():
    ff = FilesFiltering()
    errors = ff.set_exclude_filters(["nope"])
    assert len(errors) == 1
    assert "expected dict" in errors[0]


def test_rule_requires_include_key():
    ff = FilesFiltering()
    errors = ff.set_exclude_filters([{"path": "/a/**"}])
    assert len(errors) == 1
    assert "include" in errors[0]


def test_rule_requires_path_or_module():
    ff = FilesFiltering()
    errors = ff.set_exclude_filters([{"include": False}])
    assert len(errors) == 1
    assert "path" in errors[0] and "module" in errors[0]


def test_valid_rules_produce_no_errors():
    ff = FilesFiltering()
    errors = ff.set_exclude_filters(
        [
            {"path": "/a/**/*.py", "include": False},
            {"module": "django.*", "include": False},
        ]
    )
    assert errors == []


def test_invalid_rule_does_not_abort_remaining_rules():
    ff = FilesFiltering()
    errors = ff.set_exclude_filters(
        [
            {"include": False},  # invalid: no path/module
            {"path": "/a/**", "include": False},  # valid
        ]
    )
    assert len(errors) == 1


@pytest.mark.parametrize(
    "module",
    [["vendor"], {"name": "vendor"}, False, 42],
    ids=["list", "dict", "bool", "int"],
)
def test_invalid_module_rule_does_not_abort_remaining_rules(module):
    ff = FilesFiltering()
    errors = ff.set_exclude_filters(
        [
            {"module": module, "include": False},
            {"module": "vendor", "include": False},
        ]
    )
    assert len(errors) == 1
    assert "module" in errors[0] and "string" in errors[0]
    assert ff.is_frame_excluded(fake_frame(f_globals={"__name__": "vendor.child"}))
    assert not ff.is_frame_excluded(fake_frame(f_globals={"__name__": "app"}))


@pytest.mark.parametrize(
    "path",
    [["vendor"], {"path": "vendor"}, False, 42],
    ids=["list", "dict", "bool", "int"],
)
def test_invalid_path_rule_does_not_abort_remaining_rules(tmp_path, path):
    target = tmp_path / "skip.py"
    target.write_text("x = 1\n")

    ff = FilesFiltering()
    errors = ff.set_exclude_filters(
        [
            {"path": path, "include": False},
            {"path": str(target), "include": False},
        ]
    )
    assert len(errors) == 1
    assert "path" in errors[0] and "string" in errors[0]
    assert ff.exclude_by_rule(str(target)) is True


def test_exclude_by_rule_tri_state(tmp_path):
    pkg = tmp_path / "pkg"
    keep = pkg / "keep"
    keep.mkdir(parents=True)
    included = keep / "mod.py"
    excluded = pkg / "skip.py"
    other = tmp_path / "other.py"
    included.write_text("a = 1\n")
    excluded.write_text("b = 2\n")
    other.write_text("c = 3\n")

    ff = FilesFiltering()
    assert ff.exclude_by_rule(str(included)) is None
    assert ff.frame_exclude_by_rule(None) is None

    ff.set_exclude_filters(
        [
            {"path": str(pkg), "include": False},
            {"path": str(keep), "include": True},
            {"module": "textwrap", "include": True},
            {"module": "vendor", "include": False},
        ]
    )

    assert ff.exclude_by_rule(str(included)) is False
    assert ff.exclude_by_rule(str(excluded)) is True
    assert ff.exclude_by_rule(str(other)) is None
    assert (
        ff.frame_exclude_by_rule(
            fake_frame(str(other), f_globals={"__name__": "textwrap"})
        )
        is False
    )
    assert (
        ff.frame_exclude_by_rule(
            fake_frame(str(other), f_globals={"__name__": "vendor.sub"})
        )
        is True
    )
    assert (
        ff.frame_exclude_by_rule(
            fake_frame(str(other), f_globals={"__name__": "fractions"})
        )
        is None
    )


def test_symlink_path_rule_matches_resolved_and_link_paths(tmp_path):
    real_dir = tmp_path / "real_lib"
    real_dir.mkdir()
    real_file = real_dir / "mod.py"
    real_file.write_text("x = 1\n")
    link_dir = tmp_path / "link_lib"
    link_file = tmp_path / "link_mod.py"
    try:
        link_dir.symlink_to(real_dir, target_is_directory=True)
        link_file.symlink_to(real_file)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks unavailable: {exc}")

    ff = FilesFiltering()
    ff.set_exclude_filters([{"path": str(link_file), "include": True}])
    assert ff.exclude_by_rule(str(real_file)) is False
    assert ff.exclude_by_rule(str(link_file)) is False

    ff.set_exclude_filters([{"path": str(link_dir), "include": True}])
    assert ff.exclude_by_rule(str(real_file)) is False
    assert ff.exclude_by_rule(str(link_dir / "mod.py")) is False

    ff.set_exclude_filters([{"path": str(link_dir / "**"), "include": False}])
    assert ff.exclude_by_rule(str(real_file)) is True
    assert ff.exclude_by_rule(str(link_dir / "mod.py")) is True


def test_set_exclude_filters_invalidates_lookup_cache(tmp_path):
    target = tmp_path / "mod.py"
    target.write_text("x = 1\n")

    ff = FilesFiltering()
    ff.set_exclude_filters([{"path": str(target), "include": False}])
    assert ff.exclude_by_rule(str(target)) is True

    ff.set_exclude_filters([{"path": str(target), "include": True}])
    assert ff.exclude_by_rule(str(target)) is False

    ff.set_exclude_filters([])
    assert ff.exclude_by_rule(str(target)) is None


# ---------------------------------------------------------------------------
# FilesFiltering.is_excluded / frame walking (behavioural)
# ---------------------------------------------------------------------------


def test_no_filters_excludes_nothing():
    ff = FilesFiltering()
    assert ff.is_excluded("/anything/at/all.py") is False


def test_glob_path_rule_excludes_matching_files(tmp_path):
    target = tmp_path / "vendor" / "lib.py"
    target.parent.mkdir()
    target.write_text("x = 1\n")

    ff = FilesFiltering()
    ff.set_exclude_filters([{"path": str(tmp_path / "vendor" / "**"), "include": False}])

    assert ff.is_excluded(str(target)) is True
    assert ff.is_excluded(str(tmp_path / "app.py")) is False


def test_directory_rule_gets_recursive_suffix(tmp_path):
    # A bare existing directory should match files nested underneath it.
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    nested = pkg / "sub" / "mod.py"
    nested.parent.mkdir()
    nested.write_text("y = 2\n")

    ff = FilesFiltering()
    ff.set_exclude_filters([{"path": str(pkg), "include": False}])

    assert ff.is_excluded(str(nested)) is True


def test_longer_directory_rule_wins(tmp_path):
    # Exclude everything under pkg, but re-include the deeper pkg/keep subtree.
    pkg = tmp_path / "pkg"
    keep = pkg / "keep"
    keep.mkdir(parents=True)
    excluded = pkg / "skip.py"
    included = keep / "mod.py"
    excluded.write_text("a = 1\n")
    included.write_text("b = 2\n")

    ff = FilesFiltering()
    ff.set_exclude_filters(
        [
            {"path": str(pkg), "include": False},
            {"path": str(keep), "include": True},
        ]
    )

    # The longer (more specific) rule sorts first, so files under keep survive.
    assert ff.is_excluded(str(included)) is False
    assert ff.is_excluded(str(excluded)) is True


def test_is_frame_excluded_reads_co_filename(tmp_path):
    target = tmp_path / "vendor" / "lib.py"
    target.parent.mkdir()
    target.write_text("x = 1\n")

    ff = FilesFiltering()
    ff.set_exclude_filters([{"path": str(tmp_path / "vendor" / "**"), "include": False}])

    assert ff.is_frame_excluded(_frame(str(target))) is True
    assert ff.is_frame_excluded(_frame(str(tmp_path / "app.py"))) is False
    assert ff.is_frame_excluded(None) is False


@pytest.mark.parametrize(
    "pattern, module, excluded",
    [
        ("vendor", "vendor", True),
        ("vendor", "vendor.child", True),
        ("vendor", "vendor_extra", False),
        ("vendor", "Vendor", False),
        ("vendor.*", "vendor.child.deep", True),
        ("vendor.*", "vendor", False),
        ("vendor.?", "vendor.a", True),
        ("vendor", None, False),
        ("vendor", 123, False),
    ],
)
def test_module_rules_match_frame_globals(pattern, module, excluded):
    ff = FilesFiltering()
    assert ff.set_exclude_filters([{"module": pattern, "include": False}]) == []
    frame = fake_frame(f_globals={"__name__": module})
    assert ff.is_frame_excluded(frame) is excluded
    assert not ff.is_excluded(frame.f_code.co_filename)


def test_module_rules_use_specificity_and_frame_walking():
    ff = FilesFiltering()
    ff.set_exclude_filters(
        [
            {"module": "vendor", "include": False},
            {"module": "vendor.keep", "include": True},
        ]
    )
    included = fake_frame(f_globals={"__name__": "vendor.keep.child"})
    excluded = fake_frame(
        f_globals={"__name__": "vendor.skip"}, f_back=included
    )
    assert not ff.is_frame_excluded(included)
    assert ff.is_frame_excluded(excluded)
    assert ff.find_first_non_excluded_frame(excluded) is included


@pytest.mark.parametrize("include", [False, True])
def test_path_rule_precedes_module_rule(tmp_path, include):
    filename = str(tmp_path / "module.py")
    ff = FilesFiltering()
    ff.set_exclude_filters(
        [
            {"module": "vendor", "include": not include},
            {"path": filename, "include": include},
        ]
    )
    frame = fake_frame(filename, f_globals={"__name__": "vendor"})
    assert ff.is_frame_excluded(frame) is not include


def test_find_first_non_excluded_frame_walks_up(tmp_path):
    vendor = tmp_path / "vendor" / "lib.py"
    vendor.parent.mkdir()
    vendor.write_text("x = 1\n")
    app = tmp_path / "app.py"
    app.write_text("y = 2\n")

    ff = FilesFiltering()
    ff.set_exclude_filters([{"path": str(tmp_path / "vendor" / "**"), "include": False}])

    # Stack (innermost first): vendor -> vendor -> app.
    app_frame = _frame(str(app))
    stack = _frame(str(vendor), back=_frame(str(vendor), back=app_frame))

    assert ff.find_first_non_excluded_frame(stack) is app_frame


def test_find_first_non_excluded_frame_all_excluded(tmp_path):
    vendor = tmp_path / "vendor" / "lib.py"
    vendor.parent.mkdir()
    vendor.write_text("x = 1\n")

    ff = FilesFiltering()
    ff.set_exclude_filters([{"path": str(tmp_path / "vendor" / "**"), "include": False}])

    stack = _frame(str(vendor), back=_frame(str(vendor)))
    assert ff.find_first_non_excluded_frame(stack) is None
