# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Packaging tests.

Regression coverage for parity with upstream debugpy#1960 ("include py.typed in
the distributed package"). PEP 561 requires a marker file named py.typed inside
the package, declared as package data so it ships in the wheel; without it, type
checkers ignore debugpy's inline type annotations.

Native attach helpers must also retain their architecture and bytes through
source-distribution and wheel builds.
"""

from email.parser import BytesParser
from importlib.metadata import version
from importlib.machinery import EXTENSION_SUFFIXES
import importlib.util
import json
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import sysconfig
import tarfile
import zipfile

import pytest
from packaging.specifiers import SpecifierSet
from packaging.tags import sys_tags
from packaging.utils import parse_wheel_filename

import debugpy
from debugpy import _version

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_py_typed_marker_exists():
    marker = _REPO_ROOT / "src" / "debugpy" / "py.typed"
    assert marker.is_file(), f"PEP 561 marker missing: {marker}"


def test_py_typed_declared_in_package_data():
    setup_py = (_REPO_ROOT / "setup.py").read_text(encoding="utf-8")
    assert "py.typed" in setup_py, (
        "py.typed must be declared in setup.py package_data so it ships in the wheel"
    )


@pytest.mark.parametrize("optimize", [False, True])
def test_import_rejects_unsupported_python(optimize):
    package_root = str(pathlib.Path(debugpy.__file__).resolve().parents[1])
    command = [sys.executable, "-I", "-S", "-B"]
    if optimize:
        command.append("-O")
    command.extend(
        [
            "-c",
            f"import sys; sys.path.insert(0, {package_root!r}); "
            "sys.version_info = (3, 9); import debugpy",
        ]
    )
    result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    assert result.returncode != 0
    assert "debugpy requires Python 3.10 or later" in result.stderr


def _check_lazy_import(package_root, expected_version):
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            "-c",
            """\
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
import debugpy

loaded = {"debugpy.common.log", "debugpy.adapter", "debugpy.server"} & sys.modules.keys()
assert not loaded, loaded
assert Path(debugpy.__file__).resolve() == root / "debugpy" / "__init__.py"
assert debugpy.__version__ == sys.argv[2], debugpy.__version__

from debugpy.common.inspection import VariableFormat, VariableRegistration

