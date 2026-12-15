# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import asyncio
import functools
import gc
import inspect
import sys
import threading
import warnings

import pytest

from debugpy.server import evaluation
from debugpy.server.eval import Scope, VariableContainer
from debugpy.server.inspect import ValueFormat
from debugpy.server.tracing.frames import StackFrame, SyntheticStackFrame


async def twice(value):
    await asyncio.sleep(0)
    return value * 2


@pytest.fixture
def evaluation_frame(monkeypatch):
    monkeypatch.setattr(StackFrame, "_all", {})
    generators = []

    def create(generator):
        generators.append(generator)
        return StackFrame(None, next(generator))

    yield create
    for generator in generators:
        generator.close()


@pytest.mark.parametrize("mode", ["eval", "repl"])
@pytest.mark.parametrize("class_method", [False, True])
def test_private_attribute_read_uses_defining_class(
    evaluation_frame, mode, class_method
):
    class Base:
        __value = 42

        def stopped(receiver):
            alias = receiver
            yield sys._getframe()
            return alias

        @classmethod
        def class_stopped(receiver):
            yield sys._getframe()

    class Derived(Base):
        __value = 99
        stopped = Base.stopped

    receiver = Derived if class_method else Derived()
    generator = receiver.class_stopped() if class_method else receiver.stopped()
    frame = evaluation_frame(generator)
    assert frame.evaluate("receiver.__value", mode) == 42
    assert frame.evaluate("receiver._Base__value", mode) == 42
    assert frame.evaluate("receiver._Derived__value", mode) == 99
    assert frame.evaluate("receiver.__class__", mode) is type(receiver)
    if not class_method:
        with pytest.raises(AttributeError, match="__value"):
            frame.evaluate("alias.__value", mode)


@pytest.mark.parametrize(
    "class_name,attribute",
    [
        ("Example", "__value"),
        ("_Example", "__value"),
        ("__Example", "__value"),
        ("___", "__value"),
        ("Example", "___value"),
        ("Example", "__value_"),
    ],
)
def test_private_attribute_read_follows_compiler_mangling(
    evaluation_frame, class_name, attribute
):
    namespace = {"sys": sys}
    exec(
        f"class {class_name}:\n"
        f"    {attribute} = 42\n"
        "    def stopped(self):\n"
        "        yield sys._getframe()\n",
        namespace,
    )
    instance = namespace[class_name]()
    frame = evaluation_frame(instance.stopped())
    assert frame.evaluate(f"self.{attribute}") == 42


@pytest.mark.parametrize("storage", ["instance", "class", "property"])
def test_private_attribute_literal_takes_precedence(evaluation_frame, storage):
    calls = []

    class Example:
        __value = 42

        def stopped(self):
            yield sys._getframe()

    def getter(self):
        calls.append(True)
        return 99

    instance = Example()
    if storage == "property":
        setattr(Example, "__value", property(getter))
    else:
        setattr(instance if storage == "instance" else Example, "__value", 99)
    frame = evaluation_frame(instance.stopped())
    assert frame.evaluate("self.__value") == 99
    assert frame.evaluate("self._Example__value") == 42
    assert calls == ([True] if storage == "property" else [])


@pytest.mark.parametrize("literal", [False, True])
@pytest.mark.parametrize("error_type", [AttributeError, RuntimeError])
def test_private_attribute_getter_failure_is_not_masked(
    evaluation_frame, literal, error_type
):
    calls = []
    error = error_type("genuine getter failure")

    class Example:
        __value = 42

        def stopped(self):
            yield sys._getframe()

    def getter(self):
        calls.append(True)
        if literal:
            delattr(Example, "__value")
        raise error

    name = "__value" if literal else "_Example__value"
    setattr(Example, name, property(getter))
    frame = evaluation_frame(Example().stopped())
    with pytest.raises(error_type) as caught:
        frame.evaluate("self.__value")
    assert caught.value is error
    assert calls == [True]


