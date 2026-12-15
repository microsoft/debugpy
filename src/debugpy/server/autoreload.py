# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Session-owned observation and conservative, non-executing code reload."""

from __future__ import annotations

import ast
import copy
from dataclasses import dataclass
from importlib.machinery import ModuleSpec
import inspect
import math
import os
from pathlib import Path
import sys
import threading
import time
from types import CodeType, FunctionType, ModuleType
from typing import Callable, Mapping

from debugpy.common import log
from debugpy.common._real_threading import RealCondition, RealThread
from debugpy.server import source_code
from debugpy.server.filtering import glob_matches_path
from debugpy.server.tracing.frame_classification import DEBUGPY_ROOT, STDLIB_ROOTS

DEFAULT_INCLUDE = ("**/*.py", "**/*.pyw")
DEFAULT_EXCLUDE = (
    "**/.git/**",
    "**/__pycache__/**",
    "**/node_modules/**",
    "**/.metadata/**",
    "**/site-packages/**",
)
_HOOKS = {"__xreload_old_new__", "__xreload_after_reload_update__"}
_CALL_KIND = inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR
_Function = (ast.FunctionDef, ast.AsyncFunctionDef)


class ReloadError(ValueError):
    """A source change cannot safely update the current runtime bindings."""


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    roots: tuple[Path, ...] = ()
    interval: float = 1.0
    include: tuple[str, ...] = DEFAULT_INCLUDE
    exclude: tuple[str, ...] = DEFAULT_EXCLUDE
    default_roots: bool = True

    def excludes(self, path: str) -> bool:
        return any(glob_matches_path(path, pattern) for pattern in self.exclude)

    def accepts(self, path: Path) -> bool:
        filename = str(path)
        return (
            any(path.is_relative_to(root) for root in self.roots)
            and not path.is_relative_to(DEBUGPY_ROOT)
            and not self.excludes(filename)
            and any(glob_matches_path(filename, pattern) for pattern in self.include)
        )


def parse_settings(arguments: Mapping) -> Settings:
    config = arguments.get("autoReload", {})
    if not isinstance(config, dict):
        raise ValueError("autoReload must be an object")
    enabled = config.get("enable", False)
    if type(enabled) is not bool:
        raise ValueError("autoReload.enable must be a boolean")
    interval = config.get("pollingInterval", 1)
    try:
        valid_interval = (
            type(interval) in (int, float) and math.isfinite(interval) and interval > 0
        )
    except OverflowError:
        valid_interval = False
    if not valid_interval:
        raise ValueError("autoReload.pollingInterval must be finite positive seconds")

    def patterns(name, default):
        value = config.get(name, default)
        if not isinstance(value, (list, tuple)) or any(
            not isinstance(pattern, str) or not pattern for pattern in value
        ):
            raise ValueError(f"autoReload.{name} must be an array of nonempty strings")
        return tuple(value)

    include = patterns("include", DEFAULT_INCLUDE)
    exclude = patterns("exclude", DEFAULT_EXCLUDE)
    directories = config.get("watchDirectories", [])
    if isinstance(directories, str):
        directories = [directories]
    if not isinstance(directories, (list, tuple)) or any(
        not isinstance(directory, str) or not directory for directory in directories
    ):
        raise ValueError(
            "autoReload.watchDirectories must be a directory or an array of directories"
        )
    default_roots = not directories
    if not enabled:
        return Settings(False, (), interval, include, exclude, default_roots)

    protected = (DEBUGPY_ROOT, *STDLIB_ROOTS, Path(sys.prefix), Path(sys.base_prefix))
    if default_roots:
        directories = [os.getcwd()]
        for program in (arguments.get("program"), sys.argv[0] if sys.argv else None):
            if (
                isinstance(program, str)
                and program
                and not program.startswith(("-", "<"))
            ):
                try:
                    path = Path(program).resolve()
                except (OSError, RuntimeError) as error:
                    raise ValueError(
                        f"autoReload cannot resolve program: {program}"
                    ) from error
                directories.append(str(path if path.is_dir() else path.parent))

    roots = []
    for directory in directories:
        try:
            path = Path(directory).resolve()
        except (OSError, RuntimeError) as error:
            raise ValueError(
                f"autoReload cannot resolve watch directory: {directory}"
            ) from error
        if not path.is_dir():
            raise ValueError(f"autoReload watch directory does not exist: {directory}")
        if default_roots and (
            path == Path(path.anchor)
            or any(path.is_relative_to(root.resolve()) for root in protected)
        ):
            log.warning("autoReload omitted unsafe default watch root: {0}", path)
            continue
        if path not in roots:
            roots.append(path)
    roots = [
        path
        for path in roots
        if not any(path != other and path.is_relative_to(other) for other in roots)
    ]
    if not roots:
        raise ValueError("autoReload has no safe watch roots; set watchDirectories")
    return Settings(
        True, tuple(roots), float(interval), include, exclude, default_roots
    )


