# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import py
import pytest
import pytest_timeout
import sys

from debugpy.common import log
import tests
from tests import logs, watchdog


# Monkey-patch xdist loadscope scheduler to guard against KeyError when a replacement
# worker node is assigned work before its collection is registered. This happens when
# a worker crashes and is replaced: the new node is added to assigned_work via add_node()
# before worker_collectionfinish() has run, so registered_collections doesn't yet contain
# the node. Without this guard, _assign_work_unit() raises KeyError → INTERNALERROR.
# See: https://github.com/pytest-dev/pytest-xdist/issues/<tbd>
try:
    from xdist.scheduler import loadscope as _loadscope

    _original_assign_work_unit = _loadscope.LoadScopeScheduling._assign_work_unit

    def _patched_assign_work_unit(self, node):
        if node not in self.registered_collections:
            return
        return _original_assign_work_unit(self, node)

    _loadscope.LoadScopeScheduling._assign_work_unit = _patched_assign_work_unit
except Exception:
    pass  # xdist not installed or API changed — skip patch


def pytest_addoption(parser):
    parser.addoption(
        "--debugpy-log-dir",
        type=str,
        help="Write debugpy logs to the specified directory",
    )
    parser.addoption(
        "--debugpy-log-passed",
        action="store_true",
        help="Keep debugpy logs for tests that passed",
    )


def pytest_configure(config):
    if config.option.debugpy_log_dir:
        log.log_dir = config.option.debugpy_log_dir
    else:
        bits = 64 if sys.maxsize > 2**32 else 32
        ver = "{0}.{1}-{bits}".format(*sys.version_info, bits=bits)
        log.log_dir = (tests.root / "_logs" / ver).strpath
    log.info("debugpy logs will be under {0}", log.log_dir)
    watchdog.configure(log.log_dir)


def pytest_report_header(config):
    return log.get_environment_description(f"Test environment for tests-{os.getpid()}")


def pytest_collection_finish(session):
    if (
        not isinstance(tests.test_data, py.path.local)
        or "tests.test_data" in sys.modules
    ):
        raise pytest.UsageError(
            f"tests.test_data was replaced with {tests.test_data!r}; "
            "tests/test_data is not a Python package "
            "(see tests/test_data/NOT_A_PACKAGE)."
        )


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    # Adds attributes setup_report, call_report, and teardown_report to the item,
    # referencing TestReport instances for the corresponding phases, after the scope
    # finished running its tests. This can be used in function-level fixtures to
    # detect test failures, e.g.:
    #
    #   if request.node.call_report.failed: ...

    outcome = yield
    report = outcome.get_result()
    failure = watchdog.get_failure()
    if failure is not None:
        item.session.shouldstop = str(failure)
        already_failed = any(
            getattr(getattr(item, phase + "_report", None), "failed", False)
            for phase in ("setup", "call")
        )
        if report.passed and not already_failed:
            report.outcome = "failed"
            report.longrepr = str(failure)
    setattr(item, report.when + "_report", report)


def pytest_sessionfinish(session, exitstatus):
    try:
        watchdog.stop()
    except watchdog.WatchdogError:
        pass  # Report the latched failure below and in the terminal summary.
    if watchdog.get_failure() is not None and session.exitstatus == 0:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter):
    failure = watchdog.get_failure()
    if failure is not None:
        terminalreporter.write_sep("=", "Watchdog infrastructure failure", red=True)
        terminalreporter.write_line(str(failure), red=True)


def pytest_make_parametrize_id(config, val):
    return getattr(val, "pytest_id", None)


# If a test times out and pytest tries to print the stacks of where it was hanging,
# we want to print the debugpy server log as well. This is not a normal pytest hook - we
# just detour pytest_timeout.dump_stacks directly.
_dump_stacks = pytest_timeout.dump_stacks


def _debugpy_dump_stacks(*args, **kwargs):
    result = _dump_stacks(*args, **kwargs)
    logs.dump()
    return result


pytest_timeout.dump_stacks = _debugpy_dump_stacks