def test_private_attribute_execution_failure_is_not_retried(
    evaluation_frame, monkeypatch
):
    class Example:
        __value = 42

        def stopped(self):
            yield sys._getframe()

    calls = []
    error = AttributeError("execution hook failure")

    def fail_execution(*args):
        calls.append(True)
        raise error

    monkeypatch.setattr(evaluation, "_evaluate_code", fail_execution)
    frame = evaluation_frame(Example().stopped())
    with pytest.raises(AttributeError) as caught:
        frame.evaluate("self.__value")
    assert caught.value is error
    assert calls == [True]


def test_private_attribute_deleted_receiver_preserves_error(
    evaluation_frame, monkeypatch
):
    class Example:
        __value = 42

        def stopped(self):
            del self
            yield sys._getframe()

    monkeypatch.setitem(globals(), "self", Example())
    frame = evaluation_frame(Example().stopped())
    with pytest.raises(AttributeError, match="__value"):
        frame.evaluate("self.__value")


@pytest.mark.parametrize("hook_name", ["__getattribute__", "__getattr__"])
def test_private_attribute_custom_hooks_are_not_retried(evaluation_frame, hook_name):
    calls = []
    error = AttributeError("custom lookup failure")

    class Example:
        __value = 42

        def stopped(self):
            yield sys._getframe()

    def lookup(self, name):
        if name == "__value":
            calls.append(name)
            raise error
        return object.__getattribute__(self, name)

    setattr(Example, hook_name, lookup)
    frame = evaluation_frame(Example().stopped())
    with pytest.raises(AttributeError) as caught:
        frame.evaluate("self.__value")
    assert caught.value is error
    assert calls == ["__value"]


@pytest.mark.parametrize("hook_name", [None, "__getattribute__", "__getattr__"])
def test_private_attribute_shadowed_class_dictionary(evaluation_frame, hook_name):
    calls = []
    error = AttributeError("genuine lookup failure")

    class Meta(type):
        @property
        def __dict__(cls):
            raise AssertionError("class metadata getter must not run")

    class Example(metaclass=Meta):
        def __init__(self):
            self.__value = 42

        def stopped(self):
            yield sys._getframe()

    def lookup(self, name="__value"):
        if name == "__value":
            calls.append(name)
            raise error
        return object.__getattribute__(self, name)

    if hook_name is None:
        setattr(Example, "__value", property(lookup))
    else:
        setattr(Example, hook_name, lookup)
    frame = evaluation_frame(Example().stopped())
    with pytest.raises(AttributeError) as caught:
        frame.evaluate("self.__value")
    assert caught.value is error
    assert calls == ["__value"]


@pytest.mark.parametrize(
    "expression,call_count",
    [
        ("touch().__value", 1),
        ("(touch(), self.__value)[1]", 1),
        ("self.child.__value", 1),
        ("getattr(touch(), '__value')", 1),
        ("self.__value + 1", 0),
        ("self.__value()", 0),
    ],
)
def test_private_attribute_complex_expressions_are_not_retried(
    evaluation_frame, expression, call_count
):
    calls = []

    class Example:
        __value = 42

        @property
        def child(self):
            calls.append(True)
            return self

        def stopped(self):
            def touch():
                calls.append(True)
                return self

            yield sys._getframe()
            return touch

    frame = evaluation_frame(Example().stopped())
    with pytest.raises(AttributeError, match="__value"):
        frame.evaluate(expression)
    assert len(calls) == call_count


def test_private_attribute_read_requires_verified_method_context(evaluation_frame):
    def foreign(self):
        yield sys._getframe()

    def decorate(method):
        @functools.wraps(method)
        def wrapper(self):
            yield sys._getframe()

        return wrapper

    class Example:
        __value = 42
        transplanted = foreign

        @staticmethod
        def static(self):
            yield sys._getframe()

        def nested(self):
            def stopped():
                yield sys._getframe()
                return self

            return stopped()

        @decorate
        def decorated(self):
            pass

    instance = Example()
    for generator in (
        instance.transplanted(),
        instance.static(instance),
        instance.nested(),
        instance.decorated(),
    ):
        frame = evaluation_frame(generator)
        with pytest.raises(AttributeError, match="__value"):
            frame.evaluate("self.__value")

    namespace = {"self": instance}
    with pytest.raises(AttributeError, match="__value"):
        evaluation.evaluate("self.__value", namespace, namespace)
    frame = SyntheticStackFrame(None, "template.html", 1, "template", namespace)
    with pytest.raises(AttributeError, match="__value"):
        frame.evaluate("self.__value")