class CodeUpdate:
    def __init__(self, function: FunctionType, before: CodeType, after: CodeType):
        self.function = function
        self.before = before
        self.after = after


@dataclass(frozen=True)
class Change:
    filename: str
    code: CodeType
    updates: tuple[CodeUpdate, ...]
    filenames: frozenset[str]

    def apply(self) -> None:
        # Validate the whole file before changing any binding. The caller owns
        # serialization with breakpoint/tracing state, not application migration.
        for update in self.updates:
            if update.function.__code__ is not update.before:
                raise ReloadError("a function changed during reload preparation")
        applied: list[CodeUpdate] = []
        try:
            for update in self.updates:
                update.function.__code__ = update.after
                applied.append(update)
        except BaseException:
            for update in reversed(applied):
                update.function.__code__ = update.before
            raise


def _layout(statements, prefix=(), classes=(), definitions=None):
    if definitions is None:
        definitions = {}
    layout = []
    names = set()
    for node in statements:
        if isinstance(node, (*_Function, ast.ClassDef)):
            if node.name in names:
                raise ReloadError(
                    f"duplicate definition: {'.'.join((*prefix, node.name))}"
                )
            names.add(node.name)
            header = copy.copy(node)
            header.body = []
            if isinstance(node, _Function):
                definitions[(*prefix, node.name)] = node, classes
                layout.append(ast.dump(header, include_attributes=False))
            else:
                body, _ = _layout(
                    node.body, (*prefix, node.name), (*classes, node), definitions
                )
                layout.append((ast.dump(header, include_attributes=False), body))
        else:
            layout.append(ast.dump(node, include_attributes=False))
    return layout, definitions


def _compiled_definition(code, node):
    first_line = min([node.lineno] + [item.lineno for item in node.decorator_list])
    matches = [
        const
        for const in code.co_consts
        if isinstance(const, CodeType)
        and const.co_name == node.name
        and const.co_firstlineno == first_line
    ]
    if len(matches) != 1:
        raise ReloadError(f"cannot locate compiled definition {node.name!r}")
    return matches[0]


def _mangle(name, class_name):
    if class_name and name.startswith("__") and not name.endswith("__"):
        stripped = class_name.lstrip("_")
        if stripped:
            return f"_{stripped}{name}"
    return name


def _with_filename(code, filename):
    return code.replace(
        co_filename=filename,
        co_consts=tuple(
            _with_filename(const, filename) if isinstance(const, CodeType) else const
            for const in code.co_consts
        ),
    )


def _plain_constants(value):
    kind = type(value)
    if kind is CodeType:
        return all(_plain_constants(const) for const in value.co_consts)
    if kind in (tuple, frozenset):
        return all(_plain_constants(const) for const in value)
    return kind in (str, bytes, int, float, complex, bool, type(None), type(Ellipsis))


