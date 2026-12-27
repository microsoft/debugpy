# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import socket
import subprocess
import sys

import debugpy

# Attaches while another thread is still disposing the debugger of the previous session.
CODE = """
import sys
import threading

sys.path.insert(0, sys.argv[1])
import debugpy.server
import pydevd
from debugpy.server import attach_pid_injected

old = pydevd.PyDB()
assert pydevd.get_global_debugger() is old

disposing = threading.Event()

def wait_for_threads_to_finish(timeout):
    disposing.set()
    threading.Event().wait()

old._PyDB__wait_for_threads_to_finish = wait_for_threads_to_finish
threading.Thread(target=old.dispose_and_kill_all_pydevd_threads, daemon=True).start()
disposing.wait()

attach_pid_injected.attach(
    {
        "mode": "connect",
        "address": ("127.0.0.1", int(sys.argv[2])),
        "log_to": None,
        "adapter_access_token": None,
    }
)
"""


def test_attach_while_previous_session_is_disposed():
    root = os.path.dirname(os.path.dirname(debugpy.__file__))
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(20)
        port = str(server.getsockname()[1])
        debuggee = subprocess.Popen([sys.executable, "-c", CODE, root, port])
        try:
            # Times out if the debuggee reuses the disposed debugger instead of connecting.
            server.accept()[0].close()
        finally:
            debuggee.kill()
            debuggee.wait()
