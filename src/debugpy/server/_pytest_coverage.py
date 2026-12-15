# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""PYTEST_DONT_REWRITE: Diagnose coverage taking over the settrace hook."""

import os
import sys
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from types import MethodType
from typing import TYPE_CHECKING

from debugpy.common import log, messaging

if TYPE_CHECKING:
    from pytest import Config

    from debugpy.server.adapters import Adapter


_PLUGIN_ENV = "PYTEST_PLUGINS"
_launch: "tuple[Adapter, str | None] | None" = None
_WARNING = (
    "pytest-cov replaced debugpy's sys.settrace hook. Breakpoints may not be hit. "
    "Debug with --no-cov, or use debugpy's default sys.monitoring backend on "
    "Python 3.12+ (unset DEBUGPY_USE_SETTRACE)."
)


def _restore_plugin_env(original: str | None) -> None:
    value = os.environ.get(_PLUGIN_ENV)
    if value == __name__:
        if original == "":
            os.environ[_PLUGIN_ENV] = ""
        else:
            del os.environ[_PLUGIN_ENV]
    elif value is not None and value.startswith(__name__ + ","):
        os.environ[_PLUGIN_ENV] = value[len(__name__) + 1 :]


@contextmanager
def install(adapter: "Adapter") -> Iterator[None]:
    global _launch

    plugins = os.environ.get(_PLUGIN_ENV)
    # Unlike a -p argument, this is not forwarded in xdist's worker arguments.
    os.environ[_PLUGIN_ENV] = f"{__name__},{plugins}" if plugins else __name__
    _launch = adapter, plugins
    try:
        yield
    finally:
        if _launch is not None:
            _restore_plugin_env(plugins)
            _launch = None


def pytest_load_initial_conftests(early_config: "Config") -> None:
    global _launch

    if _launch is None:
        return
    # pytest has loaded its environment plugins; do not pass ours to children.
    adapter, plugins = _launch
    _restore_plugin_env(plugins)
    _launch = None

    import pytest

    class TraceCheck:
        @pytest.hookimpl(wrapper=True, tryfirst=True)
        def pytest_sessionstart(self) -> Generator[None, object, object]:
            result = yield
            _warn_if_coverage_owns_trace(adapter, early_config)
            return result

    early_config.pluginmanager.register(TraceCheck())


def _coverage_owns_trace() -> bool:
    trace = sys.gettrace()
    if trace is None:
        return False
    ctrace = sys.modules.get("coverage.tracer")
    if ctrace is not None and type(trace) is vars(ctrace).get("CTracer"):
        return True
    pytrace = sys.modules.get("coverage.pytracer")
    return (
        isinstance(trace, MethodType)
        and pytrace is not None
        and type(trace.__self__) is vars(pytrace).get("PyTracer")
    )


def _warn_if_coverage_owns_trace(adapter: "Adapter", config: "Config") -> None:
    # pytest-cov registers _cov only when coverage was requested.
    if (
        not config.pluginmanager.hasplugin("_cov")
        or config.getoption("--no-cov", False)
        or not _coverage_owns_trace()
    ):
        return
    log.info("{0}", _WARNING)
    channel = adapter.channel
    if channel is None:
        return
    try:
        with channel:
            if adapter.connected_event.is_set() and adapter.instance is adapter:
                channel.send_event(
                    "output", {"category": "important", "output": _WARNING + "\n"}
                )
    except messaging.JsonIOError as exc:
        if exc.stream is not channel.stream or not (
            isinstance(exc, messaging.NoMoreMessages) or isinstance(exc.cause, OSError)
        ):
            raise
        log.warning("Could not send pytest-cov diagnostic: {0}", exc)
        try:
            channel.close()
        except OSError as close_error:
            log.warning(
                "Could not close pytest-cov diagnostic channel: {0}", close_error
            )
