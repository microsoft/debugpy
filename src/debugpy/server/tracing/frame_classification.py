# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Single owner for frame/file classification used by the tracing engines.

Historically, "is this frame stdlib / internal / a third-party library?" was
implemented independently in ``tracing/__init__.py``, ``exception_handler.py``
and ``settrace_engine.py``. The copies drifted (a Windows path-case bug had to
be fixed in several of them), so all of that logic now lives here.

Two complementary APIs are provided:

* Frame predicates (``is_*_frame``) use a shared, cached real-path classification.
* The stdlib and site-packages filename predicates operate on ``co_filename``
  strings using cheap checks on the tracing hot path, where ``Path.resolve()``
  per event would be far too expensive. The internal-source filename predicate
  resolves the path, just like its frame counterpart.
"""

from __future__ import annotations

import os
import sys
import sysconfig
from functools import lru_cache
from pathlib import Path
from types import CodeType, FrameType
from typing import NamedTuple


_IS_PY314_PLUS: bool = sys.version_info >= (3, 14)


# Both ``stdlib`` and ``platstdlib`` are included because platform-specific
# modules can live under a different prefix than the pure-Python ones.
_STDLIB_PATHS: tuple[str, ...] = tuple(
    p
    for p in (
        sysconfig.get_path("stdlib"),
        sysconfig.get_path("platstdlib"),
    )
    if p
)
STDLIB_ROOTS: tuple[Path, ...] = tuple(Path(p).resolve() for p in _STDLIB_PATHS)

# Pre-computed, ``normcase``-d stdlib directory prefixes for the hot path (no
# ``Path.resolve()`` needed). Keep configured spellings as well as resolved
# roots: interpreters such as uv use aliases in ``co_filename``. A trailing
# separator keeps similarly named sibling directories outside stdlib.
STDLIB_ROOT_STRS: tuple[str, ...] = tuple(
    dict.fromkeys(
        os.path.normcase(str(root)).rstrip("/\\") + os.sep
        for root in (*_STDLIB_PATHS, *STDLIB_ROOTS)
    )
)

# The debugpy package directory itself (.../debugpy). Anything underneath it is
# treated as debugpy-internal code. We compare against the resolved path rather
# than matching the "debugpy" path segment, because workspaces can legitimately
# have directories like "debugpy-2".
#
# This must be the package directory, NOT its parent (parents[3]): on a normal
# (non-editable) install the parent is site-packages, and treating everything
# under site-packages as debugpy-internal would misclassify third-party
# packages (Django, Flask, ...) -- causing, e.g., exceptions raised in Django
# template code to be silently skipped instead of breaking the debugger.
_DEBUGPY_RAW_ROOT: Path = Path(__file__).parents[2]
DEBUGPY_ROOT: Path = _DEBUGPY_RAW_ROOT.resolve()
_DEBUGPY_DIRECTORY = os.path.normcase(str(DEBUGPY_ROOT)).rstrip("/\\") + os.sep
_DEBUGPY_EXACT_PREFIXES: tuple[str, ...] = tuple(
    dict.fromkeys(
        str(root).rstrip("/\\") + os.sep for root in (_DEBUGPY_RAW_ROOT, DEBUGPY_ROOT)
    )
)
DEBUGPY_ROOT_STRS: tuple[str, ...] = tuple(
    dict.fromkeys(
        os.path.normcase(str(root)).rstrip("/\\") + os.sep
        for root in (_DEBUGPY_RAW_ROOT, DEBUGPY_ROOT)
    )
)
_STDLIB_DIRECTORIES = tuple(
    os.path.normcase(str(root)).rstrip("/\\") + os.sep for root in STDLIB_ROOTS
)


class _FileClassification(NamedTuple):
    internal: bool
    stdlib: bool
    site_packages: bool


def _is_internal_origin(filename: str) -> bool:
    """A ``<...>`` co_filename that denotes internal/frozen code (not user code).

    ``<string>`` (``python -c``) and ``<stdin>`` are user code, so they are not
    considered internal.
    """
    if filename.startswith("<") and filename.endswith(">"):
        if filename in ("<string>", "<stdin>"):
            return False
        from debugpy import server

        maps = getattr(server.adapter(), "_source_maps", None)
        if maps is not None and maps.has_runtime_source(filename):
            return False
        from debugpy.server import source_code

        if not filename.startswith("<frozen "):
            sources = getattr(server.adapter(), "_sources", None)
            if (
                source_code.memory_lines(filename) is not None
                or source_code.is_repl_filename(filename)
                or (sources is not None and sources.contains(filename))
            ):
                return False
        return True
    return False


@lru_cache(maxsize=4096)
def _classify_path(filename: str) -> _FileClassification | None:
    try:
        path = Path(filename).resolve()
    except (OSError, RuntimeError):
        return None
    normalized = os.path.normcase(str(path))
    directory = normalized.rstrip("/\\") + os.sep
    parts = {p.lower() for p in path.parts}
    return _FileClassification(
        directory.startswith(_DEBUGPY_DIRECTORY),
        directory.startswith(_STDLIB_DIRECTORIES),
        "site-packages" in parts or "dist-packages" in parts,
    )


def _classify_file(filename: str) -> _FileClassification | None:
    # Relative code filenames follow the debuggee's working directory. Do not
    # normalize away '..' before resolving, as it can follow a symlink.
    if not os.path.isabs(filename):
        try:
            filename = os.path.join(os.getcwd(), filename)
        except OSError:
            return None
    return _classify_path(filename)


def invalidate_file_classifications() -> None:
    _classify_path.cache_clear()


def _path_under_roots(
    filename: str, roots: tuple[str, ...], normcase=os.path.normcase
) -> bool:
    """``normcase``-correct prefix check of *filename* against *roots*.

    *roots* must already be ``normcase``-d. *normcase* is injectable so that the
    Windows path-case behaviour can be exercised from any host OS in tests.
    """
    return normcase(filename).startswith(roots)


def is_stdlib_filename(filename: str) -> bool:
    """Fast, ``normcase``-correct stdlib check for the hot path.

    Frozen/internal origins count as stdlib. ``site-packages`` /
    ``dist-packages`` files are third-party and are explicitly excluded even
    though they usually live underneath a stdlib root.
    """
    if _is_internal_origin(filename):
        return True
    if "site-packages" in filename or "dist-packages" in filename:
        return False
    if not STDLIB_ROOT_STRS:
        return False
    return _path_under_roots(filename, STDLIB_ROOT_STRS)


def is_site_packages_filename(filename: str) -> bool:
    """Whether *filename* lives in a site-packages / dist-packages directory."""
    return "site-packages" in filename or "dist-packages" in filename


def is_debugpy_filename(filename: str) -> bool:
    """Fast, ``Path.resolve()``-free check for ``co_filename`` under debugpy."""
    if filename.startswith(_DEBUGPY_EXACT_PREFIXES):
        return True
    if os.name == "nt":
        for root in DEBUGPY_ROOT_STRS:
            n = len(root)
            if (
                len(filename) >= n
                and filename[n - 1] in ("\\", "/")
                and os.path.normcase(filename[:n]) == root
            ):
                return True
    return False


def is_internal_python_frame(frame: FrameType) -> bool:
    """Whether *frame* is debugpy-internal or frozen/internal Python code."""
    return is_internal_python_filename(frame.f_code.co_filename)


def is_internal_python_filename(
    filename: str, *, unresolved_is_internal: bool = True
) -> bool:
    """Resolved internal-source check shared by frame tracing and diagnostics."""
    if filename.startswith("<") and filename.endswith(">"):
        return _is_internal_origin(filename)
    classification = _classify_file(filename)
    if classification is None:
        return unresolved_is_internal
    return classification.internal


def is_annotate_code(code: CodeType) -> bool:
    """Whether *code* is a PEP 649 compiler-generated ``__annotate__`` function."""
    return _IS_PY314_PLUS and code.co_name == "__annotate__"


def is_stdlib_code(code: CodeType) -> bool:
    """Fast ``CodeType`` stdlib check (including Python 3.14+ ``__annotate__``)."""
    return is_annotate_code(code) or is_stdlib_filename(code.co_filename)


def is_internal_exception_filename(filename: str) -> bool:
    """Whether an exception originated in debugger or standard-library code."""
    if filename.startswith("<") and filename.endswith(">"):
        return _is_internal_origin(filename)
    classification = _classify_file(filename)
    return classification is not None and (
        classification.internal or (classification.stdlib and not classification.site_packages)
    )


def is_internal_exception_code(code: CodeType) -> bool:
    """Whether an exception originated in debugger, stdlib, or ``__annotate__``."""
    return is_annotate_code(code) or is_internal_exception_filename(code.co_filename)


def is_stdlib_frame(frame: FrameType) -> bool:
    """Whether *frame* belongs to the Python standard library.

    Frozen/internal origins and Python 3.14+ ``__annotate__`` functions are
    treated as stdlib. Note that, like the frame predicate it replaces, this
    returns ``True`` for files that live under a stdlib root even if they are
    in ``site-packages`` — callers that need to distinguish third-party code
    use :func:`is_site_packages_frame`.
    """
    code = frame.f_code
    if is_annotate_code(code):
        return True
    filename = code.co_filename
    if filename.startswith("<") and filename.endswith(">"):
        return _is_internal_origin(filename)
    classification = _classify_file(filename)
    return classification is not None and classification.stdlib


def is_site_packages_frame(frame: FrameType) -> bool:
    """Whether *frame* is from a site-packages / dist-packages directory."""
    filename = frame.f_code.co_filename
    if filename.startswith("<") and filename.endswith(">"):
        return False
    classification = _classify_file(filename)
    return classification is not None and classification.site_packages


def is_library_frame(frame: FrameType) -> bool:
    """Whether *frame* is library code (stdlib or site-packages)."""
    return is_stdlib_frame(frame) or is_site_packages_frame(frame)