def test_private_attribute_missing_and_special_names_preserve_errors(evaluation_frame):
    class Example:
        _Example__special__ = 42

        def stopped(self):
            yield sys._getframe()

    frame = evaluation_frame(Example().stopped())
    for name in ("__missing", "__special__"):
        with pytest.raises(AttributeError, match=name) as caught:
            frame.evaluate(f"self.{name}")
        assert "_Example" not in str(caught.value)


def test_private_attribute_slot_reads(evaluation_frame):
    class Example:
        __slots__ = ("__value",)

        def __init__(self):
            self.__value = 42

        def stopped(self):
            yield sys._getframe()

    frame = evaluation_frame(Example().stopped())
    assert frame.evaluate("self.__value") == 42


@pytest.mark.parametrize("accessor", ["fget", "fset", "fdel"])
def test_private_attribute_read_in_property_accessor(evaluation_frame, accessor):
    class Example:
        __value = 42

        @property
        def value(self):
            yield sys._getframe()

        @value.setter
        def value(self, new_value):
            yield sys._getframe()
            return new_value

        @value.deleter
        def value(self):
            yield sys._getframe()

    method = getattr(Example.value, accessor)
    arguments = (Example(), 99) if accessor == "fset" else (Example(),)
    frame = evaluation_frame(method(*arguments))
    assert frame.evaluate("self.__value") == 42


@pytest.mark.parametrize("mode", ["exec", "repl"])
def test_private_attribute_assignment_keeps_literal_target(evaluation_frame, mode):
    class Example:
        __value = 42

        def stopped(self):
            yield sys._getframe()

    frame = evaluation_frame(Example().stopped())
    with pytest.raises(AttributeError, match="__value"):
        frame.evaluate("self.__value", "exec")
    assert frame.evaluate("self.__value") == 42
    frame.evaluate("self.__value = 99", mode)
    assert frame.evaluate("self.__value") == 99
    assert frame.evaluate("self._Example__value") == 42


@pytest.mark.parametrize("mode", ["eval", "repl"])
def test_awaited_expression_returns_completed_result(mode):
    namespace = {"twice": twice, "value": 21}
    assert evaluation.evaluate("await twice(value)", namespace, namespace, mode) == 42


@pytest.mark.parametrize("mode", ["exec", "repl"])
def test_awaited_statement_writes_namespace(mode):
    namespace = {"twice": twice, "value": 21}
    assert (
        evaluation.evaluate("answer = await twice(value)", namespace, namespace, mode)
        is None
    )
    assert namespace["answer"] == 42
    assert evaluation.evaluate("answer", namespace, namespace) == 42


def test_ordinary_coroutine_result_is_not_awaited():
    namespace = {"twice": twice}
    result = evaluation.evaluate("twice(21)", namespace, namespace, "repl")
    try:
        assert inspect.iscoroutine(result)
        assert inspect.getcoroutinestate(result) == inspect.CORO_CREATED
    finally:
        result.close()
    assert evaluation.evaluate("21 * 2", namespace, namespace) == 42


@pytest.mark.parametrize("suspend", [False, True])
@pytest.mark.parametrize(
    "error", [ValueError, SyntaxError, KeyboardInterrupt, SystemExit]
)
def test_errors_are_propagated_once(error, suspend):
    calls = []

    async def fail():
        calls.append(True)
        if suspend:
            await asyncio.sleep(0)
        raise error("evaluation failure")

    namespace = {"fail": fail}
    with pytest.raises(error, match="evaluation failure"):
        evaluation.evaluate("await fail()", namespace, namespace, "repl")
    assert calls == [True]


