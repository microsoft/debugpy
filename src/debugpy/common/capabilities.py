# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Shared DAP capability definitions and parsing.

This module holds the DAP feature-flag contract that is shared between the
adapter (which advertises and negotiates capabilities with the client) and the
debug server resident in the debuggee (which advertises the same capabilities
to the adapter). It lives in ``common`` so that neither side has to import the
other: previously the server imported ``debugpy.adapter`` solely to reach the
``Capabilities`` class and the ``CAPABILITIES``/``EXCEPTION_FILTERS`` constants,
which inverted the intended layering (the debuggee-resident server depending on
the adapter broker package).
"""

from debugpy.common import json, log, messaging
from debugpy.common.typing import override


EXCEPTION_FILTERS = [
    {
        "filter": "raised",
        "label": "Raised Exceptions",
        "default": False,
        "description": "Break whenever any exception is raised.",
        "supportsCondition": True,
        "conditionDescription": "Python expression evaluated in the frame that raises the exception.",
    },
    {
        "filter": "uncaught",
        "label": "Uncaught Exceptions",
        "default": True,
        "description": "Break when the process is exiting due to unhandled exception.",
    },
    {
        "filter": "userUnhandled",
        "label": "User Uncaught Exceptions",
        "default": False,
        "description": "Break when exception escapes into library code.",
    },
]

CAPABILITIES = {
    "supportsConfigurationDoneRequest": True,
    "supportsDebuggerProperties": True,
    "supportsBreakpointLocationsRequest": True,
    "supportsConditionalBreakpoints": True,
    "supportsHitConditionalBreakpoints": True,
    "supportsDataBreakpoints": False,  # Negotiated with the debuggee on launch/attach.
    "supportsEvaluateForHovers": True,
    "exceptionBreakpointFilters": EXCEPTION_FILTERS,
    "supportsSetVariable": True,
    "supportsReadMemoryRequest": True,
    "supportsExceptionInfoRequest": True,
    "supportsDelayedStackTraceLoading": True,
    "supportsLogPoints": True,
    "supportsModulesRequest": True,
    "supportsLoadedSourcesRequest": True,
    "supportsSetExpression": True,
    "supportsTerminateRequest": True,
    "supportTerminateDebuggee": True,
    "supportsClipboardContext": True,
    "supportsGotoTargetsRequest": True,
    "supportsExceptionFilterOptions": True,
    "supportsExceptionOptions": True,
    "supportsStepInTargetsRequest": True,
    "supportsSteppingGranularity": True,
    "supportsFunctionBreakpoints": True,
    "supportsValueFormattingOptions": True,
    "supportsCompletionsRequest": True,
    "supportsSingleThreadExecutionRequests": True,
}


class Capabilities(dict):
    """A collection of feature flags for a component. Corresponds to JSON properties
    in the DAP "initialize" request or response, other than those that identify the
    party.
    """

    PROPERTIES = {}
    """JSON property names and default values for the the capabilities represented
    by instances of this class. Keys are names, and values are either default values
    or validators.

    If the value is callable, it must be a JSON validator; see debugpy.common.json for
    details. If the value is not callable, it is as if json.default(value) validator
    was used instead.
    """

    def __init__(self, component, message):
        """Parses an "initialize" request or response and extracts the feature flags.

        For every "X" in self.PROPERTIES, sets self["X"] to the corresponding value
        from message.payload if it's present there, or to the default value otherwise.
        """

        assert message.is_request("initialize") or message.is_response("initialize")

        self.component = component

        payload = message.payload
        for name, validate in self.PROPERTIES.items():
            value = payload.get(name, ())
            if not callable(validate):
                validate = json.default(validate)

            try:
                value = validate(value)
            except Exception as exc:
                raise message.isnt_valid("{0} {1}", json.repr(name), exc)

            assert (
                value != ()
            ), f"{validate} must provide a default value for missing properties."
            self[name] = value

        log.debug("{0}", self)

    @override
    def __repr__(self):
        return f"{type(self).__name__}: {json.repr(dict(self))}"

    def require(self, *keys):
        for key in keys:
            if not self[key]:
                raise messaging.MessageHandlingError(
                    f"{self.component} does not have capability {json.repr(key)}",
                )
