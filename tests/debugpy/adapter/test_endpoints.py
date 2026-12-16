# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import json
import os
import secrets
import socket
import struct
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import psutil
import pytest

from debugpy.common import log, messaging, sockets
from tests.debug import comms


def _adapter_env():
    env = os.environ.copy()
    for name in ("DEBUGPY_ADAPTER_ENDPOINTS", "DEBUGPY_LOG_DIR", "DEBUGPY_LOG_STDERR"):
        env.pop(name, None)
    return env


def _request(stream, seq, command, arguments=None):
    stream.write_json(
        {
            "seq": seq,
            "type": "request",
            "command": command,
            "arguments": arguments or {},
        }
    )
    while True:
        response = stream.read_json()
        assert isinstance(response, dict), response
        if response["type"] == "response":
            assert response["request_seq"] == seq, response
            return response


def _exercise_stdio_adapter(process):
    stream = messaging.JsonIOStream.from_process(process)

    assert _request(
        stream, 1, "initialize", {"adapterID": "debugpy", "clientID": "test"}
    )["success"]
    for seq in range(2, 502):
        response = _request(stream, seq, "threads")
        assert not response["success"], response
        assert response["message"] == "Server is not available", response
    assert _request(stream, 502, "disconnect")["success"]


@pytest.mark.parametrize(
    ("verbose", "preload_log"),
    [
        pytest.param(False, False, id="default"),
        pytest.param(True, False, id="verbose-with-log-dir"),
        pytest.param(False, True, id="preloaded-log"),
    ],
)
def test_stdio_adapter_leaves_stderr_empty(tmp_path, verbose, preload_log):
    env = _adapter_env()
    if preload_log:
        args = [
            "-c",
            "import debugpy.common.log; from debugpy.adapter.__main__ import main; main()",
        ]
    else:
        args = ["-m", "debugpy.adapter"]
    if verbose:
        env["DEBUGPY_LOG_STDERR"] = "info warning error"
        args += ["--log-dir", str(tmp_path)]

    with (
        subprocess.Popen(
            [sys.executable, "-Xfrozen_modules=off", *args],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process,
        ThreadPoolExecutor(max_workers=1) as executor,
    ):
        try:
            # Leave stderr unread until all DAP replies arrive and the adapter exits.
            executor.submit(_exercise_stdio_adapter, process).result(timeout=30)
            assert process.stdin is not None and process.stderr is not None
            process.stdin.close()
            assert process.wait(timeout=10) == 0
            assert process.stderr.read() == b""
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)

    if verbose:
        (log_file,) = tmp_path.glob("debugpy.adapter-*.log")
        log_text = log_file.read_text(encoding="utf-8")
        assert "couldn't handle" in log_text
        assert "Server is not available" in log_text


@pytest.mark.timeout(30)
@pytest.mark.parametrize("log_stderr", [False, True], ids=["default", "log-stderr"])
def test_invalid_adapter_endpoints_reports_error(tmp_path, log_stderr):
    """An invalid DEBUGPY_ADAPTER_ENDPOINTS must fail loudly, not silently.

    Regression for upstream debugpy#1866: when DEBUGPY_ADAPTER_ENDPOINTS pointed
    at a stale path (left behind by an old extension install), the adapter would
    quit without emitting any diagnostic, so the user only saw an opaque
    ECONNREFUSED in the client. debugpy2's adapter instead surfaces a descriptive
    error and exits with a non-zero status when it cannot write the endpoints
    file.
    """

    # A path whose parent directory does not exist, so open(..., "w") fails.
    bad_endpoints = str(tmp_path / "no_such_dir" / "endpoints.txt")

    env = _adapter_env()
    env["DEBUGPY_ADAPTER_ENDPOINTS"] = bad_endpoints
    args = [sys.executable, "-m", "debugpy.adapter", "--port", "0"]
    if log_stderr:
        args.append("--log-stderr")

    process = subprocess.run(
        args,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=25,
    )

    assert process.returncode != 0
    stderr = process.stderr.decode("utf-8", "replace")
    # The error must name the endpoints file so the cause is diagnosable.
    assert "endpoints" in stderr.lower()
    assert repr(bad_endpoints) in stderr
    lines = stderr.splitlines()
    assert any(
        line.startswith("E+") and "Error writing endpoints info to file:" in line
        for line in lines
    )
    assert any(line.startswith("I+") for line in lines) == log_stderr


def _start_endpoints_receiver():
    listener = sockets.create_server("127.0.0.1", 0, timeout=15)
    _, port = sockets.get_address(listener)
    received = {}
    ready = threading.Event()

    def accept_worker():
        try:
            sock, _ = listener.accept()
            try:
                sock.settimeout(10)
                chunks = []
                while chunk := sock.recv(4096):
                    chunks.append(chunk)
                received["payload"] = json.loads(b"".join(chunks).decode("utf-8"))
                sock.sendall(b"\x06")
            finally:
                sockets.close_socket(sock)
        except Exception as exc:
            received["error"] = exc
        finally:
            ready.set()

    thread = threading.Thread(target=accept_worker, daemon=True)
    thread.start()
    return listener, port, received, ready, thread


