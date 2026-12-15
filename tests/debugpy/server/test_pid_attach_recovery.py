# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Controlled PID admission races; elapsed-time guesses never establish ownership."""

import os
import socket
import threading
from types import SimpleNamespace

import pytest

from debugpy.common import _pid_attach_gate as gate
from debugpy.common import pid_attach
from debugpy.common.pid_attach_session import Attempt


@pytest.fixture
def attempts():
    owned = []

    def create(timeout=15, **kwargs):
        attempt = Attempt(
            os.getpid(),
            pid_attach.resolve_pid_attach_action("", True),
            timeout,
            **kwargs,
        )
        owned.append(attempt)
        return attempt

    yield create
    for attempt in owned:
        attempt.close()
        assert not attempt.thread.is_alive()


def message(descriptor, op="claim", role="claim", **kwargs):
    return gate.request(descriptor, op, role, **kwargs)


@pytest.mark.parametrize("first", ["claim", "withdraw", "cancel"])
def test_ordered_claim_withdraw_and_cancel(attempts, first):
    attempt = attempts()
    remote = attempt.descriptor()
    ready, proceed = threading.Event(), threading.Event()
    result = []

    def late_claim():
        ready.set()
        assert proceed.wait(5)
        result.append(attempt.handle(message(remote)))

    thread = threading.Thread(target=late_claim)
    thread.start()
    assert ready.wait(5)
    if first == "claim":
        assert attempt.handle(message(remote))
        assert not attempt.select_native(attempt.decision, "recovery")
        assert "in flight" in attempt.cancel()
    elif first == "withdraw":
        assert attempt.select_native(attempt.decision, "recovery")
        native = attempt.descriptor()
        assert attempt.handle(message(native))
        assert not attempt.select_native(attempt.decision, "second recovery")
    else:
        assert "revoked" in attempt.cancel()
        assert not attempt.select_native(attempt.decision, "recovery")
    proceed.set()
    thread.join(5)
    assert not thread.is_alive()
    assert result == [False]
    assert attempt.snapshot()["admitted"] == (
        None if first == "cancel" else attempt.correlation()
    )


def test_concurrent_claims_consume_one_authorization(attempts):
    attempt = attempts()
    descriptor = attempt.descriptor()
    barrier = threading.Barrier(9)
    initialized = []
    lock = threading.Lock()

    def bootstrap():
        barrier.wait()
        try:
            gate.exchange(descriptor, "claim", "claim")
        except (RuntimeError, OSError, ValueError):
            return
        with lock:
            initialized.append("actual initialization boundary")

    threads = [threading.Thread(target=bootstrap) for _ in range(8)]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join(5)
        assert not thread.is_alive()
    assert initialized == ["actual initialization boundary"]
    assert not attempt.select_native(attempt.decision, "late recovery")


def test_lost_grant_reply_never_reissues_authority(attempts, monkeypatch):
    attempt = attempts()
    descriptor = attempt.descriptor()
    consumed = threading.Event()
    handle = attempt.handle

    def drop_reply(frame):
        result = handle(frame)
        if result and frame["op"] == "claim":
            consumed.set()
            raise OSError("controlled lost authorization reply")
        return result

    monkeypatch.setattr(attempt, "handle", drop_reply)
    with pytest.raises((ValueError, OSError)):
        gate.exchange(descriptor, "claim", "claim")
    assert consumed.wait(5)
    assert attempt.snapshot()["admitted"] == descriptor["candidate"]
    assert not attempt.select_native(attempt.decision, "no feedback")
    assert not handle(message(descriptor))
    assert not attempt.snapshot()["confirmed"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", 0),
        ("version", True),
        ("attempt", "another attempt"),
        ("generation", 1),
        ("generation", False),
        ("pid", -1),
        ("identity", ["different", "instance"]),
        ("backend", "native"),
        ("role", "report"),
        ("proof", "incorrect"),
        ("proof", "\N{SNOWMAN}"),
        ("nonce", None),
        ("owner", "another owner"),
    ],
)
def test_invalid_claims_do_not_consume_authorization(attempts, field, value):
    attempt = attempts()
    descriptor = attempt.descriptor()
    invalid = message(descriptor)
    invalid[field] = value
    assert not attempt.handle(invalid)
    assert attempt.snapshot()["admitted"] is None
    assert attempt.handle(message(descriptor))