def prepare_change(filename: str, previous: bytes, current: bytes, modules) -> Change:
    old_tree = ast.parse(previous, filename, type_comments=True)
    new_tree = ast.parse(current, filename, type_comments=True)
    old_layout, old_definitions = _layout(old_tree.body)
    new_layout, new_definitions = _layout(new_tree.body)
    if old_layout != new_layout:
        raise ReloadError(
            "only function/method body edits are supported; "
            "module statements, signatures, decorators and class structure must not change"
        )
    if any(
        (isinstance(node, _Function) and node.name in _HOOKS)
        or (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Store)
            and node.id in _HOOKS
        )
        for node in ast.walk(old_tree)
    ):
        raise ReloadError("upstream __xreload hooks are not supported")
    old_module = source_code.compile_source(previous, filename)
    new_module = source_code.compile_source(current, filename)
    updates = {}
    filenames = {filename}
    for module in modules:
        namespace = ModuleType.__getattribute__(module, "__dict__")
        if _HOOKS.intersection(namespace):
            raise ReloadError("upstream __xreload hooks are not supported")
        path = namespace.get("__file__")
        if isinstance(path, str):
            filenames.add(path)
    for path, (old_node, old_classes) in old_definitions.items():
        new_node, new_classes = new_definitions[path]
        old_code, new_code = old_module, new_module
        for old_class, new_class in zip(old_classes, new_classes):
            old_code = _compiled_definition(old_code, old_class)
            new_code = _compiled_definition(new_code, new_class)
        old_code = _compiled_definition(old_code, old_node)
        new_code = _compiled_definition(new_code, new_node)
        if old_code == new_code:
            continue
        name = ".".join(path)
        decorators = old_node.decorator_list
        descriptor = (
            decorators[0].id
            if len(decorators) == 1 and isinstance(decorators[0], ast.Name)
            else None
        )
        if (
            any(cls.decorator_list for cls in old_classes)
            or (
                decorators
                and not (old_classes and descriptor in ("staticmethod", "classmethod"))
            )
            or getattr(old_node, "type_params", ())
        ):
            raise ReloadError(
                f"decorated or generic definition is not supported: {name}"
            )
        if ast.get_docstring(old_node) != ast.get_docstring(new_node):
            raise ReloadError(f"function docstring metadata must not change: {name}")
        if old_code.co_freevars != new_code.co_freevars or (
            old_code.co_flags & _CALL_KIND
        ) != (new_code.co_flags & _CALL_KIND):
            raise ReloadError(
                f"closure layout or function kind must not change: {name}"
            )
        for module in modules:
            module_namespace = ModuleType.__getattribute__(module, "__dict__")
            namespace = module_namespace
            spec = namespace.get("__spec__")
            if type(spec) is ModuleSpec and vars(spec).get("_initializing", False):
                raise ReloadError("a module for this source is still importing")
            class_name = None
            for cls in old_classes:
                value = namespace.get(_mangle(cls.name, class_name))
                if type(value) is not type:
                    raise ReloadError(f"ordinary existing classes are required: {name}")
                namespace = type.__getattribute__(value, "__dict__")
                if _HOOKS.intersection(namespace):
                    raise ReloadError("upstream __xreload hooks are not supported")
                class_name = cls.name
            value = namespace.get(_mangle(old_node.name, class_name))
            if descriptor in ("staticmethod", "classmethod"):
                expected = staticmethod if descriptor == "staticmethod" else classmethod
                if type(value) is not expected:
                    raise ReloadError(f"descriptor binding changed: {name}")
                value = value.__func__
            if (
                type(value) is not FunctionType
                or not _plain_constants(value.__code__)
                or value.__code__ != old_code
                or value.__globals__ is not module_namespace
            ):
                raise ReloadError(
                    f"runtime binding no longer matches saved source: {name}"
                )
            before = value.__code__
            filenames.add(before.co_filename)
            updates[id(value)] = CodeUpdate(
                value, before, _with_filename(new_code, before.co_filename)
            )
    return Change(filename, new_module, tuple(updates.values()), frozenset(filenames))


def _loaded_modules(filename):
    modules = []
    for module in sys.modules.copy().values():
        if not isinstance(module, ModuleType):
            continue
        namespace = ModuleType.__getattribute__(module, "__dict__")
        path = namespace.get("__file__")
        if type(path) is str and Path(path).suffix.lower() in (".py", ".pyw"):
            try:
                matches = str(Path(path).resolve()) == filename
            except (OSError, RuntimeError):
                log.debug("autoReload cannot resolve module path: {0}", path)
                continue
            if matches and not any(existing is module for existing in modules):
                modules.append(module)
    return modules


