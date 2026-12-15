# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Shared PID-attach failure facts and mechanism-specific fallback policy."""

from __future__ import annotations

import platform
import re
import sysconfig
from typing import Literal, NamedTuple


_VERSION_MISMATCH = re.compile(
    r"Can't send commands from a Python ([0-9]+\.[0-9]+) process"
    r" to a Python ([0-9]+\.[0-9]+) process"
)
_PRERELEASE_MISMATCHES = {
    "Can't send commands from a pre-release Python interpreter"
    " to a process running a different Python version": "unknown",
    "Can't send commands to a pre-release Python interpreter"
    " from a process running a different Python version": (
        "CPython pre-release (exact version unknown), build unknown"
    ),
}
_BUILD_MISMATCHES = {
    "Cannot send commands from a free-threaded Python process"
    " to a process running a non-free-threaded version": "standard build",
    "Cannot send commands to a free-threaded Python process"
    " from a process running a non-free-threaded version": "free-threaded build",
}
_DISABLED = {
    "Remote debugging is not enabled": (
        "Remote debugging is disabled in the calling interpreter."
    ),
    "Remote debugging is not enabled in the remote process": (
        "Remote debugging is disabled in the target interpreter."
    ),
}
_UNAVAILABLE = {
    "Remote debugging support has not been compiled in": "build",
    "Remote debugging is not supported on this platform": "unknown",
}
INHERITED_ACTION_ENV = "DEBUGPY_PID_ATTACH_ACTION"


class RemoteExecFacts(NamedTuple):
    side: Literal["caller", "target", "unknown"]
    category: Literal[
        "disabled", "unavailable", "incompatible", "permission", "unknown"
    ]
    disabled_cause: Literal["runtime", "build", "unknown"]
    evidence: Literal["backend_exception", "unknown"]
    caller: str
    target: str
    reason: str


class RemoteExecFailure(RuntimeError):
    """Retain an original error and the facts established by its backend call."""

    def __init__(self, exception: Exception, *, from_remote_exec: bool = True):
        super().__init__(str(exception))
        self.exception = exception
        build = (
            "free-threaded build"
            if sysconfig.get_config_var("Py_GIL_DISABLED")
            else "standard build"
        )
        caller = "{} {}, {}".format(
            platform.python_implementation(), platform.python_version(), build
        )
        target = "unknown"
        reason = "Unclassified remote-execution failure."
        side: Literal["caller", "target", "unknown"] = "unknown"
        category: Literal[
            "disabled", "unavailable", "incompatible", "permission", "unknown"
        ] = "unknown"
        disabled_cause: Literal["runtime", "build", "unknown"] = "unknown"

        message = str(exception)
        if from_remote_exec and isinstance(exception, PermissionError):
            category = "permission"
            reason = "Permission denied for remote execution."
        elif from_remote_exec and isinstance(exception, RuntimeError):
            version = _VERSION_MISMATCH.fullmatch(message)
            if version is not None and version[1] != version[2]:
                target = "CPython {} (patch version unknown), build unknown".format(
                    version[2]
                )
                reason = "Remote execution requires matching major and minor versions."
                category = "incompatible"
            elif message in _PRERELEASE_MISMATCHES:
                target = _PRERELEASE_MISMATCHES[message]
                reason = (
                    "Remote execution requires exact version matching when either "
                    "interpreter is a pre-release."
                )
                category = "incompatible"
            elif message in _BUILD_MISMATCHES:
                target = "CPython version unknown, " + _BUILD_MISMATCHES[message]
                reason = (
                    "Remote execution requires matching standard/free-threaded build "
                    "configurations. Enabling the GIL in a free-threaded interpreter "
                    "does not change its build configuration."
                )
                category = "incompatible"
            elif message in _DISABLED:
                category = "disabled"
                reason = _DISABLED[message]
                if message == "Remote debugging is not enabled":
                    side = "caller"
                    disabled_cause = "runtime"
                else:
                    side = "target"
            elif message in _UNAVAILABLE:
                side = "caller"
                category = "unavailable"
                disabled_cause = (
                    "build" if _UNAVAILABLE[message] == "build" else "unknown"
                )
                reason = "Remote debugging is unavailable in the calling interpreter."

        self._facts = RemoteExecFacts(
            side,
            category,
            disabled_cause,
            "backend_exception" if from_remote_exec else "unknown",
            caller,
            target,
            reason,
        )

    @property
    def facts(self) -> RemoteExecFacts:
        return self._facts

    @property
    def caller(self):
        return self.facts.caller

    @property
    def target(self):
        return self.facts.target

    @property
    def reason(self):
        return self.facts.reason

    @property
    def compatibility_mismatch(self):
        return self.facts.category == "incompatible"

    def format(self, action=None):
        lines = [
            "Cannot attach using sys.remote_exec:",
            "caller: " + self.caller,
            "target: " + self.target,
            self.reason,
            "{}: {}".format(type(self.exception).__name__, self.exception),
        ]
        if self.compatibility_mismatch:
            lines.append(
                "Run the attaching interpreter with a version and build configuration "
                "matching the target."
            )
        if self.facts.side == "target" and self.facts.category == "disabled":
            lines.append(
                "The target report does not distinguish runtime configuration "
                "from compiled-out remote-debugging support."
            )
        if action is not None:
            lines.append(action)
        return "\n".join(lines)


class PidAttachDecision(NamedTuple):
    action: Literal["remote_exec", "native", "fallback"]
    native_permitted: bool
    reason: str


def resolve_pid_attach_action(
    preference: str,
    remote_available: bool,
    failure: RemoteExecFailure | None = None,
    inherited_action: Literal["native"] | None = None,
) -> PidAttachDecision:
    """Select a backend without granting access or safe initialization ownership."""
    if inherited_action not in (None, "native"):
        raise ValueError(
            "Unsupported inherited PID-attach action: {!r}".format(inherited_action)
        )
    if preference.strip() == "1":
        return PidAttachDecision(
            "native",
            True,
            "Native injection selected by DEBUGPY_USE_INJECTION=1; "
            "remote execution was not attempted.",
        )
    if inherited_action == "native":
        return PidAttachDecision(
            "native",
            True,
            "Native-only continuation was selected by an earlier PID-attach decision; "
            "remote execution will not be retried.",
        )
    if failure is not None:
        if failure.facts.category in ("disabled", "unavailable"):
            return PidAttachDecision(
                "native",
                True,
                "CPython's remote-debugging configuration does not prohibit "
                "debugpy native injection. Native fallback remains permitted; "
                "remote execution will not be retried.",
            )
        return PidAttachDecision(
            "fallback",
            True,
            "Native fallback remains permitted after this remote-execution failure.",
        )
    if not remote_available:
        return PidAttachDecision(
            "native",
            True,
            "sys.remote_exec is unavailable in the calling interpreter; "
            "native injection remains permitted. Target configuration is unknown.",
        )
    return PidAttachDecision("remote_exec", True, "Remote execution is preferred.")


class AttachError(RuntimeError):
    def __init__(self, remote_failure, native_error):
        self.remote_error = remote_failure.exception
        self.native_error = native_error
        super().__init__(
            "{}\nNative injection subsequently failed:\n{}: {}".format(
                remote_failure.format(), type(native_error).__name__, native_error
            )
        )