def test_diagnostic_and_receipt_roles_cannot_grant(attempts):
    attempt = attempts()
    descriptor = attempt.descriptor()
    assert not attempt.handle(message(descriptor, role="report"))
    assert not attempt.handle(message(descriptor, op="accepted", role="receipt"))
    assert not attempt.handle(
        message(descriptor, op="failure", role="report", details="early")
    )
    assert attempt.snapshot()["admitted"] is None
    assert attempt.handle(message(descriptor))
    assert attempt.handle(message(descriptor, op="accepted", role="receipt"))
    assert not attempt.handle(message(descriptor, op="accepted", role="receipt"))
    assert not attempt.select_native(attempt.decision, "completion boundary")


def test_lost_receipt_reply_cannot_report_success(attempts):
    attempt = attempts()
    descriptor = attempt.descriptor()
    gate.exchange(descriptor, "claim", "claim")
    with socket.create_connection(attempt.address, timeout=5) as connection:
        gate.send(connection, message(descriptor, op="accepted", role="receipt"))
        assert gate.receive(connection)["ok"] is True
        # Drop the reply acknowledgement, as if the target never received it.
    with pytest.raises(RuntimeError, match="denied"):
        gate.exchange(descriptor, "accepted", "receipt")
    assert not attempt.snapshot()["confirmed"]
    assert not attempt.select_native(attempt.decision, "lost completion receipt")


@pytest.mark.parametrize("failure_delivery", [True, False])
def test_admitted_failure_and_lost_feedback_never_release(attempts, failure_delivery):
    attempt = attempts()
    descriptor = attempt.descriptor()
    assert attempt.handle(message(descriptor))
    if failure_delivery:
        details = "partial import failure " + descriptor["claim_token"]
        assert attempt.handle(
            message(descriptor, op="failure", role="report", details=details)
        )
        assert descriptor["claim_token"] not in attempt.failure
        assert "partial import failure" in attempt.failure
    assert not attempt.select_native(attempt.decision, "missing or failed progress")
    assert not attempt.handle(message(descriptor))


def test_original_deadline_and_zero_budget(attempts):
    clock = SimpleNamespace(now=100.0)
    attempt = attempts(15, clock=lambda: clock.now)
    remote = attempt.descriptor()
    assert attempt.remote_boundary == 105
    clock.now = 105
    assert attempt.select_native(attempt.decision, "bounded recovery")
    assert attempt.descriptor()["deadline"] == remote["deadline"] == 115
    native = attempt.descriptor()
    attempt.dispatch_native()
    with pytest.raises(RuntimeError, match="dispatch"):
        attempt.dispatch_native()
    clock.now = 115
    assert not attempt.handle(message(native))
    with pytest.raises(RuntimeError, match="expired"):
        attempt.descriptor()
    unbounded = attempts(0)
    assert unbounded.deadline is None
    assert not unbounded.select_native(unbounded.decision, "zero disables recovery")
    assert unbounded.handle(message(unbounded.descriptor()))


@pytest.mark.parametrize(
    "timeout", [-1, True, float("inf"), float("-inf"), float("nan")]
)
def test_invalid_budget_cannot_enable_recovery(timeout):
    with pytest.raises(ValueError, match="finite"):
        Attempt(os.getpid(), pid_attach.resolve_pid_attach_action("", True), timeout)


def test_target_exit_prevents_claim_and_recovery(attempts):
    target = SimpleNamespace(
        identity=["test", "instance"], alive=lambda: False, close=lambda: None
    )
    attempt = attempts(target=target)
    assert not attempt.handle(message(attempt.descriptor()))
    assert not attempt.select_native(attempt.decision, "PID reuse is not recovery")


