# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Shared execution of debugger expressions and REPL statements."""

from __future__ import annotations

import ast
import inspect
import threading
from collections.abc import Coroutine, MutableMapping
from types import CodeType, FrameType, FunctionType
from typing import TYPE_CHECKING, Any, Literal

from debugpy.common._real_threading import RealThread
from debugpy.common.util import hide_thread_from_debugger

if TYPE_CHECKING:
    import asyncio

EvaluationMode = Literal["eval", "exec", "single", "repl"]

_MISSING = object()

_LOOP_AFFINITY_ERROR = (
    "Top-level await runs in a debugger-owned event loop; pending Futures and "
    "Tasks from another event loop are not supported."
)


class _LoopCheckedCoroutine(Coroutine):
    def __init__(self, coroutine, loop: asyncio.AbstractEventLoop):
        self._coroutine = coroutine
        self._loop = loop

    def __await__(self):
        return self

    def __iter__(self):
        return self

    def __next__(self):
        return self.send(None)

    def send(self, value):
        return self._check(self._coroutine.send(value))

    def throw(self, *args):
        return self._check(self._coroutine.throw(*args))

    def close(self):
        return self._coroutine.close()

    def _check(self, yielded):
        import asyncio

        while (
            isinstance(yielded, asyncio.Future) and yielded.get_loop() is not self._loop
        ):
            # Future.__await__ sets this before yielding. Letting Task reject a
            # foreign Future leaves it set and can break its next application await.
            yielded._asyncio_future_blocking = False
            yielded = self._coroutine.throw(RuntimeError(_LOOP_AFFINITY_ERROR))
        return yielded


def _create_task(loop, coroutine, **kwargs):
    import asyncio

    return asyncio.Task(_LoopCheckedCoroutine(coroutine, loop), loop=loop, **kwargs)


def _hide_evaluation_thread():
    from debugpy.server.tracing import tracer

    thread = threading.current_thread()
    hide_thread_from_debugger(thread)
    if getattr(thread, "is_debugpy_thread", False):
        tracer._engine.suspend_current_thread_tracing()


class _AwaitEvaluation(RealThread):
    def __init__(self, code, globals_, locals_):
        super().__init__(name="debugpy evaluation", daemon=True)
        hide_thread_from_debugger(self)
        self._code = code
        self._globals = globals_
        self._locals = locals_
        self.result = None
        self.exception: BaseException | None = None

    def _bootstrap(self):
        # Suppress callbacks before registration, and through threading teardown.
        if getattr(self, "is_debugpy_thread", False):
            from debugpy.server.tracing import tracer

            tracer._engine.suspend_current_thread_tracing()
        super()._bootstrap()

    async def _evaluate(self):
        import asyncio
        from concurrent.futures import ThreadPoolExecutor

        loop = asyncio.get_running_loop()
        loop.set_task_factory(_create_task)
        loop.set_default_executor(
            ThreadPoolExecutor(
                thread_name_prefix="debugpy evaluation",
                initializer=_hide_evaluation_thread,
            )
        )
        return await _LoopCheckedCoroutine(
            eval(self._code, self._globals, self._locals), loop
        )

    def run(self):
        import asyncio

        try:
            self.result = asyncio.run(self._evaluate())
        except BaseException as exc:
            self.exception = exc


