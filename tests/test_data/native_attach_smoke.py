# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

import _thread
import builtins
import ctypes
import os
import runpy
import struct
import sys
import time


print(
    f"Python {sys.version.split()[0]}, {os.uname().machine}, "
    f"{struct.calcsize('P') * 8}-bit",
    flush=True,
)

# CDLL releases the GIL; DoAttach acquires it to execute Python code.
library = ctypes.CDLL(sys.argv[1])
attach = library.DoAttach
attach.argtypes = [ctypes.c_bool, ctypes.c_char_p, ctypes.c_bool]
attach.restype = ctypes.c_int
result = attach(
    False,
    b"import builtins; builtins._debugpy_attach_smoke = True",
    True,
)
assert result == 0, f"DoAttach returned {result}"
assert getattr(builtins, "_debugpy_attach_smoke", False) is True
print("DoAttach payload executed", flush=True)

main_ident = _thread.get_ident()
main_native_id = _thread.get_native_id()
initial_threading = sys.modules.get("threading")
server_dir = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "src",
    "debugpy",
    "server",
)
mode = sys.argv[2]


def start_runpy_candidate():
    path = os.path.join(
        os.getcwd(), ".debugpy_native_attach_runpy_{}.py".format(os.getpid())
    )
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(
            "import builtins, time\n"
            "builtins._debugpy_runpy_entered = True\n"
            "try:\n"
            "    while not builtins._debugpy_runpy_release:\n"
            "        time.sleep(0.01)\n"
            "finally:\n"
            "    builtins._debugpy_runpy_done = True\n"
        )
    builtins._debugpy_runpy_entered = False
    builtins._debugpy_runpy_release = False
    builtins._debugpy_runpy_done = False
    _thread.start_new_thread(runpy.run_path, (path,), {"run_name": "__main__"})
    deadline = time.monotonic() + 5
    while not builtins._debugpy_runpy_entered and time.monotonic() < deadline:
        time.sleep(0.01)
    assert builtins._debugpy_runpy_entered
    return path


def stop_runpy_candidate(path):
    builtins._debugpy_runpy_release = True
    deadline = time.monotonic() + 5
    while not builtins._debugpy_runpy_done and time.monotonic() < deadline:
        time.sleep(0.01)
    assert builtins._debugpy_runpy_done
    os.unlink(path)


payload_code = (
    "import _thread, builtins, sys; "
    f"sys.path.insert(0, {server_dir!r}); "
    "import attach_pid_injected; "
    "del sys.path[0]; "
    "attach_pid_injected._prepare_threading("
    f"current_thread_is_main={mode == 'main' and sys.platform == 'darwin'!r}); "
    "import threading; "
    "builtins._debugpy_attach_threading = "
    "(_thread.get_ident(), _thread.get_native_id(), threading.main_thread().ident)"
)
if mode == "main":
    runpy_path = start_runpy_candidate()
    command = payload_code
elif mode == "worker":
    runpy_path = None
    command = (
        "__import__('_thread').start_new_thread("
        f"lambda:exec({payload_code!r}, {{}}), ())"
    )
else:
    raise AssertionError(f"Unknown attach smoke mode: {mode}")

try:
    result = attach(
        False,
        command.encode(),
        True,
    )
    assert result == 0, f"DoAttach returned {result}"
    deadline = time.monotonic() + 5
    while (
        not hasattr(builtins, "_debugpy_attach_threading")
        and time.monotonic() < deadline
    ):
        time.sleep(0.01)

    payload_ident, payload_native_id, observed_main_ident = getattr(
        builtins, "_debugpy_attach_threading", (None, None, None)
    )
    threading = sys.modules["threading"]
    if initial_threading is not None:
        assert threading is initial_threading

    main = threading.main_thread()
    assert observed_main_ident == main_ident
    assert main.ident == main_ident
    assert threading.current_thread() is main
    assert main.is_alive()
    if mode == "main":
        assert payload_ident == main_ident
        assert payload_native_id == main_native_id
        assert main.native_id == main_native_id
        print("Synchronous payload preserved the main thread", flush=True)
    else:
        assert payload_ident != main_ident
        assert main.native_id in (main_native_id, None)
        assert main.native_id != payload_native_id
        print("Worker payload preserved the main thread", flush=True)
finally:
    if runpy_path is not None:
        stop_runpy_candidate(runpy_path)