@pytest.mark.parametrize("kind", ["oversized", "malformed", "fragmented"])
def test_control_framing(attempts, kind):
    attempt = attempts()
    descriptor = attempt.descriptor()
    with socket.create_connection(attempt.address, timeout=5) as connection:
        if kind == "oversized":
            connection.sendall((gate.MAX_DIAGNOSTIC + 1).to_bytes(4, "big"))
        elif kind == "malformed":
            connection.sendall(b"\0\0\0\1{")
        else:
            import json

            data = json.dumps(message(descriptor)).encode()
            frame = len(data).to_bytes(4, "big") + data
            for byte in frame:
                connection.sendall(bytes([byte]))
            assert gate.receive(connection)["ok"] is True
        if kind != "fragmented":
            assert connection.recv(1) == b""
            assert attempt.snapshot()["admitted"] is None


def test_stale_descriptor_after_close_and_owner_replacement(attempts):
    old = attempts()
    descriptor = old.descriptor()
    old.close()
    new = attempts()
    assert not new.handle(message(descriptor))
    with pytest.raises((OSError, ValueError, RuntimeError)):
        gate.exchange(descriptor, "claim", "claim")
    assert new.snapshot()["admitted"] is None


@pytest.mark.skipif(not hasattr(os, "fork"), reason="POSIX fork ownership")
def test_fork_retires_inherited_gate_and_target_credentials(attempts, monkeypatch):
    import json
    import select
    from debugpy.server import api

    attempt = attempts()
    descriptor = attempt.descriptor()
    monkeypatch.setattr(api, "_pid_attach_context", descriptor)
    reader, writer = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            os.close(reader)
            result = {
                "closed": attempt._closed,
                "listener": attempt._listener.fileno(),
                "tokens": bool(attempt._tokens),
                "startup": api._pid_attach_context,
                "claim": attempt.handle(message(descriptor)),
            }
            os.write(writer, json.dumps(result).encode())
        finally:
            os._exit(0)
    os.close(writer)
    try:
        ready, _, _ = select.select([reader], [], [], 5)
        if not ready:
            os.kill(pid, 9)
        _, status = os.waitpid(pid, 0)
        assert ready and status == 0
        assert json.loads(os.read(reader, 4096)) == {
            "closed": True,
            "listener": -1,
            "tokens": False,
            "startup": None,
            "claim": False,
        }
        gate.exchange(descriptor, "claim", "claim")
    finally:
        os.close(reader)


@pytest.mark.parametrize(
    "reply",
    [
        {"version": gate.VERSION, "ok": True},
        {"version": gate.VERSION, "ok": True, "proof": "0" * 64},
        "replayed",
        "other-role",
    ],
)
def test_unproven_owner_reply_is_rejected_before_initialization(reply):
    descriptor = {
        "candidate": {"version": gate.VERSION, "attempt": "a", "pid": os.getpid()},
        "deadline": None,
        "claim_token": "c" * 64,
        "report_token": "r" * 64,
    }
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        descriptor["address"] = listener.getsockname()
        seen = []

        def owner():
            connection, _ = listener.accept()
            with connection:
                request = gate.receive(connection)
                seen.append(request)
                if reply == "replayed":
                    old = gate.request(descriptor, "claim", "claim")
                    proof = gate.response_proof(descriptor["claim_token"], old, True)
                elif reply == "other-role":
                    proof = gate.response_proof(
                        descriptor["report_token"], request, True
                    )
                else:
                    proof = None
                response = (
                    dict(reply)
                    if isinstance(reply, dict)
                    else {"version": gate.VERSION, "ok": True, "proof": proof}
                )
                gate.send(connection, response)

        thread = threading.Thread(target=owner)
        thread.start()
        with pytest.raises(RuntimeError, match="denied"):
            gate.exchange(descriptor, "claim", "claim")
        thread.join(5)
    # The role credential itself never crosses the socket.
    assert descriptor["claim_token"] not in str(seen)
    assert gate.verify_request(descriptor["claim_token"], seen[0])


def test_proven_owner_reply_is_accepted(attempts):
    attempt = attempts()
    descriptor = attempt.descriptor()
    response = gate.exchange(descriptor, "claim", "claim")
    assert response["ok"] is True
    assert attempt.snapshot()["admitted"] == descriptor["candidate"]