# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Various means of communication with the debuggee."""

import hmac
import psutil
import secrets
import socket
import threading
import time

from debugpy.common import json, log, messaging, sockets
from tests import watchdog


class AdapterTracker(object):
    """Own debuggee-spawned adapters before they can open listener sockets."""

    def __init__(self, session):
        self.session = session
        self._lock = threading.Lock()
        self._closed = False
        self._error = None
        self._connections = set()
        self._processes = []
        self._token = secrets.token_hex(32)
        self._listener = sockets.serve(
            f"{session.adapter_id} ownership", self._accept, "127.0.0.1"
        )
        _, port = sockets.get_address(self._listener)
        self.endpoint = json.dumps({"port": port, "token": self._token})

    @property
    def processes(self):
        with self._lock:
            return tuple(self._processes)

    def check(self):
        with self._lock:
            error = self._error
        if error is not None:
            raise RuntimeError(
                f"Adapter ownership handshake failed: {error}"
            ) from error

    def _accept(self, sock):
        with self._lock:
            if self._closed:
                sockets.close_socket(sock)
                return
            self._connections.add(sock)
        stream = None
        try:
            stream = messaging.JsonIOStream.from_socket(sock, "test adapter owner")
            sock.settimeout(5)
            message = stream.read_json()
            pid = message["pid"]
            if (
                type(pid) is not int
                or pid <= 0
                or not hmac.compare_digest(message["token"], self._token)
            ):
                raise RuntimeError("Invalid adapter ownership message")
            with self._lock:
                if self._closed:
                    return
                process = psutil.Process(pid)
                self._processes.append(process)
                watchdog.register_spawn(pid, self.session.adapter_id)
                stream.write_json({"pid": pid})
        except Exception as exc:
            with self._lock:
                if not self._closed:
                    self._error = exc
                    log.swallow_exception("Adapter ownership handshake failed:")
        finally:
            with self._lock:
                self._connections.discard(sock)
            if stream is None:
                sockets.close_socket(sock)
            else:
                stream.close()

    @staticmethod
    def _is_running(process):
        try:
            if not process.is_running():
                return False
            if process.status() != psutil.STATUS_ZOMBIE:
                return True
            # A zombie thread-group leader can still have live worker threads.
            return process.num_threads() > 1
        except psutil.NoSuchProcess:
            return False

    def wait(self, timeout=30):
        processes = self.processes
        log.info(
            "Waiting up to {0}s for owned {1} processes to exit: {2!r}",
            timeout,
            self.session.adapter_id,
            [process.pid for process in processes],
        )
        deadline = time.monotonic() + timeout
        while True:
            running = [
                process.pid for process in processes if self._is_running(process)
            ]
            if not running:
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError(
                    f"Timed out after {timeout}s waiting for owned "
                    f"{self.session.adapter_id} processes to exit; PIDs: {running!r}"
                )
            time.sleep(min(0.05, remaining))

    def close(self, kill=False):
        with self._lock:
            self._closed = True
            connections = tuple(self._connections)
            processes = tuple(self._processes)
        sockets.close_socket(self._listener)
        for sock in connections:
            sockets.close_socket(sock)
        if kill:
            for process in processes:
                try:
                    if self._is_running(process):
                        log.warning(
                            "Forcibly terminating owned {0} with PID={1}.",
                            self.session.adapter_id,
                            process.pid,
                        )
                        process.kill()
                except psutil.NoSuchProcess:
                    pass
                except psutil.AccessDenied:
                    log.swallow_exception(
                        "Error killing owned adapter {0}:", process.pid
                    )

            deadline = time.monotonic() + 5
            while any(self._is_running(process) for process in processes):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    log.error(
                        "Timed out cleaning up owned adapters: {0!r}",
                        [
                            process.pid
                            for process in processes
                            if self._is_running(process)
                        ],
                    )
                    break
                time.sleep(min(0.05, remaining))

        for process in processes:
            if not self._is_running(process):
                try:
                    exit_code = process.wait(timeout=0)
                except psutil.TimeoutExpired:
                    log.info(
                        "Owned {0} with PID={1} has exited; exit status is unavailable.",
                        self.session.adapter_id,
                        process.pid,
                    )
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    log.swallow_exception(
                        "Could not read exit status for owned {0} with PID={1}:",
                        self.session.adapter_id,
                        process.pid,
                    )
                else:
                    log.info(
                        "Owned {0} with PID={1} exited with code {2}.",
                        self.session.adapter_id,
                        process.pid,
                        exit_code,
                    )
                watchdog.unregister_spawn(process.pid, self.session.adapter_id)
                with self._lock:
                    self._processes.remove(process)


class BackChannel(object):
    TIMEOUT = 20

    def __init__(self, session, timeout=None):
        self.session = session
        self.timeout = self.TIMEOUT if timeout is None else timeout
        self.port = None
        self._established = threading.Event()
        self._socket = None
        self._server_socket = None

    def __str__(self):
        return f"BackChannel[{self.session.id}]"

    def listen(self):
        self._server_socket = sockets.create_server("127.0.0.1", 0, self.timeout)
        _, self.port = sockets.get_address(self._server_socket)
        self._server_socket.listen(0)

        def accept_worker():
            log.info(
                "Listening for incoming connection from {0} on port {1}...",
                self,
                self.port,
            )

            server_socket = self._server_socket
            if server_socket is None:
                return  # concurrent close()

            try:
                sock, _ = server_socket.accept()
            except socket.timeout:
                if self._server_socket is None:
                    return
                else:
                    log.reraise_exception("Timed out waiting for {0} to connect", self)
            except Exception:
                if self._server_socket is None:
                    return
                else:
                    log.reraise_exception("Error accepting connection for {0}:", self)

            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            log.info("Incoming connection from {0} accepted.", self)

            self._socket = sock
            self._setup_stream()

        accept_thread = threading.Thread(target=accept_worker, name=f"{self} listener")
        accept_thread.daemon = True
        accept_thread.start()

    def _setup_stream(self):
        self._stream = messaging.JsonIOStream.from_socket(self._socket, name=str(self))
        self._established.set()

    def receive(self):
        if not self._established.wait(timeout=self.timeout):
            raise RuntimeError(
                "{0} was not established within {1}s; "
                "debuggee may have crashed before connecting.".format(
                    self, self.timeout
                )
            )
        return self._stream.read_json()

    def send(self, value):
        self.session.timeline.unfreeze()
        self._established.wait()
        t = self.session.timeline.mark(("sending", value))
        self._stream.write_json(value)
        return t

    def close(self):
        sock = self._socket
        if sock:
            self._socket = None
            log.debug("Closing {0} client socket...", self)
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass

        server_socket = self._server_socket
        if server_socket:
            self._server_socket = None
            log.debug("Closing {0} server socket...", self)
            try:
                server_socket.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                server_socket.close()
            except Exception:
                pass


class ScratchPad(object):
    def __init__(self, session):
        self.session = session

    def __getitem__(self, key):
        raise NotImplementedError

    def __setitem__(self, key, value):
        """Sets debuggee.scratchpad[key] = value inside the debugged process."""
        log.info("{0} debuggee.scratchpad[{1!r}] = {2!r}", self.session, key, value)
        expr = f"sys.modules['debuggee'].scratchpad[{key!r}] = {value!r}"
        self.session.request("evaluate", {"context": "repl", "expression": expr})