@pytest.mark.skipif(os.name != "posix", reason="POSIX daemonization")
@pytest.mark.timeout(20)
def test_for_server_adapter_detaches_stdio_fds():
    """Daemonized --for-server adapters must redirect OS FDs 0/1/2 to /dev/null
    so callers using capture_output=True observe EOF while the adapter lives."""
    env = _adapter_env()
    tracker = comms.AdapterTracker(SimpleNamespace(adapter_id="test-adapter"))
    env["DEBUGPY_TEST_ADAPTER_OWNER"] = tracker.endpoint
    listener, endpoints_port, received, ready, thread = _start_endpoints_receiver()
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-Xfrozen_modules=off",
                "-m",
                "debugpy.adapter",
                "--for-server",
                str(endpoints_port),
                "--host",
                "127.0.0.1",
                "--port",
                "0",
            ],
            env=env,
            capture_output=True,
            timeout=10,
        )
        assert result.returncode == 0
        assert result.stdout == b""
        assert result.stderr == b""

        assert ready.wait(timeout=10), "adapter did not publish endpoints"
        thread.join(timeout=2)
        assert "error" not in received, received.get("error")
        payload = received["payload"]
        assert "client" in payload and "server" in payload, payload

        tracker.check()
        (adapter,) = tracker.processes
        assert tracker._is_running(adapter)

        proc_fd_dir = f"/proc/{adapter.pid}/fd"
        if os.path.isdir(proc_fd_dir):
            expected_devnull = os.path.realpath(os.devnull)
            for fd in (0, 1, 2):
                assert (
                    os.readlink(os.path.join(proc_fd_dir, str(fd))) == expected_devnull
                )
    finally:
        sockets.close_socket(listener)
        tracker.close(kill=True)


@pytest.mark.skipif(os.name != "posix", reason="POSIX daemonization")
@pytest.mark.timeout(20)
def test_for_server_adapter_log_stderr_preserves_stderr():
    """Explicit --log-stderr in --for-server mode must detach stdout while
    keeping stderr open for adapter logs."""
    env = _adapter_env()
    tracker = comms.AdapterTracker(SimpleNamespace(adapter_id="test-adapter"))
    env["DEBUGPY_TEST_ADAPTER_OWNER"] = tracker.endpoint
    listener, endpoints_port, received, ready, thread = _start_endpoints_receiver()
    process = None
    try:
        process = subprocess.Popen(
            [
                sys.executable,
                "-Xfrozen_modules=off",
                "-m",
                "debugpy.adapter",
                "--for-server",
                str(endpoints_port),
                "--host",
                "127.0.0.1",
                "--port",
                "0",
                "--log-stderr",
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert process.stdout is not None and process.stderr is not None
        assert process.wait(timeout=10) == 0
        assert process.stdout.read() == b""

        assert ready.wait(timeout=10), "adapter did not publish endpoints"
        thread.join(timeout=2)
        assert "error" not in received, received.get("error")

        tracker.check()
        (adapter,) = tracker.processes
        assert tracker._is_running(adapter)
        tracker.close(kill=True)

        stderr_text = process.stderr.read().decode("utf-8", "replace")
        assert "I+" in stderr_text
        assert "debugpy.adapter startup environment:" in stderr_text
    finally:
        sockets.close_socket(listener)
        if process is not None:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            if process.stdout is not None:
                process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()
        tracker.close(kill=True)


@pytest.mark.timeout(60)
def test_listen_adapter_outlives_clients_before_server_connects(tmp_path):
    """Clients that leave before "launch" or "attach" must not end a listen adapter.

    debugpy.listen() spawns the adapter with --for-server and publishes its client
    port before the debug server connects to the adapter. A port-readiness check,
    or a client that leaves before starting a session, must leave that port usable.
    """

    tracker = comms.AdapterTracker(SimpleNamespace(adapter_id="debugpy.adapter"))
    env = _adapter_env()
    env["DEBUGPY_TEST_ADAPTER_OWNER"] = tracker.endpoint
    localhost = sockets.get_default_localhost()
    endpoints_listener = sockets.create_server(localhost, 0, backlog=1, timeout=30)
    process = None
    try:
        _, endpoints_port = sockets.get_address(endpoints_listener)
        process = subprocess.Popen(
            [
                sys.executable,
                "-Xfrozen_modules=off",
                "-m",
                "debugpy.adapter",
                "--for-server",
                str(endpoints_port),
                "--host",
                localhost,
                "--port",
                "0",
                "--server-access-token",
                secrets.token_hex(32),
                "--log-dir",
                log.log_dir or str(tmp_path),
            ],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        sock, _ = endpoints_listener.accept()
        with sock:
            sock.settimeout(30)
            data = b""
            while chunk := sock.recv(4096):
                data += chunk
            client = json.loads(data)["client"]
            sock.sendall(b"\x06")  # Acknowledge the endpoints as the debug server.
        address = (client["host"], client["port"])
        tracker.check()
        (adapter,) = tracker.processes

        # Port-readiness checks (graceful close or TCP reset) leave without DAP.
        socket.create_connection(address, timeout=10).close()
        abortive_probe = socket.create_connection(address, timeout=10)
        try:
            abortive_probe.setsockopt(
                socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
            )
        except OSError:
            pass
        abortive_probe.close()

        for disconnect in (True, False):
            sock = socket.create_connection(address, timeout=10)
            stream = messaging.JsonIOStream.from_socket(sock)
            sock.settimeout(10)
            try:
                response = _request(
                    stream,
                    1,
                    "initialize",
                    {"adapterID": "debugpy", "clientID": "test"},
                )
                assert response["success"], response
                if disconnect:
                    assert _request(stream, 2, "disconnect")["success"]
            finally:
                stream.close()
            with pytest.raises(psutil.TimeoutExpired):
                adapter.wait(timeout=2)
    finally:
        tracker.close(kill=True)
        sockets.close_socket(endpoints_listener)
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)
