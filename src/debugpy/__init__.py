# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""An implementation of the Debug Adapter Protocol (DAP) for Python.

https://microsoft.github.io/debug-adapter-protocol/
"""

# debugpy stable public API consists solely of members of this module that are
# enumerated below.
__all__ = [  # noqa
    "__version__",
    "VariableFormat",
    "VariableRegistration",
    "breakpoint",
    "configure",
    "connect",
    "debug_this_thread",
    "get_cli_options",
    "get_debugger_endpoint",
    "is_client_connected",
    "listen",
    "log_to",
    "register_variable_formatter",
    "register_variable_inspector",
    "trace_this_thread",
    "trigger_exception_handler",
    "wait_for_client",
]

import sys

if sys.version_info < (3, 10):
    raise RuntimeError("debugpy requires Python 3.10 or later")


# Actual definitions are in a separate file to work around parsing issues causing
# SyntaxError on Python 2 and preventing the above version check from executing.
from debugpy.public_api import *  # noqa
from debugpy.public_api import __version__

del sys