@pytest.mark.parametrize("fail", [False, True])
def test_selected_frame_writeback_and_partial_statements(monkeypatch, fail):
    monkeypatch.setattr(StackFrame, "_all", {})

    def stopped():
        value = 21
        answer = 0
        yield sys._getframe()
        yield answer, value

    generator = stopped()
    try:
        frame = StackFrame(None, next(generator))
        assert frame.evaluate("await twice(value)") == 42
        assert frame.evaluate("[await twice(i) + value for i in range(2)]") == [21, 23]
        source = "answer = await twice(value)"
        if fail:
            with pytest.raises(ValueError, match="partial"):
                frame.evaluate(source + "\nraise ValueError('partial')", "repl")
        else:
            frame.evaluate(source, "repl")
        assert frame.evaluate("answer") == 42
        assert next(generator) == (42, 21)
    finally:
        generator.close()


@pytest.mark.parametrize("name", ["value", "cell_value"])
def test_selected_frame_scope_assignment_updates_locals(monkeypatch, name):
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(VariableContainer, "_all", {})

    def stopped():
        value = 21
        cell_value = 21
        side_effect = 0

        def read_cell():
            return cell_value

        yield sys._getframe()
        yield value, read_cell(), side_effect

    generator = stopped()
    try:
        frame = StackFrame(None, next(generator))
        scope = Scope(frame, "local", frame.python_frame.f_locals)
        first = scope.set_variable(
            name, f"((side_effect := 1), {name} * 2)[1]", ValueFormat()
        )
        assert first.value == 42
        second = scope.set_variable(name, f"{name} + 1", ValueFormat())
        assert second.value == 43
        expected = (43, 21, 1) if name == "value" else (21, 43, 1)
        assert next(generator) == expected
    finally:
        generator.close()


def test_module_frame_and_new_repl_names(monkeypatch):
    monkeypatch.setattr(StackFrame, "_all", {})
    namespace = {"sys": sys, "twice": twice, "value": 21}
    exec("frame = sys._getframe()", namespace, namespace)
    frame = StackFrame(None, namespace.pop("frame"))
    frame.evaluate("answer = await twice(value)", "repl")
    assert namespace["answer"] == 42
    assert frame.evaluate("answer") == 42


def test_synthetic_frame_uses_shared_evaluation(monkeypatch):
    monkeypatch.setattr(StackFrame, "_all", {})
    variables = {"twice": twice, "value": 21}
    frame = SyntheticStackFrame(None, "template.html", 1, "template", variables)
    assert frame.evaluate("await twice(value)") == 42
    frame.evaluate("answer = await twice(value)", "repl")
    assert variables["answer"] == 42


def test_synthetic_frame_scope_assignment_updates_storage(monkeypatch):
    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(VariableContainer, "_all", {})
    variables = {"value": 21}
    frame = SyntheticStackFrame(None, "template.html", 1, "template", variables)
    scope = frame.scopes()[0]
    result = scope.set_variable("value", "value * 2", ValueFormat())
    assert result.value == 42
    assert variables["value"] == 42


def test_foreign_pending_objects_are_rejected_without_changing_application_state():
    async def application():
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        completed = loop.create_future()
        completed.set_result(42)
        task = asyncio.create_task(asyncio.sleep(1000))

        async def indirect():
            return await future

        namespace = {
            "asyncio": asyncio,
            "future": future,
            "task": task,
            "completed": completed,
            "indirect": indirect,
            "loop": loop,
        }
        try:
            await asyncio.sleep(0)
            for source in (
                "await future",
                "await task",
                "await indirect()",
                "await asyncio.create_task(indirect())",
                "await asyncio.gather(indirect())",
            ):
                with pytest.raises(RuntimeError, match="debugger-owned event loop"):
                    evaluation.evaluate(source, namespace, namespace)
                assert not future._asyncio_future_blocking
                assert not task._asyncio_future_blocking
                assert not future.cancelled()
                assert not task.cancelled()
            assert evaluation.evaluate("await completed", namespace, namespace) == 42
            assert (
                evaluation.evaluate(
                    "await asyncio.sleep(0, asyncio.get_running_loop() is loop)",
                    namespace,
                    namespace,
                )
                is False
            )
            future.set_result(42)
            assert await future == 42
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            if not future.done():
                future.cancel()

    asyncio.run(application())


