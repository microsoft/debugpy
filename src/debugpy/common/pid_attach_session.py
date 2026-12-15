# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Request-scoped PID attach admission. Backend policy remains in pid_attach."""

import hmac
import math
import os
import secrets
import socket
import threading
import time
import weakref

from debugpy.common import _pid_attach_gate as gate


_attempts = weakref.WeakSet()


def _after_fork():
    # Do not acquire locks inherited from vanished threads, unlink parent files,
    # or terminate the parent's helpers.
    for attempt in list(_attempts):
        attempt._closed = True
        attempt._listener.close()
        if attempt._connection is not None:
            attempt._connection.close()
        attempt._tokens = {}
        attempt._redactions = ()
        attempt.target.close()
    _attempts.clear()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork)


class Attempt:
    def __init__(
        self,
        pid,
        decision,
        timeout,
        *,
        owner="cli",
        clock=time.monotonic,
        target=None,
        started=None,
    ):
        if timeout is not None and (
            type(timeout) not in (float, int)
            or not math.isfinite(timeout)
            or timeout < 0
        ):
            raise ValueError("PID attach timeout must be finite and nonnegative")
        self.clock = clock
        self.started = clock() if started is None else started
        self.deadline = self.started + timeout if timeout else None
        self.remote_boundary = self.started + min(5, timeout / 3) if timeout else None
        self.pid = pid
        self.id = secrets.token_hex(16)
        self.owner = owner
        self._owner_pid = os.getpid()
        self.decision = decision
        self.backend = "remote_exec" if decision.action == "remote_exec" else "native"
        self.generation = 0 if self.backend == "remote_exec" else 1
        self._tokens = {
            backend: {
                role + "_token": secrets.token_hex(32)
                for role in (
                    "claim",
                    "report",
                    "receipt",
                    "worker",
                )
            }
            for backend in ("remote_exec", "native")
        }
        self._redactions = tuple(
            token for tokens in self._tokens.values() for token in tokens.values()
        )
        self._lock = threading.Lock()
        self.changed = threading.Event()
        self._closed = False
        self.admitted = None
        self.confirmed = False
        self._receipt_pending = False
        self.failure = None
        self.history = []
        self.workers = {}
        self.native_dispatches = 0
        self._connection = None
        self.target = target if target is not None else gate.Target(pid)
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self._listener.setsockopt(
                    socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1
                )
            self._listener.bind(("127.0.0.1", 0))
            self._listener.listen(4)
            self._listener.settimeout(0.1)
            self.address = self._listener.getsockname()
            self.thread = threading.Thread(
                target=self._serve, name="PID attach admission", daemon=True
            )
            _attempts.add(self)
            self.thread.start()
        except BaseException:
            self._listener.close()
            self.target.close()
            _attempts.discard(self)
            raise

    def remaining(self):
        return None if self.deadline is None else max(0, self.deadline - self.clock())

    def _eligible(self):
        return (
            not self._closed
            and self._owner_pid == os.getpid()
            and (self.deadline is None or self.clock() < self.deadline)
        )

    def correlation(self, backend=None):
        backend = self.backend if backend is None else backend
        return {
            "version": gate.VERSION,
            "attempt": self.id,
            "owner": self.owner,
            "pid": self.pid,
            "identity": self.target.identity,
            "backend": backend,
            "generation": 0 if backend == "remote_exec" else 1,
        }

    def descriptor(self, *, worker=False):
        with self._lock:
            if not self._eligible():
                raise RuntimeError("PID attach attempt is closed or expired")
            descriptor = {
                "candidate": self.correlation(),
                "address": self.address,
                "deadline": self.deadline,
            }
            descriptor.update(self._tokens[self.backend])
            if not worker:
                descriptor.pop("worker_token")
            return descriptor

    def matches(self, correlation):
        with self._lock:
            return (
                self._eligible()
                and self.admitted is not None
                and correlation == self.admitted
            )

    def select_native(self, decision, reason):
        alive = self.target.alive()
        with self._lock:
            if not (
                alive
                and decision.native_permitted
                and self.deadline is not None
                and self._eligible()
                and self.backend == "remote_exec"
                and self.admitted is None
            ):
                return False
            # Withdrawal and native selection are the same irreversible transition.
            self.backend, self.generation = "native", 1
            self.decision = decision
            self.history.append(reason + "\n" + decision.reason)
        self.changed.set()
        return True

    def dispatch_native(self):
        with self._lock:
            if (
                not self._eligible()
                or self.backend != "native"
                or self.native_dispatches
            ):
                raise RuntimeError("Native PID attach dispatch is no longer eligible")
            self.native_dispatches += 1

    def renew_worker(self):
        """Only after joining a definitively finished scheduling helper."""
        with self._lock:
            if not self._eligible() or self.admitted is not None:
                raise RuntimeError(
                    "PID attach worker cannot be replaced after admission"
                )
            token = secrets.token_hex(32)
            self._tokens[self.backend]["worker_token"] = token
            self._redactions += (token,)
            self.workers.pop(self.backend, None)

    def handle(self, message):
        backend = message.get("backend")
        role = message.get("role")
        op = message.get("op")
        if backend not in self._tokens or role not in (
            "claim",
            "report",
            "receipt",
            "worker",
        ):
            return False
        claimed = message.get("proof")
        if not isinstance(claimed, str) or not claimed.isascii():
            return False
        correlation = self.correlation(backend)
        if (
            type(message.get("version")) is not int
            or type(message.get("generation")) is not int
            or type(message.get("pid")) is not int
            or any(message.get(key) != value for key, value in correlation.items())
        ):
            return False
        alive = self.target.alive()
        with self._lock:
            if (
                not self._eligible()
                or not alive
                or not gate.verify_request(
                    self._tokens[backend][role + "_token"], message
                )
            ):
                return False
            if op == "claim" and role == "claim":
                if backend != self.backend or self.admitted is not None:
                    return False
                # Consume BEFORE replying. A lost reply never releases this grant.
                self.admitted = correlation
            elif op == "accepted" and role == "receipt":
                if self.admitted != correlation or self._receipt_pending:
                    return False
                self._receipt_pending = True
            elif op == "failure" and role == "report":
                details = message.get("details")
                if (
                    not isinstance(details, str)
                    or self.admitted != correlation
                    or self.failure is not None
                ):
                    return False
                self.failure = self.redact(details)
            elif op == "worker_poll" and role == "worker":
                if "worker_started" not in self.workers.get(backend, {}):
                    return False
            elif op in ("worker_started", "worker_result") and role == "worker":
                record = self.workers.setdefault(backend, {})
                if op in record:
                    return False
                if op == "worker_started":
                    if type(message.get("worker_pid")) is not int or not isinstance(
                        message.get("worker_identity"), list
                    ):
                        return False
                    record[op] = message["worker_pid"]
                    record["identity"] = message["worker_identity"]
                else:
                    if "worker_started" not in record:
                        return False
                    result = message.get("result")
                    if not isinstance(result, dict):
                        return False
                    record[op] = result
            else:
                return False
        self.changed.set()
        return True

    def _key(self, message):
        with self._lock:
            return self._tokens[message["backend"]][message["role"] + "_token"]

    def redact(self, text):
        for token in self._redactions:
            text = text.replace(token, "<redacted>")
        return text

    def snapshot(self):
        with self._lock:
            return {
                "admitted": self.admitted,
                "confirmed": self.confirmed,
                "failure": self.failure,
                "closed": self._closed,
                "workers": {key: dict(value) for key, value in self.workers.items()},
            }

    def cancel(self, *, close_control=False):
        with self._lock:
            self._closed = True
            admitted = self.admitted is not None
            connection = self._connection
        if close_control:
            self._listener.close()
        if close_control and connection is not None:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
        self.changed.set()
        return (
            "Initialization was admitted and may be in flight or partially initialized; "
            "no retry is safe."
            if admitted
            else "Unadmitted PID attach work has been revoked."
        )

    def _serve(self):
        try:
            while True:
                with self._lock:
                    if self._closed:
                        return
                try:
                    connection, _ = self._listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    return
                with connection:
                    with self._lock:
                        if self._closed:
                            return
                        self._connection = connection
                    try:
                        left = self.remaining()
                        transfer = time.monotonic() + (
                            1 if left is None else min(1, left)
                        )
                        message = gate.receive(
                            connection, gate.MAX_DIAGNOSTIC, deadline=transfer
                        )
                        ok = self.handle(message)
                        response = {"version": gate.VERSION, "ok": ok}
                        if ok:
                            key = self._key(message)
                            response["proof"] = gate.response_proof(key, message, True)
                        gate.send(connection, response, deadline=transfer)
                        if ok and message.get("op") == "accepted":
                            acknowledgement = gate.receive(
                                connection, deadline=transfer
                            )
                            proof = acknowledgement.get("proof")
                            if (
                                type(acknowledgement.get("version")) is not int
                                or not isinstance(proof, str)
                                or not proof.isascii()
                                or not hmac.compare_digest(
                                    proof, gate.ack_proof(key, message)
                                )
                                or acknowledgement
                                != {
                                    "version": gate.VERSION,
                                    "op": "receipt_ack",
                                    "attempt": self.id,
                                    "proof": proof,
                                }
                            ):
                                raise ValueError(
                                    "Invalid PID attach receipt acknowledgement"
                                )
                            with self._lock:
                                if (
                                    self._eligible()
                                    and self.admitted == self.correlation()
                                ):
                                    self.confirmed = True
                            self.changed.set()
                    except (OSError, ValueError, TypeError, KeyError):
                        pass
                    finally:
                        with self._lock:
                            self._connection = None
        finally:
            self.changed.set()

    def close(self):
        self.cancel(close_control=True)
        self._listener.close()
        with self._lock:
            connection = self._connection
        if connection is not None:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
        if threading.current_thread() is not self.thread:
            self.thread.join(1.1)
            if self.thread.is_alive():
                raise RuntimeError("PID attach admission worker did not exit")
        self.target.close()
        _attempts.discard(self)