assert debugpy.VariableFormat is VariableFormat
assert debugpy.VariableRegistration is VariableRegistration
""",
            str(package_root),
            expected_version,
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_plain_import_is_lazy():
    package_root = pathlib.Path(debugpy.__file__).resolve().parents[1]
    _check_lazy_import(package_root, _version.get_versions()["version"])


_INJECTION = _REPO_ROOT / "src" / "debugpy" / "server" / "injection"
_WHEEL_INJECTION = "debugpy/server/injection/"
_NATIVE_BINARIES = (
    "attach_linux_amd64.so",
    "attach_linux_aarch64.so",
    "attach_linux_arm.so",
    "attach_linux_x86.so",
    "attach_x86_64.dylib",
    "attach_arm64.dylib",
    "attach_amd64.dll",
    "attach_x86.dll",
    "attach_arm64.dll",
)


def _check_wheel_injection(archive, platform_tag):
    if platform_tag.startswith("macosx_"):
        arch = platform_tag.split("_", 3)[-1]
        expected = {
            "arm64": ("attach_arm64.dylib",),
            "x86_64": ("attach_x86_64.dylib",),
            "universal2": ("attach_arm64.dylib", "attach_x86_64.dylib"),
        }.get(arch, ())
    else:
        expected = {
            "any": _NATIVE_BINARIES,
            "linux_x86_64": ("attach_linux_amd64.so",),
            "linux_aarch64": ("attach_linux_aarch64.so",),
            "linux_armv7l": ("attach_linux_arm.so",),
            "linux_i686": ("attach_linux_x86.so",),
            "win32": ("attach_x86.dll",),
            "win_amd64": ("attach_amd64.dll", "attach_x86.dll"),
            "win_arm64": ("attach_arm64.dll", "attach_x86.dll"),
        }.get(platform_tag, ())

    binary_prefix = _WHEEL_INJECTION + "binaries/"
    actual = {
        name.removeprefix(binary_prefix)
        for name in archive.namelist()
        if name.startswith(binary_prefix) and not name.endswith("/")
    }
    assert actual == set(expected)
    paths = [f"binaries/{name}" for name in expected] + ["helpers/lldb_prepare.py"]
    for path in paths:
        assert archive.read(_WHEEL_INJECTION + path) == (_INJECTION / path).read_bytes()
    return paths


@pytest.mark.parametrize(
    "filename, elf_class, machine",
    [
        ("attach_linux_amd64.so", 2, 62),
        ("attach_linux_aarch64.so", 2, 183),
        ("attach_linux_arm.so", 1, 40),
        ("attach_linux_x86.so", 1, 3),
    ],
)
def test_linux_binaries_match_architecture(filename, elf_class, machine):
    data = (_INJECTION / "binaries" / filename).read_bytes()
    assert data[:6] == b"\x7fELF" + bytes((elf_class, 1))
    assert struct.unpack_from("<HH", data, 16) == (3, machine)


def test_native_binaries_survive_sdist_wheel_roundtrip(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    for filename in (
        "setup.py",
        "setup.cfg",
        "pyproject.toml",
        "versioneer.py",
        "MANIFEST.in",
        "DESCRIPTION.md",
        "LICENSE",
    ):
        shutil.copy2(_REPO_ROOT / filename, project / filename)
    shutil.copytree(
        _REPO_ROOT / "src",
        project / "src",
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            "_interrupt*.pyd",
            "_interrupt*.so",
            "_live_code*.pyd",
            "_live_code*.so",
        ),
    )
    dist = tmp_path / "dist"
    dist.mkdir()

    def build(kind, source):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                f"from setuptools.build_meta import build_{kind}; "
                f"build_{kind}({str(dist)!r})",
            ],
            cwd=source,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    def check_metadata(data):
        metadata = BytesParser().parsebytes(data)
        requires_python = metadata["Requires-Python"]
        assert isinstance(requires_python, str)
        supported = SpecifierSet(requires_python)
        assert "3.9" not in supported
        assert "3.10" in supported
        assert "3.15" in supported
        classifiers = metadata.get_all("Classifier", [])
        assert "Programming Language :: Python :: 3.9" not in classifiers
        assert "Programming Language :: Python :: 3.10" in classifiers
        return metadata

    expected = {
        f"binaries/{name}": (_INJECTION / "binaries" / name).read_bytes()
        for name in _NATIVE_BINARIES
    }
    expected["helpers/lldb_prepare.py"] = (
        _INJECTION / "helpers" / "lldb_prepare.py"
    ).read_bytes()
    tracing = _REPO_ROOT / "src" / "debugpy" / "server" / "tracing"
    native_modules = ["_interrupt"] if sys.implementation.name == "cpython" else []
    if (
        native_modules
        and sysconfig.get_config_var("Py_GIL_DISABLED")
        and sys.version_info[:2] in {(3, 14), (3, 15)}
        and sys.platform in {"win32", "linux", "darwin"}
    ):
        native_modules.append("_live_code")

    build("sdist", project)
    sdist = next(dist.glob("*.tar.gz"))
    with tarfile.open(sdist) as archive:
        prefix = sdist.name[: -len(".tar.gz")]
        packaged_metadata = archive.extractfile(f"{prefix}/PKG-INFO")
        assert packaged_metadata is not None
        with packaged_metadata:
            check_metadata(packaged_metadata.read())
        for name, data in expected.items():
            member = f"{prefix}/src/debugpy/server/injection/{name}"
            assert member in archive.getnames()
            packaged = archive.extractfile(member)
            assert packaged is not None, member
            with packaged:
                assert packaged.read() == data, member
        for filename in (
            "_interrupt.c",
            "_interrupt.pyi",
            "_live_code.c",
            "_live_code.pyi",
        ):
            member = f"{prefix}/src/debugpy/server/tracing/{filename}"
            packaged = archive.extractfile(member)
            assert packaged is not None, member
            with packaged:
                assert packaged.read() == (tracing / filename).read_bytes()

    unpacked = tmp_path / "unpacked"
    shutil.unpack_archive(sdist, unpacked)
    build("wheel", unpacked / prefix)
    wheel_path = next(dist.glob("*.whl"))
    _, _, _, tags = parse_wheel_filename(wheel_path.name)
    platforms = {tag.platform for tag in tags}
    assert len(platforms) == 1, platforms
    with zipfile.ZipFile(wheel_path) as archive:
        metadata_name = next(
            name for name in archive.namelist() if name.endswith(".dist-info/METADATA")
        )
        metadata = check_metadata(archive.read(metadata_name))
        wheel_version = metadata["Version"]
        assert isinstance(wheel_version, str) and wheel_version
        assert b"# END VERSION_JSON" in archive.read("debugpy/_version.py")
        _check_wheel_injection(archive, platforms.pop())
        for name in ("_interrupt", "_live_code"):
            stub = f"{name}.pyi"
            assert (
                archive.read(f"debugpy/server/tracing/{stub}")
                == (tracing / stub).read_bytes()
            )
            native = [
                member
                for member in archive.namelist()
                if member.startswith(f"debugpy/server/tracing/{name}.")
                and any(member.endswith(suffix) for suffix in EXTENSION_SUFFIXES)
            ]
            assert len(native) == int(name in native_modules), native
        wheel = tmp_path / "wheel"
        archive.extractall(wheel)

    _check_lazy_import(wheel, wheel_version)
    if native_modules:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                """