def test_foreign_bound_operations_keep_useful_diagnostics_and_application_state():
    async def application():
        event = asyncio.Event()
        waiter = asyncio.create_task(event.wait())
        reader = asyncio.StreamReader()
        try:
            await asyncio.sleep(0)
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            namespace = {"event": event, "reader": reader}
            for source in ("await event.wait()", "await reader.read(1)"):
                with pytest.raises(RuntimeError, match="event loop"):
                    evaluation.evaluate(source, namespace, namespace)
            event.set()
            assert await event.wait()
            reader.feed_data(b"x")
            assert await reader.read(1) == b"x"
        finally:
            waiter.cancel()

    asyncio.run(application())


def test_repeated_evaluation_finalizes_owned_async_work_and_threads():
    loops, threads, tasks, generators, finalized = [], [], [], [], []

    def record_thread():
        threads.append(threading.current_thread())
        return 42

    async def managed():
        loops.append(asyncio.get_running_loop())
        threads.append(threading.current_thread())
        started = asyncio.Event()

        async def background():
            try:
                started.set()
                await asyncio.sleep(1000)
            finally:
                finalized.append("task")

        async def values():
            try:
                yield 1
            finally:
                finalized.append("generator")

        task = asyncio.create_task(background())
        tasks.append(task)
        await started.wait()
        never_started = asyncio.create_task(background())
        tasks.append(never_started)
        never_started.cancel()
        generator = values()
        generators.append(generator)
        await generator.__anext__()
        return await asyncio.to_thread(record_thread)

    namespace = {"managed": managed}
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        for _ in range(3):
            assert evaluation.evaluate("await managed()", namespace, namespace) == 42
        gc.collect()
    assert not caught
    assert len(loops) == 3 and all(loop.is_closed() for loop in loops)
    assert len(threads) == 6 and all(not thread.is_alive() for thread in threads)
    assert all(getattr(thread, "is_debugpy_thread", False) for thread in threads)
    assert all(task.done() for task in tasks)
    assert all(generator.ag_frame is None for generator in generators)
    assert finalized.count("task") == finalized.count("generator") == 3


def test_scope_and_scopes_request_reclaim_without_gc(monkeypatch):
    import weakref
    from types import SimpleNamespace
    from debugpy.common import messaging
    from debugpy.server.adapters._inspection import _InspectionHandlers
    from debugpy.server.eval import VariableContainer
    from debugpy.server.tracing.frames import StackFrame

    class Sentinel:
        pass

    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(VariableContainer, "_all", {})

    def capture_frame():
        sentinel = Sentinel()
        return sys._getframe(), weakref.ref(sentinel)

    gc_was_enabled = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        py_frame, sentinel_ref = capture_frame()
        thread = SimpleNamespace(
            id=1,
            return_values={},
            step_in_targets={},
            _stack_generation=object(),
            _cached_stack=None,
        )
        frame = StackFrame.from_python_frame(thread, py_frame)
        frame_id = frame.id
        frame_ref = weakref.ref(frame)
        scope_refs = [weakref.ref(scope) for scope in frame.scopes()]

        handler = _InspectionHandlers.__new__(_InspectionHandlers)
        request = messaging.Request(
            None,
            1,
            "scopes",
            messaging.MessageDict(None, {"frameId": frame_id}),
        )
        response = handler.scopes_request(request)
        assert all(type(item) is dict for item in response["scopes"])
        assert [item["name"] for item in response["scopes"]] == ["local", "global"]

        retired = StackFrame.invalidate(thread)
        retired.clear()
        del frame, py_frame, response, request

        assert frame_ref() is None
        assert all(ref() is None for ref in scope_refs)
        assert sentinel_ref() is None
    finally:
        if gc_was_enabled:
            gc.enable()


