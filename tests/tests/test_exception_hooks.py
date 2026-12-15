# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import io
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from debugpy.common import log
from debugpy.server.tracing.exception_handler import ExceptionHandler
from debugpy.server.tracing.settrace_engine import SettraceEngine


@pytest.fixture(params=["settrace", "monitoring"])
def engine(request):
    if request.param == "monitoring":
        if not hasattr(sys, "monitoring"):
            pytest.skip("Requires sys.monitoring")
        from debugpy.server.tracing.monitoring_engine import MonitoringEngine

        return MonitoringEngine(None)
    return SettraceEngine(None)


@pytest.fixture(params=["sys", "threading"])
def hook(request):
    return request.param


def _hook_arguments(hook, exc, tb):
    if hook == "sys":
        return type(exc), exc, tb
    return (
        threading.ExceptHookArgs((type(exc), exc, tb, threading.current_thread())),
    )


@pytest.mark.parametrize("previous_state", [False, True])
@pytest.mark.parametrize("thread_state", ["traced", "untraced", "missing"])
def test_excepthook_owns_tracing_context(engine, hook, previous_state, thread_state):
    engine.resume_current_thread_tracing(previous_state)
    thread = (
        None
        if thread_state == "missing"
        else SimpleNamespace(is_traced=thread_state == "traced")
    )

    def assert_suspended(*args):
        assert engine.is_current_thread_tracing_suspended()

    class ObservedError(RuntimeError):
        def __str__(self):
            assert_suspended()
            return super().__str__()

    exc = ObservedError("uncaught")
    try:
        raise exc
    except ObservedError:
        tb = exc.__traceback__
    arguments = _hook_arguments(hook, exc, tb)

    def this_thread():
        assert_suspended()
        return thread

    logger = Mock()
    logger.info.side_effect = assert_suspended
    logger.debug.side_effect = assert_suspended
    handler = ExceptionHandler(
        SimpleNamespace(_engine=engine, _this_thread=this_thread), logger
    )
    handler.process_exception = Mock(side_effect=assert_suspended)
    result = object()

    def original_hook(*received):
        assert received == arguments
        assert engine.is_current_thread_tracing_suspended() is previous_state
        return result

    setattr(handler, f"_old_{hook}_excepthook", original_hook)
    assert getattr(handler, f"_{hook}_excepthook")(*arguments) is result
    assert engine.is_current_thread_tracing_suspended() is previous_state
    if thread_state == "traced":
        handler.process_exception.assert_called_once_with(exc, thread, "excepthook")
        assert exc.__traceback__ is tb
    else:
        handler.process_exception.assert_not_called()


@pytest.mark.parametrize("previous_state", [False, True])
@pytest.mark.parametrize("failure_point", ["logging", "thread", "processing"])
def test_excepthook_restores_tracing_after_failure(
    engine, hook, previous_state, failure_point
):
    engine.resume_current_thread_tracing(previous_state)
    thread = SimpleNamespace(is_traced=True)
    handler = ExceptionHandler(
        SimpleNamespace(_engine=engine, _this_thread=lambda: thread), Mock()
    )
    states = []
    failure = RuntimeError("hook processing failed")

    def fail(*args):
        states.append(engine.is_current_thread_tracing_suspended())
        raise failure

    if failure_point == "logging":
        handler.log.info.side_effect = fail
        handler.log.debug.side_effect = fail
    elif failure_point == "thread":
        handler._tracer._this_thread = fail
    else:
        handler.process_exception = fail

    original_hook = Mock()
    setattr(handler, f"_old_{hook}_excepthook", original_hook)
    exc = ValueError("uncaught")
    with pytest.raises(RuntimeError) as raised:
        getattr(handler, f"_{hook}_excepthook")(*_hook_arguments(hook, exc, None))
    assert raised.value is failure
    assert states == [True]
    assert engine.is_current_thread_tracing_suspended() is previous_state
    original_hook.assert_not_called()


@pytest.mark.parametrize("is_traced", [True, False])
def test_excepthook_does_not_block_when_logging_lock_is_owned(engine, hook, is_traced):
    stream = io.StringIO()
    with log.LogFile(
        "<memory-excepthook>", stream, levels=("info", "debug"), close_file=False
    ):
        thread = SimpleNamespace(is_traced=is_traced)

        def this_thread():
            log.info("excepthook thread lookup")
            return thread

        logger = SimpleNamespace(
            info=lambda msg: log.info("{0}", msg),
            debug=lambda msg: log.debug("{0}", msg),
        )
        handler = ExceptionHandler(
            SimpleNamespace(_engine=engine, _this_thread=this_thread), logger
        )
        process_states = []

        def record_process(exc, received_thread, origin):
            process_states.append(
                (
                    engine.is_current_thread_tracing_suspended(),
                    getattr(log._tls, "nonblocking", False),
                    exc,
                    received_thread,
                    origin,
                )
            )

        handler.process_exception = record_process
        result = object()
        original_hook = Mock(return_value=result)
        setattr(handler, f"_old_{hook}_excepthook", original_hook)

        exc = AssertionError("uncaught while log lock held")
        try:
            raise exc
        except AssertionError:
            tb = exc.__traceback__
        arguments = _hook_arguments(hook, exc, tb)

        acquired = threading.Event()
        release = threading.Event()

        def hold_lock():
            with log._lock:
                acquired.set()
                release.wait(5)

        holder = threading.Thread(target=hold_lock, daemon=True)
        holder.start()
        assert acquired.wait(2)

        returned = []
        errors = []
        nonblocking_after = []

        def run_hook():
            try:
                returned.append(getattr(handler, f"_{hook}_excepthook")(*arguments))
                nonblocking_after.append(getattr(log._tls, "nonblocking", False))
            except BaseException as err:
                errors.append(err)

        caller = threading.Thread(target=run_hook, daemon=True)
        try:
            caller.start()
            caller.join(2)
        finally:
            release.set()
            holder.join(2)

        assert not caller.is_alive(), f"_{hook}_excepthook blocked on log._lock"
        assert not errors
        assert returned == [result]
        assert nonblocking_after == [False]
        original_hook.assert_called_once_with(*arguments)
        if is_traced:
            assert process_states == [(True, False, exc, thread, "excepthook")]
        else:
            assert process_states == []
        logged = stream.getvalue()
        assert "uncaught while log lock held" not in logged
        assert "excepthook thread lookup" not in logged
