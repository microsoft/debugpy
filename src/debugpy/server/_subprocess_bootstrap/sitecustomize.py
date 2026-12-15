# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""
sitecustomize.py for subprocess debugging.

This module is placed at the front of PYTHONPATH by the parent debugpy process
when subprocess debugging is enabled. When a subprocess starts, Python imports
this sitecustomize.py first, which then connects the subprocess to the debugger.

The connection is triggered by the DEBUGPY_SUBPROCESS_NOTIFY environment variable.
"""

import os
import sys

_NOTIFY_VAR = "DEBUGPY_SUBPROCESS_NOTIFY"
_TOKEN_VAR = "DEBUGPY_SUBPROCESS_TOKEN"

# Module-level re-entry guard. This MUST be a module-level variable, not an
# environment variable. If we used os.environ to mark "already connected",
# child processes spawned from this process would inherit the marker and
# silently skip connecting — breaking grandchild (and deeper) subprocess
# debugging. A module-level variable is per-process and not inherited.
_bootstrapped = False


def _report_bootstrap_failure(stage, error):
    # Exception messages can contain connection credentials.
    message = (
        "debugpy: subprocess bootstrap failed while {0} ({1}). "
        "Continuing subprocess startup."
    ).format(stage, type(error).__name__)
    try:
        from debugpy.common import log

        log.to_file(prefix="debugpy.server")
        log.warning("{0}", message)
    except Exception:
        # debugpy itself may be unavailable in the child's environment.
        try:
            sys.stderr.write(message + "\n")
        except Exception:
            # Unavailable diagnostic streams must not prevent child startup.
            pass


def _bootstrap():
    """Connect this subprocess to the debugger if env vars indicate we should."""
    global _bootstrapped

    # Check if we should connect
    notify_addr = os.environ.get(_NOTIFY_VAR)
    if not notify_addr:
        return

    # Prevent double-connect within this process without polluting os.environ.
    if _bootstrapped:
        return
    _bootstrapped = True
    
    stage = "parsing DEBUGPY_SUBPROCESS_NOTIFY"
    try:
        # Parse host:port
        if ":" in notify_addr:
            host, port_str = notify_addr.rsplit(":", 1)
            port = int(port_str)
        else:
            # Assume it's just a port on localhost
            host = "127.0.0.1"
            port = int(notify_addr)
        
        # Get optional access token
        access_token = os.environ.get(_TOKEN_VAR)
        
        stage = "importing debugpy"
        from debugpy.server import process_name
        from debugpy.server import api as debugpy_api
        listener = os.environ.pop(debugpy_api._SUBPROCESS_LISTENER_VAR, None)

        stage = "preparing subprocess metadata"
        process_name.set_multiprocessing_name_from_argv(sys.argv)
        
        # Connect to the adapter
        stage = "connecting to the debug adapter"
        debugpy_api._configure_and_connect_subprocess(host, port, access_token)
        debugpy_api._remember_reloader_listener(listener, host, port)
        
    except Exception as error:
        _report_bootstrap_failure(stage, error)


def _chain_sitecustomize():
    """Try to import and run any original sitecustomize.py that we may be shadowing."""
    
    # Remove our directory from sys.path temporarily
    our_dir = os.path.dirname(os.path.abspath(__file__))
    original_path = sys.path.copy()
    sys.path = [p for p in sys.path if os.path.abspath(p) != our_dir]
    
    try:
        # This bootstrap is already cached as sitecustomize; search paths directly.
        from importlib.machinery import PathFinder

        spec = PathFinder.find_spec("sitecustomize", sys.path)
        if spec and spec.origin:
            origin = os.path.abspath(spec.origin)
            our_file = os.path.abspath(__file__)
            if origin != our_file:
                # Found a different sitecustomize, exec it
                with open(spec.origin, "r") as f:
                    code = f.read()
                exec(compile(code, spec.origin, "exec"), {"__file__": spec.origin, "__name__": "sitecustomize"})
    except Exception as error:
        _report_bootstrap_failure("running the original sitecustomize", error)
    finally:
        sys.path = original_path


# Unsupported children can inherit this bootstrap through PYTHONPATH. Keep it
# Python 2 syntax-clean and leave those children undebugged (gh-1193), while
# preserving application sitecustomize chaining on Python 3.
if sys.version_info[0] >= 3:
    if sys.version_info >= (3, 10):
        _bootstrap()
    _chain_sitecustomize()