import importlib
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
gil_enabled = getattr(sys, "_is_gil_enabled", lambda: True)
initial_gil = gil_enabled()
for name, member in (("_interrupt", "queue"), ("_live_code", "snapshot_codes")):
    if name in sys.argv[2:]:
        module = importlib.import_module(f"debugpy.server.tracing.{name}")
        assert Path(module.__file__).is_relative_to(sys.argv[1])
        assert callable(getattr(module, member))
        if name == "_live_code" and sys.version_info[:3] >= (3, 14, 8):
            current_code = sys._getframe().f_code
            assert any(code is current_code for code in module.snapshot_codes())
assert gil_enabled() == initial_gil
""",
                str(wheel),
                *native_modules,
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif("DEBUGPY_CI_WHEEL" not in os.environ, reason="Requires a CI wheel")
def test_installed_ci_wheel():
    wheel = pathlib.Path(os.environ["DEBUGPY_CI_WHEEL"])
    expected_tag = os.environ["DEBUGPY_CI_WHEEL_TAG"]
    name, wheel_version, _, tags = parse_wheel_filename(wheel.name)
    assert name == "debugpy"
    assert {str(tag) for tag in tags} == {expected_tag}
    assert tags.intersection(sys_tags()), (
        f"{expected_tag} doesn't match {sys.executable}"
    )
    assert version("debugpy") == str(wheel_version)

    assert sys.prefix != sys.base_prefix, "Use a clean virtual environment"
    package = pathlib.Path(debugpy.__file__).resolve().parent
    assert package.parent == pathlib.Path(sysconfig.get_path("platlib")).resolve()
    from debugpy.server.tracing import _interrupt

    extension = (
        f"debugpy/server/tracing/_interrupt{sysconfig.get_config_var('EXT_SUFFIX')}"
    )
    installed_extension = pathlib.Path(_interrupt.__file__).resolve()
    assert installed_extension == package.parent / extension
    assert callable(_interrupt.queue)

    tag = next(iter(tags))
    with zipfile.ZipFile(wheel) as archive:
        (metadata_path,) = [
            member
            for member in archive.namelist()
            if member.endswith(".dist-info/WHEEL")
        ]
        metadata = BytesParser().parsebytes(archive.read(metadata_path))
        assert metadata["Root-Is-Purelib"] == "false"
        assert metadata.get_all("Tag") == [expected_tag]
        native_extensions = {
            path
            for path in archive.namelist()
            if path.startswith("debugpy/server/tracing/_interrupt.")
            and path.endswith((".pyd", ".so"))
        }
        assert native_extensions == {extension}
        assert installed_extension.read_bytes() == archive.read(extension)
        helpers = _check_wheel_injection(archive, tag.platform)
        for path in helpers:
            member = _WHEEL_INJECTION + path
            assert (package.parent / member).read_bytes() == archive.read(member)
        assert archive.read("debugpy/py.typed") == (package / "py.typed").read_bytes()

    if tag.platform in ("win_amd64", "win_arm64"):
        from debugpy.server.injection.windows import _get_attach_dll

        assert (
            pathlib.Path(_get_attach_dll(False)).resolve()
            == package / "server" / "injection" / "binaries" / "attach_x86.dll"
        )

    # listen() starts the installed adapter and connects to it before returning.
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-Xfrozen_modules=off",
            "-c",
            "import debugpy; host, port = debugpy.listen(('127.0.0.1', 0)); "
            "assert host == '127.0.0.1' and port > 0",
        ],
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_linux_build_has_hardening_flags():
    # Parity with upstream debugpy#1856/#1889/#1947 (binskim/gcc hardening).
    script = (_INJECTION / "posix" / "build_linux.sh").read_text(encoding="utf-8")
    for flag in ("-D_FORTIFY_SOURCE=2", "-fstack-protector-strong"):
        assert flag in script, f"missing {flag} in build_linux.sh"


def _load_module_from_path(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_versioneer_source_keywords_and_gitattributes():
    gitattributes = (_REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
    active_lines = [
        line.strip()
        for line in gitattributes.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert "src/debugpy/_version.py export-subst" in active_lines

    source_version = _load_module_from_path(
        "_debugpy_source_version", _REPO_ROOT / "src" / "debugpy" / "_version.py"
    )
    assert source_version.get_keywords() == {
        "refnames": "$Format:%d$",
        "full": "$Format:%H$",
        "date": "$Format:%ci$",
    }


@pytest.mark.skipif(shutil.which("git") is None, reason="Requires git")
def test_versioneer_computes_git_and_archive_versions(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src" / "debugpy").mkdir(parents=True)
    for rel in (
        ".gitattributes",
        "setup.cfg",
        "versioneer.py",
        "src/debugpy/_version.py",
    ):
        shutil.copy2(_REPO_ROOT / rel, repo / rel)

    git_env = os.environ.copy()
    git_env.pop("GIT_DIR", None)
    git_env.pop("GIT_WORK_TREE", None)
    git_env.update(
        {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
    )

    def run_git(*args, **kwargs):
        return subprocess.run(
            [
                "git",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "tag.gpgSign=false",
                *args,
            ],
            cwd=repo,
            env=git_env,
            check=True,
            capture_output=True,
            **kwargs,
        )

    def run_versioneer():
        out = subprocess.run(
            [
                sys.executable,
                "-c",
                "import json, versioneer; print(json.dumps(versioneer.get_versions()))",
            ],
            cwd=repo,
            env=git_env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        return json.loads(out)

    run_git("init")
    run_git("config", "core.abbrev", "7")
    run_git("add", ".")
    run_git("commit", "-m", "Initial commit")
    head_sha = run_git("rev-parse", "HEAD", text=True).stdout.strip()

    repo_version = _load_module_from_path(
        "_debugpy_repo_version", repo / "src" / "debugpy" / "_version.py"
    )
    for untagged in (repo_version.get_versions(), run_versioneer()):
        assert untagged["error"] is None, untagged
        assert untagged["dirty"] is False, untagged
        assert untagged["full-revisionid"] == head_sha
        assert untagged["version"] == f"0+untagged.1.g{head_sha[:7]}"

    run_git("tag", "v2.0.0a1")
    for tagged in (repo_version.get_versions(), run_versioneer()):
        assert tagged["error"] is None, tagged
        assert tagged["dirty"] is False, tagged
        assert tagged["full-revisionid"] == head_sha
        assert tagged["version"] == "2.0.0a1"

    archive_tar = tmp_path / "export.tar"
    run_git("archive", "--format=tar", f"--output={archive_tar}", "HEAD")
    exported = tmp_path / "exported"
    with tarfile.open(archive_tar) as tf:
        tf.extractall(exported)

    exported_version = _load_module_from_path(
        "_debugpy_exported_version", exported / "src" / "debugpy" / "_version.py"
    )
    archived = exported_version.get_versions()
    assert archived["error"] is None, archived
    assert archived["dirty"] is False, archived
    assert archived["full-revisionid"] == head_sha
    assert archived["version"] == "2.0.0a1"

    (repo / "README.txt").write_text("next\n", encoding="utf-8")
    run_git("add", "README.txt")
    run_git("commit", "-m", "Post-tag commit")
    next_sha = run_git("rev-parse", "HEAD", text=True).stdout.strip()
    for post_tag in (repo_version.get_versions(), run_versioneer()):
        assert post_tag["error"] is None, post_tag
        assert post_tag["dirty"] is False, post_tag
        assert post_tag["full-revisionid"] == next_sha
        assert post_tag["version"] == f"2.0.0a1+1.g{next_sha[:7]}"


def test_mac_build_has_hardening_flags():
    script = (_INJECTION / "posix" / "build_mac.sh").read_text(encoding="utf-8")
    assert "-D_FORTIFY_SOURCE=2" in script, (
        "missing -D_FORTIFY_SOURCE=2 in build_mac.sh"
    )


def test_windows_build_has_control_flow_guard():
    # Parity with upstream debugpy#1856: Control Flow Guard + ASLR for binskim.
    script = (_INJECTION / "windows" / "build_dlls.bat").read_text(encoding="utf-8")
    assert "/guard:cf" in script, "missing /guard:cf in build_dlls.bat"
    assert "/DYNAMICBASE" in script, "missing /DYNAMICBASE in build_dlls.bat"