def evaluate(
    source: str,
    globals_: dict[str, Any],
    locals_: MutableMapping[str, Any],
    mode: EvaluationMode = "eval",
    *,
    filename: str = "<string>",
    frame: FrameType | None = None,
) -> object:
    code = None
    if mode == "repl":
        try:
            code = compile(
                source, filename, "eval", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
            )
        except SyntaxError:
            mode = "exec"
        else:
            mode = "eval"
    if code is None:
        code = compile(source, filename, mode, flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    try:
        return _evaluate_code(code, globals_, locals_)
    except AttributeError as exc:
        if mode != "eval" or frame is None or type(exc) is not AttributeError:
            raise
        # A getter or execution hook can change class state before failing.
        # Only retry a lookup that failed in the expression itself.
        tb = exc.__traceback__
        while tb is not None and tb.tb_next is not None:
            tb = tb.tb_next
        failed_in_expression = tb is not None and tb.tb_frame.f_code is code
        del tb
        if not failed_in_expression:
            raise
        fallback = _private_attribute_code(source, filename, frame, locals_)
        if fallback is None:
            raise
        return _evaluate_code(fallback, globals_, locals_)


def _private_attribute_code(
    source: str,
    filename: str,
    frame: FrameType,
    locals_: MutableMapping[str, Any],
) -> CodeType | None:
    tree = ast.parse(source, filename=filename, mode="eval")
    attribute = tree.body
    code = frame.f_code
    if (
        not isinstance(attribute, ast.Attribute)
        or not isinstance(attribute.value, ast.Name)
        or not attribute.attr.startswith("__")
        or attribute.attr.endswith("__")
        or code.co_argcount == 0
        or attribute.value.id != code.co_varnames[0]
    ):
        return None

    receiver = locals_.get(attribute.value.id, _MISSING)
    if receiver is _MISSING:
        return None
    receiver_type = type(receiver)
    is_class = issubclass(receiver_type, type)
    expected_getter = type.__getattribute__ if is_class else object.__getattribute__
    getter = _class_attribute(receiver_type, "__getattribute__")
    missing_getter = _class_attribute(receiver_type, "__getattr__")
    if (
        getter is not expected_getter
        or missing_getter is not _MISSING
        or _class_attribute(receiver_type, attribute.attr) is not _MISSING
        or (is_class and _class_attribute(receiver, attribute.attr) is not _MISSING)
    ):
        return None

    class_name = _method_class_name(
        code, receiver if is_class else receiver_type, is_class
    )
    if not class_name:
        return None
    mangled = f"_{class_name}{attribute.attr}"
    if inspect.getattr_static(receiver, mangled, _MISSING) is _MISSING:
        return None
    attribute.attr = mangled
    return compile(tree, filename, "eval")


def _class_attribute(cls: type, name: str) -> object:
    # getattr_static can miss descriptors when a metaclass shadows __dict__.
    for owner in type.__dict__["__mro__"].__get__(cls):
        namespace = type.__dict__["__dict__"].__get__(owner)
        if name in namespace:
            return namespace[name]
    return _MISSING


def _method_class_name(
    code: CodeType, receiver_class: type, is_class: bool
) -> str | None:
    class_name = None
    code_qualname = getattr(code, "co_qualname", None)
    for owner in type.__dict__["__mro__"].__get__(receiver_class):
        namespace = type.__dict__["__dict__"].__get__(owner)
        qualname = type.__dict__["__qualname__"].__get__(owner)
        for member in list(namespace.values()):
            member_type = type(member)
            if member_type is FunctionType and not is_class:
                functions = (member,)
            elif member_type is classmethod and is_class:
                functions = (member.__func__,)
            elif member_type is property and not is_class:
                functions = (member.fget, member.fset, member.fdel)
            else:
                continue
            if any(
                type(function) is FunctionType
                and function.__code__ is code
                and "__wrapped__" not in function.__dict__
                and (code_qualname or function.__qualname__).rpartition(".")[0]
                == qualname
                for function in functions
            ):
                # Code can be copied into another class without changing its
                # lexical mangling context. Require the defining class to match.
                if class_name is not None:
                    return None
                class_name = qualname.rpartition(".")[2].lstrip("_")
                break
    return class_name


def _evaluate_code(code: CodeType, globals_, locals_):
    if not code.co_flags & inspect.CO_COROUTINE:
        return eval(code, globals_, locals_)

    worker = _AwaitEvaluation(code, globals_, locals_)
    worker.start()
    worker.join()
    if worker.exception is not None:
        raise worker.exception
    return worker.result
