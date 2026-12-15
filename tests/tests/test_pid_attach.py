# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import sys

import pytest

from debugpy.common import pid_attach


@pytest.mark.parametrize(
    "message, explanation, target",
    [
        (
            "Can't send commands from a Python 3.15 process to a Python 3.14 process",
            "matching major and minor versions",
            "CPython 3.14 (patch version unknown), build unknown",
        ),
        (
            "Can't send commands from a pre-release Python interpreter"
            " to a process running a different Python version",
            "exact version matching",
            "unknown",
        ),
        (
            "Can't send commands to a pre-release Python interpreter"
            " from a process running a different Python version",
            "exact version matching",
            "CPython pre-release (exact version unknown), build unknown",
        ),
        (
            "Cannot send commands from a free-threaded Python process"
            " to a process running a non-free-threaded version",
            "matching standard/free-threaded build configurations",
            "CPython version unknown, standard build",
        ),
        (
            "Cannot send commands to a free-threaded Python process"
            " from a process running a non-free-threaded version",
            "matching standard/free-threaded build configurations",
            "CPython version unknown, free-threaded build",
        ),
    ],
)
def test_compatibility_failure_explains_only_known_target_details(
    monkeypatch, message, explanation, target
):
    monkeypatch.setattr(pid_attach.platform, "python_version", lambda: "3.15.0rc1")
    monkeypatch.setattr(pid_attach.platform, "python_implementation", lambda: "CPython")
    monkeypatch.setattr(pid_attach.sysconfig, "get_config_var", lambda name: 0)
    error = RuntimeError(message)

    failure = pid_attach.RemoteExecFailure(error)
    text = failure.format("Attempting native injection.")

    assert failure.exception is error
    assert failure.compatibility_mismatch
    assert "caller: CPython 3.15.0rc1, standard build" in text
    assert "target: " + target + "\n" in text
    assert explanation in text
    assert "RuntimeError: " + message in text
    assert "matching the target" in text
    assert text.endswith("Attempting native injection.")


@pytest.mark.parametrize(
    "error, explanation",
    [
        (RuntimeError("PyRuntime address lookup failed"), "Unclassified"),
        (
            RuntimeError("Can't determine the Python version of the remote process"),
            "Unclassified",
        ),
        (RuntimeError("Unsupported Python version"), "Unclassified"),
        (
            RuntimeError("Remote debugging support has not been compiled in"),
            "unavailable in the calling interpreter",
        ),
        (
            RuntimeError(
                "Can't send commands from a Python 3.14 process to a Python 3.14 process"
            ),
            "Unclassified",
        ),
        (PermissionError("access denied"), "Permission denied"),
        (
            ValueError(
                "Can't send commands from a Python 3.15 process to a Python 3.14 process"
            ),
            "Unclassified",
        ),
        (
            RuntimeError("Remote debugging is not enabled"),
            "disabled in the calling interpreter",
        ),
        (
            RuntimeError("Remote debugging is not enabled in the remote process"),
            "disabled in the target interpreter",
        ),
    ],
)
def test_other_failures_are_not_misclassified(error, explanation):
    failure = pid_attach.RemoteExecFailure(error)
    text = failure.format("Attempting native injection.")

    assert not failure.compatibility_mismatch
    assert explanation in text
    assert "target: unknown\n" in text
    assert str(error) in text
    assert "matching the target" not in text
    assert text.endswith("Attempting native injection.")


@pytest.mark.parametrize(
    "error,side,category,cause,action",
    [
        (
            RuntimeError("Remote debugging is not enabled"),
            "caller",
            "disabled",
            "runtime",
            "native",
        ),
        (
            RuntimeError("Remote debugging is not enabled in the remote process"),
            "target",
            "disabled",
            "unknown",
            "native",
        ),
        (
            RuntimeError("Remote debugging support has not been compiled in"),
            "caller",
            "unavailable",
            "build",
            "native",
        ),
        (
            RuntimeError("Remote debugging is not supported on this platform"),
            "caller",
            "unavailable",
            "unknown",
            "native",
        ),
        (
            PermissionError("access denied"),
            "unknown",
            "permission",
            "unknown",
            "fallback",
        ),
        (
            RuntimeError("Can't determine the Python version of the remote process"),
            "unknown",
            "unknown",
            "unknown",
            "fallback",
        ),
        (
            RuntimeError("Remote debugging is not enabled in the remote process!"),
            "unknown",
            "unknown",
            "unknown",
            "fallback",
        ),
        (
            ValueError("Remote debugging is not enabled in the remote process"),
            "unknown",
            "unknown",
            "unknown",
            "fallback",
        ),
    ],
)
def test_policy_uses_only_established_failure_facts(
    error, side, category, cause, action
):
    failure = pid_attach.RemoteExecFailure(error)
    decision = pid_attach.resolve_pid_attach_action("", True, failure)

    assert (
        failure.facts.side,
        failure.facts.category,
        failure.facts.disabled_cause,
    ) == (side, category, cause)
    assert failure.facts.evidence == "backend_exception"
    assert failure.exception is error
    assert decision.action == action
    assert decision.native_permitted
    if side == "target":
        assert "does not distinguish runtime configuration" in failure.format()

    preparation_failure = pid_attach.RemoteExecFailure(error, from_remote_exec=False)
    preparation_decision = pid_attach.resolve_pid_attach_action(
        "", True, preparation_failure
    )
    assert preparation_failure.facts.side == "unknown"
    assert preparation_failure.facts.category == "unknown"
    assert preparation_failure.facts.evidence == "unknown"
    assert preparation_decision.action == "fallback"


@pytest.mark.parametrize("preference", ["1", " 1 ", "", "0", "true"])
@pytest.mark.parametrize("remote_available", [False, True])
def test_explicit_native_and_api_availability_are_not_target_opt_out(
    preference, remote_available
):
    decision = pid_attach.resolve_pid_attach_action(preference, remote_available)
    native = preference.strip() == "1" or not remote_available

    assert decision.action == ("native" if native else "remote_exec")
    assert decision.native_permitted
    assert "target interpreter" not in decision.reason
    if preference.strip() == "1":
        assert "remote execution was not attempted" in decision.reason
    elif not remote_available:
        assert "Target configuration is unknown" in decision.reason


def test_inherited_native_action_is_not_explicit_caller_selection():
    decision = pid_attach.resolve_pid_attach_action(
        "", True, inherited_action="native"
    )

    assert decision.action == "native"
    assert decision.native_permitted
    assert "earlier PID-attach decision" in decision.reason
    assert "DEBUGPY_USE_INJECTION" not in decision.reason

    with pytest.raises(ValueError, match="Unsupported inherited PID-attach action"):
        pid_attach.resolve_pid_attach_action("", True, inherited_action="remote_exec")


def test_build_configuration_does_not_follow_runtime_gil(monkeypatch):
    queried = []

    def config(name):
        queried.append(name)
        return 1

    monkeypatch.setattr(pid_attach.sysconfig, "get_config_var", config)
    monkeypatch.setattr(sys, "_is_gil_enabled", lambda: True, raising=False)
    failure = pid_attach.RemoteExecFailure(
        RuntimeError(
            "Cannot send commands from a free-threaded Python process"
            " to a process running a non-free-threaded version"
        )
    )

    text = failure.format()

    assert queried == ["Py_GIL_DISABLED"]
    assert failure.caller.endswith(", free-threaded build")
    assert "Enabling the GIL" in text