class AutoReload:
    def __init__(
        self,
        settings: Settings,
        tracer,
        on_change: Callable[[Change], None],
        report: Callable[[str, bool], None],
    ):
        self.settings = settings
        self.tracer = tracer
        self.on_change = on_change
        self.report = report
        self._pid = os.getpid()
        self._thread = None
        self._sources: dict[Path, bytes] = {}
        self._attempted: dict[Path, bytes] = {}
        self._read_errors: dict[Path, str] = {}

    def _read_error(self, path, error):
        message = f"{type(error).__name__}: {error}"
        if self._read_errors.get(path) != message:
            self._read_errors[path] = message
            self.report(f"autoReload: cannot read {path}: {message}\n", True)

    def _paths(self):
        protected = tuple(
            root.resolve()
            for root in (
                DEBUGPY_ROOT,
                *STDLIB_ROOTS,
                Path(sys.prefix),
                Path(sys.base_prefix),
            )
        )
        for root in self.settings.roots:

            def onerror(error):
                self._read_error(Path(error.filename or root), error)

            for directory, subdirs, files in os.walk(root, onerror=onerror):
                if self._thread is not None and self._thread.stopped:
                    return
                base = Path(directory)
                self._read_errors.pop(base, None)
                subdirs[:] = [
                    name
                    for name in subdirs
                    if not self.settings.excludes(str(base / name) + os.sep)
                    and not (base / name).is_relative_to(DEBUGPY_ROOT)
                    and not (
                        self.settings.default_roots
                        and (
                            any(
                                (base / name).is_relative_to(path) for path in protected
                            )
                            or (base / name / "pyvenv.cfg").is_file()
                        )
                    )
                ]
                for name in files:
                    try:
                        path = (base / name).resolve()
                    except (OSError, RuntimeError) as error:
                        self._read_error(base / name, error)
                        continue
                    if self.settings.accepts(path):
                        yield path

    def start(self):
        if not self.settings.enabled:
            return
        if self._thread is not None:
            raise RuntimeError("autoReload observation is already running")
        # Capture before configuration releases the debuggee. An edit at its
        # first breakpoint must not accidentally become the initial baseline.
        for path in self._paths():
            try:
                self._sources[path] = path.read_bytes()
            except OSError as error:
                self._read_error(path, error)
        self._thread = _ReloadThread(self)
        self._thread.start()
        self.report(
            "autoReload: watching "
            + ", ".join(str(root) for root in self.settings.roots)
            + "; body-only reload, module initialization and hooks are not run.\n",
            False,
        )

    def poll(self):
        paths = set(self._paths()) | self._sources.keys()
        for path in sorted(paths):
            if self._thread is not None and self._thread.stopped:
                return
            try:
                current = path.read_bytes()
            except OSError as error:
                self._read_error(path, error)
                continue
            self._read_errors.pop(path, None)
            previous = self._sources.get(path)
            if previous is None:
                self._sources[path] = current
                continue
            if previous == current or self._attempted.get(path) == current:
                continue
            self._attempted[path] = current
            try:
                modules = _loaded_modules(str(path))
                if not modules:
                    self._sources[path] = current
                    self.report(
                        f"autoReload: not reloaded {path}: no loaded module.\n", False
                    )
                    continue
                change = prepare_change(str(path), previous, current, modules)
                self.on_change(change)
            except (OSError, SyntaxError, UnicodeError, ReloadError) as error:
                message = (
                    f"autoReload: rejected {path}: {type(error).__name__}: {error}\n"
                )
                log.warning("{0}", message)
                self.report(message, True)
                continue
            self._sources[path] = current
            self._attempted.pop(path, None)
            self.report(
                f"autoReload: reloaded {path} ({len(change.updates)} functions; "
                "active frames keep their old code).\n",
                False,
            )

    def close(self):
        thread = self._thread
        # Only the creating process owns the worker and its synchronization.
        if thread is not None and self._pid == os.getpid():
            with thread.condition:
                thread.stopped = True
                thread.condition.notify_all()
            if thread.ident is not None and thread.ident != threading.get_ident():
                thread.join()
        self._thread = None
        self._sources.clear()
        self._attempted.clear()
        self._read_errors.clear()


class _ReloadThread(RealThread):
    is_debugpy_thread = True

    def __init__(self, owner):
        super().__init__(name="debugpy autoReload", daemon=True)
        self.owner = owner
        self.condition = RealCondition()
        self.stopped = False

    def _bootstrap(self):
        self.owner.tracer._engine.suspend_current_thread_tracing()
        super()._bootstrap()

    def run(self):
        try:
            while True:
                with self.condition:
                    if self.stopped:
                        return
                    deadline = time.monotonic() + self.owner.settings.interval
                    remaining = self.owner.settings.interval
                    while remaining > 0 and not self.stopped:
                        self.condition.wait(min(remaining, threading.TIMEOUT_MAX))
                        remaining = deadline - time.monotonic()
                    if self.stopped:
                        return
                if sys.is_finalizing():
                    return
                self.owner.poll()
        except Exception:
            log.swallow_exception("autoReload observation failed unexpectedly.")
            self.owner.report(
                "autoReload: watcher stopped unexpectedly; see debugger log.\n", True
            )
            raise