def test_primitive_variables_bypass_registry_while_preserving_custom_and_subclass(
    monkeypatch,
):
    from debugpy.server.eval import ValueFormat, Variable, VariableContainer
    from debugpy.server.inspect.registry import inspectors as custom_inspectors

    monkeypatch.setattr(VariableContainer, "_all", {})
    monkeypatch.setattr(custom_inspectors, "_entries", ())
    frame = sys._getframe()
    fmt = ValueFormat()

    primitives = [42, 3.5, True, None, "hello", "it's", b"abc", 1 + 2j]
    states = [
        Variable(frame, f"p{i}", val, fmt).__getstate__()
        for i, val in enumerate(primitives)
    ]
    assert all(state["variablesReference"] == 0 for state in states)
    assert states[5]["value"] == "'it's'"
    assert VariableContainer._all == {}

    class SubInt(int):
        def __repr__(self):
            return "custom_sub"

    class Box:
        def __init__(self):
            self.item = 1

    sub_var = Variable(frame, "sub", SubInt(7), fmt)
    sub_state = sub_var.__getstate__()
    box_state = Variable(frame, "box", Box(), fmt).__getstate__()
    assert sub_var.id > 0
    assert VariableContainer.get(sub_var.id) is sub_var
    assert sub_state["value"] == "custom_sub"
    assert box_state["variablesReference"] > 0
    assert VariableContainer.get(box_state["variablesReference"]) is not None

    # A custom inspector registered after an unregistered primitive Variable was
    # created still lazily assigns a variablesReference when serialized.
    VariableContainer._all.clear()
    late_var = Variable(frame, "late", 99, fmt)
    assert late_var.id == 0

    custom_inspectors.register(int, lambda value: {"low": value % 10})
    late_state = late_var.__getstate__()
    assert late_state["variablesReference"] > 0
    assert VariableContainer.get(late_state["variablesReference"]) is late_var


def test_scope_skips_variable_allocation_for_hidden_presentation_entries(monkeypatch):
    from types import SimpleNamespace
    from debugpy.server import api, eval as eval_mod
    from debugpy.server.tracing.frames import StackFrame

    monkeypatch.setattr(StackFrame, "_all", {})
    monkeypatch.setattr(eval_mod.VariableContainer, "_all", {})
    monkeypatch.setitem(
        api._config, "variablePresentation", {"all": "inline", "special": "hide"}
    )

    def make_frame():
        visible_a = 10  # noqa: F841
        visible_b = "ok"  # noqa: F841
        __hidden_dunder__ = [1, 2, 3]  # noqa: F841
        return sys._getframe()

    py_frame = make_frame()
    thread = SimpleNamespace(
        id=1,
        return_values={},
        step_in_targets={},
        _stack_generation=object(),
        _cached_stack=None,
    )
    frame = StackFrame.from_python_frame(thread, py_frame)
    local_scope = frame.scopes()[0]
    scope_state = local_scope.__getstate__()

    constructed_names = []
    real_variable = eval_mod.Variable

    def tracking_variable(f, name, *args, **kwargs):
        constructed_names.append(name)
        return real_variable(f, name, *args, **kwargs)

    monkeypatch.setattr(eval_mod, "Variable", tracking_variable)
    items = list(local_scope.variables(None, None, eval_mod.ValueFormat()))
    assert "__hidden_dunder__" not in constructed_names
    assert scope_state["namedVariables"] == len(items) == 2


def test_synchronous_evaluation_does_not_import_asyncio():
    import json
    import subprocess

    result = subprocess.run(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            "-c",
            (
                "import json, sys\n"
                "from debugpy.server import evaluation\n"
                "assert evaluation.evaluate('21 * 2', {}, {}) == 42\n"
                "loaded = [\n"
                "    m for m in ('asyncio', 'concurrent.futures') if m in sys.modules\n"
                "]\n"
                "print(json.dumps(loaded))\n"
            ),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []
