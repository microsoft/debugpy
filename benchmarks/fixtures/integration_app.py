# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Pinned test and web workloads, plus a concurrent parent/child journey."""

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread
import time

from session_app import emit, result, runtime, transform


def case_run():
    runtime()
    actual = transform(3, 0, 8)
    assert actual == 0  # perf:assert


def failing_test():
    import pytest

    exit_code = pytest.main(
        [
            __file__ + "::case_run",
            "-q",
            "-s",
            "--tb=no",
            "-o",
            "python_functions=case_*",
        ]
    )
    result(pytest_exit=int(exit_code))
    # 1 is the verified failure of the requested test, not a harness failure.
    if exit_code != pytest.ExitCode.TESTS_FAILED:
        sys.exit(2)


def web():
    from socketserver import TCPServer

    import debugpy
    from flask import Flask
    from werkzeug.serving import BaseWSGIServer

    class LoopbackServer(BaseWSGIServer):
        def server_bind(self):
            # HTTPServer's bind does a reverse lookup before it starts listening.
            TCPServer.server_bind(self)
            self.server_name = self.host
            self.server_port = self.server_address[1]

    app = Flask(__name__)

    @app.get("/order/<int:order>")
    def handle_order(order):
        total = transform(order, 2, 8)
        return {"total": total}

    with LoopbackServer("127.0.0.1", 0, app) as server:
        emit("service", port=server.server_port)
        port = Path("attach-port")
        deadline = time.monotonic() + 60
        while not port.exists():
            if time.monotonic() > deadline:
                raise TimeoutError("No debugger attached to the running service")
            server.timeout = 0.05
            server.handle_request()
        debugpy.connect(tuple(json.loads(port.read_text(encoding="ascii"))))
        debugpy.wait_for_client()
        runtime()
        server.timeout = 60
        server.handle_request()
        result(requests=1)


def child():
    runtime("child")
    values = list(range(8))
    total = sum(values)  # perf:child
    result("child", checksum=total)


async def compute():
    await asyncio.sleep(0)
    import zlib

    data = b"debugging a worker " * 2048
    return len(zlib.decompress(zlib.compress(data)))


def worker(values):
    values.append(asyncio.run(compute()))
    flag = 0
    for index in range(12):
        values[0] += index  # perf:conditional
        flag += 1  # perf:logpoint
    values.append(flag)


def concurrent():
    runtime()
    values = []
    thread = Thread(target=worker, args=(values,), name="order-worker")
    thread.start()
    thread.join()
    subprocess.run([sys.executable, __file__, "child"], check=True, timeout=90)
    result(values=values)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "pytest":
        os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        failing_test()
    else:
        {"web": web, "concurrent": concurrent, "child": child}[mode]()
